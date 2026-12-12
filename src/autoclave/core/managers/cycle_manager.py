
import copy
import json
import math
import os
import sys
import logging
from autoclave.utils.resources import (resource_path, sembrar_faltantes_usuario, _FABRICA_LEGADA,
                                       fabrica_borrados)
from autoclave.core.runtime.sensores_ciclo import asignacion_por_omision, interpretar_asignacion
from autoclave.core.managers import catalogo_parametros

logger = logging.getLogger(__name__)

# Ajuste 27-nov: JSON de cycles/user que no son programas. numeros_usados.json
# (gestion_programas.NUMEROS_USADOS; no se importa por la dependencia circular,
# una prueba verifica que coinciden) se cargaba como programa, fallaba por no
# tener cycle_id y degradaba el arranque con ARR_CICLO_CORRUPTO en cada
# encendido (log del equipo del 7-nov).
ARCHIVOS_NO_PROGRAMA = frozenset({"numeros_usados.json"})

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _numero_de_ciclo(valor) -> int | None:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 1:
        return None
    return valor


def es_seleccionable(cycle, cap=None) -> bool:
    """El operador puede elegir este programa en Preciclo: de usuario, con
    número, habilitado, no dañado y, si es de líquidos, en un equipo con esa
    capacidad (`cap.has_liquids` distinto de False). Es la regla de
    /programas/seleccionables; el arranque la usa para preseleccionar (2-dic:
    un Bowie & Dick sin copia de usuario o sin número salía preseleccionado
    sin estar en el listado). Nunca lanza: ante un error, False."""
    try:
        if getattr(cycle, "number", None) is None or getattr(cycle, "source", "user") != "user":
            return False
        if getattr(cycle, "danado", None) or getattr(cycle, "habilitado", True) is False:
            return False
        if getattr(cap, "has_liquids", None) is False:
            try:
                liquido = cycle.get_param("globals", "tipo_carga", default="solido") == "liquido"
            except Exception:
                liquido = False
            if liquido:
                return False
        return True
    except Exception:
        return False


# Parámetros vinculados (T-17, decisión de Cristian Cubides 2026-10-10): deben valer
# siempre lo mismo; editar uno ajusta el otro en la misma operación, tanto en
# el programa almacenado como en la copia del ciclo en curso.
_VINCULADOS = (
    (("calentamiento", "temperatura_calentamiento"),
     ("esterilizacion", "temperatura_esterilizacion")),
)


# R1-P3 (tanda 7, decisión 1.3 de Cristian Cubides): `rango_calentamiento` era a la vez
# banda de temperatura (°C) y de presión (kPa) en calentamiento.py. Se separa en
# dos parámetros de clase "diferencia" con el mismo defecto. Un programa viejo
# (archivo, defecto del hospital, .bak o instantánea de recuperación) se migra
# al construir el Cycle copiando el valor a los dos; el archivo queda migrado la
# próxima vez que se guarde.
_RANGO_VIEJO = "rango_calentamiento"
_RANGOS_NUEVOS = (("rango_calentamiento_temp", "°C"), ("rango_calentamiento_pres", "kPa"))
# SAF-04 / SEN-07a (revisión Q1): defecto de fábrica (mismo que el catálogo de
# los perfiles) cuando el viejo no es un dict y no se puede copiar
_RANGO_DEFECTO = {"value": 2.0, "type": "float", "clase": "diferencia", "min": 0, "max": 30}


# Tanda 12: claves nuevas con su defecto (C-05.3 y C-13.4). Un programa sin
# ellas las recibe al cargar (sin aviso: no cambia ningún valor existente).
_CLAVES_NUEVAS_T12 = (
    ("globals", "delta_temp_chaqueta",
     {"value": catalogo_parametros.DELTA_TEMP_CHAQUETA_DEFECTO, "type": "float", "unit": "°C",
      "clase": "diferencia", "min": 0, "max": 5}),
    ("globals", "margen_flujo_chaqueta",
     {"value": catalogo_parametros.MARGEN_FLUJO_CHAQUETA_DEFECTO, "type": "float", "unit": "kPa",
      "clase": "diferencia", "min": 0, "max": 40}),
    ("esterilizacion", "timeout_excursion_referencia",
     {"value": catalogo_parametros.TIMEOUT_EXCURSION_REFERENCIA_DEFECTO, "type": "int",
      "unit": "min", "min": 1, "max": 30}),
)
# C-04.4 (tanda 12): migración CORRECTIVA. Un presion_add_* sobre el máximo
# del catálogo (30 kPa; el B&D de usuario traía 99) baja a 9 kPa. Queda en
# `correcciones` para que el backend la registre en la auditoría de
# parámetros y active el aviso SIS-06 (no basta el log).
_PRESION_ADD = (("calentamiento", "presion_add_calentamiento"),
                ("esterilizacion", "presion_add_esterilizacion"))

# Tanda 16: claves nuevas con su defecto (VCH §5 y D-14.5), mismo patrón que
# _CLAVES_NUEVAS_T12 (sin aviso: no cambia ningún valor existente)
_HISTERESIS_CIERRE = {"value": catalogo_parametros.HISTERESIS_CIERRE_CAMARA_DEFECTO,
                      "type": "float", "unit": "kPa", "clase": "diferencia", "min": 1, "max": 10}
_CLAVES_NUEVAS_T16 = (
    ("calentamiento", "histeresis_cierre_camara", _HISTERESIS_CIERRE),
    ("esterilizacion", "histeresis_cierre_camara", _HISTERESIS_CIERRE),
    ("esterilizacion", "max_reinicios_exposicion",
     {"value": catalogo_parametros.MAX_REINICIOS_EXPOSICION_DEFECTO, "type": "int",
      "min": 0, "max": 10}),
)


# Tanda 28 (A14-M2): margen_chaqueta_est al final de esterilizacion, mismo
# patrón (sin aviso: no cambia ningún valor existente). Va junto a
# histeresis_cierre_camara si el programa la tiene.
_CLAVES_NUEVAS_T28 = (
    ("esterilizacion", "margen_chaqueta_est",
     {"value": catalogo_parametros.MARGEN_CHAQUETA_EST_DEFECTO, "type": "float", "unit": "kPa",
      "clase": "diferencia", "min": 2, "max": 30}),
)


# Tanda 28 (A12): parámetros nuevos del paso DECOMPRESION del prevacío, al
# final de la sección. A diferencia de las claves anteriores, CAMBIAN el
# comportamiento de un programa existente (antes el umbral era el
# rango_presion_atm del equipo y el paso no tenía tiempo límite): cada
# agregado queda en `agregadas` para la auditoría (sin SIS-06) y el JSON de
# usuario se reescribe con .bak, igual que una migración correctiva.
_CLAVES_NUEVAS_A12 = (
    ("prevacio", "presion_inicio_vacio",
     {"value": catalogo_parametros.PRESION_INICIO_VACIO_DEFECTO, "type": "float", "unit": "kPa",
      "clase": "diferencia", "min": 2, "max": 15}, "kPa"),
    ("prevacio", "timeout_descompresion",
     {"value": catalogo_parametros.TIMEOUT_DESCOMPRESION_DEFECTO, "type": "int", "unit": "min",
      "min": 1, "max": 30}, "min"),
)


def _agregar_claves_a12(parameters: dict, agregadas) -> bool:
    """A12: agrega presion_inicio_vacio y timeout_descompresion con su
    defecto si faltan (solo en un programa con sección prevacio). Cada
    agregado va a `agregadas` (si no es None) con origen «migración tanda 28
    (A12)». Solo agrega: nunca cambia un valor existente."""
    seccion = parameters.get("prevacio")
    if not isinstance(seccion, dict):
        return False
    cambio = False
    for fase, clave, hoja, unidad in _CLAVES_NUEVAS_A12:
        if clave in seccion:
            continue
        seccion[clave] = copy.deepcopy(hoja)
        cambio = True
        logger.warning("Programa sin %s.%s: agregado con el defecto %g %s (%s)", fase, clave,
                       hoja["value"], unidad, catalogo_parametros.ORIGEN_MIGRACION_T28_A12)
        if agregadas is not None:
            agregadas.append({"fase": fase, "parametro": clave, "anterior": None,
                              "nuevo": hoja["value"], "unidad": unidad,
                              "origen": catalogo_parametros.ORIGEN_MIGRACION_T28_A12})
    return cambio


# Tanda 29 (T29-03): presion_fin_descompresion, mismo patrón que A12 (cambia
# el comportamiento de un programa existente: auditoría y .bak, sin SIS-06).
# Va después de tiempo_pre_despresurizacion si el programa lo tiene.
_CLAVE_FIN_DESCOMPRESION = (
    "descompresion", "presion_fin_descompresion",
    {"value": catalogo_parametros.PRESION_FIN_DESCOMPRESION_DEFECTO, "type": "float",
     "unit": "kPa", "clase": "diferencia", "min": 2, "max": 20}, "kPa")


