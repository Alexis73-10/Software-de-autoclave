"""ASI (9-dic): aviso de la actualización en las dos pantallas (parte pura
del puente y textos)."""
import json
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

RAIZ = Path(__file__).resolve().parents[1] / "src" / "autoclave"


def test_actualizacion_publica_normaliza():
    from autoclave.ui_qml.bridge.ui_bridge import actualizacion_publica
    assert actualizacion_publica(None)["fase"] == "inactiva"
    assert actualizacion_publica({"fase": "otra"})["fase"] == "inactiva"
    e = actualizacion_publica({"fase": "lista", "progreso": 3, "segundos": 7.0, "version": "1.0.0"})
    assert e == {"fase": "lista", "progreso": 1.0, "version": "1.0.0", "segundos": 7, "motivo": ""}
    assert actualizacion_publica({"fase": "preparando", "segundos": None})["segundos"] == -1
    assert actualizacion_publica({"fase": "error", "motivo": "suma_distinta"})["motivo"] == "suma_distinta"


def test_textos_del_aviso_en_es_y_en():
    for idioma in ("es", "en"):
        d = json.loads((RAIZ / "i18n" / f"{idioma}.json").read_text(encoding="utf-8"))
        a = d["actualizacion"]
        for k in ("aviso_titulo", "aviso_preparando", "aviso_reinicio", "aviso_reiniciando",
                  "reiniciar_ahora", "solo_setups", "err_error", "err_suma_distinta"):
            assert a[k]
        assert "{segundos}" in a["aviso_reinicio"] and "{porcentaje}" in a["aviso_preparando"]
