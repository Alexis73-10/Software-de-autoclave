# tools/sonda_ui/cli.py
#
# Sonda de interacción con la UI (SUI, 25-nov): línea de comandos con salida
# JSON compacta (una línea), para el chat y para scripts (SUI-05).
#
#   python tools/sonda_ui/cli.py iniciar|estado|detener [opciones de sesion.py]
#   python tools/sonda_ui/cli.py <operación> [clave=valor ...] [--buzon]
#
# Ejemplos:
#   cli.py instantanea puerta=1
#   cli.py buscar puerta=1 objectName=deslizadorIniciarCiclo
#   cli.py tocar ref=p1e37
#   cli.py arrastrar ref=p1e52 dx=900
#   cli.py dos_dedos ref=p2e80 sep0=120 sep1=420 eje=x
#   cli.py teclear puerta=1 texto=sondaing
#   cli.py esperar puerta=1 objectName=tarjetaCicloEnCurso tope=20
#   cli.py esperar campo=machine_state igual=CICLO tope=20
#   cli.py m31 tipo=ai canal=2 kpa=300
#   cli.py captura puerta=2
#
# Los valores se leen como JSON si se puede (true, 12, [1,2]); si no, texto.
# El token se toma de la sesión del worktree. Con --buzon la petición va por
# el buzón de archivos (SUI-06) en lugar de TCP: misma respuesta.

import json
import sys
import time
import uuid
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
for _p in (str(RAIZ / "src"), str(RAIZ)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tools.sonda_ui import despachador, limites  # noqa: E402

TOPE_BUZON_S = 150.0


def _valor(texto):
    try:
        return json.loads(texto)
    except ValueError:
        return texto


def parsear(argv):
    op = argv[0]
    args, buzon = {}, False
    for x in argv[1:]:
        if x == "--buzon":
            buzon = True
        elif "=" in x:
            k, v = x.split("=", 1)
            args[k] = _valor(v)
        else:
            raise SystemExit(f"argumento sin clave=valor: {x}")
    return op, args, buzon


def por_buzon(pet, raiz=RAIZ, tope=TOPE_BUZON_S):
    carpeta = limites.buzon(raiz)
    pid = pet.get("id") or uuid.uuid4().hex[:12]
    pet["id"] = pid
    limites.escribir_json_atomico(carpeta / "peticiones" / f"{pid}.json", pet)
    resp_f = carpeta / "respuestas" / f"{pid}.json"
    t0 = time.monotonic()
    while time.monotonic() - t0 < tope:
        if resp_f.exists():
            try:
                resp = json.loads(resp_f.read_text(encoding="utf-8"))
            except ValueError:
                time.sleep(0.1)
                continue
            resp_f.unlink()
            return resp
        time.sleep(0.2)
    return {"id": pid, "ok": False, "error": "buzon_sin_respuesta"}


def ejecutar(op, args, buzon=False, raiz=RAIZ):
    sesion = limites.leer_sesion(raiz) or {}
    pet = {"id": uuid.uuid4().hex[:12], "token": sesion.get("token", ""), "op": op, "args": args}
    if buzon:
        return por_buzon(pet, raiz)
    return despachador.despachar(pet, raiz=raiz, origen="cli")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    if not argv or argv[0] in ("-h", "--help"):
        for linea in Path(__file__).read_text(encoding="utf-8").splitlines():
            if not linea.startswith("#"):
                break
            print(linea[2:])
        return 0
    if argv[0] in ("iniciar", "estado", "detener"):
        from tools.sonda_ui import sesion
        return sesion.main(argv)
    op, args, buzon = parsear(argv)
    resp = ejecutar(op, args, buzon)
    print(json.dumps(resp, ensure_ascii=False, separators=(",", ":")))
    return 0 if resp.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