def _agregar_clave_t29_03(parameters: dict, agregadas) -> bool:
    """T29-03: agrega presion_fin_descompresion con su defecto si falta (solo
    en un programa con sección descompresion). El agregado va a `agregadas`
    (si no es None) con origen «migración tanda 29 (T29-03)». Solo agrega."""
    fase, clave, hoja, unidad = _CLAVE_FIN_DESCOMPRESION
    seccion = parameters.get(fase)
    if not isinstance(seccion, dict) or clave in seccion:
        return False
    ancla = "tiempo_pre_despresurizacion"
    if ancla in seccion:
        nuevo = {}
        for k, v in seccion.items():
            nuevo[k] = v
            if k == ancla:
                nuevo[clave] = copy.deepcopy(hoja)
        seccion.clear()
        seccion.update(nuevo)
    else:
        seccion[clave] = copy.deepcopy(hoja)
    origen = catalogo_parametros.ORIGEN_MIGRACION_T29_03
    logger.warning("Programa sin %s.%s: agregado con el defecto %g %s (%s)", fase, clave,
                   hoja["value"], unidad, origen)
    if agregadas is not None:
        agregadas.append({"fase": fase, "parametro": clave, "anterior": None,
                          "nuevo": hoja["value"], "unidad": unidad, "origen": origen})
    return True


# Tanda 32 (LIQ-01 y LIQ-03): parámetros nuevos de los modos 4 y 5 de
# descompresión y retiro del drenaje de chaqueta pulsado. Mismo patrón que
# A12/T29-03 (cambia el comportamiento de un programa existente): cada
# agregado y cada retiro va a `agregadas` (auditoría param_ciclo_cambio con
# origen «migración tanda 32», sin SIS-06) y el JSON de usuario se reescribe
# con .bak. Un retiro lleva el valor anterior y nuevo None. Los agregados van
# antes de `timeout` del modo (o al final si no lo tiene).
_LIQ01_HOJAS = (
    ("presion_despresurizacion_chaqueta",
     {"value": catalogo_parametros.PRESION_DESPRESURIZACION_CHAQUETA_DEFECTO, "type": "float",
      "unit": "kPa", "clase": "diferencia", "min": 5, "max": 50}, "kPa"),
    ("timeout_despresurizacion_chaqueta",
     {"value": catalogo_parametros.TIMEOUT_DESPRESURIZACION_CHAQUETA_DEFECTO, "type": "int",
      "unit": "min", "min": 1, "max": 15}, "min"),
    ("timeout_presurizacion_enfriamiento",
     {"value": catalogo_parametros.TIMEOUT_PRESURIZACION_ENFRIAMIENTO_DEFECTO, "type": "int",
      "unit": "min", "min": 1, "max": 15}, "min"),
)
_LIQ03_HOJAS = (
    ("descompresion_lenta_rapida",
     {"value": catalogo_parametros.DESCOMPRESION_LENTA_RAPIDA_DEFECTO, "type": "bool",
      "unit": ""}, ""),
    ("presion_cambio",
     {"value": catalogo_parametros.PRESION_CAMBIO_MODO_5_DEFECTO, "type": "int", "unit": "kPa",
      "clase": "absoluto", "min": 0, "max": 500}, "kPa"),
)
_CLAVES_NUEVAS_T32 = {"modo_4": _LIQ01_HOJAS, "modo_5": _LIQ01_HOJAS + _LIQ03_HOJAS}


def _migrar_t32(parameters: dict, agregadas) -> bool:
    """LIQ-01/LIQ-03 (tanda 32): en descompresion.modo_4 y modo_5 (solo si
    existen) quita tiempo_apertura_chaqueta y tiempo_cierre_chaqueta y agrega
    con su defecto los parámetros nuevos que falten. Nunca cambia el valor de
    un parámetro existente; idempotente. Otros modos no se tocan."""
    desc = parameters.get("descompresion")
    if not isinstance(desc, dict):
        return False
    origen = catalogo_parametros.ORIGEN_MIGRACION_T32
    cambio = False
    for modo, hojas in _CLAVES_NUEVAS_T32.items():
        seccion = desc.get(modo)
        if not isinstance(seccion, dict):
            continue
        registros = []
        for clave in catalogo_parametros.PARAMETROS_RETIRADOS_T32:
            if clave not in seccion:
                continue
            viejo = seccion[clave]
            anterior = viejo.get("value") if isinstance(viejo, dict) else viejo
            registros.append({"fase": "descompresion", "parametro": f"{modo}.{clave}",
                              "anterior": anterior, "nuevo": None,
                              "unidad": (viejo.get("unit") if isinstance(viejo, dict) else "") or "",
                              "origen": origen})
            logger.warning("Programa con descompresion.%s.%s = %r: parámetro retirado (%s)",
                           modo, clave, anterior, origen)
        faltan = [(c, h, u) for c, h, u in hojas if c not in seccion]
        if not registros and not faltan:
            continue
        nuevo, puestas = {}, False
        for k, v in seccion.items():
            if k in catalogo_parametros.PARAMETROS_RETIRADOS_T32:
                continue
            if k == "timeout" and not puestas:
                nuevo.update({c: copy.deepcopy(h) for c, h, _ in faltan})
                puestas = True
            nuevo[k] = v
        if not puestas:
            nuevo.update({c: copy.deepcopy(h) for c, h, _ in faltan})
        seccion.clear()
        seccion.update(nuevo)
        for clave, hoja, unidad in faltan:
            logger.warning("Programa sin descompresion.%s.%s: agregado con el defecto %r %s (%s)",
                           modo, clave, hoja["value"], unidad, origen)
            registros.append({"fase": "descompresion", "parametro": f"{modo}.{clave}",
                              "anterior": None, "nuevo": hoja["value"], "unidad": unidad,
                              "origen": origen})
        if agregadas is not None:
            agregadas.extend(registros)
        cambio = True
    return cambio


# Ajuste 10-nov: escape_lento_on/off de descompresion (después de
# presion_fin_descompresion) y margen_fallo_contrapresion de modo_4/modo_5
# (antes de `timeout`). Solo agrega con el defecto, con auditoría y .bak, sin
# SIS-06; idempotente; nunca cambia un valor existente.
_HOJAS_DESC_AJ10 = (
    ("escape_lento_on",
     {"value": catalogo_parametros.ESCAPE_LENTO_ON_DESCOMPRESION_DEFECTO, "type": "int",
      "unit": "seg", "min": 1, "max": 1000}, "seg"),
    ("escape_lento_off",
     {"value": catalogo_parametros.ESCAPE_LENTO_OFF_DESCOMPRESION_DEFECTO, "type": "int",
      "unit": "seg", "min": 0, "max": 1000}, "seg"),
)
_HOJA_MARGEN_FALLO = (
    "margen_fallo_contrapresion",
    {"value": catalogo_parametros.MARGEN_FALLO_CONTRAPRESION_DEFECTO, "type": "float",
     "unit": "kPa", "clase": "diferencia", "min": 0, "max": 30}, "kPa")


def _insertar(seccion: dict, nuevas: list, ancla: str | None, antes_de: str | None) -> None:
    """Reconstruye `seccion` con las hojas nuevas después de `ancla` o, si no
    está, antes de `antes_de` o al final."""
    nuevo, puestas = {}, False
    for k, v in seccion.items():
        if antes_de is not None and k == antes_de and ancla not in seccion and not puestas:
            nuevo.update(nuevas)
            puestas = True
        nuevo[k] = v
        if ancla is not None and k == ancla:
            nuevo.update(nuevas)
            puestas = True
    if not puestas:
        nuevo.update(nuevas)
    seccion.clear()
    seccion.update(nuevo)


def _agregar_claves_aj10nov(parameters: dict, agregadas) -> bool:
    """Ajuste 10-nov: agrega con su defecto los parámetros nuevos de
    descompresión que falten (pulsos del escape lento y margen de fallo de la
    contrapresión de los modos 4 y 5)."""
    desc = parameters.get("descompresion")
    if not isinstance(desc, dict):
        return False
    origen = catalogo_parametros.ORIGEN_MIGRACION_AJ_10NOV
    registros = []

    def _agregar(seccion, prefijo, items, ancla, antes_de):
        faltan = [(c, h, u) for c, h, u in items if c not in seccion]
        if not faltan:
            return
        _insertar(seccion, [(c, copy.deepcopy(h)) for c, h, _ in faltan], ancla, antes_de)
        for clave, hoja, unidad in faltan:
            logger.warning("Programa sin descompresion.%s%s: agregado con el defecto %r %s (%s)",
                           prefijo, clave, hoja["value"], unidad, origen)
            registros.append({"fase": "descompresion", "parametro": f"{prefijo}{clave}",
                              "anterior": None, "nuevo": hoja["value"], "unidad": unidad,
                              "origen": origen})

    _agregar(desc, "", _HOJAS_DESC_AJ10, "presion_fin_descompresion", "modo_1")
    for modo in ("modo_4", "modo_5"):
        seccion = desc.get(modo)
        if isinstance(seccion, dict):
            _agregar(seccion, f"{modo}.", (_HOJA_MARGEN_FALLO,), None, "timeout")
    if not registros:
        return False
    if agregadas is not None:
        agregadas.extend(registros)
    return True


