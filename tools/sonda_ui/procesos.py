# tools/sonda_ui/procesos.py
#
# Sonda de interacción con la UI (SUI, 25-nov): procesos de la sesión (vivo,
# terminar, lanzar desprendido). En Windows os.kill(pid, 0) no sirve para
# preguntar (0 es CTRL_C_EVENT): se usa psutil.

import subprocess
import sys

import psutil


def vivo(pid) -> bool:
    try:
        return bool(pid) and psutil.pid_exists(int(pid)) and \
            psutil.Process(int(pid)).status() != psutil.STATUS_ZOMBIE
    except Exception:  # noqa: BLE001
        return False


def terminar(pid, espera_s=10.0) -> None:
    """Termina el proceso y sus hijos; si no cierran, los mata."""
    try:
        p = psutil.Process(int(pid))
    except Exception:  # noqa: BLE001
        return
    hijos = p.children(recursive=True)
    for x in [p, *hijos]:
        try:
            x.terminate()
        except Exception:  # noqa: BLE001
            pass
    _, vivos = psutil.wait_procs([p, *hijos], timeout=espera_s)
    for x in vivos:
        try:
            x.kill()
        except Exception:  # noqa: BLE001
            pass


def lanzar(cmd, cwd, env, salida, desprendido=False):
    """Popen con la salida a un archivo; `desprendido` lo separa de la consola
    que lo lanzó (el supervisor sigue vivo al cerrar la terminal)."""
    flags = 0
    if desprendido and sys.platform == "win32":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    f = open(salida, "ab")
    return subprocess.Popen(cmd, cwd=str(cwd), env=env, stdout=f, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, creationflags=flags)
