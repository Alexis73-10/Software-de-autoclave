# core/runtime/bitacora.py
#
# O2e (tanda 6): presentación de la bitácora de auditoría (audit_log). Pura:
# no toca la base. Cada fila se describe por su código de evento (texto
# `bitacora.ev.<evento>` en el idioma vigente, con parámetros) y sus valores
# anterior/nuevo, convertidos a la unidad vigente cuando se sabe su magnitud
# (parámetros del equipo: unidad y clase de global_params.json).

import json

from autoclave.core.runtime import unidades as u

# Eventos con texto propio en el catálogo (bitacora.ev.<evento>). Uno que no
# esté aquí se muestra con el texto genérico y su código.
# D9-6 (tanda 9): la bitácora guarda solo eventos de seguridad, cambios de
# configuración y sesión. Retirados (quedan solo en el log de desarrollo):
# rechazo_401/403/409 (todo `_rechazar`), suspension_entra/sale, puerta_orden,
# puerta_orden_rechazada, PROGRAMA_SELECCIONADO, PROGRAMA_SELECCION_RECHAZADA,
# correo_prueba, impresora_prueba e impresion_ganancias.
EVENTOS = (
    "login_ok", "login_fallido", "login_bloqueado", "logout", "cambio_clave",
    "usuario_creado", "usuario_desactivado", "usuario_reactivado", "clave_restablecida",
    "operador_creado", "operador_desactivado", "operador_reactivado",
    "param_sistema_cambio", "idioma_configurado", "unidades_configuradas", "impresora_configurada",
    "mantenimiento_registrado", "mantenimiento_configurado",
    "falla_reconocida", "ciclo_interrumpido", "apagar_equipo",
    "modo_prueba_entra", "modo_prueba_sale", "modo_prueba_salida_forzada", "salida_prueba",
    "atrapamiento_orden_invertida", "ROLES_SENSOR",
    # O11 (tanda 11, D11-7.3): entradas quitadas al pasar un sensor a "No en uso"
    "entradas_mostradas",
    "calibracion_atm_ok", "calibracion_atm_abortada", "calibracion_atm_rechazada",
    "correo_configurado", "correo_enviado",
    # COR (3-dic): correo por Brevo (fallo de envío y clave API del equipo)
    "correo_fallido", "correo_clave_cambiada", "correo_clave_borrada",
    "respaldo_exportado", "respaldo_rechazado", "respaldo_restaurado",
    "aire_atmosferico_cortado_prueba", "apagado_windows_rechazado",
    "param_ciclo_cambio",
    # P4 (tanda 16, D-14.4): reconocimiento de la carga NO CONFORME no liberable.
    # FC-08 (tanda 21): ya no se escribe; se conserva para las filas históricas
    "ciclo_no_conforme_reconocido",
    # FC-12 (tanda 21): cancelación del ciclo, con el usuario si hay sesión
    "ciclo_cancelado",
    # T30-01 (tanda 30): inicio del ciclo con su operador (sesión o lista)
    "ciclo_iniciado",
    # X9 (tanda 9, D9-13.3 TMG-01): el cambio registrado como "en_curso" no
    # llegó al ciclo en curso porque su fase inició antes de aplicarlo
    "param_ciclo_no_aplicado_en_curso",
    # R8 (tanda 8, D8-5.12): reasignación de E/S
    "reasignacion_io", "reasignacion_io_fabrica", "reasignacion_io_rechazada",
    "reasignacion_io_verificada", "reinicio_control",
    # Tanda 23 (AIN-05): asignacion_io.json FORMATO 1 migrado a la numeración
    # RTD 01-06 / AI 01-16 (una fila, del sistema)
    "asignacion_io_migrada",
    # Composición de módulos (CMP-13, CMP-16): cambio de la composición desde
    # Opciones y recomendación de calibrar las analógicas movidas
    "composicion_modulos_cambiada", "recomendacion_calibracion",
    # MES-03.2 (tanda 23): conexión del módulo E/S. El nombre guardado en
    # audit_log no cambia (persistido); solo se le da texto con «módulo E/S»
    "tarjeta_conectada",
    # R11 (tanda 11, D11-1): reinicio del software (p. ej. al cambiar la impresora)
    "software_reiniciado",
    # C9 (tanda 9, D9-10): Manejo de ciclos
    "programa_creado", "programa_duplicado", "programa_habilitado", "programa_borrado",
    # Modo fábrica (Etapa 2, D-06): borrado de un programa de fábrica en FÁBRICA
    "programa_fabrica_borrado",
    # U11 (tanda 11, D11-6): cuentas del sistema Admin e Ingeniero
    "usuario_renombrado", "cuenta_sistema_rechazada",
    # T30-03 (tanda 30): eliminar usuario (sin borrar la fila) y cambiar su rol
    "usuario_eliminado", "usuario_rol_cambiado",
    # LIC-02 (licencia L0): contraseña de Admin/Ingeniero fijada en el asistente
    "contrasena_fijada_instalacion",
    # BIT-02 (tanda 17): única fila de la instalación, al terminar el asistente
    "equipo_instalado",
    # Modo fábrica (D-12): única fila nueva tras el cierre de fabricación (Etapa 5)
    "equipo_liberado_fabrica",
    # A13 (tanda 28; M3 de la tanda 28b): secado tras fallo del protocolo de
    # estado seguro (inicio y resultado: hecho, sin_vacio, cortado...).
    # AJ28B-08: antes se registraban como evento desconocido
    "estado_seguro_secado_iniciado", "estado_seguro_secado_terminado",
    # ENT-04 (tanda 31): confirmación forzada por un ingeniero sin la cámara
    # entregada (usuario y motivo vigente)
    "ciclo_confirmado_sin_entrega",
    # RCB-08.5 (registro de la carga, 19-nov): catálogo de carga
    "catalogo_carga_alta", "catalogo_carga_editado", "catalogo_carga_baja",
    "catalogo_carga_reactivado", "catalogo_carga_importado",
    # ACT (2-dic): actualización del software desde la USB (pedido del
    # ingeniero y, en el arranque siguiente, la versión que quedó)
    "actualizacion_iniciada", "software_actualizado",
)