def _retirar_sin_efecto(parameters: dict, agregadas) -> bool:
    """9-nov: quita de un programa viejo la sección «estabilizacion» (la
    estabilización se fusionó en CALENTAMIENTO) y globals.enfriar_chaqueta_secado,
    que ningún módulo del control lee. Cada parámetro retirado va a `agregadas`
    (auditoría param_ciclo_cambio con valor anterior y nuevo None, sin SIS-06) y
    el JSON de usuario se reescribe con .bak. Nunca toca otro parámetro;
    idempotente."""
    origen = catalogo_parametros.ORIGEN_RETIRO_SIN_EFECTO
    registros = []

    def _anotar(fase, clave, hoja):
        anterior = hoja.get("value") if isinstance(hoja, dict) else hoja
        registros.append({"fase": fase, "parametro": clave, "anterior": anterior, "nuevo": None,
                          "unidad": (hoja.get("unit") if isinstance(hoja, dict) else "") or "",
                          "origen": origen})
        logger.warning("Programa con %s.%s = %r: parámetro retirado (%s)",
                       fase, clave, anterior, origen)

    for fase in catalogo_parametros.SECCIONES_RETIRADAS_SIN_EFECTO:
        seccion = parameters.get(fase)
        if not isinstance(seccion, dict):
            continue
        for clave, hoja in seccion.items():
            _anotar(fase, clave, hoja)
        del parameters[fase]
    for fase, clave in catalogo_parametros.PARAMETROS_RETIRADOS_SIN_EFECTO:
        seccion = parameters.get(fase)
        if isinstance(seccion, dict) and clave in seccion:
            _anotar(fase, clave, seccion.pop(clave))
    if not registros:
        return False
    if agregadas is not None:
        agregadas.extend(registros)
    return True


# Ajuste 7-nov: presion_add_liquido_calentamiento, mismo patrón que T29-03
# (auditoría con `agregadas` y .bak, sin SIS-06). Va después de
# presion_add_calentamiento si el programa lo tiene. Existe en todos los
# programas; solo actúa con carga líquida.
_CLAVE_ADD_LIQUIDO_CAL = (
    "calentamiento", "presion_add_liquido_calentamiento",
    {"value": catalogo_parametros.PRESION_ADD_LIQUIDO_CALENTAMIENTO_DEFECTO, "type": "float",
     "unit": "kPa", "clase": "diferencia", "min": 0, "max": catalogo_parametros.PRESION_ADD_MAX},
    "kPa")


def _agregar_clave_liquido_cal(parameters: dict, agregadas) -> bool:
    """Ajuste 7-nov: agrega presion_add_liquido_calentamiento con su defecto si
    falta (solo con sección calentamiento). Solo agrega; idempotente."""
    fase, clave, hoja, unidad = _CLAVE_ADD_LIQUIDO_CAL
    seccion = parameters.get(fase)
    if not isinstance(seccion, dict) or clave in seccion:
        return False
    ancla = "presion_add_calentamiento"
    if ancla in seccion:
        nuevo = {}
        for k, v in seccion.items():
            nuevo[k] = v
            if k == ancla:
                nuevo[clave] = copy.deepcopy(hoja)
        seccion.clear()
        seccion.update(nuevo)
    else:
        seccion[clave] = copy.deepcopy(hoja)
    origen = catalogo_parametros.ORIGEN_MIGRACION_LIQ_CAL
    logger.warning("Programa sin %s.%s: agregado con el defecto %g %s (%s)", fase, clave,
                   hoja["value"], unidad, origen)
    if agregadas is not None:
        agregadas.append({"fase": fase, "parametro": clave, "anterior": None,
                          "nuevo": hoja["value"], "unidad": unidad, "origen": origen})
    return True


def _agregar_claves_rcb(parameters: dict, agregadas, impresion_defecto=None) -> bool:
    """RCB-03 (registro de la carga, 19-nov): agrega a `globals` los
    parámetros `registro_carga_obligatorio` (false) e `impresion_carga`
    (`impresion_defecto` o, sin él, «lote_elementos») si faltan. Cada agregado
    va a `agregadas` (auditoría param_ciclo_cambio con origen «registro de
    carga (RCB)», .bak, sin SIS-06). Solo agrega; idempotente."""
    cp = catalogo_parametros
    seccion = parameters.get("globals")
    if not isinstance(seccion, dict):
        return False
    impresion = (impresion_defecto if impresion_defecto in cp.IMPRESION_CARGA_OPCIONES
                 else cp.IMPRESION_CARGA_DEFECTO)
    hojas = (
        ("registro_carga_obligatorio",
         {"value": cp.REGISTRO_CARGA_OBLIGATORIO_DEFECTO, "type": "bool"}),
        ("impresion_carga",
         {"value": impresion, "type": "enum", "options": list(cp.IMPRESION_CARGA_OPCIONES),
          "unit": ""}),
    )
    cambio = False
    for clave, hoja in hojas:
        if clave in seccion:
            continue
        seccion[clave] = copy.deepcopy(hoja)
        cambio = True
        logger.warning("Programa sin globals.%s: agregado con el defecto %r (%s)", clave,
                       hoja["value"], cp.ORIGEN_MIGRACION_RCB)
        if agregadas is not None:
            agregadas.append({"fase": "globals", "parametro": clave, "anterior": None,
                              "nuevo": hoja["value"], "unidad": "",
                              "origen": cp.ORIGEN_MIGRACION_RCB})
    return cambio


def _migrar_criterio_fin(parameters: dict, agregadas) -> bool:
    """F0E-01 (12-dic): reemplaza `globals.F0` (bool) por `criterio_fin`
    (enum) en el mismo lugar —true = «tiempo_y_f0», cualquier otro valor =
    «tiempo», sin cambio de comportamiento— y agrega `tiempo_max_f0` después
    de `F0_objetivo` (o al final) si falta. Cada cambio va a `agregadas`
    (auditoría param_ciclo_cambio, .bak, sin SIS-06). Idempotente."""
    cp = catalogo_parametros
    seccion = parameters.get("globals")
    if not isinstance(seccion, dict):
        return False
    cambio = False
    registros = []
    if "criterio_fin" not in seccion:
        hoja_f0 = seccion.get("F0")
        anterior = hoja_f0.get("value") if isinstance(hoja_f0, dict) else None
        valor = cp.CRITERIO_TIEMPO_Y_F0 if anterior is True else cp.CRITERIO_TIEMPO
        hoja = {"value": valor, "type": "enum", "options": list(cp.CRITERIOS_FIN), "unit": ""}
        nuevo = {}
        for k, v in seccion.items():
            if k == "F0":
                nuevo["criterio_fin"] = hoja
            else:
                nuevo[k] = v
        if "criterio_fin" not in nuevo:
            nuevo["criterio_fin"] = hoja
        seccion.clear()
        seccion.update(nuevo)
        cambio = True
        registros.append(("criterio_fin", anterior, valor, ""))
    elif "F0" in seccion:
        del seccion["F0"]
        cambio = True
    if "tiempo_max_f0" not in seccion:
        minimo, maximo = cp.TIEMPO_MAX_F0_RANGO
        hoja = {"value": cp.TIEMPO_MAX_F0_DEFECTO, "type": "int", "unit": "min",
                "min": minimo, "max": maximo}
        nuevo = {}
        for k, v in seccion.items():
            nuevo[k] = v
            if k == "F0_objetivo":
                nuevo["tiempo_max_f0"] = hoja
        if "tiempo_max_f0" not in nuevo:
            nuevo["tiempo_max_f0"] = hoja
        seccion.clear()
        seccion.update(nuevo)
        cambio = True
        registros.append(("tiempo_max_f0", None, cp.TIEMPO_MAX_F0_DEFECTO, "min"))
    for clave, anterior, valor, unidad in registros:
        logger.warning("Programa sin globals.%s: agregado %r (antes %r) (%s)", clave, valor,
                       anterior, cp.ORIGEN_MIGRACION_F0E)
        if agregadas is not None:
            agregadas.append({"fase": "globals", "parametro": clave, "anterior": anterior,
                              "nuevo": valor, "unidad": unidad,
                              "origen": cp.ORIGEN_MIGRACION_F0E})
    return cambio


def _migrar_modo_solido(parameters: dict, correcciones, modo_fabrica=None) -> bool:
    """T29-05 (tanda 29): un programa con carga sólida y descompresión 4 o 5
    (enfriamiento de líquidos) pasa a `modo_fabrica` (el del programa de
    fábrica, si es sólido y válido; lo resuelve CycleManager) o, sin él, a
    MODO_SOLIDO_SIN_DEFECTO. La corrección va a `correcciones` (auditoría,
    SIS-06 y .bak en el backend). Carga líquida, tipo ilegible o modo ausente
    no se tocan."""
    cp = catalogo_parametros
    # Revisión T29 (M1): solo con la clave presente y exactamente "solido";
    # ausente o ilegible se trata como líquida (SAF-03) y no se toca.
    if cp._valor(parameters, "globals", "tipo_carga", defecto=None) != "solido":
        return False
    desc = parameters.get("descompresion")
    if not isinstance(desc, dict):
        return False
    hoja = desc.get("modo")
    if not isinstance(hoja, dict) or hoja.get("value") not in cp.MODOS_CONTRAPRESION:
        return False
    anterior = hoja["value"]
    if isinstance(anterior, bool):
        return False
    es_entero = isinstance(modo_fabrica, int) and not isinstance(modo_fabrica, bool)
    nuevo = modo_fabrica if es_entero and modo_fabrica in cp.MODOS_SOLIDO else cp.MODO_SOLIDO_SIN_DEFECTO
    hoja["value"] = nuevo
    logger.warning("Programa sólido con descompresion.modo = %r (enfriamiento de líquidos): "
                   "migrado al modo %d (%s)", anterior, nuevo, cp.ORIGEN_MIGRACION_T29_05)
    if correcciones is not None:
        correcciones.append({"fase": "descompresion", "parametro": "modo", "anterior": anterior,
                             "nuevo": nuevo, "origen": cp.ORIGEN_MIGRACION_T29_05, "unidad": ""})
    return True


