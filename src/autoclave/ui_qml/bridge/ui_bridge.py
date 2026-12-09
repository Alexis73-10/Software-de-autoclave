# ui_qml/bridge/ui_bridge.py
#
# Puente de SOLO LECTURA entre UIServiceBackend y QML (F1 de
# planeacion_migracion_qml.md). No abre ningún sondeo HTTP propio: el hilo de
# fondo de UIServiceBackend ya mantiene el caché de /status, /global_params y
# /cycle; aquí un QTimer en el hilo de la GUI lee ese caché (getters con lock,
# sin red) y emite la señal NOTIFY solo cuando el valor cambia.
#
# Sin comandos: los de puerta viven en comandos_puerta.py; inicio de ciclo y
# reset aún no se conectan.

from PySide6.QtCore import (
    Property, QAbstractListModel, QByteArray, QModelIndex, QObject, QTimer, Qt, Signal, Slot,
)

from autoclave.core.runtime.alarmas_i18n import clave_motivo_bloqueo
from autoclave.state_machine.alarms.catalogo import codigo_visible
from autoclave.ui_qml.domain import detalle_aviso, entradas_mostradas
from autoclave.ui_qml.domain import pantalla_ciclo as dominio

ESTADO_DESCONOCIDO = "DESCONOCIDO"

# Nivel del backend (campo level, compatibilidad) -> prioridad IEC 60601-1-8.
# Decisión de Cristian Cubides (2026-09-29): EMERGENCIA alta, FALLA media, ALERTA baja.
_PRIORIDAD_POR_NIVEL = {"EMERGENCIA": "alta", "FALLA": "media", "ALERTA": "baja"}
# Estado del módulo E/S en /status (campo estado_modulo_es; U4 de la tanda 2)
_ESTADOS_MODULO_ES = ("desconectada", "sin_tramas_validas", "ok")
# S9 (tanda 9, D9-1.2): causas del estado seguro que la UI sabe mostrar.
# Tanda 28 (A9): "arranque" pasa a "ciclo_interrumpido" (en un encendido
# normal ya no hay protocolo de estado seguro)
_CAUSAS_ESTADO_SEGURO = ("paro_liberado", "ciclo_interrumpido", "fallo", "cancelado",
                         "completado")


# Estados de puerta que la pantalla presenta como "abierta" (acción disponible:
# cerrar). ERROR también ofrece cerrar (8-dic): abrir desde ERROR se rechaza
# con la otra puerta abierta y el equipo quedaba sin ninguna orden posible.
# CERRADO, CERRANDO, ATRAPADA y DESCONOCIDO -> acción abrir.
_PUERTA_ABIERTA = {"ABIERTO", "ABRIENDO", "ERROR"}


def puerta_abierta(estado_puerta) -> bool:
    return estado_puerta in _PUERTA_ABIERTA


def puerta_con_actuador(mapa, nombre_puerta) -> bool:
    """FC-11 (tanda 21): si la puerta tiene actuador según
    /status.puertas_con_actuador. Solo True estricto: sin dato, o con un dato
    mal formado, False (falla cerrada: indicador sin acción)."""
    return isinstance(mapa, dict) and mapa.get(nombre_puerta) is True


def modo_fabrica(valor) -> bool:
    """D-13 / DF-03: /status.modo_fabrica; solo True estricto (la interfaz
    nunca lo deduce)."""
    return valor is True


FASES_ACTUALIZACION_VISIBLES = ("preparando", "lista", "reiniciando")


def actualizacion_publica(valor) -> dict:
    """ASI (9-dic): /status.actualizacion normalizado para el aviso de las dos
    pantallas: fase (inactiva si falta o no se entiende), progreso 0..1,
    versión y segundos de la cuenta regresiva (-1 sin cuenta)."""
    v = valor if isinstance(valor, dict) else {}
    fase = v.get("fase") if v.get("fase") in FASES_ACTUALIZACION_VISIBLES + ("error",) \
        else "inactiva"
    try:
        progreso = max(0.0, min(1.0, float(v.get("progreso") or 0.0)))
    except (TypeError, ValueError):
        progreso = 0.0
    seg = v.get("segundos")
    segundos = int(seg) if isinstance(seg, (int, float)) and not isinstance(seg, bool) \
        and seg >= 0 else -1
    return {"fase": fase, "progreso": progreso, "version": str(v.get("version") or ""),
            "segundos": segundos, "motivo": str(v.get("motivo") or "")}


