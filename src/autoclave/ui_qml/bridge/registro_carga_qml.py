# ui_qml/bridge/registro_carga_qml.py
#
# Registro de la carga con lector (RCB-01, RCB-02, RCB-09; 19-nov). Puente de
# la ventana «Carga del ciclo» de Preciclo, solo en la pantalla de carga
# (puerta 1). La lógica está en ui_qml/domain/registro_carga.BorradorCarga;
# aquí solo el catálogo (GET /carga/catalogo?activos=true, fuera del hilo de
# la GUI, al abrir la ventana), las propiedades para QML y los avisos.
#
# - `leer(texto)`: una lectura del lector (HID con Enter; el QML solo la
#   entrega con la ventana abierta). `leerManual(texto)`: la del teclado en
#   pantalla, marcada «manual» (RCB-01.4).
# - El borrador vive solo en memoria (RCB-02.5): se limpia al iniciar el
#   ciclo con éxito (ComandoIniciarCiclo), con «Vaciar» y al entrar en standby.
# - `requerida`: el programa seleccionado exige la carga y falta (RCB-09.1);
#   se lee de los parámetros del programa (GET /cycle, caché del UIService).
# - `habilitada` (ajuste 27-nov, pedido de Cristian Cubides): el programa
#   seleccionado tiene `registro_carga_obligatorio` en Sí. Con No el botón
#   «Carga» no aparece en Preciclo y el inicio no envía la carga (el borrador
#   se conserva por si se vuelve a un programa que la registra).
# Nunca envía nada al backend salvo la lectura del catálogo.
#
# LAB (2-dic, Software de laboratorio): con la conexión habilitada en el
# backend (GET /laboratorio/estado da los prefijos), una lectura con prefijo
# de laboratorio es una unidad (validación local en el dominio) y se verifica
# en segundo plano con POST /laboratorio/verificar, en un hilo por lectura:
# varias lecturas seguidas no se esperan entre sí y la lectura nunca espera a
# la red (sin respuesta queda «sin verificar»). Las unidades van en el inicio
# como `laboratorio` ({"borrador_id", "unidades"}); el backend arma el
# resultado de cada una con lo que él verificó. Con el laboratorio
# deshabilitado o sin respuesta del backend, todo queda como en RCB.

import logging
import threading
import time
import uuid

from PySide6.QtCore import Property, QObject, Signal, Slot

from autoclave import i18n
from autoclave.ui_qml.domain import registro_carga as dominio

logger = logging.getLogger(__name__)


def _en_hilo(tarea) -> None:
    threading.Thread(target=tarea, daemon=True, name="catalogo-carga").start()


TIEMPO_VERIFICAR_UI_S = 12.0       # mayor que el tope del backend (10 s)
REFRESCO_LABORATORIO_S = 30.0      # DECISIÓN SIN CONFIRMAR


def _nuevo_borrador_id() -> str:
    return "b-" + uuid.uuid4().hex[:12]