def _agregar_claves_t28(parameters: dict) -> bool:
    """A14-M2: agrega margen_chaqueta_est con su defecto si falta, después de
    histeresis_cierre_camara (o al final de la sección). Solo agrega."""
    cambio = False
    for fase, clave, hoja in _CLAVES_NUEVAS_T28:
        seccion = parameters.get(fase)
        if not isinstance(seccion, dict) or clave in seccion:
            continue
        ancla = "histeresis_cierre_camara"
        if ancla in seccion:
            nuevo = {}
            for k, v in seccion.items():
                nuevo[k] = v
                if k == ancla:
                    nuevo[clave] = copy.deepcopy(hoja)
            seccion.clear()
            seccion.update(nuevo)
        else:
            seccion[clave] = copy.deepcopy(hoja)
        cambio = True
    return cambio


def migrar_parametros(parameters, correcciones: list | None = None,
                      no_migradas: list | None = None, recuperacion: bool = False,
                      agregadas: list | None = None, modo_fabrica=None,
                      impresion_carga_defecto=None) -> bool:
    """Migra en el sitio los parámetros de un programa viejo. Devuelve True si
    cambió algo. `correcciones` (opcional) recibe un dict por cada migración
    correctiva (C-04.4 y P2 de la tanda 16): fase, parametro, anterior, nuevo,
    origen y unidad. `no_migradas` (opcional) recibe un dict por cada
    migración de P2 que no se aplicó por la salvaguarda del alivio.
    `recuperacion` (tanda 16): aplica también P2 (_migrar_recuperacion). Solo
    la carga de programas desde archivo (CycleManager) lo pide: una copia ya
    viene migrada y la instantánea de un ciclo interrumpido debe conservar los
    valores con los que corrió (DECISIÓN SIN CONFIRMAR). `agregadas`
    (opcional, A12 de la tanda 28) recibe un dict por cada parámetro nuevo
    del prevacío agregado con su defecto (para la auditoría, sin SIS-06),
    y desde la tanda 29 también presion_fin_descompresion (T29-03); desde la
    tanda 32, los agregados y retiros de los modos 4 y 5 (LIQ-01/LIQ-03).
    `modo_fabrica` (T29-05): modo de descompresión del programa de fábrica
    del mismo número, para la migración de un sólido con modo 4 o 5 (solo con
    `recuperacion`). `impresion_carga_defecto` (RCB-03): defecto de
    `impresion_carga` si falta (por programa; sin él, «lote_elementos»)."""
    cambio = _migrar_rango_calentamiento(parameters)
    if not isinstance(parameters, dict):
        return cambio
    for fase, clave, hoja in _CLAVES_NUEVAS_T12:
        seccion = parameters.get(fase)
        if isinstance(seccion, dict) and clave not in seccion:
            seccion[clave] = copy.deepcopy(hoja)
            cambio = True
    cambio = _agregar_claves_t16(parameters) or cambio
    cambio = _agregar_claves_t28(parameters) or cambio
    cambio = _agregar_claves_a12(parameters, agregadas) or cambio
    cambio = _agregar_clave_t29_03(parameters, agregadas) or cambio
    cambio = _migrar_t32(parameters, agregadas) or cambio
    cambio = _agregar_claves_aj10nov(parameters, agregadas) or cambio
    cambio = _retirar_sin_efecto(parameters, agregadas) or cambio
    cambio = _agregar_clave_liquido_cal(parameters, agregadas) or cambio
    cambio = _agregar_claves_rcb(parameters, agregadas, impresion_carga_defecto) or cambio
    cambio = _migrar_criterio_fin(parameters, agregadas) or cambio
    for fase, clave in _PRESION_ADD:
        hoja = parameters.get(fase, {}).get(clave) if isinstance(parameters.get(fase), dict) else None
        if not isinstance(hoja, dict):
            continue
        valor = hoja.get("value")
        if (isinstance(valor, (int, float)) and not isinstance(valor, bool)
                and valor > catalogo_parametros.PRESION_ADD_MAX):
            nuevo = catalogo_parametros.PRESION_ADD_MIGRADA
            hoja["value"] = nuevo
            cambio = True
            logger.warning("Programa con %s.%s = %r sobre el máximo (%d kPa): migrado a %g kPa (%s)",
                           fase, clave, valor, catalogo_parametros.PRESION_ADD_MAX, nuevo,
                           catalogo_parametros.ORIGEN_MIGRACION_T12)
            if correcciones is not None:
                correcciones.append({"fase": fase, "parametro": clave, "anterior": valor,
                                     "nuevo": nuevo,
                                     "origen": catalogo_parametros.ORIGEN_MIGRACION_T12})
    if recuperacion:
        # A14-M3 antes que P2: el mínimo de P1 se calcula con la brecha final
        cambio = _migrar_brecha_t28(parameters, correcciones) or cambio
        cambio = _migrar_significado_cri(parameters, agregadas) or cambio
        cambio = _migrar_recuperacion(parameters, correcciones, no_migradas) or cambio
        cambio = _migrar_modo_solido(parameters, correcciones, modo_fabrica) or cambio
    return cambio


def _migrar_brecha_t28(parameters: dict, correcciones) -> bool:
    """A14-M3 (tanda 28, decisión de Cristian Cubides): migración única de
    brecha_segura_temperatura 1,0 → 0,3. Solo una vez por programa: la hoja
    del parámetro queda con la marca MARCA_MIGRACION_T28_M3 (en memoria; llega
    al archivo cuando se reescribe, con la migración o con cualquier guardado).
    Un programa ya marcado no se toca aunque tenga 1,0 (fijado a mano después),
    y un valor distinto de 1,0 y 0,3 (p. ej. 0,7) tampoco: solo se marca. La
    corrección va a `correcciones` con origen «migración tanda 28 (M3)»
    (auditoría, SIS-06 y .bak en el backend, como C-04.4 y P2). Valores
    ausentes o no numéricos no se tocan ni se marcan."""
    cp = catalogo_parametros
    est = parameters.get("esterilizacion")
    if not isinstance(est, dict):
        return False
    hoja, brecha = _hoja_valor(est, "brecha_segura_temperatura")
    if hoja is None or not _es_numero(brecha) or hoja.get(cp.MARCA_MIGRACION_T28_M3) is True:
        return False
    hoja[cp.MARCA_MIGRACION_T28_M3] = True
    if abs(brecha - cp.BRECHA_SEGURA_ANTERIOR_T16) >= 1e-9:
        return True                  # solo la marca: el valor no cambia
    nuevo = cp.BRECHA_SEGURA_TEMPERATURA_DEFECTO
    hoja["value"] = nuevo
    logger.warning("Programa con esterilizacion.brecha_segura_temperatura = %r: migrado a %g °C (%s)",
                   brecha, nuevo, cp.ORIGEN_MIGRACION_T28_M3)
    if correcciones is not None:
        correcciones.append({"fase": "esterilizacion", "parametro": "brecha_segura_temperatura",
                             "anterior": brecha, "nuevo": nuevo,
                             "origen": cp.ORIGEN_MIGRACION_T28_M3, "unidad": "°C"})
    return True


def _migrar_significado_cri(parameters: dict, agregadas) -> bool:
    """CRI-04 (tanda 35): brecha_segura_presion pasa de medirse «bajo Psat» a
    «sobre Psat». El valor NO cambia: una fila de auditoría por programa, una
    sola vez (marca MARCA_MIGRACION_CRI en la hoja, que llega al archivo cuando
    se reescribe), por el canal de `agregadas` (auditoría `param_ciclo_cambio`,
    sin SIS-06). Valor ausente o no numérico: ni auditoría ni marca."""
    cp = catalogo_parametros
    est = parameters.get("esterilizacion")
    if not isinstance(est, dict):
        return False
    hoja, valor = _hoja_valor(est, "brecha_segura_presion")
    if hoja is None or not _es_numero(valor) or hoja.get(cp.MARCA_MIGRACION_CRI) is True:
        return False
    hoja[cp.MARCA_MIGRACION_CRI] = True
    logger.warning("Programa con esterilizacion.brecha_segura_presion = %g kPa: el valor se "
                   "conserva, ahora se mide sobre Psat (%s)", valor, cp.ORIGEN_MIGRACION_CRI)
    if agregadas is not None:
        agregadas.append({"fase": "esterilizacion", "parametro": "brecha_segura_presion",
                          "anterior": valor, "nuevo": valor, "unidad": "kPa",
                          "origen": cp.ORIGEN_MIGRACION_CRI})
    return True


