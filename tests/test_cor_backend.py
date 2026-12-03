"""COR (3-dic): rutas del backend del correo por Brevo.

CB-08 (D2): la clave la carga o borra solo el ingeniero, con reautenticación;
nunca vuelve en una respuesta ni va a la bitácora. CB-07: el correo de prueba
usa el mismo camino y los mismos códigos; la bitácora distingue enviado y
fallido."""

import json
from unittest.mock import MagicMock

import pytest

from autoclave.core.runtime.config_correo_equipo import ConfigCorreoEquipo
from autoclave.services.domain.correo import brevo
from tests.helpers.backend_doble import modulo_backend

CLAVE_USUARIO = "Clave-ingeniero-1"
CLAVE_API = "xkeysib-0123456789abcdef0123456789abcdef-NUEVA"


@pytest.fixture
def api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from autoclave.services.domain.logging.db_manager import DbManager
    from autoclave.state_machine.machine.enum_global import GlobalState
    from autoclave.ui_qml.exportacion import config_correo
    from tests.helpers.backend_doble import cabecera, cargar_servidor
    ctx = MagicMock()
    ctx.db = DbManager(db_path=tmp_path / "t.db")
    ctx.sin_base_de_datos = False
    ctx.config_correo_equipo = ConfigCorreoEquipo(
        tmp_path / "ce.json", semilla=lambda: [{"nombre": "Admin", "correo": "a@b.co"}])
    srv, _ = cargar_servidor(ctx)
    ctx.estado.get_machine_state.return_value = GlobalState.PREPARADO
    hash_pw = modulo_backend("rutas.usuarios").hash_password(CLAVE_USUARIO)
    ctx.db.crear_usuario("Inés", "ines", hash_pw, "ingeniero")
    ctx.db.crear_usuario("Ana", "ana", hash_pw, "admin")
    almacen = {}
    monkeypatch.setattr(config_correo, "guardar_clave", lambda c: almacen.__setitem__("k", c))
    monkeypatch.setattr(config_correo, "borrar_clave", lambda: almacen.pop("k", None))
    monkeypatch.setattr(config_correo, "leer_clave", lambda: almacen.get("k"))
    enviados = []
    resultado = {"r": brevo.Resultado(brevo.ENVIADO, message_id="<m1>", http=201)}

    def cargar():
        e = ctx.config_correo_equipo.leer()
        return config_correo.ConfigCorreo(destinos=e["destinatarios"], clave=almacen.get("k"),
                                          envio_activo=e["envio_activo"])

    def enviar(config, mensaje):
        enviados.append(mensaje)
        return resultado["r"]
    monkeypatch.setattr(modulo_backend("rutas.reportes"), "_cargar_config_correo", cargar)
    monkeypatch.setattr(modulo_backend("rutas.reportes"), "_enviar_correo", enviar)
    yield {"client": TestClient(srv.app), "srv": srv, "ctx": ctx, "cab": cabecera,
           "almacen": almacen, "enviados": enviados, "resultado": resultado}
    ctx.db.close()


def _h(api, rol, usuario):
    return api["cab"](api["srv"], rol, usuario=usuario)


def test_get_config_sin_la_clave(api):
    api["almacen"]["k"] = CLAVE_API
    r = api["client"].get("/email/config", headers=_h(api, "ingeniero", "ines"))
    assert r.status_code == 200
    d = r.json()
    assert d["clave_configurada"] is True and d["proveedor"] == "brevo"
    assert CLAVE_API not in r.text and "clave_api" not in d
    assert "servidor" not in d and "contrasena_configurada" not in d


@pytest.mark.parametrize("rol,usuario", [("admin", "ana"), ("tecnico", None), ("operador", None)])
def test_solo_ingeniero_cambia_la_clave(api, rol, usuario):
    h = _h(api, rol, usuario)
    r = api["client"].put("/email/key", json={"clave_api": CLAVE_API,
                                              "contrasena": CLAVE_USUARIO}, headers=h)
    assert r.status_code == 403
    r = api["client"].post("/email/key/delete", json={"contrasena": CLAVE_USUARIO}, headers=h)
    assert r.status_code == 403
    assert api["almacen"] == {}


def test_ingeniero_carga_la_clave_con_reautenticacion(api):
    h = _h(api, "ingeniero", "ines")
    c = api["client"]
    r = c.put("/email/key", json={"clave_api": CLAVE_API, "contrasena": ""}, headers=h)
    assert r.status_code == 403 and r.json()["codigo"] == "reautenticacion_requerida"
    r = c.put("/email/key", json={"clave_api": CLAVE_API, "contrasena": "mala"}, headers=h)
    assert r.status_code == 403 and r.json()["codigo"] == "reautenticacion_fallida"
    assert api["almacen"] == {}
    r = c.put("/email/key", json={"clave_api": "  " + CLAVE_API + " ",
                                  "contrasena": CLAVE_USUARIO}, headers=h)
    assert r.status_code == 200 and r.json()["clave_configurada"] is True
    assert CLAVE_API not in r.text
    assert api["almacen"]["k"] == CLAVE_API
    fila = api["ctx"].db.get_auditoria(evento="correo_clave_cambiada")[0]
    assert fila["usuario"] == "ines"
    assert CLAVE_API not in json.dumps(fila, default=str)


