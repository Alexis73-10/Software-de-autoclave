# tests/test_intro_arranque_qml.py
#
# Intro de arranque (qml/Pantallas/IntroArranque.qml) cargada de verdad dentro de
# Main.qml, en subproceso con QT_QPA_PLATFORM=offscreen (planeacion_animacion_arranque.md §10):
#   - arranque normal: logo y barra desde el primer cuadro (ARV-02), salida de 0,6 s y relevo a la pantalla de reposo
#   - fallo bloqueante al entrar los textos y durante la espera: alarma en < 200 ms, intro congelada, sin relevo
#   - sin progreso: fallo de arranque al vencer el plazo
#   - sin progresoArranque inyectado (pruebas): no hay intro

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from autoclave.ui_qml import app

RAIZ_QML = Path(app.__file__).resolve().parent / "qml"
ES_JSON = Path(app.__file__).resolve().parents[1] / "i18n" / "es.json"

_SCRIPT = textwrap.dedent(r"""
    import json, sys, time
    from PySide6.QtCore import QObject, QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from autoclave.ui_qml.bridge import i18n_qml  # noqa: F401  (singleton I18n)
    from PySide6.QtTest import QTest
    from autoclave.ui_qml.bridge.progreso_arranque import SimuladorProgresoArranque
    from autoclave.ui_qml.controllers import teclado_alfanumerico_controller, teclado_numerico_controller  # noqa: F401

    qml_dir, es_json, escenario = sys.argv[1], sys.argv[2], sys.argv[3]
    qapp = QGuiApplication([])

    etapas = [("iniciando_servicios", 0.2), ("conectando_modulo_es", 0.2),
              ("verificando_sensores", 0.2), ("abriendo_base_datos", 0.2)]
    sim = None
    if escenario != "sin_intro":
        sim = SimuladorProgresoArranque(etapas=etapas, sin_progreso=escenario.startswith("sin_progreso"))

    avisos = []
    engine = QQmlApplicationEngine()
    engine.warnings.connect(lambda ws: avisos.extend(w.toString() for w in ws))
    engine.addImportPath(qml_dir)
    props = {"versionSoftware": "1.0"}
    if sim is not None:
        props["progresoArranque"] = sim
    engine.setInitialProperties(props)
    engine.load(QUrl.fromLocalFile(qml_dir + "/Main.qml"))
    t0 = time.monotonic()
    ventana = engine.rootObjects()[0]
    ventana.show()
    if sim is not None:
        sim.iniciar()

    loader = ventana.findChild(QObject, "introArranque")
    alarma = ventana.findChild(QObject, "alarmaArranque")

    def hay(nombre_tipo):
        return any(o.metaObject().className().startswith(nombre_tipo + "_QML")
                   for o in ventana.findChildren(QObject))

    def esperar(cond, max_s):
        fin = time.monotonic() + max_s
        while not cond() and time.monotonic() < fin:
            QTest.qWait(10)
        return cond()

    r = {"avisos": avisos, "intro_activa": bool(loader.property("active"))}
    if escenario == "normal":
        intro = loader.property("item")
        pie = intro.findChild(QObject, "pieArranque")
        r["pie"] = pie.property("text")
        r["primer_cuadro"] = {n: intro.findChild(QObject, n).property("opacity")
                              for n in ("logoArranque", "rielArranque")}
        r["termino"] = esperar(lambda: not loader.property("active"), 4)
        r["t_total"] = round(time.monotonic() - t0, 2)
        r["reposo"] = hay("Reposo")
        r["alarma"] = bool(alarma.property("visible"))
    elif escenario.startswith("fallo:"):
        intro = loader.property("item")
        en = float(escenario.split(":")[1])
        QTest.qWait(int(en * 1000))
        t_fallo = time.monotonic()
        sim.declarar_fallo()
        r["alarma"] = esperar(lambda: alarma.property("visible"), 1)
        r["ms_alarma"] = round((time.monotonic() - t_fallo) * 1000)
        t_congelado = intro.property("t")
        QTest.qWait(1500)
        r["congelada"] = intro.property("t") == t_congelado
        QTest.qWait(3500)
        r["intro_sigue"] = bool(loader.property("active"))
    elif escenario == "sin_progreso":
        intro = loader.property("item")
        intro.setProperty("plazoSinProgresoMs", 400)   # 20 s en producción
        QTest.qWait(150)
        r["antes_del_plazo"] = bool(alarma.property("visible"))
        r["alarma"] = esperar(lambda: alarma.property("visible"), 2)
        r["sin_progreso"] = bool(intro.property("sinProgreso"))
    elif escenario == "sin_progreso_luego_avanza":
        # P1 (tanda 7): el backend congelado tarda más de 20 s en responder
        # (primer arranque del .exe) y luego avanza: la intro no queda trabada
        intro = loader.property("item")
        intro.setProperty("plazoSinProgresoMs", 400)
        r["alarma"] = esperar(lambda: alarma.property("visible"), 2)
        for _ in etapas:
            sim.avanzar()
        r["alarma_se_retira"] = esperar(lambda: not alarma.property("visible"), 1)
        r["termino"] = esperar(lambda: not loader.property("active"), 6)
    elif escenario == "sin_progreso_retrocede":
        # un retroceso (backend que deja de responder: fracción 0) no retira el fallo
        intro = loader.property("item")
        intro.setProperty("plazoSinProgresoMs", 400)
        sim.avanzar(); sim.detener()   # 0.25
        r["alarma"] = esperar(lambda: alarma.property("visible"), 2)
        sim._completadas = 0
        sim.cambiado.emit()                             # retrocede a 0
        QTest.qWait(150)
        r["sigue_tras_retroceso"] = bool(alarma.property("visible"))
        sim.avanzar(); sim.detener()   # vuelve a 0.25: no es avance nuevo
        QTest.qWait(150)
        r["sigue_sin_avance_nuevo"] = bool(alarma.property("visible"))
        sim.avanzar(); sim.detener()   # 0.5: avance real
        r["se_retira"] = esperar(lambda: not alarma.property("visible"), 1)
    print(json.dumps(r))
""")


