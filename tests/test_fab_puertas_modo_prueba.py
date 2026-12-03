"""Modo fábrica (3-dic, decisiones de Cristian Cubides; HAZ-FAB-08): en el modo
prueba, con el equipo en FÁBRICA, las puertas se abren y desbloquean cuando la
cámara no es segura solo por falta de lectura; una medición peligrosa sigue
bloqueando. El cierre solo se corta con atrapamiento leído y nunca se invierte.
Puerta y vapor/aire comprimido de cámara no pueden estar encendidos a la vez.
Fuera de FÁBRICA, o si el modo no se puede leer, rigen las protecciones de
siempre."""

from types import SimpleNamespace

import pytest

from autoclave.core.runtime import salidas_prueba_seguridad as sps
from tests.helpers.backend_doble import modulo_backend
from tests.test_io_endpoints import (entorno, atrapada, _canal, _llamadas,  # noqa: F401
                                     _DI_ATRAP)
from tests.test_t17_s3_esg import _loop_vivo, _en_prueba, _apagadas, prueba_real  # noqa: F401
from tests.test_t27_a4_revision_atrapamiento import _lazo_con_cierre, _ATRAP


def _falla():
    raise RuntimeError("base")


# ── reglas puras ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("codigos,esperado", [
    (["sin_presion_camara"], True), (["sin_temp_camara", "sin_presion_camara"], True),
    (["sin_datos_vigentes"], True), ([], False), (["sobrepresion"], False),
    (["sin_presion_camara", "temp_alta"], False), (["falta_config"], False),
    (["secando_vapor_residual"], False), (None, False)])
def test_solo_sin_lectura(codigos, esperado):
    assert sps.solo_sin_lectura(codigos) is esperado


def test_ajustar_fabrica_enclavamiento_puerta_vapor():
    b = sps.ajustar_fabrica({}, [], {"abrir_puerta_1": 1})
    assert b == {k: sps.PUERTA_EN_APERTURA for k in sps.SALIDAS_PRESURIZAN}
    b = sps.ajustar_fabrica({}, [], {"aire_comprimido_camara": 1})
    assert b == {k: sps.VAPOR_ENCENDIDO for k in sps.SALIDAS_PUERTA}
    assert sps.ajustar_fabrica({}, [], {"abrir_puerta_1": 0, "vapor_camara": 0}) == {}


def _puerta():
    return SimpleNamespace(do={"cerrar": 22}, di={"atrapamiento": "a"})


@pytest.mark.parametrize("di,vigentes,cortar", [
    ({"a": 0}, True, True), ({"a": 1}, True, False), ({}, True, False),
    ({"a": None}, True, False), ({"a": 0}, False, False)])
def test_cierres_fabrica_solo_con_atrapamiento_leido(di, vigentes, cortar):
    assert (22 in sps.cierres_a_cortar_fabrica([_puerta()], di, vigentes)) is cortar


# ── lazo ──────────────────────────────────────────────────────────────────

@pytest.mark.req("HAZ-FAB-08")
def test_lazo_en_fabrica_sin_lectura_no_bloquea_puertas():
    loop = _loop_vivo(pres=None)
    loop.modo_fabrica = lambda: True
    assert not set(loop.salidas_prueba_bloqueadas()) & set(sps.SALIDAS_PUERTA)


@pytest.mark.req("HAZ-FAB-08")
@pytest.mark.parametrize("pres,temp", [(160.0, 30.0), (60.0, 30.0), (101.3, 134.0),
                                       (None, 134.0)])
def test_lazo_en_fabrica_con_medicion_peligrosa_bloquea(pres, temp):
    loop = _loop_vivo(pres=pres, temp=temp)
    loop.modo_fabrica = lambda: True
    b = loop.salidas_prueba_bloqueadas()
    assert set(sps.SALIDAS_PUERTA) <= set(b)


@pytest.mark.req("HAZ-FAB-08")
@pytest.mark.parametrize("modo", [lambda: False, lambda: None, lambda: "FABRICA",
                                  lambda: 1, _falla])
def test_fuera_de_fabrica_o_ante_error_rigen_las_puertas(modo):
    loop = _loop_vivo(pres=None)
    loop.modo_fabrica = modo
    b = loop.salidas_prueba_bloqueadas()
    assert {b.get(k) for k in sps.SALIDAS_PUERTA} == {sps.CAMARA_PRESURIZADA}


@pytest.mark.req("HAZ-FAB-08")
def test_en_fabrica_el_vapor_con_puerta_abierta_sigue_bloqueado():
    loop = _loop_vivo(pres=None, puertas=(0, 1))
    loop.modo_fabrica = lambda: True
    assert loop.salidas_prueba_bloqueadas().get("vapor_camara") == sps.PUERTA_ABIERTA


@pytest.mark.req("HAZ-FAB-08")
def test_lazo_en_fabrica_apaga_puerta_y_vapor_si_coinciden():
    loop = _loop_vivo(pres=None)
    loop.modo_fabrica = lambda: True
    _en_prueba(loop)
    loop.estado.salidas_do["abrir_puerta_1"] = 1
    loop.estado.salidas_do["vapor_camara"] = 1
    loop._tick()
    assert {_canal("abrir_puerta_1"), _canal("vapor_camara")} <= _apagadas(loop)


