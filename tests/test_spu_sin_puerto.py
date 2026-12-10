# tests/test_spu_sin_puerto.py
#
# SPU-01 (10-dic, decisión de Cristian Cubides): una función que el perfil del
# equipo no usa puede quedar «Sin puerto» en Reasignación E/S y su puerto queda
# libre. Una salida sin puerto ignora las órdenes; una entrada sin puerto no se
# lee. Una función que el equipo usa nunca queda sin puerto (falla cerrada). Al
# confirmar una composición con menos puertos, las no usadas que quedan en un
# puerto inexistente pasan a «Sin puerto».

import json
from unittest.mock import MagicMock

import pytest

from autoclave.core.runtime import asignacion_io as aio
from autoclave.core.runtime.status import EstadoAutoclave
from tests.test_r8_reasignacion_api import CLAVE, api  # noqa: F401

pytestmark = pytest.mark.req("SPU-01")

# Equipo de pruebas: usa todo menos la caldera y la puerta 2.
NO_USADAS = {"vapor_caldera", "abrir_puerta_2", "cerrar_puerta_2", "bloqueo_puerta_2",
             "desbloqueo_puerta_2"}


def _habilitadas():
    return {aio.clave(t, f) for t, fs in aio.fabrica_codigo().items() for f in fs
            if not (t == "DO" and f in NO_USADAS)}


@pytest.fixture(autouse=True)
def _limpio():
    aio.restablecer_memoria_fabrica_codigo()
    aio.fijar_capacidad(None)
    aio.fijar_habilitadas(None)
    yield
    aio.restablecer_memoria_fabrica_codigo()
    aio.fijar_capacidad(None)
    aio.fijar_habilitadas(None)


def _con(cambios):
    return aio.combinar(aio.fabrica_codigo(), cambios)


# ── modelo ─────────────────────────────────────────────────────────────────

def test_sin_habilitadas_fijadas_nadie_queda_sin_puerto():
    """Falla cerrada: sin saber qué usa el equipo, ninguna función puede
    quedar sin puerto."""
    errores = aio.validar(_con({"vapor_caldera": None}))
    assert [e["codigo"] for e in errores] == ["sin_puerto_habilitada"]


def test_una_no_usada_puede_quedar_sin_puerto_y_libera_el_suyo():
    aio.fijar_habilitadas(_habilitadas())
    # DO 02 era de vapor_caldera: agua_bomba (DO 18) pasa ahí sin conflicto
    assert aio.validar(_con({"vapor_caldera": None, "DO:agua_bomba": 2})) == []


def test_una_usada_sin_puerto_es_invalida():
    aio.fijar_habilitadas(_habilitadas())
    errores = aio.validar(_con({"vapor_camara": None}))
    assert errores and errores[0]["codigo"] == "sin_puerto_habilitada"
    assert errores[0]["funcion"] == "vapor_camara"
    assert "no tiene puerto" in aio.texto_error(errores[0])


def test_en_memoria_y_canal():
    aio.fijar_habilitadas(_habilitadas())
    aio.aplicar_en_memoria(_con({"vapor_caldera": None, "DO:agua_bomba": 2}))
    assert "vapor_caldera" not in EstadoAutoclave.map_do
    assert aio.tiene_puerto_do("vapor_caldera") is False
    assert aio.canal_do("agua_bomba") == 2
    memoria = aio.en_memoria()
    assert memoria["DO"]["vapor_caldera"] is aio.SIN_PUERTO
    assert memoria["DO"]["agua_bomba"] == 2
    with pytest.raises(KeyError):
        aio.canal_do("vapor_caldera")


def test_sin_puerto_no_responde():
    asignacion = _con({"vapor_caldera": None})
    datos = {"connected": True, "raw_do": [0] * 32}
    assert aio.responde("vapor_caldera", asignacion, datos) is False


def test_archivo_guarda_null_y_vigente_lo_lee(tmp_path):
    aio.fijar_habilitadas(_habilitadas())
    arch = aio.ArchivoAsignacion(tmp_path / "asignacion_io.json")
    arch.guardar({"vapor_caldera": None, "DO:agua_bomba": 2}, "ines", [])
    assert json.loads(arch.ruta.read_text(encoding="utf-8"))["cambios"]["vapor_caldera"] is None
    asignacion, _datos = aio.vigente(aio.fabrica_codigo(), arch)
    assert asignacion["DO"]["vapor_caldera"] is None
    # si el perfil pasa a usarla, la asignación guardada deja de valer
    aio.fijar_habilitadas(_habilitadas() | {"vapor_caldera"})
    with pytest.raises(aio.ErrorAsignacion):
        aio.vigente(aio.fabrica_codigo(), arch)


# ── salidas y puertas ──────────────────────────────────────────────────────

