# ui_qml/controllers/reasignacion_controller.py
#
# OPCIONES > Opciones avanzadas = reasignación de entradas y salidas (R8,
# tanda 8, D8-5.12; planeacion_opciones.md v4 R-03 y OPC-03). Sin mockup
# aprobado: sigue el estilo de Entradas / Salidas.
#
# Tabla función / puerto actual / puerto nuevo / tipo / crítica. Los cambios se
# eligen aquí y se envían juntos; la UI marca los conflictos que ya ve, pero el
# backend es la autoridad (rol, estado, conflictos, puertos inexistentes,
# confirmaciones y reautenticación; 403/409/422/428/429). Aplicar reinicia el
# control (el backend se relanza): la pantalla lo anuncia y vuelve a cargar.
#
# FASE 6 (AJUSTES 2026-11-02, P1): aplicar, restaurar fábrica y verificar son
# operaciones críticas asíncronas SIN optimismo (OperacionCritica) que
# bloquean la navegación hasta la respuesta o el plazo. Nada se da por bueno
# sin un 200 o sin una relectura de GET /io/assignment que coincida; sin
# respuesta queda «sin confirmar» y se relee. `reiniciando` solo se activa con
# la confirmación. Los slots devuelven True = enviado (el desenlace llega por
# `operacionResuelta(clave, estado, mensaje)`) y False = rechazo local.

import logging

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import qmlRegisterType

from autoclave.cliente.session_manager import SessionManager
from autoclave.ui_qml import sesion_backend
from autoclave.ui_qml.cambio_optimista import SIN_LECTURA
from autoclave.ui_qml.controllers.composicion_controller import clave_de_funcion
from autoclave.ui_qml.operacion_critica import CONFIRMADA, SIN_CONFIRMAR, OperacionCritica

logger = logging.getLogger(__name__)

# Código del backend -> clave del catálogo (reasignacion.*). Tanda 24 (RSB-04):
# todo lo que pueden emitir /io/assignment, /factory y /verify (los propios de
# la reasignación llegan por sesion_backend.codigos_conocidos); el genérico
# queda solo para lo desconocido (lo vigila tests/test_t24_codigos_reasignacion.py).
_MENSAJES = {
    # validación de la asignación (422)
    "conflicto": "reasignacion.err_conflicto",
    "puerto_inexistente": "reasignacion.err_puerto_inexistente",
    "sin_puerto_habilitada": "reasignacion.err_sin_puerto_habilitada",
    "funcion_desconocida": "reasignacion.err_funcion_desconocida",
    "fabrica_invalida": "reasignacion.err_fabrica_invalida",
    "asignacion_invalida": "reasignacion.err_asignacion_invalida",
    "archivo_ilegible": "reasignacion.err_archivo",
    "archivo_invalido": "reasignacion.err_archivo",
    "puerto_sin_calibracion": "reasignacion.err_puerto_sin_calibracion",
    "sin_cambios": "reasignacion.err_sin_cambios",
    "validacion": "reasignacion.err_validacion",
    # confirmaciones (428/422)
    "confirmacion_requerida": "reasignacion.err_confirmacion_requerida",
    "confirmacion_reforzada": "reasignacion.err_confirmacion_reforzada",
    "nombre_no_coincide": "reasignacion.err_nombre",
    # sesión y reautenticación (401/403/429)
    "reautenticacion_fallida": "reasignacion.err_clave",
    "reautenticacion_requerida": "reasignacion.err_clave_requerida",
    "usuario_bloqueado": "reasignacion.err_bloqueado",
    "rol_sin_permiso": "reasignacion.err_rol",
    "sesion_invalida": "sesion.sesion_invalida",
    "clave_pendiente": "sesion.clave_pendiente",
    # estado del equipo (409; con `motivo` se muestra el motivo, ver _texto_rechazo)
    "estado_no_permitido": "reasignacion.err_estado",
    "configuracion_invalida": "reasignacion.err_configuracion_invalida",
    "configuracion_bloqueada": "reasignacion.err_configuracion_bloqueada",
    # guardado y reinicio
    "no_se_pudo_guardar": "reasignacion.err_guardar",
    "reinicio_en_curso": "reasignacion.err_reinicio_en_curso",
    "reinicio_pendiente": "reasignacion.err_reinicio_pendiente",
    # verificación (422/409)
    "no_pendiente": "reasignacion.err_no_pendiente",
    "sin_cambio_observado": "reasignacion.falta_sin_cambio_observado",
    "sin_prueba_de_salida": "reasignacion.falta_sin_prueba_de_salida",
    "sin_lectura": "reasignacion.falta_sin_lectura",
    "error": "reasignacion.falta_error",
    sesion_backend.BACKEND_NO_RESPONDE: "reasignacion.err_sin_respuesta",
}
# Motivos de 409 estado_no_permitido / GET "motivo" (RSB-02: solo estos cuatro)
_MOTIVOS = {"ciclo", "estado", "modo_prueba", "apagando"}
# Lo que falta para verificar (GET verificacion.funciones[].falta)
_FALTAS = {"sin_cambio_observado", "sin_prueba_de_salida", "sin_lectura",
           "puerto_sin_calibracion", "error"}
