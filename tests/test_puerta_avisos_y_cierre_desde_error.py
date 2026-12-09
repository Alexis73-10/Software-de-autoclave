"""8-dic (pedido de Cristian Cubides, hilo «Cierre de puertas en el log").

Antes, una puerta atrapada o con sensores inconsistentes solo dejaba líneas en
el log y la pantalla no decía nada; y con una puerta en ERROR y la otra
abierta no había ninguna orden posible (abrir exige la otra cerrada; cerrar
solo desde ABIERTO). Aquí:
  - PUE-06 (atrapada): aviso no bloqueante que se despeja solo;
  - PUE-07 (puerta en ERROR): desde el 9-dic ALARMA que bloquea el inicio, con
    la lectura de los finales de carrera, y se despeja sola;
  - PUE-08 (9-dic): las dos puertas sin confirmar cerradas, ALARMA que bloquea
    el inicio y se despeja sola;
  - cerrar se acepta también desde ERROR, con el atrapamiento y el tope de
    tiempo del cierre normal.
"""
import time
from unittest.mock import MagicMock

import pytest

from autoclave.devices.puertas.advanced_door import AdvancedDoor
from autoclave.devices.puertas.enum_doors import DoorState
from autoclave.core.runtime import alarmas_i18n
from autoclave.services.domain.puertas.ser_puertas import ServicioPuertas
from autoclave.state_machine.alarms.catalogo import (
    CATALOGO, PUE_06, PUE_07, PUE_08, Despeje, Nivel)
from tests.helpers.alarmas_helpers import activaciones, codigos_activados, codigos_resueltos


class _Estado:
    """Doble mínimo de EstadoAutoclave: guarda el estado de la puerta."""

    def __init__(self, estado_puerta):
        self._puertas = {"Puerta 1": estado_puerta}
        self.sensores_di = {"p1_abierta": 1, "p1_cerrada": 0, "p1_atrap": 1}
        self.sensores_pres = {"p1_empaque": 0.0}

    def get_flag(self, _):
        return False

    def get_door_state(self, nombre):
        return self._puertas[nombre]

    def update_door_state(self, nombre, estado):
        self._puertas[nombre] = estado


_CONFIG = {"timeout_puerta": 30, "vacio_empaque": 30.0, "presion_empaque": 300.0,
           "presion_admosferica": 101.3, "rango_presion_atm": 20.0}


def _puerta(estado_puerta):
    estado = _Estado(estado_puerta)
    config = MagicMock()
    config.get.side_effect = lambda k: _CONFIG.get(k, 0)
    alarmas = MagicMock()
    door = AdvancedDoor(
        name="Puerta 1",
        di={"abierta": "p1_abierta", "cerrada": "p1_cerrada", "atrapamiento": "p1_atrap"},
        do={"abrir": 20, "cerrar": 22, "desbloquear": 9, "bloquear": 11},
        ai={"presion_empaque": "p1_empaque"},
        estado=estado, setdo=MagicMock(), config=config, alarm_manager=alarmas,
    )
    return door, estado, alarmas


# ─── catálogo ────────────────────────────────────────────────────────────────

def test_pue06_aviso_no_bloquea_y_se_despeja_solo():
    d = CATALOGO[PUE_06]
    assert d.nivel is Nivel.AVISO
    assert d.bloquea_inicio is False
    assert d.despeje is Despeje.AUTOMATICO


@pytest.mark.parametrize("codigo", [PUE_07, PUE_08])
def test_pue07_y_pue08_son_alarma_bloqueante_con_despeje_automatico(codigo):
    d = CATALOGO[codigo]
    assert d.nivel is Nivel.ALARMA
    assert d.bloquea_inicio is True
    assert d.despeje is Despeje.AUTOMATICO


# ─── PUE-07: puerta en ERROR ─────────────────────────────────────────────────

_AMBOS = {"puerta": "Puerta 1", "lectura": "marca abierta y cerrada a la vez",
          "lectura_codigo": "ambos"}


def test_sensores_abierta_y_cerrada_a_la_vez_activan_pue07_con_la_lectura():
    door, estado, alarmas = _puerta(DoorState.ABIERTO)
    estado.sensores_di["p1_cerrada"] = 1            # abierta y cerrada a la vez
    door.update()
    assert estado.get_door_state("Puerta 1") == DoorState.ERROR
    assert activaciones(alarmas) == [(PUE_07, "Puerta 1", _AMBOS)]


