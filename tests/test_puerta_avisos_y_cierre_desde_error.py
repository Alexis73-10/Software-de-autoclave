"""8-dic (pedido de Cristian Cubides, hilo «Cierre de puertas en el log").

Antes, una puerta atrapada o con sensores inconsistentes solo dejaba líneas en
el log y la pantalla no decía nada; y con una puerta en ERROR y la otra
abierta no había ninguna orden posible (abrir exige la otra cerrada; cerrar
solo desde ABIERTO). Aquí:
  - PUE-06 (atrapada) y PUE-07 (puerta en ERROR): avisos no bloqueantes que se
    despejan solos;
  - cerrar se acepta también desde ERROR, con el atrapamiento y el tope de
    tiempo del cierre normal.
"""
import time
from unittest.mock import MagicMock

import pytest

from autoclave.devices.puertas.advanced_door import AdvancedDoor
from autoclave.devices.puertas.enum_doors import DoorState
from autoclave.state_machine.alarms.catalogo import CATALOGO, PUE_06, PUE_07, Despeje, Nivel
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

@pytest.mark.parametrize("codigo", [PUE_06, PUE_07])
def test_avisos_no_bloquean_y_se_despejan_solos(codigo):
    d = CATALOGO[codigo]
    assert d.nivel is Nivel.AVISO
    assert d.bloquea_inicio is False
    assert d.despeje is Despeje.AUTOMATICO


# ─── PUE-07: puerta en ERROR ─────────────────────────────────────────────────

def test_sensores_abierta_y_cerrada_a_la_vez_avisan_pue07():
    door, estado, alarmas = _puerta(DoorState.ABIERTO)
    estado.sensores_di["p1_cerrada"] = 1            # abierta y cerrada a la vez
    door.update()
    assert estado.get_door_state("Puerta 1") == DoorState.ERROR
    assert activaciones(alarmas) == [(PUE_07, "Puerta 1", {"puerta": "Puerta 1"})]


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
