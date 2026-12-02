# core/runtime/laboratorio/servicio.py
#
# Servicio del backend para el Software de laboratorio (LAB, 2-dic).
#
# - `verificar(texto, borrador_id)`: validación local (formato, Luhn, lote,
#   prefijo) y consulta al servidor con tiempo corto. Sin respuesta, resultado
#   propio `sin_conexion` (la lectura nunca espera a la red: la UI la pide en
#   segundo plano). El resultado queda en una caché por identificador: de ahí
#   sale `resultado_local`/`sin_verificar` de cada unidad del ciclo (el backend
#   no confía en lo que mande la UI).
# - `registrar_inicio(identificadores)`: lo llama POST /cycle/start después de
#   aceptar el inicio (fuera del lock de la máquina; nunca lanza). Queda un
#   inicio pendiente que el hilo trabajador enlaza con la primera fila nueva
#   de `ciclos` (número de ciclo del ticket, programa, operador e inicio de la
#   base) y encola el PUT `EN_CURSO`. Sin fila en 120 s (el ciclo no arrancó o
#   no hay base) se descarta con aviso en el log (DECISIÓN SIN CONFIRMAR).
# - El hilo trabajador vigila los ciclos abiertos en la base: con `fecha_fin`
#   (entrega, confirmación, o cierre como interrumpido al arrancar) encola el
#   PUT final; y envía la cola con reintento y espera creciente.
# El servicio no toca el control: solo lee la base y habla con el servidor.

import logging
import threading
import time
from datetime import datetime, timedelta

from autoclave.core.runtime.laboratorio import envio
from autoclave.core.runtime.laboratorio import identificador as ident
from autoclave.core.runtime.laboratorio.cliente import ClienteLaboratorio, SinConexion

logger = logging.getLogger(__name__)

PLAZO_ENLACE_S = 120.0           # DECISIÓN SIN CONFIRMAR
VIGENCIA_VERIFICACION_S = 4 * 3600.0   # DECISIÓN SIN CONFIRMAR
REVISAR_ABIERTOS_CADA_S = 5.0
ESPERA_MIN_S = 2.0
ESPERA_MAX_S = 60.0              # DECISIÓN SIN CONFIRMAR
TOLERANCIA_INICIO_S = 2.0
PERIODO_HILO_S = 1.0
MAX_UNIDADES = 200               # como MAX_CODIGOS de RCB (DECISIÓN SIN CONFIRMAR)


def _fila(f) -> dict | None:
    if f is None:
        return None
    try:
        return dict(f)
    except Exception:
        return None


def _hora(texto):
    try:
        return datetime.fromisoformat(str(texto))
    except Exception:
        return None


