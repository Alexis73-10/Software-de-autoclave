# tools/sonda_ui/lanzador.py
#
# Sonda de interacción con la UI (SUI, 25-nov): proceso de una pantalla QML con
# la sonda montada. Ejecuta autoclave.ui_qml.app.main en este mismo proceso
# (como tests/banco/rv_interaccion.py) y, al llegar a QGuiApplication.exec, ya
# creadas las ventanas, monta la sonda sobre la ventana QML y sigue con el exec
# original. No toca app.py ni nada de src/.
#
#   python tools/sonda_ui/lanzador.py --puerta 1 --puerto 18761
#       [--visible --escala 0.4] [--ancho 1200 --alto 1920] [--x 0]
#       [--bitacora ARCHIVO --capturas DIR --capturas-buzon DIR]
#
# El token de la sesión llega en la variable SONDA_UI_TOKEN (la fija
# sesion.py). Se niega a correr si no se cumplen los límites SUI-L1.

import argparse
import collections
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
for _p in (str(RAIZ / "src"), str(RAIZ)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tools.sonda_ui import limites  # noqa: E402


def _args(argv=None):
    ap = argparse.ArgumentParser(description="Pantalla QML con la sonda SUI")
    ap.add_argument("--puerta", type=int, choices=(1, 2), required=True)
    ap.add_argument("--puerto", type=int, default=None)
    ap.add_argument("--visible", action="store_true")
    ap.add_argument("--escala", type=float, default=0.4)
    ap.add_argument("--ancho", type=int, default=1200)
    ap.add_argument("--alto", type=int, default=1920)
    ap.add_argument("--x", type=int, default=None)
    ap.add_argument("--bitacora", default=None)
    ap.add_argument("--capturas", default=None)
    ap.add_argument("--capturas-buzon", default=None)
    return ap.parse_args(argv)


def main(argv=None) -> int:
    a = _args(argv)
    try:
        limites.verificar()
    except limites.SondaRechazada as ex:
        print(f"Se niega: {ex}", file=sys.stderr)
        return 2
    token = os.environ.get("SONDA_UI_TOKEN", "")
    if not token:
        print("Se niega: falta SONDA_UI_TOKEN", file=sys.stderr)
        return 2
    # SUI-L3: nunca reiniciar el PC desde la UI
    os.environ["AUTOCLAVE_REINICIO_PC"] = "0"
    os.environ.pop("AUTOCLAVE_APAGADO_REAL", None)
    if a.visible:
        os.environ.pop("QT_QPA_PLATFORM", None)
        os.environ["QT_SCALE_FACTOR"] = f"{a.escala:g}"
    else:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ.pop("QT_SCALE_FACTOR", None)

    from PySide6.QtCore import qInstallMessageHandler
    from PySide6.QtGui import QGuiApplication, QWindow
    from PySide6.QtQuick import QQuickWindow

    avisos = collections.deque(maxlen=500)

    def manejador(_tipo, _contexto, texto):
        avisos.append(texto)
        try:
            print("QML:", texto, file=sys.stderr, flush=True)
        except Exception:  # noqa: BLE001
            pass

    qInstallMessageHandler(manejador)

    x = a.x if a.x is not None else (0 if a.puerta == 1 else a.ancho + 20)

    def mostrar(self):
        # mismo lienzo lógico en offscreen y en visible (coordenadas estables)
        self.setGeometry(x, 0, a.ancho, a.alto)
        self.show()

    QWindow.showFullScreen = mostrar

    exec_original = QGuiApplication.exec
    estado = {}

    def exec_con_sonda(self):
        from tools.sonda_ui.sonda import Sonda
        ventanas = [w for w in QGuiApplication.topLevelWindows() if isinstance(w, QQuickWindow)]
        if not ventanas:
            print("Sin ventana QML: no se monta la sonda", file=sys.stderr)
        else:
            estado["sonda"] = Sonda(a.puerta, ventanas[0], token,
                                    a.puerto if a.puerto is not None else limites.PUERTOS[a.puerta],
                                    bitacora=a.bitacora, capturas=a.capturas,
                                    capturas_buzon=a.capturas_buzon, avisos=avisos)
            print(f"SONDA_LISTA puerta={a.puerta} puerto={estado['sonda'].puerto}", flush=True)
        try:
            return exec_original()      # exec es estático en PySide6
        finally:
            if "sonda" in estado:
                estado["sonda"].detener()

    QGuiApplication.exec = exec_con_sonda
    os.chdir(RAIZ)      # resource_path resuelve los .qml contra src/ del directorio actual
    from autoclave.ui_qml import app as app_ui
    return app_ui.main(["--door", str(a.puerta)])


if __name__ == "__main__":
    sys.exit(main())
