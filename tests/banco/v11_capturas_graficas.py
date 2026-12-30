# tests/banco/v11_capturas_graficas.py
#
# 1.1 (PCH y MFG): capturas de las pantallas reales con datos de ejemplo:
# Historial -> ciclo con la marca de fallo -> gráfica a pantalla completa, y
# ciclo en curso cancelado. No es una prueba automática. Usa la plataforma real
# (offscreen no dibuja los íconos ni el globo); en Linux sin pantalla:
#
#   QSG_RHI_BACKEND=opengl xvfb-run -s "-screen 0 2000x2000x24" \
#       python tests/banco/v11_capturas_graficas.py CARPETA

import os
import sys
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ / "src"), str(RAIZ)]
os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"

from PySide6.QtCore import QMetaObject, QObject, QUrl, Q_ARG  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402,F401
from PySide6.QtTest import QTest  # noqa: E402

from autoclave import i18n  # noqa: E402
from autoclave.ui_qml import historial_ejemplo as ejemplo  # noqa: E402
from autoclave.ui_qml.app import QML_DIR, _cargar_fuentes  # noqa: E402
from autoclave.ui_qml.bridge import i18n_qml  # noqa: E402
from autoclave.ui_qml.bridge.acciones_ciclos import AccionesCiclos  # noqa: E402
from autoclave.ui_qml.bridge.ciclos_historial import CiclosHistorial  # noqa: E402

DIA = date(2026, 10, 6)     # 3 ciclos en el backend de ejemplo
CORTE_MIN = 17.2


class BackendConFallo(ejemplo.BackendEjemplo):
    """El ciclo falla en esterilización a los 17:12 min y la curva sigue hasta los 40."""

    def _ciclos_del_dia(self, d):
        return [{**c, "resultado": "FALLO_ESTERILIZACION"} for c in super()._ciclos_del_dia(d)]

    def get(self, ruta, params=None, **k):
        r = super().get(ruta, params, **k)
        if ruta.endswith("/graph"):
            for x in r["lecturas"]:
                if x["t_s"] >= CORTE_MIN * 60:
                    x["fase"], x["fase_ui"] = "FALLO_ESTERILIZACION", None
        return r


def main(destino: Path) -> int:
    destino.mkdir(parents=True, exist_ok=True)
    i18n.cargar()
    i18n.fijar_idioma("es")
    i18n_qml.instancia._consultar = lambda: None
    app = QGuiApplication([])  # noqa: F841
    _cargar_fuentes()
    vivos = []

    def cargar(archivo, props, ancho, alto, oscuro):
        engine = QQmlApplicationEngine()
        engine.addImportPath(QML_DIR)
        engine.setInitialProperties(props)
        engine.load(QUrl.fromLocalFile(f"{QML_DIR}/Pruebas/{archivo}"))
        engine.singletonInstance("Tema", "Colores").setProperty("oscuro", oscuro)
        win = engine.rootObjects()[0]
        win.setGeometry(0, 0, ancho, alto)
        win.show()
        vivos.append((engine, props))
        QTest.qWait(700)
        return win

    def items(win):
        pila, salida = [win.contentItem()], []
        while pila:
            it = pila.pop()
            salida.append(it)
            pila.extend(it.childItems())
        return salida

    def uno(win, nombre):
        return next(o for o in items(win) if o.objectName() == nombre)

    def guardar(win, nombre):
        QTest.qWait(500)
        win.grabWindow().save(str(destino / f"{nombre}.png"))
        print(nombre)

    for sufijo, ancho, alto, oscuro in (("vertical", 1200, 1920, False), ("vertical_oscuro", 1200, 1920, True),
                                        ("horizontal", 1920, 1200, False)):
        backend = BackendConFallo(hoy=lambda: DIA)
        win = cargar("PruebaMenuPrincipal.qml", {
            "historial": CiclosHistorial(backend, ejecutar=lambda t: t(), hoy=lambda: DIA),
            "acciones": AccionesCiclos(backend, cargar_config=ejemplo.config_correo_ejemplo,
                                       enviar=ejemplo.enviar_ejemplo)}, ancho, alto, oscuro)
        QMetaObject.invokeMethod(uno(win, "menuPrincipal"), "abrirVentana", Q_ARG("QVariant", "historial"))
        QTest.qWait(700)
        guardar(win, f"1_historial_{sufijo}")
        lista = uno(win, "listaHistorial")
        filas = lista.property("ciclos")
        lista.cicloElegido.emit((filas.toVariant() if hasattr(filas, "toVariant") else filas)[0])
        guardar(win, f"2_ciclo_{sufijo}")
        uno(win, "detalleCicloHistorial").setProperty("pantallaCompleta", True)
        next(o for o in items(win) if o.objectName() == "graficaCompletaDetalleCiclo" and o.isVisible()
             ).setProperty("cursorMin", 12.0)
        guardar(win, f"3_pantalla_completa_{sufijo}")
        win.close()

    win = cargar("PruebaCicloEnCurso.qml", {}, 1200, 1920, False)
    pantalla = next(o for o in items(win) if o.metaObject().indexOfProperty("terminacionGrafica") >= 0
                    and o.metaObject().indexOfProperty("cursorMin") >= 0)
    pantalla.setProperty("cursorMin", float("nan"))
    pantalla.setProperty("terminacionGrafica", {"min": 25.5, "tipo": "cancelado"})
    guardar(win, "4_ciclo_en_curso_cancelado")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1] if len(sys.argv) > 1 else "capturas_v11")))
