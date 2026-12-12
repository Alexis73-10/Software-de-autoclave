"""CMP-02..05, CMP-12, CMP-R06: el backend arranca con la composición
persistida y la asignación por defecto del equipo; un archivo dañado o una
composición aún no admitida bloquea (CONFIGURACION_INVALIDA), nunca vuelve a
la base en silencio."""

import json

import pytest

from autoclave.backend.context import BackendContext
from autoclave.core.runtime import asignacion_io as aio
from autoclave.core.runtime import compactacion_io as cio
from autoclave.core.runtime import composicion_modulos as cm
from autoclave.core.runtime.status import EstadoAutoclave
from autoclave.devices.factory import factory


@pytest.fixture(autouse=True)
def _limpio():
    aio.restablecer_memoria_fabrica_codigo()
    aio.fijar_capacidad(None)
    cm.fijar_vigente(None)
    yield
    aio.restablecer_memoria_fabrica_codigo()
    aio.fijar_capacidad(None)
    cm.fijar_vigente(None)


def _arrancar(tmp_path):
    ctx = BackendContext()
    ctx.cargar_asignacion_io(archivo=aio.ArchivoAsignacion(tmp_path / "data" / "asignacion_io.json"))
    return ctx


@pytest.mark.req("CMP-04")
def test_sin_composicion_persistida_arranca_como_hoy(tmp_path):
    ctx = _arrancar(tmp_path)
    assert ctx.motivo_asignacion == ""
    assert ctx.composicion_modulos["migrada"] is True
    assert cm.vigente() == cm.base()
    assert aio.en_memoria() == aio.fabrica_codigo()
    assert ctx.alarm_manager.activas() == []


@pytest.mark.req("CMP-02")
def test_composicion_persistida_base_rige(tmp_path):
    arch = cm.ArchivoComposicion(tmp_path / "data" / cm.NOMBRE_ARCHIVO)
    arch.guardar(cm.base(), "ing", "instalacion")
    ctx = _arrancar(tmp_path)
    assert ctx.motivo_asignacion == ""
    assert ctx.composicion_modulos["migrada"] is False
    assert ctx.composicion_modulos["confirmado_por"] == "ing"


@pytest.mark.req("CMP-R06")
@pytest.mark.parametrize("texto", ["{roto", json.dumps({"formato": 1, "principal": "XAXX0A00G",
                                                         "esclavos": ["DESCONOCIDO"]})])
def test_composicion_danada_bloquea(tmp_path, texto):
    ruta = tmp_path / "data" / cm.NOMBRE_ARCHIVO
    ruta.parent.mkdir(parents=True)
    ruta.write_text(texto, encoding="utf-8")
    ctx = _arrancar(tmp_path)
    assert ctx.motivo_asignacion.startswith("Composición de módulos inválida")
    [alarma] = ctx.alarm_manager.activas()
    assert alarma.codigo == "CONFIGURACION_INVALIDA"
    assert aio.en_memoria() == aio.fabrica_codigo()


def test_composicion_no_admitida_bloquea(tmp_path):
    # 12-dic: sin módulo PT100 (un grupo sin canales) no se admite
    ruta = tmp_path / "data" / cm.NOMBRE_ARCHIVO
    ruta.parent.mkdir(parents=True)
    ruta.write_text(json.dumps({"formato": 1, "principal": "XAXX0A00G",
                                "esclavos": ["GXAXX0A00", "GAXXXA000", "GXXAX00A0", "GXXAX00A0"]}),
                    encoding="utf-8")
    ctx = _arrancar(tmp_path)
    assert "no_admitida" in ctx.motivo_asignacion
    assert ctx.alarm_manager.activas()[0].codigo == "CONFIGURACION_INVALIDA"


def test_composicion_con_un_solo_modulo_de_do_se_admite(tmp_path):
    # 12-dic (opción B de Cristian Cubides): ya no es «no admitida"; lo que
    # pueda bloquear es una función en un puerto que no existe (D8)
    ruta = tmp_path / "data" / cm.NOMBRE_ARCHIVO
    ruta.parent.mkdir(parents=True)
    ruta.write_text(json.dumps({"formato": 1, "principal": "XAXX0A00G",
                                "esclavos": ["GXAXX0A00", "GAXXXA000", "GXXAX00A0", "GXDXX0600"]}),
                    encoding="utf-8")
    ctx = _arrancar(tmp_path)
    assert "no_admitida" not in ctx.motivo_asignacion
    # sin asignación guardada rige la de fábrica, con salidas en DO 17..25:
    # bloqueado (D8), pero arranca; esas funciones quedan fuera de los mapas
    assert "puerto inexistente" in ctx.motivo_asignacion
    assert ctx.alarm_manager.activas()[0].codigo == "CONFIGURACION_INVALIDA"
    assert "buzer_alarma" not in EstadoAutoclave.map_do
    assert max(EstadoAutoclave.map_do.values()) <= 15


@pytest.mark.req("CMP-12")
def test_defecto_del_equipo_es_la_base_de_la_asignacion(tmp_path):
    fab = aio.fabrica_codigo()
    io = {"DI": ["paro_emergencia"], "DO": ["vapor_camara", "buzer_alarma"], "AI": ["temp_camara",
                                                                                   "pres_camara"]}
    comp = cio.compactar(fab, io, cm.capacidad(cm.base()))
    cio.ArchivoDefectoEquipo(tmp_path / "data" / cio.NOMBRE_ARCHIVO).guardar(comp, "instalacion")
    ctx = _arrancar(tmp_path)
    assert ctx.motivo_asignacion == ""
    assert ctx.asignacion_fabrica == comp
    assert EstadoAutoclave.map_do["vapor_camara"] == 0
    assert EstadoAutoclave.map_do["buzer_alarma"] == 24     # SAF-02: sigue en DO 25
    assert EstadoAutoclave.map_di["paro_emergencia"] == 0


def test_instalacion_compactada_sin_defecto_bloquea(tmp_path):
    """SAF-04 de la revisión: la composición dice que hubo compactación y la
    asignación por defecto falta."""
    cm.ArchivoComposicion(tmp_path / "data" / cm.NOMBRE_ARCHIVO).guardar(
        cm.base(), "instalacion", "instalacion", compactada=True)
    ctx = _arrancar(tmp_path)
    assert "Falta la asignación de E/S por defecto" in ctx.motivo_asignacion
    assert ctx.alarm_manager.activas()[0].codigo == "CONFIGURACION_INVALIDA"


def test_defecto_del_equipo_danado_bloquea(tmp_path):
    ruta = tmp_path / "data" / cio.NOMBRE_ARCHIVO
    ruta.parent.mkdir(parents=True)
    ruta.write_text("{", encoding="utf-8")
    ctx = _arrancar(tmp_path)
    assert "por defecto del equipo" in ctx.motivo_asignacion
    assert ctx.alarm_manager.activas()[0].codigo == "CONFIGURACION_INVALIDA"


@pytest.mark.req("CMP-03")
def test_el_enlace_espera_la_composicion_vigente(monkeypatch):
    cm.fijar_vigente(cm.base())
    config = factory._config_enlace()
    assert config.composicion_esperada == cm.para_enlace(cm.base())
