"""F0E (12-dic, pedido de Cristian Cubides): esterilización solo por F0,
letalidad mínima, migración de globals.F0 a criterio_fin y F0 en vivo."""

import math
from types import SimpleNamespace

import pytest

from autoclave.core.managers import catalogo_parametros as cp
from autoclave.core.managers.cycle_manager import _migrar_criterio_fin
from autoclave.core.runtime import progreso_ciclo
from autoclave.state_machine.cycle_phases.base_fase import FaseResult
from autoclave.ui_qml.domain import ciclo_en_curso as cec
from tests.test_esterilizacion_fase import _make_fase


def _fase_criterio(criterio, tiempo_max=30, lab=True, **kw):
    """Fase de esterilización con criterio_fin y tiempo_max_f0 (además de los
    parámetros de _make_fase)."""
    fase, estado, set_do = _make_fase(**kw)
    base = fase.cycle.get_param.side_effect

    def get_param(seccion, param, default=None):
        if param == "criterio_fin":
            return criterio
        if param == "tiempo_max_f0":
            return tiempo_max
        return base(seccion, param, default)

    fase.cycle.get_param.side_effect = get_param
    fase.cap = SimpleNamespace(has_liquid_sensor=lab)
    return fase, estado, set_do


# ── F0E-04: fin solo por F0 ────────────────────────────────────────────────

def test_solo_f0_completa_sin_cumplir_el_tiempo():
    fase, estado, set_do = _fase_criterio("solo_f0", tiempo_min=30, f0_objetivo=12.0)
    assert fase.update() == FaseResult.EN_CURSO
    estado.f0_exposicion = 12.0
    assert fase.update() == FaseResult.COMPLETADO
    set_do.vapor_camara_off.assert_called()


def test_solo_f0_no_completa_con_el_tiempo_cumplido_y_f0_pendiente():
    fase, estado, _ = _fase_criterio("solo_f0", tiempo_min=1, f0_objetivo=12.0,
                                     f0_acumulado_inicial=3.0)
    fase.update()
    fase._timer_fin -= 1000
    assert fase.update() == FaseResult.EN_CURSO


def test_solo_f0_decide_el_f0_de_exposicion_no_el_total():
    fase, estado, _ = _fase_criterio("solo_f0", f0_objetivo=12.0)
    fase.update()
    estado.f0_acumulado = 50.0          # total del ciclo: solo registro
    estado.f0_exposicion = 4.0
    assert fase.update() == FaseResult.EN_CURSO


def test_solo_f0_falla_al_vencer_tiempo_max_f0():
    fase, estado, _ = _fase_criterio("solo_f0", tiempo_max=30, tiempo_min=1, f0_objetivo=12.0)
    fase.update()
    fase._timer_timeout_max -= 30 * 60 + 1
    assert fase.update() == FaseResult.FALLO
    assert "30" in estado.motivo_fallo


def test_solo_f0_no_completa_con_referencia_fuera_de_banda():
    fase, estado, _ = _fase_criterio("solo_f0", f0_objetivo=12.0)
    fase.update()
    fase._ref_fuera = True
    estado.f0_exposicion = 20.0
    assert fase.update() == FaseResult.EN_CURSO


@pytest.mark.parametrize("valor", [math.nan, math.inf, None, True, "12"])
def test_solo_f0_con_f0_invalido_no_completa(valor):
    fase, estado, _ = _fase_criterio("solo_f0", f0_objetivo=12.0)
    fase.update()
    estado.f0_exposicion = valor
    assert fase.update() == FaseResult.EN_CURSO


def test_fuera_de_laboratorio_solo_f0_se_trata_como_tiempo():
    fase, estado, _ = _fase_criterio("solo_f0", lab=False, tiempo_min=1, f0_objetivo=12.0)
    fase.update()
    estado.f0_exposicion = 50.0
    assert fase.update() == FaseResult.EN_CURSO          # el tiempo manda
    fase._timer_fin -= 100
    assert fase.update() == FaseResult.COMPLETADO


def test_solo_f0_no_publica_restante_de_tiempo():
    fase, estado, _ = _fase_criterio("solo_f0", f0_objetivo=12.0)
    fase.update()
    assert estado.exposicion_restante_s is None


# ── F0E-01: criterio de fin y migración ────────────────────────────────────

def test_criterio_fin_deriva_de_f0_si_falta():
    assert cp.criterio_fin({"globals": {"F0": {"value": True}}}) == "tiempo_y_f0"
    assert cp.criterio_fin({"globals": {"F0": {"value": False}}}) == "tiempo"
    assert cp.criterio_fin({"globals": {"criterio_fin": {"value": "solo_f0"}}}) == "solo_f0"
    # valor desconocido: tiempo y F0 (exige los dos, falla cerrada)
    assert cp.criterio_fin({"globals": {"criterio_fin": {"value": "x"}}}) == "tiempo_y_f0"


