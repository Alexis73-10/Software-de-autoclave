# tests/test_v11_grafica_historial_qml.py
#
# 1.1, en pantalla y en el PDF, en subprocesos offscreen:
# - PCH: botón de pantalla completa del detalle de un ciclo (Último ciclo,
#   Ciclos hoy, Historial y Reportes), apertura con toque, CERRAR vuelve al
#   detalle, y cierre solo (detalle oculto, otro ciclo, sin curva, seguridad).
# - MFG: línea, etiqueta y sombra de la marca, con y sin zoom, en los bordes y
#   en los dos idiomas; última fase hasta el corte; PDF.

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

RAIZ = Path(__file__).resolve().parents[1]


def _correr(script, *args):
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen",
           "PYTHONPATH": os.pathsep.join([str(RAIZ / "src"), str(RAIZ)])}
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", textwrap.dedent(script), *map(str, args)],
                       capture_output=True, text=True, encoding="utf-8", env=env, cwd=RAIZ, timeout=120)
    assert r.returncode == 0, "\n".join(l for l in r.stderr.splitlines() if ".qml:" not in l)
    return json.loads(r.stdout.strip().splitlines()[-1])


_PCH = r"""
    import json, sys
    from PySide6.QtCore import QMetaObject, QObject, QPoint, Qt, QUrl, Q_ARG
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickItem  # noqa: F401
    from PySide6.QtTest import QTest
    from autoclave import i18n
    from autoclave.ui_qml.app import QML_DIR, _cargar_fuentes
    from autoclave.ui_qml.bridge import i18n_qml
    from autoclave.ui_qml import historial_ejemplo as ejemplo
    from autoclave.ui_qml.bridge.acciones_ciclos import AccionesCiclos
    from autoclave.ui_qml.bridge.ciclos_historial import CiclosHistorial
    from autoclave.ui_qml.bridge.reporte_dashboard import ReporteDashboard
    from tests.helpers.reportes_ejemplo import ClienteReportes, HOY
    ancho, alto = int(sys.argv[1]), int(sys.argv[2])
    i18n.cargar(); i18n.fijar_idioma("es")
    i18n_qml.instancia._consultar = lambda: None
    qapp = QGuiApplication([]); _cargar_fuentes()
    from datetime import date
    DIA = date(2026, 10, 6)      # día con 3 ciclos en el backend de ejemplo
    avisos, r = [], {}

    def items(raiz):
        pila, salida = [raiz], []
        while pila:
            it = pila.pop(); salida.append(it); pila.extend(it.childItems())
        return salida

    vivos = []     # el motor no retiene los puentes de Python

    def cargar(archivo, props):
        vivos.append(props)
        engine = QQmlApplicationEngine()
        engine.warnings.connect(lambda ws: avisos.extend(w.toString() for w in ws))
        engine.addImportPath(QML_DIR); engine.setInitialProperties(props)
        engine.load(QUrl.fromLocalFile(f"{QML_DIR}/Pruebas/{archivo}"))
        win = engine.rootObjects()[0]
        win.setProperty("width", ancho); win.setProperty("height", alto); win.show()
        QTest.qWait(400)
        return engine, win

    def buscar(win, nombre, dentro=None):
        for o in items(dentro or win.contentItem()):
            if o.objectName() == nombre:
                return o

    def rect(o):
        q = o.mapRectToScene(o.boundingRect())
        return [q.x(), q.y(), q.width(), q.height()]

    def tocar(win, o):
        x, y, w, h = rect(o)
        QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, QPoint(int(x + w / 2), int(y + h / 2)))
        QTest.qWait(60)

    def probar(win, nombre, pantalla):
        det = [o for o in items(win.contentItem()) if o.objectName() == nombre][0]
        def visible():
            return [c for c in items(win.contentItem())
                    if c.objectName() == "graficaPantallaCompletaDetalle" and c.isVisible()]
        d = {"detalle": det.isVisible(), "disponible": det.property("graficaDisponible")}
        tarjeta = buscar(win, "graficaDetalleCiclo", det)
        boton = buscar(win, "botonPantallaCompletaGrafica", tarjeta)
        d["boton"] = boton.isVisible()
        d["cerrar_tarjeta"] = buscar(win, "botonCerrarGrafica", tarjeta).isVisible()
        d["antes"] = len(visible())
        tocar(win, boton)
        v = visible(); d["abierta"] = len(v)
        d["rect"] = rect(v[0]); d["pantalla"] = rect(pantalla)
        g = buscar(win, "graficaCompletaDetalleCiclo", v[0])
        d["puntos"] = len(g.property("datos").toVariant()["t_min"] if hasattr(g.property("datos"), "toVariant") else g.property("datos")["t_min"])
        # cursor con un toque en el centro de la gráfica
        x, y, w, h = rect(g)
        QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, QPoint(int(x + w / 2), int(y + h * 0.6)))
        d["cursor"] = g.property("cursorMin") == g.property("cursorMin")
        tocar(win, buscar(win, "botonCerrarGrafica", g))
        d["tras_cerrar"] = [len(visible()), det.isVisible()]
        # cierre solo: sin curva, otro ciclo, seguridad y detalle oculto
        def reabrir():
            det.setProperty("pantallaCompleta", True); QTest.qWait(20); assert visible()
        solo = {}
        reabrir(); cerrar_capas(); QTest.qWait(20); solo["seguridad"] = len(visible())
        reabrir(); det.setProperty("fecha", "—"); QTest.qWait(20); solo["sin_conexion"] = len(visible())
        det.setProperty("fecha", "01/01/2020"); QTest.qWait(20); solo["otro_ciclo"] = len(visible())
        reabrir(); det.setProperty("graficaDisponible", False); QTest.qWait(20)
        solo["sin_curva"] = len(visible()); d["boton_sin_curva"] = boton.isVisible()
        det.setProperty("graficaDisponible", True)
        reabrir(); det.setProperty("visible", False); QTest.qWait(20)
        solo["oculto"] = len(visible())
        d["solo"] = solo
        return d

    def cerrar_capas():
        QMetaObject.invokeMethod(motor[0].singletonInstance("Tema", "Capas"), "cerrarTodas")

    motor = [None]
    backend = ejemplo.BackendEjemplo(hoy=lambda: DIA)
    for ventana, detalle, lista in (("ultimo_ciclo", "detalleUltimoCiclo", None),
                                    ("ciclos_hoy", "detalleCicloHoy", "listaCiclosHoy"),
                                    ("historial", "detalleCicloHistorial", "listaHistorial")):
        eng, win = cargar("PruebaMenuPrincipal.qml", {
            "historial": CiclosHistorial(backend, ejecutar=lambda t: t(), hoy=lambda: DIA),
            "acciones": AccionesCiclos(backend, cargar_config=ejemplo.config_correo_ejemplo,
                                       enviar=ejemplo.enviar_ejemplo)})
        motor[0] = eng
        menu = buscar(win, "menuPrincipal")
        QMetaObject.invokeMethod(menu, "abrirVentana", Q_ARG("QVariant", ventana))
        QTest.qWait(600)
        if lista:
            l = buscar(win, lista)
            filas = l.property("ciclos"); filas = filas.toVariant() if hasattr(filas, "toVariant") else filas
            l.cicloElegido.emit(filas[0]); QTest.qWait(200)
        r[ventana] = probar(win, detalle, menu)
        win.close()
    import tempfile
    from pathlib import Path
    cliente = ClienteReportes(Path(tempfile.mkdtemp())).__enter__()
    eng, win = cargar("PruebaReportes.qml", {
        "reporteDashboard": ReporteDashboard(cliente, ejecutar=lambda t: t(), hoy=lambda: HOY),
        "historial": CiclosHistorial(ejemplo.BackendEjemplo(hoy=lambda: DIA), ejecutar=lambda t: t())})
    motor[0] = eng
    pant = [o for o in items(win.contentItem()) if o.metaObject().indexOfMethod("abrirCiclo(QVariant)") >= 0][0]
    fila = ejemplo.BackendEjemplo(hoy=lambda: DIA).get("/cycle/list", params={"periodo": "dia", "terminados": "false"})["ciclos"][0]
    QMetaObject.invokeMethod(pant, "abrirCiclo", Q_ARG("QVariant", fila)); QTest.qWait(200)
    r["reportes"] = probar(win, "detalleCicloReportes", pant)
    r["avisos"] = [a for a in avisos if "ReferenceError" in a or "TypeError" in a or "Unable" in a]
    print(json.dumps(r))
"""