# BIT-01/03/04 (tanda 17): eventos que ya no van a audit_log sino al log de
# desarrollo (como D9-6). Las filas ya guardadas no se borran (audit_log solo
# admite agregar): la vista las oculta. `entradas_mostradas` lo retira SON-01;
# `contrasena_fijada_instalacion` solo ocurría durante la instalación (BIT-02).
EVENTOS_RETIRADOS = frozenset({
    "salida_prueba", "modo_prueba_sale", "salida_prueba_cortada",
    "inicio_descartado_por_modo_prueba",
    "login_fallido", "logout",
    "entradas_mostradas",
    "contrasena_fijada_instalacion",
})

# Eventos que el código escribe sin texto propio en `EVENTOS` (se muestran con
# el genérico): del lazo de control y del respaldo de ciclos.
_EVENTOS_SIN_TEXTO = (
    "arranque_camara_no_segura", "salidas_sin_confirmar", "salidas_confirmadas",
    "salidas_confirmadas_tras_reintento", "inicio_descartado_por_modo_prueba",
    "ciclo_reimportado", "ciclo_completado_desde_respaldo",
    "calibracion_cambio", "mantenimiento_migrado",
)

# BIT-04: lista de eventos permitidos en audit_log (filtro central del escritor).
EVENTOS_REGISTRADOS = frozenset(EVENTOS + _EVENTOS_SIN_TEXTO) - EVENTOS_RETIRADOS


def se_registra(evento: str) -> bool:
    """BIT-04: ¿va a audit_log? Los retirados van solo al log de desarrollo.
    DECISIÓN SIN CONFIRMAR: un evento desconocido (ni permitido ni retirado)
    SÍ se registra, con aviso en el log: en un equipo Clase C es preferible una
    fila de más a perder un evento de seguridad nuevo que nadie agregó a la
    lista. `tests/test_t17_f2_bitacora.py` exige que todo evento literal del
    código esté clasificado."""
    return evento not in EVENTOS_RETIRADOS


