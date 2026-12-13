# tests/conftest.py
#
# Recolección de basura en el hilo principal tras las pruebas que usan Qt.
#
# Las pruebas de UI dejan objetos Qt (QObject con QTimer, vistas, puentes) en
# ciclos de referencias de Python. Si se acumulan, el recolector se dispara en
# el hilo que esté reservando memoria en ese momento: por ejemplo, el hilo de
# AnyIO del TestClient de una prueba del backend. Destruir ahí un objeto Qt de
# otro hilo aborta el proceso ("Fatal Python error: Aborted"), de forma
# intermitente y en una prueba que no tiene nada que ver. Recolectar aquí, en
# el hilo principal y fuera de cualquier despacho de eventos, lo evita.
#
# Solo tras las pruebas de módulos que importan PySide6: recolectar tras cada
# una de las ~2100 pruebas triplicaba la duración de la suite.

import gc
import os
import sys
from functools import lru_cache
from pathlib import Path

import pytest

# FOF: en Windows la plataforma offscreen de Qt busca las fuentes en
# QT_QPA_FONTDIR (FreeType), no en la base de Windows. Fijarlo aquí llega a las
# pruebas en proceso y a los subprocesos (copian os.environ); las plataformas
# reales lo ignoran. Misma regla que autoclave.ui_qml.app.preparar_fuentes_offscreen.
if sys.platform == "win32":
    os.environ.setdefault(
        "QT_QPA_FONTDIR",
        os.path.join(os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows", "Fonts"))

# Tanda 20 (T20-03): el enlace serial y la selección de enlace se retiraron;
# el único enlace es Modbus y no hay fixture de enlace autouse.


@pytest.fixture(scope="session", autouse=True)
def _calibracion_versionada_intacta():
    """Composición de módulos (P-5 a): ninguna prueba debe reescribir el YAML
    de calibración versionado (la reasignación mueve la calibración). Si
    cambió, se restaura y la sesión falla."""
    ruta = Path(__file__).resolve().parents[1] / "src" / "autoclave" / "config" / "calibration_modbus.yaml"
    antes = ruta.read_bytes() if ruta.exists() else None
    yield
    if antes is not None and ruta.read_bytes() != antes:
        ruta.write_bytes(antes)
        pytest.fail(f"Una prueba modificó {ruta.name} versionado (restaurado)")


@pytest.fixture(scope="session", autouse=True)
def _programas_versionados_intactos(tmp_path_factory):
    """Cierre beta: las pruebas que arman un BackendContext real cargan los
    programas con CycleManager() sin raíz propia, y la carga reescribe los
    cycles/user/*.json versionados al aplicar migraciones (marcas
    migrado_t28_m3 / migrado_cri, formato). Eso ya llegó dos veces a commits
    (dc692670, 4777758d) y hacía fallar test_t28_a14_m3_brecha según el orden.

    1) En esta sesión la raíz por defecto de CycleManager (BASE_DIR) apunta a
       una copia temporal de src/autoclave/cycles: el comportamiento entre
       pruebas es el mismo (una carpeta compartida), pero el repo no se toca.
    2) Si aun así cambió algún cycles/user/*.json versionado (p. ej. un
       subproceso que no hereda el parche), se restaura y la sesión falla."""
    import shutil
    from autoclave.core.managers import cycle_manager as _cm
    origen = Path(__file__).resolve().parents[1] / "src" / "autoclave"
    usuario = origen / "cycles" / "user"
    antes = {r: r.read_bytes() for r in usuario.glob("*.json")}
    copia = tmp_path_factory.mktemp("raiz_programas")
    shutil.copytree(origen / "cycles", copia / "cycles")
    mp = pytest.MonkeyPatch()
    mp.setattr(_cm, "BASE_DIR", str(copia))
    yield
    mp.undo()
    cambiados = [r.name for r, datos in antes.items()
                 if not r.exists() or r.read_bytes() != datos]
    for r, datos in antes.items():
        if r.name in cambiados:
            r.write_bytes(datos)
    if cambiados:
        pytest.fail(f"Una prueba modificó programas versionados {cambiados} (restaurados)")


@pytest.fixture
def enlace_doble():
    """Tanda 20 (F1): doble en memoria de EnlaceES (tests/helpers/enlace_doble.py),
    el doble común de las pruebas que no prueban el protocolo Modbus."""
    from tests.helpers.enlace_doble import EnlaceDoble
    return EnlaceDoble()


@lru_cache(maxsize=None)
def _usa_qt(ruta: str) -> bool:
    try:
        return "PySide6" in Path(ruta).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return True


@pytest.fixture(scope="session", autouse=True)
def _qapplication_de_la_sesion():
    """Cierre 1.0: una sola QApplication por proceso, creada antes de cualquier prueba.

    Varias pruebas de QML/controladores hacen `QCoreApplication.instance() or
    QCoreApplication(sys.argv)`. Si una de ellas corre primero en un worker, la
    instancia única del proceso queda siendo una QCoreApplication y la siguiente
    prueba de widgets (`QApplication.instance() or QApplication(...)` devuelve esa
    QCoreApplication) aborta el proceso al crear un QWidget: el worker de xdist
    cae ("node down: Not properly terminated") y la prueba en curso falla, solo
    con ciertos órdenes de reparto. QApplication es subclase de QCoreApplication,
    así que las pruebas que solo piden `.instance()` siguen funcionando."""
    try:
        from PySide6.QtWidgets import QApplication
    except Exception:
        yield None
        return
    import sys
    app = QApplication.instance() or QApplication(sys.argv)
    yield app


@pytest.fixture(autouse=True)
def _recolectar_en_hilo_principal(request):
    yield
    if _usa_qt(str(request.node.fspath)):
        gc.collect()


@pytest.fixture(autouse=True)
def _sin_dialogo_de_login_modal(monkeypatch):
    """P3 (tanda 5): un 401 en una vista PySide abre un diálogo modal de login;
    en las pruebas se cancela (None) para no bloquear la suite. Las pruebas
    que necesitan otro comportamiento lo vuelven a parchear."""
    try:
        from autoclave.ui_pyside.services import renovacion_sesion
    except Exception:
        return
    monkeypatch.setattr(renovacion_sesion, "pedir_credenciales_dialogo", lambda padre: None)


@pytest.fixture(autouse=True)
def _sin_captura_de_la_vista(request, monkeypatch):
    """RAC-01: el PDF del correo lanza un subproceso QML para capturar la vista
    del ciclo (~1 s por ciclo). Las pruebas no lo lanzan salvo las marcadas
    `captura_real`; sin captura el PDF sale como antes, sin esa página."""
    if request.node.get_closest_marker("captura_real"):
        return
    try:
        from autoclave.ui_qml.exportacion import captura_detalle
    except Exception:
        return
    monkeypatch.setattr(captura_detalle, "capturar", lambda *a, **k: False)


@pytest.fixture(autouse=True)
def _sin_habilitadas_de_otra_prueba():
    """SPU-01: las funciones habilitadas son estado del módulo asignacion_io
    (las fija el arranque del backend); no deben filtrarse a otras pruebas."""
    yield
    try:
        from autoclave.core.runtime import asignacion_io
    except Exception:
        return
    asignacion_io.fijar_habilitadas(None)


@pytest.fixture(autouse=True)
def _ticket_sin_proveedor_global():
    """I3 (tanda 5): el arranque real del backend registra un proveedor global
    de idioma/unidades para el ticket; no debe filtrarse a otras pruebas."""
    yield
    try:
        from autoclave.services.domain.logging import ticket_formatter
    except Exception:
        return
    ticket_formatter.fijar_proveedor(None)


# LIC-01 (licencia L0): secretos de activación de PRUEBA, fijos. Las pruebas
# nunca leen el archivo de secretos real: ESPECIFIKA_SECRETOS apunta a una ruta
# inexistente. Las que necesitan otro caso (sin secretos, archivo propio)
# llaman a activation.configurar_secretos() o cambian la variable.
SECRETO_PRUEBA_INSTALACION = bytes(range(32))
SECRETO_PRUEBA_FABRICA = bytes(range(32, 64))
_RUTA_SECRETOS_INEXISTENTE = str(Path(__file__).parent / "_sin_archivo_de_secretos" / "activacion.json")


@pytest.fixture(autouse=True)
def _secretos_de_prueba(monkeypatch):
    from autoclave.installation import activation
    monkeypatch.setenv("ESPECIFIKA_SECRETOS", _RUTA_SECRETOS_INEXISTENTE)
    activation.configurar_secretos(SECRETO_PRUEBA_INSTALACION, SECRETO_PRUEBA_FABRICA)
    yield
    activation.configurar_secretos()
