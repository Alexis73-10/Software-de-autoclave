"""Reproductor de patrones del buzzer (DO 25, `buzer_alarma`).

Ajuste del 27-nov (buzzer y paro de emergencia): los patrones tienen pasos de
50 ms a 0,8 s, pero el reproductor solo avanzaba en el paso 7 del tick del
lazo de control (0,5 s más la duración del tick): cada paso duraba un tick y
la secuencia no se reconocía (el pitido largo de BEEP_FALLO sonaba igual que
los cortos). Ahora:

- Un hilo propio (`iniciar_hilo`, lo arranca ControlLoop.run) avanza el patrón
  cada `PERIODO_HILO_S`. Sin el hilo (pruebas que llaman al tick a mano),
  `update()` sigue avanzando el patrón como antes.
- `update()` es además el LATIDO del lazo: el hilo solo hace sonar el buzzer
  si hubo un latido en los últimos `MARGEN_LATIDO_S` (lazo vivo y fuera del
  modo prueba, que no llama a update). Sin latido el hilo apaga el buzzer una
  vez y no vuelve a encenderlo; ModbusLink además rechaza todo encendido sin
  tick reciente del lazo (MOD-08).
- Solo se escribe la salida cuando cambia (el enlace ya descarta las órdenes
  repetidas; así el hilo no inunda el registro ni el enlace).
- `pausa()` detiene el hilo mientras se envía un ALL_OFF (que apaga también el
  buzzer y exige leer las 32 salidas en 0) y al terminar reescribe el estado
  que corresponde al patrón (`SetOutput.reset_all_outputs`): el ALL_OFF del
  paro, cada 1 s, ya no corta la secuencia de emergencia.
- `repeticiones=None` repite el patrón sin pausa entre vueltas (emergencia).

Nunca lanza hacia el lazo: un error al escribir la salida queda en el log.
"""

import contextlib
import logging
import threading
import time

logger = logging.getLogger(__name__)

# Resolución del hilo (s). Los pasos más cortos son de 50 ms.
PERIODO_HILO_S = 0.01
# Sin latido del lazo en este tiempo, el hilo deja el buzzer apagado (mismo
# margen que el de MOD-08 en ModbusLink, 1,5 s).
MARGEN_LATIDO_S = 1.5


