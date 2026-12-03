# autoclave/core/runtime/firma_actualizacion.py
#
# Firma de Especifika de las entregas (ACT, 2-dic; cierra SAF-02 de la
# revisión de seguridad sin un certificado comercial). Al compilar la entrega,
# tools/entrega/compilar_entrega.py firma con la clave PRIVADA de Especifika
# (solo en %USERPROFILE%\Documents\especifika_secretos\firma_actualizacion.json,
# nunca en el repositorio ni en el equipo) el archivo `SHA256SUMS.txt` de
# usb/ y deja `SHA256SUMS.txt.firma` (Ed25519, base64). El programa instalado
# trae la clave PÚBLICA de abajo (dentro de la carpeta del programa, que solo
# los administradores pueden cambiar) y no acepta un Setup cuya línea de suma
# no venga de un `SHA256SUMS.txt` con firma válida.
#
# CLAVE_PUBLICA_HEX la escribe `python tools/entrega/firma_actualizacion.py
# generar` (una sola vez). Sin ella (None) ninguna actualización se acepta.

from __future__ import annotations

import base64
import binascii

from autoclave.core.runtime import ed25519_verificar

ARCHIVO_FIRMA = "SHA256SUMS.txt.firma"

# --- CLAVE PÚBLICA (la reescribe tools/entrega/firma_actualizacion.py) ---
CLAVE_PUBLICA_HEX = "c2769fa624149fc22df41a05a438cc77b14ea2056be031e0eec6c76b8f9fba3a"
# --- fin ---


def clave_publica() -> bytes | None:
    try:
        clave = bytes.fromhex(CLAVE_PUBLICA_HEX) if CLAVE_PUBLICA_HEX else None
    except (TypeError, ValueError):
        return None
    return clave if clave is not None and len(clave) == 32 else None


def leer_firma(texto: str) -> bytes | None:
    """Contenido de SHA256SUMS.txt.firma → 64 bytes, o None si no cumple."""
    try:
        firma = base64.b64decode((texto or "").strip(), validate=True)
    except (binascii.Error, ValueError):
        return None
    return firma if len(firma) == 64 else None


def firma_valida(mensaje: bytes, texto_firma: str, clave: bytes | None) -> bool:
    firma = leer_firma(texto_firma)
    return clave is not None and firma is not None and ed25519_verificar.verificar(
        clave, mensaje, firma)
