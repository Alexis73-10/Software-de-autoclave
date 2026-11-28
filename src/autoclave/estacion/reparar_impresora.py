# autoclave/estacion/reparar_impresora.py
#
# Ajuste 27-nov: `Autoclave.exe --rol reparar-impresora`. Deja lista la cola
# de Windows de la impresora térmica aunque se cambie la impresora (otro
# modelo o una de reemplazo). Lo corre como SYSTEM la tarea programada del
# paso 09 del Setup en cada arranque de Windows, y el Setup (Instalar/Reparar).
# Requiere administrador (crear una cola y cambiar sus permisos).
#
# Recorrido:
#   1. impresoras USB conectadas (cola_impresora.puertos_usb);
#   2. sin cola `Impresora_Termica`: la crea con el controlador «Generic / Text
#      Only» (RAW, el que siempre usó el equipo) en el puerto de la única
#      impresora USB conectada; sin impresora o con varias, no la crea;
#   3. con cola: la reasocia a la impresora conectada y le quita «sin conexión»
#      (cola_impresora.reasociar);
#   4. permiso de ADMINISTRAR ESTA COLA para Usuarios (BU), para que el
#      programa (cuenta estándar) la reasocie solo si se cambia la impresora con
#      el equipo encendido; no se toca ninguna otra impresora;
#   5. descarta los trabajos atascados de más de 1 h.
#
# Códigos de salida (el script del paso 09 los anota; nunca abortan el Setup):

import logging
import os
import subprocess
import sys

from autoclave.devices.printer import cola_impresora
from autoclave.devices.printer.win32_printer import PRINTER_NAME

logger = logging.getLogger(__name__)

OK = 0                # cola lista en el puerto de la impresora conectada
SIN_ADMIN = 2         # no corre como administrador: nada cambió
SIN_IMPRESORA = 3     # ninguna impresora USB conectada (se reintenta en el próximo arranque)
ERROR = 4
VARIAS = 5            # dos o más impresoras USB conectadas: no se elige

CONTROLADOR = "Generic / Text Only"
# Administrar la impresora (LC = PRINTER_ACCESS_ADMINISTER), imprimir (SW) y
# leer permisos (RC) para Usuarios integrados (BU). Sin WD/WO: no pueden
# cambiar los permisos.
ACE_USUARIOS = "(A;;LCSWRC;;;BU)"


def _powershell(script: str, entorno: dict | None = None, tope_s: float = 60.0) -> tuple[int, str]:
    raiz = os.environ.get("SystemRoot", r"C:\Windows")
    exe = os.path.join(raiz, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    env = dict(os.environ)
    env.update(entorno or {})
    p = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                        "-Command", script], capture_output=True, text=True, timeout=tope_s,
                       env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def _existe_cola(win32print) -> bool:
    try:
        h = win32print.OpenPrinter(PRINTER_NAME)
    except Exception:
        return False
    win32print.ClosePrinter(h)
    return True


def crear_cola(puerto: str, powershell=_powershell) -> bool:
    script = (
        "$ErrorActionPreference='Stop';"
        "if (-not (Get-PrinterDriver -Name $env:AC_DRV -ErrorAction SilentlyContinue)) {"
        " Add-PrinterDriver -Name $env:AC_DRV };"
        "Add-Printer -Name $env:AC_COLA -DriverName $env:AC_DRV -PortName $env:AC_PUERTO")
    codigo, salida = powershell(script, {"AC_DRV": CONTROLADOR, "AC_COLA": PRINTER_NAME,
                                         "AC_PUERTO": puerto})
    if codigo != 0:
        logger.error("No se pudo crear la cola '%s' en %s: %s", PRINTER_NAME, puerto, salida.strip())
        return False
    logger.warning("Cola '%s' creada en %s (%s)", PRINTER_NAME, puerto, CONTROLADOR)
    return True


def dar_permiso_usuarios(powershell=_powershell) -> bool:
    script = (
        "$ErrorActionPreference='Stop';"
        "$s=(Get-Printer -Name $env:AC_COLA -Full).PermissionSDDL;"
        "if ($s -notlike ('*' + $env:AC_ACE + '*')) {"
        " Set-Printer -Name $env:AC_COLA -PermissionSDDL ($s + $env:AC_ACE); 'agregado' }"
        " else { 'ya_estaba' }")
    codigo, salida = powershell(script, {"AC_COLA": PRINTER_NAME, "AC_ACE": ACE_USUARIOS})
    if codigo != 0:
        logger.error("No se pudo dar el permiso de la cola a Usuarios: %s", salida.strip())
        return False
    logger.info("Permiso de la cola para Usuarios: %s", salida.strip())
    return True


def ejecutar(es_admin, win32print, puertos=cola_impresora.puertos_usb,
             crear=crear_cola, permiso=dar_permiso_usuarios) -> int:
    if not es_admin():
        logger.error("reparar-impresora: requiere administrador; no se cambió nada")
        return SIN_ADMIN
    lista = puertos()
    presentes = [p["puerto"] for p in lista if p["presente"]]
    logger.info("Impresoras USB: %s", ", ".join(
        f"{p['puerto']} {p['descripcion']} ({'conectada' if p['presente'] else 'ausente'})"
        for p in lista) or "ninguna")
    if not _existe_cola(win32print):
        if not presentes:
            logger.warning("Sin cola y sin impresora USB conectada: se crea en el próximo arranque")
            return SIN_IMPRESORA
        if len(presentes) > 1:
            logger.warning("Sin cola y con %d impresoras USB conectadas: no se elige", len(presentes))
            return VARIAS
        if not crear(presentes[0]):
            return ERROR
        resultado = cola_impresora.SIN_CAMBIO
    else:
        resultado = cola_impresora.reasociar(PRINTER_NAME, win32print, lambda: lista)
        logger.info("Reasociación: %s", resultado)
    ok_permiso = permiso()
    cola_impresora.purgar_viejos(PRINTER_NAME, win32print=win32print)
    if resultado == cola_impresora.SIN_IMPRESORA:
        return SIN_IMPRESORA
    if resultado == cola_impresora.VARIAS:
        return VARIAS
    if resultado in (cola_impresora.ERROR, cola_impresora.SIN_PERMISO, cola_impresora.SIN_COLA) \
            or not ok_permiso:
        return ERROR
    return OK


def main(argv=None) -> int:
    """Punto de entrada del rol. Nunca lanza."""
    try:
        if sys.platform != "win32":
            logger.error("reparar-impresora solo existe en Windows")
            return ERROR
        import win32print
        from autoclave.estacion.asociar_tactiles import _es_admin_win32
        codigo = ejecutar(_es_admin_win32, win32print)
        logger.info("reparar-impresora terminó con el código %d", codigo)
        return codigo
    except Exception:
        logger.exception("reparar-impresora falló")
        return ERROR
