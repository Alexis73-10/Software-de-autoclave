"""TIR-01..06 y TIR-09: formato de la tabla de lecturas del ticket del ciclo.

Toda línea de la tabla mide lo mismo que su cabecera (32 con tres columnas),
en todas las unidades e idiomas y con o sin lectura; valores sin ceros a la
izquierda; fase de 2; separador punteado solo al cambiar de fase; leyenda con
el nombre de pantalla y «(control)» en la Principal; encabezado y pie en 24.
"""

import itertools

import pytest

from autoclave.core.runtime import columnas_ticket as ct
from autoclave.services.domain.logging import ticket_formatter as tf

ATM = 74.6
UNIDADES_P = ("kPa", "bar", "mbar", "psi")
CLAVES = {"temp": ("temp_camara", "temp_referencia", "temp_2_camara"),
          "pres": ("pres_camara", "pres_chaqueta", "pres_empaque_1")}


def _combinaciones():
    """Todas las combinaciones de 1 a 3 columnas por tipo (con la Principal)."""
    for n in (1, 2, 3):
        for tipos in itertools.product(("temp", "pres"), repeat=n):
            cuenta = {"temp": 0, "pres": 0}
            cols = []
            for t in tipos:
                cols.append(ct.describir(CLAVES[t][cuenta[t]], principal=not cols))
                cuenta[t] += 1
            yield cols


COMBINACIONES = list(_combinaciones())
PRESENTACIONES = [tf.Presentacion(i, t, pr, ATM)
                  for i in ("es", "en") for t in ("C", "F") for pr in UNIDADES_P]
VALORES = [None, 0.0, 20.0, 74.6, 101.3, 134.3, 199.9, 306.8, 450.0, -10.0]


def _ancho(cols):
    return tf.ANCHO_FASE_HORA + len(cols) * (1 + tf.ANCHO_CELDA)


@pytest.mark.parametrize("p", PRESENTACIONES, ids=lambda p: f"{p.idioma}-{p.temperatura}-{p.presion}")
def test_toda_linea_de_tabla_mide_lo_mismo_que_su_cabecera(p):
    for cols in COMBINACIONES:
        ancho = _ancho(cols)
        cabecera = tf.lineas_cabecera_tabla(cols, p)
        assert len(cabecera) == 3 and all(len(l) == ancho for l in cabecera), cabecera
        assert len(tf.linea_separador_fase(cols)) == ancho
        for v in VALORES:
            for fase in ("PH", "PV", "H", "S", "E", "F", " ", ""):
                fila = tf.format_row({"fase_codigo": fase, "timestamp_rel": "00:17:05",
                                      "valores": [v] * len(cols)}, p, cols)
                assert len(fila) == ancho, (fila, p)


def test_tres_columnas_miden_32():
    cols = COMBINACIONES[-1]
    assert _ancho(cols) == tf.ANCHO_TABLA == 32
    assert all(len(l) == 32 for l in tf.lineas_cabecera_tabla(cols, tf.Presentacion()))


def test_cabecera_con_rotulos_por_tipo_y_unidad_a_la_derecha():
    cols = [ct.describir("temp_camara", True), ct.describir("temp_referencia", False),
            ct.describir("pres_camara", False)]
    r, u, h = tf.lineas_cabecera_tabla(cols, tf.Presentacion())
    assert r == "           │  T1  │  T2  │  P1  "
    assert u == "F  Hora    │     C│     C│   kPa"
    assert h == "───────────┼──────┼──────┼──────"
    cols2 = [ct.describir("pres_camara", False), ct.describir("temp_camara", True),
             ct.describir("pres_chaqueta", False)]
    assert tf.rotulos(cols2) == ["P1", "T1", "P2"]


@pytest.mark.parametrize("presion,simbolo", [("kPa", "kPa"), ("bar", "bar"), ("mbar", "mbar"),
                                             ("psi", "psig")])
