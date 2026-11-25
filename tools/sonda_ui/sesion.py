# tools/sonda_ui/sesion.py
#
# Sonda de interacción con la UI (SUI, 25-nov): sesión con el backend real
# contra el M31 simulado y las dos pantallas QML (puerta 1 y puerta 2), cada
# una en su proceso y con su sonda (SUI-D1, SUI-02). Solo desde un worktree.
#
#   python tools/sonda_ui/sesion.py iniciar [--visible --escala 0.4] [--ancho 1200 --alto 1920]
#   python tools/sonda_ui/sesion.py estado
#   python tools/sonda_ui/sesion.py detener
#
# `iniciar` prepara los datos del worktree, genera el token, lanza el
# supervisor desprendido y espera a que las dos sondas respondan. El
# supervisor (subcomando interno `_supervisar`):
#   1. lanza tests/banco/rv_backend_simulado.py (M31 simulado en
#      127.0.0.1:15020 + backend en 127.0.0.1:8000), que reescribe el
#      modbus_link.json del worktree con 127.0.0.1;
#   2. comprueba SUI-L1 con ese archivo y lanza las dos pantallas
#      (tools/sonda_ui/lanzador.py, sondas en 127.0.0.1:18761 y :18762);
#   3. atiende el buzón de archivos (SUI-06) con el mismo despachador;
#   4. al pedir `detener`: cierra las pantallas, el backend y el simulador y
#      restaura el modbus_link.json original.
# Bitácora (SUI-L5) en docs/informes/sonda_ui/sesiones/<AAAAMMDD-HHMMSS>/.

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
for _p in (str(RAIZ / "src"), str(RAIZ)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tools.sonda_ui import despachador, limites, procesos  # noqa: E402

PUERTO_MODBUS = 15020
TOPE_INICIO_S = 240.0
TOPE_DETENER_S = 90.0


def _emitir(datos) -> None:
    print(json.dumps(datos, ensure_ascii=False, separators=(",", ":")))


def _guardar(sesion: dict) -> None:
    limites.escribir_json_atomico(limites.archivo_sesion(RAIZ), sesion)
    # copia para el chat (buzón del repositorio principal): token, puertos y
    # estado; sin pids
    copia = {k: sesion.get(k) for k in ("token", "puertos", "estado", "inicio", "bitacora", "error")}
    copia["worktree"] = str(RAIZ)
    try:
        limites.escribir_json_atomico(limites.buzon(RAIZ) / "sesion.json", copia)
    except Exception:  # noqa: BLE001
        pass


def _entorno():
    env = {**os.environ, "PYTHONPATH": str(RAIZ / "src") + os.pathsep + str(RAIZ),
           "AUTOCLAVE_REINICIO_PC": "0", "PYTHONIOENCODING": "utf-8"}
    env.pop("AUTOCLAVE_BACKEND_URL", None)
    env.pop("QT_SCALE_FACTOR", None)
    # nunca apagar Windows desde la sesión, aunque el shell lo tenga activado
    env.pop("AUTOCLAVE_APAGADO_REAL", None)
    return env


PUERTO_BACKEND = 8000


def _puertos_ocupados():
    """SUI-L1 (revisión F, hallazgo 1): la sesión solo opera un backend que
    ella misma lanzó; si algo ya escucha en sus puertos, se niega."""
    puertos = [PUERTO_BACKEND, PUERTO_MODBUS, *limites.PUERTOS.values()]
    return [p for p in puertos if procesos.escuchando(p)]


# ── iniciar / estado / detener ──────────────────────────────────────────────

def iniciar(a) -> int:
    try:
        limites.verificar(RAIZ, modbus=False)
    except limites.SondaRechazada as ex:
        _emitir({"ok": False, "error": "rechazada", "detalle": str(ex)})
        return 2
    previa = limites.leer_sesion(RAIZ)
    if previa and procesos.vivo((previa.get("pids") or {}).get("supervisor")):
        _emitir({"ok": False, "error": "sesion_activa", "estado": despachador.estado_sesion(RAIZ, previa)})
        return 1
    ocupados = _puertos_ocupados()
    if ocupados:
        _emitir({"ok": False, "error": "puertos_ocupados", "detalle":
                 f"ya escucha algo en {ocupados}: la sonda no opera un backend que no lanzó"})
        return 2
    from tools.sonda_ui import preparar_datos
    preparado = preparar_datos.preparar(RAIZ)
    marca = datetime.now().strftime("%Y%m%d-%H%M%S")
    bitacora = limites.bitacoras(RAIZ) / marca
    bitacora.mkdir(parents=True, exist_ok=True)
    sesion = {"token": limites.nuevo_token(), "puertos": {str(k): v for k, v in limites.PUERTOS.items()},
              "estado": "iniciando", "inicio": marca, "bitacora": str(bitacora),
              "visible": bool(a.visible), "escala": a.escala, "ancho": a.ancho, "alto": a.alto,
              "pids": {}}
    _guardar(sesion)
    detener = limites.carpeta_sesion(RAIZ) / "detener"
    if detener.exists():
        detener.unlink()
    sup = procesos.lanzar([sys.executable, str(Path(__file__).resolve()), "_supervisar"], RAIZ,
                          _entorno(), bitacora / "supervisor.log", desprendido=True)
    t0 = time.monotonic()      # el supervisor anota su propio pid
    while time.monotonic() - t0 < TOPE_INICIO_S:
        time.sleep(1.0)
        s = limites.leer_sesion(RAIZ) or {}
        if s.get("estado") in ("lista", "error", "detenida"):
            break
        if not procesos.vivo(sup.pid):
            break
    s = limites.leer_sesion(RAIZ) or {}
    ok = s.get("estado") == "lista"
    _emitir({"ok": ok, "estado": s.get("estado"), "error": s.get("error"), "bitacora": str(bitacora),
             "puertos": s.get("puertos"), "datos": preparado,
             "s": round(time.monotonic() - t0, 1)})
    return 0 if ok else 1


def estado(_a) -> int:
    _emitir(despachador.estado_sesion(RAIZ))
    return 0


def detener(_a) -> int:
    sesion = limites.leer_sesion(RAIZ)
    if not sesion:
        _emitir({"ok": True, "estado": "sin_sesion"})
        return 0
    marca = limites.carpeta_sesion(RAIZ) / "detener"
    marca.parent.mkdir(parents=True, exist_ok=True)
    marca.write_text("1", encoding="utf-8")
    sup = (sesion.get("pids") or {}).get("supervisor")
    t0 = time.monotonic()
    while procesos.vivo(sup) and time.monotonic() - t0 < TOPE_DETENER_S:
        time.sleep(0.5)
    if procesos.vivo(sup):
        # el supervisor no respondió: se cierra todo a la fuerza
        for pid in (sesion.get("pids") or {}).values():
            procesos.terminar(pid)
        _restaurar_modbus(sesion)
    s = limites.leer_sesion(RAIZ) or {}
    _emitir({"ok": True, "estado": s.get("estado"), "s": round(time.monotonic() - t0, 1)})
    return 0


# ── supervisor ──────────────────────────────────────────────────────────────

def _restaurar_modbus(sesion):
    original = sesion.get("modbus_original")
    if original:
        limites.ruta_modbus(RAIZ).write_text(original, encoding="utf-8")


# archivos versionados que el backend puede reescribir al cargar (migraciones
# de programas, configuración): se guardan al iniciar y se restauran al
# detener para que la sesión no ensucie el worktree
VIGILADOS = ("src/autoclave/cycles/user/*.json", "src/autoclave/config/*.json")


def _instantanea_archivos(raiz=RAIZ):
    copia = {}
    for patron in VIGILADOS:
        for f in raiz.glob(patron):
            try:
                copia[str(f)] = f.read_bytes()
            except Exception:  # noqa: BLE001
                pass
    return copia


def _restaurar_archivos(copia, raiz=RAIZ):
    restaurados = []
    for ruta, datos in copia.items():
        f = Path(ruta)
        try:
            if not f.exists() or f.read_bytes() != datos:
                f.write_bytes(datos)
                restaurados.append(f.name)
        except Exception:  # noqa: BLE001
            pass
    for patron in VIGILADOS:      # archivos nuevos que no estaban (copias, .bak con .json)
        for f in raiz.glob(patron):
            if str(f) not in copia:
                restaurados.append("nuevo: " + f.name)
    return restaurados


def _atender_buzon(raiz=RAIZ, despachar=despachador.despachar, carpeta=None, intentos=None):
    """Una pasada por el buzón: cada peticiones/<id>.json se despacha y su
    respuesta va a respuestas/<id>.json (escritura atómica). Devuelve cuántas."""
    carpeta = carpeta or limites.buzon(raiz)
    entrada = carpeta / "peticiones"
    salida = carpeta / "respuestas"
    intentos = intentos if intentos is not None else {}
    if not entrada.is_dir():
        return 0
    n = 0
    for f in sorted(entrada.glob("*.json")):
        pid = f.stem
        try:
            pet = json.loads(f.read_text(encoding="utf-8"))
        except Exception as ex:  # noqa: BLE001
            intentos[pid] = intentos.get(pid, 0) + 1
            if intentos[pid] < 5:
                continue        # quizá aún se está escribiendo
            pet, error = None, repr(ex)[:200]
        else:
            error = None
        try:
            f.unlink()
        except Exception:  # noqa: BLE001
            continue
        intentos.pop(pid, None)
        if pet is None:
            resp = {"id": pid, "ok": False, "error": "peticion_invalida", "detalle": error}
        else:
            if isinstance(pet, dict):
                pet.setdefault("id", pid)
            resp = despachar(pet, raiz=raiz, origen="buzon")
        limites.escribir_json_atomico(salida / f"{pid}.json", resp)
        n += 1
    return n


def supervisar() -> int:
    sesion = limites.leer_sesion(RAIZ)
    if not sesion:
        return 2
    try:
        limites.verificar(RAIZ, modbus=False)
        ocupados = _puertos_ocupados()
        if ocupados:
            raise limites.SondaRechazada(f"puertos ocupados {ocupados}")
    except limites.SondaRechazada as ex:
        sesion["estado"], sesion["error"] = "error", str(ex)
        _guardar(sesion)
        return 2
    bit = Path(sesion["bitacora"])
    env = _entorno()
    detener_marca = limites.carpeta_sesion(RAIZ) / "detener"
    pids = sesion.setdefault("pids", {})
    pids["supervisor"] = os.getpid()
    hijos = {}

    def fallar(motivo):
        sesion["estado"] = "error"
        sesion["error"] = motivo
        _guardar(sesion)

    archivos = _instantanea_archivos(RAIZ)
    try:
        sesion["modbus_original"] = limites.ruta_modbus(RAIZ).read_text(encoding="utf-8")
        _guardar(sesion)
        hijos["backend"] = procesos.lanzar(
            [sys.executable, str(RAIZ / "tests" / "banco" / "rv_backend_simulado.py"),
             "--puerto-modbus", str(PUERTO_MODBUS)], RAIZ, env, bit / "backend.log")
        pids["backend"] = hijos["backend"].pid
        _guardar(sesion)
        t0 = time.monotonic()
        listo = False
        while time.monotonic() - t0 < 120:
            if hijos["backend"].poll() is not None:
                break
            try:
                despachador.backend_get("/arranque", 2.0)   # /status da 503 hasta que la UI inicia el arranque
                listo = True
                break
            except Exception:  # noqa: BLE001
                time.sleep(1.0)
        if not listo:
            fallar("el backend simulado no respondió /arranque")
            return 1
        # el que responde en 8000 debe ser el backend lanzado aquí
        duenos = procesos.escuchando(PUERTO_BACKEND)
        if not duenos or not all(procesos.es_descendiente(p, hijos["backend"].pid) for p in duenos):
            fallar(f"el puerto {PUERTO_BACKEND} no es del backend de la sesión (pids {sorted(duenos)})")
            return 1
        limites.verificar(RAIZ, modbus=True)      # SUI-L1 con el archivo ya reescrito
        a = sesion
        for puerta in (1, 2):
            cmd = [sys.executable, str(RAIZ / "tools" / "sonda_ui" / "lanzador.py"),
                   "--puerta", str(puerta), "--puerto", str(limites.PUERTOS[puerta]),
                   "--ancho", str(a["ancho"]), "--alto", str(a["alto"]),
                   "--bitacora", str(bit / f"p{puerta}.jsonl"), "--capturas", str(bit / "capturas"),
                   "--capturas-buzon", str(limites.buzon(RAIZ) / "capturas")]
            if a.get("visible"):
                cmd += ["--visible", "--escala", str(a.get("escala") or 0.4)]
            hijos[f"p{puerta}"] = procesos.lanzar(cmd, RAIZ, {**env, "SONDA_UI_TOKEN": sesion["token"]},
                                                  bit / f"p{puerta}.log")
            pids[f"p{puerta}"] = hijos[f"p{puerta}"].pid
        _guardar(sesion)
        t0 = time.monotonic()
        pendientes = {1, 2}
        while pendientes and time.monotonic() - t0 < 120:
            for puerta in list(pendientes):
                if hijos[f"p{puerta}"].poll() is not None:
                    fallar(f"la pantalla {puerta} se cerró al arrancar (ver p{puerta}.log)")
                    return 1
                try:
                    r = despachador.enviar_tcp(limites.PUERTOS[puerta],
                                               {"token": sesion["token"], "op": "ping"}, 3.0)
                    if r.get("ok"):
                        pendientes.discard(puerta)
                except Exception:  # noqa: BLE001
                    pass
            time.sleep(1.0)
        if pendientes:
            fallar(f"sin respuesta de la sonda de la puerta {sorted(pendientes)}")
            return 1
        sesion["estado"] = "lista"
        _guardar(sesion)
        intentos = {}
        while not detener_marca.exists():
            try:
                _atender_buzon(RAIZ, intentos=intentos)
            except Exception as ex:  # noqa: BLE001
                print("buzón:", repr(ex), flush=True)
            caidas = [k for k, h in hijos.items() if h.poll() is not None]
            if caidas and sesion.get("caidas") != caidas:
                sesion["caidas"] = caidas
                _guardar(sesion)
            time.sleep(0.3)
        return 0
    except Exception as ex:  # noqa: BLE001
        fallar(repr(ex)[:300])
        return 1
    finally:
        for k in ("p1", "p2"):
            if k in hijos:
                procesos.terminar(hijos[k].pid)
        if "backend" in hijos and hijos["backend"].poll() is None:
            (RAIZ / "_rv_detener.txt").write_text("1", encoding="utf-8")
            try:
                hijos["backend"].wait(40)
            except Exception:  # noqa: BLE001
                procesos.terminar(hijos["backend"].pid)
        _restaurar_modbus(sesion)
        sesion["restaurados"] = _restaurar_archivos(archivos, RAIZ)
        for f in (RAIZ / "_rv_detener.txt", RAIZ / "_rv_m31.json", detener_marca):
            try:
                f.unlink()
            except FileNotFoundError:
                pass
        if sesion.get("estado") != "error":
            sesion["estado"] = "detenida"
        _guardar(sesion)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Sesión de la sonda SUI")
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("iniciar")
    i.add_argument("--visible", action="store_true")
    i.add_argument("--escala", type=float, default=0.4)
    i.add_argument("--ancho", type=int, default=1200)
    i.add_argument("--alto", type=int, default=1920)
    sub.add_parser("estado")
    sub.add_parser("detener")
    sub.add_parser("_supervisar")
    a = ap.parse_args(argv)
    if a.cmd == "iniciar":
        return iniciar(a)
    if a.cmd == "estado":
        return estado(a)
    if a.cmd == "detener":
        return detener(a)
    return supervisar()


if __name__ == "__main__":
    sys.exit(main())
