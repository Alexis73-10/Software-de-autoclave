# tools/sonda_ui/despachador.py
#
# Sonda de interacción con la UI (SUI, 25-nov): un único camino para cada
# petición, venga de la CLI, del servidor MCP o del buzón de archivos (SUI-06).
# Valida el token de la sesión, atiende las operaciones de la sesión
# (sesion_estado, backend_status, m31 y esperar con condición de backend) y
# reenvía las demás por TCP a la sonda de la puerta (127.0.0.1, SUI-L4).
#
# No fija propiedades ni invoca métodos de la interfaz (SUI-L2). El mando del
# M31 simulado escribe solo el archivo `_rv_m31.json` del worktree, que lee
# tests/banco/rv_backend_simulado.py.

import json
import socket
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from tools.sonda_ui import limites

URL_BACKEND = "http://127.0.0.1:8000"
OPS_SESION = ("sesion_estado", "backend_status", "m31")
OPS_SONDA = ("ping", "ventanas", "instantanea", "buscar", "leer", "tocar", "tocar_en", "arrastrar",
             "dos_dedos", "teclear", "esperar", "captura", "avisos_qml", "cobertura")
CAMPOS_STATUS = ("machine_state", "fase_ciclo", "doors", "test_mode_active", "modo_fabrica",
                 "datos_vigentes", "listo_para_ciclo", "no_abrir", "vaciado_chaqueta")
ESPERA_TCP_S = 130.0


def _error(pid, codigo, detalle=""):
    r = {"id": pid, "ok": False, "error": codigo}
    if detalle:
        r["detalle"] = detalle
    return r


def _anotar(raiz, sesion, entrada):
    carpeta = (sesion or {}).get("bitacora")
    # solo en la sesión abierta: una sesión cerrada conserva su bitácora tal cual
    if not carpeta or (sesion or {}).get("estado") not in ("lista", "iniciando"):
        return
    try:
        ruta = Path(carpeta) / "sesion.jsonl"
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with open(ruta, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": datetime.now().isoformat(timespec="milliseconds"), **entrada},
                               ensure_ascii=False, default=str) + "\n")
    except Exception:  # noqa: BLE001
        pass


def enviar_tcp(puerto, pet, espera_s=ESPERA_TCP_S):
    """Una petición JSON por línea a la sonda de 127.0.0.1:puerto."""
    with socket.create_connection((limites.HOST, puerto), timeout=espera_s) as c:
        c.sendall((json.dumps(pet, ensure_ascii=False) + "\n").encode("utf-8"))
        f = c.makefile("rb")
        linea = f.readline()
    if not linea:
        raise ConnectionError("la sonda cerró la conexión sin responder")
    return json.loads(linea)


def backend_get(ruta, espera_s=3.0):
    with urllib.request.urlopen(URL_BACKEND + ruta, timeout=espera_s) as r:  # noqa: S310 (127.0.0.1 fijo)
        return json.loads(r.read().decode("utf-8"))


def _status(campos=None, completo=False):
    st = backend_get("/status")
    if completo:
        return st
    campos = campos or CAMPOS_STATUS
    r = {k: st.get(k) for k in campos if k in st}
    alarmas = st.get("alarms") or st.get("alarmas_activas")
    if isinstance(alarmas, list):
        r["alarmas"] = [a.get("id") or a.get("codigo") if isinstance(a, dict) else a for a in alarmas][:20]
    return r


def _m31(raiz, tipo, canal, valor=None, kpa=None, celsius=None, espera_s=5.0):
    espera_s = max(0.5, min(float(espera_s), limites.TOPE_ESPERA_S))
    """Mando del M31 simulado: di (DI 01-16, bool), ai (AI 01-16, µA o `kpa`
    con 4-20 mA = 0-400 kPa) o rtd (RTD 01-06, décimas o `celsius`)."""
    canal = int(canal)
    if tipo == "di":
        if not 1 <= canal <= 16:
            raise ValueError("DI de 1 a 16")
        orden = {"di": {str(canal - 1): bool(valor)}}
    elif tipo == "ai":
        if not 1 <= canal <= 16:
            raise ValueError("AI de 1 a 16")
        ua = int(round(4000 + float(kpa) / 400.0 * 16000)) if kpa is not None else int(valor)
        orden = {"corrientes": {str(canal - 1): ua}}
    elif tipo == "rtd":
        if not 1 <= canal <= 6:
            raise ValueError("RTD de 1 a 6")
        dec = int(round(float(celsius) * 10)) if celsius is not None else int(valor)
        orden = {"temperaturas": {str(canal - 1): dec}}
    else:
        raise ValueError("tipo debe ser di, ai o rtd")
    mando = raiz / "_rv_m31.json"
    t0 = time.monotonic()
    while mando.exists() and time.monotonic() - t0 < espera_s:
        time.sleep(0.1)      # la orden anterior aún no se aplicó
    if mando.exists():
        raise TimeoutError("el backend simulado no consumió la orden anterior")
    limites.escribir_json_atomico(mando, orden)
    while mando.exists() and time.monotonic() - t0 < espera_s:
        time.sleep(0.1)
    return {"orden": orden, "aplicada": not mando.exists()}