class RegistroCarga(QObject):
    cambiado = Signal()
    avisoChanged = Signal()
    requeridaChanged = Signal()
    habilitadaChanged = Signal()
    laboratorioChanged = Signal()
    _catalogo_recibido = Signal(object)
    _laboratorio_recibido = Signal(object)
    _verificacion_recibida = Signal(str, object)

    def __init__(self, backend_client=None, ui_service=None, parent=None, ejecutar=_en_hilo,
                 t=None):
        super().__init__(parent)
        self._backend = backend_client
        self._ui = ui_service
        self._ejecutar = ejecutar
        self._t = t or (lambda clave, **p: i18n.t(clave, **p))
        self._b = dominio.BorradorCarga()
        self._aviso = ""
        self._aviso_tipo = ""
        self._requerida = False
        self._habilitada = False
        self._catalogo_recibido.connect(self._al_recibir_catalogo)
        # LAB
        self._lab_habilitado = False
        self._lab_conexion = ""          # "conectado" | "sin_conexion" | "autenticacion" | ""
        self._lab_consultado = None      # monotonic de la última consulta
        self._borrador_id = _nuevo_borrador_id()
        self._laboratorio_recibido.connect(self._al_recibir_laboratorio)
        self._verificacion_recibida.connect(self._al_recibir_verificacion)

    # ── catálogo ─────────────────────────────────────────────────────────
    @Slot()
    def actualizarCatalogo(self) -> None:
        """Al abrir la ventana: nombres del catálogo activo. Sin respuesta se
        conserva el catálogo anterior (los códigos quedan «sin catálogo»)."""
        if self._backend is None:
            return
        self.actualizarLaboratorio()

        def tarea():
            try:
                r = self._backend.get("/carga/catalogo", params={"activos": "true"})
                elementos = r.get("elementos") if isinstance(r, dict) else None
            except Exception as e:
                logger.debug("catálogo de carga no disponible: %s", e)
                elementos = None
            self._catalogo_recibido.emit(elementos)

        self._ejecutar(tarea)

    def _al_recibir_catalogo(self, elementos) -> None:
        if isinstance(elementos, list):
            self._b.fijar_catalogo(elementos)
            self.cambiado.emit()

    # ── laboratorio (LAB) ────────────────────────────────────────────────
    @Slot()
    def actualizarLaboratorio(self) -> None:
        """GET /laboratorio/estado fuera del hilo de la GUI (al abrir la
        ventana, cada 10 s con ella abierta y, como mucho cada 30 s, al
        revisar el programa)."""
        if self._backend is None:
            return
        self._lab_consultado = time.monotonic()

        def tarea():
            try:
                datos = self._backend.get("/laboratorio/estado")
            except Exception as e:
                logger.debug("estado del laboratorio no disponible: %s", e)
                datos = None
            self._laboratorio_recibido.emit(datos if isinstance(datos, dict) else None)

        self._ejecutar(tarea)

    def _al_recibir_laboratorio(self, datos) -> None:
        if not isinstance(datos, dict):
            # sin respuesta del backend: se conserva lo último (las lecturas
            # se siguen clasificando igual) y la conexión queda desconocida
            if self._lab_conexion != "":
                self._lab_conexion = ""
                self.laboratorioChanged.emit()
            return
        habilitado = datos.get("habilitado") is True
        prefijos = tuple(p for p in datos.get("prefijos") or [] if isinstance(p, str)) \
            if habilitado else ()
        if datos.get("error_autenticacion") is True:
            conexion = "autenticacion"
        elif datos.get("conectado") is True:
            conexion = "conectado"
        elif datos.get("conectado") is False:
            conexion = "sin_conexion"
        else:
            conexion = ""
        self._lab_habilitado = habilitado
        self._lab_conexion = conexion if habilitado else ""
        self._b.prefijos_lab = prefijos
        self._b.solo_laboratorio = habilitado and not self._habilitada
        self.laboratorioChanged.emit()
        self.cambiado.emit()

    def _verificar(self, identificador: str) -> None:
        borrador_id = self._borrador_id

        def tarea():
            try:
                datos = self._backend.post("/laboratorio/verificar",
                                           {"identificador": identificador,
                                            "borrador_id": borrador_id},
                                           timeout=TIEMPO_VERIFICAR_UI_S)
            except Exception as e:
                logger.info("verificación de %s sin respuesta: %s", identificador, e)
                datos = None
            self._verificacion_recibida.emit(identificador, datos if isinstance(datos, dict) else None)

        self._ejecutar(tarea)

    def _al_recibir_verificacion(self, identificador, datos) -> None:
        if self._b.aplicar_verificacion(identificador, datos):
            self.cambiado.emit()

    @Slot(str)
    def quitarUnidad(self, identificador: str) -> None:
        self._b.quitar_unidad(identificador)
        self._fijar_aviso("", "")
        self.cambiado.emit()

    def laboratorio_para_inicio(self) -> dict | None:
        """`laboratorio` del cuerpo de POST /cycle/start; None sin unidades
        o con el laboratorio deshabilitado."""
        if not self._lab_habilitado:
            return None
        unidades = self._b.unidades_para_inicio()
        if not unidades:
            return None
        return {"borrador_id": self._borrador_id, "unidades": unidades}

    # ── lecturas y acciones ──────────────────────────────────────────────
    @Slot(str)
    def leer(self, texto: str) -> None:
        self._aplicar(self._b.leer(texto))

    @Slot(str)
    def leerManual(self, texto: str) -> None:
        self._aplicar(self._b.leer(texto, manual=True))

    def _aplicar(self, resultado) -> None:
        tipo, clave, params = resultado
        self._fijar_aviso(tipo, self._t(clave, **params))
        self.cambiado.emit()
        self.revisarRequerida()
        for identificador in self._b.tomar_por_verificar():
            if self._backend is None:
                self._b.aplicar_verificacion(identificador, None)
                self.cambiado.emit()
            else:
                self._verificar(identificador)

    @Slot(str)
    def quitarUno(self, codigo: str) -> None:
        self._b.quitar_uno(codigo)
        self._fijar_aviso("", "")
        self.cambiado.emit()
        self.revisarRequerida()

    @Slot()
    def cambiarLote(self) -> None:
        self._b.cambiar_lote()
        self._fijar_aviso("", "")
        self.cambiado.emit()
        self.revisarRequerida()

    @Slot()
    def vaciar(self) -> None:
        self._b.vaciar()
        self._borrador_id = _nuevo_borrador_id()
        self._fijar_aviso("", "")
        self.cambiado.emit()
        self.revisarRequerida()

    @Slot()
    def limpiar(self) -> None:
        """Inicio aceptado o standby: el borrador no pasa a otro ciclo."""
        self.vaciar()

    def seguir_estado(self, estado) -> None:
        """HAZ-RCB-01 (revisión SAF-01): al entrar la máquina en CICLO el
        borrador se vacía aunque la respuesta 200 del inicio no haya llegado
        (plazo vencido, conexión cortada): el backend ya tomó la carga con
        ese inicio y el borrador no debe pasar al ciclo siguiente. Solo en la
        transición: lo que se lea durante el ciclo queda para el próximo."""
        anterior = getattr(self, "_estado_previo", None)
        self._estado_previo = estado
        if estado == "CICLO" and anterior != "CICLO" and not self._b.vacio():
            logger.info("Máquina en CICLO: se vacía el borrador de la carga")
            self.limpiar()

    def para_inicio(self) -> dict | None:
        if not self._habilitada:
            return None
        return self._b.para_inicio()

    def _fijar_aviso(self, tipo: str, texto: str) -> None:
        if (tipo, texto) != (self._aviso_tipo, self._aviso):
            self._aviso_tipo, self._aviso = tipo, texto
            self.avisoChanged.emit()

    @Slot()
    def revisarRequerida(self) -> None:
        """Lee si el programa seleccionado exige la carga (Preciclo lo llama
        al cambiar el programa o los datos del ciclo)."""
        parametros = None
        try:
            ciclo = self._ui.get_cycle() if self._ui is not None else None
            parametros = ciclo.get("parameters") if isinstance(ciclo, dict) else None
        except Exception:
            parametros = None
        habilitada = dominio.registro_habilitado(parametros)
        if habilitada != self._habilitada:
            self._habilitada = habilitada
            self.habilitadaChanged.emit()
        solo = self._lab_habilitado and not habilitada
        if solo != self._b.solo_laboratorio:
            self._b.solo_laboratorio = solo
            self.cambiado.emit()
        if self._backend is not None and (
                self._lab_consultado is None
                or time.monotonic() - self._lab_consultado > REFRESCO_LABORATORIO_S):
            self.actualizarLaboratorio()
        valor = dominio.carga_requerida_falta(parametros, self._b)
        if valor != self._requerida:
            self._requerida = valor
            self.requeridaChanged.emit()

    # ── propiedades para QML ─────────────────────────────────────────────
    @Property(str, notify=cambiado)
    def paso(self) -> str:
        return self._b.paso

    @Property(str, notify=cambiado)
    def lote(self) -> str:
        return self._b.lote

    @Property("QVariantList", notify=cambiado)
    def filas(self) -> list:
        return self._b.filas(self._t)

    @Property(int, notify=cambiado)
    def totalCodigos(self) -> int:
        return len(self._b.elementos)

    @Property(int, notify=cambiado)
    def totalUnidades(self) -> int:
        return self._b.total_unidades()

    @Property(bool, notify=cambiado)
    def vacio(self) -> bool:
        return self._b.vacio()

    @Property(str, notify=cambiado)
    def resumen(self) -> str:
        return dominio.resumen_boton(self._b, self._t)

    @Property(str, notify=avisoChanged)
    def aviso(self) -> str:
        return self._aviso

    @Property(str, notify=avisoChanged)
    def avisoTipo(self) -> str:
        """"ok", "error" o "" (sin aviso)."""
        return self._aviso_tipo

    @Property(bool, notify=requeridaChanged)
    def requerida(self) -> bool:
        return self._requerida

    @Property(bool, notify=habilitadaChanged)
    def habilitada(self) -> bool:
        return self._habilitada

    @Property(bool, notify=laboratorioChanged)
    def laboratorioHabilitado(self) -> bool:
        return self._lab_habilitado

    @Property(str, notify=laboratorioChanged)
    def laboratorioConexion(self) -> str:
        """"conectado", "sin_conexion", "autenticacion" o "" (desconocida)."""
        return self._lab_conexion

    @Property(str, notify=laboratorioChanged)
    def laboratorioTexto(self) -> str:
        if not self._lab_habilitado:
            return ""
        return self._t("laboratorio.conexion_" + (self._lab_conexion or "desconocida"))

    @Property(bool, notify=cambiado)
    def soloLaboratorio(self) -> bool:
        return self._b.solo_laboratorio

    @Property(int, notify=cambiado)
    def totalLaboratorio(self) -> int:
        return len(self._b.unidades_lab)
