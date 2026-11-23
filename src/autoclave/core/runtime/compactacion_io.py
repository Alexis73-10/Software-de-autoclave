# core/runtime/compactacion_io.py
#
# Necesidad del equipo, compactación de la asignación de E/S y asignación por
# defecto del equipo (CMP-08, CMP-10, CMP-11, CMP-12; planeación
# docs/mis_plans/planeacion_composicion_modulos.md, D4, D6, D7).
#
#   necesidad      funciones habilitadas por grupo según el perfil
#                  (io_names.leer_io_enabled(profile=...)); las retiradas por el
#                  perfil no cuentan (CMP-08).
#   compactar      SOLO en la instalación (D6): por grupo, las funciones
#                  habilitadas en el orden de su puerto de fábrica pasan a los
#                  puertos 1..N (D4/D7). Las funciones que este equipo no usa
#                  siguen teniendo puerto (el modelo de asignación exige uno por
#                  función: aplicar_en_memoria, SEN-06 de R8); van detrás de las
#                  habilitadas, en su orden de fábrica, de modo que los puertos
#                  de las habilitadas quedan juntos al principio. DECISIÓN SIN
#                  CONFIRMAR: CMP-10 dice que N+1.. «quedan libres»; con la
#                  composición base todas las funciones caben. Una composición
#                  con menos puertos que funciones (posible solo tras el banco)
#                  necesita antes poder dejar una función sin puerto: hasta
#                  entonces compactar() lo rechaza (`sin_puerto`).
#   por defecto    data/asignacion_defecto_equipo.json: la asignación compactada
#                  de la instalación (CMP-10/12). «Restablecer asignación por
#                  defecto» vuelve a ella sin recalcular (backend/context.py la
#                  usa como base en lugar de la de fábrica).
#
# Puro salvo `ArchivoDefectoEquipo`.

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

from autoclave.core.runtime import asignacion_io as aio
from autoclave.utils.archivos import escribir_texto_atomico

logger = logging.getLogger(__name__)

FORMATO = 1
NOMBRE_ARCHIVO = "asignacion_defecto_equipo.json"
NOMBRE_LISTADO = "listado_cableado.txt"


def habilitadas(io_enabled: dict, fabrica: dict) -> dict:
    """{grupo: [funcion canónica]} habilitadas en el equipo que tienen puerto
    de fábrica (las retiradas o desconocidas se omiten)."""
    salida = {g: [] for g in aio.GRUPOS}
    for tipo in aio.TIPOS:
        for nombre in (io_enabled or {}).get(tipo) or []:
            f = aio.canonico(str(nombre))
            if aio.es_retirada(f) or f not in (fabrica.get(tipo) or {}):
                continue
            g = aio.grupo(tipo, f)
            if f not in salida[g]:
                salida[g].append(f)
    return salida


def necesidad(io_enabled: dict, fabrica: dict | None = None) -> dict:
    """CMP-08: {grupo: n} de funciones habilitadas."""
    fabrica = fabrica if fabrica is not None else aio.fabrica_codigo()
    return {g: len(fs) for g, fs in habilitadas(io_enabled, fabrica).items()}


def _tipo(grupo: str) -> str:
    return "AI" if grupo in ("AI_TEMP", "AI_PRES") else grupo


def compactar(fabrica: dict, io_enabled: dict, capacidad: dict) -> dict:
    """CMP-10: asignación COMPLETA {tipo: {funcion: puerto}} compactada. Lanza
    aio.ErrorAsignacion (`capacidad_insuficiente` si las habilitadas no caben,
    `sin_puerto` si no caben las no usadas; ver la cabecera)."""
    hab = habilitadas(io_enabled, fabrica)
    salida = {t: {} for t in aio.TIPOS}
    errores = []
    for g in aio.GRUPOS:
        tipo = _tipo(g)
        en_grupo = [(p, f) for f, p in (fabrica.get(tipo) or {}).items() if aio.grupo(tipo, f) == g]
        orden = [f for _, f in sorted(en_grupo, key=lambda x: (x[0], x[1]))]
        usadas = [f for f in orden if f in hab[g]]
        no_usadas = [f for f in orden if f not in hab[g]]
        cap = int(capacidad.get(g, 0))
        if len(usadas) > cap:
            errores.append({"codigo": "capacidad_insuficiente", "funcion": "", "puerto": None,
                            "grupo": g, "necesidad": len(usadas), "capacidad": cap})
            continue
        if len(usadas) + len(no_usadas) > cap:
            errores.append({"codigo": "sin_puerto", "funcion": "", "puerto": None, "grupo": g,
                            "necesidad": len(usadas) + len(no_usadas), "capacidad": cap})
            continue
        for i, f in enumerate(usadas + no_usadas, start=1):
            salida[tipo][f] = i
    if errores:
        raise aio.ErrorAsignacion(errores)
    errores = aio.validar(salida)
    if errores:
        raise aio.ErrorAsignacion(errores)
    return salida


