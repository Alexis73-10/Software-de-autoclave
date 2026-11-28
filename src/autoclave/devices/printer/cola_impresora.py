"""Cola de Windows de la impresora térmica (ajuste 27-nov).

El software imprime siempre en la cola `Impresora_Termica` (win32_printer.
PRINTER_NAME). Cada impresora USB que se conecta por primera vez recibe un
puerto virtual nuevo (USB001, USB005, USB006...), así que al cambiar la
impresora (otro modelo o una de reemplazo) la cola seguía apuntando al puerto
de la anterior, Windows la marcaba «sin conexión» y los tickets se acumulaban
en la cola (caso del 27-nov: SUPERRISC S31 en USB006, cola en USB005 con ~148
trabajos atascados).

Aquí está lo que comparten el programa (cuenta estándar, autocorrección en
caliente) y el rol `--rol reparar-impresora` (SYSTEM, tarea del Setup):

- `puertos_usb()`: puertos USBnnn de impresora y si su dispositivo está
  conectado (registro DeviceClasses de la interfaz de impresora USB +
  CM_Locate_DevNodeW, que falla si el dispositivo no está presente).
- `reasociar()`: si el puerto de la cola no tiene impresora conectada y hay
  EXACTAMENTE UNA impresora USB conectada, apunta la cola a su puerto y le quita
  la marca «sin conexión». Con dos o más no adivina. Necesita el permiso de
  administrar la cola (lo da el Setup, paso 09, solo sobre esta cola).
- `purgar_viejos()`: borra los trabajos de más de `EDAD_MAX_TRABAJO_S`.

Nada de esto toca el control del equipo. Nunca lanza.
"""

import ctypes
import logging
import time
from datetime import timezone

logger = logging.getLogger(__name__)

# Interfaz de dispositivo de impresora USB (GUID_DEVINTERFACE_USBPRINT)
_CLAVE_USBPRINT = (r"SYSTEM\CurrentControlSet\Control\DeviceClasses"
                   r"\{28d78fad-5a12-11d1-ae5b-0000f803a8c2}")
_ATRIBUTO_SIN_CONEXION = 0x400          # PRINTER_ATTRIBUTE_WORK_OFFLINE
_ACCESO_ADMINISTRAR = 0x4 | 0x8         # PRINTER_ACCESS_ADMINISTER | USE
EDAD_MAX_TRABAJO_S = 3600               # trabajos de más de 1 h se descartan

# Resultados de reasociar()
SIN_CAMBIO = "sin_cambio"         # el puerto de la cola tiene impresora conectada
REASOCIADA = "reasociada"         # se cambió el puerto y/o se quitó «sin conexión»
SIN_IMPRESORA = "sin_impresora"   # ninguna impresora USB conectada
VARIAS = "varias"                 # dos o más conectadas: no se adivina
SIN_COLA = "sin_cola"             # la cola no existe (la crea el rol del Setup)
SIN_PERMISO = "sin_permiso"       # la cuenta no puede administrar la cola
ERROR = "error"


def _presente_cfgmgr(instancia: str) -> bool:
    """True si el dispositivo `instancia` está conectado ahora."""
    try:
        cfg = ctypes.WinDLL("cfgmgr32")
        devinst = ctypes.c_uint32()
        # CM_LOCATE_DEVNODE_NORMAL = 0: solo dispositivos presentes
        return cfg.CM_Locate_DevNodeW(ctypes.byref(devinst), ctypes.c_wchar_p(instancia), 0) == 0
    except Exception:
        logger.exception("cola_impresora: no se pudo consultar %s", instancia)
        return False


def _leer_registro() -> list[tuple[int, str, str]]:
    """[(número de puerto, descripción, instancia del dispositivo)]."""
    import winreg
    salida = []
    try:
        raiz = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _CLAVE_USBPRINT)
    except OSError:
        return salida
    with raiz:
        i = 0
        while True:
            try:
                nombre = winreg.EnumKey(raiz, i)
            except OSError:
                break
            i += 1
            try:
                with winreg.OpenKey(raiz, nombre) as sub:
                    instancia = winreg.QueryValueEx(sub, "DeviceInstance")[0]
                with winreg.OpenKey(raiz, nombre + r"\#\Device Parameters") as par:
                    numero = int(winreg.QueryValueEx(par, "Port Number")[0])
                    try:
                        desc = str(winreg.QueryValueEx(par, "Port Description")[0])
                    except OSError:
                        desc = ""
                salida.append((numero, desc, str(instancia)))
            except (OSError, ValueError, TypeError):
                continue
    return salida