def _agregar_claves_t16(parameters: dict) -> bool:
    """Tanda 16: histeresis_cierre_camara junto al presion_add_* de su fase
    (solo si la fase lo tiene: la histéresis es del techo de control) y
    max_reinicios_exposicion al final de esterilizacion. Solo agrega."""
    cambio = False
    for fase, clave, hoja in _CLAVES_NUEVAS_T16:
        seccion = parameters.get(fase)
        if not isinstance(seccion, dict) or clave in seccion:
            continue
        if clave == "histeresis_cierre_camara":
            ancla = f"presion_add_{fase}"
            if ancla not in seccion:
                continue
            nuevo = {}
            for k, v in seccion.items():
                nuevo[k] = v
                if k == ancla:
                    nuevo[clave] = copy.deepcopy(hoja)
            seccion.clear()
            seccion.update(nuevo)
        else:
            seccion[clave] = copy.deepcopy(hoja)
        cambio = True
    return cambio


def _es_numero(v) -> bool:
    return (isinstance(v, (int, float)) and not isinstance(v, bool)
            and math.isfinite(v))


def _hoja_valor(seccion: dict, clave: str):
    hoja = seccion.get(clave)
    return (hoja, hoja.get("value")) if isinstance(hoja, dict) else (None, None)


def _redondear_arriba(valor: float, paso: float) -> float:
    """Múltiplo de `paso` inmediatamente igual o superior a `valor`."""
    return math.ceil(round(valor / paso, 6)) * paso


def _migrar_recuperacion(parameters: dict, correcciones, no_migradas) -> bool:
    """P2 (tanda 16, D-14.2) y su extensión (V-04, DECISIÓN SIN CONFIRMAR):
    1. (retirado en la tanda 28, A14-M3: era brecha_segura_temperatura
       0,3 → 1,0 en cada carga; ahora la brecha la migra _migrar_brecha_t28);
    2. si, con la brecha del programa, no cumple P1 (D-14.1),
       presion_add_esterilizacion sube al mínimo de P1 redondeado hacia arriba
       a 0,5 kPa (DECISIÓN SIN CONFIRMAR). Aplica a cualquier programa que
       incumpla P1 al cargar;
    3. salvaguarda: si con el valor nuevo la consigna de chaqueta + 10 llega
       al alivio de chaqueta (o el techo de cámara al alivio de cámara, o
       presion_add pasa del máximo del catálogo), no se migra NADA del
       programa y se avisa (queda en `no_migradas`).
    Las correcciones aplicadas van a `correcciones` con origen "migración
    tanda 16" (auditoría, SIS-06 y .bak en el backend). Valores ausentes o no
    numéricos no se tocan."""
    est = parameters.get("esterilizacion")
    if not isinstance(est, dict):
        return False
    cp = catalogo_parametros
    _, brecha = _hoja_valor(est, "brecha_segura_temperatura")
    hoja_a, add = _hoja_valor(est, "presion_add_esterilizacion")
    _, t_est = _hoja_valor(est, "temperatura_esterilizacion")
    cambios = []                     # (hoja, parametro, anterior, nuevo, unidad)
    add_final = add
    if _es_numero(add):
        minimo = cp.presion_add_minima_recuperacion(t_est, brecha)
        if minimo is not None and add < minimo - 1e-9:
            add_final = _redondear_arriba(minimo, cp.PASO_MIGRACION_PRESION_ADD)
            cambios.append((hoja_a, "presion_add_esterilizacion", add, add_final, "kPa"))
    if not cambios:
        return False
    motivo = _motivo_no_migrar(parameters, t_est, add_final)
    if motivo:
        logger.warning("Programa con %s: migración de la tanda 16 NO aplicada (%s); queda "
                       "como está", ", ".join(f"{p} = {a!r}" for _, p, a, _, _ in cambios), motivo)
        if no_migradas is not None:
            no_migradas.append({"fase": "esterilizacion", "motivo": motivo,
                                "cambios": [{"parametro": p, "anterior": a, "nuevo": n,
                                             "unidad": u} for _, p, a, n, u in cambios],
                                "origen": cp.ORIGEN_MIGRACION_T16})
        return False
    for hoja, parametro, anterior, nuevo, unidad in cambios:
        hoja["value"] = nuevo
        logger.warning("Programa con esterilizacion.%s = %r: migrado a %g %s (%s)", parametro,
                       anterior, nuevo, unidad, cp.ORIGEN_MIGRACION_T16)
        if correcciones is None:
            continue
        previa = next((m for m in correcciones if m["fase"] == "esterilizacion"
                       and m["parametro"] == parametro), None)
        if previa is not None:
            # C-04.4 ya lo había corregido en esta misma carga: una sola fila
            # con el valor original del archivo y el final
            previa["nuevo"] = nuevo
            previa["origen"] = f"{previa['origen']}; {cp.ORIGEN_MIGRACION_T16}"
        else:
            correcciones.append({"fase": "esterilizacion", "parametro": parametro,
                                 "anterior": anterior, "nuevo": nuevo,
                                 "origen": cp.ORIGEN_MIGRACION_T16, "unidad": unidad})
    return True


def _motivo_no_migrar(parameters: dict, t_est, add_final) -> str:
    """'' si el programa migrado queda dentro de los límites del equipo; si
    no, el motivo (salvaguarda de D-14.2)."""
    cp = catalogo_parametros
    if not _es_numero(add_final):
        return ""
    if add_final > cp.PRESION_ADD_MAX:
        return (f"presion_add_esterilizacion {add_final:g} kPa pasaría del máximo "
                f"({cp.PRESION_ADD_MAX} kPa)")
    lim = cp.limites_presion_equipo()
    g = parameters.get("globals") if isinstance(parameters.get("globals"), dict) else {}
    consigna = cp.consigna_chaqueta(t_est, add_final, _hoja_valor(g, "delta_temp_chaqueta")[1],
                                    _hoja_valor(g, "margen_flujo_chaqueta")[1])
    if consigna is not None and consigna + cp.BANDA_CHAQUETA_KPA >= lim.alivio_chaqueta:
        return (f"la consigna de chaqueta quedaría en {consigna:.1f} kPa y, con la banda de "
                f"±{cp.BANDA_CHAQUETA_KPA:.0f} kPa, llegaría al alivio de chaqueta "
                f"({lim.alivio_chaqueta:.0f} kPa)")
    psat = cp._psat(t_est) if _es_numero(t_est) else None
    if psat is not None and psat + add_final >= lim.alivio_camara:
        return (f"el techo de cámara quedaría en {psat + add_final:.1f} kPa, sobre el alivio "
                f"de cámara ({lim.alivio_camara:.0f} kPa)")
    return ""


def _migrar_rango_calentamiento(parameters) -> bool:
    """R1-P3: rango_calentamiento → rango_calentamiento_temp/_pres. Si ya
    trae los nuevos, el viejo se descarta sin tocarlos."""
    cal = parameters.get("calentamiento") if isinstance(parameters, dict) else None
    if not isinstance(cal, dict) or _RANGO_VIEJO not in cal:
        return False
    viejo = cal[_RANGO_VIEJO]
    reemplazo = {}
    for clave, valor in cal.items():
        if clave != _RANGO_VIEJO:
            if clave not in reemplazo:
                reemplazo[clave] = valor
            continue
        for nueva, unidad in _RANGOS_NUEVOS:
            if nueva in cal:
                reemplazo[nueva] = cal[nueva]
            elif isinstance(viejo, dict):
                hoja = copy.deepcopy(viejo)
                hoja["unit"] = unidad
                hoja["clase"] = "diferencia"
                reemplazo[nueva] = hoja
            else:
                hoja = dict(_RANGO_DEFECTO)
                hoja["unit"] = unidad
                reemplazo[nueva] = hoja
                logger.warning("Programa con '%s' sin formato válido (%r): %s queda con el "
                               "defecto de fábrica %.1f %s", _RANGO_VIEJO, viejo, nueva,
                               _RANGO_DEFECTO["value"], unidad)
    cal.clear()
    cal.update(reemplazo)
    logger.warning("Programa con '%s' (formato anterior): migrado a %s y %s",
                   _RANGO_VIEJO, _RANGOS_NUEVOS[0][0], _RANGOS_NUEVOS[1][0])
    return True


def escribir_parametros(cycle) -> None:
    """Tanda 12 (C-04.4): reescribe `parameters` en el JSON del programa
    (`cycle._path`) de forma atómica (.tmp + fsync + os.replace), dejando la
    versión anterior como <nombre>.json.bak (mismo esquema que el guardado
    del backend). Lanza la excepción si falla; borra el .tmp."""
    import shutil
    ruta = cycle._path
    with open(ruta, "r", encoding="utf-8") as f:
        data = json.load(f)
    data["parameters"] = cycle.parameters
    shutil.copy2(ruta, ruta + ".bak")
    tmp = ruta + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, ruta)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


