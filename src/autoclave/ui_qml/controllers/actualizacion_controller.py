# ui_qml/controllers/actualizacion_controller.py
#
# ACT (2-dic): OPCIONES › Opciones avanzadas › Actualizar software (solo el
# ingeniero; la muestra Opciones avanzadas con `puedeReasignar`). Presenta lo
# que publica GET /system/update (versión instalada y los paquetes de la raíz
# de cada USB con su estado) y envía la contraseña. El backend decide todo
# (rol, ciclo, modo prueba, firma, versión). Sin HTTP síncrono en la GUI.
#
# ASI (9-dic, decisión de Cristian Cubides: la actualización no usa el
# Setup): la pantalla lista solo los paquetes firmados
# Autoclave_Actualizacion_<versión>.zip y envía POST /system/update/paquete.
# Aceptado, la barra de avance y la cuenta regresiva las dibuja el aviso de
# las dos pantallas (Componentes/AvisoActualizacion.qml); aquí solo se sigue
# GET /system/update/estado para mostrar el motivo si la preparación falla.
# El Setup queda en la USB para instalaciones manuales.

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import qmlRegisterType

from autoclave.ui_qml import sesion_backend

RUTA = "/system/update"
RUTA_PAQUETE = "/system/update/paquete"
RUTA_ESTADO = "/system/update/estado"
PERIODO_ESTADO_MS = 500
# La copia del Setup al disco local, con su suma, puede tardar
PLAZO_POST_S = 180.0

def mensaje_post(causa: str) -> str:
    """Texto de un rechazo de POST /system/update (los propios de la ruta van
    en sesion_backend._CLAVES_ACTUALIZACION como `actualizacion.err_<código>`)."""
    return sesion_backend.clave_mensaje(causa, RUTA)


def _tamano(b) -> str:
    if not isinstance(b, (int, float)) or isinstance(b, bool) or b <= 0:
        return ""
    return f"{b / 1e6:.0f} MB"


def candidatos(datos: dict) -> list[dict]:
    """Lista plana para la pantalla: un elemento por paquete de cada USB, con
    la clave del estado (`actualizacion.estado_<relacion>`) y la del motivo
    que impide aplicarlo (`actualizacion.motivo_<estado>`, vacía si se
    puede). ASI: solo paquetes; los Setups no se ofrecen."""
    salida = []
    unidades = datos.get("unidades") if isinstance(datos.get("unidades"), list) else []
    for u in unidades:
        if not isinstance(u, dict):
            continue
        lista = u.get("paquetes") if isinstance(u.get("paquetes"), list) else []
        for c in lista:
            if not isinstance(c, dict) or not c.get("archivo"):
                continue
            estado = str(c.get("estado") or "error")
            motivo = "" if estado == "ok" else estado
            salida.append({"unidad": str(u.get("ruta") or ""), "archivo": str(c["archivo"]),
                           "version": str(c.get("version") or ""),
                           "estado": f"actualizacion.estado_{c.get('relacion') or 'nueva'}",
                           "motivo": f"actualizacion.motivo_{motivo}" if motivo else "",
                           "instalable": motivo == "",
                           "tamano": _tamano(c.get("bytes"))})
    return salida


def solo_setups(datos: dict) -> bool:
    """La USB trae Setups pero ningún paquete: aviso de que el Setup es solo
    para instalaciones manuales."""
    unidades = datos.get("unidades") if isinstance(datos.get("unidades"), list) else []
    hay_setup = any(isinstance(u, dict) and u.get("candidatos") for u in unidades)
    hay_paquete = any(isinstance(u, dict) and u.get("paquetes") for u in unidades)
    return hay_setup and not hay_paquete


def mensaje_fallo(motivo: str) -> str:
    """Motivo de una preparación o un reinicio fallidos (GET
    /system/update/estado, fase error) → clave i18n."""
    return sesion_backend.clave_mensaje(motivo or "error", RUTA)


def _cancelar_al_destruir(sesion, ident):
    return lambda *_: sesion_backend.cancelar_envios(sesion, ident)


