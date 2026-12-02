"""TIR-02 y TIR-08: bytes de lo que va a la impresora.

- `para_impresora` envuelve cada tramo de líneas de la tabla en ESC 3 24 /
  ESC 2 y un trabajo con tabla termina siempre en ESC 2, con su último salto
  de línea antes (un trabajo intercalado nunca queda con la interlínea
  cambiada).
- Un texto sin tabla (ticket de arranque, pie, resumen) sale con los mismos
  bytes.
- Los caracteres de caja y el punto medio codifican en cp437 a 0xB3, 0xC4,
  0xC5 y 0xFA (no a «?»).
- `RealtimePrinter.enqueue` no agrega un salto tras el ESC 2 final.
"""

import pytest

from autoclave.core.runtime import columnas_ticket as ct
from autoclave.services.domain.logging import ticket_formatter as tf

ESC3 = b"\x1b3\x18"
ESC2 = b"\x1b2"
COLS = [ct.describir("temp_camara", True), ct.describir("temp_referencia", False),
        ct.describir("pres_camara", False)]


def _fila(fase="S", v=134.3):
    return tf.format_row({"fase_codigo": fase, "timestamp_rel": "00:17:05",
                          "valores": [v, v, 306.8]}, tf.Presentacion(), COLS)


def test_caracteres_de_caja_en_cp437():
    assert "│─┼·".encode("cp437") == b"\xb3\xc4\xc5\xfa"
    assert (tf.VERTICAL, tf.HORIZONTAL, tf.CRUCE, tf.PUNTO) == ("│", "─", "┼", "·")
    texto = "\n".join(tf.lineas_cabecera_tabla(COLS, tf.Presentacion())
                      + [tf.linea_separador_fase(COLS), _fila()])
    assert b"?" not in texto.encode("cp437", errors="replace")


def test_interlinea_de_24_puntos_y_vuelta_a_la_de_fabrica():
    assert tf.INTERLINEA_TABLA_PUNTOS == 24
    assert tf.ESC_INTERLINEA_TABLA.encode("cp437") == ESC3
    assert tf.ESC_INTERLINEA_FABRICA.encode("cp437") == ESC2


def test_fila_en_vivo_queda_autocontenida():
    datos = tf.para_impresora(_fila()).encode("cp437")
    assert datos == ESC3 + _fila().encode("cp437") + b"\n" + ESC2


def test_separador_y_fila_en_el_mismo_trabajo():
    texto = tf.linea_separador_fase(COLS) + "\n" + _fila("H")
    datos = tf.para_impresora(texto).encode("cp437")
    assert datos.startswith(ESC3) and datos.endswith(b"\n" + ESC2)
    assert datos.count(ESC3) == 1 and datos.count(ESC2) == 1


def test_encabezado_con_tabla_al_final():
    meta = {"numero_ciclo": 1, "fecha_inicio": "2026-12-02T10:00:00", "columnas": COLS}
    cab = tf.format_header(meta, tf.Presentacion())
    datos = tf.para_impresora(cab)
    lineas = cab.split("\n")
    # ESC 3 justo antes de la primera línea de la tabla; la leyenda va con la de fábrica
    assert datos.index(tf.ESC_INTERLINEA_TABLA) == datos.index(lineas[-3])  - len(tf.ESC_INTERLINEA_TABLA)
    assert datos.endswith(lineas[-1] + "\n" + tf.ESC_INTERLINEA_FABRICA)


def test_tramos_intercalados_y_trabajo_termina_en_esc2():
    texto = "\n".join([_fila("E"), "Error de ciclo: CIC-03", _fila("E"), "Estado: FALLO"])
    datos = tf.para_impresora(texto).encode("cp437")
    assert datos.count(ESC3) == 2
    assert datos.endswith(ESC2)
    # cada línea que no es de la tabla se imprime con la interlínea de fábrica
    for trozo in (b"Error de ciclo", b"Estado: FALLO"):
        antes = datos[:datos.index(trozo)]
        assert antes.rfind(ESC2) > antes.rfind(ESC3)


@pytest.mark.parametrize("texto", [
    "Fecha: 02/DIC/2026\nHora: 10:00:00", "Temp. final: 80 C\nEstado: COMPLETADO\n\n\n\n\n",
    "", "linea sin salto"])
def test_texto_sin_tabla_sale_con_los_mismos_bytes(texto):
    assert tf.para_impresora(texto) == texto


def test_pie_y_ticket_de_arranque_no_cambian():
    pie = tf.format_footer("COMPLETADO", "2026-12-02T10:30:00", temp_final=80.0)
    assert tf.para_impresora(pie) == pie


def test_sin_control_devuelve_el_texto():
    texto = "\n".join([tf.linea_separador_fase(COLS), _fila()])
    assert tf.sin_control(tf.para_impresora(texto)) == texto + "\n"


def test_realtime_printer_no_agrega_salto_tras_esc2(monkeypatch):
    enviados = []
    monkeypatch.setattr("autoclave.devices.printer.realtime_printer.print_raw",
                        lambda texto, nombre: enviados.append(texto) or True)
    from autoclave.devices.printer.realtime_printer import FIN_TRABAJO_CON_TABLA, RealtimePrinter
    assert FIN_TRABAJO_CON_TABLA == tf.ESC_INTERLINEA_FABRICA
    rp = RealtimePrinter(printer_name="x")
    rp.enqueue(tf.para_impresora(_fila()))
    rp.enqueue("Estado: COMPLETADO")
    rp._queue.join()
    assert enviados == [tf.para_impresora(_fila()), "Estado: COMPLETADO\n"]


def test_reimpresion_del_backend_lleva_la_interlinea(monkeypatch):
    """POST /cycle/history/print envía para_impresora(format_ticket(...))."""
    from pathlib import Path
    import autoclave
    fuente = (Path(autoclave.__file__).parent / "backend" / "rutas" / "historial.py").read_text(
        encoding="utf-8")
    cuerpo = fuente.split("def print_cycle_history", 1)[1].split("\n@router", 1)[0]
    assert "para_impresora(format_ticket(" in cuerpo