def test_salida_sin_puerto_ignora_la_orden():
    from autoclave.devices.io.set_io import SetOutput
    aio.fijar_habilitadas(_habilitadas())
    aio.aplicar_en_memoria(_con({"vapor_caldera": None, "DO:agua_bomba": 2}))
    io = MagicMock()
    s = SetOutput(io, MagicMock(), profile=None)
    io.set_output.reset_mock()
    s.vapor_caldera_on()
    s.vapor_caldera_off()
    io.set_output.assert_not_called()
    # su antiguo canal (DO 02) es ahora de agua_bomba y no queda bloqueado
    assert s.salida_bloqueada(2) is False


def test_puerta_con_salida_sin_puerto_no_se_construye():
    from autoclave.devices.factory import factory
    from autoclave.devices.puertas.door_type import DoorType
    aio.fijar_habilitadas(_habilitadas())
    aio.aplicar_en_memoria(_con({"abrir_puerta_2": None, "cerrar_puerta_2": None}))
    with pytest.raises(ValueError):
        factory._build_door_cfg(2, DoorType.ADVANCED)
    # la puerta 1 no cambia
    assert factory._build_door_cfg(1, DoorType.ADVANCED)["do"]["abrir"] == 20


# ── API de reasignación ────────────────────────────────────────────────────

def _io_sin(no_usadas):
    from autoclave.core.runtime import io_names
    io = io_names.leer_io_enabled()
    return {t: [n for n in v if not (t == "DO" and n in no_usadas)] for t, v in io.items()}


@pytest.fixture
def api_spu(api, monkeypatch):
    import autoclave.backend.server_reasignacion as sr
    monkeypatch.setattr(sr, "_io_habilitadas", lambda: _io_sin(NO_USADAS))
    aio.fijar_habilitadas(_habilitadas())
    return api


def _aplicar(cliente, cab, cambios):
    return cliente.post("/io/assignment", json={"cambios": cambios, "clave": CLAVE,
                                                "confirmar": True}, headers=cab)


def test_get_ofrece_sin_puerto_solo_a_las_no_usadas(api_spu):
    cliente, _srv, _ctx, cab, _p = api_spu
    filas = {f["funcion"]: f for f in cliente.get("/io/assignment", headers=cab()).json()["filas"]}
    assert filas["vapor_caldera"]["habilitada"] is False
    assert filas["vapor_caldera"]["sin_puerto_permitido"] is True
    assert filas["vapor_camara"]["habilitada"] is True
    assert filas["vapor_camara"]["sin_puerto_permitido"] is False


def test_aplicar_sin_puerto_libera_el_puerto(api_spu):
    cliente, _srv, ctx, cab, pedidos = api_spu
    r = _aplicar(cliente, cab(), {"vapor_caldera": None, "DO:agua_bomba": 2})
    assert r.status_code == 200, r.text
    datos = json.loads(ctx.archivo_asignacion.ruta.read_text(encoding="utf-8"))
    assert datos["cambios"]["vapor_caldera"] is None
    # nada que verificar en una función sin puerto; agua_bomba sí
    assert datos["verificacion_pendiente"] == ["DO:agua_bomba"]
    assert pedidos
    d = cliente.get("/io/assignment", headers=cab()).json()
    assert d["ocupados"]["DO"]["2"] == "DO:agua_bomba"
    assert "vapor_caldera" not in d["ocupados"]["DO"].values()
    fila = next(f for f in d["filas"] if f["funcion"] == "vapor_caldera")
    assert fila["puerto_guardado"] is None and fila["id_guardado"] == ""
    filas, _ = ctx.db.consultar_auditoria(evento="reasignacion_io", limite=100)
    sin = [f for f in filas if f["entidad"] == "vapor_caldera"]
    assert sin and sin[0]["valor_nuevo"] == "sin puerto"


def test_aplicar_sin_puerto_a_una_usada_se_rechaza(api_spu):
    cliente, _srv, ctx, cab, pedidos = api_spu
    r = _aplicar(cliente, cab(), {"vapor_camara": None})
    assert r.status_code == 422 and r.json()["codigo"] == "sin_puerto_habilitada"
    assert not ctx.archivo_asignacion.existe() and pedidos == []


def test_liberar_no_usadas_al_reducir_la_composicion(api_spu):
    import autoclave.backend.server_reasignacion as sr
    capacidad = {"DI": 16, "DO": 16, "AI_TEMP": 6, "AI_PRES": 16}
    asignacion = _con({"abrir_puerta_2": 21})
    nueva, liberadas = sr.liberar_no_usadas(asignacion, capacidad)
    # abrir/cerrar puerta 2 (DO 21/23) no se usan: quedan sin puerto
    assert liberadas == ["abrir_puerta_2", "cerrar_puerta_2"]
    assert nueva["DO"]["abrir_puerta_2"] is None
    # las usadas fuera de rango se informan para reasignarlas a mano
    inexistentes = sr._puertos_inexistentes(capacidad)
    assert "buzer_alarma" in inexistentes and "abrir_puerta_2" not in inexistentes