class ServicioLaboratorio:
    def __init__(self, config, cola, obtener_db, cliente=None, reloj=time.monotonic,
                 ahora=datetime.now):
        self.config = config
        self._cola = cola
        self._obtener_db = obtener_db
        self._cliente = cliente or ClienteLaboratorio(config)
        self._reloj = reloj
        self._ahora = ahora
        self._lock = threading.Lock()
        self._cache: dict[str, dict] = {}
        self._pendiente: dict | None = None
        self._conectado: bool | None = None
        self._ultimo_contacto: str | None = None
        self._error_autenticacion = False
        self._proximo_envio = 0.0
        self._espera = ESPERA_MIN_S
        self._proximo_estado = 0.0
        self._proximo_abiertos = 0.0
        self._hilo: threading.Thread | None = None
        self._despertar = threading.Event()
        self._detener = threading.Event()

    # ── estado ──────────────────────────────────────────────────────────
    @property
    def habilitado(self) -> bool:
        return getattr(self.config, "habilitado", False) is True

    def estado_publico(self) -> dict:
        """GET /laboratorio/estado. Sin token ni URL con credenciales."""
        with self._lock:
            return {"habilitado": self.habilitado,
                    "equipo": self.config.equipo if self.habilitado else "",
                    "prefijos": list(self.config.prefijos) if self.habilitado else [],
                    "conectado": self._conectado if self.habilitado else None,
                    "ultimo_contacto": self._ultimo_contacto,
                    "error_autenticacion": self._error_autenticacion,
                    "pendientes": self._cola.pendientes() if self.habilitado else 0,
                    "rechazados": len(self._cola.rechazados()) if self.habilitado else 0}

    def _contacto(self, ok: bool, status: int | None = None) -> None:
        with self._lock:
            if status in (401, 403):
                self._error_autenticacion = True
                self._conectado = True
                self._ultimo_contacto = self._ahora().isoformat(timespec="seconds")
                return
            self._conectado = ok
            if ok:
                self._error_autenticacion = False
                self._ultimo_contacto = self._ahora().isoformat(timespec="seconds")

    # ── verificación ────────────────────────────────────────────────────
    def verificar(self, texto, borrador_id: str = "") -> dict:
        """{"identificador", "resultado", "mensaje", "advertencias", "motivo"}.
        `resultado` ∈ los del contrato o `sin_conexion`; `motivo` solo con un
        rechazo local (formato, control, lote, prefijo; sin llamar a la red)."""
        identificador, motivo = ident.analizar(texto, self.config.prefijos)
        if motivo is not None:
            return {"identificador": identificador, "resultado": "formato_invalido",
                    "mensaje": "", "advertencias": [], "motivo": motivo}
        try:
            r = self._cliente.verificar(identificador, borrador_id)
        except SinConexion as e:
            logger.info("Laboratorio: verificación de %s sin conexión (%s)", identificador, e.motivo)
            self._contacto(False)
            return self._recordar(identificador, envio.SIN_CONEXION, "", [])
        except Exception:
            logger.exception("Laboratorio: error inesperado al verificar %s", identificador)
            self._contacto(False)
            return self._recordar(identificador, envio.SIN_CONEXION, "", [])
        datos = r.datos if isinstance(r.datos, dict) else {}
        resultado = datos.get("resultado")
        if r.status == 200 and resultado in envio.RESULTADOS_VERIFICACION:
            self._contacto(True)
            advertencias = [a for a in datos.get("advertencias") or []
                            if a in envio.ADVERTENCIAS]
            mensaje = datos.get("mensaje") if isinstance(datos.get("mensaje"), str) else ""
            return self._recordar(identificador, resultado, mensaje[:200], advertencias)
        logger.warning("Laboratorio: verificación de %s respondió %s", identificador, r.status)
        self._contacto(False, r.status)
        return self._recordar(identificador, envio.SIN_CONEXION, "", [])

    def _recordar(self, identificador, resultado, mensaje, advertencias) -> dict:
        datos = {"identificador": identificador, "resultado": resultado, "mensaje": mensaje,
                 "advertencias": advertencias, "motivo": None}
        with self._lock:
            self._cache[identificador] = {**datos, "t": self._reloj()}
        return datos

    def verificacion_de(self, identificador: str) -> dict | None:
        with self._lock:
            v = self._cache.get(identificador)
            if v is None or self._reloj() - v["t"] > VIGENCIA_VERIFICACION_S:
                return None
            return dict(v)

    # ── inicio del ciclo ────────────────────────────────────────────────
    def unidades_del_inicio(self, crudas) -> list:
        """Unidades válidas del cuerpo de /cycle/start, en orden y sin
        repetir; las inválidas se descartan con aviso en el log (el inicio
        nunca se rechaza por el laboratorio)."""
        if not isinstance(crudas, list):
            return []
        unidades, vistos = [], set()
        for c in crudas[:MAX_UNIDADES]:
            identificador, motivo = ident.analizar(c, self.config.prefijos)
            if motivo is not None or identificador in vistos:
                logger.warning("Laboratorio: unidad descartada del inicio (%s)",
                               motivo or "repetida")
                continue
            vistos.add(identificador)
            unidades.append(envio.unidad(identificador, len(unidades) + 1,
                                         self.verificacion_de(identificador)))
        return unidades

    def registrar_inicio(self, crudas) -> int:
        """Inicio aceptado: deja las unidades a la espera de la fila del
        ciclo. Devuelve cuántas unidades quedaron. Nunca lanza."""
        try:
            if not self.habilitado:
                return 0
            unidades = self.unidades_del_inicio(crudas)
            if not unidades:
                return 0      # DECISIÓN SIN CONFIRMAR: un ciclo sin unidades no se envía
            with self._lock:
                if self._pendiente is not None:
                    logger.warning("Laboratorio: un inicio pendiente sin enlazar se reemplaza")
                self._pendiente = {"desde": self._ahora(), "t": self._reloj(),
                                   "unidades": unidades}
            self._despertar.set()
            logger.info("Laboratorio: inicio con %d unidad(es) a la espera del ciclo",
                        len(unidades))
            return len(unidades)
        except Exception:
            logger.exception("Laboratorio: no se pudo registrar el inicio")
            return 0

    def _db(self):
        try:
            return self._obtener_db()
        except Exception:
            return None

    def enlazar_pendiente(self) -> None:
        with self._lock:
            pendiente = self._pendiente
        if pendiente is None:
            return
        if self._reloj() - pendiente["t"] > PLAZO_ENLACE_S:
            logger.warning("Laboratorio: el inicio con %d unidad(es) no llegó a un ciclo en la "
                           "base; no se envía", len(pendiente["unidades"]))
            with self._lock:
                if self._pendiente is pendiente:
                    self._pendiente = None
            return
        db = self._db()
        if db is None:
            return
        try:
            filas = [_fila(f) for f in db.get_ciclos_recientes(10)]
        except Exception:
            logger.exception("Laboratorio: no se pudo leer la base para enlazar el ciclo")
            return
        limite = pendiente["desde"] - timedelta(seconds=TOLERANCIA_INICIO_S)
        enlazados = self._cola.ids_enlazados()
        candidatas = [f for f in filas if f and f.get("id") not in enlazados
                      and (_hora(f.get("fecha_inicio")) or datetime.min) >= limite]
        if not candidatas:
            return
        fila = min(candidatas, key=lambda f: f["id"])
        with self._lock:
            if self._pendiente is pendiente:
                self._pendiente = None
        self._cola.abrir_ciclo(fila["id"], fila["numero_ciclo"], pendiente["unidades"])
        logger.info("Laboratorio: unidades enlazadas al ciclo %s", fila["numero_ciclo"])
        self._revisar_fila(fila, pendiente["unidades"])

    def _revisar_fila(self, fila: dict, unidades: list) -> None:
        cerrado = bool(fila.get("fecha_fin"))
        cuerpo = envio.cuerpo_ciclo(fila, unidades, cerrado)
        if cuerpo is None:
            logger.warning("Laboratorio: el ciclo %s no tiene horas legibles; no se envía",
                           fila.get("numero_ciclo"))
            self._cola.cerrar_ciclo(fila["id"])
            return
        self._cola.encolar(fila["numero_ciclo"], fila["id"], cuerpo)
        if cerrado:
            self._cola.cerrar_ciclo(fila["id"])
            logger.info("Laboratorio: ciclo %s cerrado (%s); envío final en cola",
                        fila["numero_ciclo"], cuerpo["resultado"])
        self._despertar.set()

    def revisar_abiertos(self) -> None:
        abiertos = self._cola.abiertos()
        if not abiertos:
            return
        db = self._db()
        if db is None:
            return
        for a in abiertos:
            try:
                fila = _fila(db.get_ciclo(a["id_ciclo"]))
            except Exception:
                logger.exception("Laboratorio: no se pudo leer el ciclo %s", a.get("numero_ciclo"))
                continue
            if fila is None:
                continue
            if fila.get("fecha_fin"):
                self._revisar_fila(fila, a.get("unidades") or [])

    # ── envíos ──────────────────────────────────────────────────────────
    def enviar_cola(self) -> None:
        """Envía en orden mientras el servidor responda; para al primer fallo
        (espera creciente)."""
        while not self._detener.is_set():
            if self._reloj() < self._proximo_envio:
                return
            entradas = self._cola.entradas()
            if not entradas:
                return
            e = entradas[0]
            numero, cuerpo = e["numero_ciclo"], e["cuerpo"]
            try:
                r = self._cliente.enviar_ciclo(numero, cuerpo)
            except SinConexion as exc:
                logger.info("Laboratorio: envío del ciclo %s sin conexión (%s)", numero, exc.motivo)
                self._contacto(False)
                self._reintentar_despues(numero, cuerpo)
                return
            except Exception:
                logger.exception("Laboratorio: error inesperado al enviar el ciclo %s", numero)
                self._reintentar_despues(numero, cuerpo)
                return
            if 200 <= r.status < 300:
                self._contacto(True)
                self._cola.enviado(numero, cuerpo)
                self._espera = ESPERA_MIN_S
                logger.info("Laboratorio: ciclo %s enviado (%s, %s)", numero, cuerpo.get("resultado"),
                            r.status)
                continue
            if r.status in (409, 422):
                self._contacto(True)
                detalle = r.datos.get("detail") if isinstance(r.datos, dict) else ""
                self._cola.rechazado(numero, cuerpo, r.status, str(detalle or ""))
                logger.warning("Laboratorio: el servidor rechazó el ciclo %s (%s): %s",
                               numero, r.status, detalle)
                continue
            if r.status in (401, 403):
                logger.warning("Laboratorio: autenticación rechazada (%s); se reintenta más tarde",
                               r.status)
            else:
                logger.warning("Laboratorio: envío del ciclo %s respondió %s", numero, r.status)
            self._contacto(False, r.status)
            self._reintentar_despues(numero, cuerpo)
            return

    def _reintentar_despues(self, numero, cuerpo) -> None:
        self._cola.fallido(numero, cuerpo)
        self._proximo_envio = self._reloj() + self._espera
        self._espera = min(self._espera * 2, ESPERA_MAX_S)

    def sondear_estado(self) -> None:
        try:
            r = self._cliente.estado()
        except SinConexion:
            self._contacto(False)
            return
        except Exception:
            logger.exception("Laboratorio: error inesperado al consultar el estado")
            self._contacto(False)
            return
        self._contacto(r.status == 200, r.status)
        if r.status == 200:
            # vuelve la red: no esperar al plazo del reintento
            self._proximo_envio = min(self._proximo_envio, self._reloj())

    # ── hilo ────────────────────────────────────────────────────────────
    def paso(self) -> None:
        """Una vuelta del trabajador (las pruebas la llaman directo)."""
        ahora = self._reloj()
        self.enlazar_pendiente()
        if ahora >= self._proximo_abiertos:
            self._proximo_abiertos = ahora + REVISAR_ABIERTOS_CADA_S
            self.revisar_abiertos()
        if ahora >= self._proximo_estado:
            self._proximo_estado = ahora + self.config.estado_cada_s
            self.sondear_estado()
        self.enviar_cola()

    def _bucle(self) -> None:
        while not self._detener.is_set():
            try:
                self.paso()
            except Exception:
                logger.exception("Laboratorio: error en el trabajador")
            self._despertar.wait(PERIODO_HILO_S)
            self._despertar.clear()

    def iniciar(self) -> None:
        if not self.habilitado or self._hilo is not None:
            return
        self._hilo = threading.Thread(target=self._bucle, name="laboratorio", daemon=True)
        self._hilo.start()
        logger.info("Laboratorio: conexión habilitada con %s (equipo %s, prefijos %s)",
                    self.config.url, self.config.equipo, ",".join(self.config.prefijos))

    def detener(self) -> None:
        self._detener.set()
        self._despertar.set()
        if self._hilo is not None:
            self._hilo.join(timeout=5)