def test_pue07_se_activa_una_vez_y_se_despeja_al_salir_de_error():
    door, estado, alarmas = _puerta(DoorState.ERROR)
    estado.sensores_di["p1_cerrada"] = 1
    for _ in range(5):
        door.update()                               # ERROR persistente
    assert codigos_activados(alarmas) == [PUE_07]
    estado.sensores_di["p1_cerrada"] = 0            # sensores coherentes: abierta
    door.update()
    assert estado.get_door_state("Puerta 1") == DoorState.ABIERTO
    assert codigos_resueltos(alarmas) == [PUE_07]
    door.update()
    assert codigos_resueltos(alarmas) == [PUE_07]   # sin resolver de más


@pytest.mark.parametrize("abierta, cerrada, codigo", [
    (0, 0, "ninguno"), (1, 1, "ambos"), (0, 1, "sin_empaque"),
])
def test_pue07_dice_que_leen_los_finales_de_carrera(abierta, cerrada, codigo):
    door, estado, alarmas = _puerta(DoorState.ERROR)
    estado.sensores_di.update(p1_abierta=abierta, p1_cerrada=cerrada)
    door.update()
    _, _, valores = activaciones(alarmas)[0]
    assert valores["lectura_codigo"] == codigo
    assert valores["lectura"] == door._LECTURAS_ERROR[codigo]
    # la descripción del catálogo (la que se registra) se arma sin error
    assert CATALOGO[PUE_07].renderizar(valores).startswith("Puerta 1 está en error")


def test_pue07_actualiza_la_lectura_sin_una_ocurrencia_nueva():
    door, estado, alarmas = _puerta(DoorState.ERROR)
    estado.sensores_di.update(p1_abierta=1, p1_cerrada=1)
    door.update()
    door.update()
    estado.sensores_di.update(p1_abierta=0, p1_cerrada=0)   # pasa a medio camino
    door.update()
    assert [v["lectura_codigo"] for _, _, v in activaciones(alarmas)] == ["ambos", "ninguno"]
    assert codigos_resueltos(alarmas) == []


@pytest.mark.parametrize("idioma, codigo, fragmento", [
    ("es", "ninguno", "ni en abierta ni en cerrada"),
    ("en", "ninguno", "neither open nor closed"),
    ("en", "ambos", "open and closed at the same time"),
    ("en", "sin_empaque", "gasket did not reach"),
])
def test_pue07_plantilla_traducida_por_lectura(idioma, codigo, fragmento):
    valores = {"puerta": "Puerta 1", "lectura": "x", "lectura_codigo": codigo}
    assert fragmento in alarmas_i18n.textos(CATALOGO[PUE_07], valores, idioma)["descripcion"]


def test_pue07_registro_viejo_sin_lectura_usa_la_plantilla_general():
    texto = alarmas_i18n.textos(CATALOGO[PUE_07], {"puerta": "Puerta 1"}, "en")["descripcion"]
    assert texto.startswith("Puerta 1 is in error: the open and closed sensors")


# ─── PUE-08: las dos puertas abiertas ────────────────────────────────────────

class _EstadoServicio:
    def __init__(self, di):
        self.sensores_di = di

    def get_door_state(self, _):
        return DoorState.ABIERTO


def _servicio(di, puertas=2):
    alarmas = MagicMock()
    perfil = MagicMock(door_count=puertas)
    srv = ServicioPuertas([], _EstadoServicio(di), perfil, {}, alarm_manager=alarmas)
    return srv, alarmas


def test_pue08_con_las_dos_sin_confirmar_cerradas_y_se_despeja_sola():
    di = {"puerta_1_cerrada": 0, "puerta_2_cerrada": 0}
    srv, alarmas = _servicio(di)
    srv.update()
    srv.update()
    assert codigos_activados(alarmas) == [PUE_08]   # una sola activación
    di["puerta_2_cerrada"] = 1
    srv.update()
    srv.update()
    assert codigos_resueltos(alarmas) == [PUE_08]


