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


# ── Segundo seguro (2-dic, aprobado por Cristian Cubides): /cycle/start
# rechaza un programa que no se podría elegir en Preciclo ──────────────────

def _validar_con(monkeypatch, programa, cap=None):
    from unittest.mock import MagicMock
    from autoclave.core.runtime import presion_sin_lectura
    from tests.helpers.backend_doble import cargar_servidor, modulo_backend
    cargar_servidor(MagicMock())
    ciclo = modulo_backend("rutas.ciclo")
    monkeypatch.setattr(ciclo, "context", N(control_loop=N(cycle=programa), cap=cap,
                                            profile=None))
    monkeypatch.setattr(ciclo, "_rechazo_principal_sin_lectura", lambda e: None)
    monkeypatch.setattr(presion_sin_lectura, "rechazo_inicio", lambda e: None)
    monkeypatch.setattr(ciclo.sc, "verificar_inicio", lambda *a: None)
    return ciclo._validar_inicio(N(get_flag=lambda f: True))


@pytest.mark.parametrize("programa", [
    _prog("bowe_dick", 1, source="factory"),
    _prog("bowe_dick", None),
    _prog("bowe_dick", 1, habilitado=False),
    None,
])
def test_inicio_rechaza_programa_no_seleccionable(monkeypatch, programa):
    rechazo = _validar_con(monkeypatch, programa)
    assert rechazo is not None and rechazo[0] == "programa_no_seleccionable"


def test_inicio_acepta_programa_seleccionable(monkeypatch):
    assert _validar_con(monkeypatch, _prog("bowe_dick", 1)) is None


def test_inicio_liquidos_sin_capacidad_conserva_su_codigo(monkeypatch):
    rechazo = _validar_con(monkeypatch, _prog("liquidos", 4, tipo="liquido"),
                           cap=N(has_liquids=False))
    assert rechazo[0] == "carga_liquida_no_disponible"


def test_codigo_nuevo_con_texto_en_la_pantalla():
    import json
    from pathlib import Path
    from autoclave.ui_qml import sesion_backend
    clave = sesion_backend._CLAVES_INICIO_CICLO["programa_no_seleccionable"]
    seccion, nombre = clave.split(".")
    raiz = Path(__file__).resolve().parents[1] / "src" / "autoclave" / "i18n"
    for idioma in ("es", "en"):
        textos = json.loads((raiz / f"{idioma}.json").read_text(encoding="utf-8"))
        assert textos[seccion][nombre]


# ── Con los archivos reales de programas (copia temporal de cycles/) ─────────

def _cm_real(tmp_path, preparar=None):
    import shutil
    from pathlib import Path
    ciclos = Path(__file__).resolve().parents[1] / "src" / "autoclave" / "cycles"
    raiz = tmp_path / "cycles"
    shutil.copytree(ciclos / "factory", raiz / "factory")
    (raiz / "user").mkdir(parents=True)
    for f in (ciclos / "user").glob("*.json"):
        shutil.copy2(f, raiz / "user" / f.name)
    if preparar:
        preparar(raiz / "user")
    m = CycleManager()
    m.raiz = str(tmp_path)
    m.load_all_cycles()
    return m


def _preseleccion(cm):
    bowie = cm.cycles.get("bowe_dick")
    if bowie is not None and es_seleccionable(bowie):
        return bowie
    return cm.primer_programa_disponible()


def test_real_normal_preselecciona_bowie(tmp_path):
    assert _preseleccion(_cm_real(tmp_path)).id == "bowe_dick"


def test_real_json_de_usuario_ilegible_no_preselecciona_la_copia_de_fabrica(tmp_path):
    # lo más probable en el equipo del 2-dic
    def romper(usuario):
        (usuario / "bowe_dick.json").write_text("{ no es json", encoding="utf-8")
    cm = _cm_real(tmp_path, romper)
    assert cm.cycles["bowe_dick"].source == "factory"        # queda la de fábrica
    elegido = _preseleccion(cm)
    assert elegido.id != "bowe_dick" and es_seleccionable(elegido)


def test_real_bowie_deshabilitado(tmp_path):
    import json

    def deshabilitar(usuario):
        ruta = usuario / "bowe_dick.json"
        d = json.loads(ruta.read_text(encoding="utf-8"))
        d["habilitado"] = False
        ruta.write_text(json.dumps(d), encoding="utf-8")
    elegido = _preseleccion(_cm_real(tmp_path, deshabilitar))
    assert elegido.id != "bowe_dick" and es_seleccionable(elegido)


def test_real_bowie_borrado_en_modo_fabrica(tmp_path):
    from autoclave.core.managers import gestion_programas as gp
    cm = _cm_real(tmp_path)
    c = gp.borrar_fabrica(cm, "bowe_dick", activo_id=None)
    gp.confirmar_borrado(c)
    cm.load_all_cycles()                                    # «siguiente arranque»
    assert "bowe_dick" not in cm.cycles
    elegido = _preseleccion(cm)
    assert elegido is not None and es_seleccionable(elegido)
