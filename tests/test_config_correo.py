# tests/test_config_correo.py
#
# Configuración del envío de ciclos por correo (COR, 3-dic: API de Brevo)
# (ui_qml/exportacion/config_correo.py + config/correo.json).
# «Configurado» = envío activo + remitente + clave de Brevo (CB-04).

import json

import pytest

from autoclave.ui_qml.exportacion import config_correo as cc


@pytest.fixture(autouse=True)
def _sin_correo_del_sitio(tmp_path, monkeypatch):
    # Etapa VER: data/correo_equipo.json del PC de desarrollo (sin versionar) no
    # debe cambiar el resultado; antes estas pruebas fallaban en el PC del banco
    # y la verificación previa de compilar_entrega.py bloquearía toda entrega
    monkeypatch.setattr(cc, "RUTA_EQUIPO", tmp_path / "correo_equipo.json")


def _archivo(tmp_path, **datos):
    base = {"proveedor": "brevo", "remitente": "equipo@x.com", "nombre_remitente": "Equipo",
            "responder_a": "soporte@x.com",
            "destinos": [{"nombre": "Mantenimiento", "correo": "mant@x.com"}]}
    base.update(datos)
    ruta = tmp_path / "correo.json"
    ruta.write_text(json.dumps(base), encoding="utf-8")
    return ruta


def test_carga_el_archivo_del_repo():
    c = cc.cargar(clave=lambda: None)
    # COR: remitente verificado de Especifika, sin destinatarios semilla
    assert c.proveedor == "brevo"
    assert c.remitente == cc.REMITENTE_DEFECTO == "ciclos@notificaciones.especifika.com"
    assert c.responder_a == cc.RESPONDER_A_DEFECTO
    assert c.destinos == []
    assert not c.configurado          # sin clave


def test_configurado_con_remitente_y_clave(tmp_path):
    c = cc.cargar(_archivo(tmp_path), clave=lambda: "clave")
    assert c.configurado and c.clave == "clave"
    assert (c.remitente, c.nombre_remitente, c.responder_a) == \
        ("equipo@x.com", "Equipo", "soporte@x.com")
    assert c.destinos == [{"nombre": "Mantenimiento", "correo": "mant@x.com"}]


def test_la_clave_no_aparece_en_repr(tmp_path):
    c = cc.cargar(_archivo(tmp_path), clave=lambda: "SECRETA-123")
    assert "SECRETA-123" not in repr(c)


def test_sin_remitente_usa_el_de_especifika(tmp_path):
    c = cc.cargar(_archivo(tmp_path, remitente=""), clave=lambda: "clave")
    assert c.remitente == cc.REMITENTE_DEFECTO and c.configurado


def test_remitente_invalido_no_esta_configurado(tmp_path):
    c = cc.cargar(_archivo(tmp_path, remitente="sin-arroba"), clave=lambda: "clave")
    assert c.remitente == "" and not c.configurado


def test_sin_clave_no_esta_configurado(tmp_path):
    assert not cc.cargar(_archivo(tmp_path), clave=lambda: None).configurado
    assert not cc.cargar(_archivo(tmp_path), clave=lambda: "").configurado


def test_clave_inaccesible_no_esta_configurado(tmp_path):
    def falla():
        raise RuntimeError("sin almacén de credenciales")
    assert not cc.cargar(_archivo(tmp_path), clave=falla).configurado


def test_envio_inactivo_no_esta_configurado():
    c = cc.ConfigCorreo(clave="x", envio_activo=False)
    assert not c.configurado
    assert cc.ConfigCorreo(clave="x").configurado


def test_archivo_ausente_o_danado(tmp_path):
    # sin archivo: valores por defecto (remitente de Especifika) y sin destinos
    c = cc.cargar(tmp_path / "no.json", clave=lambda: None)
    assert not c.configurado and c.remitente == cc.REMITENTE_DEFECTO and c.destinos == []
    roto = tmp_path / "roto.json"
    roto.write_text("{", encoding="utf-8")
    c = cc.cargar(roto, clave=lambda: None)
    assert not c.configurado and c.destinos == []


def test_descarta_destinos_invalidos(tmp_path):
    ruta = _archivo(tmp_path, destinos=[
        {"nombre": "Bien", "correo": "a@b.co"}, {"nombre": "Sin arroba", "correo": "ab.co"},
        {"correo": "c@d.co"}, "texto"])
    assert cc.cargar(ruta, clave=lambda: "x").destinos == [{"nombre": "Bien", "correo": "a@b.co"}]


@pytest.mark.parametrize("correo, valido", [
    ("ingenieria.ccubides@gmail.com", True), ("a@b.co", True),
    ("", False), ("sin-arroba.com", False), ("a@b", False), ("a b@c.com", False), ("a@@b.com", False),
])
def test_correo_valido(correo, valido):
    assert cc.correo_valido(correo) is valido


@pytest.mark.parametrize("clave, valida", [
    ("xkeysib-abc123", True), ("a", True), ("", False), (None, False),
    ("con espacio", False), ("x" * 257, False), ("x" * 256, True), ("ñ", False),
])
def test_clave_valida(clave, valida):
    assert cc.clave_valida(clave) is valida