@pytest.mark.parametrize("di", [
    {"puerta_1_cerrada": 1, "puerta_2_cerrada": 0},
    {"puerta_1_cerrada": 0},                        # sin dato de una: no decide
    {},
])
def test_pue08_no_se_activa_con_una_cerrada_o_sin_dato(di):
    srv, alarmas = _servicio(di)
    srv.update()
    assert codigos_activados(alarmas) == []


def test_pue08_no_aplica_en_equipos_de_una_puerta():
    srv, alarmas = _servicio({"puerta_1_cerrada": 0, "puerta_2_cerrada": 0}, puertas=1)
    srv.update()
    assert codigos_activados(alarmas) == []


def test_pue08_sin_gestor_de_alarmas_no_falla():
    srv = ServicioPuertas([], _EstadoServicio({"puerta_1_cerrada": 0, "puerta_2_cerrada": 0}),
                          MagicMock(door_count=2), {})
    srv.update()


# ─── PUE-06: puerta atrapada ─────────────────────────────────────────────────

def test_atrapamiento_al_cerrar_avisa_pue06():
    door, estado, alarmas = _puerta(DoorState.CERRANDO)
    estado.sensores_di["p1_atrap"] = 0              # NC: 0 = atrapada
    door.update()
    assert estado.get_door_state("Puerta 1") == DoorState.ATRAPADA
    assert activaciones(alarmas) == [(PUE_06, "Puerta 1", {"puerta": "Puerta 1"})]


def test_pue06_sigue_mientras_el_sensor_lea_atrapada_y_se_despeja_cuando_lee_normal():
    door, estado, alarmas = _puerta(DoorState.CERRANDO)
    estado.sensores_di["p1_atrap"] = 0
    door.update()                                   # → ATRAPADA (aviso)
    door.update()                                   # → ABIERTO (reapertura)
    assert estado.get_door_state("Puerta 1") == DoorState.ABIERTO
    door.update()
    assert PUE_06 not in codigos_resueltos(alarmas)  # p. ej. cable suelto: sigue
    estado.sensores_di["p1_atrap"] = 1
    door.update()
    assert codigos_resueltos(alarmas).count(PUE_06) == 1
    assert codigos_activados(alarmas) == [PUE_06]


# ─── cerrar desde ERROR ──────────────────────────────────────────────────────

def test_cerrar_desde_error_se_acepta():
    door, estado, _ = _puerta(DoorState.ERROR)
    door.timer_start = 123.0                        # resto de un movimiento anterior
    assert door.cmd_cerrar() == (True, "")
    assert estado.get_door_state("Puerta 1") == DoorState.CERRANDO
    assert door.timer_start is None                 # plazo nuevo


@pytest.mark.parametrize("estado_puerta", [
    DoorState.CERRADO, DoorState.CERRANDO, DoorState.ABRIENDO,
    DoorState.ATRAPADA, DoorState.DESCONOCIDO,
])
def test_cerrar_se_sigue_rechazando_en_los_demas_estados(estado_puerta):
    door, estado, _ = _puerta(estado_puerta)
    ok, motivo = door.cmd_cerrar()
    assert ok is False and motivo.codigo == "no_abierta"
    assert estado.get_door_state("Puerta 1") == estado_puerta


def test_cerrar_desde_error_con_atrapamiento_pasa_a_atrapada():
    door, estado, alarmas = _puerta(DoorState.ERROR)
    door.cmd_cerrar()
    estado.sensores_di["p1_atrap"] = 0
    door.update()
    assert estado.get_door_state("Puerta 1") == DoorState.ATRAPADA
    assert PUE_06 in codigos_activados(alarmas)


def test_cerrar_desde_error_sin_confirmar_cerrada_vuelve_a_error(monkeypatch):
    door, estado, alarmas = _puerta(DoorState.ERROR)
    estado.sensores_di["p1_cerrada"] = 1            # abierta y cerrada a la vez
    door.update()                                   # PUE-07 activo
    door.cmd_cerrar()
    door.update()                                   # arma el plazo
    assert estado.get_door_state("Puerta 1") == DoorState.CERRANDO
    assert PUE_07 in codigos_resueltos(alarmas)     # en movimiento: no está en ERROR
    ahora = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: ahora + 31)
    door.update()
    assert estado.get_door_state("Puerta 1") == DoorState.ERROR
    assert codigos_activados(alarmas) == [PUE_07, PUE_07]