# BIT-05 (tanda 17): categorías del filtro «Tipo» de la bitácora.
CATEGORIAS = ("seguridad", "configuracion", "usuarios_sesion", "mantenimiento_calibracion", "sistema")
_CATEGORIA = {
    "seguridad": (
        "falla_reconocida", "ciclo_interrumpido", "apagar_equipo",
        "modo_prueba_entra", "modo_prueba_sale", "modo_prueba_salida_forzada", "salida_prueba",
        "salida_prueba_cortada", "atrapamiento_orden_invertida", "aire_atmosferico_cortado_prueba",
        "apagado_windows_rechazado", "ciclo_no_conforme_reconocido", "ciclo_cancelado",
        "ciclo_iniciado",
        "arranque_camara_no_segura", "salidas_sin_confirmar", "salidas_confirmadas",
        "salidas_confirmadas_tras_reintento", "inicio_descartado_por_modo_prueba",
        "estado_seguro_secado_iniciado", "estado_seguro_secado_terminado",
        "ciclo_confirmado_sin_entrega",
    ),
    "configuracion": (
        "param_sistema_cambio", "idioma_configurado", "unidades_configuradas",
        "impresora_configurada", "param_ciclo_cambio", "param_ciclo_no_aplicado_en_curso",
        "ROLES_SENSOR", "entradas_mostradas", "correo_configurado",
        "correo_clave_cambiada", "correo_clave_borrada",
        "programa_creado", "programa_duplicado", "programa_habilitado", "programa_borrado",
        "programa_fabrica_borrado",
        "reasignacion_io", "reasignacion_io_fabrica", "reasignacion_io_rechazada",
        "reasignacion_io_verificada", "asignacion_io_migrada", "composicion_modulos_cambiada",
        "catalogo_carga_alta", "catalogo_carga_editado", "catalogo_carga_baja",
        "catalogo_carga_reactivado", "catalogo_carga_importado",
    ),
    "usuarios_sesion": (
        "login_ok", "login_fallido", "login_bloqueado", "logout", "cambio_clave",
        "usuario_creado", "usuario_desactivado", "usuario_reactivado", "clave_restablecida",
        "operador_creado", "operador_desactivado", "operador_reactivado",
        "usuario_renombrado", "cuenta_sistema_rechazada", "contrasena_fijada_instalacion",
        "usuario_eliminado", "usuario_rol_cambiado",
    ),
    "mantenimiento_calibracion": (
        "mantenimiento_registrado", "mantenimiento_configurado",
        "calibracion_atm_ok", "calibracion_atm_abortada", "calibracion_atm_rechazada",
        "calibracion_cambio", "mantenimiento_migrado", "recomendacion_calibracion",
    ),
    "sistema": (
        "correo_enviado", "correo_fallido",
        "respaldo_exportado", "respaldo_rechazado", "respaldo_restaurado",
        "reinicio_control", "software_reiniciado", "equipo_instalado",
        "actualizacion_iniciada", "software_actualizado",
        "equipo_liberado_fabrica",
        "ciclo_reimportado", "ciclo_completado_desde_respaldo", "tarjeta_conectada",
    ),
}
CATEGORIA_DE_EVENTO = {ev: cat for cat, evs in _CATEGORIA.items() for ev in evs}


def categoria_de(evento: str) -> str:
    """Categoría BIT-05 de un evento; uno sin clasificar va a «sistema»."""
    return CATEGORIA_DE_EVENTO.get(evento, "sistema")


def eventos_de_categoria(categoria: str) -> list[str]:
    """Eventos visibles (no retirados) de una categoría, para filtrar la consulta."""
    return sorted(ev for ev in _CATEGORIA.get(categoria, ()) if ev not in EVENTOS_RETIRADOS)


