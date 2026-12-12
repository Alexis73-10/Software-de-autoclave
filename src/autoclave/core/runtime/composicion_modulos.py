# core/runtime/composicion_modulos.py
#
# Composición de los módulos M31-U del equipo (CMP-01..06; planeación
# docs/mis_plans/planeacion_composicion_modulos.md, decisiones de Cristian del
# 21 y 23-nov).
#
#   catálogo     modelos conocidos y sus canales por grupo (CMP-01). Un modelo
#                fuera del catálogo no se admite. Agregar un modelo es un cambio
#                controlado (solicitud de cambio 62304), no una configuración
#                de campo.
#   capacidad    puertos por grupo = suma de los canales de ese grupo en la
#                composición (CMP-05).
#   mapa         dirección Modbus base de cada módulo por tipo de canal (CMP-06;
#                manual de expansiones V1.3, §4.7): continua por tipo en el
#                orden del riel; un módulo sin canales de un tipo no lo desplaza.
#   compuerta    `admitida()`: 23-nov, solo la base («código sin banco, mapa
#                fijo»). 12-dic (opción B de Cristian, sin banco): toda
#                composición con al menos un canal de cada grupo y sin superar
#                la base; el enlace usa las direcciones fijas y las cantidades
#                de la composición esperada (modbus_link._cantidades).
#   archivo      data/composicion_modulos.json (CMP-02; no va en el perfil, que
#                la aplicación no modifica, ni en modbus_link.json, que viaja
#                con el paquete): escritura atómica, respaldo con fecha y una
#                línea JSON por cambio en composicion_modulos_cambios.jsonl.
#                Sin archivo = COMPOSICION_INTERNA (CMP-04, migración); archivo
#                dañado = ErrorComposicion, nunca la interna en silencio (CMP-R06).
#
# Puro salvo `ArchivoComposicion`.

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from autoclave.protocols.modbus_link_config import (COMPOSICION_INTERNA, MAX_EXPANSIONES,
                                                    normalizar_modelo)
from autoclave.utils.archivos import escribir_texto_atomico

logger = logging.getLogger(__name__)

FORMATO = 1
NOMBRE_ARCHIVO = "composicion_modulos.json"
NOMBRE_REGISTRO = "composicion_modulos_cambios.jsonl"

# Grupos de puertos (los de core/runtime/asignacion_io.GRUPOS).
GRUPOS = ("DI", "DO", "AI_TEMP", "AI_PRES")

# Tipo de canal Modbus de cada grupo y su dirección inicial (MOD-03).
TIPO_CANAL = {"DI": "DI", "DO": "DO", "AI_TEMP": "PT100", "AI_PRES": "AI"}
DIRECCION_BASE = {"DI": 0x0000, "DO": 0x0000, "PT100": 0x0DAC, "AI": 0x0000}


@dataclass(frozen=True)
class Modelo:
    clave: str
    descripcion: str
    canales: dict          # {grupo: n}
    principal: bool = False


# CMP-01 (sección 4 de la planeación). Canales de GAXXXA000, GXXAX00A0 y
# GXDXX0600 INFERIDOS de asignacion_io.py; confirmar en banco (BCO-01).
CATALOGO: dict[str, Modelo] = {m.clave: m for m in (
    Modelo("XAXX0A00G", "principal (sus E/S figuran como esclavo ID 0)", {}, principal=True),
    Modelo("GXAXX0A00", "16 AI 4-20 mA", {"AI_PRES": 16}),
    Modelo("GAXXXA000", "16 DI", {"DI": 16}),
    Modelo("GXXAX00A0", "16 DO relé", {"DO": 16}),
    Modelo("GXDXX0600", "6 PT100", {"AI_TEMP": 6}),
)}

# CMP-06: hasta confirmar en banco cómo numera el M31 la PT100 con más de un
# módulo, el catálogo admite como máximo uno.
MAX_MODULOS_PT100 = 1


class ErrorComposicion(Exception):
    """Composición inválida: `codigo` (modelo_desconocido, principal_invalido,
    sin_esclavos, demasiados, formato, pt100_multiple, archivo_invalido,
    no_admitida) y `detalle` para el log."""

    def __init__(self, codigo: str, detalle: str = ""):
        super().__init__(f"{codigo}: {detalle}" if detalle else codigo)
        self.codigo = codigo
        self.detalle = detalle


def base() -> dict:
    """La composición base (la del equipo de pruebas), {"principal", "esclavos"}."""
    return {"principal": COMPOSICION_INTERNA["principal"],
            "esclavos": list(COMPOSICION_INTERNA["expansiones"])}


