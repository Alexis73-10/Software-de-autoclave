"""CMP-15 y CMP-13 (lado del enlace): el rol `configurar-modulo` informa la
composición que hay en el riel y si está en el catálogo, y ModbusLink sigue
leyendo (solo lectura) los esclavos hasta el primer NONE cuando la composición
no coincide, para que Opciones pueda mostrarla. No cambia el resultado de la
conexión ni escribe nada."""

import pytest

from tests.helpers import m31_simulado as m31
from tests.test_t20_s1_rol import correr, sim, sin_backend  # noqa: F401

BASE = list(m31.MODELOS_ESCLAVOS_DEFECTO)


@pytest.mark.req("CMP-15")
def test_esclavo_sobrante_se_informa_completo(sim, correr):
    sim.fijar_modelos("M31-XAXX0A00G-U", BASE + ["M31-GXXAX00A0-U"])
    codigo, res, _ = correr()
    assert codigo == 4 and res["codigo"] == "composicion"
    assert res["composicion_detectada"].split(",") == [
        "GXAXX0A00", "GAXXXA000", "GXXAX00A0", "GXXAX00A0", "GXDXX0600", "GXXAX00A0"]
    assert res["en_catalogo"] is True
    assert sim.escrituras == [] and sim.escrituras_bobinas() == []


@pytest.mark.req("CMP-15")
def test_modelo_fuera_del_catalogo(sim, correr):
    sim.fijar_modelos("M31-XAXX0A00G-U", BASE[:2] + ["M31-GZZZZ0000-U"] + BASE[3:])
    codigo, res, _ = correr()
    assert codigo == 4 and res["en_catalogo"] is False
    assert "GZZZZ0000" in res["composicion_detectada"]
    assert sim.escrituras == []


@pytest.mark.req("CMP-13")
def test_el_enlace_publica_la_detectada_y_no_conecta(sim):
    import dataclasses
    from autoclave.protocols.modbus_link import FalloConexion, ModbusLink
    from autoclave.protocols.modbus_link_config import ModbusLinkConfig
    sim.fijar_modelos("M31-XAXX0A00G-U", BASE + ["M31-GXXAX00A0-U", "M31-GAXXXA000-U"])
    cfg = dataclasses.replace(ModbusLinkConfig(), ip="127.0.0.1", puerto=sim.puerto,
                              presupuesto_conexion_s=5.0)
    enlace = ModbusLink(config=cfg)
    with pytest.raises(FalloConexion) as e:
        enlace.leer_identidad()
    assert e.value.alarma == "TARJETA_VERSION_INCOMPATIBLE"
    detectada = enlace.get_diagnostico()["modulos"]["modelos"]["detectada"]
    assert [d.replace("M31-", "").replace("-U", "") for d in detectada] == [
        "GXAXX0A00", "GAXXXA000", "GXXAX00A0", "GXXAX00A0", "GXDXX0600", "GXXAX00A0",
        "GAXXXA000", "NONE"]
    assert enlace.reinicio_modulo_pendiente() is False
