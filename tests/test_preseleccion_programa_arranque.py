# 2-dic (prueba en el equipo): Bowie & Dick salía preseleccionado en cada
# arranque aunque no estaba en el listado de Preciclo ni en Opciones ›
# Programas, y una vez cambiado no se podía volver a elegir. El arranque
# preseleccionaba cycles["bowe_dick"] sin mirar si era seleccionable (copia
# de fábrica sin copia de usuario, o sin número por un número repetido).
# Regla: el arranque solo preselecciona un programa que el operador puede
# elegir en /programas/seleccionables (misma función: es_seleccionable).

from types import SimpleNamespace as N

import pytest

from autoclave.core.managers.cycle_manager import CycleManager, es_seleccionable


def _prog(id_, numero, source="user", habilitado=True, danado=None, tipo="solido"):
    return N(id=id_, number=numero, source=source, habilitado=habilitado,
             danado=danado or [],
             get_param=lambda s, n, default=None, _t=tipo: _t if n == "tipo_carga" else default)


@pytest.mark.parametrize("prog, esperado", [
    (_prog("bowe_dick", 1), True),
    (_prog("bowe_dick", 1, source="factory"), False),   # sin copia de usuario
    (_prog("bowe_dick", None), False),                  # número repetido o cedido
    (_prog("bowe_dick", 1, habilitado=False), False),
    (_prog("bowe_dick", 1, danado=["x"]), False),
])
def test_es_seleccionable(prog, esperado):
    assert es_seleccionable(prog) is esperado


def test_liquidos_sin_capacidad_no_es_seleccionable():
    liquido = _prog("liquidos", 4, tipo="liquido")
    assert es_seleccionable(liquido, N(has_liquids=False)) is False
    assert es_seleccionable(liquido, N(has_liquids=True)) is True
    assert es_seleccionable(liquido, None) is True


def test_primer_programa_disponible_solo_seleccionables():
    m = CycleManager.__new__(CycleManager)
    m.cycles = {
        "fab": _prog("fab", 1, source="factory"),
        "sin": _prog("sin", None),
        "liq": _prog("liq", 2, tipo="liquido"),
        "ok": _prog("ok", 3),
    }
    assert m.primer_programa_disponible(N(has_liquids=False)).id == "ok"
    assert m.primer_programa_disponible(N(has_liquids=True)).id == "liq"


@pytest.mark.parametrize("bowie", [
    _prog("bowe_dick", 1, source="factory"),
    _prog("bowe_dick", None),
])
def test_arranque_no_preselecciona_bowie_no_seleccionable(monkeypatch, bowie):
    from tests.test_secuencia_arranque import _Ciclos, _configuracion

    class _ConBowieOculto(_Ciclos):
        def __init__(self):
            super().__init__(con_defecto=False)
            self.cycles = {"bowe_dick": bowie, "instrumental_134": _prog("instrumental_134", 2)}
            self.selected_cycle = None

        def set_default_cycle(self, cycle_id):
            self.selected_cycle = self.cycles[cycle_id]

        primer_programa_disponible = CycleManager.primer_programa_disponible

    ciclos = _ConBowieOculto()
    ctx = _configuracion(monkeypatch, ciclos=ciclos)
    monkeypatch.setattr(ctx, "cargar_asignacion_io", lambda: None, raising=False)
    assert ctx.cargar_configuracion() is None
    assert ciclos.selected_cycle.id == "instrumental_134"


def test_arranque_preselecciona_bowie_seleccionable(monkeypatch):
    from tests.test_secuencia_arranque import _Ciclos, _configuracion

    class _ConBowie(_Ciclos):
        def __init__(self):
            super().__init__(con_defecto=False)
            self.cycles = {"bowe_dick": _prog("bowe_dick", 1),
                           "instrumental_134": _prog("instrumental_134", 2)}
            self.selected_cycle = None

        def set_default_cycle(self, cycle_id):
            self.selected_cycle = self.cycles[cycle_id]

        primer_programa_disponible = CycleManager.primer_programa_disponible

    ciclos = _ConBowie()
    ctx = _configuracion(monkeypatch, ciclos=ciclos)
    monkeypatch.setattr(ctx, "cargar_asignacion_io", lambda: None, raising=False)
    assert ctx.cargar_configuracion() is None
    assert ciclos.selected_cycle.id == "bowe_dick"