def test_unidad_de_presion_en_la_cabecera(presion, simbolo):
    cols = [ct.describir("pres_camara", False)]
    unidad = tf.lineas_cabecera_tabla(cols, tf.Presentacion("en", "F", presion, ATM))[1]
    assert unidad.startswith("F  Time    │") and unidad.endswith(simbolo.rjust(6))
    assert len(simbolo) <= 6


def test_valores_sin_ceros_a_la_izquierda_y_con_los_decimales_de_cada_unidad():
    cols = [ct.describir("temp_camara", True), ct.describir("pres_camara", False)]

    def fila(p, t, pr):
        return tf.format_row({"fase_codigo": "S", "timestamp_rel": "00:17:05",
                              "valores": [t, pr]}, p, cols)
    assert fila(tf.Presentacion(), 134.3, 306.8) == "S  00:17:05│ 134.3│ 306.8"
    assert fila(tf.Presentacion(), 95.3, 15.2) == "S  00:17:05│  95.3│  15.2"
    assert fila(tf.Presentacion("es", "F", "bar"), 134.0, 306.8).endswith("│ 273.2│  3.07")
    assert fila(tf.Presentacion("es", "C", "mbar"), 134.0, 306.8).endswith("│  3068")
    assert fila(tf.Presentacion("es", "C", "psi", ATM), 20.0, ATM - 3.386389 * 15).endswith("│ 15.0v")
    assert fila(tf.Presentacion("es", "C", "psi", None), 20.0, 200.0).endswith("│   ---")


def test_fila_con_una_columna_sin_dato_y_con_todo_sin_dato():
    cols = [ct.describir("temp_camara", True), ct.describir("temp_referencia", False),
            ct.describir("pres_camara", False)]
    p = tf.Presentacion()
    assert tf.format_row({"fase_codigo": "H", "timestamp_rel": "00:12:10",
                          "valores": [101.2, None, 108.5]}, p, cols) == \
        "H  00:12:10│ 101.2│   ---│ 108.5"
    assert tf.format_row({"fase_codigo": "H", "timestamp_rel": "00:12:10",
                          "valores": [None, None, None]}, p, cols) == \
        "H  00:12:10│   ---│   ---│   ---"
    assert tf.format_row({"fase_codigo": "H", "timestamp_rel": "00:12:10",
                          "valores": [float("nan"), None, None]}, p, cols).startswith("H  00:12:10│   ---")


def test_fase_de_dos_caracteres():
    cols = [ct.describir("temp_camara", True)]
    for fase in ("PH", "PV", "H", "S", "E"):
        fila = tf.format_row({"fase_codigo": fase, "timestamp_rel": "00:00:00", "valores": [1.0]},
                             tf.Presentacion(), cols)
        assert fila[:3] == fase.ljust(2) + " " and len(fila) == 18


def test_separador_solo_al_cambiar_de_fase_y_nunca_antes_de_la_primera():
    assert not tf.cambio_de_fase(None, "PH")
    assert not tf.cambio_de_fase("PV", "PV")
    assert not tf.cambio_de_fase("S", "S ")
    assert tf.cambio_de_fase("PV", "H") and tf.cambio_de_fase("S", " ")
    cols = [ct.describir("temp_camara", True), ct.describir("pres_camara", False)]
    assert tf.linea_separador_fase(cols) == "···········│······│······"


def _ciclo(columnas, lecturas_fases):
    import json
    ciclo = {"numero_ciclo": 1, "serie": "S", "modelo": "M", "version_sw": "1", "nombre_ciclo": "N",
             "tipo_ciclo": "t", "temp_esterilizacion": 134, "tiempo_esterilizacion": 4,
             "fecha_inicio": "2026-12-02T10:00:00", "fecha_fin": "2026-12-02T10:30:00",
             "resultado": "COMPLETADO", "columnas_ticket": json.dumps(columnas)}
    lecturas = [{"fase_codigo": f, "timestamp_rel": f"00:0{i}:00", "valor_1": 100.0 + i,
                 "valor_2": 200.0 + i} for i, f in enumerate(lecturas_fases)]
    return ciclo, lecturas


