# tests/test_arv_ventana_inicial.py
#
# ARV-01..03 (arranque rápido, 29-dic): ventana inicial del lanzador, su relevo
# con la intro y la prioridad del proceso. Sin ventanas reales: el dibujo Win32
# se sustituye por un doble.

import logging
import subprocess
import sys
import textwrap
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from autoclave import exe_unico
from autoclave.estacion import _win32
from autoclave.estacion import ventana_inicial as vi

RAIZ = Path(__file__).resolve().parents[1]


class _Pintor:
    """Doble de _Pintor: una 'ventana' por puerta."""

    def __init__(self, puertas=(1, 2), falla_al=None):
        self.vivas = list(puertas)
        self.vistas = set()
        self.cuadros = 0
        self.destruido = threading.Event()
        self.falla_al = falla_al

    def _quizas_falla(self, paso):
        if self.falla_al == paso:
            raise OSError(paso)

    def crear(self):
        self._quizas_falla("crear")

    def abiertas(self):
        return list(self.vivas)

    def esperar(self, ms):
        time.sleep(0.002)

    def interfaz_visible(self, v):
        return v in self.vistas

    def animar(self, t):
        self._quizas_falla("animar")
        self.cuadros += 1

    def cerrar(self, v):
        self.vivas.remove(v)

    def destruir(self):
        self.vivas.clear()
        self.destruido.set()


def _abrir(pintor, **kw):
    v = vi.VentanaInicial([(1, 0), (2, 1)], crear_pintor=lambda: pintor, **kw)
    v.abrir()
    return v


def _esperar(cond, max_s=2.0):
    fin = time.monotonic() + max_s
    while not cond() and time.monotonic() < fin:
        time.sleep(0.005)
    return cond()


@pytest.mark.req("ARV-01")
def test_cada_ventana_se_cierra_solo_con_la_interfaz_de_su_puerta():
    p = _Pintor()
    _abrir(p)
    assert _esperar(lambda: p.cuadros > 2) and p.vivas == [1, 2]
    p.vistas.add(1)
    assert _esperar(lambda: p.vivas == [2])
    assert not p.destruido.is_set()
    p.vistas.add(2)
    assert p.destruido.wait(2)


@pytest.mark.req("ARV-01")
def test_tope_nunca_queda_tapando_la_interfaz(caplog):
    p = _Pintor()
    with caplog.at_level(logging.WARNING):
        _abrir(p, tope_s=0.05)
        assert p.destruido.wait(2)
    assert "no se vio" in caplog.text


@pytest.mark.req("ARV-01")
def test_cerrar_desde_el_lanzador():
    p = _Pintor()
    v = _abrir(p)
    v.cerrar()
    assert p.destruido.is_set()


@pytest.mark.req("ARV-01")
@pytest.mark.parametrize("paso", ["crear", "animar"])
def test_un_fallo_queda_en_el_log_y_se_limpia(paso, caplog):
    p = _Pintor(falla_al=paso)
    v = _abrir(p)
    assert p.destruido.wait(2)
    v.cerrar()
    assert "el arranque sigue sin ella" in caplog.text


@pytest.mark.req("ARV-01")
def test_activa_solo_en_windows_y_compilado():
    assert vi.activa({}, True, "win32") is True
    assert vi.activa({}, False, "win32") is False
    assert vi.activa({vi.VARIABLE_ENTORNO: "1"}, False, "win32") is True
    assert vi.activa({vi.VARIABLE_ENTORNO: "0"}, True, "win32") is False
    assert vi.activa({vi.VARIABLE_ENTORNO: "1"}, True, "linux") is False


