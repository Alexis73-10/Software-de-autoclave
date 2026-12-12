# state_machine/states/ciclo.py
#
# ESTADO GLOBAL — CICLO
#
# Orquesta el pipeline de fases del ciclo de esterilización:
#
#   PRECALENTAMIENTO → PRE_VACIO → CALENTAMIENTO →
#   ESTERILIZACION → DESCOMPRESION → SECADO
#
# Retorna una de estas cadenas al StateMachine en cada tick:
#   "EN_CURSO"   — ciclo en ejecución, no hacer nada
#   "COMPLETADO" — todas las fases OK → volver a PREPARADO
#   "FALLO"      — fase falló o emergencia → ir a FALLA
#   "CANCELADO"  — usuario abortó → volver a PREPARADO

import logging
import math
import time
from datetime import datetime
from autoclave.state_machine.cycle_phases.base_fase import FaseResult
from autoclave.state_machine.alarms.catalogo import (
    CIC_01, CIC_02, CIC_03, CIC_04, CIC_05, CIC_06, CIC_07, CIC_08, CIC_11,
    COM_02, COM_03, PUE_02, PUE_03, SEN_02, SEN_08, SIS_01, SUM_01, SUM_06, codigo_visible,
    nombre_legible,
)
# E12 (tanda 12): alarmas propias de ESTERILIZACION (C-03, C-13) y Referencia
# sin lectura (C-13.7b). FC-08 (tanda 21): CIC-19 con carga líquida
from autoclave.state_machine.alarms.catalogo import CIC_12, CIC_13, CIC_14, CIC_19, SEN_11
from autoclave.state_machine.cycle_phases.protocolo_fallo import ProtocoloFallo
from autoclave.state_machine.cycle_phases.precalentamiento import PrecalentamientoFase
from autoclave.state_machine.cycle_phases.prevacio import PrevacioFase
from autoclave.state_machine.cycle_phases.calentamiento import CalentamientoFase
from autoclave.state_machine.cycle_phases.esterilizacion import EsterilizacionFase
from autoclave.state_machine.cycle_phases.descompresion import DescompresionFase
from autoclave.state_machine.cycle_phases.secado import SecadoFase
from autoclave.state_machine.cycle_phases.valvula_reposo import abrir_valvula_modo, cerrar_valvulas_descompresion
from autoclave.installation.profile import entrada_requerida, numero_puertas, revisa_empaque
# F4 (tanda 16): modo de vapor (VCH-SEL) y aislamiento de cámara (VCH-AIS)
from autoclave.installation.profile import MODO_CAMARA, MODO_CHAQUETA, modo_vapor
from autoclave.state_machine.cycle_phases.aislamiento_camara import AislamientoCamara
from autoclave.state_machine.states.vaciado_chaqueta import VaciadoChaqueta, limpiar_en
# Tanda 31 (ENT-01/02/12): entrega de la cámara tras el resultado
from autoclave.state_machine.states.entrega_camara import EntregaCamara
from autoclave.core.runtime import vigencia_ai
from autoclave.state_machine.states.control_banda import aire_reposo, puertas_confirmadas_cerradas
from autoclave.state_machine.alarms.catalogo import CIC_15, CIC_16, CIC_17
# s3 (tanda 16): corte único de la chaqueta (D-CHQ / SAF-09) y su aviso VCH-CHQ
from autoclave.state_machine.alarms.catalogo import CIC_18
# A12 (tanda 28): FALLO propio del prevacío
from autoclave.state_machine.alarms.catalogo import CIC_20
# Tanda 32 (LIQ-01/LIQ-02): FALLO propio del enfriamiento con contrapresión
from autoclave.state_machine.alarms.catalogo import CIC_22, CIC_23, CIC_24
from autoclave.core.managers import limites_equipo as le
from autoclave.core.runtime.lectura import carga_enfriada, lectura_valida
from autoclave.core.runtime.sensores_ciclo import sensor_principal, sensores_en_uso
from autoclave.core.runtime import alarmas_i18n
from autoclave.core.runtime import presion_sin_lectura
from autoclave.core.runtime import camara_segura
from autoclave.core.runtime.steam import t_saturacion_c
from autoclave.core.managers import catalogo_parametros

logger = logging.getLogger(__name__)

# Temperatura: los sensores EN USO del programa (Principal + Referencias),
# tanda §1.1; un sensor no_en_uso no se vigila (se retira la vigilancia fija
# de temp_camara, antiguo S-8).
# Presión: S1 (tanda 8, D8-1.4): la cámara siempre y la chaqueta si
# io_enabled la declara (presion_sin_lectura.canales_vigilados(), fijado en
# reset()). Sin lectura = el convertidor dio None (transductor sin señal).
_DEBOUNCE_LECTURAS_DRENAJE = 3
# C-05.4 (tanda 12): banda fija de la consigna de chaqueta en CICLO, kPa
_BANDA_CHAQUETA_KPA = catalogo_parametros.BANDA_CHAQUETA_KPA
# Lecturas seguidas del Principal bajo temperatura_enfriamiento (SAF-01 de T11)
_DEBOUNCE_ENFRIADA = 3
_INTERVALO_REINTENTO_APERTURA_SEG = 5.0
# P-3 (tanda 6): tolerancia a una trama DI vencida con el enlace activo
# (PARO_EMERGENCIA sin PARO_REAL) antes de abortar el ciclo: 4 s (DECISIÓN
# SIN CONFIRMAR: la instrucción permite hasta 5 s). El valor se fijó como
# 5 s (plazo de vigilancia de la tarjeta anterior) menos 1 s de margen y se conserva sin cambios desde la tanda 20
# (T20-03). Con Modbus el módulo M31 corta las salidas a 1,0 s sin tráfico y ModbusLink
# declara la pérdida tras 3 transacciones fallidas: si 4 s sigue siendo
# adecuado queda para revisar (anomalía de la tanda 20, decisión de
# Cristian Cubides). Ojo (TMG-01 de T2): con la DI vencida el PC puede seguir
# hablando con el módulo y su corte no actúa. Por eso, durante la
# tolerancia se cortan el vapor de cámara y de chaqueta (TMG-02 / SAF-01 de
# T2).
_TOLERANCIA_DI_VENCIDA_SEG = 4.0
# Tramas DI vigentes, distintas y nuevas, seguidas para reiniciar la
# tolerancia (TMG-03 de T2: una trama intermitente no puede renovarla
# indefinidamente; D8-2.9 / TMG-04: tramas, no ticks)
_TICKS_DI_VIGENTE_REINICIO = 3
# TMG-01 (revisión S2a): el tramo sin datos empieza en la última DI válida
# (la publica ControlLoop en estado.ultima_di_valida_mono), no al detectarlo;
# como mucho este retroceso (vigencia de la DI, 1,5 s, más un tick de 0,5 s)
_RETROCESO_MAX_TRAMO_SEG = 2.0
_TIMEOUT_APERTURA_DENEGADA_SEG = 60.0
_CIC_POR_FASE = {
    "PRECALENTAMIENTO": CIC_01, "PRE_VACIO": CIC_02, "CALENTAMIENTO": CIC_03,
    "ESTERILIZACION": CIC_04, "DESCOMPRESION": CIC_05, "SECADO": CIC_06,
}
_MOTIVO_NO_REGISTRADO = "La fase terminó en fallo; el motivo detallado aún no se registra."
# D8-2.8 / E12 (tanda 12): códigos que una fase puede dejar en `alarma_fallo`
# F4 (tanda 16): + CIC-15/16 (aislamiento, CALENTAMIENTO y ESTERILIZACION) y
# CIC-17 (tope de reinicios de la exposición)
# A12 (tanda 28): + CIC-20 (descompresión del pulso de prevacío sin terminar)
# Tanda 32: + CIC-22/23/24 (enfriamiento con contrapresión de DESCOMPRESION)
_ALARMAS_PROPIAS_FASE = (CIC_11, CIC_12, CIC_13, CIC_14, CIC_15, CIC_16, CIC_17, CIC_20,
                         CIC_22, CIC_23, CIC_24)
# s3 (tanda 16, VCH-CHQ): fases en que, en modo chaqueta, el corte de chaqueta
# lleva además el aviso no bloqueante CIC-18 (las que controlan vapor_chaqueta)
_FASES_AVISO_CORTE_CHAQUETA = ("CALENTAMIENTO", "ESTERILIZACION")
# FC-08 (tanda 21): observación del ciclo por una Referencia sin lectura (carga
# sólida). Reemplaza la marca NO CONFORME (C-13.7b, P4 / D-14.4), que ya no se
# escribe; los ciclos guardados con ella se siguen leyendo tal cual.
CLAVE_OBSERVACION_REFERENCIA = "ticket_ciclo.observacion_referencia"

# Sección del JSON del programa -> fase del pipeline que la usa (§5.8).
# `estabilizacion` va con CALENTAMIENTO (fusionadas). Las secciones que no están aquí (`globals`, `finalizacion` o
# cualquier otra) rigen todo el ciclo: se tratan como fase ya iniciada.
_SECCION_A_FASE = {
    "precalentamiento": "PRECALENTAMIENTO",
    "prevacio":         "PRE_VACIO",
    "calentamiento":    "CALENTAMIENTO",
    "estabilizacion":   "CALENTAMIENTO",
    "esterilizacion":   "ESTERILIZACION",
    "descompresion":    "DESCOMPRESION",
    "secado":           "SECADO",
}

# Resultado textual que CicloState devuelve al StateMachine
class CicloResultado:
    EN_CURSO               = "EN_CURSO"
    COMPLETADO             = "COMPLETADO"
    FALLO                  = "FALLO"
    CANCELADO              = "CANCELADO"
    # Ciclo terminado, esperando confirmación del operador antes de transicionar
    ESPERANDO_CONFIRMACION = "ESPERANDO_CONFIRMACION"


