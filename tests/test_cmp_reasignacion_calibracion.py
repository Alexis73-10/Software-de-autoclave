"""P-5 (a) y CMP-16 de la composición de módulos: al reasignar una función
analógica, su calibración de usuario y de fábrica viaja con ella al puerto
nuevo en la misma operación (y se deshace con ella); la respuesta y la
bitácora recomiendan calibrar las funciones movidas."""

from pathlib import Path

import pytest
from ruamel.yaml import YAML

from autoclave.config.calibration_writer import mover_entradas
from autoclave.core.runtime import asignacion_io as aio
from autoclave.state_machine.machine.enum_global import GlobalState
from tests.helpers.backend_doble import modulo_backend
from tests.test_r8_reasignacion_api import CLAVE, _aplicar, _auditoria, api  # noqa: F401

pytestmark = pytest.mark.usefixtures("_mapas_de_fabrica")


@pytest.fixture
def _mapas_de_fabrica():
    aio.restablecer_memoria_fabrica_codigo()
    yield
    aio.restablecer_memoria_fabrica_codigo()


def _cal(ruta):
    return YAML(typ="safe").load(Path(ruta).read_text(encoding="utf-8"))["calibration"]


def _marcar(ruta, parte, seccion, indice, gain):
    yaml = YAML(typ="rt")
    datos = yaml.load(Path(ruta).read_text(encoding="utf-8"))
    datos["calibration"][parte][seccion][indice]["gain"] = gain
    with open(ruta, "w", encoding="utf-8") as f:
        yaml.dump(datos, f)


@pytest.fixture
def ruta_cal(api):
    return Path(modulo_backend("dependencias").CALIBRATION_PATH)


def test_la_copia_de_calibracion_no_es_la_versionada(ruta_cal):
    assert "calib_prueba_" in str(ruta_cal)


@pytest.mark.req("CMP-16")
def test_mover_entradas_intercambio_y_ambas_secciones(tmp_path, ruta_cal):
    ruta = tmp_path / "c.yaml"
    ruta.write_bytes(ruta_cal.read_bytes())
    _marcar(ruta, "user", "pressure", 0, 1.11)
    _marcar(ruta, "user", "pressure", 1, 2.22)
    _marcar(ruta, "factory", "pressure", 0, 3.33)
    mover_entradas(ruta, {"pressure": [(0, 1), (1, 0)]})
    cal = _cal(ruta)
    assert cal["user"]["pressure"][1]["gain"] == 1.11
    assert cal["user"]["pressure"][0]["gain"] == 2.22
    assert cal["factory"]["pressure"][1]["gain"] == 3.33
    assert list(tmp_path.glob("c.yaml.bak"))


def test_mover_entradas_indice_inexistente_no_escribe(tmp_path, ruta_cal):
    ruta = tmp_path / "c.yaml"
    ruta.write_bytes(ruta_cal.read_bytes())
    antes = ruta.read_bytes()
    with pytest.raises(IndexError):
        mover_entradas(ruta, {"temperature": [(0, 99)]})
    assert ruta.read_bytes() == antes


@pytest.mark.req("CMP-16")
def test_reasignar_analogica_mueve_su_calibracion_y_recomienda(api, ruta_cal):
    cliente, _srv, ctx, cab, _p = api
    _marcar(ruta_cal, "user", "pressure", 0, 1.05)       # pres_camara en AI 01
    _marcar(ruta_cal, "user", "temperature", 0, 0.98)    # temp_camara en RTD 01
    r = _aplicar(cliente, cab(), {"pres_camara": 13, "temp_camara": 6, "vapor_camara": 27})
    assert r.status_code == 200, r.text
    assert r.json()["recomendar_calibracion"] == ["pres_camara", "temp_camara"]
    cal = _cal(ruta_cal)
    assert cal["user"]["pressure"][12]["gain"] == 1.05
    assert cal["user"]["temperature"][5]["gain"] == 0.98
    filas = {f["entidad"]: f for f in _auditoria(ctx, "reasignacion_io")}
    assert filas["pres_camara"]["detalle"]["calibracion_movida"] is True
    assert "calibracion_movida" not in (filas["vapor_camara"]["detalle"] or {})
    [rec] = _auditoria(ctx, "recomendacion_calibracion")
    assert rec["detalle"]["funciones"] == ["pres_camara", "temp_camara"]


def test_reasignar_solo_digitales_no_toca_la_calibracion(api, ruta_cal):
    cliente, _srv, ctx, cab, _p = api
    antes = ruta_cal.read_bytes()
    r = _aplicar(cliente, cab(), {"vapor_camara": 27})
    assert r.status_code == 200 and r.json()["recomendar_calibracion"] == []
    assert ruta_cal.read_bytes() == antes
    assert _auditoria(ctx, "recomendacion_calibracion") == []


def test_si_el_estado_cambia_se_deshace_tambien_la_calibracion(api, ruta_cal, monkeypatch):
    cliente, srv, ctx, cab, pedidos = api
    antes = ruta_cal.read_bytes()
    import autoclave.backend.server_reasignacion as sr
    original = sr._comprobar_estado
    llamadas = []

    def comprobar(entidad, sesion, al_pasar=None):
        llamadas.append(entidad)
        if al_pasar is not None:       # la segunda comprobación, tras escribir
            ctx.estado.get_machine_state.return_value = GlobalState.CICLO
        return original(entidad, sesion, al_pasar)
    monkeypatch.setattr(sr, "_comprobar_estado", comprobar)
    r = _aplicar(cliente, cab(), {"pres_camara": 13})
    assert r.status_code == 409
    assert ruta_cal.read_bytes() == antes
    assert not ctx.archivo_asignacion.existe() and pedidos == []


def test_restaurar_fabrica_tambien_lleva_la_calibracion(api, ruta_cal):
    cliente, _srv, ctx, cab, _p = api
    ctx.archivo_asignacion.guardar({"pres_camara": 13}, "ines", [])
    aio.aplicar_en_memoria(aio.combinar(aio.fabrica_codigo(), {"pres_camara": 13}))
    _marcar(ruta_cal, "user", "pressure", 12, 1.07)
    r = cliente.post("/io/assignment/factory", json={"clave": CLAVE, "confirmar": True}, headers=cab())
    assert r.status_code == 200, r.text
    assert r.json()["recomendar_calibracion"] == ["pres_camara"]
    assert _cal(ruta_cal)["user"]["pressure"][0]["gain"] == 1.07