def pendientes_instalacion(fabrica: dict, compactada: dict, io_enabled: dict) -> list[str]:
    """CMP-14: funciones que quedan sin verificar tras la instalación: TODAS
    las salidas habilitadas (prueba de salidas una por una, D9) y las
    entradas habilitadas que cambiaron de puerto respecto de la de fábrica."""
    hab = habilitadas(io_enabled, fabrica)
    salida = set()
    for g, fs in hab.items():
        tipo = _tipo(g)
        for f in fs:
            if tipo == "DO" or (fabrica.get(tipo) or {}).get(f) != (compactada.get(tipo) or {}).get(f):
                salida.add(aio.clave(tipo, f))
    return sorted(salida)


def listado(asignacion: dict, io_enabled: dict, fabrica: dict) -> list[dict]:
    """CMP-11: filas {grupo, puerto, etiqueta, funcion, clave_i18n, usada} por
    grupo y puerto, solo de las funciones habilitadas (las no usadas no se
    cablean)."""
    hab = habilitadas(io_enabled, fabrica)
    filas = []
    for g in aio.GRUPOS:
        tipo = _tipo(g)
        for f in sorted(hab[g], key=lambda x: (asignacion.get(tipo) or {}).get(x, 0)):
            p = (asignacion.get(tipo) or {}).get(f)
            filas.append({"grupo": g, "puerto": p, "etiqueta": aio.etiqueta_grupo(g, p),
                          "funcion": f, "clave_i18n": f"io.{tipo.lower()}.{f}"})
    return filas


def texto_listado(filas: list[dict], nombre=lambda fila: fila["funcion"], encabezado: str = "") -> str:
    """CMP-11: texto plano del listado de cableado (una línea por puerto)."""
    lineas = [encabezado] if encabezado else []
    grupo_actual = None
    for fila in filas:
        if fila["grupo"] != grupo_actual:
            grupo_actual = fila["grupo"]
            lineas.append("")
            lineas.append(f"[{aio.etiqueta_grupo(grupo_actual, 1).split()[0]}]")
        lineas.append(f"{fila['etiqueta']}  {nombre(fila)}")
    return "\r\n".join(lineas).lstrip("\r\n") + "\r\n"


def cambios_respecto_a(fabrica: dict, asignacion: dict) -> dict:
    """{clave de función: puerto} donde `asignacion` difiere de `fabrica`
    (lo que se guarda en asignacion_io.json)."""
    return {f: d[2] for f, d in aio.diferencias(fabrica, asignacion).items()}


# ── asignación por defecto del equipo (CMP-12) ─────────────────────────────

def ruta_por_defecto() -> Path:
    from autoclave.utils.paths import app_root
    return app_root() / "data" / NOMBRE_ARCHIVO


class ArchivoDefectoEquipo:
    """data/asignacion_defecto_equipo.json: {"formato", "asignacion": {tipo:
    {funcion: puerto}}, "creado_en", "origen"}. Ausente: rige la de fábrica.
    Ilegible o inválido: aio.ErrorAsignacion (nunca la de fábrica en silencio)."""

    def __init__(self, ruta: Path | str | None = None):
        self.ruta = Path(ruta) if ruta is not None else ruta_por_defecto()

    def existe(self) -> bool:
        return self.ruta.exists()

    def leer(self) -> dict | None:
        if not self.ruta.exists():
            return None
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise aio.ErrorAsignacion([{"codigo": "defecto_ilegible", "funcion": "",
                                        "puerto": None, "detalle": type(e).__name__}])
        asignacion = datos.get("asignacion") if isinstance(datos, dict) else None
        if (not isinstance(datos, dict) or datos.get("formato") != FORMATO
                or not isinstance(asignacion, dict)
                or not all(isinstance(asignacion.get(t), dict) for t in aio.TIPOS)):
            raise aio.ErrorAsignacion([{"codigo": "defecto_invalido", "funcion": "", "puerto": None}])
        base = aio.fabrica_codigo()
        salida = {t: {} for t in aio.TIPOS}
        errores = []
        for t in aio.TIPOS:
            for f, p in aio.quitar_retiradas(asignacion[t], self.ruta.name).items():
                if f not in base[t]:
                    errores.append({"codigo": "funcion_desconocida", "funcion": str(f), "puerto": p})
                    continue
                salida[t][f] = p
            for f in base[t]:
                if f not in salida[t]:
                    errores.append({"codigo": "defecto_incompleto", "funcion": aio.clave(t, f),
                                    "puerto": None})
        errores += aio.validar(salida)
        if errores:
            raise aio.ErrorAsignacion(errores)
        return salida

    def guardar(self, asignacion: dict, origen: str, ahora: datetime | None = None) -> None:
        errores = aio.validar(asignacion)
        if errores:
            raise aio.ErrorAsignacion(errores)
        datos = {"formato": FORMATO,
                 "asignacion": {t: dict(sorted((asignacion.get(t) or {}).items())) for t in aio.TIPOS},
                 "creado_en": (ahora or datetime.now()).isoformat(timespec="seconds"),
                 "origen": origen}
        escribir_texto_atomico(self.ruta, json.dumps(datos, ensure_ascii=False, indent=2) + "\n",
                               respaldo=True)
