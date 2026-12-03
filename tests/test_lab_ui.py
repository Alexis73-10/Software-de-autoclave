"""LAB (2-dic): unidades del Software de laboratorio en la ventana «Carga»
(dominio, puente, inicio del ciclo y QML). Convivencia con RCB por prefijo;
laboratorio deshabilitado = cero cambio."""

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from autoclave.ui_qml.domain import registro_carga as dominio

pytestmark = pytest.mark.req("REQ-134")

RAIZ = Path(__file__).resolve().parents[1]
RAIZ_QML = RAIZ / "src" / "autoclave" / "ui_qml" / "qml"
U1, U2, U3 = "LV-00000018", "LV-00000026", "LV-00000034"


def _borrador(prefijos=("LV",)):
    b = dominio.BorradorCarga()
    b.prefijos_lab = prefijos
    b.fijar_catalogo([{"codigo": "A1", "nombre": "Pinza", "activo": True}])
    return b


# ── dominio ─────────────────────────────────────────────────────────────

def test_unidad_entra_sin_lote_con_cantidad_1_y_por_verificar():
    b = _borrador()
    assert b.leer(" lv-00000018 ")[0] == dominio.AVISO_OK
    assert b.lote == "" and b.elementos == []                 # no es el lote de RCB
    assert b.unidades_para_inicio() == [U1]
    assert b.tomar_por_verificar() == [U1] and b.tomar_por_verificar() == []
    fila = b.filas(lambda c, **p: c)[0]
    assert fila["laboratorio"] and fila["cantidad"] == 1 and fila["estadoLab"] == "verificando"


@pytest.mark.parametrize("texto,clave", [
    ("LV-00000017", "laboratorio.aviso_control"),
    ("LVL-00000018", "laboratorio.aviso_lote"),
    ("LV-123", "laboratorio.aviso_formato"),
])
def test_rechazo_local_no_entra(texto, clave):
    b = _borrador()
    tipo, k, _ = b.leer(texto)
    assert (tipo, k) == (dominio.AVISO_ERROR, clave)
    assert b.vacio() and b.tomar_por_verificar() == []


def test_segunda_lectura_rechazada_localmente():
    b = _borrador()
    b.leer(U1)
    tipo, clave, params = b.leer(U1.lower())
    assert (tipo, clave, params["codigo"]) == (dominio.AVISO_ERROR, "laboratorio.aviso_repetida", U1)
    assert b.unidades_para_inicio() == [U1]


def test_codigo_sin_prefijo_sigue_la_regla_de_rcb():
    b = _borrador()
    b.leer("LOTE-9")            # lote de RCB
    b.leer("A1"); b.leer("A1")
    b.leer(U1)
    assert b.lote == "LOTE-9" and b.elementos == [{"codigo": "A1", "cantidad": 2, "manual": False}]
    assert b.para_inicio() == {"lote": "LOTE-9", "elementos": [
        {"codigo": "A1", "cantidad": 2, "manual": False}]}      # sin las unidades de laboratorio


def test_laboratorio_deshabilitado_es_rcb_puro():
    b = _borrador(prefijos=())
    b.leer(U1)                  # sin lote: es el lote de RCB, como hoy
    b.leer(U1)                  # releer el lote: aviso de RCB
    assert b.lote == U1 and b.unidades_lab == [] and b.elementos == []
    referencia = dominio.BorradorCarga()
    referencia.leer(U1)
    assert referencia.leer(U1) == b.leer(U1)


def test_solo_laboratorio_rechaza_lo_demas():
    b = _borrador()
    b.solo_laboratorio = True
    assert b.leer("A1")[1] == "laboratorio.aviso_solo_laboratorio"
    assert b.leer(U1)[0] == dominio.AVISO_OK


@pytest.mark.parametrize("respuesta,estado", [
    ({"resultado": "ok", "advertencias": []}, "verificada"),
    ({"resultado": "ok", "advertencias": ["sin_llenado", "x"]}, "advertencia"),
    ({"resultado": "desconocida"}, "rechazo"),
    ({"resultado": "baja"}, "rechazo"),
    ({"resultado": "en_otro_ciclo"}, "rechazo"),
    ({"resultado": "formato_invalido", "motivo": "control"}, "rechazo"),
    ({"resultado": "sin_conexion"}, "sin_verificar"),
    (None, "sin_verificar"),
])
def test_estados_de_la_verificacion(respuesta, estado):
    b = _borrador()
    b.leer(U1)
    assert b.aplicar_verificacion(U1, respuesta) is True
    fila = b.filas()[0]
    assert fila["estadoLab"] == estado and fila["textoLab"]
    assert b.unidades_para_inicio() == [U1]          # el rechazo no bloquea (decisión 3)


