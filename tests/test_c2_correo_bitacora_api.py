# tests/test_c2_correo_bitacora_api.py
#
# C2 (tanda 7), adaptado a COR (3-dic, API de Brevo): POST /email/sent deja
# en audit_log cada envío de correo del Historial/Reportes (direcciones,
# código del resultado de Brevo y messageId, sin la clave): `correo_enviado`
# si se envió, `correo_fallido` si no. El Menú Principal envía sin sesión: el
# registro se acepta sin token (el backend solo escucha en 127.0.0.1) y, si
# hay sesión, la anota. El correo de prueba usa el mismo camino de envío.

from unittest.mock import MagicMock

import pytest

from autoclave.core.runtime.config_correo_equipo import ConfigCorreoEquipo
from tests.helpers.backend_doble import modulo_backend


@pytest.fixture
def api(tmp_path):
    from fastapi.testclient import TestClient
    from autoclave.services.domain.logging.db_manager import DbManager
    from autoclave.state_machine.machine.enum_global import GlobalState
    from tests.helpers.backend_doble import cabecera, cargar_servidor
    ctx = MagicMock()
    ctx.db = DbManager(db_path=tmp_path / "t.db")
    ctx.sin_base_de_datos = False
    ctx.config_correo_equipo = ConfigCorreoEquipo(tmp_path / "ce.json", semilla=lambda: [])
    srv, _ = cargar_servidor(ctx)
    ctx.estado.get_machine_state.return_value = GlobalState.PREPARADO
    yield TestClient(srv.app), srv, ctx, cabecera
    ctx.db.close()


_CUERPO = {"tipo": "ciclos", "destinatarios": ["juan@gmail.com", "mant@x.com"],
           "manuales": ["juan@gmail.com"], "ciclos": [12],
           "resultado": "enviado", "message_id": "<abc@smtp-relay.mailin.fr>"}


def test_registra_el_envio_sin_sesion(api):
    client, srv, ctx, cab = api
    r = client.post("/email/sent", json=_CUERPO)
    assert r.status_code == 200 and r.json() == {"ok": True}
    fila = ctx.db.get_auditoria(evento="correo_enviado")[0]
    assert fila["usuario"] == "" and fila["entidad"] == "/email/sent"
    d = fila["detalle"]
    assert d["destinatarios"] == ["juan@gmail.com", "mant@x.com"]
    assert d["manuales"] == ["juan@gmail.com"] and d["resultado"] == "enviado"
    assert d["message_id"] == "<abc@smtp-relay.mailin.fr>"
    assert d["tipo"] == "ciclos" and d["ciclos"] == [12]
    assert ctx.db.get_auditoria(evento="correo_fallido") == []
    # lo que muestra la pantalla de Bitácora ({nuevo}): resultado y direcciones
    from autoclave.core.runtime import bitacora
    nuevo = bitacora.presentar(fila, {}, {})["nuevo"]
    assert "enviado" in nuevo and "juan@gmail.com" in nuevo and "mant@x.com" in nuevo


@pytest.mark.parametrize("codigo", ["sin_red", "clave_invalida", "rechazado", "limite",
                                    "proveedor", "adjunto_grande", "sin_clave"])
def test_envio_no_enviado_queda_como_correo_fallido(api, codigo):
    client, srv, ctx, cab = api
    r = client.post("/email/sent", json={**_CUERPO, "resultado": codigo, "message_id": None})
    assert r.status_code == 200
    assert ctx.db.get_auditoria(evento="correo_enviado") == []
    fila = ctx.db.get_auditoria(evento="correo_fallido")[0]
    assert fila["detalle"]["resultado"] == codigo and fila["detalle"]["message_id"] is None


def test_con_sesion_anota_el_usuario(api):
    client, srv, ctx, cab = api
    r = client.post("/email/sent", json=_CUERPO, headers=cab(srv, "operador", "ana"))
    assert r.status_code == 200
    fila = ctx.db.get_auditoria(evento="correo_enviado")[0]
    assert fila["usuario"] == "ana" and fila["rol"] == "operador"


@pytest.mark.parametrize("cambio", [
    {"resultado": "inventado"},
    {"resultado": "parcial"},                            # ya no hay resultado por destinatario
    {"aceptados": ["a@x.co"]},
    {"rechazados": {"a@x.co": 550}},
    {"message_id": "x" * 201},
    {"tipo": "otro"},
    {"contrasena": "SECRETA-123"},                       # campos extra: rechazados
    {"clave": "SECRETA-123"},
    {"destinatarios": [f"u{i}@x.com" for i in range(30)]},
    {"destinatarios": ["x" * 400]},
])
def test_cuerpo_invalido_no_registra(api, cambio):
    client, srv, ctx, cab = api
    r = client.post("/email/sent", json={**_CUERPO, **cambio})
    assert r.status_code == 422
    assert ctx.db.get_auditoria(evento="correo_enviado") == []
    assert "SECRETA" not in r.text


def test_evento_con_texto_en_la_bitacora():
    from autoclave import i18n
    from autoclave.core.runtime import bitacora
    for evento in ("correo_enviado", "correo_fallido"):
        assert evento in bitacora.EVENTOS
        for idioma in ("es", "en"):
            assert i18n.t(f"bitacora.ev.{evento}", idioma) != f"bitacora.ev.{evento}"


def test_correo_de_prueba_devuelve_el_resultado_de_brevo(api, monkeypatch):
    """_enviar_correo del backend: el mismo correo.enviar de la UI, que devuelve
    el brevo.Resultado tal cual (nunca lanza)."""
    from autoclave.services.domain.correo import brevo
    from autoclave.ui_qml.exportacion import correo
    for r in (brevo.Resultado("rechazado", http=400),
              brevo.Resultado("enviado", message_id="<m>", http=201)):
        monkeypatch.setattr(correo, "enviar", lambda config, m, r=r: r)
        assert modulo_backend("rutas.reportes")._enviar_correo(MagicMock(), MagicMock()) is r
