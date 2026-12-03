# services/domain/correo/brevo.py
#
# COR (3-dic, decisiones D1–D6 de Cristian Cubides): transporte del correo de
# ciclos por la API transaccional de Brevo. Reemplaza el SMTP con STARTTLS.
#
#   - POST https://api.brevo.com/v3/smtp/email con urllib (biblioteca
#     estándar, sin SOUP nuevo), TLS verificado con el almacén del sistema y
#     timeout de 20 s.
#   - Resultado: 201 con messageId = enviado. Cualquier otra cosa = no enviado,
#     con un código propio (CODIGOS). Ante 429 y 5xx, hasta 2 reintentos
#     inmediatos (2 s y 4 s) mientras el operador espera, siempre bajo el tope
#     total de 20 s. Brevo acepta o rechaza el envío entero.
#   - Envío solo manual (D1): sin cola ni reintentos diferidos.
#   - Nunca en logs: la clave, el base64 ni el cuerpo. Solo destinatarios,
#     asunto, tamaño del adjunto, código y messageId.
#
# Tope del adjunto: el centro de ayuda de Brevo («Add an attachment to a
# transactional email») pide archivos de menos de 4 MB y un correo
# transaccional de 20 MB como máximo con el contenido; la referencia de la API
# no fija un número. Se usa 4 MB por archivo (DECISIÓN SIN CONFIRMAR, banco).

import base64
import json
import logging
import re
import socket
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

logger = logging.getLogger(__name__)

URL_ENVIO = "https://api.brevo.com/v3/smtp/email"
# CB-09: consulta de solo lectura dentro del permiso «Emails transaccionales»
URL_USO = "https://api.brevo.com/v3/smtp/statistics/aggregatedReport?days=1"

TIMEOUT_S = 20.0
REINTENTOS_S = (2.0, 4.0)
TOPE_ADJUNTO_BYTES = 4 * 1024 * 1024

ENVIADO = "enviado"
SIN_RED = "sin_red"
CLAVE_INVALIDA = "clave_invalida"
RECHAZADO = "rechazado"
LIMITE = "limite"
PROVEEDOR = "proveedor"
ADJUNTO_GRANDE = "adjunto_grande"
SIN_CLAVE = "sin_clave"
CODIGOS = (ENVIADO, SIN_RED, CLAVE_INVALIDA, RECHAZADO, LIMITE, PROVEEDOR, ADJUNTO_GRANDE,
           SIN_CLAVE)

_SEPARADORES = re.compile(r"[,;\s]+")


@dataclass(frozen=True)
class Adjunto:
    nombre: str
    contenido: bytes


@dataclass(frozen=True)
class Resultado:
    codigo: str
    message_id: str = ""
    http: int | None = None

    @property
    def enviado(self) -> bool:
        return self.codigo == ENVIADO


def separar_destinos(destinos) -> list[str]:
    """Direcciones limpias desde un texto («a@x.com, b@y.com») o una lista: sin
    espacios, sin vacías y sin repetidas (sin distinguir mayúsculas), en el
    orden en que llegaron. No valida el formato."""
    if not destinos:
        return []
    partes = _SEPARADORES.split(destinos) if isinstance(destinos, str) else \
        [str(d) for d in destinos]
    vistos, salida = set(), []
    for p in partes:
        p = p.strip()
        if p and p.lower() not in vistos:
            vistos.add(p.lower())
            salida.append(p)
    return salida


def armar_cuerpo(remitente: str, nombre_remitente: str, responder_a: str, destinos,
                 asunto: str, texto: str, html: str, adjunto: Adjunto | None) -> dict:
    """Cuerpo JSON del envío. Sin `bcc` (D4)."""
    cuerpo = {
        "sender": {"name": nombre_remitente, "email": remitente},
        "to": [{"email": d} for d in separar_destinos(destinos)],
        "replyTo": {"email": responder_a},
        "subject": asunto,
        "htmlContent": html,
        "textContent": texto,
    }
    if adjunto is not None:
        cuerpo["attachment"] = [{"name": adjunto.nombre,
                                 "content": base64.b64encode(adjunto.contenido).decode("ascii")}]
    return cuerpo


def adjunto_excede(adjunto: Adjunto | None) -> bool:
    """El adjunto supera el tope de Brevo (se comprueba antes de enviar)."""
    return adjunto is not None and len(adjunto.contenido) > TOPE_ADJUNTO_BYTES


def _tamano_original(b64: str) -> int:
    return len(b64) * 3 // 4 - (b64.endswith("=") + b64.endswith("=="))


