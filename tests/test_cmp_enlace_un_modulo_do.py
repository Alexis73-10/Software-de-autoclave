"""CMP-06/07 (12-dic, opción B de Cristian Cubides, sin banco): con un solo
módulo de DO el enlace solo lee, escribe, configura y apaga las 16 bobinas que
existen. El simulador responde con excepción a las bobinas 17..32 y a sus
registros de configuración (lo que el banco BCO-03 tiene que confirmar)."""

import pytest

from autoclave.protocols import modbus_link as ml
from autoclave.protocols.modbus_link import ModbusLink, _cantidades
from tests.helpers.m31_simulado import M31Simulado, TickLazo, config_para, esperar

UN_DO = ["M31-GXAXX0A00-U", "M31-GAXXXA000-U", "M31-GXXAX00A0-U", "M31-GXDXX0600-U"]
COMP_UN_DO = {"principal": "XAXX0A00G",
              "expansiones": ["GXAXX0A00", "GAXXXA000", "GXXAX00A0", "GXDXX0600"]}


def test_cantidades_por_composicion():
    base = {"principal": "XAXX0A00G",
            "expansiones": ["GXAXX0A00", "GAXXXA000", "GXXAX00A0", "GXXAX00A0", "GXDXX0600"]}
    assert _cantidades(base) == (16, 32, 6, 16)
    assert _cantidades(COMP_UN_DO) == (16, 16, 6, 16)
    # ilegible o fuera del mapa base: la base (la conexión la rechazará igual)
    assert _cantidades({"principal": "X"}) == (ml.N_DI, ml.N_DO, ml.N_TEMP, ml.N_PRES)
    assert _cantidades({"principal": "XAXX0A00G", "expansiones": base["expansiones"]
                        + ["GXXAX00A0"]}) == (ml.N_DI, ml.N_DO, ml.N_TEMP, ml.N_PRES)


@pytest.fixture
def sim():
    s = M31Simulado()
    s.fijar_modelos("M31-XAXX0A00G-U", UN_DO)
    s.fijar_un_modulo_do()
    s.iniciar()
    yield s
    s.detener()


def test_conecta_configura_y_apaga_solo_16_do(sim):
    enlace = ModbusLink(config=config_para(sim, composicion_esperada=COMP_UN_DO))
    enlace.MARGEN_TICK_CONTROL = 0.3
    enlace.start()
    try:
        assert esperar(enlace.is_connected, 6.0), enlace.tomar_eventos()
        # configuración de seguridad escrita y verificada solo en las 16 DO
        bloques = {n: v for n, _d, v in enlace._bloques_configuracion()}
        assert len(bloques["estado de falla de las DO"]) == 16
        assert all(sim.holding[ml.REG_DO_FALLA + i] == 1 for i in range(16))
        with TickLazo(enlace):
            assert enlace.set_output(16, True)
            assert esperar(lambda: sim.bobinas[15], 2.0)
            assert enlace.set_output(17, True) is False      # no existe
            assert enlace.all_off(2.0)
            assert not any(sim.bobinas)
        # las listas de datos conservan su largo para el resto del programa
        estado = enlace.get_state()
        assert len(estado["do"]) == 32 and len(estado["ai"]) == ml.N_AI
        # ninguna orden individual fuera de las 16; los 0F sin conexión
        # verificada van por bloques de 16 (revisión SAF-01)
        assert all(d < 16 for fc, d, v in sim.escrituras if fc == 5)
        assert all(d in (0, 16) and len(v) <= 16 for fc, d, v in sim.escrituras if fc == 15)
        assert not [e for e in enlace.tomar_eventos() if e.alarm_id]
    finally:
        enlace.stop()


def test_esperando_la_base_con_un_solo_modulo_no_conecta(sim):
    # composición vigente sin confirmar: la conexión verificada la rechaza
    enlace = ModbusLink(config=config_para(sim))
    enlace.start()
    try:
        assert esperar(lambda: any(e.alarm_id for e in enlace.tomar_eventos()), 6.0)
        assert not enlace.is_connected()
    finally:
        enlace.stop()


def test_sin_conexion_verificada_apaga_por_bloques_aunque_falte_un_modulo(sim):
    # Revisión SAF-01: riel de 16 DO esperando la base (32). El 0F de 32
    # bobinas daría excepción y no apagaría nada; por bloques, apaga las 16.
    sim.bobinas[:16] = [True] * 16
    enlace = ModbusLink(config=config_para(sim))
    enlace.start()
    try:
        assert esperar(lambda: not any(sim.bobinas[:16]), 6.0)
        assert not enlace.is_connected()
    finally:
        enlace.stop()


def test_esperando_16_con_32_fisicas_apaga_tambien_las_17_a_32():
    # Revisión SAF-01, caso inverso: se volvió a montar el segundo módulo
    s = M31Simulado()
    s.iniciar()
    try:
        s.bobinas[:] = [True] * 32
        enlace = ModbusLink(config=config_para(s, composicion_esperada=COMP_UN_DO))
        enlace.start()
        try:
            assert esperar(lambda: not any(s.bobinas), 6.0)
            assert not enlace.is_connected()
        finally:
            enlace.stop()
    finally:
        s.detener()