class Cycle:
    def __init__(self, cycle_id: str, name: str, parameters: dict, number: int | None = None,
                 migrar_recuperacion: bool = False, modo_fabrica=None):
        self.id = cycle_id
        self.name = name
        # R1-P3 y tanda 12 (C-04.4: migración correctiva, ver migrar_parametros)
        self.migraciones_correctivas: list[dict] = []
        # P2 (tanda 16): migraciones que la salvaguarda del alivio no aplicó
        self.migraciones_no_aplicadas: list[dict] = []
        # A12 (tanda 28): parámetros nuevos del prevacío agregados con su defecto
        self.migraciones_agregadas: list[dict] = []
        migrar_parametros(parameters, self.migraciones_correctivas,
                          self.migraciones_no_aplicadas, recuperacion=migrar_recuperacion,
                          agregadas=self.migraciones_agregadas, modo_fabrica=modo_fabrica,
                          impresion_carga_defecto=catalogo_parametros.impresion_carga_defecto(
                              cycle_id))
        self.parameters = parameters
        # Indicativo del ciclo ("cycle_number" del JSON), único entre ciclos.
        # None si falta, no es entero positivo o está repetido.
        self.number = number
        # Roles de los sensores de temperatura (tanda §1.1). La carga desde
        # JSON la fija con interpretar_asignacion (migración perezosa).
        self.sensores: dict = asignacion_por_omision()
        self.sensores_formato_antiguo = True
        # RB-04.4 / RB-05.5 (T10): errores del catálogo al cargar; un programa
        # dañado no se selecciona, no se inicia ni se edita
        self.danado: list[str] = []
        # O1 (tanda 5): gestión de programas. Un programa deshabilitado no se
        # ofrece ni se selecciona; uno personalizado (duplicado en el hospital)
        # se puede borrar. Los de fábrica nunca.
        self.habilitado = True
        self.personalizado = False

    def copia(self) -> "Cycle":
        """Copia profunda de los parámetros (T-17, §5.8): el ciclo en curso
        trabaja con ella, así que editar el programa almacenado no cambia
        ningún valor de una fase ya iniciada."""
        c = Cycle(self.id, self.name, copy.deepcopy(self.parameters), self.number)
        c.source = getattr(self, "source", None)
        # RS-03.4: la asignación de sensores es una instantánea al iniciar
        c.sensores = dict(getattr(self, "sensores", None) or asignacion_por_omision())
        c.sensores_formato_antiguo = getattr(self, "sensores_formato_antiguo", True)
        c.habilitado = getattr(self, "habilitado", True)
        c.personalizado = getattr(self, "personalizado", False)
        c.entradas_mostradas = getattr(self, "entradas_mostradas", None)
        c.nombre_clave = getattr(self, "nombre_clave", None)
        c.fabrica_equipo = getattr(self, "fabrica_equipo", False) is True
        return c

    def instantanea(self) -> dict:
        """Programa con el que corre un ciclo (E4, §7.5): basta para
        reconstruirlo tras un reinicio (desde_instantanea)."""
        return {"cycle_id": self.id, "nombre": self.name, "numero": self.number,
                "source": getattr(self, "source", None),
                "sensores": dict(getattr(self, "sensores", None) or asignacion_por_omision()),
                "parameters": copy.deepcopy(self.parameters)}

    @classmethod
    def desde_instantanea(cls, datos: dict) -> "Cycle":
        c = cls(datos.get("cycle_id", ""), datos.get("nombre", ""),
                copy.deepcopy(datos.get("parameters") or {}), datos.get("numero"))
        c.source = datos.get("source")
        c.sensores, c.sensores_formato_antiguo = interpretar_asignacion(datos.get("sensores"))
        return c

    def get_param(self, *keys, default=None):
        data = self.parameters

        for key in keys:
            data = data.get(key, {})

        return data.get("value", default)

    def vinculados(self, fase: str, path: list[str]) -> list[tuple[str, list[str]]]:
        """Parámetros que una edición de (fase, path) cambia: él mismo y, si
        está en _VINCULADOS, su pareja (solo si existe en este programa)."""
        resultado = [(fase, list(path))]
        if len(path) == 1:
            for a, b in _VINCULADOS:
                for propio, otro in ((a, b), (b, a)):
                    if propio == (fase, path[0]) and self._hoja(otro[0], [otro[1]]) is not None:
                        resultado.append((otro[0], [otro[1]]))
        return resultado

    def _hoja(self, fase: str, path: list[str]):
        """Nodo del parámetro, o None si la ruta no existe."""
        node = self._nodo(fase, path)
        return node if isinstance(node, dict) and "value" in node else None

    def set_param(self, fase: str, path: list[str], value, arrastres=None):
        """Actualiza el 'value' de un parámetro navegando fase + path, coercionando
        y validando contra el 'type'/'min'/'max' propio del JSON del ciclo.
        Un parámetro vinculado (_VINCULADOS) arrastra a su pareja, validada
        igual. `arrastres` (D8-5.7): cambios automáticos [(fase, path, valor)]
        que se aplican junto con este, con las mismas validaciones (p. ej. el
        modo de descompresión al cambiar el tipo de carga). Devuelve el valor
        ya coercionado. No muta nada si la validación falla; las reglas entre
        parámetros se informan con catalogo_parametros.ErrorCoherencia
        (subclase de ValueError)."""
        for f, p in [(fase, path)] + [(f, p) for f, p, _ in (arrastres or [])]:
            if self.parameters.get(f) is None:
                raise KeyError(f"El ciclo no tiene la sección '{f}'")
            if not isinstance(self._nodo(f, p[:-1]), dict):
                raise KeyError(f"Ruta de parámetro inválida: {'.'.join(p)}")
            if self._hoja(f, p) is None:
                raise KeyError(f"El parámetro '{'.'.join(p)}' no existe en '{f}'")

        cambios = [(self._hoja(f, p), catalogo_parametros.coercionar(self._hoja(f, p), f, p, value))
                   for f, p in self.vinculados(fase, path)]
        cambios += [(self._hoja(f, p), catalogo_parametros.coercionar(self._hoja(f, p), f, p, v))
                    for f, p, v in (arrastres or [])]
        previos = [(hoja, hoja["value"]) for hoja, _ in cambios]
        # CRI-03: brecha_segura_presion < presion_add_esterilizacion - 3, solo
        # al guardar. Un programa ya incoherente (cargado con aviso SIS-06) no
        # bloquea los cambios de otros parámetros; sí los de los dos
        # parámetros de la regla mientras no queden coherentes (DECISIÓN SIN
        # CONFIRMAR)
        brecha_antes = catalogo_parametros.errores_brecha_recuperacion(self.parameters)
        editados = self.vinculados(fase, path) + [(f, p) for f, p, _ in (arrastres or [])]
        toca_brechas = any((f, ".".join(p)) in catalogo_parametros.RUTAS_BRECHA_RECUPERACION
                           for f, p in editados)
        for hoja, valor in cambios:
            hoja["value"] = valor
        # Reglas entre parámetros (T10, decisión 1.2): si no se cumplen, nada cambia
        errores = catalogo_parametros.errores_coherencia(self.parameters)
        brecha_despues = catalogo_parametros.errores_brecha_recuperacion(self.parameters)
        if brecha_despues and (toca_brechas or not brecha_antes):
            errores = errores + brecha_despues
        if errores:
            limite = catalogo_parametros.valor_limite(self.parameters)
            for hoja, valor in reversed(previos):
                hoja["value"] = valor
            raise catalogo_parametros.ErrorCoherencia(errores, valor=limite)
        return cambios[0][1]

    def advertencias(self, fase: str | None = None, path=None) -> list[tuple[str, str]]:
        """Advertencias no bloqueantes del programa (tanda 12, C-04.3 / C-05.5 /
        C-05.9): [(clave, mensaje)]; con fase/path, solo las de ese parámetro."""
        return catalogo_parametros.advertencias_programa(self.parameters, fase, path)

    def arrastres_tipo_carga(self, nuevo_tipo, modo_solido=None) -> list:
        """D8-5.7: cambios automáticos del modo de descompresión al cambiar el
        tipo de carga a `nuevo_tipo`. A líquido: modo 4 si el actual no es uno
        de los permitidos con líquido (4, 5, 0). A sólido (desde líquido): el
        modo por defecto sólido del programa (`modo_solido`, None si no hay)
        o, sin él, el modo 1 (DECISIÓN SIN CONFIRMAR). [] si no hay cambio."""
        if self._hoja("descompresion", ["modo"]) is None:
            return []
        actual = self.get_param("globals", "tipo_carga", default="solido")
        modo = self.get_param("descompresion", "modo")
        destino = None
        if nuevo_tipo == "liquido" and actual != "liquido":
            if modo not in catalogo_parametros.MODOS_LIQUIDO:
                destino = catalogo_parametros.MODO_AL_PASAR_A_LIQUIDO
        elif nuevo_tipo == "solido" and actual == "liquido":
            # T29-05: el defecto sólido solo vale si es uno de los modos de sólido
            validos = catalogo_parametros.MODOS_SOLIDO
            es_entero = isinstance(modo_solido, int) and not isinstance(modo_solido, bool)
            destino = (modo_solido if es_entero and modo_solido in validos
                       else catalogo_parametros.MODO_SOLIDO_SIN_DEFECTO)
        if destino is None or destino == modo:
            return []
        return [("descompresion", ["modo"], destino)]

    def _nodo(self, fase: str, path: list[str]):
        node = self.parameters.get(fase)
        for key in path:
            if not isinstance(node, dict) or key not in node:
                return None
            node = node[key]
        return node



