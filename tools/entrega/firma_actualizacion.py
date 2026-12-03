"""Firma de Especifika de las entregas (ACT, 2-dic).

Sin certificado comercial: un par de claves Ed25519 propio.

  python tools/entrega/firma_actualizacion.py generar
      Una sola vez. Crea la clave PRIVADA en
      %USERPROFILE%\\Documents\\especifika_secretos\\firma_actualizacion.json (o la
      ruta de ESPECIFIKA_FIRMA) y escribe la clave PÚBLICA en
      src/autoclave/core/runtime/firma_actualizacion.py (se confirma en git).
      No sobrescribe una clave existente. GUARDE UNA COPIA de la privada: sin
      ella ningún equipo instalado acepta una actualización desde la USB.

  python tools/entrega/firma_actualizacion.py firmar <carpeta>
      Firma <carpeta>/SHA256SUMS.txt → <carpeta>/SHA256SUMS.txt.firma y la
      verifica con la clave pública del programa. compilar_entrega.py lo hace
      solo con la carpeta usb/.

  python tools/entrega/firma_actualizacion.py verificar <carpeta>

Usa `cryptography` (solo en la herramienta; el programa verifica con
core/runtime/ed25519_verificar.py, sin dependencias).
"""

from __future__ import annotations

import base64
import json
import os
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "src"))

from autoclave.core.runtime import ed25519_verificar, firma_actualizacion  # noqa: E402

VARIABLE_ENTORNO = "ESPECIFIKA_FIRMA"
MODULO_CLAVE = RAIZ / "src" / "autoclave" / "core" / "runtime" / "firma_actualizacion.py"
ARCHIVO_SUMAS = "SHA256SUMS.txt"


class ErrorFirma(Exception):
    pass


def ruta_privada() -> Path:
    propia = os.environ.get(VARIABLE_ENTORNO, "").strip()
    if propia:
        return Path(propia)
    base = os.environ.get("USERPROFILE") or str(Path.home())
    return Path(base) / "Documents" / "especifika_secretos" / "firma_actualizacion.json"


def leer_privada(ruta: Path | None = None) -> bytes:
    """32 bytes de la semilla privada, o ErrorFirma (sin mostrar el valor)."""
    ruta = ruta or ruta_privada()
    try:
        datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
        semilla = bytes.fromhex(datos["privada"])
    except FileNotFoundError:
        raise ErrorFirma(f"no existe la clave privada {ruta} (genérela con «generar»)") from None
    except (OSError, ValueError, KeyError, TypeError):
        raise ErrorFirma(f"{ruta} no es una clave de firma válida") from None
    if datos.get("version") != 1 or len(semilla) != 32:
        raise ErrorFirma(f"{ruta} no es una clave de firma válida")
    return semilla


def _privada(semilla: bytes):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    return Ed25519PrivateKey.from_private_bytes(semilla)


def publica_de(semilla: bytes) -> bytes:
    from cryptography.hazmat.primitives import serialization as s
    return _privada(semilla).public_key().public_bytes(s.Encoding.Raw, s.PublicFormat.Raw)


def escribir_publica(publica: bytes, modulo: Path = MODULO_CLAVE) -> None:
    texto = modulo.read_text(encoding="utf-8")
    nuevo, n = re.subn(r"^CLAVE_PUBLICA_HEX = .*$", f'CLAVE_PUBLICA_HEX = "{publica.hex()}"',
                       texto, count=1, flags=re.MULTILINE)
    if n != 1:
        raise ErrorFirma(f"no se encontró CLAVE_PUBLICA_HEX en {modulo}")
    modulo.write_text(nuevo, encoding="utf-8", newline="\n")


def generar(ruta: Path | None = None, modulo: Path = MODULO_CLAVE) -> bytes:
    ruta = ruta or ruta_privada()
    if ruta.exists():
        raise ErrorFirma(f"ya existe {ruta}: no se sobrescribe")
    semilla = os.urandom(32)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with open(ruta, "x", encoding="utf-8") as f:
        json.dump({"version": 1, "algoritmo": "ed25519", "privada": semilla.hex()}, f)
    publica = publica_de(semilla)
    escribir_publica(publica, modulo)
    return publica


def comprobar_par(semilla: bytes, publica_programa: bytes | None) -> None:
    """La clave privada debe corresponder a la pública que trae el programa."""
    if publica_programa is None:
        raise ErrorFirma("el programa no trae clave pública (CLAVE_PUBLICA_HEX vacía)")
    if publica_de(semilla) != publica_programa:
        raise ErrorFirma("la clave privada no corresponde a la clave pública del programa")


def firmar(carpeta: Path, semilla: bytes | None = None,
           publica_programa: bytes | None = None) -> Path:
    semilla = semilla if semilla is not None else leer_privada()
    publica_programa = (publica_programa if publica_programa is not None
                        else firma_actualizacion.clave_publica())
    comprobar_par(semilla, publica_programa)
    sumas = Path(carpeta) / ARCHIVO_SUMAS
    mensaje = sumas.read_bytes()
    firma = _privada(semilla).sign(mensaje)
    destino = Path(carpeta) / firma_actualizacion.ARCHIVO_FIRMA
    destino.write_text(base64.b64encode(firma).decode("ascii") + "\n", encoding="ascii", newline="\n")
    if not verificar(carpeta, publica_programa):
        raise ErrorFirma("la firma recién escrita no se verifica")
    return destino


def verificar(carpeta: Path, publica: bytes | None = None) -> bool:
    publica = publica if publica is not None else firma_actualizacion.clave_publica()
    try:
        mensaje = (Path(carpeta) / ARCHIVO_SUMAS).read_bytes()
        texto = (Path(carpeta) / firma_actualizacion.ARCHIVO_FIRMA).read_text(encoding="ascii")
    except (OSError, ValueError):
        return False
    firma = firma_actualizacion.leer_firma(texto)
    return (publica is not None and firma is not None
            and ed25519_verificar.verificar(publica, mensaje, firma))


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("generar", "firmar", "verificar"):
        print(__doc__)
        return 2
    try:
        if argv[0] == "generar":
            publica = generar()
            print(f"Clave privada creada en {ruta_privada()} (haga una copia de respaldo).")
            print(f"Clave pública {publica.hex()} escrita en {MODULO_CLAVE.relative_to(RAIZ)}.")
            return 0
        if len(argv) != 2:
            print(__doc__)
            return 2
        if argv[0] == "firmar":
            print(f"Firmado: {firmar(Path(argv[1]))}")
            return 0
        ok = verificar(Path(argv[1]))
        print("Firma válida de Especifika" if ok else "Firma AUSENTE o NO VÁLIDA")
        return 0 if ok else 1
    except ErrorFirma as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