def test_quitar_y_verificacion_tardia():
    b = _borrador()
    b.leer(U1); b.leer(U2)
    b.quitar_unidad(U1)
    assert b.aplicar_verificacion(U1, {"resultado": "ok"}) is False
    assert b.unidades_para_inicio() == [U2]
    b.vaciar()
    assert b.vacio()


def test_resumen_del_boton():
    t = lambda c, **p: f"{c}:{p}"
    b = _borrador()
    b.leer(U1)
    assert b.vacio() is False and b.vacio_rcb() is True
    assert dominio.resumen_boton(b, t).startswith("laboratorio.resumen:")
    b.leer("L1"); b.leer("A1")
    assert "laboratorio.resumen_corto" in dominio.resumen_boton(b, t)


# ── puente e inicio ─────────────────────────────────────────────────────

@pytest.fixture
def qt():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QCoreApplication
    return QCoreApplication.instance() or QCoreApplication(sys.argv)


class _Backend:
    def __init__(self, estado=None):
        self.estado = estado if estado is not None else {
            "habilitado": True, "prefijos": ["LV"], "conectado": True}
        self.posts = []

    def get(self, ruta, **_):
        if ruta == "/laboratorio/estado":
            return self.estado
        return {"elementos": []}

    def post(self, ruta, body=None, timeout=None):
        self.posts.append((ruta, body, timeout))
        if body["identificador"] == U3:
            raise ConnectionError("backend sin respuesta")
        return {"identificador": body["identificador"],
                "resultado": {U1: "ok", U2: "baja"}[body["identificador"]],
                "advertencias": ["vencida"] if body["identificador"] == U1 else []}


def _ui(obligatorio):
    ui = MagicMock()
    ui.get_cycle.return_value = {"parameters": {"globals": {
        "registro_carga_obligatorio": {"value": obligatorio, "type": "bool"}}}}
    return ui


def _registro(backend, obligatorio=False):
    from autoclave.ui_qml.bridge.registro_carga_qml import RegistroCarga
    r = RegistroCarga(backend, _ui(obligatorio), ejecutar=lambda t: t(), t=lambda c, **p: c)
    r.revisarRequerida()
    return r


def test_puente_verifica_en_segundo_plano(qt):
    backend = _Backend()
    r = _registro(backend)
    assert r.laboratorioHabilitado and r.laboratorioConexion == "conectado"
    assert r.soloLaboratorio is True                  # programa con RCB en No
    for u in (U1, U2, U3):
        r.leer(u)
    estados = {f["codigo"]: f["estadoLab"] for f in r.filas}
    assert estados == {U1: "advertencia", U2: "rechazo", U3: "sin_verificar"}
    rutas = {p[0] for p in backend.posts}
    assert rutas == {"/laboratorio/verificar"}
    borradores = {p[1]["borrador_id"] for p in backend.posts}
    assert len(borradores) == 1 and all(p[2] > 10 for p in backend.posts)
    r.leer(U1)
    assert r.avisoTipo == "error" and len(backend.posts) == 3       # repetida: sin red
    assert r.laboratorio_para_inicio() == {"borrador_id": borradores.pop(),
                                           "unidades": [U1, U2, U3]}
    assert r.para_inicio() is None                     # RCB en No: sin carga
    r.quitarUnidad(U2)
    assert r.laboratorio_para_inicio()["unidades"] == [U1, U3]
    r.limpiar()
    assert r.laboratorio_para_inicio() is None and r.vacio


def test_puente_sin_laboratorio_no_cambia_nada(qt):
    backend = _Backend(estado={"habilitado": False, "prefijos": [], "conectado": None})
    r = _registro(backend, obligatorio=True)
    assert r.laboratorioHabilitado is False and r.soloLaboratorio is False
    r.leer(U1)
    assert r.lote == U1 and r.laboratorio_para_inicio() is None and backend.posts == []


def test_inicio_envia_las_unidades_y_la_carga(qt):
    from autoclave.ui_qml.bridge.comandos_ciclo import ComandoIniciarCiclo

    class _Puente:
        connected = True
        listoParaCiclo = True
        modoPrueba = False

    r = _registro(_Backend(), obligatorio=True)
    r.leer("L1"); r.leer("A1"); r.leer(U1)
    ui = MagicMock()
    ui.start_cycle.return_value = True
    ComandoIniciarCiclo(_Puente(), ui, ejecutar=lambda t: t(), registro_carga=r).iniciar()
    kwargs = ui.start_cycle.call_args.kwargs
    assert kwargs["carga"] == {"lote": "L1", "elementos": [
        {"codigo": "A1", "cantidad": 1, "manual": False}]}
    assert kwargs["laboratorio"]["unidades"] == [U1]
    assert r.vacio