def _contexto_tls() -> ssl.SSLContext:
    # almacén del sistema, verificación de certificado y de nombre
    return ssl.create_default_context()


def _abrir(solicitud, timeout):
    return urllib.request.urlopen(solicitud, timeout=timeout, context=_contexto_tls())


def _codigo_http(estado: int) -> str:
    if estado in (401, 403):
        return CLAVE_INVALIDA
    if estado == 429:
        return LIMITE
    if 500 <= estado <= 599:
        return PROVEEDOR
    return RECHAZADO


def _solicitud(url: str, clave: str, metodo: str, datos: bytes | None):
    encabezados = {"api-key": clave, "accept": "application/json"}
    if datos is not None:
        encabezados["content-type"] = "application/json"
    return urllib.request.Request(url, data=datos, method=metodo, headers=encabezados)


def enviar(clave: str, cuerpo: dict, *, abrir=_abrir, dormir=time.sleep,
           reloj=time.monotonic) -> Resultado:
    """Envía el correo. Nunca lanza: devuelve el código del resultado."""
    destinos = [t.get("email") for t in cuerpo.get("to") or []]
    tamano = sum(len(a.get("content", "")) for a in cuerpo.get("attachment") or [])
    if not clave:
        logger.warning("Correo sin enviar a %s: el equipo no tiene la clave de Brevo", destinos)
        return Resultado(SIN_CLAVE)
    if any(_tamano_original(a.get("content", "")) > TOPE_ADJUNTO_BYTES
           for a in cuerpo.get("attachment") or []):
        logger.warning("Correo sin enviar a %s: adjunto de más de %d bytes", destinos,
                       TOPE_ADJUNTO_BYTES)
        return Resultado(ADJUNTO_GRANDE)
    datos = json.dumps(cuerpo, ensure_ascii=False).encode("utf-8")
    inicio = reloj()
    intento = 0
    while True:
        restante = TIMEOUT_S - (reloj() - inicio)
        resultado = _intento(clave, datos, abrir, max(1.0, restante))
        if resultado.codigo not in (LIMITE, PROVEEDOR) or intento >= len(REINTENTOS_S):
            break
        espera = REINTENTOS_S[intento]
        # total por debajo de 20 s: no se reintenta si no alcanza el tiempo
        if reloj() - inicio + espera >= TIMEOUT_S - 1.0:
            break
        dormir(espera)
        intento += 1
    logger.info("Correo Brevo: destinatarios=%s asunto=%r adjunto_base64=%d bytes "
                "resultado=%s http=%s message_id=%s intentos=%d",
                destinos, cuerpo.get("subject", ""), tamano, resultado.codigo,
                resultado.http, resultado.message_id or "-", intento + 1)
    return resultado


def _intento(clave: str, datos: bytes, abrir, timeout: float) -> Resultado:
    try:
        with abrir(_solicitud(URL_ENVIO, clave, "POST", datos), timeout) as r:
            estado = getattr(r, "status", None) or r.getcode()
            leido = r.read()
    except urllib.error.HTTPError as e:
        return Resultado(_codigo_http(e.code), http=e.code)
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError, ssl.SSLError):
        # DNS, conexión, TLS o timeout: el equipo no llega al proveedor
        return Resultado(SIN_RED)
    except Exception:
        logger.exception("Correo Brevo: error inesperado al enviar")
        return Resultado(SIN_RED)
    if estado != 201:
        return Resultado(_codigo_http(estado) if estado >= 400 else RECHAZADO, http=estado)
    try:
        message_id = json.loads(leido.decode("utf-8")).get("messageId")
    except Exception:
        message_id = None
    if not isinstance(message_id, str) or not message_id:
        # sin messageId no hay confirmación: nunca «Enviado» (CB-07)
        return Resultado(PROVEEDOR, http=estado)
    return Resultado(ENVIADO, message_id=message_id, http=estado)


def consultar_uso(clave: str, *, abrir=_abrir) -> str:
    """CB-09: consulta de solo lectura (estadísticas agregadas de un día) para
    que Brevo no dé de baja la clave por inactividad. Devuelve el código
    («enviado» = respondió 200). Nunca lanza."""
    if not clave:
        return SIN_CLAVE
    try:
        with abrir(_solicitud(URL_USO, clave, "GET", None), TIMEOUT_S) as r:
            estado = getattr(r, "status", None) or r.getcode()
    except urllib.error.HTTPError as e:
        return _codigo_http(e.code)
    except Exception:
        return SIN_RED
    return ENVIADO if estado == 200 else _codigo_http(estado)
