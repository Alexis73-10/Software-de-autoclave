import logging
from pathlib import Path

logger = logging.getLogger(__name__)

PRINTER_NAME = "Impresora_Termica"
# Modo de imagen de python-escpos para el logo (ver print_startup).
IMPL_IMAGEN = "bitImageColumn"

# Ajuste 27-nov (cambio de modelo de impresora): autocorrección de la cola.
# La activa el backend (activar_autocorreccion); apagada, todo es como antes
# (pruebas herméticas). Ver devices/printer/cola_impresora.py.
_AUTOCORRECCION = {"activa": False, "ultimo": None}
INTERVALO_AUTOCORRECCION_S = 10.0


def activar_autocorreccion(activa: bool = True) -> None:
    _AUTOCORRECCION["activa"] = bool(activa)
    _AUTOCORRECCION["ultimo"] = None


def _intentar_reasociar(printer_name: str) -> bool:
    """Con la cola desconectada: reasocia la cola a la impresora USB conectada
    (a lo sumo cada INTERVALO_AUTOCORRECCION_S). True si cambió algo."""
    if not _AUTOCORRECCION["activa"]:
        return False
    import time as _time
    ahora = _time.monotonic()
    ultimo = _AUTOCORRECCION["ultimo"]
    if ultimo is not None and ahora - ultimo < INTERVALO_AUTOCORRECCION_S:
        return False
    _AUTOCORRECCION["ultimo"] = ahora
    try:
        from autoclave.devices.printer import cola_impresora
        resultado = cola_impresora.reasociar(printer_name)
    except Exception:
        logger.exception("Autocorrección de la cola de impresión")
        return False
    _AUTOCORRECCION["resultado"] = resultado
    return resultado == "reasociada"


def resultado_autocorreccion() -> str | None:
    """Último resultado de cola_impresora.reasociar (para el aviso)."""
    return _AUTOCORRECCION.get("resultado")


def _cola_desconectada(printer_name: str) -> bool:
    """Ajuste 27-nov: no se envía a una cola sin conexión (Windows acepta el
    trabajo y lo guarda: al reconectar salían de golpe cientos de tickets
    viejos). Solo con la autocorrección activa (el backend)."""
    if not _AUTOCORRECCION["activa"]:
        return False
    return estado_impresora(printer_name) in ("desconectada", "no_instalada")


# B5 (tanda 4): quien quiera saber que una impresión tuvo éxito (para limpiar el
# aviso "Impresora no conectada") se registra aquí. Un observador que falle no
# afecta la impresión.
_observadores_exito: list = []


def registrar_observador_exito(callback) -> None:
    if callback not in _observadores_exito:
        _observadores_exito.append(callback)


def _avisar_exito() -> None:
    for cb in list(_observadores_exito):
        try:
            cb()
        except Exception:
            logger.exception("Observador de impresión exitosa")
_LOGO_PATH = Path(__file__).resolve().parents[2] / "images" / "Logo_Especifika.jpg"


def print_startup(text: str, printer_name: str = PRINTER_NAME) -> bool:
    """Imprime logo centrado seguido del texto del ticket en un solo trabajo."""
    try:
        from escpos.printer import Win32Raw
    except ImportError:
        logger.warning("python-escpos no disponible — usando impresión solo texto")
        return print_raw(text, printer_name)
    if _cola_desconectada(printer_name):
        logger.warning("print_startup: '%s' sin conexión; no se envía", printer_name)
        return False

    try:
        p = Win32Raw(printer_name, profile="TM-T88III")
    except Exception as exc:
        logger.warning("print_startup: no se pudo abrir impresora '%s': %s", printer_name, exc)
        return False

    try:
        if _LOGO_PATH.exists():
            from PIL import Image
            img = Image.open(_LOGO_PATH)
            w, h = img.size
            img = img.resize((int(w * 1.12), int(h * 1.12)), Image.LANCZOS)
            p.set(align="center")
            # Ajuste 27-nov (impresora SUPERRISC S31, USB 0FE6:811E): con el
            # modo raster (GS v 0, el de defecto) la impresora pierde bytes y
            # la imagen se come el texto siguiente (bloque de basura en el
            # ticket). Por columnas (ESC *) sale completo; verificado en papel.
            p.image(img, impl=IMPL_IMAGEN)
            p.set(align="left")
        p.text(text)
    except Exception as exc:
        logger.warning("print_startup: error al imprimir: %s", exc)
        try:
            p.close()
        except Exception:
            pass
        return False
    # TMG-03: el éxito se avisa solo tras cerrar el documento sin error
    try:
        p.close()
    except Exception as exc:
        logger.warning("print_startup: error al cerrar el trabajo: %s", exc)
        return False
    _avisar_exito()
    return True