def normalizar(composicion: dict) -> dict:
    """{"principal", "esclavos"} con los modelos normalizados y comprobados
    contra el catálogo. Lanza ErrorComposicion."""
    if not isinstance(composicion, dict):
        raise ErrorComposicion("formato", "no es un objeto")
    principal = composicion.get("principal")
    esclavos = composicion.get("esclavos", composicion.get("expansiones"))
    if not isinstance(principal, str):
        raise ErrorComposicion("formato", "falta el principal")
    if not isinstance(esclavos, (list, tuple)):
        raise ErrorComposicion("formato", "faltan los esclavos")
    p = normalizar_modelo(principal)
    if p not in CATALOGO or not CATALOGO[p].principal:
        raise ErrorComposicion("principal_invalido", f"principal {principal!r} fuera del catálogo")
    if not esclavos:
        raise ErrorComposicion("sin_esclavos", "sin módulos de E/S")
    if len(esclavos) > MAX_EXPANSIONES:
        raise ErrorComposicion("demasiados", f"{len(esclavos)} esclavos (máximo {MAX_EXPANSIONES})")
    salida = []
    for i, m in enumerate(esclavos):
        if not isinstance(m, str):
            raise ErrorComposicion("formato", f"esclavo ID {i} no es texto")
        n = normalizar_modelo(m)
        if n not in CATALOGO or CATALOGO[n].principal:
            raise ErrorComposicion("modelo_desconocido", f"esclavo ID {i} {m!r} fuera del catálogo")
        salida.append(n)
    pt100 = sum(1 for n in salida if CATALOGO[n].canales.get("AI_TEMP"))
    if pt100 > MAX_MODULOS_PT100:
        raise ErrorComposicion("pt100_multiple",
                               f"{pt100} módulos PT100 (máximo {MAX_MODULOS_PT100} hasta el banco)")
    return {"principal": p, "esclavos": salida}


def iguales(a: dict, b: dict) -> bool:
    try:
        return normalizar(a) == normalizar(b)
    except ErrorComposicion:
        return False


def admitida(composicion: dict) -> bool:
    """Compuerta. 23-nov: solo la base hasta el banco (BCO-02..04).
    12-dic (opción B de Cristian Cubides, sin banco, HAZ-CMP-09): se admite
    toda composición del catálogo que tenga al menos un canal de cada grupo y
    no supere la base en ninguno (con el catálogo actual: la base o la base sin
    un módulo de DO). El enlace lee, escribe, configura y apaga solo los
    canales que existen (protocols/modbus_link._cantidades). DECISIÓN SIN
    CONFIRMAR hasta BCO-03/07."""
    try:
        cap = capacidad(composicion)
        cap_base = capacidad(base())
    except ErrorComposicion:
        return False
    return all(0 < cap[g] <= cap_base[g] for g in GRUPOS)


def capacidad(composicion: dict) -> dict:
    """{grupo: puertos} (CMP-05)."""
    comp = normalizar(composicion)
    total = {g: 0 for g in GRUPOS}
    for n in comp["esclavos"]:
        for g, c in CATALOGO[n].canales.items():
            total[g] += c
    return total


def mapa_direcciones(composicion: dict) -> list[dict]:
    """CMP-06: por esclavo (ID, modelo) y por tipo de canal, la dirección
    Modbus de su primer canal y la cantidad. La dirección de un tipo es la
    base del tipo más los canales de ese tipo en los módulos anteriores."""
    comp = normalizar(composicion)
    usados = {t: 0 for t in DIRECCION_BASE}
    salida = []
    for i, n in enumerate(comp["esclavos"]):
        tramos = {}
        for g, c in CATALOGO[n].canales.items():
            t = TIPO_CANAL[g]
            tramos[t] = {"direccion": DIRECCION_BASE[t] + usados[t], "n": c,
                         "primer_puerto": usados[t] + 1}
            usados[t] += c
        salida.append({"id": i, "modelo": n, "canales": tramos})
    return salida


def descripcion(composicion: dict) -> list[dict]:
    """Para la pantalla: por esclavo ID, modelo, descripción y canales."""
    comp = normalizar(composicion)
    return [{"id": i, "modelo": n, "descripcion": CATALOGO[n].descripcion,
             "canales": dict(CATALOGO[n].canales)} for i, n in enumerate(comp["esclavos"])]


def texto(composicion: dict) -> str:
    """Una línea para el log y la bitácora."""
    try:
        comp = normalizar(composicion)
    except ErrorComposicion:
        return repr(composicion)
    return f"{comp['principal']} + " + ", ".join(
        f"ID {i} {n}" for i, n in enumerate(comp["esclavos"]))


def faltantes(necesidad: dict, capacidad_: dict) -> dict:
    """CMP-09: {grupo: (necesidad, capacidad)} de los grupos que no alcanzan."""
    return {g: (int(necesidad.get(g, 0)), int(capacidad_.get(g, 0))) for g in GRUPOS
            if int(necesidad.get(g, 0)) > int(capacidad_.get(g, 0))}