def _esperar_backend(campo, igual=None, distinto=None, tope=10):
    tope = max(0.1, min(float(tope), limites.TOPE_ESPERA_S))
    t0 = time.monotonic()
    valor = None
    while True:
        try:
            valor = backend_get("/status").get(campo)
        except Exception:  # noqa: BLE001
            valor = None
        if (igual is not None and valor == igual) or (distinto is not None and valor != distinto):
            return {"cumplida": True, "valor": valor, "s": round(time.monotonic() - t0, 2)}
        if time.monotonic() - t0 >= tope:
            return {"cumplida": False, "valor": valor, "s": round(time.monotonic() - t0, 2)}
        time.sleep(0.3)


def estado_sesion(raiz=limites.RAIZ, sesion=None):
    from tools.sonda_ui import procesos
    sesion = sesion or limites.leer_sesion(raiz)
    if not sesion:
        return {"activa": False}
    r = {"activa": sesion.get("estado") == "lista", "estado": sesion.get("estado"),
         "inicio": sesion.get("inicio"), "bitacora": sesion.get("bitacora")}
    pids = sesion.get("pids") or {}
    r["procesos"] = {k: procesos.vivo(v) for k, v in pids.items()}
    puertas = {}
    for p, puerto in (sesion.get("puertos") or {}).items():
        try:
            resp = enviar_tcp(int(puerto), {"token": sesion.get("token"), "op": "ping"}, 5.0)
            puertas[p] = resp.get("ok", False)
        except Exception:  # noqa: BLE001
            puertas[p] = False
    r["sondas"] = puertas
    try:
        r["backend"] = _status(("machine_state", "fase_ciclo"))
    except Exception as ex:  # noqa: BLE001
        r["backend"] = {"error": repr(ex)[:120]}
    if sesion.get("error"):
        r["error"] = sesion["error"]
    return r


def _puerta_de(args):
    p = args.pop("puerta", None)
    if p is None:
        ref = str(args.get("ref") or "")
        if len(ref) > 2 and ref[0] == "p" and ref[1] in "12" and ref[2] == "e":
            p = int(ref[1])
    return p


def despachar(pet, raiz=limites.RAIZ, origen="tcp"):
    """Atiende una petición {id, token, op, args}. Nunca lanza."""
    pid = pet.get("id") if isinstance(pet, dict) else None
    if not isinstance(pet, dict):
        return _error(pid, "peticion_invalida")
    sesion = limites.leer_sesion(raiz)
    if not sesion:
        return _error(pid, "sin_sesion", "inicie con: python tools/sonda_ui/sesion.py iniciar")
    if not limites.token_valido(pet.get("token"), sesion.get("token")):
        _anotar(raiz, sesion, {"origen": origen, "op": pet.get("op"), "ok": False, "error": "token_invalido"})
        return _error(pid, "token_invalido")
    op = pet.get("op")
    args = dict(pet.get("args") or {})
    try:
        limites.verificar(raiz, modbus=op != "sesion_estado")
    except limites.SondaRechazada as ex:
        _anotar(raiz, sesion, {"origen": origen, "op": op, "ok": False, "error": "rechazada",
                               "detalle": str(ex)})
        return _error(pid, "rechazada", str(ex))
    local = op in ("backend_status", "m31") or (op == "esperar" and "campo" in args)
    t0 = time.monotonic()
    try:
        if op == "sesion_estado":
            resp = {"id": pid, "ok": True, "r": estado_sesion(raiz, sesion)}
        elif op == "backend_status":
            resp = {"id": pid, "ok": True, "r": _status(args.get("campos"), bool(args.get("completo")))}
        elif op == "m31":
            resp = {"id": pid, "ok": True, "r": _m31(raiz, **args)}
        elif op == "esperar" and "campo" in args:
            args.pop("puerta", None)
            resp = {"id": pid, "ok": True, "r": _esperar_backend(**args)}
        elif op in OPS_SONDA:
            puerta = _puerta_de(args)
            puertos = sesion.get("puertos") or {}
            if str(puerta) not in puertos:
                return _error(pid, "argumentos", "falta puerta (1 o 2) o una ref p1e…/p2e…")
            if op == "captura" and origen == "buzon":
                args["destino"] = "buzon"
            resp = enviar_tcp(int(puertos[str(puerta)]),
                              {"id": pid, "token": sesion.get("token"), "op": op, "args": args})
            resp["id"] = pid
        else:
            resp = _error(pid, "operacion_desconocida", str(op))
    except TypeError as ex:
        resp = _error(pid, "argumentos", str(ex)[:200])
    except Exception as ex:  # noqa: BLE001
        resp = _error(pid, "excepcion", repr(ex)[:300])
    if local:     # las de la sonda las anota la sonda (p1.jsonl, p2.jsonl)
        _anotar(raiz, sesion, {"origen": origen, "op": op, "args": args, "ok": resp.get("ok"),
                               "ms": int((time.monotonic() - t0) * 1000), "r": resp.get("r"),
                               "error": resp.get("error")})
    return resp
