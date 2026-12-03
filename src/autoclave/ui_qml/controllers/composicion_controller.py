# ui_qml/controllers/composicion_controller.py
#
# OPCIONES > Opciones avanzadas > Composición de módulos (CMP-13). Misma
# disciplina que la Reasignación de E/S (reasignacion_controller.py): el
# backend es la autoridad (rol, estado, capacidad, confirmación,
# reautenticación; 403/409/428/429/503) y la pantalla solo refleja y muestra
# el motivo de un rechazo.
#
# GET /io/composition: composición vigente (la confirmada y guardada) frente a
# la detectada por el módulo principal en su última conexión, capacidad por
# grupo, necesidad del perfil y `rechazo` ("" = se puede confirmar).
# POST /io/composition {esclavos, clave, confirmar}: confirma la detectada;
# todas las salidas quedan sin verificar (CMP-14) y el control se reinicia. Es
# una operación crítica SIN optimismo (OperacionCritica): nada se da por
# bueno sin un 200 o sin una relectura que coincida.

import logging

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import qmlRegisterType

from autoclave import i18n
from autoclave.cliente.session_manager import SessionManager
from autoclave.ui_qml import sesion_backend
from autoclave.ui_qml.cambio_optimista import SIN_LECTURA
from autoclave.ui_qml.operacion_critica import CONFIRMADA, SIN_CONFIRMAR, OperacionCritica

logger = logging.getLogger(__name__)

# Código del backend (409 del POST o `rechazo` del GET) -> clave del catálogo
# (composicion.*). Lo vigila tests/test_cmp_composicion_ui.py: todo código que
# emite /io/composition llega por sesion_backend.codigos_conocidos y está aquí.
_MENSAJES = {
    # `rechazo` del GET y 409 del POST
    "sin_deteccion": "composicion.err_sin_deteccion",
    "negociacion_pendiente": "composicion.err_negociacion_pendiente",
    "composicion_no_admitida": "composicion.err_no_admitida",
    "capacidad_insuficiente": "composicion.err_capacidad_insuficiente",
    "composicion_modelo_desconocido": "composicion.err_modelo_desconocido",
    "composicion_principal_invalido": "composicion.err_principal_invalido",
    "composicion_pt100_multiple": "composicion.err_pt100_multiple",
    "composicion_sin_esclavos": "composicion.err_sin_esclavos",
    "composicion_demasiados": "composicion.err_demasiados",
    "composicion_formato": "composicion.err_formato",
    # 409 solo del POST
    "salidas_encendidas": "composicion.err_salidas_encendidas",
    "reinicio_modulo_pendiente": "composicion.err_reinicio_modulo_pendiente",
    "composicion_cambio": "composicion.err_cambio",
    "reinicio_en_curso": "composicion.err_reinicio_en_curso",
    "estado_no_permitido": "composicion.err_estado",
    # confirmación, sesión y reautenticación
    "confirmacion_requerida": "composicion.err_confirmacion_requerida",
    "reautenticacion_fallida": "composicion.err_clave",
    "reautenticacion_requerida": "composicion.err_clave_requerida",
    "usuario_bloqueado": "composicion.err_bloqueado",
    "rol_sin_permiso": "composicion.err_rol",
    "sesion_invalida": "sesion.sesion_invalida",
    "clave_pendiente": "sesion.clave_pendiente",
    # guardado
    "no_se_pudo_guardar": "composicion.err_guardar",
    "asignacion_invalida": "composicion.err_asignacion_invalida",
    sesion_backend.BACKEND_NO_RESPONDE: "composicion.err_sin_respuesta",
}
# Motivos de un 409 estado_no_permitido / GET "motivo" (los de la Reasignación)
_MOTIVOS = {"ciclo", "estado", "modo_prueba", "apagando"}

OP_CONFIRMAR = "confirmar"
PLAZO_REINICIO_S = 30.0
_MSG_NO_COINCIDE = "composicion.err_sin_respuesta"

# Grupos de puertos y su rótulo visible (igual que Reasignación)
GRUPOS = ("DI", "DO", "AI_TEMP", "AI_PRES")
_ROTULO = {"DI": "DI", "DO": "DO", "AI_TEMP": "RTD", "AI_PRES": "AI"}