def estado_equipo(machine_state, listo) -> str:
    """Clave de es.json -> estados.* para la columna ESTADO de la pantalla de ciclo."""
    if machine_state == "CICLO":
        return "ejecutando"
    if machine_state == "FALLA":
        return "fallo"
    if machine_state == "PREPARADO" and listo:
        return "listo"
    return "no_preparado"


# 22-nov (pedido de Cristian Cubides): fases de un ciclo en curso, antes del resultado.
# Lista blanca: COMPLETADO, FALLO_*, CANCELADO, SENSOR_AUSENTE, EMERGENCIA o una
# fase desconocida no cuentan (falla cerrada: la fila NO ABRIR se muestra).
FASES_CICLO_EN_CURSO = frozenset({"PRECALENTAMIENTO", "PRE_VACIO", "CALENTAMIENTO",
                                  "ESTERILIZACION", "DESCOMPRESION", "SECADO"})


def ciclo_en_curso(machine_state, fase_ciclo) -> bool:
    """True solo en CICLO con una fase de proceso activa (sin resultado). Con
    el ciclo en curso es obvio que la cámara no es segura: la fila NO ABRIR se
    oculta. Solo presentación; /status.no_abrir y los bloqueos no cambian."""
    return machine_state == "CICLO" and fase_ciclo in FASES_CICLO_EN_CURSO


def prioridad_de(nivel) -> str:
    """Nivel desconocido -> "alta": ante la duda, la presentación más llamativa."""
    return _PRIORIDAD_POR_NIVEL.get(nivel, "alta")


def _texto(valor) -> str:
    return "" if valor is None else str(valor)


def _descripciones(textos) -> dict:
    """U10b (tanda 10, D10-1.4): {idioma: descripción} desde `textos` del DTO
    de /status (alarmas_i18n.por_idioma). Solo textos no vacíos; cualquier
    otra forma se ignora (la pantalla usa entonces `description`)."""
    salida = {}
    if isinstance(textos, dict):
        for idioma, t in textos.items():
            d = t.get("descripcion") if isinstance(t, dict) else None
            if isinstance(idioma, str) and isinstance(d, str) and d != "":
                salida[idioma] = d
    return salida


def _campo_por_idioma(textos, campo: str) -> dict:
    """Tanda 17 (ALM-01): {idioma: textos[idioma][campo]} (título o acción) desde
    `textos` del DTO de /status; solo textos no vacíos."""
    salida = {}
    if isinstance(textos, dict):
        for idioma, t in textos.items():
            v = t.get(campo) if isinstance(t, dict) else None
            if isinstance(idioma, str) and isinstance(v, str) and v != "":
                salida[idioma] = v
    return salida


def estado_de_alarma(a) -> str:
    """Tanda 17 (ALM-01): estado para la ventana de detalle. "activa" |
    "reconocida" (con `reconocida_por`) | "resuelta" (RESUELTA_SIN_RECONOCER:
    la condición cesó y falta el reconocimiento) | "" (sin dato)."""
    if not isinstance(a, dict):
        return ""
    estado = a.get("estado")
    if estado == "RESUELTA_SIN_RECONOCER":
        return "resuelta"
    if a.get("reconocida_por"):
        return "reconocida"
    if estado == "ACTIVA":
        return "activa"
    return ""


def _rol_sesion() -> str | None:
    from autoclave.cliente.session_manager import SessionManager
    return SessionManager.current_role()


def visibles_para_rol(alarmas, rol: str | None):
    """LIC-02 (licencia L0): quita las alarmas que solo ven ciertos roles
    (`roles_visibles` del DTO, p. ej. SIS-07 para técnico e ingeniero) si el
    rol de la sesión de esta pantalla no está entre ellos; sin sesión, no se
    muestran. Bandeja de Preciclo y campana usan este mismo modelo."""
    if not isinstance(alarmas, list):
        return alarmas
    salida = []
    for a in alarmas:
        roles = a.get("roles_visibles") if isinstance(a, dict) else None
        if isinstance(roles, list) and roles and rol not in roles:
            continue
        salida.append(a)
    return salida


