from pathlib import Path
import subprocess
from autoclave.utils.logging import logger
from autoclave.utils.archivos import escribir_texto_atomico
from autoclave.utils.paths import app_root

# Autoclave.exe no tiene consola (console=False): sin esta bandera, cada
# PowerShell o taskkill que lanza abre una ventana de terminal un instante.
_SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_PID_FILE = app_root() / "data" / "backend.pid"


def write_backend_pid(pid: int, path: Path = _PID_FILE) -> None:
    try:
        escribir_texto_atomico(path, str(pid))   # A2: atómica
    except Exception as exc:
        logger.warning("write_backend_pid: no se pudo escribir %s: %s", path, exc)


def read_backend_pid(path: Path = _PID_FILE) -> int | None:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except Exception:
        return None


def pid_existe(pid: int) -> bool:
    """Consulta inmediata, sin PowerShell. Ante un error, True: decide
    is_stale_backend_running."""
    try:
        import psutil
        return psutil.pid_exists(pid)
    except Exception:
        return True


def is_stale_backend_running(pid: int) -> bool:
    """True si el PID sigue vivo y su línea de comandos corresponde al backend
    (evita matar un PID reciclado por otro proceso no relacionado)."""
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"(Get-CimInstance Win32_Process -Filter \"ProcessId={pid}\").CommandLine"],
            capture_output=True, text=True, timeout=5,
            creationflags=_SIN_VENTANA,   # sin consola visible al abrir el programa
        )
        cmdline = (result.stdout or "").strip()
        return ("autoclave.backend.main" in cmdline or "AutoclaveBackend" in cmdline
                or "--rol backend" in cmdline)   # Autoclave.exe único (exe_unico.py)
    except Exception:
        return False


def kill_stale_backend(pid: int) -> None:
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=5,
                       creationflags=_SIN_VENTANA)
    except Exception as exc:
        logger.warning("kill_stale_backend: no se pudo terminar PID %d: %s", pid, exc)


def cleanup_stale_backend(path: Path = _PID_FILE) -> None:
    """Mata cualquier backend huérfano de una sesión anterior. Llamar antes de
    lanzar un backend nuevo, solo cuando is_backend_alive() ya dio False."""
    pid = read_backend_pid(path)
    # ARV-04: tras encender el PC el PID guardado casi nunca existe; abrir
    # PowerShell solo para saberlo retrasaba el backend (hasta 5 s)
    if pid is not None and pid_existe(pid) and is_stale_backend_running(pid):
        logger.warning(
            "Backend huérfano detectado (PID %d) — terminando antes de arrancar uno nuevo", pid
        )
        kill_stale_backend(pid)
