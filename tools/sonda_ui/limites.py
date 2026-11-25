# tools/sonda_ui/limites.py
#
# Sonda de interacción con la UI (SUI, 25-nov): límites obligatorios SUI-L1 y
# SUI-L4, rutas de la sesión y el token. Herramienta de desarrollo fuera del
# producto (SUI-L6): nada de src/ la importa ni la empaqueta un .spec.

import hmac
import json
import os
import secrets
import sys
from pathlib import Path
from urllib.parse import urlparse

# raíz del worktree (…/tools/sonda_ui/limites.py -> parents[2])
RAIZ = Path(__file__).resolve().parents[2]

HOST = "127.0.0.1"
PUERTOS = {1: 18761, 2: 18762}
TOPE_ESPERA_S = 30.0


class SondaRechazada(RuntimeError):
    """La sonda se niega a correr (SUI-L1/L4)."""


def es_worktree(raiz: Path = RAIZ) -> bool:
    """En un worktree de git, `.git` es un archivo «gitdir: <común>/worktrees/<n>»
    (un submódulo también tiene `.git` archivo, pero apunta a .git/modules/)."""
    git = raiz / ".git"
    if not git.is_file():
        return False
    try:
        texto = git.read_text(encoding="utf-8").strip().replace(chr(92), "/")
    except Exception:  # noqa: BLE001
        return False
    return texto.startswith("gitdir:") and "/worktrees/" in texto


def raiz_principal(raiz: Path = RAIZ) -> Path:
    """Repositorio principal del worktree (padre del directorio git común)."""
    git = raiz / ".git"
    if git.is_file():
        texto = git.read_text(encoding="utf-8").strip()
        if texto.startswith("gitdir:"):
            gitdir = Path(texto.split(":", 1)[1].strip())
            if not gitdir.is_absolute():
                gitdir = (raiz / gitdir).resolve()
            comun = gitdir / "commondir"
            if comun.is_file():
                base = Path(comun.read_text(encoding="utf-8").strip())
                if not base.is_absolute():
                    base = (gitdir / base).resolve()
                return base.parent
            return gitdir.parents[1].parent
    return raiz


def verificar_url_backend(entorno=None) -> None:
    entorno = os.environ if entorno is None else entorno
    url = (entorno.get("AUTOCLAVE_BACKEND_URL") or "").strip()
    if not url:
        return
    host = urlparse(url).hostname or ""
    if host != HOST:
        raise SondaRechazada(f"AUTOCLAVE_BACKEND_URL no es 127.0.0.1: {url}")


def ruta_modbus(raiz: Path = RAIZ) -> Path:
    return raiz / "src" / "autoclave" / "config" / "modbus_link.json"


def verificar_modbus(raiz: Path = RAIZ) -> None:
    """El enlace del worktree debe apuntar al M31 simulado en 127.0.0.1."""
    try:
        ip = json.loads(ruta_modbus(raiz).read_text(encoding="utf-8")).get("ip")
    except Exception as ex:  # noqa: BLE001
        raise SondaRechazada(f"modbus_link.json ilegible: {ex!r}") from ex
    if ip != HOST:
        raise SondaRechazada(f"modbus_link.json del worktree apunta a {ip!r}, no a 127.0.0.1")


def verificar(raiz: Path = RAIZ, entorno=None, modbus=True, congelado=None) -> None:
    """SUI-L1: se niega fuera de un worktree, en un ejecutable congelado, con
    AUTOCLAVE_BACKEND_URL distinto de 127.0.0.1 o (con `modbus`) con el
    modbus_link.json del worktree en otra IP. Lanza SondaRechazada."""
    congelado = getattr(sys, "frozen", False) if congelado is None else congelado
    if congelado:
        raise SondaRechazada("ejecutable congelado (sys.frozen): la sonda no corre en el producto")
    if not es_worktree(raiz):
        raise SondaRechazada(f"no es un worktree: {raiz}")
    verificar_url_backend(entorno)
    if modbus:
        verificar_modbus(raiz)


# ── rutas de la sesión ──────────────────────────────────────────────────────

def carpeta_sesion(raiz: Path = RAIZ) -> Path:
    return raiz / "_sonda_ui"


def archivo_sesion(raiz: Path = RAIZ) -> Path:
    return carpeta_sesion(raiz) / "sesion.json"


def buzon(raiz: Path = RAIZ) -> Path:
    """SUI-06: en la raíz del repositorio principal (no del worktree)."""
    return raiz_principal(raiz) / "_sonda_buzon"


def bitacoras(raiz: Path = RAIZ) -> Path:
    return raiz / "docs" / "informes" / "sonda_ui" / "sesiones"


def nuevo_token() -> str:
    return secrets.token_hex(16)


def token_valido(dado, esperado) -> bool:
    if not isinstance(dado, str) or not isinstance(esperado, str) or not esperado:
        return False
    return hmac.compare_digest(dado.encode("utf-8"), esperado.encode("utf-8"))


def leer_sesion(raiz: Path = RAIZ) -> dict | None:
    try:
        return json.loads(archivo_sesion(raiz).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def escribir_json_atomico(ruta: Path, datos) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, ruta)
