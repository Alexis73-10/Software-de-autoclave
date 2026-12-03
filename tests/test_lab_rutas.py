"""LAB (2-dic): rutas /laboratorio/* y unidades de laboratorio en
POST /cycle/start (el inicio nunca falla ni espera por el laboratorio)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from autoclave.core.runtime.laboratorio import configuracion as cfg
from autoclave.core.runtime.laboratorio.cola import ColaLaboratorio
from autoclave.core.runtime.laboratorio.servicio import ServicioLaboratorio
from autoclave.services.domain.logging.db_manager import DbManager
from tests.helpers.backend_doble import cabecera, cargar_servidor, modulo_backend
from tests.helpers.laboratorio_falso import ServidorLaboratorioFalso

pytestmark = pytest.mark.req("REQ-133")

TOKEN = "lab_secreto_de_prueba_123"


@pytest.fixture
def api(monkeypatch, tmp_path):
    db = DbManager(tmp_path / "t.db")
    ctx = MagicMock()
    ctx.db = db
    ctx.sin_base_de_datos = False
    ctx.control_loop.bloqueo_configuracion = None
    ctx.control_loop.apagando = False
    ctx.control_loop.test_mode_active = False
    ctx.control_loop.salidas_sin_confirmar_pendiente = False
    ctx.control_loop.cycle.danado = []
    ctx.control_loop.cycle.id = "prog1"
    # 3-dic: /cycle/start exige un programa seleccionable (es_seleccionable)
    ctx.control_loop.cycle.source = "user"
    ctx.control_loop.cycle.number = 11
    ctx.control_loop.cycle.habilitado = True
    ctx.control_loop.cycle.parameters = {"globals": {}}
    ctx.control_loop.cycle.get_param.side_effect = lambda *a, default=None: default
    ctx.estado = SimpleNamespace(
        get_flag=lambda f: f == "LISTO_PARA_CICLO", set_flag=MagicMock(), operador_inicio="",
        carga_inicio=None, sensores_pres={"pres_camara": 101.0, "pres_chaqueta": 300.0})
    ctx.cap.has_liquids = True
    srv, _ = cargar_servidor(ctx)
    monkeypatch.setattr(modulo_backend("rutas.ciclo").sc, "verificar_inicio", lambda *a: None)
    monkeypatch.setattr(modulo_backend("rutas.ciclo"), "_rechazo_salidas_pendientes", lambda: None)
    yield TestClient(srv.app), ctx, srv
    db.close()


def _inicio_marcado(ctx) -> bool:
    return ("START_CICLO", True) in [c.args for c in ctx.estado.set_flag.call_args_list]


def test_inicio_pasa_las_unidades_al_servicio(api):
    client, ctx, srv = api
    r = client.post("/cycle/start", json={"laboratorio": {"unidades": ["LV-00000018"]}},
                    headers=cabecera(srv, "operador"))
    assert r.status_code == 200 and _inicio_marcado(ctx)
    ctx.laboratorio.registrar_inicio.assert_called_once_with(["LV-00000018"])


def test_inicio_sin_laboratorio_no_lo_toca(api):
    client, ctx, srv = api
    r = client.post("/cycle/start", json={}, headers=cabecera(srv, "operador"))
    assert r.status_code == 200
    ctx.laboratorio.registrar_inicio.assert_not_called()


def test_inicio_con_servicio_roto_inicia_igual(api):
    client, ctx, srv = api
    ctx.laboratorio.registrar_inicio.side_effect = RuntimeError("cola rota")
    r = client.post("/cycle/start", json={"laboratorio": {"unidades": ["LV-00000018"]}},
                    headers=cabecera(srv, "operador"))
    assert r.status_code == 200 and _inicio_marcado(ctx)


def test_inicio_rechazado_no_registra_unidades(api):
    client, ctx, srv = api
    ctx.estado.get_flag = lambda f: False                  # no listo
    r = client.post("/cycle/start", json={"laboratorio": {"unidades": ["LV-00000018"]}},
                    headers=cabecera(srv, "operador"))
    assert r.status_code == 409
    ctx.laboratorio.registrar_inicio.assert_not_called()


def test_inicio_con_servidor_caido_no_espera(api, tmp_path):
    """Con el servicio real y sin servidor, el inicio responde sin hablar
    con la red (el envío lo hace el trabajador)."""
    client, ctx, srv = api
    config = cfg.desde_dict({"habilitado": True, "url": "http://127.0.0.1:9", "equipo": "AC-01",
                             "token": TOKEN, "prefijos": ["LV"]})
    ctx.laboratorio = ServicioLaboratorio(config, ColaLaboratorio(tmp_path / "e.json"),
                                          obtener_db=lambda: ctx.db)
    r = client.post("/cycle/start", json={"laboratorio": {"unidades": ["LV-00000018"]}},
                    headers=cabecera(srv, "operador"))
    assert r.status_code == 200 and _inicio_marcado(ctx)
    assert ctx.laboratorio._pendiente is not None


def test_estado_y_verificar_deshabilitado(api, tmp_path):
    client, ctx, srv = api
    ctx.laboratorio = ServicioLaboratorio(cfg.DESHABILITADO, ColaLaboratorio(tmp_path / "e.json"),
                                          obtener_db=lambda: None)
    assert client.get("/laboratorio/estado").json()["habilitado"] is False
    r = client.post("/laboratorio/verificar", json={"identificador": "LV-00000018"})
    assert r.status_code == 409 and r.json()["codigo"] == "laboratorio_deshabilitado"


def test_verificar_contra_servidor_y_estado_sin_token(api, tmp_path):
    client, ctx, srv = api
    falso = ServidorLaboratorioFalso()
    try:
        falso.respuestas[("POST", "/api/v1/autoclave/verificar")] = (
            200, {"identificador": "LV-00000018", "resultado": "ok", "mensaje": "Unidad",
                  "advertencias": ["sin_llenado"]})
        config = cfg.desde_dict({"habilitado": True, "url": falso.url, "equipo": "AC-01",
                                 "token": TOKEN, "prefijos": ["LV"]})
        ctx.laboratorio = ServicioLaboratorio(config, ColaLaboratorio(tmp_path / "e.json"),
                                              obtener_db=lambda: None)
        r = client.post("/laboratorio/verificar",
                        json={"identificador": "lv-00000018", "borrador_id": "b-9"})
        assert r.status_code == 200
        assert r.json()["resultado"] == "ok" and r.json()["advertencias"] == ["sin_llenado"]
        assert falso.peticiones[0]["cuerpo"]["ciclo_borrador_id"] == "b-9"
        estado = client.get("/laboratorio/estado")
        assert estado.json()["conectado"] is True and estado.json()["prefijos"] == ["LV"]
        assert TOKEN not in estado.text and TOKEN not in r.text
    finally:
        falso.cerrar()