def _normalizar_alarmas(alarmas) -> list[dict]:
    """Frontera de confianza: filas mal formadas se descartan, campos ausentes quedan en ""."""
    filas = []
    for a in alarmas if isinstance(alarmas, list) else []:
        if not isinstance(a, dict):
            continue
        nivel = _texto(a.get("level"))
        filas.append({
            "id": _texto(a.get("id")),
            # Tanda 23 (MES-04): id y código tal como se muestran (TARJETA_<x>
            # -> MODULO_ES_<x>); "id" y "codigo" siguen siendo los guardados
            # (clave de reconocimiento y comparaciones como SEN-02)
            "idVisible": codigo_visible(_texto(a.get("id"))),
            "codigoVisible": codigo_visible(_texto(a.get("codigo"))),
            "level": nivel,
            "description": _texto(a.get("description")),
            "source_state": _texto(a.get("source_state")),
            "priority": prioridad_de(nivel),
            "descripciones": _descripciones(a.get("textos")),
            # Tanda 17 (ALM-01): detalle de la ventana emergente, de los campos
            # que /status ya entrega (sistema._alarma_dto); ausentes quedan ""
            "codigo": _texto(a.get("codigo")),
            "titulo": _texto(a.get("titulo")),
            "titulos": _campo_por_idioma(a.get("textos"), "titulo"),
            "accion": _texto(a.get("accion")),
            "acciones": _campo_por_idioma(a.get("textos"), "accion"),
            "aparecida": _texto(a.get("aparecida")),
            "estado": estado_de_alarma(a),
            "requiere_reconocimiento": a.get("requiere_reconocimiento") is True,
        })
    return filas


class AlarmListModel(QAbstractListModel):
    """Alarmas activas. Roles: id, level, description, source_state, priority
    y descripciones ({idioma: descripción}, U10b); tanda 17 (ALM-01): codigo,
    titulo, titulos y acciones ({idioma: texto}), accion, aparecida (ISO),
    estado (estado_de_alarma) y requiere_reconocimiento; tanda 23 (MES-04):
    idVisible y codigoVisible (codigo_visible() de id y codigo, para mostrar)."""

    IdRole = Qt.ItemDataRole.UserRole + 1
    LevelRole = Qt.ItemDataRole.UserRole + 2
    DescriptionRole = Qt.ItemDataRole.UserRole + 3
    SourceStateRole = Qt.ItemDataRole.UserRole + 4
    PriorityRole = Qt.ItemDataRole.UserRole + 5
    DescripcionesRole = Qt.ItemDataRole.UserRole + 6
    CodigoRole = Qt.ItemDataRole.UserRole + 7
    TituloRole = Qt.ItemDataRole.UserRole + 8
    TitulosRole = Qt.ItemDataRole.UserRole + 9
    AccionRole = Qt.ItemDataRole.UserRole + 10
    AccionesRole = Qt.ItemDataRole.UserRole + 11
    AparecidaRole = Qt.ItemDataRole.UserRole + 12
    EstadoRole = Qt.ItemDataRole.UserRole + 13
    RequiereReconocimientoRole = Qt.ItemDataRole.UserRole + 14
    IdVisibleRole = Qt.ItemDataRole.UserRole + 15
    CodigoVisibleRole = Qt.ItemDataRole.UserRole + 16

    _CLAVES = {
        IdRole: "id",
        LevelRole: "level",
        DescriptionRole: "description",
        SourceStateRole: "source_state",
        PriorityRole: "priority",
        DescripcionesRole: "descripciones",
        CodigoRole: "codigo",
        TituloRole: "titulo",
        TitulosRole: "titulos",
        AccionRole: "accion",
        AccionesRole: "acciones",
        AparecidaRole: "aparecida",
        EstadoRole: "estado",
        RequiereReconocimientoRole: "requiere_reconocimiento",
        IdVisibleRole: "idVisible",
        CodigoVisibleRole: "codigoVisible",
    }

    countChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._filas: list[dict] = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._filas)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._filas):
            return None
        clave = self._CLAVES.get(role)
        return None if clave is None else self._filas[index.row()][clave]

    def roleNames(self):
        return {rol: QByteArray(clave.encode()) for rol, clave in self._CLAVES.items()}

    @Property(int, notify=countChanged)
    def count(self) -> int:
        return len(self._filas)

    def filas(self) -> list[dict]:
        return [dict(f) for f in self._filas]

    @Slot(str, result="QVariantMap")
    def detalle(self, id_alarma: str) -> dict:
        """Tanda 17 (ALM-01): la fila vigente de la alarma `id_alarma` ({} si ya
        no está activa); la ventana de detalle la relee al cambiar el modelo."""
        return next((dict(f) for f in self._filas if f["id"] == id_alarma), {})

    def establecer(self, alarmas) -> bool:
        """Reemplaza el contenido; True si cambió."""
        nuevas = _normalizar_alarmas(alarmas)
        if nuevas == self._filas:
            return False
        conteo_previo = len(self._filas)
        self.beginResetModel()
        self._filas = nuevas
        self.endResetModel()
        if len(nuevas) != conteo_previo:
            self.countChanged.emit()
        return True


