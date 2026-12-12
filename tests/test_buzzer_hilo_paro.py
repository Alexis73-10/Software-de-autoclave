"""Ajuste 27-nov: buzzer con hilo propio, latido del lazo y paro de emergencia.

Causas corregidas (informe docs/informes/buzzer_paro/R_informe.md):
1. el patrón solo avanzaba con el tick de 0,5 s (pasos de 50 ms a 0,8 s);
2. el ALL_OFF del paro (cada 1 s) apagaba el buzzer;
3. en CICLO el paro no pedía el patrón de emergencia;
4. buzer_off() en cada tick de PREPARACION/PREPARADO cortaba otros patrones.
"""

import threading
import time
from unittest.mock import MagicMock

import pytest

from autoclave.core.runtime.status import EstadoAutoclave
from autoclave.devices.buzer import buzer as buzer_mod
from autoclave.devices.io.set_io import SetOutput
from autoclave.state_machine.machine.enum_global import GlobalState

BUZZER = EstadoAutoclave.map_do["buzer_alarma"] + 1


class _Registro:
    def __init__(self):
        self.eventos = []
        self.lock = threading.Lock()

    def on(self):
        with self.lock:
            self.eventos.append((time.monotonic(), True))

    def off(self):
        with self.lock:
            self.eventos.append((time.monotonic(), False))

    def tramos_on(self):
        """Duración de cada tramo encendido."""
        tramos, desde = [], None
        for t, v in self.eventos:
            if v and desde is None:
                desde = t
            elif not v and desde is not None:
                tramos.append(t - desde)
                desde = None
        return tramos


def _con_latido(player, segundos, cada=0.5):
    fin = time.monotonic() + segundos
    while time.monotonic() < fin:
        player.update()
        time.sleep(cada)


def test_hilo_reproduce_los_tiempos_de_beep_fallo():
    reg = _Registro()
    p = buzer_mod.BuzzerPlayer(reg.on, reg.off)
    p.iniciar_hilo()
    try:
        p.update()
        p.play(buzer_mod.BEEP_FALLO, repeticiones=1)
        _con_latido(p, 3.4, cada=0.5)       # tick real del lazo: 0,5 s
    finally:
        p.detener_hilo()
    tramos = reg.tramos_on()
    assert len(tramos) == 3, reg.eventos
    # 10-dic: 3 pitidos de 0,5 s (antes 0,25 / 0,25 / 0,8)
    for medido, esperado in zip(tramos, (0.5, 0.5, 0.5)):
        assert abs(medido - esperado) < 0.06, tramos
    assert p.activo is False


def test_hilo_repite_la_emergencia_sin_fin_y_con_sus_4_pitidos():
    reg = _Registro()
    p = buzer_mod.BuzzerPlayer(reg.on, reg.off)
    p.iniciar_hilo()
    try:
        p.update()
        p.play(buzer_mod.BEEP_EMERGENCY, repeticiones=None)
        _con_latido(p, 1.2, cada=0.5)       # ~2 vueltas de 0,55 s
        assert p.activo is True             # sin fin
    finally:
        p.detener_hilo()
    assert len(reg.tramos_on()) >= 7       # 4 por vuelta


def test_sin_latido_el_hilo_no_enciende_y_apaga(monkeypatch):
    monkeypatch.setattr(buzer_mod, "MARGEN_LATIDO_S", 0.2)
    reg = _Registro()
    p = buzer_mod.BuzzerPlayer(reg.on, reg.off)
    p.iniciar_hilo()
    try:
        p.update()
        p.play([(1, 5.0), (0, 0.1)], repeticiones=None)
        assert reg.eventos[-1][1] is True
        time.sleep(0.5)                     # sin latido: lazo colgado
        assert reg.eventos[-1][1] is False
        n = len(reg.eventos)
        time.sleep(0.2)
        assert len(reg.eventos) == n        # no vuelve a encender ni repite
    finally:
        p.detener_hilo()


def test_detener_si_solo_detiene_ese_patron():
    reg = _Registro()
    p = buzer_mod.BuzzerPlayer(reg.on, reg.off)
    p.play(buzer_mod.BEEP_FALLO)
    p.detener_si(buzer_mod.BEEP_EMERGENCY)
    assert p.activo is True
    p.detener_si(buzer_mod.BEEP_FALLO)
    assert p.activo is False


def _setdo():
    estado = MagicMock()
    estado.salidas_do = {"vapor_chaqueta": 0, "buzer_alarma": 0}
    estado.get_flag.return_value = False
    io = MagicMock()
    ordenes = []
    io.all_off.side_effect = lambda *a, **k: ordenes.append("ALL_OFF") or True
    io.set_output.side_effect = lambda c, v: ordenes.append((c, v)) or True
    return SetOutput(io, estado), io, ordenes


def test_all_off_reafirma_el_buzzer_que_estaba_sonando():
    setdo, io, ordenes = _setdo()
    setdo.buzer.update()                    # latido
    setdo.buzer.play([(1, 5.0), (0, 0.1)], repeticiones=None)
    assert ordenes[-1] == (BUZZER, True)
    setdo.reset_all_outputs()
    assert ordenes[-2:] == ["ALL_OFF", (BUZZER, True)]


