"""TIR-10 (tirilla con las entradas mostradas, decisión de Cristian Cubides
2-dic): qué sondas se imprimen como columnas de la tabla del ticket.

- TIR-11 (10-dic): una sonda No en uso elegida en las entradas mostradas se
  imprime, marcada «(monitoreo)»; una no instalada no.
- La Principal se imprime siempre: primera si no estaba elegida y, si quedaran
  4, se descarta la última entrada mostrada.
- Tope de 3; sin presión elegida, sin columna de presión; programa sin
  Referencia: solo la Principal y las presiones elegidas.
"""

from types import SimpleNamespace

import pytest

from autoclave.core.runtime import columnas_ticket as ct

TODAS = ["temp_camara", "temp_2_camara", "temp_referencia", "temp_drenaje",
         "pres_camara", "pres_chaqueta", "pres_empaque_1", "pres_empaque_2"]


def _programa(entradas, principal="temp_camara", referencias=("temp_ref",)):
    sensores = {s: "no_en_uso" for s in ("temp_camara", "temp_2_camara", "temp_ref")}
    sensores[principal] = "principal"
    for r in referencias:
        sensores[r] = "referencia"
    return SimpleNamespace(sensores=sensores, entradas_mostradas=list(entradas))


@pytest.fixture
def habilitadas(monkeypatch):
    """AI que declara el perfil (sondas instaladas), ajustable por prueba."""
    from autoclave.core.runtime import io_names
    lista = list(TODAS)
    monkeypatch.setattr(io_names, "leer_io_enabled", lambda profile=None: {"AI": lista})
    return lista


def _claves(programa):
    return [c["clave"] for c in ct.columnas_de_programa(programa, None)]


# ── resolver (puro) ─────────────────────────────────────────────────────────

def test_resolver_respeta_el_orden_del_menu():
    assert ct.resolver(["temp_camara", "temp_referencia", "pres_camara"], "temp_camara") == \
        ["temp_camara", "temp_referencia", "pres_camara"]
    assert ct.resolver(["pres_camara", "temp_camara"], "temp_camara") == ["pres_camara", "temp_camara"]


def test_resolver_incluye_no_en_uso_y_excluye_no_instaladas():
    assert ct.resolver(["temp_camara", "temp_2_camara", "pres_camara"], "temp_camara",
                       no_en_uso=["temp_2_camara"]) == ["temp_camara", "temp_2_camara", "pres_camara"]
    assert ct.resolver(["temp_camara", "pres_chaqueta"], "temp_camara",
                       habilitadas=["temp_camara", "pres_camara"]) == ["temp_camara"]


def test_resolver_principal_primera_si_no_estaba_y_descarta_la_ultima():
    assert ct.resolver(["temp_referencia", "pres_camara"], "temp_camara") == \
        ["temp_camara", "temp_referencia", "pres_camara"]
    assert ct.resolver(["temp_referencia", "pres_camara", "pres_chaqueta"], "temp_camara") == \
        ["temp_camara", "temp_referencia", "pres_camara"]


def test_resolver_tope_de_tres_y_sin_repetidas_ni_desconocidas():
    assert ct.resolver(["temp_camara", "temp_camara", "puerta", "pres_camara", "pres_chaqueta",
                        "pres_empaque_1"], "temp_camara") == \
        ["temp_camara", "pres_camara", "pres_chaqueta"]


def test_resolver_principal_aunque_no_figure_como_habilitada():
    assert ct.resolver(["pres_camara"], "temp_camara", habilitadas=["pres_camara"]) == \
        ["temp_camara", "pres_camara"]


# ── columnas del programa (con gestion_programas) ───────────────────────────

def test_sonda_no_en_uso_elegida_se_imprime_marcada(habilitadas):
    prog = _programa(["temp_camara", "temp_2_camara", "pres_camara"])
    cols = ct.columnas_de_programa(prog, None)
    assert [c["clave"] for c in cols] == ["temp_camara", "temp_2_camara", "pres_camara"]
    assert [c.get("monitoreo", False) for c in cols] == [False, True, False]


def test_principal_siempre_presente_y_primera(habilitadas):
    prog = _programa(["temp_referencia", "pres_camara", "pres_chaqueta"])
    cols = ct.columnas_de_programa(prog, None)
    assert [c["clave"] for c in cols] == ["temp_camara", "temp_referencia", "pres_camara"]
    assert [c["principal"] for c in cols] == [True, False, False]


def test_principal_distinta_de_temp_camara(habilitadas):
    prog = _programa(["temp_camara", "pres_camara"], principal="temp_ref", referencias=())
    # temp_camara queda No en uso: se imprime (TIR-11); la Principal va primera
    assert _claves(prog) == ["temp_referencia", "temp_camara", "pres_camara"]


def test_programa_sin_referencia_imprime_la_elegida_como_monitoreo(habilitadas):
    prog = _programa(["temp_camara", "temp_referencia", "pres_camara"], referencias=())
    assert _claves(prog) == ["temp_camara", "temp_referencia", "pres_camara"]


def test_sin_presion_elegida_sin_columna_de_presion(habilitadas):
    prog = _programa(["temp_camara", "temp_referencia"])
    cols = ct.columnas_de_programa(prog, None)
    assert [c["tipo"] for c in cols] == ["temp", "temp"]


def test_no_instalada_no_se_imprime(habilitadas):
    habilitadas.remove("pres_chaqueta")
    prog = _programa(["temp_camara", "pres_chaqueta", "pres_camara"])
    assert _claves(prog) == ["temp_camara", "pres_camara"]


def test_nombre_de_pantalla_en_los_dos_idiomas(habilitadas):
    cols = ct.columnas_de_programa(_programa(["temp_camara", "pres_camara"]), None)
    assert cols[0]["nombre"] == {"es": "Temperatura cámara", "en": "Chamber temperature"}
    assert cols[1]["nombre"]["es"] == "Presión cámara"
    assert all(c["clave"] != c["nombre"]["es"] for c in cols)   # nunca el nombre interno


def test_error_cae_a_principal_y_presion(monkeypatch):
    from autoclave.core.managers import gestion_programas as gp

    def roto(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(gp, "entradas_de", roto)
    assert _claves(_programa(["temp_referencia"])) == ["temp_camara", "pres_camara"]


def test_valores_por_columna_con_la_clave_del_estado():
    cols = [ct.describir("temp_camara", True), ct.describir("temp_referencia", False),
            ct.describir("pres_camara", False)]
    assert ct.valores(cols, {"temp_camara": 134.2, "temp_ref": 133.9}, {"pres_camara": None}) == \
        [134.2, 133.9, None]


def test_leyenda_marca_monitoreo_y_se_conserva_al_guardar(habilitadas):
    from autoclave.services.domain.logging import ticket_formatter as tf
    import json
    prog = _programa(["temp_camara", "temp_2_camara", "pres_camara"])
    cols = tf.columnas_validas(json.dumps(ct.columnas_de_programa(prog, None)))
    leyenda = tf.lineas_leyenda(cols, tf.Presentacion())
    assert any("(control)" in l for l in leyenda)
    assert sum("(monitoreo)" in l for l in leyenda) == 1
    assert len(tf.lineas_cabecera_tabla(cols, tf.Presentacion())[0]) == 32


def test_columnas_sin_monitoreo_guardan_el_mismo_json(habilitadas):
    prog = _programa(["temp_camara", "temp_referencia", "pres_camara"])
    assert all("monitoreo" not in c for c in ct.columnas_de_programa(prog, None))