class BuzzerPlayer:
    def __init__(self, buzer_on, buzer_off):
        self.buzer_on = buzer_on
        self.buzer_off = buzer_off

        self.patron = []
        self.index = 0
        self.tiempo_cambio = 0
        self.activo = False

        self.repeticiones = 0
        self.repeticiones_hechas = 0

        self._lock = threading.RLock()
        # Último valor escrito en la salida (None = desconocido: se escribe).
        self._salida = None
        self._ultimo_latido = None
        self._hilo = None
        self._parar_hilo = threading.Event()

    # ── órdenes del lazo y de los estados ────────────────────────────────
    def play(self, patron, repeticiones=1):
        """Inicia un patrón. `repeticiones=None`: sin fin, hasta stop(). El
        mismo patrón ya en curso no se reinicia."""
        with self._lock:
            if self.activo and self.patron == patron:
                return
            self.patron = list(patron)
            self.index = 0
            self.tiempo_cambio = time.monotonic()
            self.activo = True
            self.repeticiones = repeticiones
            self.repeticiones_hechas = 0
            # el primer paso suena ya (antes esperaba al tick siguiente)
            self._aplicar(self.tiempo_cambio)

    def stop(self):
        with self._lock:
            self.activo = False
            self._escribir(False, forzar=True)

    def detener_si(self, patron) -> None:
        """Detiene solo si suena ese patrón (p. ej. la emergencia al soltar el
        paro) sin cortar otro patrón. Idempotente: se puede llamar cada tick."""
        with self._lock:
            if self.activo and self.patron == list(patron):
                self.stop()

    def update(self):
        """Latido del lazo de control (paso 7 del tick) y, sin hilo, avance del
        patrón con la resolución del tick."""
        with self._lock:
            ahora = time.monotonic()
            self._ultimo_latido = ahora
            self._aplicar(ahora)

    @contextlib.contextmanager
    def pausa(self):
        """Mientras dura, el hilo no escribe (ALL_OFF). Al salir, la salida se
        da por apagada y se reescribe la que corresponde al patrón."""
        with self._lock:
            try:
                yield
            finally:
                self._salida = False
                try:
                    # sin patrón no hay nada que reafirmar (ni se lee el reloj)
                    ahora = time.monotonic() if self.activo else None
                    if ahora is not None and self._latido_vigente(ahora):
                        self._aplicar(ahora)
                except Exception:
                    logger.exception("Buzzer: no se pudo reafirmar tras el apagado")

    # ── hilo ──────────────────────────────────────────────────────────────
    def iniciar_hilo(self) -> None:
        if self._hilo is not None and self._hilo.is_alive():
            if self._parar_hilo.is_set():
                logger.error("Buzzer: el hilo anterior sigue vivo; no se inicia otro")
            return
        self._parar_hilo.clear()
        self._hilo = threading.Thread(target=self._correr, daemon=True, name="buzzer")
        self._hilo.start()

    def detener_hilo(self, timeout: float = 1.0) -> None:
        """Detiene el hilo y deja el buzzer callado y sin patrón (revisión:
        un reinicio del control con el mismo reproductor no debe retomar un
        patrón viejo al recuperar el latido)."""
        self._parar_hilo.set()
        hilo = self._hilo
        if hilo is not None and hilo is not threading.current_thread():
            hilo.join(timeout)
        if hilo is None or not hilo.is_alive():
            self._hilo = None
        else:
            # SAF-04: sin terminar en el plazo; se conserva la referencia para
            # que iniciar_hilo no arranque un segundo hilo
            logger.error("Buzzer: el hilo no terminó en %.1f s", timeout)
        try:
            self.stop()
        except Exception:
            logger.exception("Buzzer: no se pudo apagar al detener el hilo")

    def _correr(self) -> None:
        while not self._parar_hilo.wait(PERIODO_HILO_S):
            try:
                with self._lock:
                    ahora = time.monotonic()
                    if self._latido_vigente(ahora):
                        self._aplicar(ahora)
                    elif self._salida:
                        # lazo detenido, colgado o en modo prueba: no se deja
                        # el buzzer encendido (una sola orden)
                        self._escribir(False)
            except Exception:
                logger.exception("Buzzer: error en el hilo")

    # ── interno ───────────────────────────────────────────────────────────
    def _latido_vigente(self, ahora) -> bool:
        ultimo = self._ultimo_latido
        return ultimo is not None and ahora - ultimo <= MARGEN_LATIDO_S

    def _aplicar(self, ahora) -> None:
        """Avanza el patrón hasta `ahora` (todos los pasos vencidos) y escribe
        la salida si cambió."""
        if not self.activo or not self.patron:
            return
        while ahora - self.tiempo_cambio >= self.patron[self.index][1]:
            self.tiempo_cambio += self.patron[self.index][1]
            self.index += 1
            if self.index >= len(self.patron):
                self.repeticiones_hechas += 1
                if (self.repeticiones is not None
                        and self.repeticiones_hechas >= self.repeticiones):
                    self.stop()
                    return
                self.index = 0
            if ahora - self.tiempo_cambio > 2 * self._duracion_patron():
                # hueco largo (hilo detenido o tick lento): se retoma desde
                # ahora en vez de recorrer vueltas atrasadas
                self.tiempo_cambio = ahora
        self._escribir(bool(self.patron[self.index][0]))

    def _duracion_patron(self) -> float:
        return sum(d for _, d in self.patron) or 1.0

    def _escribir(self, valor: bool, forzar: bool = False) -> None:
        if not forzar and self._salida is valor:
            return
        try:
            (self.buzer_on if valor else self.buzer_off)()
            self._salida = valor
        except Exception:
            self._salida = None
            logger.exception("Buzzer: no se pudo escribir la salida")


BEEP_EMERGENCY = [
    (1, 0.05), (0, 0.05),
    (1, 0.05), (0, 0.05),
    (1, 0.05), (0, 0.05),
    (1, 0.05), (0, 0.15),
]

BEEP_ALARMA = [
    (1, 0.2), (0, 0.2),
    (1, 0.2), (0, 0.5),
]

# Fallo/cancelación (10-dic, pedido de Cristian: las secuencias eran muy
# rápidas): 3 pitidos de 0,5 s con 0,5 s de silencio. Suena una vez, cuando
# la cámara llega a condición segura tras el fallo (protocolo_fallo).
BEEP_FALLO = [
    (1, 0.5), (0, 0.5),
    (1, 0.5), (0, 0.5),
    (1, 0.5), (0, 0.5),
]

# Fin de ciclo exitoso (10-dic): un pitido largo de 2 s, una vez, cuando el
# ciclo termina COMPLETADO (CicloState).
BEEP_FIN_CICLO = [
    (1, 2.0), (0, 0.2),
]
