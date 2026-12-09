"""OPCIONES > Entradas / Salidas: las dos pantallas QML cargan sin avisos y exponen
los elementos que el plan exige (§5, §6.1)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

RAIZ = Path(__file__).resolve().parents[1]

_GUION = r"""
import json, sys
sys.path.insert(0, "src")
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
import autoclave.ui_qml.bridge.i18n_qml  # noqa
import autoclave.ui_qml.controllers  # noqa
qml_dir = sys.argv[1]
app = QGuiApplication([])
e = QQmlEngine(); e.addImportPath(qml_dir)
avisos = []
e.warnings.connect(lambda ws: avisos.extend(w.toString() for w in ws))

vivos = []

def cargar(fuente, nombre):
    c = QQmlComponent(e)
    vivos.append(c)
    c.setData(fuente, QUrl.fromLocalFile(qml_dir + "/" + nombre))
    raiz = c.create()
    assert raiz is not None, c.errorString()
    vivos.append(raiz)
    return raiz

pantalla = cargar(b'''import QtQuick
import "Pantallas"
Item { width: 1100; height: 1500; OpcionesEntradasSalidas { anchors.fill: parent } }''', "prueba_es.qml")
for nombre in ("opcionesEntradasSalidas", "selectorSegmentosES", "entradasSalidasController",
               "dialogoModoPrueba", "botonHabilitarModoPrueba", "pieEnlaceES", "bannerModoPrueba",
               "botonSalirModoPrueba", "dialogoSalirModoPrueba"):
    assert pantalla.findChild(QObject, nombre) is not None, nombre

cal = cargar(b'''import QtQuick
import Autoclave.Controllers
import "Pantallas"
Item { width: 1100; height: 1500
  EntradasSalidasController { id: c }
  OpcionesCalibracionSensor { anchors.fill: parent; controlador: c
      segmento: "temperatura"; sensor: "temp_camara"; nombreSensor: "Temperatura camara" } }''',
             "prueba_cal.qml")
for nombre in ("opcionesCalibracionSensor", "botonVolverCalibracion", "lecturaVivaCalibracion",
               "capturar_bajo", "capturar_alto", "resultadoCalibracion", "botonRestaurarUltimo",
               "botonRestaurarDefecto", "botonAplicarCalibracion",
               "dialogoCalibracionFueraDeRango", "dialogoRestaurarCalibracion"):
    assert cal.findChild(QObject, nombre) is not None, nombre
print(json.dumps({"avisos": [a for a in avisos if "sesion" not in a.lower()]}))
"""


def test_las_dos_pantallas_cargan_sin_avisos():
    qml = RAIZ / "src" / "autoclave" / "ui_qml" / "qml"
    r = subprocess.run([sys.executable, "-c", _GUION, str(qml)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=RAIZ, timeout=90,
                       env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert r.returncode == 0, r.stderr[-2000:]
    assert json.loads(r.stdout.strip().splitlines()[-1])["avisos"] == []


def test_salir_del_modo_prueba_pide_confirmacion():
    """9-dic: el botón abre el diálogo; solo el diálogo ordena la salida.
    Las salidas automáticas (abandono, inactividad) no preguntan."""
    qml = (Path(__file__).resolve().parents[1] / "src/autoclave/ui_qml/qml/Pantallas"
           / "OpcionesEntradasSalidas.qml").read_text(encoding="utf-8")
    boton = qml[qml.index('objectName: "botonSalirModoPrueba"'):]
    boton = boton[:boton.index("}")]
    assert "raiz.confirmarSalidaPrueba(null)" in boton
    assert "salirModoPrueba" not in boton
    dialogo = qml[qml.index('objectName: "dialogoSalirModoPrueba"'):]
    dialogo = dialogo[:dialogo.index("\n    }")]
    assert "control.salirModoPrueba(\"salida solicitada\")" in dialogo
    assert 'control.salirModoPrueba("inactividad de la interfaz")' in qml


_GUION_SALIR = r"""
import sys
sys.path.insert(0, "src")
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
import autoclave.ui_qml.bridge.i18n_qml  # noqa
import autoclave.ui_qml.controllers  # noqa
qml_dir = sys.argv[1]
app = QGuiApplication([])
e = QQmlEngine(); e.addImportPath(qml_dir)
c = QQmlComponent(e)
c.setData(b'''import QtQuick
import "Pantallas"
Item { width: 1100; height: 1500; OpcionesEntradasSalidas { objectName: "p"; anchors.fill: parent } }''',
          QUrl.fromLocalFile(qml_dir + "/prueba_salir.qml"))
raiz = c.create(); assert raiz is not None, c.errorString()
p = raiz.findChild(QObject, "p")
dlg = p.findChild(QObject, "dialogoSalirModoPrueba")
sel = p.findChild(QObject, "selectorSegmentosES")
p.setProperty("segmento", "salidas")
# sin modo prueba: cambia sin preguntar
sel.elegido.emit(0); assert p.property("segmento") == "entradas" and not dlg.property("visible")
p.setProperty("segmento", "salidas")
p.setProperty("modoPruebaActivo", True)
sel.elegido.emit(2)
assert dlg.property("visible") and p.property("segmento") == "salidas"
dlg.descartado.emit(); dlg.setProperty("visible", False)
assert p.property("segmento") == "salidas"
sel.elegido.emit(2); dlg.confirmado.emit()
assert p.property("segmento") == "temperatura" and not dlg.property("visible")
print("OK")
"""


def test_cambiar_de_segmento_en_modo_prueba_pide_confirmacion():
    qml = Path(__file__).resolve().parents[1] / "src/autoclave/ui_qml/qml"
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    r = subprocess.run([sys.executable, "-c", _GUION_SALIR, str(qml)], capture_output=True, text=True,
                       cwd=Path(__file__).resolve().parents[1], env=env, timeout=120)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout + r.stderr


def test_salir_de_la_seccion_en_modo_prueba_pide_confirmacion():
    """Opciones: otra sección, Atrás, Inicio y Menú pasan por la confirmación;
    cerrar sesión no."""
    qml = (Path(__file__).resolve().parents[1] / "src/autoclave/ui_qml/qml/Pantallas"
           / "Opciones.qml").read_text(encoding="utf-8")
    assert "_conConfirmacionPrueba(() => raiz._elegirSeccion(clave, true))" in qml
    assert "_conConfirmacionPrueba(() => raiz._salirCon(senal, true))" in qml
    assert "raiz._conConfirmacionPrueba(() => raiz.menuPulsado())" in qml
    assert "function cerrarSesion() { _salirCon(cerrarSesionPulsado, true) }" in qml
