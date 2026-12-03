"""COR (3-dic), CB-03/CB-10: transporte del correo por la API de Brevo.

Sin red: `urlopen` simulado. Nunca contra Brevo."""

import base64
import io
import json
import logging
import socket
import urllib.error

import pytest

from autoclave.services.domain.correo import brevo

CLAVE = "xkeysib-SECRETA-0123456789abcdef"


class _Respuesta:
    def __init__(self, estado, cuerpo=b""):
        self.status = estado
        self._cuerpo = cuerpo

    def read(self):
        return self._cuerpo

    def getcode(self):
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _http_error(codigo):
    return urllib.error.HTTPError(brevo.URL_ENVIO, codigo, "x", {}, io.BytesIO(b'{"message":"m"}'))


class _Abrir:
    """Doble de urlopen: devuelve (o lanza) en orden lo que se le da."""

    def __init__(self, *respuestas):
        self.respuestas = list(respuestas)
        self.solicitudes = []

    def __call__(self, solicitud, timeout):
        self.solicitudes.append((solicitud, timeout))
        r = self.respuestas.pop(0)
        if isinstance(r, BaseException):
            raise r
        return r


def _cuerpo(adjunto=b"%PDF-1.4 contenido"):
    return brevo.armar_cuerpo(
        "ciclos@notificaciones.especifika.com", "Especifika", "soporte@especifika.com",
        ["Juan@gmail.com", "ana@hospital.org", "juan@gmail.com"], "Ciclo 000001 Completado - SN260001",
        "texto", "<p>html</p>", brevo.Adjunto("ciclo_000001.pdf", adjunto) if adjunto else None)


def _ok(message_id="<202612031200.1@smtp-relay.mailin.fr>"):
    return _Respuesta(201, json.dumps({"messageId": message_id}).encode())


def test_cuerpo_json_exacto_sin_bcc():
    c = _cuerpo()
    assert c["sender"] == {"name": "Especifika", "email": "ciclos@notificaciones.especifika.com"}
    assert c["to"] == [{"email": "Juan@gmail.com"}, {"email": "ana@hospital.org"}]  # sin repetidos
    assert c["replyTo"] == {"email": "soporte@especifika.com"}
    assert c["subject"] == "Ciclo 000001 Completado - SN260001"
    assert c["textContent"] == "texto" and c["htmlContent"] == "<p>html</p>"
    assert c["attachment"] == [{"name": "ciclo_000001.pdf",
                                "content": base64.b64encode(b"%PDF-1.4 contenido").decode()}]
    assert "bcc" not in c and "cc" not in c


def test_encabezados_y_url():
    abrir = _Abrir(_ok())
    r = brevo.enviar(CLAVE, _cuerpo(), abrir=abrir, dormir=lambda s: None)
    assert r.enviado and r.message_id.startswith("<2026") and r.http == 201
    solicitud, timeout = abrir.solicitudes[0]
    assert solicitud.full_url == "https://api.brevo.com/v3/smtp/email"
    assert solicitud.get_method() == "POST"
    assert solicitud.get_header("Api-key") == CLAVE
    assert solicitud.get_header("Content-type") == "application/json"
    assert solicitud.get_header("Accept") == "application/json"
    assert timeout <= brevo.TIMEOUT_S
    assert json.loads(solicitud.data.decode()) == _cuerpo()


@pytest.mark.parametrize("respuesta", [_Respuesta(201, b"{}"), _Respuesta(201, b"no json"),
                                        _Respuesta(200, b'{"messageId":"<x>"}'),
                                        _Respuesta(202, b'{"messageId":"<x>"}')])
def test_enviado_imposible_sin_201_con_message_id(respuesta):
    r = brevo.enviar(CLAVE, _cuerpo(), abrir=_Abrir(respuesta), dormir=lambda s: None)
    assert not r.enviado


def test_400_rechazado_sin_reintento():
    abrir = _Abrir(_http_error(400), _ok())
    r = brevo.enviar(CLAVE, _cuerpo(), abrir=abrir, dormir=lambda s: None)
    assert r.codigo == brevo.RECHAZADO and len(abrir.solicitudes) == 1


@pytest.mark.parametrize("http", [401, 403])
def test_401_clave_invalida_sin_reintento(http):
    abrir = _Abrir(_http_error(http), _ok())
    r = brevo.enviar(CLAVE, _cuerpo(), abrir=abrir, dormir=lambda s: None)
    assert r.codigo == brevo.CLAVE_INVALIDA and len(abrir.solicitudes) == 1


@pytest.mark.parametrize("http,codigo", [(429, brevo.LIMITE), (500, brevo.PROVEEDOR),
                                         (503, brevo.PROVEEDOR)])