@pytest.mark.req("ARV-01")
def test_reparto_de_monitores_como_qt():
    izq = SimpleNamespace(rect=(-1200, 0, 1200, 1920), primario=False)
    pri = SimpleNamespace(rect=(0, 0, 1200, 1920), primario=True)
    # Qt pone el principal primero: monitor 0 = principal
    assert vi.repartir([izq, pri], [(1, 0), (2, 1)]) == [(pri.rect, [1]), (izq.rect, [2])]
    # sin segundo monitor, las dos puertas comparten la ventana del principal
    assert vi.repartir([pri], [(1, 0), (2, 1)]) == [(pri.rect, [1, 2])]
    assert vi.repartir([], [(1, 0)]) == []


class _Api:
    def __init__(self, existe=True):
        self.existe, self.pedidos = existe, []

    def OpenEventW(self, permiso, heredar, nombre):
        self.pedidos.append(("abrir", nombre))
        return 7 if self.existe else None

    def SetEvent(self, h):
        self.pedidos.append(("fijar", h))
        return 1

    def CloseHandle(self, h):
        self.pedidos.append(("soltar", h))
        return 1


@pytest.mark.req("ARV-01")
def test_aviso_de_la_interfaz():
    a = _Api()
    assert vi.avisar_interfaz_visible(2, {vi.VARIABLE_PID: "55"}, a) is True
    assert a.pedidos == [("abrir", vi.nombre_evento(55, 2)), ("fijar", 7), ("soltar", 7)]
    assert vi.avisar_interfaz_visible(2, {vi.VARIABLE_PID: "55"}, _Api(existe=False)) is False
    sin = _Api()
    assert vi.avisar_interfaz_visible(1, {}, sin) is False and sin.pedidos == []


@pytest.mark.req("ARV-01")
def test_el_lanzador_la_cierra_siempre(monkeypatch, tmp_path):
    """También si el lanzador sale por un error."""
    cerradas = []
    monkeypatch.setattr(vi, "abrir_en_lanzador",
                        lambda *a: SimpleNamespace(cerrar=lambda: cerradas.append(1)))
    monkeypatch.setattr(exe_unico, "_log_a_archivo", lambda n: None)
    monkeypatch.setattr(exe_unico, "aplicacion_pendiente_frena", lambda log: False)
    from autoclave.ui_qml.bridge import puente_instalacion

    def falla():
        raise RuntimeError("x")
    monkeypatch.setattr(puente_instalacion, "requiere_instalacion", falla)
    with pytest.raises(RuntimeError):
        exe_unico._lanzador(exe_unico._parse_args([]))
    assert cerradas == [1]


@pytest.mark.req("ARV-01")
def test_con_actualizacion_pendiente_no_se_abre(monkeypatch):
    abiertas = []
    monkeypatch.setattr(vi, "abrir_en_lanzador", lambda *a: abiertas.append(1))
    monkeypatch.setattr(exe_unico, "_log_a_archivo", lambda n: None)
    monkeypatch.setattr(exe_unico, "aplicacion_pendiente_frena", lambda log: True)
    assert exe_unico._lanzador(exe_unico._parse_args([])) == 0
    assert abiertas == []


# ── misma composición que la intro real ────────────────────────────────────

_SCRIPT = textwrap.dedent(r"""
    import json, sys
    from PySide6.QtCore import QObject, QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtTest import QTest
    from autoclave.ui_qml import app as ui
    from autoclave.ui_qml.bridge.progreso_arranque import SimuladorProgresoArranque
    qapp = QGuiApplication([])
    sim = SimuladorProgresoArranque(sin_progreso=True)
    e = QQmlApplicationEngine(); e.addImportPath(ui.QML_DIR)
    e.setInitialProperties({"progresoArranque": sim})
    e.load(QUrl.fromLocalFile(ui.QML_DIR + "/Main.qml"))
    v = e.rootObjects()[0]
    avisos = []
    ui.avisar_al_verse(v, 1, avisos.append)
    r = {}
    for an, al in json.loads(sys.argv[1]):
        v.setGeometry(0, 0, an, al); v.show(); QTest.qWait(150)
        intro = v.findChild(QObject, "introArranque").property("item")
        r[f"{an}x{al}"] = {n: [intro.findChild(QObject, n).property(k) for k in ("x", "y", "width", "height")]
                           for n in ("logoArranque", "rielArranque")}
    QTest.qWait(3200)
    r["avisos"] = avisos
    print(json.dumps(r))
""")


