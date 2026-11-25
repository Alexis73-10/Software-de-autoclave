# tools/sonda_ui/preparar_datos.py
#
# Sonda de interacción con la UI (SUI, 25-nov): prepara los datos de
# desarrollo DEL WORKTREE para una sesión (como el worktree aislado de RV):
#   - copia data/ (solo la base y los .json de configuración) e
#     installation_profile.json del repositorio principal si faltan; la base se
#     copia con la API de respaldo de SQLite (consistente aunque esté en uso);
#   - deja la impresora deshabilitada y el correo del equipo sin envío ni
#     destinatarios;
#   - crea la cuenta de prueba del worktree (ingeniero `sondaing`), solo en la
#     base del worktree.
# Nunca escribe en el repositorio principal: se niega si un destino no queda
# dentro del worktree.
#
#   python tools/sonda_ui/preparar_datos.py

import json
import shutil
import sqlite3
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
for _p in (str(RAIZ / "src"), str(RAIZ)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tools.sonda_ui import limites  # noqa: E402

USUARIO = "sondaing"
CLAVE = "sonda1234"
NOMBRE = "Sonda ingeniero"
# solo configuración; ni registros, ni respaldos, ni el pid del backend
ARCHIVOS_DATA = ("ciclo_contador.json", "idioma.json", "unidades.json", "mantenimiento.json",
                 "mantenimiento_base.json", "impresora.json", "correo_equipo.json", "tema.json")


def _dentro(ruta: Path, raiz: Path) -> bool:
    try:
        ruta.resolve().relative_to(raiz.resolve())
        return True
    except ValueError:
        return False


def _escribir(ruta: Path, raiz: Path, datos) -> None:
    if not _dentro(ruta, raiz):
        raise limites.SondaRechazada(f"destino fuera del worktree: {ruta}")
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos, indent=2, ensure_ascii=False), encoding="utf-8")


def preparar(raiz: Path = RAIZ, principal: Path | None = None) -> dict:
    if not limites.es_worktree(raiz):
        raise limites.SondaRechazada(f"no es un worktree: {raiz}")
    principal = principal or limites.raiz_principal(raiz)
    if principal.resolve() == raiz.resolve():
        raise limites.SondaRechazada("el repositorio principal y el worktree coinciden")
    hecho = []
    datos = raiz / "data"
    base = datos / "autoclave.db"
    if not _dentro(base, raiz):
        raise limites.SondaRechazada(f"base fuera del worktree: {base}")
    if not base.exists():
        datos.mkdir(parents=True, exist_ok=True)
        origen = principal / "data" / "autoclave.db"
        if origen.exists():
            src = sqlite3.connect(f"file:{origen}?mode=ro", uri=True)
            dst = sqlite3.connect(str(base))
            try:
                src.backup(dst)
            finally:
                src.close()
                dst.close()
            hecho.append("base copiada")
        for nombre in ARCHIVOS_DATA:
            o = principal / "data" / nombre
            if o.exists() and not (datos / nombre).exists():
                shutil.copy2(o, datos / nombre)
                hecho.append(nombre)
    perfil = raiz / "installation_profile.json"
    if not perfil.exists() and (principal / "installation_profile.json").exists():
        shutil.copy2(principal / "installation_profile.json", perfil)
        hecho.append("installation_profile.json")
    _escribir(datos / "impresora.json", raiz, {"habilitada": False})
    _escribir(datos / "correo_equipo.json", raiz, {"envio_activo": False, "destinatarios": []})
    hecho.append(_cuenta(base))
    return {"worktree": str(raiz), "hecho": hecho, "usuario": USUARIO}


def _cuenta(base: Path) -> str:
    if not base.exists():
        return "sin base: la cuenta se crea en la próxima preparación"
    from autoclave.backend.contrasenas import hash_password
    from autoclave.services.domain.logging.db_manager import DbManager
    db = DbManager(base)
    try:
        if db.existe_usuario(USUARIO):
            return f"cuenta {USUARIO} ya existe"
        db.crear_usuario(NOMBRE, USUARIO, hash_password(CLAVE), "ingeniero", creado_por="sonda_ui")
        return f"cuenta {USUARIO} creada"
    finally:
        try:
            db.close()
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    print(json.dumps(preparar(), ensure_ascii=False))