def _correr(escenario):
    entorno = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    r = subprocess.run(
        [sys.executable, "-c", _SCRIPT, str(RAIZ_QML), str(ES_JSON), escenario],
        capture_output=True, text=True, encoding="utf-8", env=entorno, timeout=90,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_arranque_normal_muestra_el_logo_de_una_vez_y_sale_al_terminar_las_etapas():
    r = _correr("normal")
    assert r["avisos"] == []
    assert r["intro_activa"] is True
    assert r["pie"] == "Software v1.0"     # sin modelo: solo la versión (D-07)
    assert r["primer_cuadro"] == {"logoArranque": 1, "rielArranque": 0.25}
    assert r["termino"] is True
    # 4 etapas simuladas de 0,2 s + 0,6 s de salida: sin espera de animación
    assert 1.3 <= r["t_total"] <= 2.2
    assert r["reposo"] is True
    assert r["alarma"] is False


@pytest.mark.parametrize("en", ["0.1", "0.6"])
def test_fallo_bloqueante_muestra_la_alarma_y_congela_la_intro(en):
    r = _correr(f"fallo:{en}")
    assert r["avisos"] == []
    assert r["alarma"] is True
    assert r["ms_alarma"] < 200
    assert r["congelada"] is True
    assert r["intro_sigue"] is True        # no pasa a reposo


def test_sin_progreso_declara_fallo_al_vencer_el_plazo():
    r = _correr("sin_progreso")
    assert r["avisos"] == []
    assert r["antes_del_plazo"] is False
    assert r["alarma"] is True
    assert r["sin_progreso"] is True


def test_sin_progreso_arranque_inyectado_no_hay_intro():
    r = _correr("sin_intro")
    assert r["avisos"] == []
    assert r["intro_activa"] is False


def test_sin_progreso_que_luego_avanza_retira_el_fallo_y_termina():
    r = _correr("sin_progreso_luego_avanza")
    assert r["avisos"] == []
    assert r["alarma"] is True
    assert r["alarma_se_retira"] is True
    assert r["termino"] is True


def test_sin_progreso_un_retroceso_no_retira_el_fallo():
    r = _correr("sin_progreso_retrocede")
    assert r["avisos"] == []
    assert r["alarma"] is True
    assert r["sigue_tras_retroceso"] is True
    assert r["sigue_sin_avance_nuevo"] is True
    assert r["se_retira"] is True
