"""AIS-REC (10-dic, decisión de Cristian Cubides): la repetición de
aislamientos de cámara por sobrepresión ya no hace fallar el ciclo (CIC-16
retirado). El aislamiento solo corta el vapor; el total va al log y al pie del
ticket/PDF. CIC-15 (aislamiento sostenido) se conserva."""
import json
from pathlib import Path

import pytest

from autoclave import i18n
from autoclave.services.domain.logging import ticket_formatter as tf
from autoclave.state_machine.cycle_phases import aislamiento_camara as ac

pytestmark = pytest.mark.req("REQ-140")

RAIZ = Path(__file__).resolve().parents[1] / "src" / "autoclave"


def test_misma_clave_en_la_fase_y_en_el_ticket():
    assert ac.CLAVE_TICKET_AISLAMIENTOS == tf.CLAVE_AISLAMIENTOS_CAMARA


@pytest.mark.parametrize("idioma, esperado", [("es", "Aislamientos de cámara: 7"),
                                              ("en", "Chamber isolations: 7")])
def test_linea_del_pie(idioma, esperado):
    pie = tf.format_footer("COMPLETADO", "2026-12-10T10:00:00",
                           avisos=[{"clave": tf.CLAVE_AISLAMIENTOS_CAMARA, "cantidad": 7}],
                           p=tf.Presentacion(idioma=idioma))
    assert esperado in pie.split("\n")
    assert "Aviso" not in pie and "Notice" not in pie


@pytest.mark.parametrize("cantidad", [None, "7", True, 7.5])
def test_cantidad_ilegible_no_lanza(cantidad):
    pie = tf.format_footer("COMPLETADO", "2026-12-10T10:00:00",
                           avisos=[{"clave": tf.CLAVE_AISLAMIENTOS_CAMARA, "cantidad": cantidad}],
                           p=tf.Presentacion(idioma="es"))
    assert "Aislamientos de cámara: ---" in pie.split("\n")


def test_textos_y_parametros_retirados():
    for idioma in ("es", "en"):
        assert i18n.existe("ticket_ciclo.aislamientos_camara", idioma)
        datos = json.loads((RAIZ / "i18n" / f"{idioma}.json").read_text(encoding="utf-8"))
        for seccion in ("parametros_equipo", "parametros_equipo_desc"):
            assert "max_aislamientos_camara" not in datos[seccion]
            assert "ventana_aislamientos_camara" not in datos[seccion]
            assert "timeout_aislamiento_camara" in datos[seccion]      # CIC-15 sigue
        # el texto de CIC-16 se conserva para el historial
        assert i18n.existe("alarmas.CIC-16.titulo", idioma) or "CIC-16" in datos.get("alarmas", {})