def decodificar(texto):
    if texto is None or texto == "":
        return None
    if not isinstance(texto, str):
        return texto
    try:
        return json.loads(texto)
    except (TypeError, ValueError):
        return texto


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def formatear_valor(valor, meta: dict | None, unidades: dict, p_atm=None) -> str:
    """Un valor escalar en la unidad vigente si `meta` dice su magnitud
    ({"unidad": "°C"|"kPa"|..., "clase": "absoluto"|"diferencia"})."""
    if valor is None:
        return "—"
    if not _num(valor) or not isinstance(meta, dict):
        return str(valor)
    unidad = str(meta.get("unidad") or "")
    dif = meta.get("clase") == "diferencia"
    try:
        if unidad in ("°C", "C"):
            f = u.formatear_dtemp if dif else u.formatear_temp
            return f(valor, unidades.get("temperatura") or "C")
        if unidad == "kPa":
            if dif:
                return u.formatear_dpres(valor, unidades.get("presion") or "kPa")
            return u.formatear_pres(valor, unidades.get("presion") or "kPa", p_atm)
    except Exception:
        pass
    return f"{valor:g} {unidad}".strip() if isinstance(valor, float) else f"{valor} {unidad}".strip()


def formatear(valor, metas: dict, unidades: dict, p_atm=None) -> str:
    """Texto de un valor anterior/nuevo: dict {clave: v} (parámetros del
    equipo) o escalar; los dict sin metadatos se muestran como clave=valor."""
    valor = decodificar(valor)
    if isinstance(valor, dict):
        partes = []
        for k, v in valor.items():
            if isinstance(v, (dict, list)):
                v = json.dumps(v, ensure_ascii=False)
            partes.append(formatear_valor(v, metas.get(k), unidades, p_atm) if len(valor) == 1
                          else f"{k}={formatear_valor(v, metas.get(k), unidades, p_atm)}")
        return ", ".join(partes)
    if isinstance(valor, list):
        return json.dumps(valor, ensure_ascii=False)
    return "" if valor is None else formatear_valor(valor, None, unidades, p_atm)


def _clave_texto(evento: str, detalle, nuevo=None) -> str:
    # C9 (tanda 9): deshabilitar un programa tiene su propio texto (el valor
    # booleano no se muestra crudo)
    if evento == "programa_habilitado" and isinstance(nuevo, dict) and nuevo.get("habilitado") is False:
        return "bitacora.ev.programa_deshabilitado"
    # D8-5.7 (tanda 8): el cambio automático del modo de descompresión al
    # cambiar el tipo de carga se distingue del cambio hecho por el usuario
    if (evento == "param_ciclo_cambio" and isinstance(detalle, dict) and detalle.get("automatico") is True
            and str(detalle.get("causa") or "").endswith("/globals/tipo_carga")):
        return "bitacora.ev.param_ciclo_automatico"
    return f"bitacora.ev.{evento}" if evento in EVENTOS else "bitacora.ev_generico"


def presentar(fila: dict, metas: dict, unidades: dict, p_atm=None) -> dict:
    """Fila de la API: los campos de audit_log más `anterior`/`nuevo` ya en la
    unidad vigente y `clave_texto` (catálogo) con sus parámetros."""
    anterior = formatear(fila.get("valor_anterior"), metas, unidades, p_atm)
    nuevo = formatear(fila.get("valor_nuevo"), metas, unidades, p_atm)
    evento = fila.get("evento") or ""
    detalle = fila.get("detalle")
    if isinstance(detalle, str):
        detalle = decodificar(detalle)
    return {
        "id": fila.get("id"), "ts": fila.get("ts"), "usuario": fila.get("usuario") or "",
        "rol": fila.get("rol") or "", "evento": evento, "entidad": fila.get("entidad") or "",
        "anterior": anterior, "nuevo": nuevo,
        "detalle": detalle if isinstance(detalle, dict) else None,
        "clave_texto": _clave_texto(evento, detalle, decodificar(fila.get("valor_nuevo"))),
    }
