# core/runtime/laboratorio/configuracion.py
#
# Configuración de la conexión con el Software de laboratorio:
# `<datos>/data/laboratorio.json` (para la demo se edita a mano; la pantalla
# de Opciones queda fuera de alcance). Formato (informe LAB, §Configuración):
#
#   {"habilitado": true,
#    "url": "http://192.168.50.10:8080",
#    "equipo": "AC-01",
#    "token": "lab_...",
#    "prefijos": ["LV"],
#    "tiempo_verificar_s": 2.0,     (opcional, 0,2–10)
#    "tiempo_envio_s": 5.0,         (opcional, 0,5–30)
#    "estado_cada_s": 30}           (opcional, 5–600)
#
# Ausente, ilegible, `habilitado` distinto de true o con un campo inválido =
# deshabilitado, sin error de arranque (todo queda como sin laboratorio). El
# token nunca sale de aquí salvo hacia la cabecera Authorization del cliente:
# `repr`, `publico()` y los motivos de invalidez no lo incluyen.

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from autoclave.core.runtime.laboratorio import identificador as ident

NOMBRE_ARCHIVO = "laboratorio.json"

TIEMPO_VERIFICAR_S = 2.0      # DECISIÓN SIN CONFIRMAR (objetivo del servidor < 200 ms)
TIEMPO_ENVIO_S = 5.0          # DECISIÓN SIN CONFIRMAR
ESTADO_CADA_S = 30.0          # DECISIÓN SIN CONFIRMAR

_URL = re.compile(r"^https?://[A-Za-z0-9.\-]+(:\d{1,5})?(/[\x21-\x7E]*)?$")
_EQUIPO = re.compile(r"^[\x21-\x7E]{1,32}$")
_TOKEN = re.compile(r"^[\x21-\x7E]{8,256}$")


@dataclass(frozen=True)
class ConfigLaboratorio:
    habilitado: bool = False
    url: str = ""
    equipo: str = ""
    token: str = field(default="", repr=False)
    prefijos: tuple = ()
    tiempo_verificar_s: float = TIEMPO_VERIFICAR_S
    tiempo_envio_s: float = TIEMPO_ENVIO_S
    estado_cada_s: float = ESTADO_CADA_S
    motivo: str = ""          # por qué está deshabilitado (sin el token)

    def publico(self) -> dict:
        """Lo que se puede mostrar (UI, /laboratorio/estado, log): sin token."""
        return {"habilitado": self.habilitado, "url": self.url, "equipo": self.equipo,
                "prefijos": list(self.prefijos)}


DESHABILITADO = ConfigLaboratorio()


def _numero(datos: dict, clave: str, defecto: float, minimo: float, maximo: float):
    v = datos.get(clave, defecto)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not minimo <= v <= maximo:
        raise ValueError(clave)
    return float(v)


def desde_dict(datos) -> ConfigLaboratorio:
    """Configuración validada; cualquier problema = deshabilitado con motivo."""
    if not isinstance(datos, dict):
        return ConfigLaboratorio(motivo="formato")
    if datos.get("habilitado") is not True:
        return ConfigLaboratorio(motivo="deshabilitado")
    url = datos.get("url")
    if not isinstance(url, str) or not _URL.match(url.strip()):
        return ConfigLaboratorio(motivo="url")
    equipo = datos.get("equipo")
    if not isinstance(equipo, str) or not _EQUIPO.match(equipo):
        return ConfigLaboratorio(motivo="equipo")
    token = datos.get("token")
    if not isinstance(token, str) or not _TOKEN.match(token):
        return ConfigLaboratorio(motivo="token")
    prefijos = datos.get("prefijos", [ident.PREFIJO_DEFECTO])
    if not isinstance(prefijos, list) or not prefijos or len(prefijos) > 10 \
            or not all(ident.prefijo_valido(p) for p in prefijos):
        return ConfigLaboratorio(motivo="prefijos")
    try:
        tv = _numero(datos, "tiempo_verificar_s", TIEMPO_VERIFICAR_S, 0.2, 10.0)
        te = _numero(datos, "tiempo_envio_s", TIEMPO_ENVIO_S, 0.5, 30.0)
        ec = _numero(datos, "estado_cada_s", ESTADO_CADA_S, 5.0, 600.0)
    except ValueError as e:
        return ConfigLaboratorio(motivo=str(e))
    return ConfigLaboratorio(habilitado=True, url=url.strip().rstrip("/"), equipo=equipo,
                             token=token, prefijos=tuple(dict.fromkeys(prefijos)),
                             tiempo_verificar_s=tv, tiempo_envio_s=te, estado_cada_s=ec)


def leer(ruta) -> ConfigLaboratorio:
    """Lee el archivo; ausente = deshabilitado («sin_archivo»). Nunca lanza."""
    try:
        ruta = Path(ruta)
        if not ruta.exists():
            return ConfigLaboratorio(motivo="sin_archivo")
        datos = json.loads(ruta.read_text(encoding="utf-8-sig"))
    except Exception:
        return ConfigLaboratorio(motivo="ilegible")
    try:
        return desde_dict(datos)
    except Exception:
        return ConfigLaboratorio(motivo="formato")