def test_429_y_5xx_dos_reintentos_2_y_4_s(http, codigo):
    esperas = []
    abrir = _Abrir(_http_error(http), _http_error(http), _http_error(http), _ok())
    r = brevo.enviar(CLAVE, _cuerpo(), abrir=abrir, dormir=esperas.append, reloj=lambda: 0.0)
    assert r.codigo == codigo
    assert esperas == [2.0, 4.0] and len(abrir.solicitudes) == 3


def test_reintento_que_termina_en_201():
    esperas = []
    abrir = _Abrir(_http_error(503), _ok("<id>"))
    r = brevo.enviar(CLAVE, _cuerpo(), abrir=abrir, dormir=esperas.append, reloj=lambda: 0.0)
    assert r.enviado and r.message_id == "<id>" and esperas == [2.0]


def test_total_bajo_20_s_no_reintenta_si_no_alcanza():
    reloj = iter([0.0, 0.0, 18.0, 18.0, 18.0])
    esperas = []
    abrir = _Abrir(_http_error(503), _ok())
    r = brevo.enviar(CLAVE, _cuerpo(), abrir=abrir, dormir=esperas.append,
                     reloj=lambda: next(reloj))
    assert r.codigo == brevo.PROVEEDOR and esperas == [] and len(abrir.solicitudes) == 1


@pytest.mark.parametrize("error", [
    urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed")),   # sin DNS
    urllib.error.URLError(ConnectionRefusedError()),
    socket.timeout("timed out"), TimeoutError(), OSError("red caída")])
def test_sin_red(error):
    abrir = _Abrir(error, _ok())
    r = brevo.enviar(CLAVE, _cuerpo(), abrir=abrir, dormir=lambda s: None)
    assert r.codigo == brevo.SIN_RED and len(abrir.solicitudes) == 1


def test_sin_clave_no_envia():
    abrir = _Abrir(_ok())
    assert brevo.enviar("", _cuerpo(), abrir=abrir).codigo == brevo.SIN_CLAVE
    assert abrir.solicitudes == []


def test_adjunto_mayor_que_el_tope_no_se_envia():
    abrir = _Abrir(_ok())
    grande = b"x" * (brevo.TOPE_ADJUNTO_BYTES + 1)
    assert brevo.adjunto_excede(brevo.Adjunto("a.zip", grande))
    assert not brevo.adjunto_excede(brevo.Adjunto("a.zip", b"x" * brevo.TOPE_ADJUNTO_BYTES))
    r = brevo.enviar(CLAVE, _cuerpo(grande), abrir=abrir)
    assert r.codigo == brevo.ADJUNTO_GRANDE and abrir.solicitudes == []


@pytest.mark.parametrize("respuesta", [_ok(), _http_error(401), _http_error(503), OSError()])
def test_la_clave_el_base64_y_el_cuerpo_nunca_en_logs(caplog, respuesta):
    caplog.set_level(logging.DEBUG)
    adjunto = b"CONTENIDO-PDF-QUE-NO-DEBE-SALIR" * 10
    cuerpo = _cuerpo(adjunto)
    cuerpo["textContent"] = "CUERPO-PRIVADO-DEL-CORREO"
    brevo.enviar(CLAVE, cuerpo, abrir=_Abrir(*([respuesta] * 3)), dormir=lambda s: None,
                 reloj=lambda: 0.0)
    texto = caplog.text
    assert CLAVE not in texto
    assert base64.b64encode(adjunto).decode()[:40] not in texto
    assert "CUERPO-PRIVADO" not in texto and "CONTENIDO-PDF" not in texto
    assert "ana@hospital.org" in texto            # destinatarios y resultado sí


def test_tls_verificado():
    import ssl
    ctx = brevo._contexto_tls()
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname


def test_consulta_de_uso_de_solo_lectura():
    abrir = _Abrir(_Respuesta(200, b"{}"))
    assert brevo.consultar_uso(CLAVE, abrir=abrir) == brevo.ENVIADO
    solicitud, _ = abrir.solicitudes[0]
    assert solicitud.get_method() == "GET" and solicitud.data is None
    assert solicitud.full_url.startswith("https://api.brevo.com/v3/smtp/statistics/")
    assert brevo.consultar_uso(CLAVE, abrir=_Abrir(_http_error(401))) == brevo.CLAVE_INVALIDA
    assert brevo.consultar_uso(CLAVE, abrir=_Abrir(OSError())) == brevo.SIN_RED
    assert brevo.consultar_uso("", abrir=_Abrir()) == brevo.SIN_CLAVE
