# tests/test_sui_sonda_qml.py
#
# Sonda de interacción con la UI (SUI, 25-nov): instantánea, toque, arrastre,
# dos dedos, prohibidos, token y TCP sobre una ventana QML mínima offscreen,
# y el buzón de archivos (SUI-06): la misma petición por el buzón da la misma
# respuesta que por TCP y un token inválido se rechaza.
#
# Corre en un subproceso (una QGuiApplication propia, como
# test_zom_grafica_zoom_qml.py) y devuelve un JSON con lo observado.

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

RAIZ = Path(__file__).resolve().parents[1]

QML = r'''
import QtQuick
Window {
    width: 600; height: 400; visible: true
    property int n: 0
    property int apagados: 0
    property int tapados: 0
    property int maxDedos: 0
    property real arrastreX: 0
    Rectangle { objectName: "boton"; x: 10; y: 10; width: 120; height: 50
        Accessible.role: Accessible.Button; Accessible.name: "Sumar"
        Text { anchors.centerIn: parent; text: "Sumar " + n }
        MouseArea { anchors.fill: parent; onClicked: n++ } }
    Rectangle { objectName: "botonApagarEquipo"; x: 150; y: 10; width: 120; height: 50
        MouseArea { anchors.fill: parent; onClicked: apagados++ } }
    Rectangle { objectName: "botonImprimirTicket"; x: 290; y: 10; width: 120; height: 50
        MouseArea { anchors.fill: parent; onClicked: apagados++ } }
    Rectangle { objectName: "tapado"; x: 10; y: 80; width: 120; height: 50
        MouseArea { objectName: "areaTapado"; anchors.fill: parent; onClicked: tapados++ } }
    MouseArea { objectName: "cubierta"; x: 0; y: 70; width: 200; height: 70; z: 5 }
    Rectangle { objectName: "carril"; x: 10; y: 160; width: 400; height: 40
        Rectangle { objectName: "manija"; width: 40; height: 40
            DragHandler { yAxis.enabled: false; onActiveChanged: if (!active) arrastreX = parent.x } } }
    MultiPointTouchArea { objectName: "pinza"; x: 300; y: 220; width: 280; height: 160
        mouseEnabled: false; minimumTouchPoints: 1; maximumTouchPoints: 2
        touchPoints: [ TouchPoint { id: d1 }, TouchPoint { id: d2 } ]
        onTouchUpdated: function(pts) { maxDedos = Math.max(maxDedos, pts.length) } }
    Rectangle { objectName: "alternar"; x: 10; y: 220; width: 120; height: 50
        MouseArea { anchors.fill: parent; onClicked: cargador.active = !cargador.active } }
    // MouseArea apagada a pantalla completa (como detectorToques de Ciclo en
    // curso): MouseArea.enabled no es Item.enabled; no recibe el toque
    MouseArea { objectName: "apagada"; anchors.fill: parent; z: 50; enabled: false }
    Loader { id: cargador; x: 10; y: 300
        sourceComponent: Rectangle { objectName: "efimero"; width: 100; height: 40
            MouseArea { anchors.fill: parent } } }
}
'''