def test_cliente_pone_las_unidades_en_el_cuerpo():
    from autoclave.cliente.ui_service_backend import UIServiceBackend
    ui = UIServiceBackend.__new__(UIServiceBackend)
    ui.backend = MagicMock()
    assert ui.start_cycle(laboratorio={"borrador_id": "b", "unidades": [U1]}) is True
    assert ui.backend.post.call_args.kwargs["body"] == {
        "laboratorio": {"borrador_id": "b", "unidades": [U1]}}


# ── QML ─────────────────────────────────────────────────────────────────

_GUION = r"""
import json, sys
sys.path.insert(0, "src")
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtTest import QTest
import PySide6.QtQuick  # noqa: la ventana llega como QQuickWindow (grabWindow)
import autoclave.ui_qml.bridge.i18n_qml  # noqa
import autoclave.ui_qml.controllers  # noqa
from autoclave.ui_qml.bridge.registro_carga_qml import RegistroCarga
qml_dir, oscuro, captura = sys.argv[1], sys.argv[2] == "1", sys.argv[3]
app = QGuiApplication([])
e = QQmlEngine(); e.addImportPath(qml_dir)
avisos = []
e.warnings.connect(lambda ws: avisos.extend(w.toString() for w in ws))
class _Ui:
    def get_cycle(self):
        return {"parameters": {"globals": {"registro_carga_obligatorio": {"value": True, "type": "bool"}}}}
class _Backend:
    def get(self, ruta, **_):
        if ruta == "/laboratorio/estado":
            return {"habilitado": True, "prefijos": ["LV"], "conectado": False}
        return {"elementos": [{"codigo": "A1", "nombre": "Pinza Kelly", "activo": True}]}
    def post(self, ruta, body=None, timeout=None):
        i = body["identificador"]
        if i == "LV-00000034":
            raise ConnectionError("x")
        return {"identificador": i, "resultado": {"LV-00000018": "ok", "LV-00000026": "en_otro_ciclo"}[i],
                "advertencias": ["sin_llenado"] if i == "LV-00000018" else []}
registro = RegistroCarga(_Backend(), _Ui(), ejecutar=lambda t: t())
registro.revisarRequerida()
e.rootContext().setContextProperty("registroPy", registro)
c = QQmlComponent(e)
c.setData(b'''import QtQuick
import QtQuick.Window
import Tema
import "Componentes"
Window {
    width: 1196; height: 1917; visible: true
    color: Colores.fondoPanel
    Component.onCompleted: Colores.oscuro = %s
    VentanaCarga { id: v; objectName: "v"; anchors.fill: parent; registro: registroPy; escala: 1196 / 1200 }
}''' % (b"true" if oscuro else b"false"), QUrl.fromLocalFile(qml_dir + "/prueba_lab_ventana.qml"))
win = c.create()
assert win is not None, c.errorString()
v = win.findChild(QObject, "v")
v.metaObject().invokeMethod(v, "abrir")
QTest.qWait(400)
for texto in ("LT-1", "A1", "LV-00000018", "LV-00000026", "LV-00000034", "LV-00000017"):
    registro.leer(texto)
QTest.qWait(200)
r = {"avisos": avisos}
lista = v.findChild(QObject, "listaCarga")
r["filas_qml"] = int(lista.property("count"))
r["estados"] = {f["codigo"]: f["estadoLab"] for f in registro.property("filas")}
r["conexion"] = v.findChild(QObject, "textoConexionLaboratorio").property("text")
r["aviso"] = registro.property("aviso")
if captura:
    win.grabWindow().save(captura)
print(json.dumps(r, ensure_ascii=True))
"""


@pytest.fixture(scope="module", params=["0", "1"], ids=["claro", "oscuro"])
def qml(request, tmp_path_factory):
    captura = ""
    if os.environ.get("LAB_CAPTURAS"):
        captura = str(Path(os.environ["LAB_CAPTURAS"]) / f"ventana_carga_lab_{request.param}.png")
    p = subprocess.run([sys.executable, "-c", _GUION, str(RAIZ_QML), request.param, captura],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       cwd=RAIZ, timeout=120, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_qml_filas_de_laboratorio(qml):
    assert qml["filas_qml"] == 4                      # A1 + 3 unidades (la de Luhn malo no entra)
    assert qml["estados"] == {"A1": "", U1: "advertencia", U2: "rechazo", U3: "sin_verificar"}
    assert "LV-00000017" in qml["aviso"]
    assert qml["conexion"]


def test_qml_sin_avisos(qml):
    malos = [a for a in qml["avisos"] if "ReferenceError" in a or "TypeError" in a
             or "VentanaCarga" in a or "Binding loop" in a]
    assert malos == []
