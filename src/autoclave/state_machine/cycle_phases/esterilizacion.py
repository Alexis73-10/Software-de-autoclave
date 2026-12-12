# state_machine/cycle_phases/esterilizacion.py
#
# FASE 6 — ESTERILIZACIÓN
#
# Sostiene la cámara en vapor saturado a temperatura_esterilizacion durante
# tiempo_esterilizacion minutos. No hay tramo de aproximación (viene ya
# validada de CALENTAMIENTO): dos tramos internos, bidireccionales entre sí,
# evaluados en cada tick:
#   RECUPERACION   entra si T < T_est + brecha_segura_temperatura
#                  O P < P_sat(T_est) + brecha_segura_presion (reacción inmediata;
#                  CRI-02, tanda 35: el margen se mide SOBRE Psat, antes bajo)
#                  -> vapor_camara ON continuo, salvo el techo de control
#                  P >= P_control_max -> OFF hasta P < P_control_max - 2 kPa
#                  (C-08.3, tanda 12; histéresis: DECISIÓN SIN CONFIRMAR)
#   PWM_ACTIVO     sale de RECUPERACION solo si (C-08.2, histéresis de salida)
#                  T >= T_est + brecha_segura_temperatura + _HIST_RECUP_TEMP_K
#                  Y P >= P_sat(T_est) + brecha_segura_presion + _HIST_RECUP_PRES_KPA
#                  -> vapor_camara en PWM, banda fija [-2,+1] kPa sobre la
#                  consigna de la fase P_sp (A14-M1, tanda 28), techo de
#                  control P_control_max = P_sat(T_est) + presion_add_esterilizacion
#                  (fuerza OFF sin importar la banda)
#
# A14-M1 (tanda 28, aprobado por Cristian Cubides): la banda PWM ya no sigue a
# P_sat(T_actual) (realimentaba el alza de temperatura hasta el techo). Se
# ancla a P_sp = P_sat(T_est + brecha_segura_temperatura + _HIST_RECUP_TEMP_K),
# la presión de saturación de la salida de RECUPERACION, calculada una sola vez
# al entrar a la fase. Banda [P_sp - 2, P_sp + 1]. Todo lo demás (techo,
# histéresis de 2 kPa, aislamiento, RECUPERACION y C-08, factor e intervalo)
# no cambia.
#
# El disparador por presión (brecha_segura_presion) cubre el caso en que la
# presión cae de forma sostenida mientras la temperatura se mantiene cerca
# o por encima del setpoint (fuga por descompresion_lenta, que corre
# enclavada abierta durante toda la fase, más rápido de lo que el duty
# cycle de PWM_ACTIVO puede compensar).
#
# escape_lento y escape_rapido corren con temporizadores de dos estados
# independientes en paralelo durante toda la fase, sin depender del tramo
# activo.
#
# Conteo de exposición: se fija al entrar a la fase (t_inicio +
# tiempo_esterilizacion). Se corre hacia adelante el tiempo sin datos de la
# módulo E/S (pausar_exposicion, con tope CIC-11) y el tiempo sin lectura del
# Principal o de la presión (C-10.2, tanda 12; sin tope propio: CicloState ya
# falla con SEN-02/SEN-04 en ese caso). Una excursión confirmada de una
# Referencia lo DETIENE y, al volver a la banda, lo REINICIA desde cero
# (C-13, tanda 12). F0 no se reinicia; su timeout (2 x tiempo) no cambia.
#
# Fallas (P6 / D-14.6, tanda 16: debounce ACUMULADO, DebounceAcumulado(5, 10):
# se confirma con 5 s fuera de rango sumados dentro de los últimos 10 s, en
# monotonic; antes, C-07.2 tanda 12, 5 s continuos que una sola lectura dentro
# de rango reiniciaba, y una señal oscilante nunca confirmaba):
#   - temp/pres alta/baja del Principal, siempre contra temperatura_esterilizacion
#     fija (nunca T_actual);
#   - saturación (C-03, solo carga sólida): dT = Tsat(P) - T_principal;
#     dT > +2 K -> CIC-12 (aire / no condensables); dT < -2 K -> CIC-13
#     (vapor sobrecalentado o falla de la sonda);
#   - Referencia fuera de banda (un debounce por Referencia para confirmar la
#     excursión) sin volver en timeout_excursion_referencia -> CIC-14 (C-13.4);
#   - P5 / D-14.5: la siguiente excursión confirmada después de
#     max_reinicios_exposicion reinicios del conteo -> CIC-17.
# La fase no completa con una falla en conteo (condición activa en el último
# tick, `en_conteo`; V12, SAF-01).
# Una Referencia sin lectura no participa en C-13 (C-13.7b): la vigila
# CicloState (SEN-11, ciclo NO CONFORME, sin abortar). Si su excursión ya
# estaba confirmada, la exposición sigue detenida y CIC-14 sigue corriendo
# (P8 / D-14.8).
#
# SAF-05 (P8, tanda 16): el tramo sin lectura que se descuenta de la
# exposición empieza en la última lectura válida, no en el primer tick sin
# dato.
#
# VCH (tanda 16, solo modo chaqueta: estado.modo_vapor == "chaqueta"):
#   - vapor_chaqueta la decide la cascada CAS-02 (ver abajo); nunca se
#     enciende con estado.inhibir_vapor_chaqueta (corte D-CHQ, sin suministro
#     o sin lectura de pres_chaqueta, que fija CICLO).
#   - vapor_camara se ordena ON en cada tick mientras no haya aislamiento.
#   - Aislamiento VCH-AIS (estado.aislamiento_camara, compartido con
#     CALENTAMIENTO): entra en P >= P_control_max, sale con P <=
#     P_control_max - histeresis_cierre_camara sostenida 3 s. Mientras dura,
#     vapor_camara y vapor_chaqueta OFF forzadas. Reemplaza al techo con
#     histéresis de RECUPERACION (C-08.3) y al techo del PWM: un solo
#     mecanismo de techo. F0 y el conteo de exposición siguen.
#     Sostenido más de timeout_aislamiento_camara -> CIC-15; max_aislamientos
#     en ventana_aislamientos_camara -> CIC-16.
#   - Sin lectura del Principal o de la presión: vapor_chaqueta OFF y
#     vapor_camara abierta, salvo un aislamiento en curso (no se reabre a
#     ciegas una cámara aislada; DECISIÓN SIN CONFIRMAR).
#   - COMPLETADO y FALLO: las dos OFF.
#
# CAS-02 (tanda 33, planeacion_control_cascada_chaqueta.md §3, decisiones de
# Cristian Cubides del 7-nov): en modo chaqueta vapor_chaqueta la decide en cada tick
# la cascada (cascada_chaqueta.py) con p_ref = P_sp (A14-M1) y p_techo =
# P_control_max; reemplaza en esta fase al PWM, al corte A14-M2 y a la
# exención M2-REC-01 (retirados de esta fase). El nivel lo decide solo la
# presión de cámara: RECUPERACION (_en_recuperacion) se sigue calculando para
# el log y la publicación pero no decide la válvula, y factor_esterilizacion e
# intervalo_segmentos_ester no se usan en modo chaqueta (siguen en modo
# cámara). Prevalecen: aislamiento VCH-AIS, inhibir_vapor_chaqueta, falta de
# lectura del Principal o de la presión de cámara (OFF) y el corte duro de
# CICLO después de update(). El estado de la válvula de la cascada se
# sincroniza con la orden realmente dada (OFF por prevalencia = OFF para su
# histéresis). Publicación de solo lectura en estado.cascada_chaqueta
# ({nivel, consigna, valvula}, con valvula = orden aplicada); None al entrar,
# en COMPLETADO/FALLO y en modo cámara. El modo cámara no cambia.
#
# CRI (tanda 35, planeacion_cascada_integral.md): CRI-01, la consigna de banda
# de la cascada lleva acción integral (cascada_chaqueta.py) y parte del dp que
# CALENTAMIENTO publicó al completar, nunca bajo margen_chaqueta_est
# (corrección MEDIA-2); con aislamiento o inhibir_vapor_chaqueta la integral
# solo puede bajar, sin lectura del Principal o de la presión se congela
# (corrección ALTA-1), y se publica `dp`. CRI-02, el nivel «baja» de la cascada usa p_baja =
# min(Psat(T_est) + brecha_segura_presion, P_sp - 1) en lugar de P_sp - 2
# (log una vez por fase si recorta; DECISIÓN SIN CONFIRMAR). Segunda revisión
# de seguridad, MEDIA-B: p_baja nunca bajo Psat(T_est) + PISO_P_BAJA_KPA
# (salvo que el piso alcance P_sp - 1: rige P_sp - 1) y brecha_segura_presion
# ausente o ilegible usa el valor de fábrica con aviso, no 0.

