# core/runtime/columnas_ticket.py
#
# TIR-10 (tirilla con las entradas mostradas, decisión de Cristian Cubides
# 2-dic): qué sondas se imprimen como columnas de la tabla de lecturas del
# ticket del ciclo y con qué nombre de pantalla. Se resuelve una vez al
# iniciar el ciclo (CycleLogger) y la lista queda fija hasta su cierre; se
# guarda con el ciclo (base y respaldo, TIR-07) para que la reimpresión, el
# PDF y el paquete de liberación salgan iguales a la tirilla en vivo.
#
# Reglas:
#   1. Las columnas son las entradas mostradas del programa (1 a 3, en el
#      orden del menú), sin las no instaladas. Las sondas No en uso elegidas
#      (en pantalla «(monitoreo)», SON-01) también se imprimen, marcadas
#      «(monitoreo)» en la leyenda (TIR-11, pedido de Cristian Cubides 10-dic;
#      antes se excluían).
#   2. La sonda de control (Principal) se imprime siempre: si no está entre
#      las entradas mostradas va primera y, si así quedaran 4 columnas, se
#      descarta la última entrada mostrada (DECISIÓN SIN CONFIRMAR).
#
# Solo registro e impresión: no toca control, fases, salidas ni seguridad.

import logging

logger = logging.getLogger(__name__)

MAX_COLUMNAS = 3
TIPO_TEMP = "temp"
TIPO_PRES = "pres"
# Columnas de un ciclo guardado antes de TIR (TIR-07): Principal y presión
PRINCIPAL_POR_OMISION = "temp_camara"
PRESION_POR_OMISION = "pres_camara"


def tipo_de(clave) -> str:
    """"temp", "pres" o "" según el nombre de la AI."""
    if not isinstance(clave, str):
        return ""
    if clave.startswith("temp_"):
        return TIPO_TEMP
    if clave.startswith("pres_"):
        return TIPO_PRES
    return ""


def resolver(entradas, principal: str, no_en_uso=(), habilitadas=None) -> list[str]:
    """Claves de AI de las columnas, en orden (TIR-10). Puro.

    `entradas`: entradas mostradas del programa (orden del menú).
    `principal`: AI de la sonda de control del programa.
    `no_en_uso`: AI de las sondas No en uso del programa. TIR-11 (10-dic): ya
    no se excluyen; se conserva el parámetro por compatibilidad (la marca la
    pone `describir`).
    `habilitadas`: AI que declara el perfil (sondas instaladas); None o vacía =
    desconocidas (no se filtra, como gestion_programas.entradas_de)."""
    lista: list[str] = []
    for e in entradas or []:
        if not tipo_de(e) or e in lista:
            continue
        if habilitadas and e not in habilitadas:
            continue
        lista.append(e)
    lista = lista[:MAX_COLUMNAS]
    if principal not in lista:
        lista = ([principal] + lista)[:MAX_COLUMNAS]
    return lista


def nombre_pantalla(clave: str, idioma: str) -> str:
    """Nombre de la entrada tal como aparece en pantalla (i18n `io.ai.<clave>`);
    sin traducción, la clave. Nunca lanza."""
    try:
        from autoclave import i18n
        if i18n.existe(f"io.ai.{clave}", idioma):
            return i18n.t(f"io.ai.{clave}", idioma)
    except Exception:
        pass
    return str(clave)


def describir(clave: str, principal: bool, monitoreo: bool = False) -> dict:
    """Columna para guardar con el ciclo: clave interna, tipo, nombre de
    pantalla en los dos idiomas (al iniciar) y si es la Principal. TIR-11:
    `monitoreo` (sonda No en uso) solo se guarda si es True, para que las
    columnas de siempre queden con el mismo JSON."""
    columna = {"clave": clave, "tipo": tipo_de(clave), "principal": bool(principal),
               "nombre": {"es": nombre_pantalla(clave, "es"), "en": nombre_pantalla(clave, "en")}}
    if monitoreo and not principal:
        columna["monitoreo"] = True
    return columna


def columnas_por_omision(principal: str = PRINCIPAL_POR_OMISION) -> list[dict]:
    """Principal y presión de cámara (la tabla de antes de TIR)."""
    return [describir(principal, True), describir(PRESION_POR_OMISION, False)]


def principal_de(programa) -> str:
    """AI de la sonda Principal del programa (temp_camara ante un error)."""
    try:
        from autoclave.core.managers import gestion_programas as gp
        from autoclave.core.runtime import sensores_ciclo as sc
        return gp.AI_DE_SENSOR.get(sc.sensor_principal(programa), PRINCIPAL_POR_OMISION)
    except Exception:
        return PRINCIPAL_POR_OMISION


def columnas_de_programa(programa, profile) -> list[dict]:
    """Columnas del ticket de un ciclo que inicia con `programa` en el equipo
    de `profile` (TIR-10). Ante cualquier error, la Principal y la presión de
    cámara. Nunca lanza."""
    principal = principal_de(programa)
    try:
        from autoclave.core.managers import gestion_programas as gp
        from autoclave.core.runtime import io_names
        try:
            habilitadas = io_names.leer_io_enabled(profile=profile)["AI"]
        except Exception:
            habilitadas = None
        entradas = gp.entradas_de(programa, habilitadas)
        no_en_uso = gp.entradas_no_en_uso(programa, habilitadas)
        claves = resolver(entradas, principal, no_en_uso, habilitadas)
        no = set(no_en_uso or ())
        return [describir(c, c == principal, c in no) for c in claves]
    except Exception:
        logger.exception("Ticket: no se pudieron resolver las columnas; Principal y presión")
        return columnas_por_omision(principal)


def clave_estado(clave: str) -> str:
    """Clave de la lectura en EstadoAutoclave (temp_referencia → temp_ref)."""
    try:
        from autoclave.core.runtime import io_names
        return io_names.clave_estado(clave)
    except Exception:
        return clave


def valores(columnas, sensores_temp: dict, sensores_pres: dict) -> list:
    """Lectura vigente de cada columna (None sin lectura). Nunca lanza."""
    salida = []
    for c in columnas or []:
        try:
            fuente = sensores_temp if c.get("tipo") == TIPO_TEMP else sensores_pres
            v = (fuente or {}).get(clave_estado(c.get("clave")))
            salida.append(float(v) if isinstance(v, (int, float))
                          and not isinstance(v, bool) else None)
        except Exception:
            salida.append(None)
    return salida
