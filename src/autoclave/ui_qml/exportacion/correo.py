# ui_qml/exportacion/correo.py
#
# Envío de los PDF de ciclos, resúmenes y consolidados por la API de Brevo (COR,
# 3-dic; antes SMTP con STARTTLS). Un ciclo va como PDF; varios, en un ZIP.
# Un solo camino para la UI (bridge/acciones_ciclos.py) y el backend (correo
# de prueba, rutas/reportes.py). El transporte puro está en
# services/domain/correo/brevo.py.
#
# Brevo acepta o rechaza el envío entero: ya no hay resultado por
# destinatario. «Enviado» solo con 201 y messageId (CB-07).

import html
import io
import zipfile
from dataclasses import dataclass

from autoclave.services.domain.correo import brevo
from autoclave.services.domain.correo.brevo import separar_destinos  # noqa: F401  (API)
from autoclave.ui_qml.exportacion.config_correo import ConfigCorreo


@dataclass(frozen=True)
class Mensaje:
    destinos: tuple
    asunto: str
    texto: str
    archivo: tuple | None = None          # (nombre, bytes, subtipo)


def adjunto(pdfs: list[tuple[str, bytes]], nombre_zip: str) -> tuple[str, bytes, str]:
    """(nombre, contenido, subtipo): el PDF solo, o todos en un ZIP."""
    if len(pdfs) == 1:
        nombre, contenido = pdfs[0]
        return nombre, contenido, "pdf"
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w", zipfile.ZIP_DEFLATED) as z:
        for nombre, contenido in pdfs:
            z.writestr(nombre, contenido)
    return nombre_zip, memoria.getvalue(), "zip"


def con_aviso(cuerpo: str, aviso: str) -> str:
    """D5: el cuerpo con el aviso de envío automático al pie."""
    return f"{cuerpo.rstrip()}\n\n--\n{aviso}" if aviso else cuerpo


def a_html(texto: str) -> str:
    """El texto plano como HTML simple (escapado, saltos de línea)."""
    lineas = html.escape(texto).split("\n")
    return ("<html><body style=\"font-family:Arial,sans-serif;font-size:14px\">"
            + "<br>".join(lineas) + "</body></html>")


def armar_mensaje(destino, asunto: str, cuerpo: str, archivo=None) -> Mensaje:
    """`destino`: una dirección, varias separadas por coma o una lista."""
    return Mensaje(tuple(separar_destinos(destino)), asunto, cuerpo, archivo)


def adjunto_excede(mensaje: Mensaje) -> bool:
    if mensaje.archivo is None:
        return False
    return brevo.adjunto_excede(brevo.Adjunto(mensaje.archivo[0], mensaje.archivo[1]))


def enviar(config: ConfigCorreo, mensaje: Mensaje, transporte=brevo.enviar) -> brevo.Resultado:
    """Envía por Brevo. Nunca lanza: devuelve el código del resultado."""
    archivo = None
    if mensaje.archivo is not None:
        archivo = brevo.Adjunto(mensaje.archivo[0], mensaje.archivo[1])
    cuerpo = brevo.armar_cuerpo(config.remitente, config.nombre_remitente, config.responder_a,
                                mensaje.destinos, mensaje.asunto, mensaje.texto,
                                a_html(mensaje.texto), archivo)
    return transporte(config.clave or "", cuerpo)
