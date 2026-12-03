# core/runtime/laboratorio/envio.py
#
# Cuerpo de `PUT /api/v1/autoclave/ciclos/{equipo}/{numero_ciclo}` (estado
# completo del ciclo, idempotente) armado con lo que el autoclave guardó en su
# base: programa, operador, inicio y fin de la fila del ciclo, y las unidades
# con el resultado de la verificación que vio el backend (nunca lo que diga
# la UI). Puro: sin red, sin archivos.

from datetime import datetime

RESULTADOS_VERIFICACION = ("ok", "desconocida", "baja", "en_otro_ciclo", "formato_invalido")
ADVERTENCIAS = ("sin_llenado", "vencida", "lote_vencido")
SIN_CONEXION = "sin_conexion"          # resultado propio del autoclave (no del servidor)

EN_CURSO = "EN_CURSO"
COMPLETADO = "COMPLETADO"
FALLO = "FALLO"
CANCELADO = "CANCELADO"
INTERRUMPIDO = "INTERRUMPIDO"
RESULTADOS_FINALES = (COMPLETADO, FALLO, CANCELADO, INTERRUMPIDO)


def mapear_resultado(resultado_bd) -> str:
    """Resultado guardado en `ciclos.resultado` → resultado del contrato.
    COMPLETADO, CANCELADO e INTERRUMPIDO pasan igual; cualquier otro
    (FALLO, EMERGENCIA, SENSOR_AUSENTE, NO CONFORME, vacío...) es FALLO: la
    carga no está estéril. DECISIÓN SIN CONFIRMAR."""
    r = str(resultado_bd or "").strip().upper()
    if r in (COMPLETADO, CANCELADO, INTERRUMPIDO):
        return r
    return FALLO


def hora_con_zona(texto) -> str | None:
    """Hora ISO de la base (local, sin zona: `datetime.now().isoformat()`)
    con la zona del equipo, a segundos. None si falta o no se entiende."""
    if not isinstance(texto, str) or not texto.strip():
        return None
    try:
        dt = datetime.fromisoformat(texto.strip())
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.astimezone()
    return dt.isoformat(timespec="seconds")


def unidad(identificador: str, orden: int, verificacion) -> dict:
    """Una unidad del cuerpo. `verificacion` es lo que el backend recuerda de
    POST /laboratorio/verificar ({"resultado", ...}) o None si nunca se
    verificó: sin respuesta del servidor la unidad va «sin verificar»."""
    resultado = verificacion.get("resultado") if isinstance(verificacion, dict) else None
    if resultado in RESULTADOS_VERIFICACION:
        return {"identificador": identificador, "orden": int(orden),
                "resultado_local": resultado, "sin_verificar": False}
    return {"identificador": identificador, "orden": int(orden),
            "resultado_local": SIN_CONEXION if resultado == SIN_CONEXION else "",
            "sin_verificar": True}


def cuerpo_ciclo(fila: dict, unidades: list, cerrado: bool) -> dict | None:
    """Cuerpo del PUT. `fila` es la fila de `ciclos` (dict). Abierto =
    EN_CURSO sin fin; cerrado = resultado mapeado y `fin` = `fecha_fin`
    (entrega de la cámara, confirmación o cierre al arrancar). None si la
    fila no tiene un inicio legible."""
    if not isinstance(fila, dict):
        return None
    inicio = hora_con_zona(fila.get("fecha_inicio"))
    if inicio is None:
        return None
    fin = hora_con_zona(fila.get("fecha_fin")) if cerrado else None
    if cerrado and fin is None:
        return None
    unidades = [dict(u) for u in unidades or [] if isinstance(u, dict)]
    return {
        "programa": str(fila.get("nombre_ciclo") or "")[:120],
        "operador": str(fila.get("operador") or "")[:120],
        "inicio": inicio,
        "fin": fin,
        "resultado": mapear_resultado(fila.get("resultado")) if cerrado else EN_CURSO,
        "sin_verificar": any(u.get("sin_verificar") for u in unidades),
        "unidades": unidades,
    }
