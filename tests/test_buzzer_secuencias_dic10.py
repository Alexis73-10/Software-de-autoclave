"""10-dic (pedido de Cristian): secuencias del buzzer más lentas.

Fallo/cancelación: 3 pitidos de 0,5 s con 0,5 s de silencio, una vez.
Fin de ciclo exitoso: un pitido largo de 2 s, una vez, al terminar COMPLETADO.
"""

from unittest.mock import MagicMock

from autoclave.devices.buzer import buzer as buzer_mod
from autoclave.devices.io.set_io import SetOutput
from autoclave.state_machine.states.ciclo import CicloResultado, CicloState


def test_beep_fallo_tres_pitidos_de_medio_segundo():
    encendidos = [d for v, d in buzer_mod.BEEP_FALLO if v]
    apagados = [d for v, d in buzer_mod.BEEP_FALLO if not v]
    assert encendidos == [0.5, 0.5, 0.5]
    assert apagados == [0.5, 0.5, 0.5]


def test_beep_fin_ciclo_un_pitido_largo():
    encendidos = [d for v, d in buzer_mod.BEEP_FIN_CICLO if v]
    assert encendidos == [2.0]


def test_set_output_buzer_fin_ciclo_una_vez():
    set_do = SetOutput.__new__(SetOutput)
    set_do.buzer = MagicMock()
    SetOutput.buzer_fin_ciclo(set_do)
    set_do.buzer.play.assert_called_once_with(buzer_mod.BEEP_FIN_CICLO, repeticiones=1)


def test_marcar_completado_pide_el_pitido_de_fin():
    ciclo = CicloState.__new__(CicloState)
    ciclo.estado = MagicMock()
    ciclo.set_do = MagicMock()
    ciclo._resultado_pendiente = None
    CicloState._marcar_completado(ciclo)
    assert ciclo.estado.fase_ciclo == "COMPLETADO"
    assert ciclo._resultado_pendiente == CicloResultado.COMPLETADO
    ciclo.set_do.buzer_fin_ciclo.assert_called_once_with()


def test_error_del_buzzer_no_impide_completar():
    ciclo = CicloState.__new__(CicloState)
    ciclo.estado = MagicMock()
    ciclo.set_do = MagicMock()
    ciclo.set_do.buzer_fin_ciclo.side_effect = RuntimeError("enlace caído")
    ciclo._resultado_pendiente = None
    CicloState._marcar_completado(ciclo)
    assert ciclo._resultado_pendiente == CicloResultado.COMPLETADO
