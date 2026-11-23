# core/runtime/instalacion_io.py
#
# E/S en el asistente de instalación (CMP-09, CMP-10, CMP-11, CMP-14; D4, D5,
# D6, D9 de docs/mis_plans/planeacion_composicion_modulos.md). Lo usa
# ui_qml/bridge/puente_instalacion.py, que corre sin backend.
#
#   planear     composición (la persistida o, sin archivo, la base: hasta el
#               banco no hay otra admitida), capacidad, necesidad del perfil y
#               faltantes (CMP-09). Si se puede compactar (D6: no hay
#               asignacion_io.json, asignación por defecto ni composición en la
#               carpeta de datos, y el código no es de reinstalación), la
#               asignación compactada (CMP-10); si no, la vigente sin tocar.
#               Siempre el listado de cableado (CMP-11).
#   aplicar     escribe composición, asignación por defecto del equipo y
#               asignacion_io.json (cambios respecto de la de fábrica y TODAS
#               las salidas habilitadas sin verificar: prueba de salidas, D9).
#               Devuelve las rutas creadas para que el asistente las borre si
#               después no puede escribir el perfil (nada a medias, CMP-R02).

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from autoclave.core.runtime import asignacion_io as aio
from autoclave.core.runtime import compactacion_io as cio
from autoclave.core.runtime import composicion_modulos as cm

logger = logging.getLogger(__name__)

# Módulo que agrega cada grupo (texto del faltante, CMP-09).
MODULO_POR_GRUPO = {"DI": "GAXXXA000", "DO": "GXXAX00A0", "AI_TEMP": "GXDXX0600",
                    "AI_PRES": "GXAXX0A00"}


@dataclass
class PlanIO:
    composicion: dict
    capacidad: dict
    necesidad: dict
    faltantes: dict                 # {grupo: (necesidad, capacidad)}
    compactar: bool
    asignacion: dict | None         # la que regirá (None si no se pudo armar)
    pendientes: list = field(default_factory=list)
    listado: list = field(default_factory=list)
    error: str = ""                 # código si la asignación no se pudo armar
    uso_previo: object = None       # comprobación de D6 (se repite al aplicar)

    @property
    def ok(self) -> bool:
        return not self.faltantes and self.asignacion is not None and not self.error


def _archivos(carpeta: Path) -> dict:
    return {"asignacion": aio.ArchivoAsignacion(carpeta / aio.NOMBRE_ARCHIVO),
            "defecto": cio.ArchivoDefectoEquipo(carpeta / cio.NOMBRE_ARCHIVO),
            "composicion": cm.ArchivoComposicion(carpeta / cm.NOMBRE_ARCHIVO)}


def puede_compactar(carpeta: Path, reinstalacion: bool, uso_previo=None) -> bool:
    """D6: la compactación nunca corre en un equipo ya instalado. Falla
    cerrada (SAF-01 de la revisión): no compacta si el código no es de
    primera instalación (`reinstalacion`), si hay algún archivo de E/S en la
    carpeta de datos, si `uso_previo()` (perfil existente aunque sea inválido,
    base con ciclos o `equipo_instalado`, evidencia de un cierre de fábrica)
    es verdadero o no se puede evaluar, ni ante ningún error."""
    if reinstalacion is not False:
        return False
    try:
        if any(a.existe() for a in _archivos(Path(carpeta)).values()):
            return False
        if uso_previo is not None and uso_previo() is not False:
            return False
    except Exception:
        logger.exception("Instalación: no se pudo comprobar si el equipo ya estaba instalado; "
                         "no se compacta")
        return False
    return True


def planear(io_enabled: dict, carpeta: Path, reinstalacion: bool,
            fabrica: dict | None = None, uso_previo=None) -> PlanIO:
    carpeta = Path(carpeta)
    arch = _archivos(carpeta)
    fabrica = fabrica if fabrica is not None else aio.fabrica()
    try:
        comp = cm.normalizar(arch["composicion"].leer())
        if not cm.admitida(comp):
            raise cm.ErrorComposicion("no_admitida", cm.texto(comp))
    except cm.ErrorComposicion as e:
        return PlanIO({}, {}, cio.necesidad(io_enabled, fabrica), {}, False, None,
                      error=f"composicion_{e.codigo}")
    capacidad = cm.capacidad(comp)
    necesidad = cio.necesidad(io_enabled, fabrica)
    faltan = cm.faltantes(necesidad, capacidad)
    compactar = puede_compactar(carpeta, reinstalacion, uso_previo)
    plan = PlanIO(comp, capacidad, necesidad, faltan, compactar, None)
    plan.uso_previo = uso_previo
    # SAF-08 de la revisión: sin io_enabled legible (necesidad 0 de salidas o
    # sin la sonda de cámara) no se instala con un listado vacío
    if necesidad.get("DO", 0) <= 0 or necesidad.get("AI_TEMP", 0) <= 0:
        plan.error = "io_enabled_vacio"
        return plan
    if faltan:
        return plan
    try:
        if compactar:
            plan.asignacion = cio.compactar(fabrica, io_enabled, capacidad)
            plan.pendientes = cio.pendientes_instalacion(fabrica, plan.asignacion, io_enabled)
        else:
            base = arch["defecto"].leer() or fabrica
            plan.asignacion, _datos = aio.vigente(base, arch["asignacion"])
    except aio.ErrorAsignacion as e:
        plan.error = (e.errores[0].get("codigo") if e.errores else "asignacion_invalida") or "asignacion_invalida"
        plan.asignacion = None
        return plan
    plan.listado = cio.listado(plan.asignacion, io_enabled, fabrica)
    return plan


def aplicar(plan: PlanIO, carpeta: Path, fabrica: dict | None = None) -> list[Path]:
    """Escribe lo de la compactación (solo si plan.compactar). Devuelve las
    rutas creadas. Lanza OSError / ErrorAsignacion / ErrorComposicion y, ante
    un fallo, borra lo que alcanzó a crear."""
    if not plan.ok:
        raise ValueError("plan de E/S no aplicable")
    if not plan.compactar:
        return []
    carpeta = Path(carpeta)
    # SAF-15: D6 se vuelve a comprobar justo antes de escribir
    if not puede_compactar(carpeta, False, plan.uso_previo):
        raise ValueError("el equipo ya tiene asignación de E/S: no se compacta (D6)")
    arch = _archivos(carpeta)
    fabrica = fabrica if fabrica is not None else aio.fabrica()
    creadas: list[Path] = []
    try:
        arch["composicion"].guardar(plan.composicion, "instalacion", "instalacion", compactada=True)
        creadas += [arch["composicion"].ruta, arch["composicion"].ruta_registro]
        arch["defecto"].guardar(plan.asignacion, "instalacion")
        creadas.append(arch["defecto"].ruta)
        arch["asignacion"].guardar(cio.cambios_respecto_a(fabrica, plan.asignacion), "instalacion",
                                   plan.pendientes)
        creadas.append(arch["asignacion"].ruta)
    except Exception:
        deshacer(creadas)
        raise
    logger.warning("Instalación: asignación de E/S compactada (%d funciones sin verificar: %s)",
                   len(plan.pendientes), ", ".join(plan.pendientes))
    return creadas


def deshacer(creadas: list[Path]) -> None:
    for ruta in creadas:
        for r in (Path(ruta), Path(str(ruta) + ".bak")):
            try:
                r.unlink(missing_ok=True)
            except OSError:
                logger.exception("Instalación: no se pudo borrar %s", r)