@pytest.mark.req("ARV-02")
def test_geometria_igual_a_la_intro_y_un_solo_aviso():
    pytest.importorskip("PySide6")
    import os
    tamanos = [(1200, 1920), (1080, 1920), (1920, 1200), (1920, 1080), (768, 1024)]
    p = subprocess.run([sys.executable, "-X", "utf8", "-c", _SCRIPT, json.dumps(tamanos)],
                       capture_output=True, text=True, encoding="utf-8", timeout=90,
                       env={**os.environ, "QT_QPA_PLATFORM": "offscreen",
                            "PYTHONPATH": str(RAIZ / "src")})
    assert p.returncode == 0, p.stderr[-3000:]
    r = json.loads(p.stdout.strip().splitlines()[-1])
    assert r["avisos"] == [1]          # primer cuadro o respaldo, una sola vez
    for an, al in tamanos:
        g = vi.geometria(an, al)
        assert r[f"{an}x{al}"]["logoArranque"] == pytest.approx(g.logo, abs=0.5), (an, al)
        assert r[f"{an}x{al}"]["rielArranque"] == pytest.approx(g.riel, abs=0.5), (an, al)


@pytest.mark.req("ARV-01")
def test_imagenes_presentes_y_gradiente_con_los_colores_del_tema():
    assets = RAIZ / "src/autoclave/ui_qml/assets"
    for rel in ("logo/logo-especifika-blanco.png", "fondos/fondo-arranque-oscuro.png",
                "fondos/fondo-arranque.png"):
        assert (assets / rel).stat().st_size > 1000, rel
    colores = (RAIZ / "src/autoclave/ui_qml/qml/Tema/Colores.qml").read_text(encoding="utf-8")
    herramienta = (RAIZ / "tools/generar_assets_arranque.py").read_text(encoding="utf-8")
    for nombre in ("fondoCieloNucleo", "fondoAzulMedio", "fondoReposoBorde"):
        linea = next(x for x in colores.splitlines() if f"color {nombre}:" in x)
        hexa = linea.split('"')[1][1:]
        rgb = ", ".join(f"0x{hexa[i:i + 2]}" for i in (0, 2, 4))
        assert rgb in herramienta, nombre


# ── ARV-03: prioridad ──────────────────────────────────────────────────────

@pytest.mark.req("ARV-03")
@pytest.mark.parametrize("actual, queda", [(0x4000, 0x20), (0x40, 0x20), (0x20, 0x20), (0x80, 0x80)])
def test_prioridad_sube_a_normal_y_nunca_baja(monkeypatch, actual, queda):
    import psutil
    for n, v in (("BELOW_NORMAL", 0x4000), ("IDLE", 0x40), ("NORMAL", 0x20)):
        monkeypatch.setattr(psutil, f"{n}_PRIORITY_CLASS", v, raising=False)
    estado = [actual]
    p = SimpleNamespace(nice=lambda v=None: estado[0] if v is None else estado.__setitem__(0, v))
    exe_unico.asegurar_prioridad_normal(logging.getLogger("x"), p, "win32")
    assert estado == [queda]


@pytest.mark.req("ARV-03")
def test_las_dos_tareas_de_arranque_fijan_prioridad_normal():
    for rel in ("tools/estacion/03_tarea_autoclave.ps1", "tools/instalador/tarea_arranque.ps1"):
        assert "-Priority 5" in (RAIZ / rel).read_text(encoding="utf-8"), rel


def test_win32_solo_se_carga_en_windows():
    if sys.platform != "win32":
        with pytest.raises(OSError):
            _win32.api()