@pytest.mark.parametrize("mala", ["", "con espacio", "x" * 300, "ñandú"])
def test_clave_con_formato_invalido(api, mala):
    r = api["client"].put("/email/key", json={"clave_api": mala, "contrasena": CLAVE_USUARIO},
                          headers=_h(api, "ingeniero", "ines"))
    assert r.status_code == 422 and api["almacen"] == {}
    assert (mala not in r.text) or mala == ""


def test_borrar_la_clave(api):
    api["almacen"]["k"] = CLAVE_API
    h = _h(api, "ingeniero", "ines")
    r = api["client"].post("/email/key/delete", json={"contrasena": "mala"}, headers=h)
    assert r.status_code == 403 and api["almacen"]["k"] == CLAVE_API
    r = api["client"].post("/email/key/delete", json={"contrasena": CLAVE_USUARIO}, headers=h)
    assert r.status_code == 200 and r.json()["clave_configurada"] is False
    assert api["almacen"] == {}
    assert api["ctx"].db.get_auditoria(evento="correo_clave_borrada")


def test_clave_rechazada_en_ciclo(api):
    from autoclave.state_machine.machine.enum_global import GlobalState
    api["ctx"].estado.get_machine_state.return_value = GlobalState.CICLO
    r = api["client"].put("/email/key", json={"clave_api": CLAVE_API,
                                              "contrasena": CLAVE_USUARIO},
                          headers=_h(api, "ingeniero", "ines"))
    assert r.status_code == 409 and api["almacen"] == {}


def test_prueba_un_solo_envio_con_aviso_d5(api):
    api["almacen"]["k"] = CLAVE_API
    api["ctx"].config_correo_equipo.guardar(True, [{"nombre": "A", "correo": "a@x.co"},
                                                   {"nombre": "B", "correo": "b@x.co"}])
    r = api["client"].post("/email/test", headers=_h(api, "ingeniero", "ines"))
    assert r.status_code == 200, r.text
    assert len(api["enviados"]) == 1
    m = api["enviados"][0]
    assert m.destinos == ("a@x.co", "b@x.co")
    assert "Especifika S.A.S." in m.texto


def test_prueba_sin_clave(api):
    r = api["client"].post("/email/test", headers=_h(api, "ingeniero", "ines"))
    assert r.status_code == 409 and r.json()["codigo"] == "correo_no_configurado"


@pytest.mark.parametrize("codigo", ["sin_red", "clave_invalida", "rechazado", "limite",
                                    "proveedor"])
def test_prueba_fallida_con_su_codigo(api, codigo):
    api["almacen"]["k"] = CLAVE_API
    api["resultado"]["r"] = brevo.Resultado(codigo)
    r = api["client"].post("/email/test", headers=_h(api, "ingeniero", "ines"))
    assert r.status_code == 502 and r.json()["codigo"] == "correo_" + codigo
    assert CLAVE_API not in r.text


def test_bitacora_enviado_y_fallido(api):
    c = api["client"]
    base = {"tipo": "ciclos", "destinatarios": ["a@x.co"], "manuales": [], "ciclos": [3]}
    assert c.post("/email/sent", json={**base, "resultado": "enviado",
                                       "message_id": "<m1>"}).status_code == 200
    assert c.post("/email/sent", json={**base, "resultado": "sin_red"}).status_code == 200
    ok = api["ctx"].db.get_auditoria(evento="correo_enviado")
    mal = api["ctx"].db.get_auditoria(evento="correo_fallido")
    assert len(ok) == 1 and len(mal) == 1
    assert "<m1>" in json.dumps(ok[0], default=str)
    assert "sin_red" in json.dumps(mal[0], default=str)
    assert c.post("/email/sent", json={**base, "resultado": "inventado"}).status_code == 422
    assert c.post("/email/sent", json={**base, "resultado": "enviado",
                                       "cuerpo": "x"}).status_code == 422


def test_categorias_de_los_eventos_nuevos():
    from autoclave.core.runtime import bitacora
    assert bitacora.categoria_de("correo_fallido") == bitacora.categoria_de("correo_enviado")
    assert bitacora.categoria_de("correo_clave_cambiada") == "configuracion"
    assert bitacora.categoria_de("correo_clave_borrada") == "configuracion"
