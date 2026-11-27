"""22-nov (pedido de Cristian Cubides): la fila NO ABRIR se oculta con el ciclo en
curso (sin resultado) y reaparece con el resultado. Solo presentación."""
import re
from pathlib import Path

import pytest

from autoclave.ui_qml.bridge.ui_bridge import (FASES_CICLO_EN_CURSO, UiBridge,
                                               ciclo_en_curso)


@pytest.mark.parametrize("fase", sorted(FASES_CICLO_EN_CURSO))
def test_fases_de_proceso_ocultan(fase):
    assert ciclo_en_curso("CICLO", fase) is True


@pytest.mark.parametrize("fase", ["COMPLETADO", "FALLO_ESTERILIZACION", "CANCELADO",
                                  "SENSOR_AUSENTE", "EMERGENCIA", "FALLO_CONEXION",
                                  "", None, "FASE_NUEVA"])
def test_con_resultado_o_desconocida_se_muestra(fase):
    assert ciclo_en_curso("CICLO", fase) is False


@pytest.mark.parametrize("estado", ["PREPARADO", "PREPARACION", "FALLA", "", None])
def test_fuera_de_ciclo_se_muestra(estado):
    assert ciclo_en_curso(estado, "ESTERILIZACION") is False


def test_seguridad_solo_true_estricto():
    assert UiBridge._seguridad_de({"ciclo_en_curso": True})["ciclo_en_curso"] is True
    assert UiBridge._seguridad_de({"ciclo_en_curso": 1})["ciclo_en_curso"] is False
    assert UiBridge._seguridad_de({})["ciclo_en_curso"] is False
    # no_abrir del backend no cambia (falla cerrada)
    assert UiBridge._seguridad_de({"ciclo_en_curso": True})["no_abrir"] is True


def test_qml_condiciona_la_fila():
    qml = (Path(__file__).resolve().parents[1] / "src/autoclave/ui_qml/qml/Componentes"
           / "SeccionEstadoSeguro.qml").read_text(encoding="utf-8")
    m = re.search(r"readonly property bool noAbrir:(.*?)\n\s*readonly", qml, re.S)
    assert m and "cicloEnCurso" in m.group(1)
