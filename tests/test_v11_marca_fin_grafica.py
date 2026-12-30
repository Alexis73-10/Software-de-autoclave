# tests/test_v11_marca_fin_grafica.py
#
# MFG (1.1): instante del fallo, la cancelación o el paro para la marca de la
# gráfica (AcumuladorGrafica.terminacion), sus puentes y la consigna del PDF.

import pytest

from autoclave.ui_qml.domain.ciclo_en_curso import AcumuladorGrafica
from autoclave.ui_qml.domain.consignas import consigna_esterilizacion
from tests.test_cycle_logger_grafica import _avanzar, _iniciar, entorno  # noqa: F401  (fixture)


def _respuesta(fases, ciclo=1, desde=1):
    from autoclave.core.runtime.progreso_ciclo import fase_ui
    return {"ciclo_db_id": ciclo, "lecturas": [
        {"id": desde + i, "t_s": 60.0 * (desde - 1 + i), "fase": f, "fase_ui": fase_ui(f),
         "temp_camara": 100.0, "temp_ref": 99.0, "pres_camara": 200.0} for i, f in enumerate(fases)]}


def _terminacion(fases, resultado=None):
    a = AcumuladorGrafica()
    a.incorporar(_respuesta(fases))
    return a.terminacion(resultado)


@pytest.mark.parametrize("cierre, tipo", [
    ("FALLO_ESTERILIZACION", "fallo"), ("SENSOR_AUSENTE", "fallo"), ("FALLO_CONEXION", "fallo"),
    ("EMERGENCIA", "emergencia"), ("CANCELADO", "cancelado")])
def test_corte_en_la_primera_muestra_del_cierre(cierre, tipo):
    assert _terminacion(["CALENTAMIENTO", "ESTERILIZACION", cierre, cierre]) == {"min": 2.0, "tipo": tipo}


@pytest.mark.parametrize("fases, resultado", [
    (["CALENTAMIENTO", "ESTERILIZACION"], None),             # en marcha
    (["SECADO", "COMPLETADO", "COMPLETADO"], "COMPLETADO"),
    (["SECADO"], "COMPLETADO"),
    (["SECADO"], "INTERRUMPIDO"), (["SECADO"], "DESCONOCIDO"), (["SECADO"], ""),
    (["COMPLETADO", "EMERGENCIA"], "COMPLETADO"),            # paro tras un ciclo completado
    ([], "FALLO_SECADO")])
def test_sin_marca(fases, resultado):
    assert _terminacion(fases, resultado) == {}


def test_sin_muestras_posteriores_usa_la_ultima_y_el_resultado_guardado():
    assert _terminacion(["PRE_VACIO", "CALENTAMIENTO"], "CANCELADO") == {"min": 1.0, "tipo": "cancelado"}


def test_las_fases_retiradas_no_son_un_cierre():
    assert _terminacion(["PURGA", "CALENTAMIENTO", "ESTABILIZACION"]) == {}
    assert _terminacion(["PURGA", "PURGA"], "FALLO") == {"min": 1.0, "tipo": "fallo"}


def test_un_cierre_seguido_de_una_fase_no_cuenta():
    assert _terminacion(["OTRA", "CALENTAMIENTO", "CANCELADO"]) == {"min": 2.0, "tipo": "cancelado"}


def test_lectura_incremental_y_cambio_de_ciclo():
    a = AcumuladorGrafica()
    a.incorporar(_respuesta(["ESTERILIZACION"]))
    assert a.terminacion() == {}
    a.incorporar(_respuesta(["CANCELADO"], desde=2))
    a.incorporar(_respuesta(["CANCELADO"], desde=3))
    assert a.terminacion() == {"min": 1.0, "tipo": "cancelado"}
    a.incorporar(_respuesta(["CALENTAMIENTO"], ciclo=2))
    assert a.terminacion() == {}


@pytest.mark.parametrize("cierre", ["CANCELADO", "FALLO_CALENTAMIENTO", "EMERGENCIA"])
def test_coincide_con_el_fin_de_fase_del_cycle_logger(entorno, cierre):
    """CycleLogger y base reales: la marca frente a ciclo_fases.fin_s (2 s)."""
    db, estado, reloj, logger = entorno
    _iniciar(estado, logger)
    _avanzar(reloj, logger, 5.0)
    estado.fase_ciclo = "CALENTAMIENTO"
    _avanzar(reloj, logger, 7.5)
    estado.fase_ciclo = cierre
    _avanzar(reloj, logger, 6.0)
    ciclo = logger.ciclo_id_pantalla
    a = AcumuladorGrafica()
    a.incorporar({"ciclo_db_id": ciclo, "lecturas": [dict(f) for f in db.get_lecturas_grafica(ciclo)]})
    marca = a.terminacion()
    fin = [f for f in db.get_fases_ciclo(ciclo)][-1]["fin_s"]
    assert fin is not None and abs(marca["min"] * 60 - fin) <= 2.0
    assert marca["min"] < a.datos()["t_min"][-1]     # hay curva después del corte


def test_consigna_termina_en_el_corte():
    fases = [{"clave": "calentamiento", "inicioMin": 0.0}, {"clave": "esterilizacion", "inicioMin": 10.0}]
    assert consigna_esterilizacion(134, fases, 30.0)["hasta_min"] == 30.0
    assert consigna_esterilizacion(134, fases, 30.0, 14.0)["hasta_min"] == 14.0
    fases.append({"clave": "descompresion", "inicioMin": 12.0})
    assert consigna_esterilizacion(134, fases, 30.0, 14.0)["hasta_min"] == 12.0


def test_puentes_publican_la_marca():
    pytest.importorskip("PySide6")
    from unittest.mock import MagicMock
    from PySide6.QtCore import QCoreApplication
    from autoclave.ui_qml.bridge.ciclos_historial import CiclosHistorial
    from autoclave.ui_qml.bridge.progreso_ciclo import ProgresoCiclo
    from autoclave.ui_qml.bridge.resumen_sistema import ResumenSistema
    app = QCoreApplication.instance() or QCoreApplication([])  # noqa: F841
    backend = MagicMock()
    curva = _respuesta(["ESTERILIZACION", "CANCELADO", "CANCELADO"])
    marca = {"min": 1.0, "tipo": "cancelado"}

    def get(ruta, params=None):
        return {"/cycle/summary": {"ultimo_ciclo": {"id": 1, "resultado": "CANCELADO"}},
                "/cycle/current/progress": {"activo": True, "ciclo_db_id": 1, "fases": []},
                "/maintenance": {}}.get(ruta, curva)
    backend.get.side_effect = get

    h = CiclosHistorial(backend, ejecutar=lambda t: t())
    h.cargarGrafica(1)
    assert h.terminacionGrafica == marca
    h.limpiarGrafica()
    assert h.terminacionGrafica == {}

    r = ResumenSistema(backend, ejecutar=lambda t: t())
    r.consultar()
    r.cargarGraficaUltimo()
    assert r.terminacionGraficaUltimo == marca

    p = ProgresoCiclo(backend, ejecutar=lambda t: t(), iniciar=False)
    p.activo = True
    p.refrescar()
    assert p.terminacionGrafica == marca

    # sin muestras posteriores: el resultado guardado de la fila elegida
    curva = _respuesta(["ESTERILIZACION", "ESTERILIZACION"])
    h.cargarGrafica(1, "FALLO_ESTERILIZACION")
    assert h.terminacionGrafica == {"min": 1.0, "tipo": "fallo"}
    h.cargarGrafica(1, "INTERRUMPIDO")
    assert h.terminacionGrafica == {}
