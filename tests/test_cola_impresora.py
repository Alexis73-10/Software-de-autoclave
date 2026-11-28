"""Ajuste 27-nov: cambio de modelo de impresora (SUPERRISC S31 en USB006 con la
cola en USB005, «sin conexión» y ~148 trabajos atascados)."""

from datetime import datetime, timedelta, timezone

import pytest

from autoclave.devices.printer import cola_impresora as c
from autoclave.devices.printer import win32_printer as wp


class _Win32:
    JOB_CONTROL_DELETE = 5

    def __init__(self, puerto="USB005", atributos=0x640, existe=True, permiso=True,
                 trabajos=()):
        self.info = {"pPortName": puerto, "Attributes": atributos, "Status": 0}
        self.existe, self.permiso = existe, permiso
        self.trabajos = list(trabajos)
        self.borrados = []
        self.puestos = []

    def OpenPrinter(self, nombre, acceso=None):
        if not self.existe:
            raise OSError("no existe")
        if acceso is not None and not self.permiso:
            raise OSError(5, "Acceso denegado")
        return "h"

    def ClosePrinter(self, h):
        pass

    def GetPrinter(self, h, nivel):
        return dict(self.info)

    def SetPrinter(self, h, nivel, info, cmd):
        self.puestos.append(info)
        self.info.update({"pPortName": info["pPortName"], "Attributes": info["Attributes"]})

    def EnumJobs(self, h, a, b, nivel):
        return list(self.trabajos)

    def SetJob(self, h, job, nivel, info, cmd):
        self.borrados.append(job)


def _puertos(*presentes, ausentes=("USB005",)):
    lista = [{"puerto": p, "descripcion": "", "presente": True} for p in presentes]
    lista += [{"puerto": p, "descripcion": "", "presente": False} for p in ausentes]
    return lambda: lista


def test_reasocia_a_la_unica_impresora_conectada_y_quita_sin_conexion():
    w = _Win32()
    assert c.reasociar("Impresora_Termica", w, _puertos("USB006")) == c.REASOCIADA
    assert w.info["pPortName"] == "USB006"
    assert not w.info["Attributes"] & 0x400
    assert w.puestos[0]["pSecurityDescriptor"] is None      # no toca permisos


def test_mismo_puerto_conectado_sin_cambio():
    w = _Win32(puerto="USB006", atributos=0x240)
    assert c.reasociar("Impresora_Termica", w, _puertos("USB006")) == c.SIN_CAMBIO
    assert w.puestos == []


def test_mismo_puerto_pero_marcada_sin_conexion_se_limpia():
    w = _Win32(puerto="USB006", atributos=0x640)
    assert c.reasociar("Impresora_Termica", w, _puertos("USB006")) == c.REASOCIADA
    assert w.info["pPortName"] == "USB006" and not w.info["Attributes"] & 0x400


def test_con_dos_impresoras_no_adivina():
    w = _Win32()
    assert c.reasociar("Impresora_Termica", w, _puertos("USB006", "USB007")) == c.VARIAS
    assert w.puestos == []


def test_sin_impresora_conectada():
    w = _Win32()
    assert c.reasociar("Impresora_Termica", w, _puertos()) == c.SIN_IMPRESORA


def test_sin_cola():
    assert c.reasociar("Impresora_Termica", _Win32(existe=False), _puertos("USB006")) == c.SIN_COLA


def test_sin_permiso_no_cambia_nada():
    w = _Win32(permiso=False)
    assert c.reasociar("Impresora_Termica", w, _puertos("USB006")) == c.SIN_PERMISO
    assert w.info["pPortName"] == "USB005"


def test_purga_solo_los_trabajos_viejos():
    ahora = datetime(2026, 11, 27, 20, 0, tzinfo=timezone.utc)
    trabajos = [{"JobId": 1, "Submitted": (ahora - timedelta(days=30)).replace(tzinfo=None)},
                {"JobId": 2, "Submitted": (ahora - timedelta(minutes=5)).replace(tzinfo=None)}]
    w = _Win32(trabajos=trabajos)
    assert c.purgar_viejos("Impresora_Termica", win32print=w, ahora=ahora.timestamp()) == 1
    assert w.borrados == [1]


def test_puertos_usb_una_presente_basta():
    filas = [(6, "S31", "USB\\A"), (6, "S31", "USB\\B"), (5, "VIEJA", "USB\\C")]
    presentes = {"USB\\B"}
    lista = c.puertos_usb(leer=lambda: filas, presente=lambda i: i in presentes)
    assert lista == [{"puerto": "USB005", "descripcion": "VIEJA", "presente": False},
                     {"puerto": "USB006", "descripcion": "S31", "presente": True}]


# ── integración con win32_printer ──────────────────────────────────────────

@pytest.fixture
def autocorreccion(monkeypatch):
    wp.activar_autocorreccion(True)
    yield
    wp.activar_autocorreccion(False)


def test_estado_desconectada_se_autocorrige(monkeypatch, autocorreccion):
    import sys
    w = _Win32()
    monkeypatch.setitem(sys.modules, "win32print", w)
    monkeypatch.setattr(c, "puertos_usb", _puertos("USB006"))
    assert wp.estado_impresora("Impresora_Termica") == "lista"
    assert w.info["pPortName"] == "USB006"


def test_autocorreccion_limitada_en_el_tiempo(monkeypatch, autocorreccion):
    import sys
    w = _Win32()
    monkeypatch.setitem(sys.modules, "win32print", w)
    llamadas = []
    monkeypatch.setattr(c, "reasociar", lambda n: llamadas.append(n) or c.SIN_IMPRESORA)
    for _ in range(5):
        assert wp.estado_impresora("Impresora_Termica") == "desconectada"
    assert len(llamadas) == 1


def test_no_envia_a_una_cola_sin_conexion(monkeypatch, autocorreccion):
    import sys
    w = _Win32()
    enviados = []
    w.StartDocPrinter = lambda *a: enviados.append(a)
    monkeypatch.setitem(sys.modules, "win32print", w)
    monkeypatch.setattr(c, "reasociar", lambda n: c.SIN_IMPRESORA)
    assert wp.print_raw("x", "Impresora_Termica") is False
    assert enviados == []


def test_sin_autocorreccion_como_antes(monkeypatch):
    import sys
    w = _Win32()
    monkeypatch.setitem(sys.modules, "win32print", w)
    monkeypatch.setattr(c, "reasociar", lambda n: pytest.fail("no debe reasociar"))
    assert wp.estado_impresora("Impresora_Termica") == "desconectada"