class UiBridge(QObject):
    connectedChanged = Signal()
    machineStateChanged = Signal()
    doorStateChanged = Signal()
    estadoEquipoChanged = Signal()
    listoParaCicloChanged = Signal()
    inicioCicloVisibleChanged = Signal()
    datosCicloChanged = Signal()
    seguridadChanged = Signal()
    entradasChanged = Signal()
    modoFabricaChanged = Signal()
    actualizacionChanged = Signal()

    def __init__(self, ui_service, door: int, parent=None, intervalo_ms: int = 500, iniciar: bool = True):
        super().__init__(parent)
        self._ui = ui_service
        self._door = int(door)
        self._nombre_puerta = f"Puerta {self._door}"
        self._connected = False
        self._machine_state = ESTADO_DESCONOCIDO
        self._door_state = ESTADO_DESCONOCIDO
        self._puerta_con_actuador = False   # FC-11: sin dato, sin actuador (falla cerrada)
        self._listo = False
        self._inicio_visible = False   # A3 (tanda 27): falla cerrada, oculto
        self._estado_equipo = estado_equipo(None, False)
        self._datos_ciclo = self._datos(None, None, None, None)
        self._entradas = self._entradas_de(None, {})
        self._alarms = AlarmListModel(self)
        # E5 (tanda 2026-10-14): NO ABRIR, paro, estado seguro y modo prueba
        self._seguridad = self._seguridad_de({})
        self._apariciones: dict = {}
        # Modo fábrica (D-13, DF-03): solo lo que dice /status; sin dato, False
        self._modo_fabrica = False
        # ASI (9-dic): barra y cuenta regresiva de la actualización silenciosa
        self._actualizacion = actualizacion_publica(None)

        self._timer = QTimer(self)
        self._timer.setInterval(intervalo_ms)
        self._timer.timeout.connect(self.refrescar)
        if iniciar:
            self._timer.start()
            QTimer.singleShot(0, self.refrescar)

    @staticmethod
    def _datos(ciclo, temp, temp_ref, pres) -> dict:
        return {
            **dominio.parametros_de_ciclo(ciclo),
            "ciclo_activo": dominio.numero_de_ciclo(ciclo),
            "temp_camara": dominio.formatear_temp_camara(temp),
            "temp_referencia": dominio.formatear_temp_camara(temp_ref),
            "presion_camara": dominio.formatear_presion(pres),
            # I2 (tanda 5): símbolos de la unidad de presentación (U1)
            "presion_unidad": dominio.simbolo_presion(pres),
            "temp_unidad": dominio.simbolo_temperatura(),
        }

    @staticmethod
    def _entradas_de(ciclo, sensors) -> dict:
        """O3 (tanda 6): filas de las entradas mostradas del programa y las
        series de la gráfica, en la unidad vigente (U1)."""
        t, p, p_atm = dominio._vigentes()
        lista = ciclo.get("entradas_mostradas") if isinstance(ciclo, dict) else None
        no_en_uso = ciclo.get("entradas_no_en_uso") if isinstance(ciclo, dict) else None
        if not isinstance(no_en_uso, list):
            no_en_uso = []
        filas = entradas_mostradas.construir(lista, sensors, no_en_uso, t, p, p_atm)
        series = entradas_mostradas.series_grafica(lista, t, p, no_en_uso)
        # Tanda 17 (SON-01): una entrada de una sonda instalada con rol No en
        # uso (`entradas_no_en_uso` de /cycle) se rotula "(monitoreo)" en QML;
        # se respeta la marca `monitoreo` si el dominio ya la puso
        no = {e for e in no_en_uso if isinstance(e, str)}
        for f in filas:
            if isinstance(f, dict):
                f["monitoreo"] = f.get("monitoreo") is True or f.get("clave") in no
        for s in series:
            if isinstance(s, dict):
                s["monitoreo"] = s.get("monitoreo") is True or s.get("entrada") in no
        return {"filas": filas, "series": series}

    def detener(self) -> None:
        self._timer.stop()

    # ── lectura del caché (hilo de la GUI, sin red) ──────────────────────

    def refrescar(self) -> None:
        # Sin conexión, el caché conserva el último /status recibido: los
        # valores quedan congelados y QML los marca como no vigentes (§6.4).
        self._fijar("_connected", bool(self._ui.connected), self.connectedChanged)
        self._fijar("_machine_state",
                    self._ui.get_estado_global() or ESTADO_DESCONOCIDO,
                    self.machineStateChanged)
        self._fijar("_door_state",
                    self._ui.get_estado_puerta(self._nombre_puerta) or ESTADO_DESCONOCIDO,
                    self.doorStateChanged)
        self._fijar("_puerta_con_actuador",
                    puerta_con_actuador(self._ui.get_campo("puertas_con_actuador", None),
                                        self._nombre_puerta),
                    self.doorStateChanged)
        # Bandera LISTO_PARA_CICLO (la calcula el backend en PREPARADO)
        self._fijar("_listo", bool(self._ui.get_estado_flag("LISTO_PARA_CICLO")),
                    self.listoParaCicloChanged)
        self._fijar("_estado_equipo", estado_equipo(self._machine_state, self._listo),
                    self.estadoEquipoChanged)
        self._alarms.establecer(visibles_para_rol(self._ui.get_alarmas(), _rol_sesion()))

        ciclo = self._ui.get_cycle() or None   # {} = aún no se recibió /cycle
        temps = self._ui.get_sensores_temp()
        datos = self._datos(ciclo,
                            temps.get("temp_camara"),
                            temps.get("temp_ref"),
                            self._ui.get_sensores_pres().get("pres_camara"))
        self._fijar("_datos_ciclo", datos, self.datosCicloChanged)
        try:
            sensors = self._ui.get_campo("sensors", {})
        except Exception:
            sensors = {}
        self._fijar("_entradas", self._entradas_de(ciclo, sensors), self.entradasChanged)
        self._fijar("_seguridad", self._seguridad_de({
            "no_abrir": self._ui.get_campo("no_abrir", True),
            "motivo": self._ui.get_campo("camara_segura_motivo", ""),
            "motivo_textos": self._ui.get_campo("camara_segura_motivo_textos", None),
            # ALD (tanda 26): código, valores y límites del motivo para el detalle
            "motivo_codigo": self._ui.get_campo("camara_segura_motivo_codigo", None),
            "motivo_valores": self._ui.get_campo("camara_segura_motivo_valores", None),
            "limites": self._ui.get_campo("camara_segura_limites", None),
            # ESS-02: el motivo de NO ABRIR es solo un sensor sin lectura
            "motivo_es_sensor": self._ui.get_campo("camara_segura_motivo_es_sensor", False),
            "modo_prueba": self._ui.get_campo("test_mode_active", False),
            # U4: solo el paro real; sin datos del módulo E/S va en "modulo_es"
            "paro": self._ui.get_estado_flag("PARO_REAL"),
            "modulo_es": self._ui.get_campo("estado_modulo_es", "desconectada"),
            "estado_seguro": self._ui.get_campo("estado_seguro", {}),
            "sin_bd": self._ui.get_campo("sin_base_de_datos", False),
            # 22-nov: fila NO ABRIR oculta con el ciclo en curso (sin resultado)
            "ciclo_en_curso": ciclo_en_curso(self._machine_state,
                                             self._ui.get_campo("fase_ciclo", "")),
        }) if self._connected else self._seguridad_de({}), self.seguridadChanged)
        # Modo fábrica (D-13): franja mientras /status diga true. Sin conexión el
        # caché conserva el último valor recibido (la franja no desaparece por
        # un corte; HAZ-FAB-03). Solo True estricto.
        self._fijar("_modo_fabrica", modo_fabrica(self._ui.get_campo("modo_fabrica", False)),
                    self.modoFabricaChanged)
        # ASI (9-dic): sin conexión (el backend se cierra para reiniciar) se
        # conserva el último valor: «reiniciando» sigue a la vista
        if self._connected:
            self._fijar("_actualizacion",
                        actualizacion_publica(self._ui.get_campo("actualizacion", None)),
                        self.actualizacionChanged)
        # A3 (tanda 27): sin control de inicio de ciclo con el modo prueba activo
        self._fijar("_inicio_visible",
                    dominio.inicio_ciclo_visible(self._connected, self._listo,
                                                 self._seguridad["modo_prueba"],
                                                 self._machine_state),
                    self.inicioCicloVisibleChanged)
        # ALD: hora en que apareció cada fila sintética (solo informativa)
        # 22-nov: con el ciclo en curso NO ABRIR no se muestra; su hora de
        # aparición se estampa al reaparecer (resultado), no al iniciar
        seg_visible = (dict(self._seguridad, no_abrir=False)
                       if self._seguridad["ciclo_en_curso"] else self._seguridad)
        self._apariciones = detalle_aviso.actualizar_apariciones(
            self._apariciones, detalle_aviso.claves_activas(seg_visible, self._connected),
            detalle_aviso.ahora_iso())

    @staticmethod
    def _seguridad_de(datos: dict) -> dict:
        """Sin conexión o sin dato: NO ABRIR (falla cerrada, como el backend)."""
        es = datos.get("estado_seguro") if isinstance(datos.get("estado_seguro"), dict) else {}
        modulo_es = datos.get("modulo_es")
        return {
            "no_abrir": datos.get("no_abrir", True) is not False,
            "motivo": str(datos.get("motivo") or ""),
            # ALD (tanda 26): datos del motivo para el detalle de NO ABRIR
            "motivo_codigo": datos.get("motivo_codigo") if isinstance(datos.get("motivo_codigo"), str) else "",
            "motivo_valores": dict(datos["motivo_valores"]) if isinstance(datos.get("motivo_valores"), dict) else {},
            "limites": dict(datos["limites"]) if isinstance(datos.get("limites"), dict) else {},
            # I4 (tanda 6): el mismo motivo en es/en, si el backend lo mandó
            "motivo_textos": {k: v for k, v in datos["motivo_textos"].items()
                              if isinstance(k, str) and isinstance(v, str) and v}
                             if isinstance(datos.get("motivo_textos"), dict) else {},
            # ESS-04: falla cerrada, sin el campo (o sin conexión) se muestra
            "no_abrir_por_sensor": datos.get("motivo_es_sensor") is True,
            "modo_prueba": datos.get("modo_prueba") is True,
            "paro": bool(datos.get("paro")),
            "es_activo": es.get("activo") is True,
            "es_confirmar": es.get("requiere_confirmacion") is True,
            # ESS-02/04: filas del estado seguro ocultas (solo la alarma del
            # sensor); falla cerrada, sin el campo se muestran
            "es_silencioso": es.get("silencioso_por_sensor") is True,
            # S9 (D9-1.2): por qué corre el estado seguro; "" si no se conoce
            "es_causa": es.get("causa") if es.get("causa") in _CAUSAS_ESTADO_SEGURO else "",
            # S4 (CIC-10): el protocolo no puede terminar solo; motivo o ""
            "es_bloqueado": str(es.get("bloqueado_motivo") or ""),
            # V8b (D8-5.11): el mismo motivo como clave del catálogo ("" si no se
            # conoce: la UI muestra el texto tal cual) y si lo causa la sonda Principal
            "es_bloqueado_clave": clave_motivo_bloqueo(es.get("bloqueado_motivo")),
            "es_bloqueado_sonda": "Principal" in str(es.get("bloqueado_motivo") or ""),
            # P-6 (tanda 6): el CONFIRMAR del ciclo confirma también el estado seguro
            "es_ack_confirma": es.get("ack_confirma_estado_seguro") is True,
            # T8: el backend vuelve a exigir la confirmación por ciclo
            "sin_bd": datos.get("sin_bd") is True,
            # 22-nov: solo True estricto oculta la fila NO ABRIR
            "ciclo_en_curso": datos.get("ciclo_en_curso") is True,
            # U4: falla cerrada, sin dato o valor desconocido = desconectada
            "modulo_es": modulo_es if modulo_es in _ESTADOS_MODULO_ES else "desconectada",
        }

    def _fijar(self, atributo: str, valor, senal) -> None:
        if getattr(self, atributo) != valor:
            setattr(self, atributo, valor)
            senal.emit()

    # ── propiedades para QML (solo lectura) ──────────────────────────────

    @Property(bool, notify=connectedChanged)
    def connected(self) -> bool:
        return self._connected

    @Property(str, notify=machineStateChanged)
    def machineState(self) -> str:
        return self._machine_state

    @Property(str, notify=doorStateChanged)
    def doorState(self) -> str:
        return self._door_state

    @Property(bool, notify=doorStateChanged)
    def doorOpen(self) -> bool:
        return puerta_abierta(self._door_state)

    # FC-11 (tanda 21): la puerta de esta pantalla tiene actuador (botón ABRIR/
    # CERRAR); False sin dato (falla cerrada: indicador de estado sin acción)
    @Property(bool, notify=doorStateChanged)
    def puertaConActuador(self) -> bool:
        return self._puerta_con_actuador

    @Property(str, notify=estadoEquipoChanged)
    def estadoEquipo(self) -> str:
        return self._estado_equipo

    @Property(bool, notify=listoParaCicloChanged)
    def listoParaCiclo(self) -> bool:
        return self._listo

    @Property(bool, notify=inicioCicloVisibleChanged)
    def inicioCicloVisible(self) -> bool:
        """A3 (tanda 27): el deslizador INICIAR CICLO se muestra (conexión,
        LISTO_PARA_CICLO, sin FALLA y sin modo prueba;
        pantalla_ciclo.inicio_ciclo_visible)."""
        return self._inicio_visible

    @Property(bool, notify=seguridadChanged)
    def noAbrir(self) -> bool:
        return self._seguridad["no_abrir"]

    @Property(str, notify=seguridadChanged)
    def noAbrirMotivo(self) -> str:
        """Motivo de NO ABRIR en el idioma vigente (I4); sin traducción, el
        texto en español de siempre."""
        from autoclave import i18n
        return self._seguridad["motivo_textos"].get(i18n.idioma()) or self._seguridad["motivo"]

    @Property("QVariantMap", notify=seguridadChanged)
    def contextoAviso(self) -> dict:
        """ALD (tanda 26): datos para armar el detalle de las filas sintéticas
        (DetalleAviso.armar): motivo de NO ABRIR con valores y límites, causa
        del estado seguro y hora de aparición de cada fila."""
        s = self._seguridad
        return {
            "noAbrir": {"codigo": s.get("motivo_codigo", ""), "valores": s.get("motivo_valores", {}),
                        "limites": s.get("limites", {}), "motivo": s.get("motivo", ""),
                        "textos": s.get("motivo_textos", {})},
            "causa": s.get("es_causa", ""),
            "apariciones": dict(self._apariciones),
        }

    @Property(bool, notify=seguridadChanged)
    def noAbrirPorSensor(self) -> bool:
        """ESS-04: NO ABRIR solo por un sensor sin lectura; la fila se oculta
        (la alarma del sensor dice «No abrir la puerta»)."""
        return self._seguridad.get("no_abrir_por_sensor", False)

    @Property(bool, notify=seguridadChanged)
    def cicloEnCurso(self) -> bool:
        """22-nov: ciclo en curso sin resultado; la fila NO ABRIR se oculta.
        False sin dato o sin conexión (la fila se muestra)."""
        return self._seguridad.get("ciclo_en_curso", False)

    @Property(bool, notify=seguridadChanged)
    def estadoSeguroSilencioso(self) -> bool:
        """ESS-04: el estado seguro actúa en silencio (detenido o no seguro
        solo por un sensor sin lectura); False sin dato."""
        return self._seguridad.get("es_silencioso", False)

    @Property("QVariantMap", notify=actualizacionChanged)
    def actualizacion(self) -> dict:
        return self._actualizacion

    @Property(bool, notify=modoFabricaChanged)
    def modoFabrica(self) -> bool:
        """D-13: franja «MODO FÁBRICA» en todas las pantallas (Main.qml)."""
        return self._modo_fabrica

    @Property(bool, notify=seguridadChanged)
    def modoPrueba(self) -> bool:
        return self._seguridad["modo_prueba"]

    @Property(bool, notify=seguridadChanged)
    def paroActivo(self) -> bool:
        return self._seguridad["paro"]

    @Property(str, notify=seguridadChanged)
    def estadoModuloEs(self) -> str:
        """U4 (tanda 2): "desconectada", "sin_tramas_validas" u "ok"."""
        return self._seguridad["modulo_es"]

    @Property(bool, notify=seguridadChanged)
    def estadoSeguroActivo(self) -> bool:
        return self._seguridad["es_activo"]

    @Property(bool, notify=seguridadChanged)
    def estadoSeguroRequiereConfirmacion(self) -> bool:
        return self._seguridad["es_confirmar"]

    @Property(str, notify=seguridadChanged)
    def estadoSeguroCausa(self) -> str:
        """S9 (D9-1.2): "paro_liberado", "ciclo_interrumpido", "fallo",
        "cancelado", "completado" o "" (desconocida)."""
        return self._seguridad.get("es_causa", "")

    @Property(str, notify=seguridadChanged)
    def estadoSeguroBloqueadoMotivo(self) -> str:
        """S4: motivo de CIC-10 (estado seguro detenido); "" si avanza."""
        return self._seguridad.get("es_bloqueado", "")

    @Property(str, notify=seguridadChanged)
    def estadoSeguroBloqueadoClave(self) -> str:
        """V8b: clave del catálogo del motivo de CIC-10 ("" si no se conoce)."""
        return self._seguridad.get("es_bloqueado_clave", "")

    @Property(bool, notify=seguridadChanged)
    def estadoSeguroBloqueoPorSonda(self) -> bool:
        """V8b: el estado seguro está detenido por la sonda Principal."""
        return self._seguridad.get("es_bloqueado_sonda", False)

    @Property(bool, notify=seguridadChanged)
    def ackConfirmaEstadoSeguro(self) -> bool:
        """P-6: CONFIRMAR del ciclo = "Confirmar y llevar a estado seguro"."""
        return self._seguridad.get("es_ack_confirma", False)

    @Property(bool, notify=seguridadChanged)
    def sinBaseDatos(self) -> bool:
        """T8 (§7): el backend opera sin base de datos (OPERANDO_SIN_BD)."""
        return self._seguridad["sin_bd"]

    @Property(int, constant=True)
    def door(self) -> int:
        return self._door

    @Property(QObject, constant=True)
    def alarms(self) -> AlarmListModel:
        return self._alarms

    @Property(str, notify=datosCicloChanged)
    def cicloActivo(self) -> str:
        return self._datos_ciclo["ciclo_activo"]

    @Property(str, notify=datosCicloChanged)
    def programa(self) -> str:
        return self._datos_ciclo["programa"]

    @Property(str, notify=datosCicloChanged)
    def tempEsterilizacion(self) -> str:
        return self._datos_ciclo["temp_esterilizacion"]

    @Property(str, notify=datosCicloChanged)
    def tiempoEsterilizacion(self) -> str:
        return self._datos_ciclo["tiempo_esterilizacion"]

    @Property(str, notify=datosCicloChanged)
    def tiempoSecado(self) -> str:
        return self._datos_ciclo["tiempo_secado"]

    @Property(str, notify=datosCicloChanged)
    def tempCamara(self) -> str:
        return self._datos_ciclo["temp_camara"]

    @Property(str, notify=datosCicloChanged)
    def tempReferencia(self) -> str:
        return self._datos_ciclo["temp_referencia"]

    @Property(str, notify=datosCicloChanged)
    def presionCamara(self) -> str:
        return self._datos_ciclo["presion_camara"]

    @Property("QVariantList", notify=entradasChanged)
    def entradasMostradas(self) -> list:
        """O3: [{clave, tipo, valor, unidad, enUso}] del programa (1 a 3)."""
        return self._entradas["filas"]

    @Property("QVariantList", notify=entradasChanged)
    def seriesGrafica(self) -> list:
        """O3: [{clave, entrada, color, eje, unidad, registrada}] para GraficaCiclo."""
        return self._entradas["series"]

    @Property(str, notify=datosCicloChanged)
    def presionUnidad(self) -> str:
        return self._datos_ciclo["presion_unidad"]

    @Property(str, notify=datosCicloChanged)
    def tempUnidad(self) -> str:
        return self._datos_ciclo["temp_unidad"]