_ESTADOS_VERIF = {"pendiente", "trama_presente", "sin_respuesta", "verificada"}

# FASE 6: claves de las operaciones críticas y sus plazos (s)
OP_APLICAR, OP_FABRICA, OP_VERIFICAR = "aplicar", "fabrica", "verificar"
GRUPO_OPERACIONES = "reasignacion"   # MAYOR-1: las tres se excluyen entre sí
PLAZO_REINICIO_S = 30.0          # aplicar y restaurar fábrica
PLAZO_VERIFICAR_S = 10.0
_MSG_NO_COINCIDE = "reasignacion.err_sin_respuesta"


def conciliar_aplicar(leido, cambios: dict):
    """Relectura tras «sin respuesta» de POST /io/assignment: CONFIRMADA solo
    si cada función pedida quedó guardada en el puerto pedido. Si no coincide
    NO es un rechazo (MAYOR-3, corrección tras revisión): el POST puede seguir
    esperando el lock del backend; queda SIN_CONFIRMAR y un 200 tardío aún se
    procesa."""
    filas = leido.get("filas") if isinstance(leido, dict) else None
    if not isinstance(filas, list) or not cambios:
        return SIN_CONFIRMAR
    guardado = {f.get("funcion"): f.get("puerto_guardado") for f in filas if isinstance(f, dict)}
    if all(f in guardado and guardado[f] == p for f, p in cambios.items()):
        return CONFIRMADA
    return (SIN_CONFIRMAR, _MSG_NO_COINCIDE)


def es_fabrica(leido) -> bool:
    """La lectura muestra la asignación de fábrica guardada y sana: sin
    cambios guardados, cada puerto guardado igual al de fábrica y sin
    error_archivo (con el archivo dañado el backend devuelve la de fábrica)."""
    filas = leido.get("filas") if isinstance(leido, dict) else None
    if not isinstance(filas, list) or leido.get("error_archivo"):
        return False
    return (not leido.get("cambios_guardados")
            and all(f.get("puerto_guardado") == f.get("puerto_fabrica")
                    for f in filas if isinstance(f, dict)))


def conciliar_fabrica(leido, antes=None):
    """Relectura tras «sin respuesta» de /factory. MAYOR-2 (corrección tras
    revisión): la relectura solo prueba algo si ANTES no se cumplía ya la
    condición de fábrica; con el archivo dañado, un reinicio pendiente o la
    fábrica ya guardada (`antes`, lo mostrado al pedir) queda SIN_CONFIRMAR.
    `antes` None = no se sabe: SIN_CONFIRMAR. Lo que no coincide tampoco es
    un rechazo (MAYOR-3): SIN_CONFIRMAR."""
    filas = leido.get("filas") if isinstance(leido, dict) else None
    if not isinstance(filas, list):
        return SIN_CONFIRMAR
    if (not isinstance(antes, dict) or not antes or antes.get("error_archivo")
            or antes.get("reinicio_pendiente") is True or es_fabrica(antes)):
        return (SIN_CONFIRMAR, _MSG_NO_COINCIDE)
    if es_fabrica(leido):
        return CONFIRMADA
    return (SIN_CONFIRMAR, _MSG_NO_COINCIDE)


def conciliar_verificar(leido, funcion: str):
    """Relectura tras «sin respuesta» de /verify: CONFIRMADA solo si la
    función figura verificada; si no, SIN_CONFIRMAR (MAYOR-3)."""
    v = leido.get("verificacion") if isinstance(leido, dict) else None
    funciones = v.get("funciones") if isinstance(v, dict) else None
    if not isinstance(funciones, dict):
        return SIN_CONFIRMAR
    dato = funciones.get(funcion)
    estado = dato.get("estado") if isinstance(dato, dict) else dato
    return CONFIRMADA if estado == "verificada" else (SIN_CONFIRMAR, _MSG_NO_COINCIDE)


def mensaje_de(causa: str) -> str:
    return _MENSAJES.get(causa, "reasignacion.err_generico")


def _texto_rechazo(r) -> str:
    """Clave del catálogo para un rechazo: el motivo concreto de un 409
    estado_no_permitido (ciclo, modo prueba...) o el texto de su código."""
    datos = r.datos if isinstance(getattr(r, "datos", None), dict) else {}
    if r.causa == "estado_no_permitido" and datos.get("motivo") in _MOTIVOS:
        return f"reasignacion.motivo_{datos['motivo']}"
    return mensaje_de(r.causa)


