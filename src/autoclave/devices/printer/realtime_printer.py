import logging
import queue
import threading
import time

from autoclave.devices.printer.win32_printer import PRINTER_NAME, estado_impresora, print_raw

logger = logging.getLogger(__name__)

# TIR-02: ESC 2 (interlínea de fábrica), final de un trabajo con tabla
FIN_TRABAJO_CON_TABLA = "\x1b2"

# IMP-ENC (9-dic): un trabajo encolado con `reintentar=True` (el encabezado del
# ticket en vivo) no se descarta al primer rechazo: se reintenta hasta
# REINTENTOS_TRABAJO veces más, separadas ESPERA_REINTENTO_S. Lo que se encola
# detrás espera (el orden del ticket se conserva). Los demás trabajos siguen
# como antes: un rechazo los descarta (sin ráfagas de tickets viejos, 27-nov).
REINTENTOS_TRABAJO = 5
ESPERA_REINTENTO_S = 2.0


class RealtimePrinter:
    """Imprime líneas de texto en orden, en un hilo dedicado, sin bloquear al llamador."""

    def __init__(self, printer_name: str = PRINTER_NAME,
                 reintentos: int = REINTENTOS_TRABAJO,
                 espera_reintento_s: float = ESPERA_REINTENTO_S):
        self._printer_name = printer_name
        self._reintentos = max(0, int(reintentos))
        self._espera_reintento_s = max(0.0, float(espera_reintento_s))
        self._queue: "queue.Queue[tuple[str, bool]]" = queue.Queue()
        self._thread = threading.Thread(target=self._worker, daemon=True)
        self._thread.start()

    def enqueue(self, text: str, reintentar: bool = False) -> None:
        """Encola texto para impresión. No bloquea ni lanza excepciones.

        Cada llamada se imprime en un job RAW independiente (no se concatenan
        en un único string como hace la reimpresión de ciclos guardados). Si
        el texto no termina en salto de línea, al llegar a la impresora física
        queda pegado sin espacio al siguiente fragmento encolado — se agrega
        aquí para garantizar que cada fragmento encolado quede en su propia línea.

        `reintentar=True` (IMP-ENC): si la impresora rechaza el trabajo, se
        reintenta antes de pasar al siguiente en vez de descartarlo.
        """
        # TIR-02: un trabajo con tabla (ticket_formatter.para_impresora)
        # termina en ESC 2 con su último salto de línea ya puesto antes: no se
        # agrega otro (saldría una línea en blanco)
        if not text.endswith("\n") and not text.endswith(FIN_TRABAJO_CON_TABLA):
            text += "\n"
        self._queue.put((text, bool(reintentar)))

    def estado(self) -> str:
        """Estado de la impresora según Windows (win32_printer.estado_impresora)."""
        return estado_impresora(self._printer_name)

    def _imprimir(self, text: str) -> bool:
        try:
            return print_raw(text, self._printer_name) is True
        except Exception as exc:
            logger.warning("RealtimePrinter: error inesperado al imprimir: %s", exc)
            return False

    def _worker(self):
        while True:
            text, reintentar = self._queue.get()
            try:
                intentos = 1 + (self._reintentos if reintentar else 0)
                for intento in range(1, intentos + 1):
                    if self._imprimir(text):
                        if intento > 1:
                            logger.info("RealtimePrinter: trabajo impreso en el intento %d",
                                        intento)
                        break
                    if intento < intentos:
                        logger.warning("RealtimePrinter: trabajo rechazado (intento %d de %d); "
                                       "se reintenta en %.1f s", intento, intentos,
                                       self._espera_reintento_s)
                        time.sleep(self._espera_reintento_s)
                else:
                    logger.warning("RealtimePrinter: print_raw devolvió False, línea descartada"
                                   + (" tras %d intentos" % intentos if reintentar else ""))
            except Exception as exc:     # nunca muere el hilo de impresión
                logger.warning("RealtimePrinter: error inesperado al imprimir: %s", exc)
            finally:
                self._queue.task_done()
