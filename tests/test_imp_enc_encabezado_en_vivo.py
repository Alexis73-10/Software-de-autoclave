"""IMP-ENC (9-dic, pedido de Cristian): al iniciar la impresión en tiempo real
sale primero el encabezado con los datos del ciclo y luego la fila de títulos
de las columnas, aunque el registro del inicio falle o la impresora rechace
el primer trabajo."""

import logging

from tests.test_cycle_logger_printer import FakePrinter, _build_logger
from autoclave.services.domain.logging.ticket_formatter import sin_control


class ImpresoraConReintento(FakePrinter):
    def __init__(self):
        super().__init__()
        self.reintentar = []

    def enqueue(self, text, reintentar=False):
        self.calls.append(text)
        self.reintentar.append(reintentar)


def _es_encabezado(texto):
    t = sin_control(texto)
    return ("Ciclo No.:" in t and "Temp. Ester.:" in t and "Tiempo Ester.:" in t
            and "Hora" in t and "T1" in t and "P1" in t)


def test_encabezado_primero_con_datos_y_titulos_y_con_reintento():
    printer = ImpresoraConReintento()
    cl = _build_logger(printer)
    cl.update()
    assert _es_encabezado(printer.calls[0])
    assert printer.reintentar[0] is True
    t = sin_control(printer.calls[0]).split("\n")
    # los títulos de las columnas van al final del encabezado, antes de las filas
    assert any(l.startswith("F  Hora") for l in t[-3:])


def test_fallo_del_registro_del_inicio_igual_imprime_el_encabezado(monkeypatch, caplog):
    printer = ImpresoraConReintento()
    cl = _build_logger(printer)

    def falla():
        raise RuntimeError("marca de ciclo")
    # falla después de leer el programa y antes de encolar el encabezado
    monkeypatch.setattr(cl, "_respaldar", lambda tarea: falla())
    cl.respaldo = object()
    with caplog.at_level(logging.ERROR):
        cl.update()
    assert "no se pudo registrar el inicio del ciclo" in caplog.text
    assert len(printer.calls) == 1 and _es_encabezado(printer.calls[0])
    assert "Bowie-Dick" in sin_control(printer.calls[0])


def test_encabezado_que_no_se_puede_armar_sale_minimo(monkeypatch):
    from autoclave.services.domain.logging import cycle_logger as mod
    printer = ImpresoraConReintento()
    cl = _build_logger(printer)
    original = mod.format_header

    def header(meta, p=None):
        if "serie" in meta:
            raise ValueError("dato raro")
        return original(meta, p)
    monkeypatch.setattr(mod, "format_header", header)
    cl.update()
    assert len(printer.calls) == 1 and "Hora" in sin_control(printer.calls[0])


def test_cola_reintenta_el_encabezado_y_conserva_el_orden(monkeypatch):
    from autoclave.devices.printer import realtime_printer as rp_mod
    llamadas, respuestas = [], iter([False, False, True])

    def fake_print_raw(text, printer_name):
        llamadas.append(text)
        return next(respuestas, True)
    monkeypatch.setattr(rp_mod, "print_raw", fake_print_raw)
    rp = rp_mod.RealtimePrinter(espera_reintento_s=0)
    rp.enqueue("encabezado", reintentar=True)
    rp.enqueue("fila 1")
    rp._queue.join()
    assert llamadas == ["encabezado\n"] * 3 + ["fila 1\n"]


def test_cola_no_reintenta_las_filas(monkeypatch):
    from autoclave.devices.printer import realtime_printer as rp_mod
    llamadas = []
    monkeypatch.setattr(rp_mod, "print_raw", lambda t, n: llamadas.append(t) or False)
    rp = rp_mod.RealtimePrinter(espera_reintento_s=0)
    rp.enqueue("fila")
    rp._queue.join()
    assert llamadas == ["fila\n"]


def test_cola_tope_de_reintentos(monkeypatch):
    from autoclave.devices.printer import realtime_printer as rp_mod
    llamadas = []
    monkeypatch.setattr(rp_mod, "print_raw", lambda t, n: llamadas.append(t) or False)
    rp = rp_mod.RealtimePrinter(reintentos=5, espera_reintento_s=0)
    rp.enqueue("encabezado", reintentar=True)
    rp.enqueue("fila")
    rp._queue.join()
    assert llamadas == ["encabezado\n"] * 6 + ["fila\n"]