def tipo_visible(fila: dict) -> str:
    """Tanda 24 (RSB-08): tipo que se muestra en Reasignación. «RTD» para las
    funciones del grupo de temperatura y «AI» para las de presión; DI y DO
    sin cambio. Solo presentación: el tipo interno sigue siendo "AI"."""
    return _PREFIJO_TIPO.get(grupo_de(fila), fila.get("tipo", ""))


def lectura_visible(valor, temperatura: bool) -> str:
    """RSB-07: «101.3 kPa» / «25.5 °C»; "" sin lectura válida."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return ""
    return f"{float(valor):.1f} {'°C' if temperatura else 'kPa'}"


# Tanda 23 (AIN-01/02, AIN-R1): grupos de puertos y su prefijo visible.
# RTD 01-06 (temperatura) y AI 01-16 (presión) comparten números: todo se
# compara por grupo, nunca por tipo "AI".
GRUPOS = ("DI", "DO", "AI_TEMP", "AI_PRES")
_PREFIJO = {"DI": "DI", "DO": "DO", "AI_TEMP": "RTD", "AI_PRES": "AI"}
# RSB-08: el tipo visible de cada grupo (el mismo texto que el prefijo)
_PREFIJO_TIPO = _PREFIJO


def grupo_de(fila: dict) -> str:
    """Grupo de una fila de /io/assignment ("grupo"; si falta, del tipo y de
    "temperatura")."""
    g = fila.get("grupo")
    if g in GRUPOS:
        return g
    tipo = fila.get("tipo", "")
    if tipo != "AI":
        return tipo
    return "AI_TEMP" if fila.get("temperatura") else "AI_PRES"


def etiqueta(grupo: str, puerto) -> str:
    """"DO 04", "RTD 01", "AI 09", como en Entradas / Salidas (igual que
    asignacion_io.etiqueta_grupo). `grupo` "AI" (sin grupo) se muestra «AI»."""
    try:
        return f"{_PREFIJO.get(grupo, grupo)} {int(puerto):02d}"
    except (TypeError, ValueError):
        return ""


# SPU-01 (10-dic): «Sin puerto». En `pendientes` se publica esta marca (la
# pantalla la traduce) y `elegirPuerto(funcion, PUERTO_NINGUNO)` la pide.
_SALIDAS_VAPOR_FUENTE = frozenset({"vapor_caldera", "vapor_generador"})


def aio_base(clave: str) -> str:
    """Nombre sin el prefijo «TIPO:» de una clave de función."""
    return str(clave).rpartition(":")[2]


MARCA_SIN_PUERTO = "-"
PUERTO_NINGUNO = 0


def conflictos(ocupados: dict, filas: list, pendientes: dict) -> list:
    """Conflictos que la UI ya ve: dos funciones en el mismo puerto DEL MISMO
    GRUPO tras aplicar `pendientes` ({funcion: puerto}) sobre la asignación
    guardada (`ocupados` {grupo: {"puerto": funcion}}, incluye las no
    habilitadas). Lista de {funcion, otra, tipo, grupo, puerto}. El backend
    vuelve a validar."""
    grupo_fila = {f["funcion"]: grupo_de(f) for f in filas}
    tipo_de = {f["funcion"]: f["tipo"] for f in filas}
    salida = []
    for grupo in GRUPOS:
        por_puerto: dict[int, list] = {}
        for puerto, funcion in (ocupados.get(grupo) or {}).items():
            if funcion in pendientes:
                continue
            try:
                por_puerto.setdefault(int(puerto), []).append(funcion)
            except (TypeError, ValueError):
                continue
        for funcion, puerto in pendientes.items():
            if puerto is None:
                continue                   # SPU-01: sin puerto no ocupa
            if grupo_fila.get(funcion) == grupo:
                por_puerto.setdefault(int(puerto), []).append(funcion)
        for puerto, funciones in sorted(por_puerto.items()):
            if len(funciones) > 1:
                movida = next((f for f in funciones if f in pendientes), funciones[0])
                otra = next(f for f in funciones if f != movida)
                salida.append({"funcion": movida, "otra": otra,
                               "tipo": tipo_de.get(movida, grupo if grupo in ("DI", "DO") else "AI"),
                               "grupo": grupo, "puerto": puerto})
    return salida


def _cancelar_al_destruir(sesion, ident):
    return lambda *_: sesion_backend.cancelar_envios(sesion, ident)


class ReasignacionController(QObject):
    datosChanged = Signal()
    pendientesChanged = Signal()
    mensajeChanged = Signal()
    reiniciandoChanged = Signal()
    cargandoChanged = Signal()
    operacionEnCursoChanged = Signal()
    operacionResuelta = Signal(str, str, str)   # clave, estado final, clave i18n
    recomendarCalibracionChanged = Signal()

    def __init__(self, parent=None, sesion=None):
        super().__init__(parent)
        self._sesion = sesion
        self._d: dict = {}
        self._pendientes: dict[str, int | None] = {}
        self._nombres: dict[str, str] = {}
        self._mensaje = ""
        self._reiniciando = False
        self._gen = 0
        self._cargando = False
        self._respuesta_ok: dict[int, dict] = {}   # datos del 200 por id de operación
        self._recomendar_cal: list[str] = []       # CMP-16: funciones analógicas movidas
        self._op = OperacionCritica(self, self._s)
        self._op.operacionEnCursoChanged.connect(self.operacionEnCursoChanged)
        self._op.operacionResuelta.connect(self._al_resolver)
        self.destroyed.connect(_cancelar_al_destruir(sesion, id(self)))

    @Property(bool, notify=cargandoChanged)
    def cargando(self) -> bool:
        """Lectura de /io/assignment en vuelo."""
        return self._cargando

    # ── operaciones críticas (FASE 6) ─────────────────────────────────
    @Property(bool, notify=operacionEnCursoChanged)
    def operacionEnCurso(self) -> bool:
        return self._op.en_curso()

    @Slot(str, result=str)
    def estadoDe(self, clave: str) -> str:
        """inactiva | enviando | verificando de la operación `clave`."""
        return self._op.estado(clave)

    def _fijar_cargando(self, v: bool) -> None:
        if v != self._cargando:
            self._cargando = v
            self.cargandoChanged.emit()

    def _s(self):
        return self._sesion or sesion_backend.ventana()

    def _fijar_mensaje(self, clave: str) -> None:
        if clave != self._mensaje:
            self._mensaje = clave
            self.mensajeChanged.emit()

    # ── carga ─────────────────────────────────────────────────────────
    @Slot()
    def cargar(self) -> None:
        self._gen += 1
        gen = self._gen
        self._fijar_cargando(True)
        sesion_backend.enviar_async(self._s(), "GET", "/io/assignment", None,
                                    lambda r: self._al_cargar(r, gen), dueno=self)

    def _al_cargar(self, r, gen: int) -> None:
        if gen != self._gen:
            return                         # una lectura posterior manda
        self._fijar_cargando(False)
        if r.ok and isinstance(r.datos, dict):
            if self._reiniciando:
                self._reiniciando = False
                self.reiniciandoChanged.emit()
                self._fijar_mensaje("")
            self._aplicar_lectura(r.datos)
            return
        if not self._reiniciando:
            self._d = {}
            self._fijar_mensaje(_texto_rechazo(r))
        self.datosChanged.emit()

    def _aplicar_lectura(self, datos: dict) -> None:
        """Lo vigente del backend a la vista (no toca `reiniciando`)."""
        self._d = datos
        if not self._op.en_curso():
            # un cambio pendiente que ya rige deja de serlo (no durante un
            # envío: los cambios pedidos se conservan hasta el desenlace)
            guardado = {f["funcion"]: f.get("puerto_guardado") for f in self.filas}
            antes = dict(self._pendientes)
            self._pendientes = {f: p for f, p in self._pendientes.items()
                                if f in guardado and guardado[f] != p}
            if self._pendientes != antes:
                self.pendientesChanged.emit()
        self.datosChanged.emit()

    def _releer(self, al_leido) -> None:
        """Relectura de una operación crítica: GET /io/assignment ->
        al_leido(datos) o al_leido(SIN_LECTURA). Una lectura anterior ya no
        pisa la vista; un fallo no borra la tabla."""
        self._gen += 1
        gen = self._gen

        def leido(r):
            if r.ok and isinstance(r.datos, dict):
                if gen == self._gen:
                    self._aplicar_lectura(r.datos)
                al_leido(r.datos)
            else:
                al_leido(SIN_LECTURA)
        sesion_backend.enviar_async(self._s(), "GET", "/io/assignment", None, leido, dueno=self)

    # ── propiedades de la tabla ───────────────────────────────────────
    @Property("QVariantList", notify=datosChanged)
    def filas(self) -> list:
        f = self._d.get("filas")
        if not isinstance(f, list):
            return []
        # RSB-08: "tipo_visible" («RTD» en las temperaturas); "tipo" sigue
        # siendo el interno ("AI") para todo lo que compara
        return [{**x, "tipo_visible": tipo_visible(x)} for x in f if isinstance(x, dict)]

    @Property(bool, notify=datosChanged)
    def cargado(self) -> bool:
        return bool(self._d)

    @Property(bool, notify=datosChanged)
    def editable(self) -> bool:
        return self._d.get("editable") is True and not self._reiniciando

    @Property(str, notify=datosChanged)
    def motivo(self) -> str:
        """Clave del catálogo con el motivo por el que no se puede editar."""
        m = self._d.get("motivo") or ""
        return f"reasignacion.motivo_{m}" if m in _MOTIVOS else ""

    @Property(bool, notify=datosChanged)
    def avisoCamara(self) -> bool:
        """RSB-03: aviso no bloqueante en los diálogos de Aplicar y Restaurar
        fábrica. Sin el campo (backend anterior o respuesta rara), True: falla
        hacia mostrar el aviso."""
        return self._d.get("aviso_camara") is not False

    @Property(bool, notify=pendientesChanged)
    def avisoVapor(self) -> bool:
        """SPU-01 (revisión SAF-01): lo pedido deja sin puerto una salida de
        vapor de fuente; el diálogo pide confirmar que su válvula ya no está
        cableada en ese relé (otra función podría tomarlo y abrir vapor)."""
        return any(p is None and aio_base(f) in _SALIDAS_VAPOR_FUENTE
                   for f, p in self._pendientes.items())

    @Property(bool, notify=datosChanged)
    def reinicioPendiente(self) -> bool:
        return self._d.get("reinicio_pendiente") is True

    @Property(bool, notify=datosChanged)
    def bloqueado(self) -> bool:
        return bool(self._d.get("bloqueo")) or bool(self._d.get("error_archivo"))

    @Property(bool, notify=datosChanged)
    def hayCambiosGuardados(self) -> bool:
        return bool(self._d.get("cambios_guardados"))

    @Property("QVariantList", notify=datosChanged)
    def verificacion(self) -> list:
        """[{funcion, i18n, tipo, tipoVisible, estado, falta, puerto, pendiente,
        reforzada, lectura}] de las funciones reasignadas en el último arranque.
        estado: pendiente | trama_presente | sin_respuesta | verificada. falta:
        clave del catálogo con lo que falta para que el ingeniero la pueda
        verificar ("" = nada). lectura (RSB-07): la lectura actual de una
        analógica («101.3 kPa»), "" sin lectura válida."""
        v = self._d.get("verificacion") or {}
        funciones = v.get("funciones") if isinstance(v, dict) else None
        if not isinstance(funciones, dict):
            return []
        pendientes = set(self._d.get("pendientes") or [])
        por_funcion = {f["funcion"]: f for f in self.filas}
        salida = []
        for funcion, dato in sorted(funciones.items()):
            dato = dato if isinstance(dato, dict) else {"estado": dato}
            estado = str(dato.get("estado") or "pendiente")
            falta = str(dato.get("falta") or "")
            fila = por_funcion.get(funcion, {})
            salida.append({"funcion": funcion, "i18n": fila.get("i18n", ""),
                           "tipo": fila.get("tipo", ""),
                           "tipoVisible": tipo_visible(fila) if fila else "",
                           "lectura": lectura_visible(dato.get("lectura"), bool(fila.get("temperatura"))),
                           "estado": estado if estado in _ESTADOS_VERIF else "pendiente",
                           "falta": f"reasignacion.falta_{falta}" if falta in _FALTAS else "",
                           "puerto": fila.get("id_actual", ""),
                           "pendiente": funcion in pendientes,
                           "reforzada": bool(fila.get("reforzada"))})
        return salida

    @Property(int, notify=datosChanged)
    def cantidadSinVerificar(self) -> int:
        return len([f for f in (self._d.get("pendientes") or []) if isinstance(f, str)])

    # ── cambios pendientes ────────────────────────────────────────────
    def _fila(self, funcion: str) -> dict:
        return next((f for f in self.filas if f["funcion"] == funcion), {})

    @Slot(str, result="QVariantList")
    def puertosPara(self, funcion: str) -> list:
        """Puertos que admite la función: [{puerto, etiqueta, ocupadoPor,
        actual, fabrica}]. ocupadoPor es la clave i18n de la otra función."""
        fila = self._fila(funcion)
        if not fila:
            return []
        puertos = self._d.get("puertos") or {}
        # Tanda 23 (AIN-R1): puertos y ocupados del GRUPO de la función
        clave = grupo_de(fila)
        ocupados = dict((self._d.get("ocupados") or {}).get(clave) or {})
        # los pendientes también ocupan (y liberan su puerto guardado)
        for f, p in self._pendientes.items():
            otra = self._fila(f)
            if not otra or grupo_de(otra) != clave:
                continue
            ocupados = {k: v for k, v in ocupados.items() if v != f}
            if p is not None:              # SPU-01: sin puerto libera el suyo
                ocupados[str(p)] = f
        i18n_de = {f["funcion"]: f["i18n"] for f in self.filas}
        elegido = self._pendientes.get(funcion, fila.get("puerto_guardado"))
        salida = []
        if fila.get("sin_puerto_permitido") is True:
            # SPU-01: solo funciones que el equipo no usa (el backend valida)
            salida.append({"puerto": PUERTO_NINGUNO, "etiqueta": "", "sinPuerto": True,
                           "ocupadoPor": "", "actual": elegido is None, "fabrica": False})
        for p in puertos.get(clave) or []:
            otra = ocupados.get(str(p), "")
            otra = "" if otra == funcion else otra
            salida.append({"puerto": int(p), "etiqueta": etiqueta(clave, p), "sinPuerto": False,
                           "ocupadoPor": i18n_de.get(otra, f"reasignacion.funcion_{otra}") if otra else "",
                           "actual": int(p) == elegido,
                           "fabrica": int(p) == fila.get("puerto_fabrica")})
        return salida

    @Slot(str, int)
    def elegirPuerto(self, funcion: str, puerto: int) -> None:
        fila = self._fila(funcion)
        if not fila or not self.editable or self._op.en_curso():
            return
        if puerto == PUERTO_NINGUNO:
            if fila.get("sin_puerto_permitido") is not True:
                return
            puerto = None                  # SPU-01
        if puerto == fila.get("puerto_guardado"):
            self._pendientes.pop(funcion, None)
        else:
            self._pendientes[funcion] = None if puerto is None else int(puerto)
        self._nombres.pop(funcion, None)
        self._fijar_mensaje("")
        self.pendientesChanged.emit()

    # REO-01 (12-dic, pedido de Cristian Cubides): elegir un puerto ocupado
    # pide confirmación y le quita el puerto a la función que lo tenía, para
    # que nunca queden dos funciones en un puerto. La que no está en uso queda
    # «Sin puerto»; la que está en uso toma el puerto anterior de la que se
    # movió (intercambio). Sin puerto anterior al que intercambiar, no hay
    # liberación automática y queda el conflicto de siempre.
    def _puerto_vigente(self, funcion: str):
        fila = self._fila(funcion)
        return self._pendientes.get(funcion, fila.get("puerto_guardado")) if fila else None

    def _ocupante(self, funcion: str, puerto: int) -> str:
        """Función que ocupa hoy `puerto` en el grupo de `funcion` (guardada,
        con los pendientes aplicados, como puertosPara); "" si está libre o es
        la misma."""
        fila = self._fila(funcion)
        if not fila or puerto == PUERTO_NINGUNO:
            return ""
        clave = grupo_de(fila)
        ocupados = dict((self._d.get("ocupados") or {}).get(clave) or {})
        for f, p in self._pendientes.items():
            otra = self._fila(f)
            if not otra or grupo_de(otra) != clave:
                continue
            ocupados = {k: v for k, v in ocupados.items() if v != f}
            if p is not None:
                ocupados[str(p)] = f
        otra = ocupados.get(str(int(puerto)), "")
        return "" if otra == funcion else otra

    def _liberacion(self, funcion: str, puerto: int) -> dict:
        """{otra, accion: "sin_puerto"|"intercambio", puertoOtra} o {}."""
        otra = self._ocupante(funcion, puerto)
        if not otra or not self._fila(otra):
            return {}                      # ocupante desconocido: conflicto visible
        if self._fila(otra).get("sin_puerto_permitido") is True:
            return {"otra": otra, "accion": "sin_puerto", "puertoOtra": None}
        anterior = self._puerto_vigente(funcion)
        existentes = (self._d.get("puertos") or {}).get(grupo_de(self._fila(funcion))) or []
        if anterior is None or int(anterior) not in [int(p) for p in existentes]:
            # nada que dar a cambio, o un puerto que la composición no tiene
            # (revisión SAF-04a): conflicto visible, como antes
            return {}
        return {"otra": otra, "accion": "intercambio", "puertoOtra": int(anterior)}

    @Slot(str, int, result="QVariantMap")
    def liberacionPara(self, funcion: str, puerto: int) -> dict:
        """Para el diálogo: {i18nOtra, accion, etiquetaOtra} o {} si el puerto
        está libre o no se puede liberar solo."""
        lib = self._liberacion(funcion, puerto)
        if not lib:
            return {}
        fila_otra = self._fila(lib["otra"])
        return {"otra": lib["otra"], "i18nOtra": fila_otra.get("i18n", ""), "accion": lib["accion"],
                "etiquetaOtra": "" if lib["puertoOtra"] is None
                else etiqueta(grupo_de(fila_otra), lib["puertoOtra"])}

    @Slot(str, int, str, str)
    def elegirPuertoLiberando(self, funcion: str, puerto: int, otra: str, accion: str) -> None:
        """elegirPuerto + liberación del ocupante, ya confirmada en pantalla.
        Revisión SAF-04b: si al confirmar el cálculo ya no es el que mostró el
        diálogo (otra sesión aplicó cambios), no se hace nada."""
        fila = self._fila(funcion)
        if not fila or not self.editable or self._op.en_curso():
            return
        lib = self._liberacion(funcion, puerto)
        if not lib or lib["otra"] != otra or lib["accion"] != accion:
            self._fijar_mensaje("reasignacion.liberar_cambio")
            return
        if lib:
            otra, nuevo = lib["otra"], lib["puertoOtra"]
            if nuevo == self._fila(otra).get("puerto_guardado"):
                self._pendientes.pop(otra, None)
            else:
                self._pendientes[otra] = nuevo
            self._nombres.pop(otra, None)
        self.elegirPuerto(funcion, puerto)  # emite pendientesChanged

    @Slot()
    def descartar(self) -> None:
        if self._op.en_curso():
            return                         # lo pedido se conserva hasta el desenlace
        if self._pendientes or self._nombres:
            self._pendientes, self._nombres = {}, {}
            self.pendientesChanged.emit()

    @Property("QVariantMap", notify=pendientesChanged)
    def pendientes(self) -> dict:
        """{funcion: etiqueta del puerto nuevo}; MARCA_SIN_PUERTO si queda sin
        puerto (SPU-01)."""
        grupo_fila = {f["funcion"]: grupo_de(f) for f in self.filas}
        return {f: (etiqueta(grupo_fila.get(f, ""), p) if p is not None else MARCA_SIN_PUERTO)
                for f, p in self._pendientes.items()}

    @Property(int, notify=pendientesChanged)
    def cantidadCambios(self) -> int:
        return len(self._pendientes)

    @Property("QVariantList", notify=pendientesChanged)
    def conflictos(self) -> list:
        lista = conflictos((self._d.get("ocupados") or {}), self.filas, self._pendientes)
        i18n_de = {f["funcion"]: f["i18n"] for f in self.filas}
        return [{**c, "i18n": i18n_de.get(c["funcion"], ""),
                 "i18nOtra": i18n_de.get(c["otra"], f"reasignacion.funcion_{c['otra']}"),
                 "etiqueta": etiqueta(c["grupo"], c["puerto"])} for c in lista]

    @Property("QVariantList", notify=pendientesChanged)
    def criticasPendientes(self) -> list:
        """Claves i18n de las funciones críticas entre los cambios."""
        return [f["i18n"] for f in self.filas if f["funcion"] in self._pendientes and f.get("critica")]

    @Property("QVariantList", notify=pendientesChanged)
    def reforzadasPendientes(self) -> list:
        """[{funcion, i18n}] que exigen escribir el nombre."""
        return [{"funcion": f["funcion"], "i18n": f["i18n"]} for f in self.filas
                if f["funcion"] in self._pendientes and f.get("reforzada")]

    @Property(bool, notify=pendientesChanged)
    def hayAnalogicas(self) -> bool:
        return any(f["tipo"] == "AI" and self._pendientes.get(f["funcion"]) is not None
                   for f in self.filas)

    @Slot(str, str)
    def fijarNombre(self, funcion: str, texto: str) -> None:
        self._nombres[funcion] = texto

    # ── aplicar / restaurar / verificar (operaciones críticas) ────────
    def _iniciar(self, clave_op: str, ruta: str, cuerpo: dict, plazo_s: float, conciliar) -> bool:
        # una lectura lanzada antes de esta escritura ya no vale
        self._gen += 1
        self._fijar_cargando(False)
        self._fijar_mensaje("")
        self._fijar_recomendar_calibracion([])

        def al_ok(r):
            # MAYOR-1: por operación (id), no por clave: un 200 tardío no pisa
            # la respuesta de la vigente
            self._respuesta_ok[self._op.id_resuelta] = r.datos if isinstance(r.datos, dict) else {}
        # grupo único: aplicar, fábrica y verificar se excluyen entre sí, así
        # que un 200 tardío de una con otra en vuelo solo se registra y relee
        return self._op.iniciar(clave_op, "POST", ruta, cuerpo, plazo_s=plazo_s, al_ok=al_ok,
                                al_rechazo=_texto_rechazo, releer=self._releer,
                                conciliar=conciliar, bloquea_navegacion=True,
                                grupo=GRUPO_OPERACIONES)

    def _al_resolver(self, clave_op: str, estado: str, mensaje: str) -> None:
        self._gen += 1                     # nada anterior al desenlace pisa la vista
        datos = self._respuesta_ok.pop(self._op.id_resuelta, None)
        if estado == CONFIRMADA:
            if clave_op == OP_VERIFICAR:
                self._fijar_mensaje("reasignacion.verificada_ok")
                self.cargar()
            else:
                self._confirmar_guardado(datos)
        else:
            self._fijar_mensaje(mensaje or _MSG_NO_COINCIDE)
            if clave_op != OP_VERIFICAR:
                self._nombres = {}
            # se muestra lo real; si no hay lectura, se conserva el motivo
            self._releer(lambda _leido: None)
        self.operacionResuelta.emit(clave_op, estado, mensaje)

    def _confirmar_guardado(self, datos) -> None:
        """Guardado confirmado (200 o relectura que coincide): flujo de
        reinicio de siempre. Sin el cuerpo del 200 (confirmado por relectura)
        el reinicio se da por pedido salvo que el backend diga que no hay."""
        self._pendientes, self._nombres = {}, {}
        self.pendientesChanged.emit()
        # CMP-16: la calibración viaja con la función; solo se recomienda recalibrar
        movidas = (datos or {}).get("recomendar_calibracion")
        self._fijar_recomendar_calibracion([f for f in movidas if isinstance(f, str)]
                                           if isinstance(movidas, list) else [])
        if datos is None:
            reinicio = self._d.get("reinicio_disponible") is not False
        else:
            reinicio = datos.get("reinicio") is True
        if reinicio:
            if not self._reiniciando:
                self._reiniciando = True
                self.reiniciandoChanged.emit()
            self._fijar_mensaje("reasignacion.reiniciando")
        else:
            self._fijar_mensaje("reasignacion.guardado_sin_reinicio")
        self.datosChanged.emit()

    @Slot(str, result=bool)
    def aplicar(self, clave: str) -> bool:
        if self._op.en_curso():
            return False                   # una operación a la vez: sin segundo envío
        if not self._pendientes:
            self._fijar_mensaje("reasignacion.err_sin_cambios")
            return False
        if self.conflictos:
            self._fijar_mensaje("reasignacion.err_conflicto")
            return False
        cambios = dict(self._pendientes)
        return self._iniciar(OP_APLICAR, "/io/assignment",
                             {"cambios": cambios, "clave": clave, "confirmar": True,
                              "nombres": dict(self._nombres)},
                             PLAZO_REINICIO_S, lambda leido: conciliar_aplicar(leido, cambios))

    @Slot(str, str, str, result=bool)
    def verificar(self, funcion: str, clave: str, nombre: str) -> bool:
        """El ingeniero da por verificada una función reasignada. El backend
        exige la evidencia (cambio observado, prueba de salida o, en una
        analógica, lectura válida en el puerto nuevo: RSB-07)."""
        if self._op.en_curso():
            return False
        return self._iniciar(OP_VERIFICAR, "/io/assignment/verify",
                             {"funcion": funcion, "clave": clave, "nombre": nombre},
                             PLAZO_VERIFICAR_S, lambda leido: conciliar_verificar(leido, funcion))

    @Slot(str, result=bool)
    def restaurarFabrica(self, clave: str) -> bool:
        if self._op.en_curso():
            return False
        antes = dict(self._d)              # MAYOR-2: lo que regía al pedir
        return self._iniciar(OP_FABRICA, "/io/assignment/factory",
                             {"clave": clave, "confirmar": True},
                             PLAZO_REINICIO_S, lambda leido: conciliar_fabrica(leido, antes))

    @Property(bool, notify=reiniciandoChanged)
    def reiniciando(self) -> bool:
        return self._reiniciando

    @Property(str, constant=True)
    def usuario(self) -> str:
        u = SessionManager.current_user() or {}
        return str(u.get("usuario") or u.get("nombre") or "")

    @Property(str, notify=mensajeChanged)
    def mensaje(self) -> str:
        return self._mensaje

    @Slot()
    def limpiarMensaje(self) -> None:
        self._fijar_mensaje("")
        self._fijar_recomendar_calibracion([])

    # ── CMP-16: aviso de calibración (no bloquea nada) ────────────────
    def _nombre_funcion(self, funcion: str) -> dict:
        fila = self._fila(funcion)
        return {"funcion": funcion, "i18n": fila.get("i18n") or clave_de_funcion(funcion)}

    def _fijar_recomendar_calibracion(self, funciones: list) -> None:
        nuevas = [self._nombre_funcion(f) for f in funciones]
        if nuevas != self._recomendar_cal:
            self._recomendar_cal = nuevas
            self.recomendarCalibracionChanged.emit()

    @Property("QVariantList", notify=recomendarCalibracionChanged)
    def recomendarCalibracion(self) -> list:
        """[{funcion, i18n}] de las funciones analógicas que el último 200
        movió de puerto (`recomendar_calibracion`): el mensaje de resultado
        recomienda calibrarlas."""
        return self._recomendar_cal

    @Property("QVariantList", notify=pendientesChanged)
    def analogicasPendientes(self) -> list:
        """[{funcion, i18n}] de las funciones analógicas (RTD o AI) entre los
        cambios pendientes, para el aviso de calibración del diálogo de Aplicar."""
        return [{"funcion": f["funcion"], "i18n": f["i18n"]} for f in self.filas
                if f["tipo"] == "AI" and self._pendientes.get(f["funcion"]) is not None]


qmlRegisterType(ReasignacionController, "Autoclave.Controllers", 1, 0, "ReasignacionController")