def test_reimpresion_inserta_separadores_con_la_misma_regla():
    cols = [ct.describir("temp_camara", True), ct.describir("pres_camara", False)]
    ciclo, lecturas = _ciclo(cols, ["PH", "PV", "PV", "H", "S", "S", "E"])
    lineas = tf.format_ticket(ciclo, lecturas, tf.Presentacion()).split("\n")
    sep = tf.linea_separador_fase(cols)
    i0 = next(i for i, l in enumerate(lineas) if l.startswith("PH "))
    assert lineas[i0 - 1].startswith("───")           # nada entre la cabecera y la primera fila
    tabla = [l for l in lineas[i0:] if tf.es_linea_tabla(l)]
    assert [l[:2] if l != sep else "··" for l in tabla] == \
        ["PH", "··", "PV", "PV", "··", "H ", "··", "S ", "S ", "··", "E "]


def test_leyenda_con_nombre_de_pantalla_y_marca_control():
    cols = [ct.describir("temp_camara", True), ct.describir("temp_referencia", False),
            ct.describir("pres_camara", False)]
    assert tf.lineas_leyenda(cols, tf.Presentacion()) == [
        "T1: Temperatura cámara (control)", "T2: Temperatura referencia", "P1: Presión cámara"]
    # en inglés «T1: Chamber temperature (control)» mide 33: pasa a la línea siguiente
    assert tf.lineas_leyenda(cols, tf.Presentacion("en")) == [
        "T1:", "Chamber temperature (control)", "T2: Reference temperature", "P1: Chamber pressure"]


def test_leyenda_larga_pasa_a_la_linea_siguiente_sin_recortar():
    col = {**ct.describir("temp_drenaje_camara", True)}
    lineas = tf.lineas_leyenda([col], tf.Presentacion())
    texto = "Temperatura drenaje de cámara (control)"
    assert lineas[0] == "T1:" and "".join(lineas[1:]) == texto
    assert all(len(l) <= tf.ANCHO_TABLA for l in lineas)


def test_encabezado_y_pie_siguen_en_24_columnas():
    cols = COMBINACIONES[-1]
    meta = {"numero_ciclo": 7, "serie": "SN-1", "modelo": "SPK-SAT 45V", "version_sw": "1.0",
            "nombre_ciclo": "Instrumental", "tipo_ciclo": "solido", "temp_esterilizacion": 134,
            "tiempo_esterilizacion": 4, "fecha_inicio": "2026-12-02T10:00:00", "columnas": cols}
    for p in (tf.Presentacion(), tf.Presentacion("en", "F", "psi", ATM)):
        lineas = tf.format_header(meta, p).split("\n")
        n = len(tf.lineas_leyenda(cols, p)) + 3
        # «Units: F, psig (v=inHg vacuum)» ya medía 30 antes de TIR (no es de la tabla)
        assert all(len(l) <= tf.ANCHO_TICKET for l in lineas[:-n]
                   if not l.startswith(("Unidades:", "Units:")))
        assert lineas[-3:] == tf.lineas_cabecera_tabla(cols, p)
        pie = tf.format_footer("COMPLETADO", "2026-12-02T10:30:00", temp_final=80.0, p=p)
        assert all(len(l) <= tf.ANCHO_TICKET for l in pie.split("\n"))


def test_columnas_guardadas_invalidas_caen_a_principal_y_presion():
    for malo in ("", "no json", "[]", '[{"clave": "x", "tipo": "otro"}]',
                 '[{"clave":"a","tipo":"temp"},{"clave":"b","tipo":"temp"},'
                 '{"clave":"c","tipo":"temp"},{"clave":"d","tipo":"temp"}]'):
        cols = tf.columnas_de_ciclo({"columnas_ticket": malo})
        assert [c["clave"] for c in cols] == ["temp_camara", "pres_camara"]