# ── composición vigente del proceso ────────────────────────────────────────
# La fija el backend al arrancar (BackendContext.cargar_asignacion_io) antes de
# construir el enlace; devices/factory.build_modbus la usa como composición
# esperada de la conexión verificada (CMP-03). None = la base.
_vigente: dict | None = None


def fijar_vigente(composicion: dict | None) -> None:
    global _vigente
    _vigente = normalizar(composicion) if composicion is not None else None


def vigente() -> dict:
    return dict(_vigente) if _vigente is not None else base()


def para_enlace(composicion: dict) -> dict:
    """Forma de ModbusLinkConfig.composicion_esperada."""
    comp = normalizar(composicion)
    return {"principal": comp["principal"], "expansiones": list(comp["esclavos"])}


# ── archivo ────────────────────────────────────────────────────────────────

def ruta_por_defecto() -> Path:
    from autoclave.utils.paths import app_root
    return app_root() / "data" / NOMBRE_ARCHIVO


class ArchivoComposicion:
    """data/composicion_modulos.json: {"formato", "principal", "esclavos",
    "confirmado_en", "confirmado_por"}."""

    def __init__(self, ruta: Path | str | None = None):
        self.ruta = Path(ruta) if ruta is not None else ruta_por_defecto()

    @property
    def ruta_registro(self) -> Path:
        return self.ruta.with_name(NOMBRE_REGISTRO)

    def existe(self) -> bool:
        return self.ruta.exists()

    def leer(self) -> dict:
        """La composición persistida, o la base si no hay archivo (CMP-04).
        Archivo ilegible, de formato desconocido o fuera del catálogo:
        ErrorComposicion("archivo_invalido") (CMP-R06)."""
        if not self.ruta.exists():
            return {**base(), "migrada": True}
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise ErrorComposicion("archivo_invalido", f"{self.ruta.name} ilegible: {e}") from None
        if not isinstance(datos, dict) or datos.get("formato") != FORMATO:
            raise ErrorComposicion("archivo_invalido", f"{self.ruta.name} de formato desconocido")
        try:
            comp = normalizar(datos)
        except ErrorComposicion as e:
            raise ErrorComposicion("archivo_invalido", f"{self.ruta.name}: {e}") from None
        return {**comp, "confirmado_en": str(datos.get("confirmado_en") or ""),
                "confirmado_por": str(datos.get("confirmado_por") or ""), "migrada": False,
                "compactada": datos.get("compactada") is True}

    def guardar(self, composicion: dict, usuario: str, origen: str,
                ahora: datetime | None = None, compactada: bool | None = None) -> dict:
        """Escribe la composición (normalizada) con respaldo del archivo
        anterior con fecha y una línea en el registro de cambios. Devuelve la
        composición anterior ({} si no había archivo). Lanza ErrorComposicion
        u OSError (nada se escribe si falla la validación)."""
        comp = normalizar(composicion)
        ahora = ahora or datetime.now()
        anterior: dict = {}
        if self.ruta.exists():
            try:
                previo = self.ruta.read_bytes()
                sello = ahora.strftime("%Y%m%d-%H%M%S")
                self.ruta.with_name(f"{self.ruta.name}.{sello}.bak").write_bytes(previo)
                anterior = json.loads(previo.decode("utf-8"))
            except (OSError, ValueError):
                logger.exception("Composición de módulos: no se pudo respaldar %s", self.ruta.name)
                anterior = {"ilegible": True}
        # SAF-04 de la revisión: la marca de que la instalación compactó la
        # asignación se conserva en todo cambio posterior (sin ella faltaría
        # cómo saber que debe existir la asignación por defecto del equipo)
        if compactada is None:
            compactada = isinstance(anterior, dict) and anterior.get("compactada") is True
        contenido = {"formato": FORMATO, **comp, "confirmado_en": ahora.isoformat(timespec="seconds"),
                     "confirmado_por": str(usuario), "compactada": compactada is True}
        escribir_texto_atomico(self.ruta, json.dumps(contenido, ensure_ascii=False, indent=2) + "\n")
        linea = {"fecha": contenido["confirmado_en"], "usuario": str(usuario), "origen": origen,
                 "anterior": {k: anterior.get(k) for k in ("principal", "esclavos")} if anterior else None,
                 "nuevo": comp}
        try:
            with open(self.ruta_registro, "a", encoding="utf-8") as f:
                f.write(json.dumps(linea, ensure_ascii=False) + "\n")
        except OSError:
            logger.exception("Composición de módulos: no se pudo escribir %s", NOMBRE_REGISTRO)
        logger.warning("Composición de módulos guardada (%s, %s): %s", origen, usuario, texto(comp))
        return anterior