SCRIPT = textwrap.dedent(r'''
    import json, os, socket, sys, threading
    from pathlib import Path
    raiz = Path(sys.argv[1]); tmp = Path(sys.argv[2])
    sys.path[:0] = [str(raiz), str(raiz / "src")]
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickWindow
    from PySide6.QtTest import QTest
    from tools.sonda_ui.sonda import Sonda
    from tools.sonda_ui import despachador, sesion as ses
    app = QGuiApplication([])
    e = QQmlApplicationEngine()
    e.loadData(Path(sys.argv[3]).read_text(encoding="utf-8").encode("utf-8"))
    w = [x for x in QGuiApplication.topLevelWindows() if isinstance(x, QQuickWindow)][0]
    QTest.qWait(200)
    s = Sonda(1, w, "tok", 0, bitacora=tmp / "p1.jsonl", capturas=tmp / "cap",
              capturas_buzon=tmp / "buzon" / "capturas")
    out = {}
    def at(op, token="tok", **a):
        return s.atender({"id": op, "token": token, "op": op, "args": a})
    snap = at("instantanea")["r"]
    out["snap"] = snap
    boton = [n for n in snap["nodos"] if n.get("ctx") == "boton"][0]
    out["tocar"] = at("tocar", ref=boton["ref"])
    out["n_tras_tocar"] = w.property("n")
    out["apagar"] = at("tocar", objectName="botonApagarEquipo")
    out["imprimir_en"] = at("tocar_en", x=350, y=35)
    out["apagados"] = w.property("apagados")
    out["tapado"] = at("tocar", objectName="areaTapado")
    out["tapados"] = w.property("tapados")
    out["arrastrar"] = at("arrastrar", objectName="manija", dx=200)
    out["arrastreX"] = w.property("arrastreX")
    out["dos_dedos"] = at("dos_dedos", objectName="pinza", sep0=60, sep1=200, eje="x")
    out["maxDedos"] = w.property("maxDedos")
    # un dedo que termina sobre botonApagarEquipo (150..270, 10..60)
    out["dos_dedos_prohibido"] = at("dos_dedos", objectName="pinza", sep0=60, sep1=60, eje="x",
                                    dx=-230, dy=-265)
    out["dos_dedos_fuera"] = at("dos_dedos", objectName="pinza", sep0=60, sep1=2000, eje="x")
    out["apagados_tras_pinza"] = w.property("apagados")
    out["teclear"] = at("teclear", texto="abc")
    out["token_malo"] = at("ping", token="otro")
    out["desconocida"] = at("fijar", objectName="boton")
    out["leer"] = at("leer", objectName="boton", propiedad="Accessible.name")
    efimero = at("buscar", objectName="efimero")["r"][0]["ref"]
    at("tocar", objectName="alternar")
    out["vencida"] = at("tocar", ref=efimero)
    out["esperar_si"] = at("esperar", objectName="boton", tope=1)
    out["esperar_no"] = at("esperar", objectName="efimero", tope=0.5)
    out["captura"] = at("captura")
    out["cobertura"] = at("cobertura")
    # TCP: un cliente en otro hilo mientras la GUI atiende
    res = {}
    def cliente():
        c = socket.create_connection(("127.0.0.1", s.puerto))
        f = c.makefile("rwb")
        for pet in ({"id": 1, "token": "tok", "op": "tocar", "args": {"objectName": "boton"}},
                    {"id": 2, "token": "malo", "op": "tocar", "args": {"objectName": "boton"}},
                    {"id": 3, "token": "tok", "op": "ping"}):
            f.write((json.dumps(pet) + "\n").encode()); f.flush()
            res[pet["id"]] = json.loads(f.readline())
        c.close()
    t = threading.Thread(target=cliente); t.start()
    while t.is_alive():
        QTest.qWait(30)
    out["tcp"] = res
    out["n_tras_tcp"] = w.property("n")
    # buzón (SUI-06): mismo despachador que la CLI; una sesión falsa en un
    # worktree de prueba apunta a esta sonda
    wt = tmp / "wt"
    (wt / "src" / "autoclave" / "config").mkdir(parents=True)
    (wt / ".git").write_text("gitdir: X:/no/.git/worktrees/w", encoding="utf-8")
    (wt / "src" / "autoclave" / "config" / "modbus_link.json").write_text('{"ip": "127.0.0.1"}', encoding="utf-8")
    (wt / "_sonda_ui").mkdir()
    (wt / "_sonda_ui" / "sesion.json").write_text(json.dumps(
        {"token": "tok", "puertos": {"1": s.puerto}, "estado": "lista"}), encoding="utf-8")
    buzon = tmp / "buzon"
    (buzon / "peticiones").mkdir(parents=True)
    pet = {"token": "tok", "op": "instantanea", "args": {"puerta": 1}}
    (buzon / "peticiones" / "a1.json").write_text(json.dumps(pet), encoding="utf-8")
    (buzon / "peticiones" / "a2.json").write_text(json.dumps({**pet, "token": "malo"}), encoding="utf-8")
    (buzon / "peticiones" / "a3.json").write_text(json.dumps(
        {"token": "tok", "op": "captura", "args": {"puerta": 1}}), encoding="utf-8")
    hecho = {}
    def correr():
        hecho["tcp"] = despachador.despachar(dict(pet, id="a1"), raiz=wt, origen="cli")
        hecho["n"] = ses._atender_buzon(wt, carpeta=buzon)
    t = threading.Thread(target=correr); t.start()
    while t.is_alive():
        QTest.qWait(30)
    out["buzon_n"] = hecho["n"]
    out["buzon_tcp"] = hecho["tcp"]
    out["buzon"] = {f.stem: json.loads(f.read_text(encoding="utf-8"))
                    for f in sorted((buzon / "respuestas").glob("*.json"))}
    out["buzon_pendientes"] = [f.name for f in (buzon / "peticiones").glob("*")]
    out["bitacora"] = [json.loads(l) for l in (tmp / "p1.jsonl").read_text(encoding="utf-8").splitlines()]
    s.detener()
    print("RESULTADO " + json.dumps(out, ensure_ascii=False, default=str))
''')