def mensaje_de(causa: str) -> str:
    return _MENSAJES.get(causa, "composicion.err_generico")


def _texto_rechazo(r) -> str:
    """Clave del catálogo para un rechazo: el motivo concreto de un 409
    estado_no_permitido o el texto de su código."""
    datos = r.datos if isinstance(getattr(r, "datos", None), dict) else {}
    if r.causa == "estado_no_permitido" and datos.get("motivo") in _MOTIVOS:
        return f"composicion.motivo_{datos['motivo']}"
    return mensaje_de(r.causa)


def conciliar_confirmar(leido, antes) -> object:
    """Relectura tras «sin respuesta» del POST: CONFIRMADA solo si ahora la
    vigente coincide con la detectada y antes NO coincidían. Si ya coincidían
    la relectura no prueba nada: SIN_CONFIRMAR (el POST puede seguir en vuelo)."""
    if not isinstance(leido, dict) or not isinstance(antes, dict) or not antes:
        return SIN_CONFIRMAR
    if antes.get("iguales") is True or leido.get("iguales") is not True:
        return (SIN_CONFIRMAR, _MSG_NO_COINCIDE)
    return CONFIRMADA


def clave_de_funcion(funcion: str) -> str:
    """Clave i18n del nombre de una función de `puertos_inexistentes`
    («DO:vapor_camara» o «vapor_camara»); "" si no hay texto."""
    tipo, _, nombre = str(funcion).rpartition(":")
    prefijos = {"di": ("io.di.",), "do": ("io.do.",), "ai": ("io.ai.",)}.get(
        tipo.lower(), ("io.do.", "io.di.", "io.ai."))
    for prefijo in prefijos:
        k = prefijo + nombre
        if i18n.existe(k, "es"):
            return k
    return ""


def _cancelar_al_destruir(sesion, ident):
    return lambda *_: sesion_backend.cancelar_envios(sesion, ident)