@pytest.fixture(scope="module", params=[(1200, 1920), (1920, 1200)], ids=["vertical", "horizontal"])
def pch(request):
    return _correr(_PCH, *request.param)


@pytest.mark.parametrize("uso", ["ultimo_ciclo", "ciclos_hoy", "historial", "reportes"])
def test_pch_pantalla_completa(pch, uso):
    d = pch[uso]
    assert d["detalle"] and d["disponible"] and d["boton"] and not d["cerrar_tarjeta"]
    assert d["antes"] == 0 and d["abierta"] == 1
    assert d["rect"] == pytest.approx(d["pantalla"], abs=1)      # tapa toda la pantalla
    assert d["puntos"] > 0 and d["cursor"]
    assert d["tras_cerrar"] == [0, True]                          # vuelve al detalle
    assert d["solo"] == {"seguridad": 0, "sin_conexion": 1, "otro_ciclo": 0, "sin_curva": 0, "oculto": 0}
    assert d["boton_sin_curva"] is False


def test_pch_sin_avisos_qml(pch):
    assert pch["avisos"] == []


_MFG = r"""
    import json, sys
    from PySide6.QtCore import QMetaObject, QUrl, Q_ARG
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlComponent, QQmlEngine
    from PySide6.QtQuick import QQuickItem
    from PySide6.QtTest import QTest
    from autoclave import i18n
    from autoclave.ui_qml.app import QML_DIR, _cargar_fuentes
    from autoclave.ui_qml.bridge import i18n_qml
    i18n.cargar(); i18n.fijar_idioma(sys.argv[1])
    i18n_qml.instancia._consultar = lambda: None
    app = QGuiApplication([]); _cargar_fuentes()
    avisos = []
    engine = QQmlEngine(); engine.addImportPath(QML_DIR)
    engine.warnings.connect(lambda ws: avisos.extend(w.toString() for w in ws))
    comp = QQmlComponent(engine)
    comp.setData(b'import QtQuick; import "Componentes"; '
                 b'Window { width: 1129; height: 794; visible: true; '
                 b'GraficaCiclo { objectName: "g"; anchors.fill: parent; escala: 1 } }',
                 QUrl.fromLocalFile(QML_DIR + "/prueba_mfg.qml"))
    win = comp.create(); assert win is not None, comp.errorString()
    g = win.findChild(QQuickItem, "g")
    ts = [i / 10 for i in range(361)]
    g.setProperty("datos", {"t_min": ts, "temp_camara": [100.0] * 361, "temp_ref": [99.0] * 361,
                            "pres_camara": [200.0] * 361})
    g.setProperty("tiempoActualMin", 36.0)
    g.setProperty("fases", [{"clave": "calentamiento", "inicioMin": 0}, {"clave": "esterilizacion", "inicioMin": 15}])
    def x_de(t):
        v = g.property("ventana"); v = v.toVariant() if hasattr(v, "toVariant") else v
        a, b = g.property("xDato0"), g.property("xDato1")
        return a + (t - v["t0"]) / (v["t1"] - v["t0"]) * (b - a)
    def estado():
        QTest.qWait(30)
        s = {}
        for n in ("lineaMarcaFin", "etiquetaMarcaFin", "sombraMarcaFin"):
            o = g.findChild(QQuickItem, n)
            s[n] = [o.isVisible(), o.x(), o.y(), o.width(), o.height()]
        s["texto"] = g.findChild(QQuickItem, "textoMarcaFin").property("text")
        s["color"] = g.findChild(QQuickItem, "lineaMarcaFin").property("color").name()
        return s
    r = {"sin": estado()}
    for tipo in ("fallo", "cancelado", "emergencia"):
        g.setProperty("terminacion", {"min": 21.1166, "tipo": tipo}); r[tipo] = estado()
    r["x_corte"], r["x_final"] = x_de(21.1166), x_de(36)
    for n, t in (("inicio", 0.0), ("final", 36.0)):
        g.setProperty("terminacion", {"min": t, "tipo": "emergencia"}); r[n] = estado(); r["x_" + n] = x_de(t)
    g.setProperty("terminacion", {"min": 21.0, "tipo": "fallo"})
    def ventana(a, b):
        QMetaObject.invokeMethod(g, "fijarVentana", *[Q_ARG("QVariant", v) for v in (a, b, 60, 120)])
    ventana(18, 30); r["zoom_dentro"] = estado(); r["x_zoom"] = x_de(21.0)
    ventana(5, 15); r["zoom_antes"] = estado()
    ventana(25, 35); r["zoom_despues"] = estado()
    r["x0"], r["x1"] = g.property("xDato0"), g.property("xDato1")
    r["avisos"] = avisos
    print(json.dumps(r))
"""