@pytest.fixture(scope="module")
def r(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("sui")
    qml = tmp / "ventana.qml"
    qml.write_text(QML, encoding="utf-8")
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONIOENCODING": "utf-8"}
    env.pop("AUTOCLAVE_BACKEND_URL", None)
    p = subprocess.run([sys.executable, "-c", SCRIPT, str(RAIZ), str(tmp), str(qml)],
                       capture_output=True, text=True, encoding="utf-8", env=env, timeout=180)
    lineas = [x for x in p.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, p.stdout[-2000:] + p.stderr[-3000:]
    return json.loads(lineas[-1][len("RESULTADO "):])


def test_instantanea_solo_interactivos_con_rol_y_nombre(r):
    nodos = r["snap"]["nodos"]
    assert all(n.get("i") == 1 for n in nodos)
    assert all(n["ref"].startswith("p1e") for n in nodos)
    boton = [n for n in nodos if n.get("ctx") == "boton"][0]
    assert boton["rol"] == "Button" and boton["nom"] == "Sumar" and boton["tx"] == "Sumar 0"
    assert boton["r"] == [10, 10, 120, 50]
    assert "desv" not in boton
    assert not any(n.get("on") == "apagada" for n in nodos)
    # la manija con DragHandler y la zona multitáctil también son interactivas
    assert any(n.get("on") == "manija" for n in nodos)
    assert any(n.get("on") == "pinza" for n in nodos)
    # lo tapado por la cubierta se informa como desviado
    tapado = [n for n in nodos if n.get("on") == "areaTapado"][0]
    assert tapado["desv"] == "MouseArea:cubierta"


def test_tocar(r):
    assert r["tocar"]["ok"] and r["n_tras_tocar"] == 1


def test_l3_prohibidos_no_se_accionan(r):
    assert r["apagar"] == {"id": "tocar", "ok": False, "error": "prohibido",
                           "detalle": "no accionado por seguridad: botonApagarEquipo"}
    assert r["imprimir_en"]["error"] == "prohibido"
    assert r["apagados"] == 0


def test_toque_desviado(r):
    assert r["tapado"]["ok"] and "toque_desviado" in r["tapado"]["r"]["aviso"]
    assert r["tapados"] == 0


def test_arrastre_y_dos_dedos(r):
    assert r["arrastrar"]["ok"] and r["arrastreX"] > 150
    assert r["dos_dedos"]["ok"] and r["maxDedos"] == 2


def test_teclear_sin_teclado(r):
    assert r["teclear"]["error"] == "sin_teclado"


def test_dos_dedos_revisa_los_cuatro_puntos(r):
    assert r["dos_dedos_prohibido"]["error"] == "prohibido"
    assert r["dos_dedos_fuera"]["error"] == "fuera_de_ventana"
    assert r["apagados_tras_pinza"] == 0


def test_teclear_no_queda_en_la_bitacora(r):
    t = [e for e in r["bitacora"] if e["op"] == "teclear"]
    assert t and all(e["args"]["texto"] == "***" for e in t)


def test_token_invalido_y_operacion_desconocida(r):
    assert r["token_malo"] == {"id": "ping", "ok": False, "error": "token_invalido"}
    assert r["desconocida"]["error"] == "operacion_desconocida"


def test_leer_solo_lectura(r):
    assert r["leer"]["r"]["valor"] == "Sumar"


def test_ref_vencida(r):
    assert r["vencida"]["error"] == "ref_vencida"


def test_esperar_y_captura(r):
    assert r["esperar_si"]["r"]["cumplida"] is True
    assert r["esperar_no"]["r"]["cumplida"] is False      # el efímero ya no está
    assert Path(r["captura"]["r"]["archivo"]).exists()


def test_cobertura(r):
    c = r["cobertura"]["r"]
    assert c["interactivos"] >= 6 and 0 < c["cobertura"] < 1
    assert not any(f.get("ctx") == "boton" for f in c["faltan"])     # boton tiene rol y nombre
    assert any(f.get("ctx") == "botonApagarEquipo" for f in c["faltan"])


def test_tcp(r):
    assert r["tcp"]["1"]["ok"] is True
    assert r["tcp"]["2"] == {"id": 2, "ok": False, "error": "token_invalido"}
    assert r["tcp"]["3"]["r"]["puerta"] == 1
    assert r["n_tras_tcp"] == 2          # el del token malo no tocó


def test_buzon_misma_respuesta_que_tcp(r):
    assert r["buzon_n"] == 3 and r["buzon_pendientes"] == []
    a = dict(r["buzon"]["a1"])
    b = dict(r["buzon_tcp"])
    assert a.pop("id") == "a1" and b.pop("id") == "a1"
    assert a == b and a["ok"] is True


def test_buzon_token_invalido(r):
    assert r["buzon"]["a2"] == {"id": "a2", "ok": False, "error": "token_invalido"}


def test_buzon_captura_va_al_buzon(r):
    archivo = Path(r["buzon"]["a3"]["r"]["archivo"])
    assert archivo.parent.name == "capturas" and archivo.parent.parent.name == "buzon"


def test_bitacora_de_acciones(r):
    ops = [e["op"] for e in r["bitacora"]]
    assert "tocar" in ops and "dos_dedos" in ops
    assert any(e.get("error") == "token_invalido" for e in r["bitacora"])
    assert all("token" not in json.dumps(e.get("args") or {}) for e in r["bitacora"])