class ActualizacionController(QObject):
    datosChanged = Signal()
    mensajeChanged = Signal()
    enviandoChanged = Signal()

    def __init__(self, parent=None, sesion=None):
        super().__init__(parent)
        self._sesion = sesion
        self._d: dict = {}
        self._mensaje = ""
        self._enviando = False
        self._aceptada = ""      # versión aceptada por el backend: el software se cierra
        self._gen = 0
        self._estado = QTimer(self)
        self._estado.setInterval(PERIODO_ESTADO_MS)
        self._estado.timeout.connect(self._leer_estado)
        self.destroyed.connect(_cancelar_al_destruir(sesion, id(self)))

    def _s(self):
        return self._sesion or sesion_backend.ventana()

    def _fijar_mensaje(self, clave: str) -> None:
        if clave != self._mensaje:
            self._mensaje = clave
            self.mensajeChanged.emit()

    @Slot()
    def cargar(self) -> None:
        self._gen += 1
        gen = self._gen
        sesion_backend.enviar_async(self._s(), "GET", RUTA, None,
                                    lambda r: self._al_cargar(r, gen), dueno=self)

    def _al_cargar(self, r, gen: int) -> None:
        if gen != self._gen:
            return
        if r.ok and isinstance(r.datos, dict):
            self._d = r.datos
            self.datosChanged.emit()
        elif not self._d:
            self._fijar_mensaje(sesion_backend.clave_mensaje(r.causa, RUTA))

    @Slot(str, str, str, result=bool)
    def iniciar(self, unidad: str, archivo: str, clave: str) -> bool:
        """POST con la contraseña; False sin enviar (datos vacíos o ya
        enviando). El resultado llega por `mensaje` o `aceptada`."""
        if not clave or not unidad or not archivo or self._enviando or self._aceptada:
            return False
        self._enviando = True
        self.enviandoChanged.emit()
        self._fijar_mensaje("")
        sesion_backend.enviar_async(self._s(), "POST", RUTA_PAQUETE,
                                    {"unidad": unidad, "archivo": archivo, "clave": clave},
                                    self._al_iniciar, dueno=self, plazo_s=PLAZO_POST_S)
        return True

    def _al_iniciar(self, r) -> None:
        self._enviando = False
        if r.ok:
            self._aceptada = str((r.datos or {}).get("version") or "?")
            self._estado.start()
        else:
            self._fijar_mensaje(mensaje_post(r.causa))
        self.enviandoChanged.emit()
        if not r.ok:
            self.cargar()

    def _leer_estado(self) -> None:
        sesion_backend.enviar_async(self._s(), "GET", RUTA_ESTADO, None, self._al_estado,
                                    dueno=self)

    def _al_estado(self, r) -> None:
        if not r.ok or not isinstance(r.datos, dict):
            return       # sin respuesta: el backend se está cerrando para reiniciar
        fase = r.datos.get("fase")
        if fase == "error":
            self._estado.stop()
            self._aceptada = ""
            self._fijar_mensaje(mensaje_fallo(str(r.datos.get("motivo") or "")))
            self.enviandoChanged.emit()
            self.cargar()
        elif fase == "inactiva":
            self._estado.stop()

    @Property(bool, notify=datosChanged)
    def cargado(self) -> bool:
        return bool(self._d)

    @Property(str, notify=datosChanged)
    def instalada(self) -> str:
        return str(self._d.get("version_completa") or self._d.get("instalada") or "")

    @Property(str, notify=datosChanged)
    def noDisponible(self) -> str:
        """Clave del motivo por el que no se puede actualizar desde aquí, o ""."""
        m = self._d.get("motivo_no_disponible")
        return f"actualizacion.no_disponible_{m}" if isinstance(m, str) and m else ""

    @Property(str, notify=datosChanged)
    def camaraNoSegura(self) -> str:
        """SAF-01: motivo publicado por el backend (valor y límite) o ""."""
        m = self._d.get("camara_no_segura")
        return m if isinstance(m, str) else ""

    @Property(bool, notify=datosChanged)
    def hayUsb(self) -> bool:
        u = self._d.get("unidades")
        return isinstance(u, list) and len(u) > 0

    @Property("QVariantList", notify=datosChanged)
    def candidatos(self) -> list:
        return candidatos(self._d)

    @Property(bool, notify=datosChanged)
    def soloSetups(self) -> bool:
        return solo_setups(self._d)

    @Property(bool, notify=enviandoChanged)
    def enviando(self) -> bool:
        return self._enviando

    @Property(str, notify=enviandoChanged)
    def aceptada(self) -> str:
        return self._aceptada

    @Property(str, notify=mensajeChanged)
    def mensaje(self) -> str:
        return self._mensaje

    @Slot()
    def limpiarMensaje(self) -> None:
        self._fijar_mensaje("")


qmlRegisterType(ActualizacionController, "Autoclave.Controllers", 1, 0, "ActualizacionController")
