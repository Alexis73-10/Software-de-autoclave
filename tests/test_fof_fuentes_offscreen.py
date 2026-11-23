"""FOF: fuentes del sistema en la plataforma offscreen de Qt (Windows).

En Windows, ``offscreen`` usa FreeType y busca las fuentes en
``QT_QPA_FONTDIR``; ``autoclave.ui_qml.app`` lo fija al importarse
(``preparar_fuentes_offscreen``). Sin eso faltaban Tahoma y Consolas y las
capturas y detectores medían con otra letra.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
TIPOGRAFIA = RAIZ / "src" / "autoclave" / "ui_qml" / "qml" / "Tema" / "Tipografia.qml"

_GUION = r'''
import json, os
from PySide6.QtGui import QFont, QFontInfo, QGuiApplication
from autoclave.ui_qml import app as app_mod
qapp = QGuiApplication([])
app_mod._cargar_fuentes()
print("FOF=" + json.dumps({
    "fontdir": os.environ.get("QT_QPA_FONTDIR"),
    "faltantes": app_mod.fuentes_faltantes(),
    "resueltas": {f: QFontInfo(QFont(f)).family() for f in app_mod.FAMILIAS_TIPOGRAFIA},
}))
'''


def _correr_offscreen(entorno_extra=None) -> dict:
    env = {k: v for k, v in os.environ.items() if k != "QT_QPA_FONTDIR"}
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = str(RAIZ / "src") + os.pathsep + env.get("PYTHONPATH", "")
    env.update(entorno_extra or {})
    p = subprocess.run([sys.executable, "-X", "utf8", "-c", _GUION], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", env=env, timeout=180)
    for linea in p.stdout.splitlines():
        if linea.startswith("FOF="):
            return json.loads(linea[4:])
    raise AssertionError(f"el subproceso no reportó (código {p.returncode}): {p.stderr[-2000:]}")


@pytest.mark.skipif(sys.platform != "win32", reason="solo Windows: offscreen sin base de fuentes de Windows")
def test_offscreen_resuelve_las_familias_de_tipografia():
    r = _correr_offscreen()
    assert r["fontdir"], "app.py no fijó QT_QPA_FONTDIR en offscreen"
    assert Path(r["fontdir"]).name.lower() == "fonts"
    assert r["faltantes"] == [], f"fuentes faltantes en offscreen: {r['faltantes']}"
    for familia, resuelta in r["resueltas"].items():
        assert resuelta == familia, f"{familia} se resuelve como {resuelta}"


@pytest.mark.skipif(sys.platform != "win32", reason="solo Windows")
def test_offscreen_no_pisa_un_fontdir_ya_fijado(tmp_path):
    r = _correr_offscreen({"QT_QPA_FONTDIR": str(tmp_path)})
    assert r["fontdir"] == str(tmp_path)


def test_preparar_fuentes_offscreen_reglas():
    from autoclave.ui_qml.app import preparar_fuentes_offscreen

    e = {"QT_QPA_PLATFORM": "offscreen", "WINDIR": r"D:\Win"}
    preparar_fuentes_offscreen(e, "win32")
    assert e["QT_QPA_FONTDIR"] == os.path.join(r"D:\Win", "Fonts")

    e = {"QT_QPA_PLATFORM": "offscreen", "QT_QPA_FONTDIR": "X"}
    preparar_fuentes_offscreen(e, "win32")
    assert e["QT_QPA_FONTDIR"] == "X"

    for entorno, plataforma in (({"QT_QPA_PLATFORM": "windows"}, "win32"),
                                ({}, "win32"),
                                ({"QT_QPA_PLATFORM": "offscreen"}, "linux")):
        e = dict(entorno)
        preparar_fuentes_offscreen(e, plataforma)
        assert "QT_QPA_FONTDIR" not in e


def test_familias_tipografia_iguales_al_qml():
    from autoclave.ui_qml.app import FAMILIAS_TIPOGRAFIA

    texto = TIPOGRAFIA.read_text(encoding="utf-8")
    en_qml = re.findall(r'readonly property string familia\w*:\s*"([^"]+)"', texto)
    assert en_qml, "no se encontraron familias en Tipografia.qml"
    assert sorted(set(en_qml)) == sorted(FAMILIAS_TIPOGRAFIA)


def test_exigir_fuentes_textos_caben():
    from tests.helpers.textos_caben_qml import _exigir_fuentes

    assert _exigir_fuentes('FUENTES_FALTANTES=[]\nRESULTADO={}', {"a": 1}) == {"a": 1}
    with pytest.raises(AssertionError, match="Tahoma"):
        _exigir_fuentes('FUENTES_FALTANTES=["Tahoma"]', {})


@pytest.mark.skipif(sys.platform != "win32", reason="solo Windows")
def test_revision_de_solapes_sin_fuentes_no_es_valida(tmp_path, monkeypatch):
    """Con QT_QPA_FONTDIR en una carpeta vacía faltan Tahoma y Consolas: el
    detector de solapes falla con las familias en vez de dar «0 solapes»."""
    from tests.helpers.solapes_qml import revisar_qml

    vacia = tmp_path / "sin_fuentes"
    vacia.mkdir()
    monkeypatch.setenv("QT_QPA_FONTDIR", str(vacia))
    monkeypatch.setenv("PYTHONPATH", str(RAIZ / "src") + os.pathsep + os.environ.get("PYTHONPATH", ""))
    with pytest.raises(AssertionError, match="Tahoma"):
        revisar_qml("import QtQuick\nWindow { width: 100; height: 100 }\n", str(tmp_path))
