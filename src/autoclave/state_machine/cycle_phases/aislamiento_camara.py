# state_machine/cycle_phases/aislamiento_camara.py
#
# F3 (tanda 16, VCH §4.4 / §4.5): aislamiento de cámara por sobrepresión
# (VCH-AIS), solo en modo chaqueta, compartido por CALENTAMIENTO y
# ESTERILIZACION. Una instancia por ciclo en estado.aislamiento_camara (la
# crea CicloState.reset()), así el total de aislamientos cubre las dos fases.
#
#   Entrada: P_camara >= techo de la fase (inmediata, sin confirmación).
#   Salida:  P_camara <= techo - histeresis_cierre_camara sostenida
#            SALIDA_SOSTENIDA_S (3 s continuos, monotónico). Una lectura por
#            encima reinicia el conteo.
#   Mientras dura, la fase fuerza vapor_camara OFF y vapor_chaqueta OFF.
#
# El componente solo lleva el estado y el total; las fases deciden las salidas
# y el FALLO CIC-15 (aislamiento sostenido). El reloj lo pasa el llamador
# (time.monotonic()).
#
# AIS-REC (10-dic, decisión de Cristian Cubides): la repetición de
# aislamientos ya no hace fallar el ciclo (CIC-16 retirado, sin
# max_aislamientos_camara ni ventana_aislamientos_camara). El aislamiento solo
# corta el vapor; el total del ciclo va al log y al pie del ticket/PDF
# (anotar_total). Motivo: presion_add_* se usa para ajustar el equipo más justo
# y un desvío de sensores no debe abortar el ciclo; CIC-15 se conserva porque
# detecta que la presión no baja con el vapor cortado.
# Sin lectura de presión (None / no finita) no cambia de estado y reinicia el
# conteo de salida: no se reabre la cámara a ciegas.

import math

SALIDA_SOSTENIDA_S = 3.0
# Línea del pie del ticket/PDF con el total de aislamientos del ciclo
# (ticket_formatter._linea_aviso). Va sin el rótulo «Aviso».
CLAVE_TICKET_AISLAMIENTOS = "ticket_ciclo.aislamientos_camara"


def _numero(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


class AislamientoCamara:

    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self.aislado = False
        self._desde = None            # inicio del aislamiento en curso
        self._bajo_desde = None       # inicio del tramo bajo el umbral de salida
        self.total = 0                # aislamientos iniciados en el ciclo

    def actualizar(self, pres, techo: float, histeresis: float, now: float) -> bool:
        """Evalúa entrada/salida y devuelve si la cámara queda aislada."""
        if not _numero(pres):
            self._bajo_desde = None
            return self.aislado
        if not self.aislado:
            if pres >= techo:
                self.aislado = True
                self._desde = now
                self._bajo_desde = None
                self.total += 1
            return self.aislado
        if pres <= techo - histeresis:
            if self._bajo_desde is None:
                self._bajo_desde = now
            elif now - self._bajo_desde >= SALIDA_SOSTENIDA_S:
                self.aislado = False
                self._desde = None
                self._bajo_desde = None
        else:
            self._bajo_desde = None
        return self.aislado

    def duracion(self, now: float) -> float:
        """Segundos del aislamiento en curso (0 si no hay)."""
        if not self.aislado or self._desde is None:
            return 0.0
        return max(0.0, now - self._desde)

    def sostenido(self, now: float, timeout_s: float) -> bool:
        """VCH §4.5: el aislamiento en curso superó `timeout_s`."""
        return self.aislado and self.duracion(now) > timeout_s


def anotar_total(avisos, total) -> None:
    """AIS-REC: deja en `avisos` (estado.avisos_ciclo) una sola entrada
    {"clave": CLAVE_TICKET_AISLAMIENTOS, "cantidad": total}, actualizada en el
    lugar en cada aislamiento nuevo. Sin lista o sin total válido no hace
    nada. Nunca lanza: es solo registro, no debe afectar al control."""
    try:
        if not isinstance(avisos, list) or isinstance(total, bool) \
                or not isinstance(total, int) or total <= 0:
            return
        for aviso in avisos:
            if isinstance(aviso, dict) and aviso.get("clave") == CLAVE_TICKET_AISLAMIENTOS:
                aviso["cantidad"] = total
                return
        avisos.append({"clave": CLAVE_TICKET_AISLAMIENTOS, "cantidad": total})
    except Exception:
        pass