import math
import time
import logging
from autoclave.core.runtime.steam import p_saturacion_kpa, t_saturacion_c
from autoclave.core.runtime.sensores_ciclo import NOMBRES
from autoclave.state_machine.alarms.catalogo import (
    CIC_09, CIC_11, CIC_12, CIC_13, CIC_14, CIC_15, CIC_16, CIC_17)
from autoclave.core.runtime import motivos_fase
# integración tanda 16: nombre de fase legible en CIC-15/16, como en CALENTAMIENTO
from autoclave.state_machine.alarms.catalogo import nombre_legible
from autoclave.core.managers import limites_equipo as le
from autoclave.core.managers import catalogo_parametros
from autoclave.installation.profile import MODO_CHAQUETA
from .aislamiento_camara import AislamientoCamara
from .cascada_chaqueta import CascadaChaqueta
from . import corte_chaqueta_consigna as ccc
from .debounce_acumulado import DebounceAcumulado
from .calentamiento import tolerancia_aire_kpa
from .base_fase import BaseFase, FaseResult

logger = logging.getLogger(__name__)

# P6 / D-14.6 (tanda 16; DECISIÓN SIN CONFIRMAR, a reajustar con el banco):
# segundos fuera de rango acumulados dentro de la ventana antes de FALLO. Rige
# las 4 fallas del Principal, C-03 y la confirmación de excursión de C-13.
_DEBOUNCE_FALLA_S = 5.0
_DEBOUNCE_VENTANA_S = 10.0
_CLAVES_FALLA = ("temp_alta", "temp_baja", "pres_alta", "pres_baja",
                 "aire", "sobrecalentado")
# C-03: umbral de |Tsat(P) - T_principal| (K). PAM-05: rige solo el lado de
# vapor sobrecalentado (CIC-13); el de aire (CIC-12) pasa a kPa con
# calentamiento.tolerancia_aire_kpa (nunca más permisivo que estos 2 K)
_UMBRAL_SATURACION_K = 2.0
# PAM-04: P_sp heredada nunca sobre P_control_max - este margen (la banda alta
# P_sp + 1 queda al menos 2 kPa bajo el techo). DECISIÓN SIN CONFIRMAR
_MARGEN_PSP_TECHO_KPA = 3.0
# PAM-04 (6.4): línea informativa del ticket al entrar a la fase
CLAVE_TICKET_PRESION_TRABAJO = "ticket_ciclo.presion_trabajo"
# C-08.2: histéresis de salida de RECUPERACION
_HIST_RECUP_TEMP_K = 0.3
_HIST_RECUP_PRES_KPA = 1.0
# C-08.3 (DECISIÓN SIN CONFIRMAR, tanda 12): histéresis del techo de control
# en RECUPERACION: OFF en P >= P_control_max, ON de nuevo bajo P_control_max - 2
_HIST_TECHO_KPA = 2.0
_BANDA_PWM_BAJA = 2.0  # kPa por debajo de P_sp -> vapor ON forzado (A14-M1)
_BANDA_PWM_ALTA = 1.0  # kPa por encima de P_sp -> vapor OFF forzado (A14-M1)
# CRI-02 (DECISIÓN SIN CONFIRMAR): el umbral «baja» de la cascada nunca sobre
# P_sp - este margen (si no, la cascada quedaría siempre en «baja»)
_MARGEN_P_BAJA_CASCADA_KPA = 1.0
# Segunda revisión de seguridad, MEDIA-B (DECISIÓN SIN CONFIRMAR): el umbral
# «baja» de la cascada nunca bajo Psat(T_est) + este piso (con
# brecha_segura_presion 0 quedaría a 0,1 K de la falla de temperatura baja),
# salvo que el piso alcance P_sp - _MARGEN_P_BAJA_CASCADA_KPA: entonces rige
# ese tope (nunca se solapa con «alta»)
PISO_P_BAJA_KPA = 1.5
# MEDIA-B: esterilizacion.brecha_segura_presion ausente o ilegible usa el
# valor de fábrica de los programas (cycles/factory/*.json, 1,5 kPa, rango
# 0-20) con aviso en el log, no 0 en silencio
_BRECHA_SEGURA_PRESION_DEFECTO_KPA = 1.5
_BRECHA_SEGURA_PRESION_RANGO_KPA = (0.0, 20.0)
# D8-2.8 (tanda 8): tope de la suma de pausas sin datos del módulo E/S en una
# exposición (parámetro del equipo pausa_max_esterilizacion_s)
_PAUSA_MAX_DEFECTO_S = 30.0
_PAUSA_MAX_RANGO_S = (5.0, 120.0)
# C-13.4: esterilizacion.timeout_excursion_referencia (min); el JSON lo pone
# J12, aquí el defecto y el rango por si falta o es inválido
_TIMEOUT_EXCURSION_DEFECTO_MIN = 5
_TIMEOUT_EXCURSION_RANGO_MIN = (1, 30)
# VCH §5: esterilizacion.histeresis_cierre_camara (kPa); el JSON lo pone s4
_HIST_CIERRE_DEFECTO_KPA = 3.0
_HIST_CIERRE_RANGO_KPA = (1.0, 10.0)
# P5 / D-14.5: esterilizacion.max_reinicios_exposicion (int)
_MAX_REINICIOS_DEFECTO = 3
_MAX_REINICIOS_RANGO = (0, 10)


def _numero(valor) -> bool:
    return (isinstance(valor, (int, float)) and not isinstance(valor, bool)
            and math.isfinite(valor))


