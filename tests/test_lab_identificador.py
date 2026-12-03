"""LAB (2-dic): identificador de unidad del Software de laboratorio y
configuración (data/laboratorio.json)."""

import json

import pytest

from autoclave.core.runtime.laboratorio import configuracion as cfg
from autoclave.core.runtime.laboratorio import identificador as ident

pytestmark = pytest.mark.req("REQ-131")


def test_luhn_y_formar():
    assert ident.digito_control("0000001") == 8
    assert ident.formar("LV", 1) == "LV-00000018"
    assert ident.formar("LV", 2) == "LV-00000026"
    assert ident.formar("LV", 1, lote=True) == "LVL-00000018"
    with pytest.raises(ValueError):
        ident.formar("lv", 1)
    with pytest.raises(ValueError):
        ident.formar("LV", 0)


@pytest.mark.parametrize("texto,esperado", [
    ("LV-00000018", ("LV-00000018", None)),
    ("  lv-00000018\r\n", ("LV-00000018", None)),          # normalizado
    ("LV-00000017", ("LV-00000017", ident.MOTIVO_CONTROL)),  # Luhn malo
    ("LVL-00000018", ("LVL-00000018", ident.MOTIVO_LOTE)),   # código de lote
    ("XY-00000018", ("XY-00000018", ident.MOTIVO_PREFIJO)),  # otro prefijo
    ("LV-0000018", ("LV-0000018", ident.MOTIVO_FORMATO)),    # 7 dígitos
    ("LV-000000180", ("LV-000000180", ident.MOTIVO_FORMATO)),
    ("LV00000018", ("LV00000018", ident.MOTIVO_FORMATO)),
    ("LV-00000000", ("LV-00000000", ident.MOTIVO_FORMATO)),  # número 0
    ("", ("", ident.MOTIVO_FORMATO)),
    ("LV-0000001é", ("LV-0000001É", ident.MOTIVO_FORMATO)),
    ("ABCDE-00000018", ("ABCDE-00000018", ident.MOTIVO_PREFIJO)),
])
def test_analizar(texto, esperado):
    assert ident.analizar(texto, ("LV",)) == esperado


def test_prefijo_de_cuatro_letras_y_su_lote():
    unidad = ident.formar("ABCD", 1234)
    assert len(unidad) == 13
    assert ident.analizar(unidad, ("ABCD",)) == (unidad, None)
    assert ident.analizar(ident.formar("ABCD", 1234, lote=True), ("ABCD",))[1] == ident.MOTIVO_LOTE


@pytest.mark.parametrize("texto,es", [
    ("LV-00000018", True), ("lv-123", True), ("LVL-00000018", True),
    ("LV00000018", False), ("A1", False), ("LOTE-7", False), ("XLV-00000018", False), ("", False),
])
def test_convivencia_por_prefijo(texto, es):
    assert ident.es_de_laboratorio(texto, ("LV",)) is es


def test_sin_prefijos_nada_es_de_laboratorio():
    assert ident.es_de_laboratorio("LV-00000018", ()) is False
    assert ident.es_de_laboratorio("LV-00000018", None) is False


# ── configuración ───────────────────────────────────────────────────────

TOKEN = "lab_secreto_de_prueba_123"
VALIDA = {"habilitado": True, "url": "http://127.0.0.1:8080/", "equipo": "AC-01",
          "token": TOKEN, "prefijos": ["LV"]}


def test_ausente_es_deshabilitado(tmp_path):
    c = cfg.leer(tmp_path / "laboratorio.json")
    assert c.habilitado is False and c.motivo == "sin_archivo"


@pytest.mark.parametrize("cambio,motivo", [
    ({"habilitado": False}, "deshabilitado"),
    ({"habilitado": "si"}, "deshabilitado"),
    ({"url": "ftp://x"}, "url"),
    ({"url": ""}, "url"),
    ({"equipo": ""}, "equipo"),
    ({"equipo": "con espacio"}, "equipo"),
    ({"token": ""}, "token"),
    ({"token": "corto"}, "token"),
    ({"prefijos": []}, "prefijos"),
    ({"prefijos": ["L"]}, "prefijos"),
    ({"prefijos": ["lv"]}, "prefijos"),
    ({"tiempo_verificar_s": 0}, "tiempo_verificar_s"),
    ({"tiempo_envio_s": "5"}, "tiempo_envio_s"),
])
def test_invalido_es_deshabilitado(tmp_path, cambio, motivo):
    p = tmp_path / "laboratorio.json"
    p.write_text(json.dumps({**VALIDA, **cambio}), encoding="utf-8")
    c = cfg.leer(p)
    assert c.habilitado is False and c.motivo == motivo
    assert TOKEN not in repr(c)


def test_ilegible_es_deshabilitado(tmp_path):
    p = tmp_path / "laboratorio.json"
    p.write_text("{no es json", encoding="utf-8")
    assert cfg.leer(p).motivo == "ilegible"
    p.write_text("[1, 2]", encoding="utf-8")
    assert cfg.leer(p).motivo == "formato"


def test_valida_con_defectos_y_sin_token_en_salidas(tmp_path):
    p = tmp_path / "laboratorio.json"
    datos = dict(VALIDA)
    del datos["prefijos"]
    p.write_text(json.dumps(datos), encoding="utf-8")
    c = cfg.leer(p)
    assert c.habilitado and c.url == "http://127.0.0.1:8080" and c.prefijos == ("LV",)
    assert c.tiempo_verificar_s == cfg.TIEMPO_VERIFICAR_S
    assert TOKEN not in repr(c) and TOKEN not in str(c)
    assert TOKEN not in json.dumps(c.publico())
    assert c.token == TOKEN
