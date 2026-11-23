"""Diagnóstico de fuentes en la plataforma offscreen de Qt (FOF, etapa A).

En Windows, la plataforma ``offscreen`` no usa la base de fuentes de Windows
sino la de FreeType, que busca en ``QT_QPA_FONTDIR``. Este banco corre un
subproceso offscreen por caso (sin ``QT_QPA_FONTDIR`` y con
``QT_QPA_FONTDIR=%WINDIR%\\Fonts``), llama a ``_cargar_fuentes()`` de
``autoclave.ui_qml.app`` y reporta en JSON qué familias resuelve Qt.

Uso (desde la raíz del repositorio o un worktree, con ``PYTHONPATH=<raíz>/src``):

    python tests/banco/fuentes_offscreen_diagnostico.py
    python tests/banco/fuentes_offscreen_diagnostico.py --json salida.json

No abre ventanas: todo proceso Qt va con ``QT_QPA_PLATFORM=offscreen``.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

FAMILIAS = ("Montserrat", "Tahoma", "Consolas")
TEXTO = "Esterilización 134 °C"


def _hijo() -> dict:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtGui import QFont, QFontDatabase, QFontInfo, QFontMetricsF, QGuiApplication

    from autoclave.ui_qml import app as app_mod

    fontdir_al_importar = os.environ.get("QT_QPA_FONTDIR")
    qapp = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841

    ids: list[dict] = []
    original = app_mod.QFontDatabase

    class _Registro:
        @staticmethod
        def addApplicationFont(ruta):
            i = original.addApplicationFont(ruta)
            ids.append({"archivo": os.path.basename(ruta), "id": int(i)})
            return i

    app_mod.QFontDatabase = _Registro
    try:
        app_mod._cargar_fuentes()
    finally:
        app_mod.QFontDatabase = original

    familias = QFontDatabase.families()
    resueltas = {}
    for fam in FAMILIAS:
        f = QFont(fam)
        f.setPixelSize(26)
        resueltas[fam] = {
            "en_base": fam in familias,
            "qfontinfo_family": QFontInfo(f).family(),
            "ancho_px": round(QFontMetricsF(f).horizontalAdvance(TEXTO), 2),
        }
    return {
        "QT_QPA_FONTDIR": fontdir_al_importar,
        "n_familias": len(familias),
        "add_application_font": ids,
        "familias": resueltas,
    }


def _correr(con_fontdir: bool) -> dict:
    entorno = dict(os.environ)
    entorno["QT_QPA_PLATFORM"] = "offscreen"
    entorno.pop("QT_QPA_FONTDIR", None)
    if con_fontdir:
        entorno["QT_QPA_FONTDIR"] = os.path.join(
            os.environ.get("WINDIR") or r"C:\Windows", "Fonts")
    proc = subprocess.run(
        [sys.executable, os.path.abspath(__file__), "--hijo"],
        env=entorno, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=120)
    salida = (proc.stdout or "").strip().splitlines()
    datos = None
    for linea in reversed(salida):
        if linea.startswith("{"):
            try:
                datos = json.loads(linea)
                break
            except ValueError:
                pass
    return {
        "caso": "con QT_QPA_FONTDIR" if con_fontdir else "sin QT_QPA_FONTDIR",
        "codigo_salida": proc.returncode,
        "resultado": datos,
        "avisos_qt": [l for l in (proc.stderr or "").splitlines() if l.strip()][:20],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--hijo", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--json", help="guarda el resultado en este archivo")
    args = ap.parse_args(argv)
    if args.hijo:
        print(json.dumps(_hijo(), ensure_ascii=False))
        return 0
    resultado = [_correr(False), _correr(True)]
    texto = json.dumps(resultado, ensure_ascii=False, indent=2)
    print(texto)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            f.write(texto + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