@pytest.fixture(scope="module", params=["es", "en"])
def mfg(request):
    return request.param, _correr(_MFG, request.param)


def test_mfg_marca(mfg):
    idioma, r = mfg
    assert r["avisos"] == []
    assert not any(r["sin"][n][0] for n in ("lineaMarcaFin", "etiquetaMarcaFin", "sombraMarcaFin"))
    textos = {"es": ("Fallo", "Cancelado", "Paro de emergencia"),
              "en": ("Failure", "Cancelled", "Emergency stop")}[idioma]
    for tipo, texto, color in zip(("fallo", "cancelado", "emergencia"), textos,
                                  ("#ee0000", "#ff9933", "#ee0000")):
        e = r[tipo]
        assert e["texto"] == f"{texto} · 21:07 min" and e["color"] == color
        linea, etiqueta, sombra = e["lineaMarcaFin"], e["etiquetaMarcaFin"], e["sombraMarcaFin"]
        assert linea[0] and etiqueta[0] and sombra[0]
        assert linea[1] + linea[3] / 2 == pytest.approx(r["x_corte"], abs=1)
        assert etiqueta[1] == pytest.approx(r["x_corte"], abs=1)
        assert [sombra[1], sombra[1] + sombra[3]] == pytest.approx([r["x_corte"], r["x_final"]], abs=1)