@pytest.mark.req("HAZ-FAB-08")
def test_lazo_en_fabrica_corta_la_puerta_si_la_camara_se_presuriza():
    loop = _loop_vivo(pres=None)
    loop.modo_fabrica = lambda: True
    _en_prueba(loop)
    loop.estado.salidas_do["abrir_puerta_1"] = 1
    loop._tick()
    assert _canal("abrir_puerta_1") not in _apagadas(loop)
    loop.estado.sensores_pres["pres_camara"] = 160.0
    loop.set_do.reset_mock()
    loop._tick()
    assert _canal("abrir_puerta_1") in _apagadas(loop)


@pytest.mark.req("HAZ-FAB-08")
def test_lazo_en_fabrica_cierre_sin_lectura_de_atrapamiento_no_se_corta():
    loop = _lazo_con_cierre()
    loop.modo_fabrica = lambda: True
    del loop.estado.sensores_di[_ATRAP]
    loop._tick()
    assert _canal("cerrar_puerta_1") not in _apagadas(loop)


@pytest.mark.req("HAZ-FAB-08")
def test_lazo_en_fabrica_corta_el_cierre_con_atrapamiento_leido():
    loop = _lazo_con_cierre()
    loop.modo_fabrica = lambda: True
    loop._tick()
    loop.estado.sensores_di[_ATRAP] = 0
    loop.set_do.reset_mock()
    loop._tick()
    assert _canal("cerrar_puerta_1") in _apagadas(loop)


# ── ruta ──────────────────────────────────────────────────────────────────

@pytest.mark.req("HAZ-FAB-08")
@pytest.mark.parametrize("nombre", ["abrir_puerta_1", "desbloqueo_puerta_2"])
def test_patch_en_fabrica_abre_sin_lectura_de_presion(prueba_real, nombre):
    client, ctx, loop = prueba_real
    loop.modo_fabrica = lambda: True
    ctx.setdo.set_output.return_value = True      # el enlace acepta el apagado contrario
    loop.estado.sensores_pres["pres_camara"] = None
    r = client.patch(f"/io/test/output/{nombre}", json={"value": True})
    assert r.status_code == 200, r.text
    assert (_canal(nombre), True) in _llamadas(ctx)


@pytest.mark.req("HAZ-FAB-08")
def test_patch_en_fabrica_rechaza_con_la_camara_presurizada(prueba_real):
    client, ctx, loop = prueba_real
    loop.modo_fabrica = lambda: True
    loop.estado.sensores_pres["pres_camara"] = 160.0
    r = client.patch("/io/test/output/abrir_puerta_1", json={"value": True})
    assert r.status_code == 409 and r.json()["codigo"] == sps.CAMARA_PRESURIZADA


@pytest.mark.req("HAZ-FAB-08")
def test_patch_en_fabrica_cierre_con_atrapamiento_se_rechaza_sin_invertir(atrapada):
    client, ctx, _ = atrapada
    ctx.modo_fabrica.return_value = True
    ctx.control_loop.datos_vigentes = True
    r = client.patch("/io/test/output/cerrar_puerta_1", json={"value": True})
    assert r.status_code == 409 and r.json()["codigo"] == sps.CIERRE_ATRAPAMIENTO
    assert (_canal("abrir_puerta_1"), True) not in _llamadas(ctx)
    assert _canal("cerrar_puerta_1") not in modulo_backend("rutas.io")._cierres_invertidos


@pytest.mark.req("HAZ-FAB-08")
def test_patch_en_fabrica_cierre_sin_lectura_de_atrapamiento_cierra(atrapada):
    client, ctx, _ = atrapada
    ctx.modo_fabrica.return_value = True
    ctx.control_loop.datos_vigentes = True
    del ctx.estado.sensores_di[_DI_ATRAP]
    ctx.setdo.set_output.return_value = True
    r = client.patch("/io/test/output/cerrar_puerta_1", json={"value": True})
    assert r.status_code == 200, r.text
    assert (_canal("cerrar_puerta_1"), True) in _llamadas(ctx)


def test_patch_fuera_de_fabrica_sigue_invirtiendo(atrapada):
    client, ctx, _ = atrapada
    ctx.modo_fabrica.return_value = False
    r = client.patch("/io/test/output/cerrar_puerta_1", json={"value": True})
    assert r.status_code == 200 and r.json().get("invertida") is True


def test_codigos_nuevos_con_texto():
    from autoclave import i18n
    from autoclave.ui_qml import sesion_backend
    for codigo in (sps.PUERTA_EN_APERTURA, sps.VAPOR_ENCENDIDO, sps.CIERRE_ATRAPAMIENTO):
        clave = sesion_backend._CLAVES[codigo]
        for idioma in ("es", "en"):
            assert i18n.t(clave, idioma) != clave
    for idioma in ("es", "en"):
        assert i18n.t("io.ui.aviso_cortado_puerta_y_vapor", idioma) != \
            "io.ui.aviso_cortado_puerta_y_vapor"