def print_raw(text: str, printer_name: str = PRINTER_NAME) -> bool:
    try:
        import win32print
    except ImportError:
        logger.warning("win32print no disponible — impresión omitida")
        return False

    if _cola_desconectada(printer_name):
        logger.warning("print_raw: '%s' sin conexión; no se envía", printer_name)
        return False
    try:
        handle = win32print.OpenPrinter(printer_name)
    except Exception as exc:
        logger.warning("print_raw: no se pudo abrir impresora '%s': %s", printer_name, exc)
        return False

    try:
        win32print.StartDocPrinter(handle, 1, ("Autoclave", None, "RAW"))
        try:
            win32print.WritePrinter(handle, text.encode("cp437", errors="replace"))
        finally:
            win32print.EndDocPrinter(handle)
        _avisar_exito()
        return True
    except Exception as exc:
        logger.warning("print_raw: error al enviar datos: %s", exc)
        return False
    finally:
        win32print.ClosePrinter(handle)


# Estado que reporta el controlador a Windows (winspool.h). Un trabajo RAW se
# acepta en la cola aunque la impresora esté desconectada, así que se consulta
# antes de reimprimir para avisar en vez de dejar tickets atascados en la cola.
_ATRIBUTO_SIN_CONEXION = 0x400          # PRINTER_ATTRIBUTE_WORK_OFFLINE (USB desenchufada)
_ESTADO_DESCONECTADA = 0x80 | 0x1000    # PRINTER_STATUS_OFFLINE | NOT_AVAILABLE
_ESTADO_SIN_PAPEL = 0x10                # PRINTER_STATUS_PAPER_OUT
_ESTADO_ERROR = (0x01 | 0x02 | 0x08     # PAUSED | ERROR | PAPER_JAM
                 | 0x100000 | 0x400000)  # USER_INTERVENTION | DOOR_OPEN


def estado_impresora(printer_name: str = PRINTER_NAME) -> str:
    """"lista", "no_instalada", "desconectada", "sin_papel" o "error". Solo
    detecta lo que el controlador informa a Windows."""
    try:
        import win32print
    except ImportError:
        return "no_instalada"
    try:
        handle = win32print.OpenPrinter(printer_name)
    except Exception as exc:
        logger.warning("estado_impresora: no se pudo abrir '%s': %s", printer_name, exc)
        return "no_instalada"
    try:
        info = win32print.GetPrinter(handle, 2)
    except Exception as exc:
        logger.warning("estado_impresora: no se pudo consultar '%s': %s", printer_name, exc)
        return "error"
    finally:
        win32print.ClosePrinter(handle)

    status, atributos = info.get("Status", 0), info.get("Attributes", 0)
    if atributos & _ATRIBUTO_SIN_CONEXION or status & _ESTADO_DESCONECTADA:
        if _intentar_reasociar(printer_name):
            return estado_impresora(printer_name)
        return "desconectada"
    if status & _ESTADO_SIN_PAPEL:
        return "sin_papel"
    if status & _ESTADO_ERROR:
        return "error"
    return "lista"


# B5 (tanda 4): ¿está la impresora presente? Respuestas de `conexion_impresora`.
CONECTADA = "conectada"
DESCONECTADA = "desconectada"
DESCONOCIDA = "desconocida"


def conexion_impresora(printer_name: str = PRINTER_NAME) -> str:
    """CONECTADA, DESCONECTADA o DESCONOCIDA. No imprime nada ni gasta papel:
    enumera las impresoras de Windows y lee los atributos de la cola. "Sin
    papel" o "con error" cuentan como conectada (está presente). Si no se pudo
    consultar (sin win32print, error del servicio de impresión), DESCONOCIDA:
    quien llama no debe avisar nada."""
    try:
        import win32print
    except ImportError:
        return DESCONOCIDA
    try:
        nombres = {p[2] for p in win32print.EnumPrinters(
            win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS, None, 1)}
    except Exception as exc:
        logger.warning("conexion_impresora: no se pudo enumerar impresoras: %s", exc)
        return DESCONOCIDA
    if printer_name not in nombres:
        return DESCONECTADA
    try:
        handle = win32print.OpenPrinter(printer_name)
    except Exception as exc:
        logger.warning("conexion_impresora: no se pudo abrir '%s': %s", printer_name, exc)
        return DESCONOCIDA
    try:
        info = win32print.GetPrinter(handle, 2)
    except Exception as exc:
        logger.warning("conexion_impresora: no se pudo consultar '%s': %s", printer_name, exc)
        return DESCONOCIDA
    finally:
        win32print.ClosePrinter(handle)
    if info.get("Attributes", 0) & _ATRIBUTO_SIN_CONEXION or info.get("Status", 0) & _ESTADO_DESCONECTADA:
        if _intentar_reasociar(printer_name):
            return conexion_impresora(printer_name)
        return DESCONECTADA
    return CONECTADA