@pytest.mark.parametrize("f0, esperado", [(True, "tiempo_y_f0"), (False, "tiempo")])
def test_migracion_reemplaza_f0_sin_cambiar_comportamiento(f0, esperado):
    params = {"globals": {"tipo_carga": {"value": "solido"},
                          "F0": {"value": f0, "type": "bool"},
                          "F0_objetivo": {"value": 12, "type": "float"},
                          "otro": {"value": 1}}}
    agregadas = []
    assert _migrar_criterio_fin(params, agregadas) is True
    g = params["globals"]
    assert "F0" not in g and g["criterio_fin"]["value"] == esperado
    assert g["criterio_fin"]["options"] == list(cp.CRITERIOS_FIN)
    assert g["tiempo_max_f0"]["value"] == cp.TIEMPO_MAX_F0_DEFECTO
    claves = list(g)
    assert claves.index("criterio_fin") == 1                       # en el lugar de F0
    assert claves.index("tiempo_max_f0") == claves.index("F0_objetivo") + 1
    assert agregadas
    # idempotente
    assert _migrar_criterio_fin(params, []) is False


# ── F0E-02: letalidad mínima ───────────────────────────────────────────────

def _params(criterio, objetivo, carga="solido", t_est=134, tmax=60):
    return {"globals": {"criterio_fin": {"value": criterio}, "F0_objetivo": {"value": objetivo},
                        "tiempo_max_f0": {"value": tmax}, "tipo_carga": {"value": carga}},
            "esterilizacion": {"temperatura_esterilizacion": {"value": t_est}}}


def test_criterio_tiempo_no_exige_letalidad():
    assert cp.errores_f0(_params("tiempo", 0)) == []


@pytest.mark.parametrize("carga, minimo", [("solido", 12.0), ("liquido", 8.0)])
def test_objetivo_minimo_por_tipo_de_carga(carga, minimo):
    assert cp.errores_f0(_params("tiempo_y_f0", minimo, carga)) == []
    errores = cp.errores_f0(_params("tiempo_y_f0", minimo - 0.5, carga))
    assert errores and cp.codigo_coherencia(errores) == cp.CODIGO_COHERENCIA_F0


def test_objetivo_ausente_se_rechaza():
    p = _params("solo_f0", None)
    assert cp.errores_f0(p)


def test_solo_f0_objetivo_inalcanzable_en_el_tope():
    # a 121,1 °C la letalidad es 1 min/min: 12 min de F0 no caben en 10 min
    assert cp.errores_f0(_params("solo_f0", 12, t_est=121.1, tmax=10))
    assert cp.errores_f0(_params("solo_f0", 12, t_est=121.1, tmax=12)) == []
    # la regla de alcanzabilidad no aplica a tiempo y F0 (su tope es 2 × tiempo)
    assert cp.errores_f0(_params("tiempo_y_f0", 12, t_est=121.1, tmax=10)) == []


def test_f0_alcanzable():
    assert cp.f0_alcanzable(121.1, 30) == pytest.approx(30.0)
    assert cp.f0_alcanzable(131.1, 30) == pytest.approx(300.0)
    assert cp.f0_alcanzable(None, 30) is None


def test_errores_coherencia_incluye_f0():
    errores = cp.errores_coherencia(_params("solo_f0", 5))
    assert any(e.startswith("Coherencia de F0") for e in errores)


# ── F0E-05: F0 en vivo ─────────────────────────────────────────────────────

class _Ciclo:
    def __init__(self, criterio, objetivo=12):
        self._v = {("globals", "criterio_fin"): criterio, ("globals", "F0_objetivo"): objetivo}

    def get_param(self, seccion, nombre, default=None):
        return self._v.get((seccion, nombre), default)


_LAB = SimpleNamespace(has_liquid_sensor=True)


def test_f0_ciclo_publica_total_y_exposicion_desde_el_inicio():
    estado = SimpleNamespace(f0_acumulado=0.4, f0_exposicion=0.0)
    d = progreso_ciclo.f0_ciclo(estado, _Ciclo("tiempo"), _LAB)
    assert d == {"total": 0.4, "exposicion": 0.0, "objetivo": None, "criterio": "tiempo"}
    d = progreso_ciclo.f0_ciclo(estado, _Ciclo("solo_f0"), _LAB)
    assert d["objetivo"] == 12 and d["criterio"] == "solo_f0"


def test_f0_ciclo_fuera_de_laboratorio_es_none():
    estado = SimpleNamespace(f0_acumulado=1.0, f0_exposicion=1.0)
    assert progreso_ciclo.f0_ciclo(estado, _Ciclo("tiempo"),
                                   SimpleNamespace(has_liquid_sensor=False)) is None


def test_texto_f0():
    assert cec.texto_f0({"total": 3.26, "exposicion": 1.0, "objetivo": None,
                         "criterio": "tiempo"}, "es") in ("3,3", "3.3")
    con_objetivo = cec.texto_f0({"total": 9.0, "exposicion": 4.5, "objetivo": 12,
                                 "criterio": "solo_f0"}, "es")
    assert "4" in con_objetivo and "12" in con_objetivo and "/" in con_objetivo
    assert cec.texto_f0(None, "es") == ""
    assert cec.texto_f0({"total": "x"}, "es") == ""