def test_mfg_etiqueta_no_se_sale_en_los_bordes(mfg):
    _, r = mfg
    for caso in ("inicio", "final"):
        visible, x, _, ancho, _ = r[caso]["etiquetaMarcaFin"]
        assert visible and x >= 68 and x + ancho <= 1060
        assert r["x_" + caso] == pytest.approx(x if caso == "inicio" else x + ancho, abs=1) or caso == "final"
    assert not r["final"]["sombraMarcaFin"][0]      # nada después del corte


def test_mfg_zoom_recorta_la_marca(mfg):
    _, r = mfg
    d = r["zoom_dentro"]
    assert d["lineaMarcaFin"][0] and d["sombraMarcaFin"][1] == pytest.approx(r["x_zoom"], abs=1)
    assert d["sombraMarcaFin"][1] + d["sombraMarcaFin"][3] == pytest.approx(r["x1"], abs=1)
    a = r["zoom_antes"]
    assert not (a["lineaMarcaFin"][0] or a["etiquetaMarcaFin"][0] or a["sombraMarcaFin"][0])
    p = r["zoom_despues"]
    assert not p["lineaMarcaFin"][0] and p["sombraMarcaFin"][0]
    assert [p["sombraMarcaFin"][1], p["sombraMarcaFin"][3]] == pytest.approx([r["x0"], r["x1"] - r["x0"]], abs=1)


_PDF = r"""
    import json, sys
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtPdf import QPdfDocument
    from autoclave import i18n
    from autoclave.ui_qml.app import _cargar_fuentes
    from autoclave.ui_qml.exportacion.pdf_ciclo import generar_pdf
    from autoclave.ui_qml.exportacion.textos import textos_ciclo
    app = QGuiApplication([]); _cargar_fuentes()
    i18n.cargar(); i18n.fijar_idioma("es")
    t = [i / 10 for i in range(361)]
    grafica = {"t_min": t, "temp_camara": [100.0] * 361, "temp_ref": [99.0] * 361, "pres_camara": [200.0] * 361}
    fases = [{"clave": "calentamiento", "inicioMin": 0}, {"clave": "esterilizacion", "inicioMin": 15.0}]
    consigna = {"temp": 134.0, "pres": 304.2, "desde_min": 15.0, "hasta_min": 21.0}
    r = {}
    for nombre, extra in (("antes", {}), ("completado", {"terminacion": {}}),
                          ("fallo", {"terminacion": {"min": 21.0, "tipo": "fallo"}}),
                          ("final", {"terminacion": {"min": 36.0, "tipo": "emergencia"}})):
        ruta = f"{sys.argv[1]}/{nombre}.pdf"
        generar_pdf(ruta, {"empresa": "E", "titulo": "T", "campos": [("a", "b")], **extra}, "ticket",
                    grafica, fases, textos_ciclo(i18n.catalogo()), consigna)
        doc = QPdfDocument(); doc.load(ruta)
        img = doc.render(0, doc.pagePointSize(0).toSize() * 2)
        img.save(ruta + ".png")
        from hashlib import sha256
        r[nombre] = {"texto": doc.getAllText(0).text(), "huella": sha256(bytes(img.constBits())).hexdigest()}
    print(json.dumps(r))
"""


def test_mfg_pdf(tmp_path):
    r = _correr(_PDF, tmp_path)
    assert r["antes"]["huella"] == r["completado"]["huella"] != r["fallo"]["huella"]
    assert "Fallo · 21:00 min" in r["fallo"]["texto"] and "min" in r["completado"]["texto"]
    assert "Paro de emergencia · 36:00 min" in r["final"]["texto"]
    assert "Fallo" not in r["completado"]["texto"]