# ── revisión de seguridad SPU-01 (SAF-02..05) ──────────────────────────────

def test_nucleo_nunca_queda_sin_puerto_aunque_falte_en_io_enabled():
    """SAF-02: buzzer, paro, vapor de cámara, escapes, aire, presión y
    temperatura de cámara siempre con puerto (errata o línea faltante en el
    YAML de la instancia)."""
    aio.fijar_habilitadas(_habilitadas() - {"buzer_alarma", "paro_emergencia",
                                            "pres_camara", "aire_atmosferico_camara"})
    for c in ("buzer_alarma", "paro_emergencia", "pres_camara", "aire_atmosferico_camara"):
        assert aio.puede_quedar_sin_puerto(c) is False
    errores = aio.validar(_con({"buzer_alarma": None}))
    assert [e["codigo"] for e in errores] == ["sin_puerto_habilitada"]


def test_di_sin_puerto_queda_sin_dato():
    """SAF-03: una entrada sin puerto se lee None, no 0."""
    estado = EstadoAutoclave()      # como en el backend: antes de la asignación
    aio.fijar_habilitadas(_habilitadas() - {"atrapamiento_puerta_2"})
    aio.aplicar_en_memoria(_con({"atrapamiento_puerta_2": None}))
    estado.update({"raw_di": [1] * 16})
    assert estado.sensores_di["atrapamiento_puerta_2"] is None
    assert estado.sensores_di["atrapamiento_puerta_1"] == 1


def test_restaurar_fabrica_libera_las_no_usadas_fuera_de_la_capacidad():
    """SAF-04: la base de «Restaurar fábrica» pasa por liberar_no_usadas con
    la capacidad vigente."""
    import autoclave.backend.server_reasignacion as sr
    aio.fijar_habilitadas(_habilitadas())
    aio.fijar_capacidad({"DI": 16, "DO": 16, "AI_TEMP": 6, "AI_PRES": 16})
    assert sr._capacidad_vigente()["DO"] == 16
    nueva, liberadas = sr.liberar_no_usadas(aio.fabrica_codigo(), sr._capacidad_vigente())
    assert "abrir_puerta_2" in liberadas and nueva["DO"]["abrir_puerta_2"] is None
    assert nueva["DO"]["buzer_alarma"] == 25          # usada: no se toca


def test_pendiente_no_se_pierde_si_la_clave_falta():
    """SAF-05: solo una función presente con puerto None cuenta como sin
    puerto; una clave ausente no la saca de la verificación."""
    from autoclave.backend.context import BackendContext
    f = "DO:agua_bomba"
    asignacion = {t: dict(v) for t, v in aio.fabrica_codigo().items()}
    del asignacion["DO"]["agua_bomba"]
    assert BackendContext._sin_puerto(asignacion, f) is False
    asignacion["DO"]["agua_bomba"] = None
    assert BackendContext._sin_puerto(asignacion, f) is True


# ── pantalla (controlador) ─────────────────────────────────────────────────

def test_controlador_ofrece_y_envia_sin_puerto():
    from autoclave.ui_qml.controllers import reasignacion_controller as rc
    c = rc.ReasignacionController.__new__(rc.ReasignacionController)
    filas = [{"funcion": "vapor_caldera", "tipo": "DO", "grupo": "DO", "i18n": "io.do.vapor_caldera",
              "puerto_guardado": 2, "puerto_fabrica": 2, "sin_puerto_permitido": True},
             {"funcion": "DO:agua_bomba", "tipo": "DO", "grupo": "DO", "i18n": "io.do.agua_bomba",
              "puerto_guardado": 18, "puerto_fabrica": 18, "sin_puerto_permitido": False}]
    datos = {"filas": filas, "puertos": {"DO": [1, 2, 18]},
             "ocupados": {"DO": {"2": "vapor_caldera", "18": "DO:agua_bomba"}}}
    pendientes = {"vapor_caldera": None, "DO:agua_bomba": 2}
    # sin conflicto: la que queda sin puerto libera DO 02
    assert rc.conflictos(datos["ocupados"], filas, pendientes) == []


def test_aviso_vapor_al_liberar_una_salida_de_vapor_de_fuente():
    """Revisión SAF-01: dejar sin puerto vapor_caldera/vapor_generador pide en
    el diálogo confirmar que su válvula ya no está cableada."""
    from autoclave.ui_qml.controllers import reasignacion_controller as rc
    c = rc.ReasignacionController.__new__(rc.ReasignacionController)
    c._pendientes = {"DO:agua_bomba": 2}
    assert rc.ReasignacionController.avisoVapor.fget(c) is False
    c._pendientes = {"vapor_caldera": None, "DO:agua_bomba": 2}
    assert rc.ReasignacionController.avisoVapor.fget(c) is True