class CycleManager:
    def __init__(self):
        self.cycles = {}
        self.selected_cycle = None
        # Perfil de fábrica inmutable por NÚMERO de programa (opciones §6.1,
        # T12): el valor por defecto de cada parámetro. Los de usuario con el
        # mismo cycle_id reemplazan al de fábrica en `cycles`, no aquí.
        self.fabrica: dict[int, Cycle] = {}
        # O1 (tanda 5): defectos creados en el hospital (cycles/defecto/), por
        # número. Mandan sobre el de fábrica; el de un duplicado son los valores
        # del origen al duplicar.
        self.defectos: dict[int, Cycle] = {}
        # raíz de las carpetas de ciclos (None = la del paquete); las pruebas
        # la apuntan a una copia temporal
        self.raiz: str | None = None
        # JSON de ciclo que no se pudieron cargar en el último load_all_cycles()
        # (el arranque degrada su etapa con ARR_CICLO_CORRUPTO)
        self.errores_carga: list[str] = []

    def load_all_cycles(self):
        self.cycles.clear()
        self.fabrica.clear()
        self.defectos.clear()
        self.errores_carga = []

        self._load_from_folder("cycles/factory", source="factory")
        # PRI-05: programas de fábrica nuevos llegan también a equipos ya instalados
        sembrar_faltantes_usuario(self.carpeta("cycles"))
        self._load_from_folder("cycles/user", source="user")
        self._soltar_fabrica_sin_copia_de_usuario()
        self._descartar_numeros_repetidos()
        self._cargar_defectos()

    def carpeta(self, folder_path: str) -> str:
        """Ruta absoluta de cycles/<...> (en el .exe, la copia persistente)."""
        if self.raiz is not None:
            return os.path.join(self.raiz, folder_path)
        return (resource_path(f"autoclave/{folder_path}") if getattr(sys, "frozen", False)
                else os.path.join(BASE_DIR, folder_path))

    def _cargar_defectos(self) -> None:
        carpeta = self.carpeta("cycles/defecto")
        if not os.path.isdir(carpeta):
            return
        for file in os.listdir(carpeta):
            if not file.endswith(".json"):
                continue
            try:
                with open(os.path.join(carpeta, file), "r", encoding="utf-8") as f:
                    data = json.load(f)
                numero = _numero_de_ciclo(data.get("cycle_number"))
                if numero is None:
                    continue
                self.defectos[numero] = Cycle(data["cycle_id"], data.get("display_name", ""),
                                              data.get("parameters", {}), numero,
                                              migrar_recuperacion=True,
                                              modo_fabrica=self._modo_solido_fabrica(numero))
            except Exception:
                logger.exception("Defecto %s ilegible: se ignora", file)

    def _modo_solido_fabrica(self, numero) -> int | None:
        """T29-05: modo de descompresión del programa de fábrica con ese
        número si es sólido y su modo es de sólido (0 a 3); None si no hay
        (la migración usa entonces MODO_SOLIDO_SIN_DEFECTO). Nunca lanza."""
        try:
            fab = self.fabrica.get(numero) if numero is not None else None
            if fab is None or fab.get_param("globals", "tipo_carga", default="solido") != "solido":
                return None
            modo = fab.get_param("descompresion", "modo")
            if isinstance(modo, int) and not isinstance(modo, bool) \
                    and modo in catalogo_parametros.MODOS_SOLIDO:
                return modo
        except Exception:
            logger.exception("No se pudo leer el modo de fábrica del programa %r", numero)
        return None

    def nombre_clave_de(self, cycle) -> str | None:
        """I4 (tanda 6; D-14, §3.7): clave de catálogo del nombre del ciclo. La
        propia, o la del ciclo de fábrica con el mismo cycle_id si el nombre no
        se cambió en el hospital (un nombre propio se muestra igual en ambos
        idiomas). None si no hay."""
        propia = getattr(cycle, "nombre_clave", None)
        if isinstance(propia, str) and propia:
            return propia
        for fab in self.fabrica.values():
            if fab.id == cycle.id and fab.name == cycle.name:
                clave = getattr(fab, "nombre_clave", None)
                return clave if isinstance(clave, str) and clave else None
        return None

    def nombres_de(self, cycle) -> dict:
        """{"es", "en"}: el nombre del ciclo en cada idioma (sin clave, el
        display_name en los dos). Nunca lanza."""
        try:
            from autoclave import i18n
            clave = self.nombre_clave_de(cycle)
            return {idioma: (i18n.t(clave, idioma) if clave and i18n.existe(clave, idioma)
                             else cycle.name) for idioma in i18n.IDIOMAS}
        except Exception:
            return {"es": cycle.name, "en": cycle.name}

    def defecto(self, numero: int):
        """Perfil por defecto de un número de programa: el del hospital
        (cycles/defecto) o, si no hay, el de fábrica. None si ninguno."""
        return self.defectos.get(numero) or self.fabrica.get(numero)

    def _soltar_fabrica_sin_copia_de_usuario(self):
        """PRI-07: un programa de fábrica NUEVO (fuera de los 5 anteriores) que
        no tiene copia de usuario (su número está ocupado o retirado en
        numeros_usados.json, o la siembra se omitió) queda sin número y sin
        `fabrica[n]`: no se muestra un «n» que no se puede habilitar ni se
        reutiliza un número retirado en Reportes. Los 5 anteriores no cambian."""
        for c in list(self.cycles.values()):
            if (getattr(c, "source", None) != "factory" or c.number is None
                    or c.id in _FABRICA_LEGADA):
                continue
            logger.warning("Programa de fábrica %s sin copia de usuario: queda sin número %d "
                           "(número ocupado o retirado, o siembra omitida)", c.id, c.number)
            if getattr(self.fabrica.get(c.number), "id", None) == c.id:
                del self.fabrica[c.number]
            c.number = None

    def _descartar_numeros_repetidos(self):
        """Un mismo cycle_number en dos ciclos distintos es un error de
        configuración: ninguno de los dos lo conserva (se muestra sin número)
        antes que presentar un indicativo ambiguo."""
        por_numero = {}
        for cycle in self.cycles.values():
            if cycle.number is not None:
                por_numero.setdefault(cycle.number, []).append(cycle)
        for numero, ciclos in por_numero.items():
            if len(ciclos) > 1:
                # PRI-06: un programa de usuario conserva su número frente a uno de
                # fábrica con el mismo número (el de fábrica cede, con aviso)
                usuario = [c for c in ciclos if getattr(c, "source", None) == "user"]
                fabrica = [c for c in ciclos if getattr(c, "source", None) == "factory"]
                if usuario and fabrica:
                    for c in fabrica:
                        logger.warning("Programa de fábrica %s cede el número %d al programa de "
                                       "usuario del equipo (queda sin número)", c.id, numero)
                        if getattr(self.fabrica.get(numero), "id", None) == c.id:
                            del self.fabrica[numero]
                        c.number = None
                    ciclos = usuario
                    if len(ciclos) == 1:
                        continue
                logger.error("cycle_number %d repetido en %s — se descarta en todos",
                             numero, ", ".join(sorted(c.id for c in ciclos)))
                for c in ciclos:
                    c.number = None

    def _load_from_folder(self, folder_path, source):
        # en el .exe, resource_path da la copia persistente junto al ejecutable
        # (los ciclos de usuario se guardan; ver utils/resources.py)
        folder_path = self.carpeta(folder_path)

        logger.info(f"📂 Buscando en: {folder_path}")

        if not os.path.exists(folder_path):
            print("❌ No existe la carpeta")
            return
        # Modo fábrica (DF-06, R-03): un programa borrado en FÁBRICA no se toma
        # de factory/, tampoco uno de los 5 heredados. Sin la lista, nada cambia.
        borrados = (fabrica_borrados(self.carpeta("cycles/user")) if source == "factory"
                    else set())

        for file in os.listdir(folder_path):
            if file in ARCHIVOS_NO_PROGRAMA:
                continue
            if file.endswith(".json"):
                full_path = os.path.join(folder_path, file)

                try:
                    with open(full_path, "r", encoding="utf-8") as f:
                        data = json.load(f)

                        if data.get("cycle_id") in borrados:
                            logger.info("Programa de fábrica %s borrado en modo fábrica: "
                                        "no se carga", data.get("cycle_id"))
                            continue
                        numero = _numero_de_ciclo(data.get("cycle_number"))
                        cycle = Cycle(
                            cycle_id=data["cycle_id"],
                            name=data.get("display_name", data.get("cycle_name", data["cycle_id"])),
                            parameters=data.get("parameters", {}),
                            number=numero,
                            migrar_recuperacion=True,     # P2 (tanda 16)
                            modo_fabrica=self._modo_solido_fabrica(numero),   # T29-05
                        )

                        cycle.source = source
                        cycle._path  = full_path
                        cycle.habilitado = data.get("habilitado", True) is not False
                        # I4 (tanda 6; D-14): clave de catálogo del nombre (solo fábrica)
                        clave = data.get("nombre_clave")
                        cycle.nombre_clave = clave if isinstance(clave, str) and clave else None
                        cycle.personalizado = data.get("personalizado", False) is True
                        # Modo fábrica (Etapa 2): programa de fábrica del equipo,
                        # creado en FÁBRICA (solo cuenta en cycles/user)
                        cycle.fabrica_equipo = (source == "user"
                                                and data.get("fabrica_equipo", False) is True)
                        # número del JSON: el de un programa de fábrica que lo cede
                        # (PRI-06/PRI-07) sigue ocupando su número en FÁBRICA
                        cycle.numero_json = numero
                        em = data.get("entradas_mostradas")
                        cycle.entradas_mostradas = (list(em) if isinstance(em, list)
                                                    and all(isinstance(x, str) for x in em) else None)
                        cycle.sensores, cycle.sensores_formato_antiguo =                             interpretar_asignacion(data.get("cycle_temperature_sensors"))
                        if cycle.sensores_formato_antiguo:
                            logger.warning("Ciclo %s: cycle_temperature_sensors ausente o en "
                                           "formato antiguo; se usa la asignación de fábrica "
                                           "(Principal = temp_camara)", cycle.id)

                        # RB-05.5 (T10): valores fuera del catálogo → se intenta
                        # el .bak; si tampoco vale, el programa queda dañado
                        self._validar_al_cargar(cycle, full_path)
                        self._marca_sin_bitacora(cycle, full_path)
                        self._registrar_advertencias(cycle)
                        self.cycles[cycle.id] = cycle
                        if source == "factory" and cycle.number is not None:
                            self.fabrica[cycle.number] = cycle.copia()

                except Exception as e:
                    # Ajuste 27-nov: al log (el print se perdía en el compilado y
                    # no se sabía por qué faltaba un programa, p. ej. ARR_CICLO_DEFECTO)
                    logger.error("No se pudo cargar el programa %s (%s): %s: %s",
                                 full_path, source, type(e).__name__, e)
                    self.errores_carga.append(full_path)

    def _marca_sin_bitacora(self, cycle, full_path: str) -> None:
        """X9 (tanda 9, D9-13.3 SAF-02): `<programa>.json.sin_bitacora` indica
        que el archivo quedó con un valor que no está en la bitácora (falló
        la bitácora y luego la reversión del JSON). El programa no es
        ejecutable hasta que un guardado correcto lo reescriba (el backend
        quita la marca). DECISIÓN SIN CONFIRMAR: no se intenta adivinar el
        valor registrado (el .bak también pudo pisarse en la reversión)."""
        marca = full_path + ".sin_bitacora"
        if not os.path.exists(marca):
            return
        try:
            with open(marca, "r", encoding="utf-8") as f:
                entidad = f.read().strip()
        except OSError:
            entidad = ""
        motivo = ("cambio sin registro en la bitácora"
                  + (f" ({entidad})" if entidad else "") + ": requiere revisión de un técnico")
        logger.error("Programa %s DAÑADO, no ejecutable: %s", cycle.id, motivo)
        cycle.danado = [motivo] + list(getattr(cycle, "danado", None) or [])

    @staticmethod
    def _registrar_advertencias(cycle) -> None:
        """A14-M1 (tanda 28): las advertencias no bloqueantes del programa
        (p. ej. la banda PWM de esterilización cerca del techo) también al
        cargar, en el log. Nunca lanza."""
        try:
            for clave, mensaje in cycle.advertencias():
                logger.warning("Programa %s: advertencia %s: %s", cycle.id, clave, mensaje)
        except Exception:
            logger.exception("Programa %s: no se pudieron evaluar las advertencias", cycle.id)
        # CRI-03: al cargar, la regla de la brecha no rechaza ni migra; queda en
        # el log y el backend activa SIS-06 (incoherencias_brecha_recuperacion)
        try:
            for mensaje in catalogo_parametros.errores_brecha_recuperacion(cycle.parameters):
                logger.warning("Programa %s: %s (no se migra; corregir en Parámetros del "
                               "ciclo) (CRI-03)", cycle.id, mensaje)
        except Exception:
            logger.exception("Programa %s: no se pudo evaluar la regla de brechas", cycle.id)

    def _validar_al_cargar(self, cycle, full_path: str) -> None:
        errores = catalogo_parametros.errores_programa(cycle.parameters)
        if not errores:
            return
        bak = full_path + ".bak"
        if os.path.exists(bak):
            try:
                with open(bak, "r", encoding="utf-8") as f:
                    respaldo = json.load(f).get("parameters", {})
                correcciones: list[dict] = []
                no_aplicadas: list[dict] = []
                agregadas: list[dict] = []
                # R1-P3, C-04.4, P2 (tanda 16), M3 y A12 (tanda 28), T29-03/05
                migrar_parametros(respaldo, correcciones, no_aplicadas, recuperacion=True,
                                  agregadas=agregadas,
                                  modo_fabrica=self._modo_solido_fabrica(cycle.number),
                                  impresion_carga_defecto=catalogo_parametros
                                  .impresion_carga_defecto(cycle.id))
                if not catalogo_parametros.errores_programa(respaldo):
                    logger.error("Programa %s fuera del catálogo (%s); se usa %s",
                                 cycle.id, "; ".join(errores), os.path.basename(bak))
                    cycle.parameters = respaldo
                    cycle.migraciones_correctivas = correcciones
                    cycle.migraciones_no_aplicadas = no_aplicadas
                    cycle.migraciones_agregadas = agregadas
                    return
            except Exception:
                logger.exception("Programa %s: %s ilegible", cycle.id, os.path.basename(bak))
        logger.error("Programa %s DAÑADO, no ejecutable: %s", cycle.id, "; ".join(errores))
        cycle.danado = errores
        self.errores_carga.append(full_path)

    def migraciones_correctivas(self) -> list[tuple["Cycle", dict]]:
        """C-04.4 (tanda 12): [(programa, corrección)] de la última carga."""
        return [(c, m) for c in self.cycles.values()
                for m in (getattr(c, "migraciones_correctivas", None) or [])]

    def migraciones_agregadas(self) -> list[tuple["Cycle", dict]]:
        """A12 (tanda 28): [(programa, parámetro agregado con su defecto)] de
        la última carga."""
        return [(c, m) for c in self.cycles.values()
                for m in (getattr(c, "migraciones_agregadas", None) or [])]

    def migraciones_no_aplicadas(self) -> list[tuple["Cycle", dict]]:
        """P2 (tanda 16): [(programa, migración no aplicada por la salvaguarda
        del alivio)] de la última carga."""
        return [(c, m) for c in self.cycles.values()
                for m in (getattr(c, "migraciones_no_aplicadas", None) or [])]

    def incoherencias_brecha_recuperacion(self) -> list[tuple["Cycle", dict]]:
        """CRI-03: [(programa, {"segura", "add"})] de los programas cargados
        (no dañados) con brecha_segura_presion >= presion_add_esterilizacion
        - 3. Se evalúa en el momento (no se migra nada). Nunca lanza."""
        salida = []
        for cycle in list(self.cycles.values()):
            if getattr(cycle, "danado", None):
                continue
            try:
                if catalogo_parametros.errores_brecha_recuperacion(cycle.parameters):
                    salida.append((cycle, {
                        "segura": cycle.get_param("esterilizacion", "brecha_segura_presion"),
                        "add": cycle.get_param("esterilizacion", "presion_add_esterilizacion")}))
            except Exception:
                logger.exception("Programa %s: no se pudo evaluar la regla de la brecha", cycle.id)
        return salida

    def revalidar_programas(self) -> list[str]:
        """DEU-01 (tanda 16): vuelve a aplicar la regla de carga
        (errores_programa) con los límites del equipo vigentes. El backend la
        llama al vincular la base, cuando los valores de Parámetros del
        equipo pasan de los de fábrica a los de system_params: un alivio más
        bajo vuelve incoherente un programa ya instalado, que queda DAÑADO
        con el mismo mensaje de la carga. No se intenta el .bak (sería una
        versión anterior del programa; DECISIÓN SIN CONFIRMAR). Devuelve los
        cycle_id que quedaron dañados. Nunca lanza."""
        danados = []
        for cycle in list(self.cycles.values()):
            if getattr(cycle, "danado", None):
                continue
            try:
                errores = catalogo_parametros.errores_programa(cycle.parameters)
            except Exception:
                logger.exception("Programa %s: no se pudo revalidar", cycle.id)
                continue
            if errores:
                logger.error("Programa %s DAÑADO, no ejecutable (límites del equipo): %s",
                             cycle.id, "; ".join(errores))
                cycle.danado = errores
                danados.append(cycle.id)
                ruta = getattr(cycle, "_path", None)
                if ruta and ruta not in self.errores_carga:
                    self.errores_carga.append(ruta)
        return danados

    def primer_programa_disponible(self, cap=None):
        """Ajuste 27-nov: programa para preseleccionar si falta el de defecto:
        el seleccionable (es_seleccionable, la regla de Preciclo) de menor
        número. None si no hay ninguno."""
        candidatos = [c for c in self.cycles.values() if es_seleccionable(c, cap)]
        if not candidatos:
            return None
        return min(candidatos, key=lambda c: (c.number, str(c.id)))

    def set_default_cycle(self, cycle_id: str):
        if cycle_id in self.cycles:
            self.selected_cycle = self.cycles[cycle_id]
            return

        raise Exception(f"Ciclo por defecto '{cycle_id}' no encontrado")
    
    def get_selected_cycle(self):
        if self.selected_cycle is None:
            raise Exception("No hay ciclo seleccionado")
        return self.selected_cycle