class CicloState:
    """
    Orquestador del estado CICLO.

    Dependencias inyectadas por StateMachine:
        estado        → EstadoAutoclave
        set_do        → SetOutput
        cycle         → Cycle  (programa almacenado; al entrar en CICLO las
                                fases trabajan con una copia profunda, T-17)
        config        → ConfigManager
        alarm_manager → AlarmManager
    """

    def __init__(self, estado, set_do, cycle, config, alarm_manager, cap=None, door_service=None,
                 profile=None):
        self.estado        = estado
        self.set_do        = set_do
        # Programa almacenado (el que edita PATCH /cycle/parameter). Mientras
        # corre un ciclo, self.cycle, las fases y el protocolo de fallo usan
        # su copia (programa_en_curso), tomada en reset().
        self._programa     = cycle
        self.cycle         = cycle
        self.programa_en_curso = None
        # Paro durante el ciclo o con el resultado pendiente: no se mueve nada
        # hasta la confirmación (fin de ciclo §15.1-2, TMG-04)
        self._paro_en_espera = False
        self.config        = config
        self.alarm_manager = alarm_manager
        self.cap           = cap
        self.door_service  = door_service
        # Perfil de instalación (E1): entradas de suministro y puertas.
        # None = comportamiento previo (todo requerido, 2 puertas con empaque).
        self.profile       = profile
        self._apertura_auto_t_inicio = None
        # V12 (SAF-06) / FC-08: bandera propia de Referencia sin lectura
        self._referencia_sin_lectura = False
        self._apertura_auto_alarmado = False
        self._apertura_auto_ultimo_intento = None
        self._apertura_auto_denegada_desde = None
        self._apertura_auto_alarmado_denegacion = False
        self._contador_drenaje_alta = 0
        self._contador_drenaje_baja = 0
        self._di_vencida_desde = None
        self._ticks_di_vigente = 0
        # T2-a (tanda 7): inicio (monotonic) del tramo en curso en que la fase
        # no corre por la tolerancia de DI vencida; None fuera de él
        self._pausa_sin_datos_desde = None
        # D8-2.7 (tanda 8): el tramo en curso empezó por la desconexión total de
        # el módulo E/S (el ControlLoop no corre run()), no por la DI vencida
        self._pausa_por_desconexion = False
        # S1 (tanda 8): canales de presión vigilados en el ciclo en curso
        self._pres_vigilados = [presion_sin_lectura.CAMARA]
        # s3 (tanda 16): corte de chaqueta vigente en el tick anterior (solo
        # para el log de entrada/salida) y CIC-18 activa por este ciclo
        self._corte_chaqueta_activo = False
        self._cic18_activa = False
        # Tanda 31 (ENT-01/02): decisión de entrega del resultado pendiente y
        # CIC-07 activada por su timeout (COMPLETADO). `datos_vigentes` lo fija
        # StateMachine.update() en cada tick (DI al día); sin él, no vigentes.
        self._entrega = None
        self._entrega_cic07 = False
        self.datos_vigentes = False

        # Construir pipeline (los objetos se reusan; reset() los reinicia)
        _args = (estado, set_do, cycle, config, alarm_manager, cap)
        self._fases = [
            PrecalentamientoFase(*_args),
            PrevacioFase(*_args),
            CalentamientoFase(*_args),
            EsterilizacionFase(*_args),
            DescompresionFase(*_args),
            SecadoFase(*_args),
        ]

        self._protocolo          = ProtocoloFallo(estado, set_do, cycle, config)
        # A13 (tanda 28): secado tras fallo (bomba instalada, puertas, agua)
        self._protocolo.profile = profile
        self._protocolo.alarm_manager = alarm_manager
        self._fase_idx           = 0
        self._resultado_pendiente: str | None = None   # resultado almacenado hasta confirmación

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------

    def reset(self):
        """
        Llamar UNA vez al entrar al estado CICLO.
        Toma la copia profunda del programa (T-17) y reinicia todas las fases
        y el protocolo de fallo, que desde aquí leen la copia.
        """
        self.programa_en_curso = self._programa.copia()
        self.cycle = self.programa_en_curso
        self._protocolo.cycle = self.programa_en_curso
        for fase in self._fases:
            fase.cycle = self.programa_en_curso

        self._fase_idx            = 0
        self._resultado_pendiente = None
        self._contador_drenaje_alta = 0
        self._contador_drenaje_baja = 0
        self._lecturas_enfriada_reposo = 0
        self._apertura_auto_t_inicio = None
        # V12 (SAF-06) / FC-08: bandera propia de Referencia sin lectura
        self._referencia_sin_lectura = False
        self._apertura_auto_alarmado = False
        self._apertura_auto_ultimo_intento = None
        self._apertura_auto_denegada_desde = None
        self._apertura_auto_alarmado_denegacion = False
        self.estado.motivo_fallo  = ""
        self.estado.codigo_fallo  = ""
        self.estado.valores_fallo = {}
        self.estado.f0_acumulado  = 0.0
        self.estado.f0_exposicion = 0.0
        self.estado.avisos_ciclo  = []
        # PAM-02: presión de trabajo del ciclo (la fija CALENTAMIENTO)
        self.estado.presion_trabajo = None
        self.estado.desfase_trabajo = None
        self.estado.sin_datos_modulo_es_s = 0.0
        # F4 (tanda 16): contratos por ciclo (ver EstadoAutoclave)
        self.estado.aislamiento_camara = AislamientoCamara()
        self.estado.inhibir_vapor_chaqueta = False
        self.estado.cancelado_por = None   # FC-12 (tanda 21)
        # Tanda 31 (ENT): entrega y marcas de la confirmación del ciclo anterior
        self._entrega = None
        self._entrega_cic07 = False
        self.estado.entrega_camara = None
        self.estado.confirmacion_forzada = None
        self.estado.confirmado_tras_paro = False
        # Vaciado de chaqueta: un ciclo nuevo descarta el del anterior
        limpiar_en(self.estado, self.set_do)
        self.estado.vaciado_chaqueta = VaciadoChaqueta()
        try:
            self.estado.modo_vapor = modo_vapor(self.profile)
        except Exception:
            logger.exception("CicloState: modo de vapor no evaluable; modo cámara")
            self.estado.modo_vapor = MODO_CAMARA
        self._paro_en_espera = False
        self._di_vencida_desde = None
        self._ticks_di_vigente = 0
        self._pausa_sin_datos_desde = None
        self._pausa_por_desconexion = False
        try:
            self._pres_vigilados = presion_sin_lectura.canales_vigilados()
        except Exception:
            logger.exception("CicloState: no se pudieron leer los canales de presión; se vigilan todos")
            self._pres_vigilados = [presion_sin_lectura.CAMARA, presion_sin_lectura.CHAQUETA]
        self._corte_chaqueta_activo = False
        self._actualizar_aviso_corte_chaqueta(False)
        self._protocolo.reset()
        # C-05.8 (tanda 12). s3 (tanda 16, P8 SAF-09): el registro es solo
        # informativo; una excepción ahí no puede impedir iniciar el ciclo
        try:
            self._registrar_consigna_chaqueta()
        except Exception:
            logger.exception("CicloState: no se pudo registrar la consigna de chaqueta; "
                             "el ciclo inicia igual")

        for fase in self._fases:
            fase.reset()

        self.estado.fase_ciclo = self._fases[0].name
        logger.info(
            "CicloState: INICIANDO — %d fases | primera: %s",
            len(self._fases), self._fases[0].name
        )

    @property
    def tolerancia_di_activa(self) -> bool:
        """R1-P5 (tanda 7): la fase está detenida por la tolerancia de DI
        vencida (sin resultado todavía). /cycle/abort acepta entonces la
        cancelación: la marca se procesa al volver los datos (paso 1 de run)
        o, si la tolerancia vence, el ciclo termina en FALLO_CONEXION y P-7
        la limpia. Leer bajo _sm_lock (guard_estado del backend).

        D8-2.7: el tramo de una desconexión total (marcar_sin_datos_modulo_es)
        no cuenta como tolerancia de DI: R1-P5 no cambia aquí."""
        return (self._resultado_pendiente is None and self._pausa_sin_datos_desde is not None
                and not self._pausa_por_desconexion)

    @property
    def exposicion_en_pausa(self) -> bool:
        """D8-2.7 (tanda 8): hay un tramo sin datos válidos del módulo E/S en
        curso (desconexión total, ventana tras reconectar o tolerancia de DI
        vencida). Esos segundos no cuentan como exposición ni acumulan F0."""
        return self._resultado_pendiente is None and self._pausa_sin_datos_desde is not None

    def marcar_sin_datos_modulo_es(self) -> None:
        """D8-2.7 (tanda 8, decisión de Cristian Cubides; SAF-02 / TMG-02 de la
        revisión Q1): el ControlLoop llama aquí en cada tick de CICLO en que no
        corre la máquina de estados por falta de datos (enlace caído antes de
        COM-02, o recién reconectado sin la primera DI). Abre el tramo sin datos
        si no hay uno abierto; lo cierra el primer run() con datos
        (_cerrar_pausa_sin_datos), así que la desconexión, la ventana tras
        reconectar y una tolerancia de DI que siga a continuación son un solo
        tramo. Con el resultado pendiente no hay exposición que pausar."""
        if self._resultado_pendiente is not None:
            return
        # TMG-02 (revisión S2a): las tramas DI contadas antes de la caída no
        # se suman a las de después (3 tramas nuevas SEGUIDAS, D8-2.9)
        self._ticks_di_vigente = 0
        if self._pausa_sin_datos_desde is not None:
            self._revisar_tope_pausa_abierta()
            return
        self._pausa_sin_datos_desde = self._inicio_tramo_sin_datos(time.monotonic())
        self._pausa_por_desconexion = True
        logger.warning("CicloState: sin datos del módulo E/S (desconexión); la fase %s queda "
                       "en pausa", self._fase_actual_legible())

    @property
    def pausa_sin_datos_desde(self):
        """Instante (monotonic) en que empezó el tramo sin datos en curso, o
        None. Lo usa ControlLoop para descontar el F0 acreditado desde ahí
        (TMG-01 de la revisión S2a)."""
        if self._resultado_pendiente is not None:
            return None
        return self._pausa_sin_datos_desde

    def _inicio_tramo_sin_datos(self, ahora: float) -> float:
        """TMG-01 (revisión S2a): el tramo sin datos empieza en la última DI
        válida (estado.ultima_di_valida_mono), con un retroceso máximo de
        _RETROCESO_MAX_TRAMO_SEG; sin ese dato, en `ahora`."""
        ultima = getattr(self.estado, "ultima_di_valida_mono", None)
        if (isinstance(ultima, bool) or not isinstance(ultima, (int, float))
                or not math.isfinite(ultima) or ultima > ahora):
            return ahora
        return max(ultima, ahora - _RETROCESO_MAX_TRAMO_SEG)

    def _revisar_tope_pausa_abierta(self) -> None:
        """SAF-05 (revisión S2a): un enlace que va y viene (menos de 5 s caído,
        menos de la vigencia de la primera DI conectado) nunca llega a COM-02
        y run() no corre: el tramo sin datos queda abierto. En ESTERILIZACION,
        si lo acumulado más el tramo abierto supera pausa_max_esterilizacion_s,
        el ciclo falla con CIC-11 aquí mismo (D8-2.8), sin esperar a run()."""
        if not (0 <= self._fase_idx < len(self._fases)):
            return
        fase = self._fases[self._fase_idx]
        # TMG-12 (re-revisión S2a): sin exposición iniciada no hay pausa que topar
        if getattr(fase, "_timer_fin", None) is None:
            return
        tope = getattr(fase, "_pausa_max_s", None)
        total = getattr(fase, "pausa_total_s", None)
        if (not callable(tope) or isinstance(total, bool)
                or not isinstance(total, (int, float))):
            return
        abierto = max(0.0, time.monotonic() - self._pausa_sin_datos_desde)
        try:
            maximo = float(tope())
        except Exception:
            return
        if total + abierto <= maximo:
            return
        self._cerrar_pausa_sin_datos()          # suma el tramo a la fase y al ticket
        total = getattr(fase, "pausa_total_s", total + abierto)
        logger.error("CicloState: ABORTADO — %.0f s de pausa sin datos en %s (máximo %.0f s)",
                     total, fase.name, maximo)
        self.estado.fase_ciclo = f"FALLO_{fase.name}"
        self._registrar_fallo(CIC_11, origen=nombre_legible(fase.name),
                              segundos=total, maximo=maximo)
        # TMG-12: el resultado antes del protocolo (si este lanza, no se
        # repite el aborto en el tick siguiente)
        self._resultado_pendiente = CicloResultado.FALLO
        self._ejecutar_protocolo_respetando_paro()

    @property
    def ack_confirma_estado_seguro(self) -> bool:
        """P-6 (tanda 6): el reconocimiento del resultado también confirma el
        estado seguro (§15.2): hubo un paro con el ciclo terminando y ya se
        soltó. La UI muestra entonces el texto de §15.2 antes de confirmar."""
        return (self._resultado_pendiente is not None and self._paro_en_espera
                and not self.estado.get_flag("PARO_EMERGENCIA"))

    # ------------------------------------------------------------------
    # Cambios del ingeniero con el ciclo en curso (T-17, §5.8)
    # ------------------------------------------------------------------

    def fase_pendiente(self, seccion: str, path: list[str]) -> bool:
        """True si un cambio de `seccion`/`path` todavía podría aplicarse a la
        copia del ciclo en curso (su fase y las de sus vinculados no han
        iniciado). No modifica nada. X9 (D9-13.3, TMG-01): el backend lo
        consulta bajo _sm_lock para registrar la bitácora ANTES de aplicar."""
        if self.programa_en_curso is None or self._resultado_pendiente is not None:
            return False
        # un parámetro vinculado (p. ej. temperatura de calentamiento y de
        # esterilización) arrastra a su pareja: se aplica solo si todas las
        # fases afectadas están pendientes, para no dejarlas distintas
        nombres = [f.name for f in self._fases]
        for sec, _ in self.programa_en_curso.vinculados(seccion, path):
            fase = _SECCION_A_FASE.get(sec)
            if fase not in nombres or nombres.index(fase) <= self._fase_idx:
                return False
        return True

    def aplicar_si_fase_pendiente(self, seccion: str, path: list[str], valor) -> bool:
        """Aplica a la copia del ciclo en curso un cambio ya guardado en el
        programa almacenado, solo si la fase de esa sección aún no ha
        iniciado. Devuelve True si aplicó al ciclo en curso; False si rige
        desde el siguiente (fase iniciada o terminada, sección global, ciclo
        ya terminado o sin copia). Llamar con _sm_lock tomado: así la fase no
        puede avanzar durante la decisión (si inicia en el mismo instante, el
        tick que la inicia ya corrió y cuenta como iniciada)."""
        if not self.fase_pendiente(seccion, path):
            return False
        try:
            self.programa_en_curso.set_param(seccion, path, valor)
        except (KeyError, TypeError, ValueError) as exc:
            logger.warning("CicloState: el cambio %s/%s no se aplicó al ciclo en curso: %s",
                           seccion, ".".join(path), exc)
            return False
        logger.info("CicloState: cambio %s/%s aplicado al ciclo en curso (fase pendiente)",
                    seccion, ".".join(path))
        return True

    # ------------------------------------------------------------------
    # Supervisores continuos (llamados en cada tick activo)
    # ------------------------------------------------------------------

    def _fase_en_enfriamiento_con_contrapresion(self) -> bool:
        """D8-2.10: la fase actual es DESCOMPRESION enfriando con
        contrapresión (modos 4/5)."""
        if not (0 <= self._fase_idx < len(self._fases)):
            return False
        fase = self._fases[self._fase_idx]
        try:
            return getattr(fase, "en_enfriamiento_con_contrapresion", False) is True
        except Exception:
            return False

    def _fase_actual_legible(self) -> str:
        if self._fase_idx < len(self._fases):
            return nombre_legible(self._fases[self._fase_idx].name)
        return "fin de ciclo"

    def _registrar_fallo(self, codigo, origen=None, **valores):
        """Activa la alarma causante y deja motivo_fallo/codigo_fallo para
        CycleLogger y el ticket (spec §5.4).

        Nunca lanza (SAF-03): el registro de la alarma no puede impedir que
        el llamador ejecute el protocolo de fallo a continuación."""
        try:
            inst = self.alarm_manager.activar(codigo, origen, **valores)
            # I4 (tanda 6): los parámetros por separado, para presentar el
            # motivo en cualquier idioma y unidad (planeacion_i18n.md §3.10).
            # Antes que el código (revisión I4, TMG-01): quien lea el código
            # ya encuentra sus parámetros.
            try:
                self.estado.valores_fallo = alarmas_i18n.valores_json(valores)
            except Exception:
                self.estado.valores_fallo = {}
            # MES-04 (tanda 23), DECISIÓN SIN CONFIRMAR: motivo_fallo es texto
            # de presentación (no clave): se guarda ya con el código visible
            # (TARJETA_<x> como MODULO_ES_<x>); codigo_fallo sigue siendo el
            # código guardado.
            self.estado.motivo_fallo = (f"{codigo_visible(inst.codigo)} · {inst.titulo}: "
                                        f"{inst.descripcion}")
            self.estado.codigo_fallo = inst.codigo
        except Exception:
            logger.exception("CicloState: no se pudo registrar la alarma %s", codigo)
            try:
                self.estado.motivo_fallo = (f"{codigo_visible(codigo)}: no se pudo registrar el "
                                            f"detalle de la alarma.")
                self.estado.codigo_fallo = codigo
                self.estado.valores_fallo = {}
            except Exception:
                logger.exception("CicloState: no se pudo dejar motivo_fallo de %s", codigo)

    def _registrar_fallo_de_fase(self, nombre_fase, fase=None):
        """Registra el CIC-0x de la fase que devolvió FALLO. Nunca lanza: una
        fase fuera de _CIC_POR_FASE deja un motivo de respaldo legible y el
        llamador igual ejecuta el protocolo de fallo.

        D8-2.8 (tanda 8): si la fase dejó `alarma_fallo` (código propio y sus
        valores: CIC-11 y, desde la tanda 12, CIC-12/13/14 de ESTERILIZACION),
        se registra esa."""
        try:
            propia = getattr(fase, "alarma_fallo", None)
            if (isinstance(propia, tuple) and len(propia) == 2
                    and propia[0] in _ALARMAS_PROPIAS_FASE and isinstance(propia[1], dict)):
                self._registrar_fallo(propia[0], origen=nombre_legible(nombre_fase), **propia[1])
                return
            # La fase puede haber dejado ya un motivo específico (p.ej.
            # EsterilizacionFase._fallo() con la lectura exacta que falló);
            # sólo se usa el genérico si no dejó uno más preciso.
            motivo = self.estado.motivo_fallo or _MOTIVO_NO_REGISTRADO
            codigo = _CIC_POR_FASE.get(nombre_fase)
            if codigo is None:
                logger.error("CicloState: fase %s sin código CIC asociado", nombre_fase)
                self.estado.motivo_fallo = f"Fallo en la fase {nombre_legible(nombre_fase)}: {motivo}"
                self.estado.codigo_fallo = ""
                self.estado.valores_fallo = {}
                return
            # X9 (D9-13.4): si la fase dejó un motivo con clave y parámetros
            # (motivos_fase), viajan con la alarma para presentarlo en el
            # idioma y las unidades vigentes; el texto en español no cambia
            try:
                from autoclave.core.runtime import motivos_fase
                extra = motivos_fase.a_valores(motivo)
            except Exception:
                extra = {}
            self._registrar_fallo(codigo, origen=nombre_legible(nombre_fase),
                                  motivo=str(motivo), **extra)
        except Exception:
            logger.exception("CicloState: no se pudo registrar el fallo de la fase %s", nombre_fase)

    def _verificar_puertas(self) -> tuple[bool, str, str | None, dict]:
        """Retorna (ok, fase_ciclo, codigo_alarma, valores). fase_ciclo
        conserva el código histórico (FALLO_PUERTA_n_*) que usan CycleLogger
        y la UI."""
        min_empaque = (self.config.get("presion_empaque") or 300) * 0.6
        con_empaque = revisa_empaque(self.profile)

        for num in range(1, numero_puertas(self.profile) + 1):
            puerta = f"Puerta {num}"
            cerrada = bool(self.estado.sensores_di.get(f"puerta_{num}_cerrada", 0))
            if not cerrada:
                return False, f"FALLO_PUERTA_{num}_ABIERTA", PUE_02, {"puerta": puerta}

            if not con_empaque:
                continue
            emp = self.estado.sensores_pres.get(f"pres_empaque_{num}")
            # S1 (tanda 8, revisión ★ SAF-01): el convertidor entrega None con
            # el lazo abierto (antes 0, que disparaba PUE-03). Omitirlo dejaba
            # el ciclo sin vigilancia del empaque: FALLO propio (SEN-08) con
            # venteo solo por la lenta, como la cámara y la chaqueta.
            if not lectura_valida(emp):
                return (False, f"FALLO_PUERTA_{num}_EMPAQUE_SIN_LECTURA", SEN_08,
                        {"puerta": puerta})
            if emp < min_empaque:
                return (False, f"FALLO_PUERTA_{num}_EMPAQUE", PUE_03,
                        {"puerta": puerta, "pres": emp, "minimo": min_empaque})

        return True, "", None, {}

    def _mantener_chaqueta(self):
        """Mantiene la presión de la chaqueta durante todas las fases del ciclo.

        s3 (tanda 16): VCH §4.7, mientras la fase activa controle la chaqueta
        (`controla_vapor_chaqueta`, CALENTAMIENTO y ESTERILIZACION en modo
        chaqueta) aquí no se actúa sobre `vapor_chaqueta`, salvo para
        apagarla: sin dato (A-5), sin suministro (SUM-06) o con el corte de
        chaqueta (D-CHQ). Al terminar ESTERILIZACION la fase siguiente ya no
        la controla y la consigna retoma."""
        if self._fase_idx < len(self._fases) and isinstance(self._fases[self._fase_idx], SecadoFase):
            return
        # TMG-01 de T11: en el enfriamiento de los modos 4/5 la chaqueta se
        # ventea y se enfría con agua; reponer su vapor lo anularía
        fase = self._fases[self._fase_idx] if self._fase_idx < len(self._fases) else None
        if getattr(fase, "chaqueta_en_enfriamiento", False) is True:
            self.set_do.vapor_chaqueta_off()
            return
        pres = self.estado.sensores_pres.get("pres_chaqueta")
        # Sin dato: vapor OFF, no se deja la válvula como esté (A-5)
        if not lectura_valida(pres):
            self.set_do.vapor_chaqueta_off()
            return

        # Si no hay suministro de vapor, no intentar compensar. Sin presostato
        # declarado en el perfil (E1-1) se controla solo por presión.
        vigilar_vapor = entrada_requerida(self.profile, "vapor_suministro")
        if vigilar_vapor and not self.estado.sensores_di.get("vapor_suministro", 0):
            self.set_do.vapor_chaqueta_off()
            self.alarm_manager.activar(SUM_06, estado="Ciclo")
            return
        elif vigilar_vapor:
            self.alarm_manager.resolver(SUM_06)

        # D-CHQ / SAF-09 (tanda 16): con el corte vigente, OFF sin importar la
        # consigna (lo fija _actualizar_corte_chaqueta() antes de este paso)
        if getattr(self.estado, "inhibir_vapor_chaqueta", False) is True:
            self.set_do.vapor_chaqueta_off()
            return

        # VCH §4.7: la fase controla la chaqueta; no hay dos controladores
        # sobre la misma salida en el mismo tick
        if getattr(fase, "controla_vapor_chaqueta", False) is True:
            return

        # C-05 (tanda 12): en CICLO la chaqueta sigue la consigna calculada del
        # programa, con banda fija ±_BANDA_CHAQUETA_KPA. presion_chaqueta /
        # rango_presion_chaqueta solo rigen PREPARACION/PREPARADO (C-05.8) y,
        # aquí, un programa sin los datos de la consigna (DECISIÓN SIN
        # CONFIRMAR de J12: comportamiento anterior a la tanda 12).
        consigna = self._consigna_chaqueta()
        if consigna is not None:
            bajo, alto = consigna - _BANDA_CHAQUETA_KPA, consigna + _BANDA_CHAQUETA_KPA
        else:
            press_obj = self.cycle.get_param("globals", "presion_chaqueta") or \
                        self.config.get("presion_chaqueta") or 320
            rango     = self.cycle.get_param("globals", "rango_presion_chaqueta") or \
                        self.config.get("rango_presion_chaqueta") or 50
            bajo, alto = press_obj - rango, press_obj + rango

        if pres < bajo:
            self.set_do.vapor_chaqueta_on()
        elif pres > alto:
            self.set_do.vapor_chaqueta_off()
        # Dentro del rango: no cambiar estado

    def _consigna_chaqueta(self):
        """C-05.1/2 (tanda 12): consigna de chaqueta del programa en curso, kPa
        abs; None si al programa le faltan T_est o presion_add_esterilizacion.
        Se calcula en cada tick: un cambio aplicado a una fase pendiente del
        ciclo en curso (T-17) la actualiza."""
        try:
            return catalogo_parametros.consigna_chaqueta(
                self.cycle.get_param("esterilizacion", "temperatura_esterilizacion"),
                self.cycle.get_param("esterilizacion", "presion_add_esterilizacion"),
                self.cycle.get_param("globals", "delta_temp_chaqueta"),
                self.cycle.get_param("globals", "margen_flujo_chaqueta"))
        except Exception:
            logger.exception("CicloState: no se pudo calcular la consigna de chaqueta")
            return None

    def _registrar_consigna_chaqueta(self) -> None:
        """C-05.8 / C-04.3 / C-05.5 (tanda 12): al iniciar el ciclo, deja en el
        log la consigna de chaqueta y las advertencias no bloqueantes del
        programa (techo de cámara o consigna sobre el suministro)."""
        consigna = self._consigna_chaqueta()
        if consigna is None:
            logger.warning("CicloState: programa sin datos para la consigna de chaqueta; en CICLO "
                           "la chaqueta usa presion_chaqueta ± rango_presion_chaqueta")
        else:
            logger.info("CicloState: consigna de chaqueta %.1f kPa (≈ %.1f °C), banda ±%.0f kPa",
                        consigna, t_saturacion_c(consigna), _BANDA_CHAQUETA_KPA)
        parametros = getattr(self.cycle, "parameters", None)
        if isinstance(parametros, dict):
            for _clave, mensaje in catalogo_parametros.advertencias_programa(parametros):
                logger.warning("CicloState: advertencia del programa: %s", mensaje)

    def _actualizar_corte_chaqueta(self) -> bool:
        """D-CHQ / SAF-09 (tanda 16, s3): corte único de `vapor_chaqueta`.

        Con `pres_chaqueta >= presion_max_chaqueta_control` (parámetro del
        equipo, defecto 375 kPa abs, recortado a 300 … alivio de chaqueta −
        10) la chaqueta queda en OFF en todos los modos y fases del CICLO. En
        modo chaqueta, además, sin lectura de `pres_chaqueta` (falla segura,
        VCH §4.6) y, en CALENTAMIENTO y ESTERILIZACION, el aviso no bloqueante
        CIC-18 mientras dure el corte por presión. En modo cámara, sin lectura
        no hay corte: `_mantener_chaqueta` y las fases ya apagan sin dato (A-5).

        Reemplaza el SAF-09 de la tanda 14 (alivio − 10), que nunca se llegó a
        implementar. Publica `estado.inhibir_vapor_chaqueta` (lo leen las fases
        antes de encender) y devuelve su valor. Nunca lanza: ante un error, el
        corte queda activo (falla segura; DECISIÓN SIN CONFIRMAR también en
        modo cámara)."""
        modo_chaqueta = False
        por_presion = False
        pres = maximo = None
        try:
            modo_chaqueta = getattr(self.estado, "modo_vapor", None) == MODO_CHAQUETA
            pres = self.estado.sensores_pres.get("pres_chaqueta")
            maximo = float(le.presion_max_chaqueta_control(self.config))
            if lectura_valida(pres):
                por_presion = float(pres) >= maximo
                inhibir = por_presion
            else:
                inhibir = modo_chaqueta
            # R (tanda 16, V16-s1-02 / s2-01 / s3-02): en modo chaqueta, sin
            # suministro de vapor (SUM-06, VCH §4.7) la fase tampoco abre la
            # chaqueta: si no, la volvería a encender en el mismo tick
            if (modo_chaqueta and entrada_requerida(self.profile, "vapor_suministro")
                    and not self.estado.sensores_di.get("vapor_suministro", 0)):
                inhibir = True
        except Exception:
            logger.exception("CicloState: no se pudo evaluar el corte de chaqueta; vapor de "
                             "chaqueta cortado")
            inhibir = True
            por_presion = False
        try:
            self.estado.inhibir_vapor_chaqueta = inhibir
        except Exception:
            logger.exception("CicloState: no se pudo publicar el corte de chaqueta")
        if inhibir != self._corte_chaqueta_activo:
            self._corte_chaqueta_activo = inhibir
            if inhibir:
                logger.warning("CicloState: corte de vapor de chaqueta (P chaqueta %s kPa, "
                               "máximo %s kPa, modo %s)", pres, maximo,
                               "chaqueta" if modo_chaqueta else "cámara")
            else:
                logger.info("CicloState: fin del corte de vapor de chaqueta (P chaqueta %s kPa)",
                            pres)
        fase = self._fases[self._fase_idx] if 0 <= self._fase_idx < len(self._fases) else None
        aviso = (modo_chaqueta and por_presion and fase is not None
                 and getattr(fase, "name", None) in _FASES_AVISO_CORTE_CHAQUETA)
        if aviso:
            self._actualizar_aviso_corte_chaqueta(True, pres=float(pres), maximo=maximo,
                                                  fase=nombre_legible(fase.name))
        else:
            self._actualizar_aviso_corte_chaqueta(False)
        return inhibir

    def _actualizar_aviso_corte_chaqueta(self, activo: bool, **valores) -> None:
        """CIC-18 (VCH-CHQ): se activa al entrar en el corte por presión y se
        resuelve al salir (de la condición, de la fase, del ciclo o al
        reiniciarlo). Nunca lanza."""
        try:
            if activo and not self._cic18_activa:
                self.alarm_manager.activar(CIC_18, **valores)
                self._cic18_activa = True
            elif not activo and self._cic18_activa:
                self.alarm_manager.resolver(CIC_18)
                self._cic18_activa = False
        except Exception:
            logger.exception("CicloState: no se pudo actualizar el aviso CIC-18")

    def _marcar_completado(self) -> None:
        """Todas las fases terminaron: resultado pendiente COMPLETADO y
        pitido largo de fin de ciclo (10-dic). Un error del buzzer nunca
        impide terminar el ciclo."""
        self.estado.fase_ciclo = "COMPLETADO"
        self._resultado_pendiente = CicloResultado.COMPLETADO
        try:
            self.set_do.buzer_fin_ciclo()
        except Exception:
            logger.exception("CicloState: no se pudo emitir el pitido de fin de ciclo")

    def _mantener_drenaje(self):
        """Mantiene la temperatura de drenaje durante todo el ciclo, incluyendo
        las esperas de confirmación (COMPLETADO/FALLO/CANCELADO/emergencia).
        Debounce simétrico de _DEBOUNCE_LECTURAS_DRENAJE lecturas consecutivas
        antes de cambiar el estado de la válvula, para evitar activarla por
        oscilaciones de temp_drenaje cerca del umbral. Sin lectura válida
        (o sin sonda) se enfría siempre y se reinicia el conteo de apagado
        (A-4, reemplaza el "solo salta el tick" anterior)."""
        temp = self.estado.sensores_temp.get("temp_drenaje")
        if not lectura_valida(temp):
            self.set_do.agua_intercambiador_on()
            self._contador_drenaje_baja = 0
            return
        temp_segura = self.config.get("temp_segura_drenaje")
        if temp_segura is None:
            return

        if temp > temp_segura:
            self._contador_drenaje_alta += 1
            self._contador_drenaje_baja = 0
        else:
            self._contador_drenaje_baja += 1
            self._contador_drenaje_alta = 0

        # T29-02 (tanda 29): el drenaje caliente es normal en el ciclo; solo se
        # controla la válvula del intercambiador, sin el aviso PRE-06 (que no
        # entra así en alarmas_ciclo ni en las observaciones del fin de ciclo)
        if self._contador_drenaje_alta >= _DEBOUNCE_LECTURAS_DRENAJE:
            self.set_do.agua_intercambiador_on()
        elif self._contador_drenaje_baja >= _DEBOUNCE_LECTURAS_DRENAJE:
            self.set_do.agua_intercambiador_off()

    def _ejecutar_protocolo_respetando_paro(self) -> None:
        """Abortos forzados por el ControlLoop: con el paro activo, ALL_OFF sin
        válvulas y confirmación posterior (SAF-05 de T5, §15.1)."""
        if self.estado.get_flag("PARO_EMERGENCIA"):
            self._protocolo.ejecutar(abrir_valvulas=False)
            self._paro_en_espera = True
        else:
            self._protocolo.ejecutar()

    def _cerrar_pausa_sin_datos(self) -> None:
        """T2-a (tanda 7, decisión 1.3 de Cristian Cubides): termina el tramo en que la
        fase no corrió por la tolerancia de DI vencida (volvieron los datos o
        el ciclo terminó). Los segundos se suman a estado.sin_datos_modulo_es_s
        (pie del ticket) y la fase en curso los descuenta de su exposición si
        sabe hacerlo (ESTERILIZACION: pausar_exposicion)."""
        desde = self._pausa_sin_datos_desde
        if desde is None:
            return
        self._pausa_sin_datos_desde = None
        self._pausa_por_desconexion = False
        segundos = max(0.0, time.monotonic() - desde)
        previo = getattr(self.estado, "sin_datos_modulo_es_s", 0.0)
        if isinstance(previo, bool) or not isinstance(previo, (int, float)):
            previo = 0.0
        self.estado.sin_datos_modulo_es_s = previo + segundos
        logger.warning("CicloState: %.1f s sin datos del módulo E/S (fase %s)",
                       segundos, self._fase_actual_legible())
        if self._fase_idx < len(self._fases):
            pausar = getattr(self._fases[self._fase_idx], "pausar_exposicion", None)
            if callable(pausar):
                try:
                    pausar(segundos)
                except Exception:
                    logger.exception("CicloState: no se pudo pausar la exposición")
            # D8-2.12 (tanda 8): también las ventanas de estabilidad de la
            # fase (los timeouts siguen corriendo)
            ventanas = getattr(self._fases[self._fase_idx], "pausar_ventanas_estabilidad", None)
            if callable(ventanas):
                try:
                    ventanas(segundos)
                except Exception:
                    logger.exception("CicloState: no se pudieron pausar las ventanas de estabilidad")

    def _principal_enfriada(self, modo) -> bool:
        """Principal en o por debajo de temperatura_enfriamiento del modo
        (líquidos, tanda §1.2). Sin lectura: no enfriada (falla cerrada)."""
        modo_key = f"modo_{2 if not modo else modo}"
        t_enfr = self.cycle.get_param("descompresion", modo_key, "temperatura_enfriamiento",
                                      default=80.0)
        temp = self.estado.sensores_temp.get(sensor_principal(self.cycle))
        # SAF-01 de T11: sin lectura o con 0 no está enfriada, y hacen falta
        # 3 lecturas seguidas (un valor espurio no habilita la rápida)
        if carga_enfriada(temp, t_enfr):
            self._lecturas_enfriada_reposo = getattr(self, "_lecturas_enfriada_reposo", 0) + 1
        else:
            self._lecturas_enfriada_reposo = 0
        return self._lecturas_enfriada_reposo >= _DEBOUNCE_ENFRIADA

    def _mantener_valvula_reposo(self):
        """Mientras se espera confirmación tras un COMPLETADO limpio (sin
        ProtocoloFallo, que ya hace su propia gestión continua): si la
        cámara cae en vacío por enfriamiento, abre aire atmosférico; si no,
        mantiene la válvula de descompresión del modo configurado."""
        pres = self.estado.sensores_pres.get("pres_camara")
        # 12-nov (Cristian Cubides): con las puertas confirmadas cerradas el aire
        # atmosférico queda abierto en banda y sin lectura; solo la
        # sobrepresión lo cierra (control_banda.aire_reposo)
        regla_aire = self._regla_aire_reposo(pres)
        if not lectura_valida(pres):
            if regla_aire is True:
                self.set_do.aire_admosferico_camara_on()
            return
        atm   = self.config.get("presion_admosferica") or 101.3
        rango = self.config.get("rango_presion_atm")   or 20.0

        if pres < atm - rango:
            cerrar_valvulas_descompresion(self.set_do)
            self.set_do.aire_admosferico_camara_on()
        else:
            if regla_aire is True:
                self.set_do.aire_admosferico_camara_on()
            else:
                self.set_do.aire_admosferico_camara_off()
            modo = self.cycle.get_param("descompresion", "modo", default=0) or 0
            liquido = self.cycle.get_param("globals", "tipo_carga", default="solido") == "liquido"
            abrir_valvula_modo(self.set_do, modo, liquido=liquido,
                               enfriada=self._principal_enfriada(modo))

    def _regla_aire_reposo(self, pres):
        """control_banda.aire_reposo con las puertas del perfil (DI vigentes)
        y la vigencia de la trama AI. Un error = la regla no aplica (None)."""
        try:
            puertas = puertas_confirmadas_cerradas(self.estado, self.profile,
                                                   self.datos_vigentes is True)
            ai_vigente, _ = vigencia_ai.leer(self.estado)
            return aire_reposo(pres, ai_vigente, self.config, puertas)
        except Exception:
            logger.exception("CicloState: no se pudo evaluar el aire de reposo")
            return None

    def _armar_vaciado_chaqueta(self) -> None:
        """Al confirmar un COMPLETADO de carga líquida (tipo de carga ilegible
        = líquida) con enfriamiento modo 4/5: vaciado de chaqueta PENDIENTE
        hasta la primera puerta abierta, y vapor_chaqueta y
        descompresion_chaqueta en OFF. Lo conduce PREPARADO."""
        try:
            modo = self.cycle.get_param("descompresion", "modo", default=0)
            aplica = self._carga_liquida() and modo in (4, 5)
        except Exception:
            logger.exception("CicloState: no se pudo evaluar el vaciado de chaqueta; no se arma")
            return
        if not aplica:
            return
        vaciado = VaciadoChaqueta()
        vaciado.armar()
        self.estado.vaciado_chaqueta = vaciado
        self.set_do.vapor_chaqueta_off()
        self.set_do.descompresion_chaqueta_off()

    # ------------------------------------------------------------------
    # C-13.7b (tanda 12) / FC-08 (tanda 21): Referencia sin lectura
    # ------------------------------------------------------------------

    def _avisos_observacion(self) -> list:
        avisos = getattr(self.estado, "avisos_ciclo", None)
        if not isinstance(avisos, list):
            return []
        return [a for a in avisos
                if isinstance(a, dict) and a.get("clave") == CLAVE_OBSERVACION_REFERENCIA]

    @property
    def referencia_sin_lectura(self) -> bool:
        """FC-08: alguna Referencia perdió la lectura en este ciclo (carga
        sólida). Queda aunque la Referencia vuelva a leer; reset() la limpia.
        El ciclo puede terminar COMPLETADO (con la observación en pantalla,
        ticket y registro), pero sin apertura automática."""
        return self._referencia_sin_lectura or bool(self._avisos_observacion())

    def _carga_liquida(self) -> bool:
        """FC-08: con el tipo de carga no legible, o con un valor que no sea
        "solido", se trata como líquida (falla cerrada: el ciclo se aborta en
        vez de seguir sin verificar la carga; revisión R de la tanda 21, SAF-03)."""
        try:
            return self.cycle.get_param("globals", "tipo_carga", default="solido") != "solido"
        except Exception:
            logger.exception("CicloState: tipo de carga no legible; se trata como líquida")
            return True

    def _nombre_fase_actual(self) -> str:
        if self._fase_idx < len(self._fases):
            return self._fases[self._fase_idx].name
        return ""

    def _marcar_referencias_sin_lectura(self, ausentes) -> None:
        """Carga sólida (FC-08): una vez por ciclo y sensor, SEN-11 (aviso no
        bloqueante, despeje manual) y la observación del ciclo (sensor, hora
        y fase), que va a la pantalla, al ticket y al registro. El ciclo sigue
        controlado por el Principal y la presión."""
        ya = {a.get("sensor") for a in self._avisos_observacion()}
        for s in ausentes:
            nombre = nombre_legible(s)
            if nombre in ya:
                continue
            ya.add(nombre)
            fase = self._fase_actual_legible()
            logger.error("CicloState: Referencia %s sin lectura en %s; el ciclo sigue con el "
                         "Principal y la presión (observación del ciclo)", s, fase)
            # V12 (SAF-06): la bandera va antes del ticket y de la alarma, así
            # un fallo al anotar no deja abrir la puerta sola
            self._referencia_sin_lectura = True
            try:
                avisos = getattr(self.estado, "avisos_ciclo", None)
                if not isinstance(avisos, list):
                    avisos = []
                    self.estado.avisos_ciclo = avisos
                # hora de pared: sello del registro, no un temporizador
                avisos.append({"clave": CLAVE_OBSERVACION_REFERENCIA, "sensor": nombre,
                               "hora": datetime.now().strftime("%H:%M"),
                               "fase": self._nombre_fase_actual()})
            except Exception:
                logger.exception("CicloState: no se pudo anotar la observación de Referencia")
            try:
                self.alarm_manager.activar(SEN_11, origen=s, sensor=nombre, fase=fase)
            except Exception:
                logger.exception("CicloState: no se pudo registrar SEN-11")

    def _fallar_por_referencia_liquido(self, ausentes) -> str:
        """Carga líquida (FC-08): donde la carga sólida activaría SEN-11, el
        ciclo termina en FALLO CIC-19 (mismo criterio de confirmación que
        SEN-11, sin debounce adicional). Protocolo de fallo normal, como
        CIC-12/13: el Principal y la presión siguen leyendo."""
        legibles = [nombre_legible(s) for s in ausentes]
        fase = self._fase_actual_legible()
        logger.error("CicloState: FALLO — Referencia %s sin lectura en %s con carga líquida",
                     ausentes, fase)
        self.estado.fase_ciclo = "SENSOR_AUSENTE"
        self._registrar_fallo(CIC_19, origen=ausentes[0], sensor=", ".join(legibles), fase=fase)
        self._protocolo.ejecutar()
        self._resultado_pendiente = CicloResultado.FALLO
        return CicloResultado.ESPERANDO_CONFIRMACION

    def _mantener_apertura_automatica(self):
        """Si finalizacion.apertura_automatica está activo, abre la puerta de
        descarga y confirma el ciclo sin esperar al operador. Solo se llama
        mientras _resultado_pendiente == COMPLETADO. Secuencia: espera fija
        (tiempo_espera_apertura) → espera a que temp_camara Y pres_camara
        estén en condición segura (mismo criterio fail-closed que el botón
        CONFIRMAR manual: sensor ausente no habilita nada; T29-04: rige el
        temp_max_apertura del programa, el del equipo solo si el programa no
        lo trae) → confirma solo cuando el estado
        observado de la puerta (no la sola respuesta de request_open)
        muestra que empezó a moverse. Mientras la puerta no responda
        (bloqueo mecánico, interlock, tipo de puerta sin actuador), reintenta
        cada _INTERVALO_REINTENTO_APERTURA_SEG segundos y avisa una sola vez
        por alarma no bloqueante si la denegación se sostiene más de
        _TIMEOUT_APERTURA_DENEGADA_SEG segundos — sin dejar de esperar."""
        if self.door_service is None:
            return
        if not self.cycle.get_param("finalizacion", "apertura_automatica", default=False):
            return
        # C-13.7b (DSC confirmada en la tanda 12; se conserva en FC-08, tanda
        # 21): con una Referencia sin lectura el ciclo pasa al flujo manual de
        # confirmación, para que alguien vea la observación
        if self.referencia_sin_lectura:
            return

        # Puerta sin actuador (manual): no hay nada que abrir. Se ignora el
        # parámetro en silencio, sin reintentos ni APERTURA_AUTOMATICA_DENEGADA (E1-4).
        puerta = "Puerta 2" if "Puerta 2" in self.door_service.doors else "Puerta 1"
        if not self.door_service.tiene_actuador(puerta):
            return

        if self._apertura_auto_t_inicio is None:
            self._apertura_auto_t_inicio = time.monotonic()

        tiempo_espera = self.cycle.get_param("finalizacion", "tiempo_espera_apertura", default=60)
        if tiempo_espera is None:
            tiempo_espera = 60
        elapsed = time.monotonic() - self._apertura_auto_t_inicio
        if elapsed < tiempo_espera:
            return

        # Principal del programa del ciclo (tanda §1.1); sin lectura = no seguro
        temp = self.estado.sensores_temp.get(sensor_principal(self.cycle))
        if not lectura_valida(temp):
            return

        # T29-04 (tanda 29): rige el del programa; el del equipo solo si el
        # programa no lo trae (antes, el menor de los dos). Sin ninguno, no abre.
        temp_max = camara_segura.temp_max_vigente(
            self.config, self.cycle.get_param("finalizacion", "temp_max_apertura", default=None))
        if temp_max is None:
            return

        if temp > temp_max:
            timeout_min = self.cycle.get_param("finalizacion", "timeout_temperatura", default=30)
            if timeout_min is None:
                timeout_min = 30
            timeout_seg = timeout_min * 60
            if not self._apertura_auto_alarmado and (elapsed - tiempo_espera) > timeout_seg:
                self._apertura_auto_alarmado = True
                self.alarm_manager.activar(
                    CIC_07, temp=temp, maximo=temp_max,
                    minutos=(elapsed - tiempo_espera) / 60)
            return

        pres = self.estado.sensores_pres.get("pres_camara")
        if not lectura_valida(pres):
            return
        presion_atm = self.config.get("presion_admosferica") or 101.3
        rango_atm   = self.config.get("rango_presion_atm")   or 20.0
        if abs(pres - presion_atm) > rango_atm:
            return

        estado_puerta = self.door_service.get_status(puerta)
        if estado_puerta in ("ABRIENDO", "ABIERTO"):
            if self._apertura_auto_alarmado:
                self.alarm_manager.resolver(CIC_07)
            if self._apertura_auto_alarmado_denegacion:
                self.alarm_manager.resolver(CIC_08)
            self.estado.set_flag("CICLO_CONFIRMADO", True)
            return

        ahora = time.monotonic()
        if (self._apertura_auto_ultimo_intento is not None
                and (ahora - self._apertura_auto_ultimo_intento) < _INTERVALO_REINTENTO_APERTURA_SEG):
            return
        self._apertura_auto_ultimo_intento = ahora

        if self._apertura_auto_denegada_desde is None:
            self._apertura_auto_denegada_desde = ahora

        _ok, motivo = self.door_service.request_open(puerta)

        if (not self._apertura_auto_alarmado_denegacion
                and (ahora - self._apertura_auto_denegada_desde) > _TIMEOUT_APERTURA_DENEGADA_SEG):
            self._apertura_auto_alarmado_denegacion = True
            self.alarm_manager.activar(
                CIC_08, puerta=puerta, motivo=motivo or "sin motivo reportado")

    # ------------------------------------------------------------------
    # Tanda 31 (ENT-01, ENT-02, ENT-12): entrega de la cámara
    # ------------------------------------------------------------------

    def _crear_entrega(self, ahora: float) -> EntregaCamara:
        espera = timeout_s = None
        if self._resultado_pendiente == CicloResultado.COMPLETADO:
            # mismos parámetros y defectos que _mantener_apertura_automatica
            # 12-nov (Cristian Cubides, opción B): la espera fija tiempo_espera_apertura
            # solo rige con la apertura automática activa; en la confirmación
            # manual la cámara se entrega en cuanto se cumplen las condiciones
            if self.cycle.get_param("finalizacion", "apertura_automatica",
                                    default=False) is True:
                espera = self.cycle.get_param("finalizacion", "tiempo_espera_apertura", default=60)
                if espera is None:
                    espera = 60
            else:
                espera = 0
            timeout_min = self.cycle.get_param("finalizacion", "timeout_temperatura", default=30)
            if timeout_min is None:
                timeout_min = 30
            try:
                timeout_s = float(timeout_min) * 60
            except (TypeError, ValueError):
                timeout_s = 30 * 60
        return EntregaCamara(self._resultado_pendiente, ahora, tiempo_espera_s=espera or 0,
                             timeout_s=timeout_s)

    def _actualizar_entrega(self, evaluar: bool) -> None:
        """Alimenta la decisión de entrega (una evaluación por tick con el
        resultado pendiente) y la publica en estado.entrega_camara. Falla
        cerrada: un error en la evaluación cuenta como cámara no segura; un
        error al publicar deja la entrega como no entregada."""
        ahora = time.monotonic()
        try:
            if self._entrega is None and self._resultado_pendiente is not None:
                self._entrega = self._crear_entrega(ahora)
            if self._entrega is None:
                return
            if evaluar and self._resultado_pendiente is not None:
                self._evaluar_entrega(ahora)
            self.estado.entrega_camara = self._entrega.publicar(
                ahora, self._resultado_pendiente is not None)
        except Exception:
            logger.exception("CicloState: no se pudo evaluar la entrega de la cámara")
            self.estado.entrega_camara = {"entregada": False, "motivos": [],
                                          "espera_restante_s": None,
                                          "forzable": self._resultado_pendiente is not None}

    def _evaluar_entrega(self, ahora: float) -> None:
        entrega = self._entrega
        ya_entregada = entrega.entregada
        ai_vigente, seq_ai = vigencia_ai.leer(self.estado)
        vigentes = self.datos_vigentes is True and ai_vigente is True
        temp_max_ciclo = self.cycle.get_param("finalizacion", "temp_max_apertura", default=None)
        try:
            segura, _ = camara_segura.evaluar(self.estado, self.config, [self.cycle],
                                              self.profile, datos_vigentes=vigentes,
                                              temp_max_ciclo=temp_max_ciclo)
            lista = [] if segura else camara_segura.motivos(
                self.estado, self.config, [self.cycle], self.profile,
                datos_vigentes=vigentes, temp_max_ciclo=temp_max_ciclo)
        except Exception:
            logger.exception("CicloState: camara_segura no evaluable; entrega retenida")
            segura, lista = False, []
        sellado = (self._resultado_pendiente != CicloResultado.COMPLETADO
                   and self._protocolo.sellado is True)
        entrega.actualizar(ahora, segura, lista, ai_vigente=vigentes, seq_ai=seq_ai,
                           sellado=sellado,
                           exige_seq=vigencia_ai.proveedor_de(self.estado) is not None)
        if entrega.entregada and not ya_entregada:
            logger.info("CicloState: cámara entregada (%s)", self._resultado_pendiente)
            # B2 (revisión tanda 31): también la que activó la apertura
            # automática (comparten la marca _apertura_auto_alarmado)
            if self._entrega_cic07 or self._apertura_auto_alarmado:
                self.alarm_manager.resolver(CIC_07)
            return
        # ENT-02: timeout de temperatura tras un COMPLETADO -> CIC-07 una vez
        # (misma alarma y valores que la apertura automática, que comparte la
        # marca: entre las dos se activa una sola vez)
        if entrega.timeout_vencido and not self._apertura_auto_alarmado:
            temp_alta = next((m for m in entrega.motivos
                              if getattr(m, "codigo", None) == "temp_alta"), None)
            if temp_alta is not None:
                self._apertura_auto_alarmado = True
                self._entrega_cic07 = True
                valores = temp_alta.valores
                self.alarm_manager.activar(
                    CIC_07, temp=valores.get("temp"), maximo=valores.get("temp_max"),
                    minutos=entrega.minutos_tras_espera(ahora))

    # ------------------------------------------------------------------
    # Tick principal
    # ------------------------------------------------------------------

    def run(self) -> str:
        """
        Llamar en cada tick del control loop mientras el estado sea CICLO.
        Devuelve CicloResultado.*.

        Flujo de confirmación:
          - Cuando el ciclo termina (COMPLETADO / FALLO / CANCELADO) el resultado
            se almacena en _resultado_pendiente y se devuelve ESPERANDO_CONFIRMACION.
          - La UI muestra el resultado y espera que el operador confirme.
          - Al confirmar, el endpoint /cycle/acknowledge activa CICLO_CONFIRMADO.
          - En el siguiente tick se devuelve el resultado real y la máquina transiciona.
        """

        # ── 0. ¿Pendiente de confirmación y ya confirmado? ────────────
        if self._resultado_pendiente is not None:
            # s3 (tanda 16): con el ciclo terminado no rige el aviso CIC-18
            # (las salidas las gobiernan el protocolo o el reposo)
            self._actualizar_aviso_corte_chaqueta(False)
            # P-7 (tanda 6): una cancelación que no llegó a procesarse (el
            # ciclo terminó por otra causa) no queda puesta
            if self.estado.get_flag("CICLO_CANCELADO"):
                self.estado.set_flag("CICLO_CANCELADO", False)
            # TMG-04 (E3): el paro se evalúa también con el resultado pendiente.
            # Paro activo = ALL_OFF continuo; al liberarlo, salidas en 0 y sin
            # avance automático hasta la confirmación (fin de ciclo §15.1-2).
            if self.estado.get_flag("PARO_EMERGENCIA"):
                if not self._paro_en_espera:
                    logger.error("CicloState: paro de emergencia con el resultado pendiente")
                self._paro_en_espera = True
                # una confirmación que entró durante el paro no vale (TMG-06 de T5)
                for bandera in ("CICLO_CONFIRMADO", "RESET_FALLA"):
                    if self.estado.get_flag(bandera):
                        self.estado.set_flag(bandera, False)
                # Tanda 31: las marcas de esa confirmación tampoco valen
                self.estado.confirmacion_forzada = None
                self.estado.confirmado_tras_paro = False
                self._actualizar_entrega(evaluar=False)
                self.set_do.apagar_por_paro()
                # A13 (tanda 28): un paro corta el secado tras fallo y no se
                # reanuda solo
                self._protocolo.cortar_secado("paro")
                return CicloResultado.ESPERANDO_CONFIRMACION
            # FC-08 (tanda 21): sin NO CONFORME ya no se exige reconocimiento
            if self.estado.get_flag("CICLO_CONFIRMADO"):
                logger.info(
                    "CicloState: confirmación recibida → %s", self._resultado_pendiente
                )
                self.estado.set_flag("CICLO_CONFIRMADO", False)
                resultado_final = self._resultado_pendiente
                self._resultado_pendiente = None
                # Tanda 31 (ENT-12): confirmado, ya no hay nada que forzar
                self._actualizar_entrega(evaluar=False)
                # F4 (tanda 16): fuera de ciclo no hay modo de vapor ni corte
                # de chaqueta del ciclo
                self.estado.modo_vapor = None
                self.estado.inhibir_vapor_chaqueta = False
                # PAM-02: fuera de ciclo no hay presión de trabajo
                self.estado.presion_trabajo = None
                self.estado.desfase_trabajo = None
                if resultado_final == CicloResultado.COMPLETADO:
                    self._armar_vaciado_chaqueta()
                return resultado_final
            # Mantener la válvula de reposo activa mientras se espera
            # confirmación: COMPLETADO limpio usa su propio monitor de
            # presión; el resto (FALLO/CANCELADO/emergencia) ya lo cubre
            # el protocolo de fallo, que corre continuamente. El drenaje
            # se mantiene sin importar la causa de fin de ciclo.
            # _mantener_drenaje() corre DESPUÉS de _protocolo.update(): si el
            # ALL_OFF inicial no se confirmó (confirmación perdida por caída del enlace),
            # update() reintenta reset_all_outputs() y apagaría el agua del
            # intercambiador justo después de que este método la encendiera.
            if self._paro_en_espera:
                # Paro liberado sin confirmar: nada se mueve (§15.2) y la
                # entrega no puede ocurrir (ENT-05: se confirma sin ella)
                self._actualizar_entrega(evaluar=False)
                return CicloResultado.ESPERANDO_CONFIRMACION
            if self._resultado_pendiente == CicloResultado.COMPLETADO:
                self._mantener_valvula_reposo()
                self._mantener_apertura_automatica()
            else:
                # 12-nov: el protocolo mira las puertas para el aire de reposo
                self._protocolo.di_vigentes = self.datos_vigentes is True
                self._protocolo.update()
            self._mantener_drenaje()
            # Tanda 31 (ENT-01/02): después del protocolo de este tick
            self._actualizar_entrega(evaluar=True)
            return CicloResultado.ESPERANDO_CONFIRMACION

        # ── 0a. D-CHQ / SAF-09 (tanda 16): corte de chaqueta de este tick,
        # antes de cualquier retorno temprano y del paso 5 (así ninguna rama
        # deja estado.inhibir_vapor_chaqueta con el valor de otro tick)
        corte_chaqueta = self._actualizar_corte_chaqueta()

        # ── 0b. T2-a: volvieron los datos tras la tolerancia por DI vencida
        if not self.estado.get_flag("PARO_EMERGENCIA"):
            self._cerrar_pausa_sin_datos()

        # ── 1. ¿El usuario canceló? (el paro domina: SAF-05 de T5) ─────
        if self.estado.get_flag("CICLO_CANCELADO") and not self.estado.get_flag("PARO_EMERGENCIA"):
            logger.warning("CicloState: CANCELADO por operador")
            self.estado.fase_ciclo = "CANCELADO"
            self._protocolo.ejecutar()
            self.estado.set_flag("CICLO_CANCELADO", False)
            self._resultado_pendiente = CicloResultado.CANCELADO
            return CicloResultado.ESPERANDO_CONFIRMACION

        # ── 2. ¿Paro de emergencia? ───────────────────────────────────
        if not self.estado.get_flag("PARO_EMERGENCIA"):
            # D8-2.9 (tanda 8, TMG-04): solo suma una trama DI DISTINTA y
            # nueva (la publica ControlLoop en estado.trama_di_nueva); varios
            # ticks que leen la misma trama cuentan una vez. Sin esa
            # información (None, o un estado que no la publica) se cuenta cada
            # tick, como antes de D8-2.9.
            nueva = getattr(self.estado, "trama_di_nueva", None)
            if self._di_vencida_desde is not None and nueva is not False:
                self._ticks_di_vigente += 1
                if self._ticks_di_vigente >= _TICKS_DI_VIGENTE_REINICIO:
                    self._di_vencida_desde = None
                    self._ticks_di_vigente = 0
        else:
            self._ticks_di_vigente = 0
            paro_real = bool(self.estado.get_flag("PARO_REAL"))
            if not paro_real:
                # P-3: trama DI vencida con el enlace hecho. Dentro de la
                # tolerancia no se aborta ni se mueve nada (como una caída
                # breve del enlace): la fase no corre con entradas viejas.
                ahora = time.monotonic()
                if self._di_vencida_desde is None:
                    # TMG-01 (revisión S2a): la tolerancia también cuenta
                    # desde la última DI válida
                    self._di_vencida_desde = self._inicio_tramo_sin_datos(ahora)
                    logger.warning("CicloState: trama DI vencida; tolerancia de %.0f s",
                                   _TOLERANCIA_DI_VENCIDA_SEG)
                if ahora - self._di_vencida_desde < _TOLERANCIA_DI_VENCIDA_SEG:
                    # T2-a: la fase no corre; su exposición queda en pausa
                    if self._pausa_sin_datos_desde is None:
                        self._pausa_sin_datos_desde = self._inicio_tramo_sin_datos(ahora)
                    # D8-2.7: si venía de una desconexión, el mismo tramo
                    # sigue ahora como tolerancia de DI
                    self._pausa_por_desconexion = False
                    # sin aporte de energía mientras no hay datos de entradas.
                    # s3 (tanda 16, V-02): también las fuentes de vapor (el
                    # SetOutput ya bloquea la que el equipo no tiene)
                    self.set_do.vapor_camara_off()
                    self.set_do.vapor_chaqueta_off()
                    for nombre in ("vapor_generador_off", "vapor_caldera_off"):
                        apagar = getattr(self.set_do, nombre, None)
                        if callable(apagar):
                            apagar()
                    return CicloResultado.EN_CURSO
            self._cerrar_pausa_sin_datos()      # T2-a: el tramo sin datos va al ticket
            if paro_real:
                logger.error("CicloState: ABORTADO por paro de emergencia")
                self.estado.fase_ciclo = "EMERGENCIA"
                self._registrar_fallo(SIS_01, estado="Ciclo")
            else:
                # U4 / P-3: con el enlace hecho pero la trama DI vencida no se
                # sabe si hay paro; el protocolo es el mismo (sin válvulas y con
                # confirmación), pero la causa es la comunicación, no SIS-01
                logger.error("CicloState: ABORTADO por trama DI vencida (fallo de comunicación)")
                self.estado.fase_ciclo = "FALLO_CONEXION"
                self._registrar_fallo(COM_03, origen="TARJETA_SIN_TRAMA_VALIDA",
                                      causa=codigo_visible("TARJETA_SIN_TRAMA_VALIDA"),
                                      motivo="Sin datos vigentes de las entradas del módulo E/S.",
                                      fase=self._fase_actual_legible())
            # §15.1: con el paro activo, ALL_OFF y ninguna válvula
            self._protocolo.ejecutar(abrir_valvulas=False)
            self._paro_en_espera = True
            self._resultado_pendiente = CicloResultado.FALLO
            return CicloResultado.ESPERANDO_CONFIRMACION

        # ── 2b. ¿Fallo de suministro eléctrico? ──────────────────────
        if self.estado.get_flag("FALLO_SUMINISTRO_ELECTRICO"):
            logger.error("CicloState: ABORTADO por fallo de suministro eléctrico")
            self.estado.fase_ciclo = "FALLO_SUMINISTRO"
            fase = self._fase_actual_legible()
            self._registrar_fallo(SUM_01, origen=fase, fase=fase)
            self._protocolo.ejecutar()
            self._resultado_pendiente = CicloResultado.FALLO
            return CicloResultado.ESPERANDO_CONFIRMACION

        # ── 3. Verificar puertas y empaque ────────────────────────────
        puertas_ok, fase_fallo, codigo, valores = self._verificar_puertas()
        if not puertas_ok:
            logger.error("CicloState: FALLO de seguridad — %s", fase_fallo)
            self.estado.fase_ciclo = fase_fallo
            self._registrar_fallo(codigo, origen=valores["puerta"],
                                  fase=self._fase_actual_legible(), **valores)
            # S1: empaque sin lectura = transductor sin señal, mismo criterio
            # que SEN-04/05 (solo la lenta)
            self._protocolo.ejecutar(solo_lenta=(codigo == SEN_08))
            self._resultado_pendiente = CicloResultado.FALLO
            return CicloResultado.ESPERANDO_CONFIRMACION

        # ── 4. Verificar sensores críticos ────────────────────────────
        # C-13.7b (tanda 12, opción B confirmada 24-oct; reemplaza la DECISIÓN
        # SIN CONFIRMAR de la tanda §1.1): el Principal sin lectura falla
        # (SEN-02); una Referencia sin lectura NO aborta: SEN-11 no bloqueante
        # y observación del ciclo (FC-08, tanda 21; antes NO CONFORME), sin
        # apertura automática; con carga líquida, FALLO CIC-19. Corre antes de
        # fase.update() (C-10.1).
        # SEN-01 de T2: un 0 del sensor de temperatura es "sin señal" (mismo
        # criterio que estado_sensor y temp_seguridad)
        ausentes = [
            s for s in sensores_en_uso(self.cycle)
            if not lectura_valida(self.estado.sensores_temp.get(s))
            or self.estado.sensores_temp.get(s) == 0
        ]
        # S1 (tanda 8, D8-1.2/1.4): transductor de presión sin lectura (el
        # convertidor entrega None, nunca 0). FALLO con código propio, vapor
        # cortado (ALL_OFF) y venteo solo por la lenta: el protocolo no lo
        # toma como vacío ni abre el aire atmosférico. Tiene prioridad sobre
        # SEN-02 si también falta una temperatura (queda en el registro).
        pres_ausentes = presion_sin_lectura.sin_lectura(self.estado, self._pres_vigilados)
        if pres_ausentes:
            logger.error("CicloState: SENSOR_AUSENTE — presión sin lectura %s (temperatura: %s)",
                         pres_ausentes, ausentes or "—")
            self.estado.fase_ciclo = "SENSOR_AUSENTE"
            fase = self._fase_actual_legible()
            canal = pres_ausentes[0]
            self._registrar_fallo(presion_sin_lectura.CODIGO_EN_CICLO[canal],
                                  origen=nombre_legible(canal), fase=fase)
            self._protocolo.ejecutar(solo_lenta=True)
            self._resultado_pendiente = CicloResultado.FALLO
            return CicloResultado.ESPERANDO_CONFIRMACION
        principal_ausente = sensor_principal(self.cycle) in ausentes
        if ausentes and not principal_ausente:
            # FC-08 (tanda 21): carga líquida → FALLO CIC-19; sólida → SEN-11
            if self._carga_liquida():
                return self._fallar_por_referencia_liquido(ausentes)
            self._marcar_referencias_sin_lectura(ausentes)
        elif ausentes:
            logger.error("CicloState: SENSOR_AUSENTE — %s", ausentes)
            self.estado.fase_ciclo = "SENSOR_AUSENTE"
            fase = self._fase_actual_legible()
            legibles = [nombre_legible(s) for s in ausentes]
            self._registrar_fallo(SEN_02, origen=fase,
                                  sensores=", ".join(legibles), fase=fase)
            # P-2 (tanda 6): con el Principal perdido NO se sigue con la
            # Referencia: el ciclo falla y se ventea solo por la lenta.
            if self._fase_en_enfriamiento_con_contrapresion():
                # D8-2.10: líquidos en modos 4/5 quedan sellados (lo
                # decide el protocolo según el tipo de carga)
                self._protocolo.ejecutar(solo_lenta=True,
                                         en_enfriamiento_contrapresion=True)
            else:
                self._protocolo.ejecutar(solo_lenta=True)
            self._resultado_pendiente = CicloResultado.FALLO
            return CicloResultado.ESPERANDO_CONFIRMACION

        # ── 5. Mantener presión de chaqueta y temperatura de drenaje ──
        self._mantener_chaqueta()
        self._mantener_drenaje()

        # ── 6. ¿Ya se completaron todas las fases? ────────────────────
        if self._fase_idx >= len(self._fases):
            logger.info("CicloState: COMPLETADO — todas las fases finalizadas")
            self._marcar_completado()
            return CicloResultado.ESPERANDO_CONFIRMACION

        # ── 7. Ejecutar la fase actual ────────────────────────────────
        fase = self._fases[self._fase_idx]
        resultado = fase.update()
        # D-CHQ / SAF-09: el corte prevalece sobre la orden de la fase en el
        # mismo tick (también PRECALENTAMIENTO y SECADO, que encienden la
        # chaqueta por su cuenta)
        if corte_chaqueta:
            self.set_do.vapor_chaqueta_off()

        if resultado == FaseResult.EN_CURSO:
            return CicloResultado.EN_CURSO

        elif resultado == FaseResult.COMPLETADO:
            logger.info("CicloState: fase %s completada", fase.name)
            self._fase_idx += 1

            if self._fase_idx >= len(self._fases):
                logger.info("CicloState: COMPLETADO")
                self._marcar_completado()
                return CicloResultado.ESPERANDO_CONFIRMACION

            # Avanzar a la siguiente fase
            siguiente = self._fases[self._fase_idx]
            siguiente.reset()
            self.estado.fase_ciclo = siguiente.name
            logger.info("CicloState: avanzando a fase %s", siguiente.name)
            return CicloResultado.EN_CURSO

        elif resultado == FaseResult.FALLO:
            logger.error("CicloState: FALLO en fase %s", fase.name)
            self.estado.fase_ciclo = f"FALLO_{fase.name}"
            self._registrar_fallo_de_fase(fase.name, fase)
            self._protocolo.ejecutar()
            self._resultado_pendiente = CicloResultado.FALLO
            return CicloResultado.ESPERANDO_CONFIRMACION

        # Fallback (no debería ocurrir)
        return CicloResultado.EN_CURSO

    # ------------------------------------------------------------------
    # Aborto forzado por el ControlLoop (fuera del tick normal de run())
    # ------------------------------------------------------------------

    def abortar_por_desconexion(self, segundos: float = 5.0):
        """Llamado por ControlLoop cuando la comunicación con el módulo E/S lleva caída
        más que su tolerancia (ControlLoop._TOLERANCIA_DESCONEXION_SEG)
        durante un ciclo en curso. run() no puede detectarlo por sí mismo
        porque, sin conexión, el ControlLoop deja de invocar
        state_machine.update() (no hay datos frescos de sensores) — así que
        el aborto se dispara directamente desde ControlLoop en vez de
        esperar al siguiente tick normal."""
        if self._resultado_pendiente is not None:
            return  # ya se estaba abortando/terminando por otra causa

        self._cerrar_pausa_sin_datos()          # T2-a
        logger.error("CicloState: ABORTADO por pérdida de comunicación con el módulo E/S")
        self.estado.fase_ciclo = "FALLO_CONEXION"
        fase = self._fase_actual_legible()
        self._registrar_fallo(COM_02, origen=fase, segundos=segundos, fase=fase)
        self._ejecutar_protocolo_respetando_paro()
        self._resultado_pendiente = CicloResultado.FALLO

    def abortar_por_falla_io(self, alarm_id: str, motivo: str):
        """Llamado por ControlLoop cuando el módulo E/S informa una falla
        durante un ciclo en curso: watchdog disparado, reinicio, expansor
        fuera de línea o salidas que no siguen lo comandado (E6; MOD-12).
        Análogo a abortar_por_desconexion(): el
        enlace puede quedar sin handshake (WD/BOOT) y entonces run() no corre,
        así que el aborto y el protocolo de fallo se disparan desde aquí.

        Devuelve True si abortó; False si el ciclo ya se estaba terminando
        por otra causa (el ControlLoop entonces la reporta como fuera de
        ciclo, TMG-07)."""
        if self._resultado_pendiente is not None:
            return False  # ya se estaba abortando/terminando por otra causa

        self._cerrar_pausa_sin_datos()          # T2-a
        logger.error("CicloState: ABORTADO por falla del módulo E/S (%s): %s",
                     alarm_id, motivo)
        self.estado.fase_ciclo = "FALLO_IO"
        # P5: resultado FALLO_IO con el id del módulo E/S como causa (origen
        # de COM-03, que es FALLO_CRITICO y no se despeja sola).
        # MES-04: la causa es texto de la descripción (se muestra); el origen
        # sigue siendo el código guardado (clave de la alarma)
        self._registrar_fallo(COM_03, origen=alarm_id, causa=codigo_visible(alarm_id), motivo=motivo,
                              fase=self._fase_actual_legible())
        self._ejecutar_protocolo_respetando_paro()
        self._resultado_pendiente = CicloResultado.FALLO
        return True
