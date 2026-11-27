"""22-nov (pedido de Cristian Cubides): cada causa de fallo de fase lleva su motivo y
su «qué hacer»; textos sin nombres técnicos; CIC-09 y SEN-11 se quitan al
salir de CICLO."""
import json
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from autoclave.core.runtime import alarmas_i18n, motivos_fase
from autoclave.state_machine.alarms.alarm_manager import AlarmManager
from autoclave.state_machine.alarms.catalogo import CATALOGO
from autoclave.state_machine.cycle_phases import prevacio as prv
from autoclave.state_machine.cycle_phases.base_fase import FaseResult
from autoclave.state_machine.cycle_phases.precalentamiento import PrecalentamientoFase
from autoclave.state_machine.state_machine import StateMachine

I18N = Path(__file__).resolve().parents[1] / "src/autoclave/i18n"


def _params(valores):
    def get_param(*args, default=None, **_kw):
        return valores.get(args[-1], default)
    return get_param


# --- precalentamiento -------------------------------------------------------

def test_precalentamiento_timeout_deja_motivo_con_presiones():
    estado = MagicMock()
    estado.sensores_pres = {"pres_chaqueta": 50.0}
    cycle = MagicMock()
    cycle.get_param.side_effect = _params({"tiempo_precalentamiento": 1,
                                           "presion_precalentamiento": 200.0,
                                           "timeout_precalentamiento": 1})
    fase = PrecalentamientoFase(estado, MagicMock(), cycle, MagicMock(), MagicMock(), MagicMock())
    fase.reset()
    fase.update()
    fase._timer_timeout_fin -= 100
    assert fase.update() == FaseResult.FALLO
    assert motivos_fase.codigo_de(estado.motivo_fallo) == "pre_tiempo_limite"
    assert "200" in estado.motivo_fallo and "50" in estado.motivo_fallo


# --- prevacío ----------------------------------------------------------------

def _prevacio(paso, pres):
    estado = MagicMock()
    estado.sensores_pres = {"pres_camara": pres}
    cycle = MagicMock()
    cycle.get_param.side_effect = _params({"timeout_bajo": 4, "timeout_alto": 6,
                                           "presion_baja_pulso_a": 15,
                                           "presion_alta_pulso_a": 180})
    config = MagicMock()
    config.get.return_value = None
    cap = MagicMock()
    cap.has_vacuum = True
    fase = prv.PrevacioFase(estado, MagicMock(), cycle, config, MagicMock(), cap)
    fase.reset()
    fase._inicializado = True
    fase._tipo_idx = 0
    fase._conteo_tipo = 3
    fase._pulso_actual = 2
    fase._paso = paso
    fase._timeout_bajo_fin = time.monotonic() - 1
    fase._timeout_alto_fin = time.monotonic() - 1
    return fase, estado


def test_prevacio_sin_vacio_deja_motivo():
    fase, estado = _prevacio(prv._PASO_VACIO_BAJO, 60.0)
    assert fase.update() == FaseResult.FALLO
    assert motivos_fase.codigo_de(estado.motivo_fallo) == "prv_sin_vacio"
    assert "A 2/3" in estado.motivo_fallo and "4 min" in estado.motivo_fallo


def test_prevacio_vapor_que_no_sube_deja_motivo():
    fase, estado = _prevacio(prv._PASO_VAPOR_ALTO, 90.0)
    assert fase.update() == FaseResult.FALLO
    assert motivos_fase.codigo_de(estado.motivo_fallo) == "prv_sin_presion_alta"
    assert "vapor" in estado.motivo_fallo


# --- acción por causa -------------------------------------------------------

def _valores(codigo):
    return motivos_fase.a_valores(motivos_fase.motivo(codigo, pulso="A 1/3", minutos="5",
                                                      pres_objetivo=180.0, pres=90.0))


@pytest.mark.parametrize("codigo,motivo,palabra", [
    ("CIC-02", "prv_sin_presion_alta", "vapor"),
    ("CIC-02", "prv_sin_vacio", "bomba de vacío"),
    ("CIC-06", "sec_modo3_aire_alto", "filtro"),
    ("CIC-01", "pre_tiempo_limite", "válvula de vapor de chaqueta"),
])
def test_accion_por_causa(codigo, motivo, palabra):
    d = CATALOGO[codigo]
    valores = dict(_valores(motivo), motivo="x")
    assert palabra in alarmas_i18n.accion(d, valores)
    assert palabra in alarmas_i18n.textos(d, valores, "es")["accion"]
    assert alarmas_i18n.textos(d, valores, "en")["accion"] != d.accion


def test_prevacio_vapor_no_recomienda_la_bomba():
    d = CATALOGO["CIC-02"]
    valores = dict(_valores("prv_sin_presion_alta"), motivo="x")
    assert "bomba" not in alarmas_i18n.accion(d, valores)


def test_sin_motivo_conocido_queda_la_accion_general():
    d = CATALOGO["CIC-02"]
    assert alarmas_i18n.accion(d, {"motivo": "x"}) == d.accion
    assert alarmas_i18n.accion(d, {"motivo": "x", "motivo_codigo": "otro"}) == d.accion


def test_acciones_por_causa_iguales_en_es_y_en():
    es = json.loads((I18N / "es.json").read_text(encoding="utf-8"))["alarmas"]
    en = json.loads((I18N / "en.json").read_text(encoding="utf-8"))["alarmas"]
    for cod in ("CIC-01", "CIC-02", "CIC-03", "CIC-04", "CIC-05", "CIC-06"):
        claves_es = {k for k in es[cod] if k.startswith("accion_")}
        assert claves_es == {k for k in en[cod] if k.startswith("accion_")}
        for k in claves_es:
            assert k[len("accion_"):] in motivos_fase.CODIGOS, (cod, k)


# --- textos sin nombres técnicos ---------------------------------------------

@pytest.mark.parametrize("idioma", ["es", "en"])
def test_motivos_sin_nombres_tecnicos(idioma):
    textos = json.loads((I18N / f"{idioma}.json").read_text(encoding="utf-8"))["motivos_fase"]
    for k, v in textos.items():
        if isinstance(v, str):
            for prohibido in ("Tsat", "Psat", "ESTERILIZACION_TIMEOUT_F0", "T={", "P={"):
                assert prohibido not in v, (k, v)


# --- CIC-09 y SEN-11 al salir de CICLO -----------------------------------------

def test_avisos_del_ciclo_se_quitan_al_salir():
    am = AlarmManager()
    am.activar("CIC-09", origen="temp_ref", sensor="Referencia", temp=130.0,
               minimo=134.0, maximo=137.0)
    am.activar("SEN-11", origen="temp_ref", sensor="Referencia", fase="Esterilización")
    am.activar("SIS-05")
    sm = StateMachine.__new__(StateMachine)
    sm.alarm_manager = am
    sm._resolver_avisos_del_ciclo()
    assert [i.codigo for i in am.activas()] == ["SIS-05"]
