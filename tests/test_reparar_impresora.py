"""Ajuste 27-nov: rol `--rol reparar-impresora` (tarea SYSTEM del paso 09)."""

from autoclave.devices.printer import cola_impresora as c
from autoclave.estacion import reparar_impresora as r


class _W:
    JOB_CONTROL_DELETE = 5

    def __init__(self, existe=True, puerto="USB005"):
        self.existe = existe
        self.info = {"pPortName": puerto, "Attributes": 0x640}

    def OpenPrinter(self, nombre, acceso=None):
        if not self.existe:
            raise OSError("no existe")
        return "h"

    def ClosePrinter(self, h):
        pass

    def GetPrinter(self, h, n):
        return dict(self.info)

    def SetPrinter(self, h, n, info, cmd):
        self.info.update(pPortName=info["pPortName"], Attributes=info["Attributes"])

    def EnumJobs(self, *a):
        return []


def _p(*presentes):
    return lambda: [{"puerto": x, "descripcion": "", "presente": True} for x in presentes]


def _correr(w, puertos, creadas=None, permiso=True, admin=True):
    creadas = [] if creadas is None else creadas
    return r.ejecutar(lambda: admin, w, puertos=puertos,
                      crear=lambda puerto: creadas.append(puerto) or True,
                      permiso=lambda: permiso)


def test_sin_admin_no_toca_nada():
    w = _W()
    assert _correr(w, _p("USB006"), admin=False) == r.SIN_ADMIN
    assert w.info["pPortName"] == "USB005"


def test_crea_la_cola_en_la_impresora_conectada():
    creadas = []
    assert _correr(_W(existe=False), _p("USB006"), creadas) == r.OK
    assert creadas == ["USB006"]


def test_sin_cola_ni_impresora_no_crea():
    creadas = []
    assert _correr(_W(existe=False), _p(), creadas) == r.SIN_IMPRESORA
    assert creadas == []


def test_sin_cola_y_varias_impresoras_no_elige():
    creadas = []
    assert _correr(_W(existe=False), _p("USB006", "USB007"), creadas) == r.VARIAS
    assert creadas == []


def test_reasocia_la_cola_existente():
    w = _W()
    assert _correr(w, _p("USB006")) == r.OK
    assert w.info["pPortName"] == "USB006" and not w.info["Attributes"] & 0x400


def test_sin_permiso_aplicado_es_error():
    assert _correr(_W(puerto="USB006"), _p("USB006"), permiso=False) == r.ERROR


def test_ace_solo_administrar_e_imprimir():
    # sin WD/WO: Usuarios no puede cambiar los permisos de la cola
    assert r.ACE_USUARIOS == "(A;;LCSWRC;;;BU)"
    assert "WD" not in r.ACE_USUARIOS and "WO" not in r.ACE_USUARIOS


def test_el_exe_acepta_el_rol():
    from autoclave import exe_unico
    assert exe_unico._parse_args(["--rol", "reparar-impresora"]).rol == "reparar-impresora"