def test_all_off_sin_patron_no_enciende_el_buzzer():
    setdo, io, ordenes = _setdo()
    setdo.buzer.update()
    setdo.reset_all_outputs()
    assert ordenes == ["ALL_OFF"]


def test_el_hilo_no_escribe_durante_el_all_off():
    setdo, io, ordenes = _setdo()
    durante = []

    def all_off(*a, **k):
        n = len(ordenes)
        time.sleep(0.3)                     # confirmación lenta del ALL_OFF
        durante.extend(ordenes[n:])
        ordenes.append("ALL_OFF")
        return True

    io.all_off.side_effect = all_off
    setdo.buzer.iniciar_hilo()
    try:
        setdo.buzer.update()
        setdo.buzer_emergencia()
        setdo.reset_all_outputs()
    finally:
        setdo.buzer.detener_hilo()
    assert durante == []


def test_buzzer_no_pasa_por_el_bloqueo_del_paro():
    setdo, io, ordenes = _setdo()
    setdo._paro_bloquea = MagicMock(side_effect=AssertionError("no debe consultarse"))
    setdo.buzer_on()
    assert ordenes == [(BUZZER, True)]


def test_buzzer_reasignado_sin_verificar_no_enciende():
    setdo, io, ordenes = _setdo()
    setdo.inhibidas = {"buzer_alarma"}
    setdo.buzer_on()
    assert ordenes == [(BUZZER, False)]


# ── ControlLoop: emergencia decidida en el lazo, también en CICLO ──────────

def _loop(paro, real, maquina):
    from autoclave.services.domain.loop.control_loop import ControlLoop
    loop = ControlLoop.__new__(ControlLoop)
    loop.estado = MagicMock()
    loop.estado.get_flag.side_effect = {"PARO_EMERGENCIA": paro, "PARO_REAL": real}.get
    loop.estado.get_machine_state.return_value = maquina
    loop.set_do = MagicMock()
    return loop


@pytest.mark.parametrize("maquina", [GlobalState.CICLO, GlobalState.PREPARADO,
                                     GlobalState.PREPARACION, GlobalState.FALLA])
def test_paro_real_suena_en_todo_estado_incluido_ciclo(maquina):
    loop = _loop(True, True, maquina)
    loop._patron_emergencia()
    loop.set_do.buzer_emergencia.assert_called_once()
    loop.set_do.buzer_emergencia_off.assert_not_called()


def test_paro_sin_datos_en_ciclo_no_suena():
    loop = _loop(True, False, GlobalState.CICLO)
    loop._patron_emergencia()
    loop.set_do.buzer_emergencia.assert_not_called()


def test_paro_sin_datos_fuera_de_ciclo_suena_como_antes():
    loop = _loop(True, False, GlobalState.PREPARADO)
    loop._patron_emergencia()
    loop.set_do.buzer_emergencia.assert_called_once()


def test_paro_soltado_detiene_solo_la_emergencia():
    loop = _loop(False, False, GlobalState.PREPARADO)
    loop._patron_emergencia()
    loop.set_do.buzer_emergencia_off.assert_called_once()
    loop.set_do.buzer_off.assert_not_called()


@pytest.mark.parametrize("modulo,clase", [
    ("autoclave.state_machine.states.preparacion", "preparacion_state"),
    ("autoclave.state_machine.states.preparado", "preparado_state"),
])
def test_sin_paro_los_estados_no_apagan_el_buzzer_cada_tick(modulo, clase):
    import importlib
    estado = MagicMock()
    estado.get_flag.return_value = False
    set_do = MagicMock()
    cls = getattr(importlib.import_module(modulo), clase)
    st = cls(MagicMock(), estado, set_do, MagicMock(), MagicMock())
    try:
        st.run()
    except Exception:
        pass        # el resto del estado no importa aquí
    set_do.buzer_off.assert_not_called()


# ── revisión de seguridad ───────────────────────────────────────────────────

def test_detener_hilo_calla_el_buzzer_y_olvida_el_patron():
    reg = _Registro()
    p = buzer_mod.BuzzerPlayer(reg.on, reg.off)
    p.iniciar_hilo()
    p.update()
    p.play([(1, 5.0), (0, 0.1)], repeticiones=None)
    p.detener_hilo()
    assert p.activo is False and reg.eventos[-1][1] is False
    assert p._hilo is None


def test_iniciar_apagado_detiene_el_buzzer_antes_del_all_off():
    from autoclave.services.domain.loop.control_loop import ControlLoop
    loop = ControlLoop.__new__(ControlLoop)
    orden = []
    loop._sm_lock = threading.RLock()
    loop._running = threading.Event()
    loop.estado = MagicMock()
    loop.set_do = MagicMock()
    loop.set_do.buzer.detener_hilo.side_effect = lambda: orden.append("buzzer")
    loop.link = MagicMock()
    loop.link.all_off.side_effect = lambda *a, **k: orden.append("ALL_OFF")
    loop._anotar_todo_apagado = lambda: None
    loop.iniciar_apagado()
    assert orden == ["buzzer", "ALL_OFF"]


def test_buzzer_en_canal_de_fuente_ausente_no_enciende():
    setdo, io, ordenes = _setdo()
    setdo._canales_bloqueados = {BUZZER}
    setdo.buzer_on()
    assert ordenes == [(BUZZER, False)]
