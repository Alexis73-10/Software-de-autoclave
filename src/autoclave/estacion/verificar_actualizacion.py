# autoclave/estacion/verificar_actualizacion.py
#
# Rol `Autoclave.exe --rol verificar-actualizacion --carpeta <dir> --resultado <json>`
# (ASI, 8-dic). Lo ejecuta como SYSTEM la tarea «Especifika Autoclave -
# Actualizar» (tools/estacion/aplicar_actualizacion.ps1) con el programa
# VIGENTE, antes de cambiar la carpeta: segunda verificación de la firma de
# Especifika y de la suma de cada archivo sobre la copia que el usuario ya no
# puede escribir (core/runtime/paquete_actualizacion.verificar_carpeta).
#
# Sin Qt, backend, red ni salidas. Salida: 0 verificada; 2 argumentos; 3
# rechazada (el código va en el JSON). El JSON es ASCII plano para que lo lea
# PowerShell 5.1 sin problemas de codificación.

import argparse
import json
import logging
import sys
from pathlib import Path

logger = logging.getLogger("autoclave.estacion.verificar_actualizacion")

SALIDA_OK = 0
SALIDA_ARGUMENTOS = 2
SALIDA_RECHAZADA = 3


def _escribir(ruta: str | None, obj: dict) -> None:
    if not ruta:
        return
    try:
        Path(ruta).write_text(json.dumps(obj, ensure_ascii=True), encoding="ascii")
    except OSError:
        logger.exception("No se pudo escribir el resultado en %s", ruta)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="verificar-actualizacion", add_help=False)
    parser.add_argument("--carpeta", required=False)
    parser.add_argument("--resultado", required=False)
    try:
        args, _resto = parser.parse_known_args(argv or [])
    except SystemExit:
        return SALIDA_ARGUMENTOS
    if not args.carpeta:
        _escribir(args.resultado, {"ok": False, "codigo": "argumentos"})
        return SALIDA_ARGUMENTOS
    from autoclave import _version as ver
    from autoclave.core.runtime import paquete_actualizacion as pa
    instalada = ver.VERSION_SEMVER
    try:
        m = pa.verificar_carpeta(Path(args.carpeta), instalada)
    except pa.ErrorPaquete as e:
        logger.error("Actualización rechazada en la segunda verificación: %s (%s)",
                     e.codigo, e.detalle)
        _escribir(args.resultado, {"ok": False, "codigo": e.codigo, "detalle": e.detalle,
                                   "instalada": instalada})
        return SALIDA_RECHAZADA
    except Exception as e:   # nunca aplicar ante un error inesperado
        logger.exception("Actualización: error inesperado en la segunda verificación")
        _escribir(args.resultado, {"ok": False, "codigo": "error",
                                   "detalle": f"{type(e).__name__}: {e}", "instalada": instalada})
        return SALIDA_RECHAZADA
    logger.warning("Actualización %s verificada (instalada %s)", m["version"], instalada)
    _escribir(args.resultado, {"ok": True, "codigo": "ok", "version": m["version"],
                               "instalada": instalada})
    return SALIDA_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