def _num(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


class ComposicionController(QObject):
    datosChanged = Signal()
    mensajeChanged = Signal()
    reiniciandoChanged = Signal()
    cargandoChanged = Signal()
    operacionEnCursoChanged = Signal()
    operacionResuelta = Signal(str, str, str)   # clave, estado final, clave i18n

    def __init__(self, parent=None, sesion=None):
        super().__init__(parent)
        self._sesion = sesion
        self._d: dict = {}
        self._mensaje = ""
        self._reiniciando = False
        self._gen = 0
        self._cargando = False
        self._respuesta_ok: dict[int, dict] = {}
        self._op = OperacionCritica(self, self._s)
        self._op.operacionEnCursoChanged.connect(self.operacionEnCursoChanged)
        self._op.operacionResuelta.connect(self._al_resolver)
        self.destroyed.connect(_cancelar_al_destruir(sesion, id(self)))

    def _s(self):
        return self._sesion or sesion_backend.ventana()

    # ── estado general ────────────────────────────────────────────────
    @Property(bool, notify=cargandoChanged)
    def cargando(self) -> bool:
        return self._cargando

    @Property(bool, notify=operacionEnCursoChanged)
    def operacionEnCurso(self) -> bool:
        return self._op.en_curso()

    @Slot(str, result=str)
    def estadoDe(self, clave: str) -> str:
        return self._op.estado(clave)

    def _fijar_cargando(self, v: bool) -> None:
        if v != self._cargando:
            self._cargando = v
            self.cargandoChanged.emit()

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
        sesion_backend.enviar_async(self._s(), "GET", "/io/composition", None,
                                    lambda r: self._al_cargar(r, gen), dueno=self)

    def _al_cargar(self, r, gen: int) -> None:
        if gen != self._gen:
            return
        self._fijar_cargando(False)
        if r.ok and isinstance(r.datos, dict):
            if self._reiniciando:
                self._reiniciando = False
                self.reiniciandoChanged.emit()
                self._fijar_mensaje("")
            self._d = r.datos
            self.datosChanged.emit()
            return
        if not self._reiniciando:
            self._d = {}
            self._fijar_mensaje(_texto_rechazo(r))
        self.datosChanged.emit()

    def _releer(self, al_leido) -> None:
        self._gen += 1
        gen = self._gen

        def leido(r):
            if r.ok and isinstance(r.datos, dict):
                if gen == self._gen:
                    self._d = r.datos
                    self.datosChanged.emit()
                al_leido(r.datos)
            else:
                al_leido(SIN_LECTURA)
        sesion_backend.enviar_async(self._s(), "GET", "/io/composition", None, leido, dueno=self)

    # ── lectura de lo vigente y lo detectado ──────────────────────────
    @property
    def _vigente(self) -> dict:
        v = self._d.get("vigente")
        return v if isinstance(v, dict) else {}

    @property
    def _detectada(self) -> dict:
        v = self._d.get("detectada")
        return v if isinstance(v, dict) else {}

    @Property(bool, notify=datosChanged)
    def cargado(self) -> bool:
        return bool(self._d)

    @Property(bool, notify=datosChanged)
    def editable(self) -> bool:
        return self._d.get("editable") is True and not self._reiniciando

    @Property(str, notify=datosChanged)
    def motivo(self) -> str:
        m = self._d.get("motivo") or ""
        return f"composicion.motivo_{m}" if m in _MOTIVOS else ""

    @Property(bool, notify=datosChanged)
    def hayVigente(self) -> bool:
        return bool(self._vigente)

    @Property(bool, notify=datosChanged)
    def hayDetectada(self) -> bool:
        return self._detectada.get("leida") is True

    @Property(bool, notify=datosChanged)
    def iguales(self) -> bool:
        return self._d.get("iguales") is True

    @Property(bool, notify=datosChanged)
    def errorVigente(self) -> bool:
        """El archivo de la composición vigente existe pero no se pudo leer."""
        return bool(self._d.get("error_vigente"))

    @Property(bool, notify=datosChanged)
    def vigenteMigrada(self) -> bool:
        return self._vigente.get("migrada") is True

    @Property(str, notify=datosChanged)
    def confirmadoPor(self) -> str:
        v = self._vigente
        por, en = str(v.get("confirmado_por") or ""), str(v.get("confirmado_en") or "")
        return " · ".join(x for x in (por, en) if x)

    @Property(str, notify=datosChanged)
    def principalVigente(self) -> str:
        return str(self._vigente.get("principal") or "")

    @Property(str, notify=datosChanged)
    def principalDetectado(self) -> str:
        return str(self._detectada.get("principal") or "")

    @Property("QVariantList", notify=datosChanged)
    def filas(self) -> list:
        """Un renglón por esclavo ID: {id, vigente, descVigente, detectado,
        descDetectada, fueraCatalogo, difiere}. Un modelo detectado fuera del
        catálogo (`en_catalogo` false) se marca para pintarlo en rojo."""
        vig = self._vigente.get("descripcion") if isinstance(self._vigente.get("descripcion"), list) else []
        det = self._detectada.get("descripcion") if isinstance(self._detectada.get("descripcion"), list) else []
        modelos_det = self._detectada.get("esclavos") if isinstance(self._detectada.get("esclavos"), list) else []
        en_cat = self._detectada.get("en_catalogo") if isinstance(self._detectada.get("en_catalogo"), list) else []
        n = max(len(vig), len(det), len(modelos_det))
        salida = []
        for i in range(n):
            v = vig[i] if i < len(vig) and isinstance(vig[i], dict) else {}
            d = det[i] if i < len(det) and isinstance(det[i], dict) else {}
            # sin descripción del backend (composición rechazada) queda el modelo leído
            modelo_d = str(d.get("modelo") or (modelos_det[i] if i < len(modelos_det) else ""))
            modelo_v = str(v.get("modelo") or "")
            salida.append({"id": i, "vigente": modelo_v, "descVigente": str(v.get("descripcion") or ""),
                           "detectado": modelo_d, "descDetectada": str(d.get("descripcion") or ""),
                           "fueraCatalogo": bool(modelo_d) and not (en_cat[i] is True if i < len(en_cat) else False),
                           "difiere": modelo_v != modelo_d})
        return salida

    @Property("QVariantList", notify=datosChanged)
    def capacidad(self) -> list:
        """[{grupo, rotulo, vigente, detectada, necesidad, falta}] por grupo
        (DI, DO, RTD = AI_TEMP, AI = AI_PRES). Sin dato, -1 (la pantalla pone «—»)."""
        vig = self._vigente.get("capacidad") if isinstance(self._vigente.get("capacidad"), dict) else {}
        det = self._detectada.get("capacidad") if isinstance(self._detectada.get("capacidad"), dict) else {}
        nec = self._d.get("necesidad") if isinstance(self._d.get("necesidad"), dict) else {}
        faltan = self._d.get("faltantes") if isinstance(self._d.get("faltantes"), dict) else {}
        salida = []
        for g in GRUPOS:
            v, d, n = _num(vig.get(g)), _num(det.get(g)), _num(nec.get(g))
            salida.append({"grupo": g, "rotulo": _ROTULO[g],
                           "vigente": -1 if v is None else v,
                           "detectada": -1 if d is None else d,
                           "necesidad": -1 if n is None else n,
                           "falta": g in faltan})
        return salida

    @Property(str, notify=datosChanged)
    def rechazo(self) -> str:
        return str(self._d.get("rechazo") or "")

    @Property(str, notify=datosChanged)
    def textoRechazo(self) -> str:
        """Clave del catálogo del motivo por el que no se puede confirmar."""
        r = self.rechazo
        return mensaje_de(r) if r else ""

    @Property("QVariantList", notify=datosChanged)
    def puertosInexistentes(self) -> list:
        """[{funcion, i18n}] de las funciones guardadas en un puerto que la
        composición detectada no tiene (el equipo quedaría con
        CONFIGURACION_INVALIDA hasta reasignarlas)."""
        lista = self._d.get("puertos_inexistentes")
        if not isinstance(lista, list):
            return []
        return [{"funcion": str(f), "i18n": clave_de_funcion(f)} for f in lista if isinstance(f, str)]

    @Property(bool, notify=datosChanged)
    def puedeConfirmar(self) -> bool:
        """El botón «Confirmar composición»: sin rechazo, editable y sin
        operación en curso. Falla cerrada: sin la clave `rechazo` no se puede."""
        return (self._d.get("rechazo") == "" and self.editable and self.hayDetectada
                and not self._op.en_curso())

    # ── confirmar ─────────────────────────────────────────────────────
    @Slot(str, result=bool)
    def confirmar(self, clave: str) -> bool:
        if self._op.en_curso() or not self.puedeConfirmar:
            return False
        esclavos = [str(m) for m in (self._detectada.get("esclavos") or [])]
        antes = dict(self._d)
        self._gen += 1
        self._fijar_cargando(False)
        self._fijar_mensaje("")

        def al_ok(r):
            self._respuesta_ok[self._op.id_resuelta] = r.datos if isinstance(r.datos, dict) else {}
        return self._op.iniciar(OP_CONFIRMAR, "POST", "/io/composition",
                                {"esclavos": esclavos, "clave": clave, "confirmar": True},
                                plazo_s=PLAZO_REINICIO_S, al_ok=al_ok, al_rechazo=_texto_rechazo,
                                releer=self._releer,
                                conciliar=lambda leido: conciliar_confirmar(leido, antes),
                                bloquea_navegacion=True)

    def _al_resolver(self, clave_op: str, estado: str, mensaje: str) -> None:
        self._gen += 1
        datos = self._respuesta_ok.pop(self._op.id_resuelta, None)
        if estado == CONFIRMADA:
            if datos is None:
                reinicio = True          # confirmada por relectura: se da por pedido
            else:
                reinicio = datos.get("reinicio") is True
            if reinicio:
                if not self._reiniciando:
                    self._reiniciando = True
                    self.reiniciandoChanged.emit()
                self._fijar_mensaje("composicion.reiniciando")
            else:
                self._fijar_mensaje("composicion.guardado_sin_reinicio")
            self.datosChanged.emit()
        else:
            self._fijar_mensaje(mensaje or _MSG_NO_COINCIDE)
            self._releer(lambda _leido: None)
        self.operacionResuelta.emit(clave_op, estado, mensaje)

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


qmlRegisterType(ComposicionController, "Autoclave.Controllers", 1, 0, "ComposicionController")