def puertos_usb(leer=_leer_registro, presente=_presente_cfgmgr) -> list[dict]:
    """[{"puerto": "USB006", "descripcion": ..., "presente": bool}] por número."""
    try:
        filas = leer()
    except Exception:
        logger.exception("cola_impresora: no se pudo leer el registro de puertos")
        return []
    vistos = {}
    for numero, desc, instancia in filas:
        puerto = f"USB{numero:03d}"
        pres = bool(presente(instancia))
        # un mismo puerto puede tener entradas viejas: basta una presente
        if puerto not in vistos or pres:
            vistos[puerto] = {"puerto": puerto, "descripcion": desc, "presente": pres}
    return [vistos[p] for p in sorted(vistos)]


def _abrir(win32print, nombre, acceso):
    return win32print.OpenPrinter(nombre, {"DesiredAccess": acceso})


def reasociar(nombre: str, win32print=None, puertos=None) -> str:
    """Ver el docstring del módulo. Devuelve uno de los resultados."""
    try:
        if win32print is None:
            import win32print as _w
            win32print = _w
        lista = puertos() if callable(puertos) else puertos_usb()
        presentes = [p["puerto"] for p in lista if p["presente"]]
        try:
            h = win32print.OpenPrinter(nombre)
        except Exception:
            return SIN_COLA
        try:
            info = win32print.GetPrinter(h, 2)
        finally:
            win32print.ClosePrinter(h)
        actual = info.get("pPortName") or ""
        sin_conexion = bool(info.get("Attributes", 0) & _ATRIBUTO_SIN_CONEXION)
        if actual in presentes:
            destino = actual
        elif not presentes:
            return SIN_IMPRESORA
        elif len(presentes) > 1:
            logger.warning("cola_impresora: %d impresoras USB conectadas (%s); no se elige "
                           "ninguna", len(presentes), ", ".join(presentes))
            return VARIAS
        else:
            destino = presentes[0]
        if destino == actual and not sin_conexion:
            return SIN_CAMBIO
        try:
            h = _abrir(win32print, nombre, _ACCESO_ADMINISTRAR)
        except Exception as exc:
            logger.warning("cola_impresora: sin permiso para administrar '%s': %s", nombre, exc)
            return SIN_PERMISO
        try:
            info = win32print.GetPrinter(h, 2)
            info["pPortName"] = destino
            info["Attributes"] = info.get("Attributes", 0) & ~_ATRIBUTO_SIN_CONEXION
            info["pSecurityDescriptor"] = None   # no tocar los permisos
            info["pDevMode"] = None
            try:
                win32print.SetPrinter(h, 2, info, 0)
            except Exception as exc:
                if getattr(exc, "winerror", None) == 5 or "denegado" in str(exc).lower() \
                        or "denied" in str(exc).lower():
                    logger.warning("cola_impresora: sin permiso para cambiar '%s': %s", nombre, exc)
                    return SIN_PERMISO
                raise
        finally:
            win32print.ClosePrinter(h)
        logger.warning("cola_impresora: '%s' reasociada %s -> %s (sin conexión: %s)",
                       nombre, actual or "-", destino, sin_conexion)
        purgar_viejos(nombre, win32print=win32print)
        return REASOCIADA
    except Exception:
        logger.exception("cola_impresora: no se pudo reasociar '%s'", nombre)
        return ERROR


def _edad_s(trabajo: dict, ahora: float) -> float | None:
    enviado = trabajo.get("Submitted")
    if enviado is None:
        return None
    try:
        if hasattr(enviado, "timestamp"):
            if getattr(enviado, "tzinfo", None) is None:
                enviado = enviado.replace(tzinfo=timezone.utc)   # SYSTEMTIME = UTC
            return ahora - enviado.timestamp()
    except Exception:
        return None
    return None


def purgar_viejos(nombre: str, edad_max_s: float = EDAD_MAX_TRABAJO_S, win32print=None,
                  ahora: float | None = None) -> int:
    """Borra los trabajos de la cola con más de `edad_max_s` (tickets que
    quedaron atascados mientras la impresora no estaba). Devuelve cuántos."""
    try:
        if win32print is None:
            import win32print as _w
            win32print = _w
        ahora = time.time() if ahora is None else ahora
        h = win32print.OpenPrinter(nombre)
        borrados = 0
        try:
            for t in win32print.EnumJobs(h, 0, 999, 1):
                edad = _edad_s(t, ahora)
                if edad is not None and edad > edad_max_s:
                    try:
                        win32print.SetJob(h, t["JobId"], 0, None, win32print.JOB_CONTROL_DELETE)
                        borrados += 1
                    except Exception as exc:
                        logger.warning("cola_impresora: no se pudo borrar el trabajo %s: %s",
                                       t.get("JobId"), exc)
        finally:
            win32print.ClosePrinter(h)
        if borrados:
            logger.warning("cola_impresora: %d trabajos de más de %.0f min descartados en '%s'",
                           borrados, edad_max_s / 60, nombre)
        return borrados
    except Exception:
        logger.exception("cola_impresora: no se pudo purgar '%s'", nombre)
        return 0