class EsterilizacionFase(BaseFase):

    name = "ESTERILIZACION"

    def reset(self):
        self._inicializado = False
        self._timer_fin = None
        self._timer_timeout_max = None
        self._solo_f0 = False
        self._tiempo_seg = None
        self._en_recuperacion = True
        self._techo_recup_off = False
        # A14-M1: consigna fija de la banda PWM (kPa), al entrar a la fase
        self.p_sp = None
        # CAS-02: cascada de vapor_chaqueta, una por fase (solo modo chaqueta).
        # CRI-01: parte del dp que CALENTAMIENTO dejó en estado.cascada_chaqueta
        # al completar (misma carga), nunca bajo margen_chaqueta_est (MEDIA-2);
        # sin dato, margen_chaqueta_est
        self._cascada = CascadaChaqueta(dp_inicial=self._dp_inicial())
        self.estado.cascada_chaqueta = None
        # CRI-02: el recorte de p_baja a P_sp - 1 se registra una vez por fase
        self._p_baja_recorte_registrado = False
        # MEDIA-B: piso de p_baja y brecha_segura_presion ilegible, una línea
        # de log por fase cada uno
        self._p_baja_piso_registrado = False
        self._brecha_p_defecto_registrado = False

        # P6 / D-14.6: debounce acumulado de cada condición de falla
        self._debounce: dict[str, DebounceAcumulado] = {
            clave: DebounceAcumulado(_DEBOUNCE_FALLA_S, _DEBOUNCE_VENTANA_S)
            for clave in _CLAVES_FALLA}
        # C-13: por Referencia fuera de banda {"desde", "tmin", "tmax",
        # "confirmada"}; CIC-09 una sola vez por ciclo y sensor
        self._ref_fuera: dict[str, dict] = {}
        self._ref_alertada: set[str] = set()
        # P6: debounce de confirmación de excursión, uno por Referencia
        self._ref_debounce: dict[str, DebounceAcumulado] = {}
        # P5 / D-14.5: reinicios del conteo de exposición por C-13.3
        self.reinicios_exposicion = 0
        # C-10.2: inicio del tramo en curso sin lectura del Principal o la presión
        self._sin_lectura_desde = None
        self.sin_lectura_s = 0.0
        # SAF-05: instante (monotonic) de la última lectura válida de los dos
        self._ultima_lectura_valida = None

        # Temporizadores de dos estados (vapor PWM, escape lento, escape rápido)
        self._t_pulso_pwm = None
        self._pwm_abierto = False
        self._t_pulso_lento = None
        self._lento_abierto = False
        self._t_pulso_rapido = None
        self._rapido_abierto = False

        # D8-2.8: segundos de pausa acumulados en esta exposición y alarma
        # propia con que CicloState registra el fallo (None = CIC-04)
        self.pausa_total_s = 0.0
        self.alarma_fallo = None

        self.estado.fase_en_sostenimiento = False
        # C-13.7: restante de exposición para la pantalla (None fuera de la fase)
        self.estado.exposicion_restante_s = None
        # LLF A-1: total del conteo de exposición (None fuera de la fase)
        self.estado.exposicion_total_s = None

    # ------------------------------------------------------------------
    # Parámetros
    # ------------------------------------------------------------------

    def _pausa_max_s(self) -> float:
        """pausa_max_esterilizacion_s del equipo, recortado a 5-120 s; sin un
        valor numérico válido, 30 s."""
        try:
            valor = self.config.get("pausa_max_esterilizacion_s")
        except Exception:
            valor = None
        if not _numero(valor):
            return _PAUSA_MAX_DEFECTO_S
        bajo, alto = _PAUSA_MAX_RANGO_S
        return min(max(float(valor), bajo), alto)

    def _timeout_excursion_min(self) -> float:
        """C-13.4: timeout_excursion_referencia (min), recortado a 1-30; sin
        un valor numérico válido, 5 min."""
        try:
            valor = self.cycle.get_param("esterilizacion", "timeout_excursion_referencia",
                                         default=_TIMEOUT_EXCURSION_DEFECTO_MIN)
        except Exception:
            valor = None
        if not _numero(valor):
            return float(_TIMEOUT_EXCURSION_DEFECTO_MIN)
        bajo, alto = _TIMEOUT_EXCURSION_RANGO_MIN
        return float(min(max(valor, bajo), alto))

    def _histeresis_cierre_kpa(self) -> float:
        """VCH §5: histeresis_cierre_camara (kPa), recortada a 1-10; sin un
        valor numérico válido, 3 kPa."""
        try:
            valor = self.cycle.get_param("esterilizacion", "histeresis_cierre_camara",
                                         default=_HIST_CIERRE_DEFECTO_KPA)
        except Exception:
            valor = None
        if not _numero(valor):
            return _HIST_CIERRE_DEFECTO_KPA
        bajo, alto = _HIST_CIERRE_RANGO_KPA
        return float(min(max(float(valor), bajo), alto))

    def _max_reinicios(self) -> int:
        """P5 / D-14.5: max_reinicios_exposicion (int), recortado a 0-10; sin
        un valor numérico válido, 3. Un valor no entero se trunca hacia abajo
        (más conservador)."""
        try:
            valor = self.cycle.get_param("esterilizacion", "max_reinicios_exposicion",
                                         default=_MAX_REINICIOS_DEFECTO)
        except Exception:
            valor = None
        if not _numero(valor):
            return _MAX_REINICIOS_DEFECTO
        bajo, alto = _MAX_REINICIOS_RANGO
        return int(min(max(math.floor(valor), bajo), alto))

    def _carga_solida(self) -> bool:
        """C-03 solo con globals.tipo_carga = "solido" (defecto). Un valor
        desconocido se trata como sólido (se vigila: falla segura)."""
        try:
            tipo = self.cycle.get_param("globals", "tipo_carga", default="solido")
        except Exception:
            tipo = "solido"
        return tipo != "liquido"

    # ------------------------------------------------------------------
    # Estado expuesto
    # ------------------------------------------------------------------

    def _modo_chaqueta(self) -> bool:
        """VCH-SEL: modo chaqueta solo con estado.modo_vapor == "chaqueta"
        (lo fija CicloState.reset()); cualquier otro valor es modo cámara."""
        return getattr(self.estado, "modo_vapor", None) == MODO_CHAQUETA

    @property
    def controla_vapor_chaqueta(self) -> bool:
        """VCH §4.7: en modo chaqueta la fase controla vapor_chaqueta y CICLO
        (_mantener_chaqueta) no debe tocarla."""
        return self._modo_chaqueta() is True

    def _inhibir_chaqueta(self) -> bool:
        """D-CHQ: corte de chaqueta fijado por CICLO antes de update()."""
        return getattr(self.estado, "inhibir_vapor_chaqueta", None) is True

    def _aislamiento(self) -> AislamientoCamara:
        """VCH-AIS: la instancia del ciclo (compartida con CALENTAMIENTO); si
        el estado no trae una (dobles de prueba), se crea y se asigna."""
        ais = getattr(self.estado, "aislamiento_camara", None)
        if not isinstance(ais, AislamientoCamara):
            ais = AislamientoCamara()
            self.estado.aislamiento_camara = ais
        return ais

    @property
    def exposicion_detenida(self) -> bool:
        """C-13.2: hay una excursión de Referencia confirmada en curso."""
        return any(r["confirmada"] for r in self._ref_fuera.values())

    def _publicar_restante(self, now) -> None:
        """C-13.7: segundos de exposición que faltan (para la pantalla).
        Detenida: el conteo volverá a empezar completo al retornar."""
        try:
            # F0E-04: con «solo F0» no hay conteo de tiempo que mostrar
            if (self._timer_fin is None or self._tiempo_seg is None
                    or getattr(self, "_solo_f0", False) is True):
                restante = None
            elif self.exposicion_detenida:
                restante = float(self._tiempo_seg)
            else:
                restante = max(0.0, self._timer_fin - now)
            # LLF A-1: total del conteo (el mismo _tiempo_seg que fija
            # _timer_fin). ORDEN: el total se publica ANTES que el restante
            # (el lector HTTP está en otro hilo).
            total = float(self._tiempo_seg) if restante is not None else None
            self.estado.exposicion_total_s = total
            self.estado.exposicion_restante_s = restante
        except Exception:
            logger.debug("Esterilización: no se pudo publicar el restante", exc_info=True)

    # ------------------------------------------------------------------
    # Salidas y resultados
    # ------------------------------------------------------------------

    def _apagar_salidas(self):
        self.set_do.vapor_camara_off()
        if self._modo_chaqueta():
            # VCH: COMPLETADO y FALLO cierran también la chaqueta
            self.set_do.vapor_chaqueta_off()
            self._cascada.valvula = False
        self.set_do.descompresion_lenta_off()
        self.set_do.descompresion_rapida_off()
        self.estado.fase_en_sostenimiento = False
        # CAS-02: fuera de la fase no hay cascada publicada
        self.estado.cascada_chaqueta = None

    def _fallo(self, mensaje: str) -> FaseResult:
        logger.error("Esterilización: FALLO — %s", mensaje)
        self._apagar_salidas()
        # C-13.5: una excursión en curso también queda en el ticket
        try:
            ahora = time.monotonic()
            for sensor, registro in list(self._ref_fuera.items()):
                if registro["confirmada"]:
                    self._anotar_excursion(sensor, registro, ahora)
            self._ref_fuera.clear()
        except Exception:
            logger.exception("Esterilización: no se pudieron anotar las excursiones abiertas")
        self.estado.motivo_fallo = mensaje
        # LLF A-1: primero el restante, luego el total
        self.estado.exposicion_restante_s = None
        self.estado.exposicion_total_s = None
        return FaseResult.FALLO

    def _fallo_propio(self, codigo_alarma, valores: dict, motivo) -> FaseResult:
        """Mecanismo de CIC-11: CicloState registra `alarma_fallo`."""
        self.alarma_fallo = (codigo_alarma, valores)
        return self._fallo(motivo)

    def _confirmada(self, clave: str, condicion: bool, now: float) -> bool:
        """P6 / D-14.6: True si `condicion` suma _DEBOUNCE_FALLA_S dentro de
        los últimos _DEBOUNCE_VENTANA_S y está activa ahora."""
        return self._debounce[clave].actualizar(condicion, now)

    def _falla_en_conteo(self) -> bool:
        """V12 (SAF-01): alguna condición de falla activa en su último tick."""
        return any(d.en_conteo for d in self._debounce.values())

    # ------------------------------------------------------------------
    # Pausas de la exposición
    # ------------------------------------------------------------------

    def pausar_exposicion(self, segundos) -> None:
        """T2-a (tanda 7, decisión 1.3 de Cristian Cubides): los segundos de
        tolerancia por DI vencida (la fase no corrió, vapor cortado) no cuentan
        como exposición: el fin del conteo se corre esos segundos. Antes de
        iniciar el conteo no hay nada que correr. El timeout de F0 no cambia."""
        if self._timer_fin is None:
            return
        if not _numero(segundos) or segundos <= 0:
            return
        self._timer_fin += segundos
        self.pausa_total_s += segundos
        logger.warning("Esterilización: exposición en pausa %.1f s (sin datos del módulo E/S)",
                       segundos)

    def _correr_por_sin_lectura(self, now) -> None:
        """C-10.2: volvió la lectura del Principal y de la presión; el fin de
        la exposición se corre el tramo sin datos (no suma a pausa_total_s)."""
        desde = self._sin_lectura_desde
        if desde is None:
            return
        self._sin_lectura_desde = None
        hueco = max(0.0, now - desde)
        if self._timer_fin is not None:
            self._timer_fin += hueco
        self.sin_lectura_s += hueco
        logger.warning("Esterilización: %.1f s sin lectura del Principal o de la presión; "
                       "el fin de la exposición se corre ese tiempo", hueco)

    # ------------------------------------------------------------------
    # C-13: Referencias
    # ------------------------------------------------------------------

    def _anotar_excursion(self, sensor, registro, now) -> None:
        """C-13.5: línea del ticket con sensor, duración y mínima (y máxima
        si salió por arriba)."""
        try:
            avisos = getattr(self.estado, "avisos_ciclo", None)
            if not isinstance(avisos, list):
                return
            aviso = {"clave": "ticket_ciclo.aviso_excursion",
                     "sensor": NOMBRES.get(sensor, sensor),
                     "duracion": int(round(max(0.0, now - registro["desde"]))),
                     "temp_min": round(float(registro["tmin"]), 1)}
            if registro.get("salio_arriba"):
                aviso["clave"] = "ticket_ciclo.aviso_excursion_alta"
                aviso["temp_max"] = round(float(registro["tmax"]), 1)
            avisos.append(aviso)
        except Exception:
            logger.exception("Esterilización: no se pudo anotar la excursión de %s", sensor)

    def _ref_deb(self, sensor) -> DebounceAcumulado:
        deb = self._ref_debounce.get(sensor)
        if deb is None:
            deb = DebounceAcumulado(_DEBOUNCE_FALLA_S, _DEBOUNCE_VENTANA_S)
            self._ref_debounce[sensor] = deb
        return deb

    def _confirmar_excursion(self, sensor, nombre, registro, minimo, maximo,
                             temp=None) -> FaseResult | None:
        """Confirma la excursión de una Referencia: detiene la exposición,
        CIC-09 una vez por sensor y el tope de reinicios (P5 / D-14.5, CIC-17).
        `temp` None (tanda 21, SAF-02): se confirma al perder la lectura; para
        CIC-09 se usa la mínima registrada."""
        registro["confirmada"] = True
        if temp is None:
            temp = registro["tmin"]
        logger.warning("Esterilización: excursión de %s (%.1f °C, banda %.1f–%.1f °C); "
                       "conteo de exposición detenido", nombre, temp, minimo, maximo)
        if sensor not in self._ref_alertada:
            self._ref_alertada.add(sensor)
            try:
                self.alarm_manager.activar(CIC_09, origen=sensor, sensor=nombre,
                                           temp=temp, minimo=minimo, maximo=maximo)
            except Exception:
                logger.exception("Esterilización: no se pudo registrar CIC-09")
        # P5 / D-14.5: tope de reinicios, venga de la Referencia que venga
        maximo_reinicios = self._max_reinicios()
        if self.reinicios_exposicion >= maximo_reinicios:
            return self._fallo_propio(
                CIC_17, {"sensor": nombre, "reinicios": self.reinicios_exposicion,
                         "maximo": maximo_reinicios},
                motivos_fase.motivo("est_tope_reinicios", sensor=nombre,
                                    reinicios=str(self.reinicios_exposicion),
                                    maximo=str(maximo_reinicios)))
        return None

    def _vigilar_referencias(self, minimo, maximo, now, tiempo_seg) -> FaseResult | None:
        """C-13. Banda [T_est - brecha_error_temperatura, T_est +
        rango_temperatura_ester] para cada Referencia con lectura. Devuelve
        FALLO (CIC-14 sin retorno en el timeout; CIC-17 por el tope de
        reinicios, P5) o None."""
        timeout_min = self._timeout_excursion_min()
        for sensor, temp in self._temps_referencia().items():
            nombre = NOMBRES.get(sensor, sensor)
            # C-13.7b: sin lectura no participa (no detiene ni reinicia la
            # exposición); lo vigila CicloState (SEN-11; tanda 21, FC-08:
            # observación en sólidos, CIC-19 en líquidos). Una ya confirmada
            # solo la cierra una lectura dentro de la banda y su timeout sigue
            # corriendo (P8 / D-14.8: si no, la fase quedaría detenida sin límite).
            if not _numero(temp) or temp == 0:
                registro = self._ref_fuera.get(sensor)
                if registro is None:
                    deb = self._ref_debounce.get(sensor)
                    if deb is not None:
                        deb.reset()
                    continue
                if not registro["confirmada"]:
                    # Tanda 21 (revisión R, SAF-02), DECISIÓN SIN CONFIRMAR: una
                    # Referencia que ya leía fuera de la banda y pierde la
                    # lectura antes de confirmar la excursión no la descarta
                    # (con FC-08 el ciclo terminaría COMPLETADO): se confirma,
                    # la exposición se detiene y CIC-14 acota la espera.
                    logger.warning("Esterilización: %s perdió la lectura con una excursión en "
                                   "curso; se confirma", nombre)
                    fallo = self._confirmar_excursion(sensor, nombre, registro, minimo, maximo)
                    if fallo is not None:
                        return fallo
                if now - registro["desde"] >= timeout_min * 60:
                    minutos = f"{timeout_min:.0f}"
                    return self._fallo_propio(
                        CIC_14, {"sensor": nombre, "minutos": minutos},
                        motivos_fase.motivo("est_excursion_referencia", sensor=nombre,
                                            minutos=minutos))
                continue

            fuera = not (minimo <= temp <= maximo)
            # P6: el debounce acumula también los ticks dentro de la banda,
            # así una Referencia que oscila en el borde confirma igual.
            confirma = self._ref_deb(sensor).actualizar(fuera, now)
            if not fuera:
                registro = self._ref_fuera.pop(sensor, None)
                if registro is not None and registro["confirmada"]:
                    # R (tanda 16, V16-s1-01): al cerrar una excursión
                    # confirmada su debounce empieza de cero; si no, cada
                    # lectura suelta fuera en los 10 s siguientes se confirmaba
                    # al instante y sumaba reinicios hasta CIC-17 (excursiones
                    # de 0 s en el ticket)
                    self._ref_deb(sensor).reset()
                    self._anotar_excursion(sensor, registro, now)
                    logger.warning("Esterilización: %s volvió a la banda tras %.0f s",
                                   nombre, now - registro["desde"])
                    if not self.exposicion_detenida:
                        # C-13.3: el conteo se reinicia desde cero
                        self._timer_fin = now + tiempo_seg
                        self.reinicios_exposicion += 1
                        logger.warning("Esterilización: conteo de exposición reiniciado "
                                       "(%.0f s), reinicio %d", tiempo_seg,
                                       self.reinicios_exposicion)
                continue

            registro = self._ref_fuera.get(sensor)
            if registro is None:
                registro = {"desde": now, "tmin": temp, "tmax": temp,
                            "confirmada": False, "salio_arriba": False}
                self._ref_fuera[sensor] = registro
            registro["tmin"] = min(registro["tmin"], temp)
            registro["tmax"] = max(registro["tmax"], temp)
            if temp > maximo:
                registro["salio_arriba"] = True
            transcurrido = now - registro["desde"]

            if not registro["confirmada"] and confirma:
                fallo = self._confirmar_excursion(sensor, nombre, registro, minimo, maximo, temp)
                if fallo is not None:
                    return fallo

            if registro["confirmada"] and transcurrido >= timeout_min * 60:
                minutos = f"{timeout_min:.0f}"
                return self._fallo_propio(
                    CIC_14, {"sensor": nombre, "minutos": minutos},
                    motivos_fase.motivo("est_excursion_referencia", sensor=nombre,
                                        minutos=minutos))
        return None

    # ------------------------------------------------------------------
    # Control
    # ------------------------------------------------------------------

    def _tick_dos_estados(self, timer_attr, abierto_attr, t_on, t_off, on_fn, off_fn, now):
        """Temporizador de dos estados: abierto t_on seg, cerrado t_off seg, repite.
        t_off<=0 -> permanece abierto. t_on<=0 -> permanece cerrado."""
        if t_off <= 0:
            setattr(self, timer_attr, None)
            setattr(self, abierto_attr, True)
            on_fn()
            return
        if t_on <= 0:
            setattr(self, timer_attr, None)
            setattr(self, abierto_attr, False)
            off_fn()
            return

        timer = getattr(self, timer_attr)
        if timer is None:
            setattr(self, timer_attr, now)
            setattr(self, abierto_attr, True)
            on_fn()
            return

        abierto = getattr(self, abierto_attr)
        elapsed = now - timer
        if abierto and elapsed >= t_on:
            off_fn()
            setattr(self, abierto_attr, False)
            setattr(self, timer_attr, now)
        elif not abierto and elapsed >= t_off:
            on_fn()
            setattr(self, abierto_attr, True)
            setattr(self, timer_attr, now)

    def _dp_heredado(self):
        """CRI-01: dp publicado por CALENTAMIENTO al completar (None si no lo
        hay o no es un número finito)."""
        previo = getattr(self.estado, "cascada_chaqueta", None)
        dp = previo.get("dp") if isinstance(previo, dict) else None
        return float(dp) if _numero(dp) else None

    def _dp_inicial(self):
        """CRI-01, corrección MEDIA-2 de la revisión de seguridad: dp de
        partida = max(dp heredado, margen_chaqueta_est). La bajada a saturación
        de CALENTAMIENTO puede dejar un dp pequeño (3-4 kPa) y la recarga
        llegaría tarde. Sin herencia válida devuelve None (la cascada parte del
        margen); la cascada lo acota a [DP_MIN_KPA, tope_baja - p_ref]."""
        heredado = self._dp_heredado()
        if heredado is None:
            return None
        return max(heredado, ccc.margen_kpa(self.cycle))

    def _p_baja_cascada(self, p_sat_est, brecha_seg_p):
        """CRI-02 (modo chaqueta): umbral del nivel «baja» de la cascada,
        min(Psat(T_est) + brecha_segura_presion, P_sp - 1). Registra el recorte
        una vez por fase. Sin dato válido devuelve None (la cascada usa
        P_sp - 2, el umbral anterior; DECISIÓN SIN CONFIRMAR).

        MEDIA-B (segunda revisión de seguridad): piso Psat(T_est) +
        PISO_P_BAJA_KPA, registrado una vez por fase; si el piso alcanza
        P_sp - 1 rige P_sp - 1 (nunca se solapa con «alta») con aviso."""
        if not (_numero(p_sat_est) and _numero(brecha_seg_p) and _numero(self.p_sp)):
            return None
        propio = p_sat_est + brecha_seg_p
        tope = self.p_sp - _MARGEN_P_BAJA_CASCADA_KPA
        piso = p_sat_est + PISO_P_BAJA_KPA
        if propio > tope and not self._p_baja_recorte_registrado:
            self._p_baja_recorte_registrado = True
            logger.warning(
                "Esterilización: umbral «baja» de la cascada Psat(T_est) + "
                "brecha_segura_presion = %.1f kPa sobre P_sp - %.0f; se usa %.1f kPa (CRI-02)",
                propio, _MARGEN_P_BAJA_CASCADA_KPA, tope)
        p_baja = min(propio, tope)
        if p_baja < piso:
            if piso >= tope:
                if not self._p_baja_piso_registrado:
                    self._p_baja_piso_registrado = True
                    logger.warning(
                        "Esterilización: piso del umbral «baja» de la cascada Psat(T_est) + "
                        "%.1f = %.1f kPa en o sobre P_sp - %.0f = %.1f kPa; se conserva "
                        "%.1f kPa (MEDIA-B)", PISO_P_BAJA_KPA, piso,
                        _MARGEN_P_BAJA_CASCADA_KPA, tope, tope)
                return tope
            if not self._p_baja_piso_registrado:
                self._p_baja_piso_registrado = True
                logger.warning(
                    "Esterilización: umbral «baja» de la cascada %.1f kPa bajo el piso "
                    "Psat(T_est) + %.1f; se usa %.1f kPa (MEDIA-B)",
                    p_baja, PISO_P_BAJA_KPA, piso)
            return piso
        return p_baja

    def _brecha_segura_presion(self) -> float:
        """MEDIA-B: esterilizacion.brecha_segura_presion (kPa). Ausente, no
        numérica, no finita o fuera de 0-20: el valor de fábrica con aviso en
        el log una vez por fase (antes `or 0.0`, silencioso)."""
        valor = self.cycle.get_param("esterilizacion", "brecha_segura_presion")
        lo, hi = _BRECHA_SEGURA_PRESION_RANGO_KPA
        if _numero(valor) and lo <= valor <= hi:
            return float(valor)
        if not self._brecha_p_defecto_registrado:
            self._brecha_p_defecto_registrado = True
            logger.warning(
                "Esterilización: brecha_segura_presion ausente o ilegible (%r); se usa "
                "el valor de fábrica %.1f kPa (MEDIA-B)",
                valor, _BRECHA_SEGURA_PRESION_DEFECTO_KPA)
        return _BRECHA_SEGURA_PRESION_DEFECTO_KPA

    def _aplicar_cascada(self, pres, p_baja, permitido: bool, now,
                         congelar: bool = False) -> None:
        """CAS-02 (solo modo chaqueta): evalúa la cascada con p_ref = P_sp y
        el umbral «baja» p_baja (CRI-02) y ordena vapor_chaqueta. La orden es
        ON solo si la cascada lo pide, `permitido` (False con aislamiento
        VCH-AIS o sin lectura del Principal o de la presión de cámara) y CICLO
        no la inhibe (D-CHQ, sin suministro, sin lectura de pres_chaqueta).
        CRI-01 (corrección ALTA-1): con aislamiento o inhibición la integral
        solo puede bajar (`solo_bajar`); `congelar` (sin lectura del Principal
        o de la presión) la detiene del todo. La válvula de la cascada se
        sincroniza con la orden dada y se publica estado.cascada_chaqueta con
        valvula = orden aplicada."""
        limites = le.limites_presion(self.config)
        inhibida = self._inhibir_chaqueta()
        res = self._cascada.evaluar(
            pres, self._pres_chaqueta(), self.p_sp,
            ccc.margen_kpa(self.cycle), le.presion_max_chaqueta_control(self.config),
            limites.suministro, ahora=now, congelar=congelar,
            solo_bajar=(not permitido) or inhibida, p_baja=p_baja)
        aplicado = res.decision is True and permitido and not inhibida
        if aplicado:
            self.set_do.vapor_chaqueta_on()
        else:
            self.set_do.vapor_chaqueta_off()
        self._cascada.valvula = aplicado
        publicado = self._cascada.publicar()
        publicado["valvula"] = aplicado
        self.estado.cascada_chaqueta = publicado

    def _vapor_on(self):
        """Modo cámara: abre vapor_camara (en modo chaqueta la válvula
        actuadora la decide _aplicar_cascada)."""
        self.set_do.vapor_camara_on()

    def _vapor_off(self):
        """Modo cámara: cierra vapor_camara."""
        self.set_do.vapor_camara_off()

    @staticmethod
    def consigna_pwm(t_est, brecha_seg) -> float:
        """A14-M1: P_sp = P_sat(T_est + brecha_segura_temperatura +
        _HIST_RECUP_TEMP_K), kPa abs. Lanza ValueError fuera de IAPWS-IF97."""
        return p_saturacion_kpa(t_est + brecha_seg + _HIST_RECUP_TEMP_K)

    @staticmethod
    def consigna_heredada(p_calculada, p_sat_est, desfase, p_control_max) -> tuple[float, str]:
        """PAM-04: (P_sp, origen). P_sp = max(P_calculada, min(Psat(T_est) + d,
        P_control_max - 3)); origen "heredada" si gana Psat(T_est) + d, si no
        "calculada". d sin dato (None, no finito o <= 0): P_calculada, el
        comportamiento anterior. El tope se aplica solo al término heredado,
        para que d = 0 deje exactamente la consigna de A14-M1 (DECISIÓN SIN
        CONFIRMAR)."""
        if (not _numero(desfase) or desfase <= 0 or not _numero(p_sat_est)
                or not _numero(p_control_max)):
            return p_calculada, "calculada"
        heredada = min(p_sat_est + desfase, p_control_max - _MARGEN_PSP_TECHO_KPA)
        if heredada > p_calculada:
            return heredada, "heredada"
        return p_calculada, "calculada"

    def _anotar_presion_trabajo(self, desfase) -> None:
        """PAM-04 (6.4): línea informativa «Presión de trabajo: Psat + d kPa»
        en el pie del ticket. Solo con d conocido. Nunca lanza."""
        try:
            avisos = getattr(self.estado, "avisos_ciclo", None)
            if isinstance(avisos, list) and _numero(desfase):
                avisos.append({"clave": CLAVE_TICKET_PRESION_TRABAJO,
                               "d": f"{max(0.0, float(desfase)):.1f}"})
        except Exception:
            logger.exception("Esterilización: no se pudo anotar la presión de trabajo")

    def _control_vapor_pwm(self, pres, factor_pct, intervalo, p_control_max, now):
        """PWM_ACTIVO, solo modo cámara (CAS-02: en modo chaqueta no se usa;
        factor_esterilizacion e intervalo_segmentos_ester solo rigen aquí)."""
        # Techo de control independiente: corta el vapor sin importar la
        # banda.
        if pres >= p_control_max:
            self._vapor_off()
            self._pwm_abierto = False
            self._t_pulso_pwm = None
            return

        # A14-M1: banda fija alrededor de la consigna de la fase (no sigue a
        # la temperatura medida)
        p_low = self.p_sp - _BANDA_PWM_BAJA
        p_high = self.p_sp + _BANDA_PWM_ALTA

        if pres < p_low:
            self._vapor_on()
            self._pwm_abierto = True
            self._t_pulso_pwm = None
            return
        if pres > p_high:
            self._vapor_off()
            self._pwm_abierto = False
            self._t_pulso_pwm = None
            return

        t_off_pwm = intervalo * (factor_pct / 100.0)
        t_on_pwm = intervalo - t_off_pwm
        self._tick_dos_estados(
            "_t_pulso_pwm", "_pwm_abierto", t_on_pwm, t_off_pwm,
            self._vapor_on, self._vapor_off, now,
        )

    def _vigilar_aislamiento(self, pres, p_control_max, now) -> FaseResult | None:
        """VCH-AIS (solo modo chaqueta): actualiza el aislamiento con el techo
        P_control_max y devuelve FALLO CIC-15 / CIC-16 o None."""
        ais = self._aislamiento()
        antes = ais.aislado
        histeresis = self._histeresis_cierre_kpa()
        aislado = ais.actualizar(pres, p_control_max, histeresis, now)
        if aislado and not antes:
            logger.warning("Esterilización: cámara AISLADA por sobrepresión (%.1f kPa >= techo "
                           "%.1f kPa): vapor_camara y vapor_chaqueta OFF", pres, p_control_max)
        elif antes and not aislado:
            logger.warning("Esterilización: fin del aislamiento de cámara (%.1f kPa <= %.1f kPa "
                           "sostenido 3 s): vapor_camara abierta", pres,
                           p_control_max - histeresis)
        timeout_s = le.timeout_aislamiento_camara_s(self.config)
        if ais.sostenido(now, timeout_s):
            minutos = f"{timeout_s / 60:.0f}"
            return self._fallo_propio(
                CIC_15, {"minutos": minutos, "fase": nombre_legible(self.name), "maximo": p_control_max},
                motivos_fase.motivo("ais_sostenida", minutos=minutos,
                                    pres_techo=p_control_max))
        maximo = le.max_aislamientos_camara(self.config)
        ventana_s = le.ventana_aislamientos_camara_s(self.config)
        if ais.recurrente(now, maximo, ventana_s):
            cantidad = ais.entradas_en_ventana(now, ventana_s)
            minutos = f"{ventana_s / 60:.0f}"
            return self._fallo_propio(
                CIC_16, {"cantidad": cantidad, "minutos": minutos, "fase": nombre_legible(self.name)},
                motivos_fase.motivo("ais_recurrente", cantidad=str(cantidad),
                                    minutos=minutos))
        return None

    def update(self) -> FaseResult:
        t_est        =  self.cycle.get_param("esterilizacion", "temperatura_esterilizacion")  or 134.0
        tiempo_seg   = (self.cycle.get_param("esterilizacion", "tiempo_esterilizacion")         or 3.5) * 60
        factor_pct   =  self.cycle.get_param("esterilizacion", "factor_esterilizacion")        or 0.0
        presion_add  =  self.cycle.get_param("esterilizacion", "presion_add_esterilizacion")   or 0.0
        intervalo    =  self.cycle.get_param("esterilizacion", "intervalo_segmentos_ester")    or 0
        rango_temp   =  self.cycle.get_param("esterilizacion", "rango_temperatura_ester")      or 0.0
        rango_pres   =  self.cycle.get_param("esterilizacion", "rango_presion_ester")          or 0.0
        brecha_seg   =  self.cycle.get_param("esterilizacion", "brecha_segura_temperatura")    or 0.0
        brecha_seg_p =  self._brecha_segura_presion()
        brecha_err_t =  self.cycle.get_param("esterilizacion", "brecha_error_temperatura")     or 0.0
        brecha_err_p =  self.cycle.get_param("esterilizacion", "brecha_error_presion")         or 0.0
        lento_on     =  self.cycle.get_param("esterilizacion", "escape_lento_on_ester")        or 0
        lento_off    =  self.cycle.get_param("esterilizacion", "escape_lento_off_ester")       or 0
        rapido_on    =  self.cycle.get_param("esterilizacion", "escape_rapido_on_ester")       or 0
        rapido_off   =  self.cycle.get_param("esterilizacion", "escape_rapido_off_ester")      or 0
        # F0E-01 (12-dic): criterio de fin del programa (tiempo, tiempo_y_f0 o
        # solo_f0). F0 solo en equipos de laboratorio (tanda §1.1); sin
        # capacidades conocidas se respeta el criterio (comportamiento previo).
        # Fuera de laboratorio un criterio con F0 se trata como «tiempo» (el
        # backend no deja fijarlo ahí; F0 no se acumula, así que esperar F0
        # sería un fallo seguro por tope).
        es_lab       =  self.cap is None or bool(getattr(self.cap, "has_liquid_sensor", False))
        criterio     =  catalogo_parametros.criterio_fin_ciclo(self.cycle) if es_lab \
            else catalogo_parametros.CRITERIO_TIEMPO
        f0_activo    =  criterio != catalogo_parametros.CRITERIO_TIEMPO
        solo_f0      =  criterio == catalogo_parametros.CRITERIO_SOLO_F0
        f0_objetivo  =  self.cycle.get_param("globals", "F0_objetivo")      or 0.0
        tiempo_max_f0_seg = (self.cycle.get_param("globals", "tiempo_max_f0")
                             or catalogo_parametros.TIEMPO_MAX_F0_DEFECTO) * 60

        p_sat_est = p_saturacion_kpa(t_est)
        p_control_max = p_sat_est + presion_add

        # ── 1. Inicialización ────────────────────────────────────────────
        # El timer de finalización se fija al entrar a la fase, sin importar
        # la disponibilidad de sensores (plan sección 5).
        if not self._inicializado:
            self._timer_fin = time.monotonic() + tiempo_seg
            self._tiempo_seg = tiempo_seg
            self._solo_f0 = solo_f0
            if solo_f0:
                # F0E-04: el tiempo no rige; tope propio tiempo_max_f0
                self._timer_timeout_max = time.monotonic() + tiempo_max_f0_seg
                logger.info("Esterilización: criterio solo F0, objetivo %.1f min, tope %.0f min",
                            f0_objetivo, tiempo_max_f0_seg / 60)
            elif f0_activo:
                self._timer_timeout_max = time.monotonic() + 2 * tiempo_seg
            self._inicializado = True
            self.estado.fase_en_sostenimiento = True
            # A14-M1: consigna fija de la banda PWM, una vez por fase. Fuera
            # de IAPWS-IF97 (programa que el catálogo ya rechaza) cae a
            # P_sat(T_est), el valor más bajo y conservador del techo.
            try:
                self.p_sp = self.consigna_pwm(t_est, brecha_seg)
            except (ValueError, TypeError):
                self.p_sp = p_sat_est
            # PAM-04: hereda el desfase d de CALENTAMIENTO (estado.desfase_
            # trabajo); sin dato, d = 0 (la consigna calculada de A14-M1)
            desfase = getattr(self.estado, "desfase_trabajo", None)
            self.p_sp, origen = self.consigna_heredada(self.p_sp, p_sat_est, desfase,
                                                       p_control_max)
            logger.info("Esterilización: P_sp=%.1f kPa (%s), d=%s kPa (P_trabajo − Psat; con "
                        "empuje de líquidos incluye el empuje) (PAM-04)",
                        self.p_sp, origen,
                        f"{float(desfase):.1f}" if _numero(desfase) else "sin dato")
            self._anotar_presion_trabajo(desfase)
            logger.info(
                "Esterilización: iniciando %.0fs a %.1f°C | P_sp=%.1f kPa (banda %.1f–%.1f) "
                "| P_control_max=%.1f kPa",
                tiempo_seg, t_est, self.p_sp, self.p_sp - _BANDA_PWM_BAJA,
                self.p_sp + _BANDA_PWM_ALTA, p_control_max,
            )
            if self._modo_chaqueta():
                logger.info("Esterilización: vapor_chaqueta por control en cascada (CAS-02); "
                            "factor_esterilizacion e intervalo_segmentos_ester no se usan")

        # ── 1b. D8-2.8: tope de pausas sin datos en esta exposición ─────────
        # Antes de la lectura de sensores: falla aunque no haya lectura.
        pausa_max = self._pausa_max_s()
        if self.pausa_total_s > pausa_max:
            return self._fallo_propio(
                CIC_11, {"segundos": self.pausa_total_s, "maximo": pausa_max},
                motivos_fase.motivo("est_comunicacion", segundos=f"{self.pausa_total_s:.0f}",
                                    maximo=f"{pausa_max:.0f}"))

        temp = self._temp_principal()
        pres = self._pres_camara()
        now = time.monotonic()
        chaqueta = self._modo_chaqueta()

        # ── 1c. C-10.2: sin medición válida no hay exposición ───────────────
        # CicloState falla antes (SEN-02 / SEN-04); esta es la defensa propia.
        if temp is None or pres is None:
            if self._sin_lectura_desde is None:
                # SAF-05 (P8): el tramo sin datos empieza en la última lectura
                # válida (sin una previa en la fase, en este tick)
                ultima = self._ultima_lectura_valida
                self._sin_lectura_desde = ultima if ultima is not None else now
                logger.warning("Esterilización: sin lectura del Principal o de la presión; "
                               "el conteo de exposición no avanza")
            if chaqueta:
                # VCH: sin medición la chaqueta no se controla a ciegas; la
                # cámara queda abierta salvo un aislamiento en curso, que no se
                # reabre sin saber la presión (DECISIÓN SIN CONFIRMAR)
                ais = self._aislamiento()
                # R (tanda 16, V16-s1-03): con la presión válida (solo falta el
                # Principal) el aislamiento se sigue evaluando
                ais.actualizar(pres, p_control_max, self._histeresis_cierre_kpa(), now)
                if ais.aislado:
                    self.set_do.vapor_camara_off()
                else:
                    self.set_do.vapor_camara_on()
                # CAS-02: la cascada se evalúa (log y publicación) pero sin
                # lectura la chaqueta queda OFF
                self._aplicar_cascada(pres, self._p_baja_cascada(p_sat_est, brecha_seg_p),
                                      permitido=False, now=now, congelar=True)
            else:
                # V12 (SAF-03): sin medición no se controla a ciegas
                self.set_do.vapor_camara_off()
            return FaseResult.EN_CURSO
        self._correr_por_sin_lectura(now)
        self._ultima_lectura_valida = now

        # ── 1d. VCH-AIS: aislamiento de cámara (solo modo chaqueta) ─────────
        if chaqueta:
            resultado_ais = self._vigilar_aislamiento(pres, p_control_max, now)
            if resultado_ais is not None:
                return resultado_ais

        # ── 2. Fallas del Principal (P6: 5 s acumulados en 10 s, t_est fija) ─
        if self._confirmada("temp_alta", temp > t_est + rango_temp, now):
            return self._fallo(motivos_fase.motivo(
                "est_temp_alta", temp=temp, temp_limite=t_est + rango_temp))
        if self._confirmada("temp_baja", temp < t_est - brecha_err_t, now):
            return self._fallo(motivos_fase.motivo(
                "est_temp_baja", temp=temp, temp_limite=t_est - brecha_err_t))
        if self._confirmada("pres_alta", pres > p_sat_est + rango_pres, now):
            return self._fallo(motivos_fase.motivo(
                "est_pres_alta", pres=pres, pres_limite=p_sat_est + rango_pres))
        if self._confirmada("pres_baja", pres < p_sat_est - brecha_err_p, now):
            return self._fallo(motivos_fase.motivo(
                "est_pres_baja", pres=pres, pres_limite=p_sat_est - brecha_err_p))

        # ── 2a. C-03: saturación (solo carga sólida) ────────────────────────
        if self._carga_solida():
            try:
                t_sat = t_saturacion_c(pres)
            except (ValueError, TypeError):
                t_sat = None        # P <= 0: la presión baja ya lo vigila
            dt = (t_sat - temp) if t_sat is not None else 0.0
            # PAM-05: lado de aire en kPa, P - Psat(T) > min(presion_add_
            # esterilizacion, Psat(T + 2) - Psat(T)); sin cálculo posible no
            # cuenta (como antes con t_sat None)
            tol_aire = tolerancia_aire_kpa(temp, presion_add)
            try:
                exceso = pres - p_saturacion_kpa(temp)
            except (ValueError, TypeError):
                exceso = None
            aire = tol_aire is not None and exceso is not None and exceso > tol_aire
            if self._confirmada("aire", aire, now):
                return self._fallo_propio(
                    CIC_12, {"tsat": t_sat, "temp": temp, "dt": dt,
                             "exceso_kpa": exceso, "limite_kpa": tol_aire},
                    motivos_fase.motivo("est_aire_kpa", temp=temp, temp_sat=t_sat,
                                        exceso=f"{exceso:.1f}", limite=f"{tol_aire:.1f}"))
            if self._confirmada("sobrecalentado", dt < -_UMBRAL_SATURACION_K, now):
                return self._fallo_propio(
                    CIC_13, {"tsat": t_sat, "temp": temp, "dt": -dt},
                    motivos_fase.motivo("est_sobrecalentado", temp=temp, temp_sat=t_sat,
                                        dt=f"{-dt:.1f}"))

        # ── 2b. C-13: Referencias fuera de banda ───────────────────────────
        # No fallan por sí mismas: detienen el conteo y lo reinician al
        # volver; solo el timeout de la excursión falla (CIC-14).
        resultado_refs = self._vigilar_referencias(t_est - brecha_err_t, t_est + rango_temp,
                                                   now, tiempo_seg)
        if resultado_refs is not None:
            return resultado_refs

        # ── 3. Transición RECUPERACION↔PWM_ACTIVO (C-08) ───────────────────
        # Entrada inmediata (reacción ante pérdida de reserva térmica o de
        # presión); salida con histéresis para no conmutar en cada tick.
        # CAS-02: en modo chaqueta se calcula igual (log y publicación) pero
        # no decide la válvula.
        if self._en_recuperacion:
            self._en_recuperacion = not (
                temp >= t_est + brecha_seg + _HIST_RECUP_TEMP_K
                and pres >= p_sat_est + brecha_seg_p + _HIST_RECUP_PRES_KPA
            )
        else:
            self._en_recuperacion = (
                temp < t_est + brecha_seg
                or pres < p_sat_est + brecha_seg_p
            )

        # ── 4. Control de vapor ────────────────────────────────────────────
        # Modo cámara: actúa vapor_camara (como antes). Modo chaqueta (CAS-02):
        # la cascada decide vapor_chaqueta en cada tick, sin PWM ni
        # RECUPERACION; vapor_camara abierta salvo el aislamiento, que fuerza
        # las dos OFF y prevalece sobre todo (D-CHQ también, en _aplicar_cascada).
        if chaqueta:
            aislado = self._aislamiento().aislado
            if aislado:
                self.set_do.vapor_camara_off()
            else:
                self.set_do.vapor_camara_on()
            self._aplicar_cascada(pres, self._p_baja_cascada(p_sat_est, brecha_seg_p),
                                  permitido=not aislado, now=now)
        elif self._en_recuperacion:
            # C-08.3: el techo de control también rige en RECUPERACION, con
            # histéresis (DECISIÓN SIN CONFIRMAR de la sesión principal): OFF
            # al llegar a P_control_max y OFF hasta bajar de
            # P_control_max - _HIST_TECHO_KPA. Sin ella, con vapor saturado la
            # salida de C-08.2 (T_est + brecha + 0.3) queda por encima de
            # Tsat(P_control_max) (≈135.0 °C a 134/9) y la válvula conmutaría
            # en cada tick en el techo.
            if pres >= p_control_max:
                self._techo_recup_off = True
            elif pres < p_control_max - _HIST_TECHO_KPA:
                self._techo_recup_off = False
            if self._techo_recup_off:
                self.set_do.vapor_camara_off()
            else:
                self.set_do.vapor_camara_on()
        else:
            self._techo_recup_off = False
            self._control_vapor_pwm(pres, factor_pct, intervalo, p_control_max, now)

        # ── 5. Control de escapes (paralelo e independiente) ───────────────
        self._tick_dos_estados(
            "_t_pulso_lento", "_lento_abierto", lento_on, lento_off,
            self.set_do.descompresion_lenta_on, self.set_do.descompresion_lenta_off, now,
        )
        self._tick_dos_estados(
            "_t_pulso_rapido", "_rapido_abierto", rapido_on, rapido_off,
            self.set_do.descompresion_rapida_on, self.set_do.descompresion_rapida_off, now,
        )

        self._publicar_restante(now)

        # ── 6. Condición de finalización ─────────────────────────────────
        # Sin F0: el conteo de tiempo, sin importar el tramo de control. Con
        # F0: además, letalidad acumulada suficiente — un timeout de
        # seguridad (2x tiempo_esterilizacion, sin cambios por los reinicios
        # de C-13) cubre el caso en que F0 nunca llega. Con una Referencia
        # fuera de banda (aunque la excursión no esté confirmada todavía) no
        # se termina: se espera a confirmarla o a que vuelva. V12 (SAF-01):
        # tampoco con una falla del Principal o de C-03 en conteo (condición
        # activa en este tick, sin confirmar todavía): se espera a que se
        # confirme (FALLO) o se despeje. El aislamiento VCH-AIS no detiene ni
        # pausa la exposición ni F0 (VCH §4.4).
        tiempo_cumplido = (now >= self._timer_fin and not self._ref_fuera
                           and not self._falla_en_conteo())

        if not f0_activo:
            if tiempo_cumplido:
                logger.info("Esterilización: COMPLETADO — %.0f seg completados", tiempo_seg)
                self._apagar_salidas()
                self.estado.exposicion_restante_s = None
                self.estado.exposicion_total_s = None   # LLF A-1: después del restante
                return FaseResult.COMPLETADO
            return FaseResult.EN_CURSO

        # F0E-03: el criterio es el F0 de exposición (Calentamiento +
        # Esterilización); el total del ciclo solo se registra
        f0_exp = getattr(self.estado, "f0_exposicion", None)
        if isinstance(f0_exp, bool) or not isinstance(f0_exp, (int, float)) \
                or not math.isfinite(f0_exp):
            f0_exp = 0.0      # sin dato válido nunca cumple (falla cerrada)
        f0_cumplido = f0_exp >= f0_objetivo
        if solo_f0:
            # F0E-04: sin el tiempo, con las mismas guardas (Referencia fuera
            # de banda, falla en conteo)
            cumplido = (f0_cumplido and not self._ref_fuera and not self._falla_en_conteo())
        else:
            cumplido = tiempo_cumplido and f0_cumplido
        if cumplido:
            logger.info(
                "Esterilización: COMPLETADO (%s) — %.0f seg de tiempo programado, "
                "F0 de exposición=%.2f/%.1f min", criterio, tiempo_seg, f0_exp, f0_objetivo,
            )
            self._apagar_salidas()
            self.estado.exposicion_restante_s = None
            self.estado.exposicion_total_s = None   # LLF A-1: después del restante
            return FaseResult.COMPLETADO

        if now >= self._timer_timeout_max:
            tope = tiempo_max_f0_seg if solo_f0 else 2 * tiempo_seg
            return self._fallo(motivos_fase.motivo(
                "est_timeout_f0", minutos=f"{tope / 60:.0f}",
                f0=f"{f0_exp:.2f}", f0_objetivo=f"{f0_objetivo:.1f}"))

        return FaseResult.EN_CURSO
