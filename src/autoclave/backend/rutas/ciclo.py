# autoclave/backend/rutas/ciclo.py
#
# Rutas del ciclo: programa activo, inicio, aborto, progreso, fallas, estado
# seguro y salidas (/cycle, /cycles, /fault, /safe-state, /outputs).
# ORG-12 (tanda 15): movido sin cambios desde backend/server.py; se registra
# en server.py con app.include_router.

import logging
from fastapi import HTTPException, Body, Header, Request
from pydantic import BaseModel
from autoclave.core.runtime import progreso_ciclo
from autoclave.core.runtime import sensores_ciclo as sc
from autoclave.state_machine.machine.enum_global import GlobalState
from fastapi import APIRouter

from autoclave.backend.dependencias import (DISTINTO_DE_CICLO, RechazoApi, _Rechazo, _auditar,
    _log_desarrollo, _nombre_estado, _rechazar, _rechazar_si_config_invalida, _token_de,
    context, guard_estado, reautenticar, requiere_rol, tokens)
from autoclave.core.managers.cycle_manager import es_seleccionable
from autoclave.backend.rutas._comun import (_ai_habilitadas, _campos_motivo, _carga_liquida,
    _ciclo_de_pantalla, _i18n_t, _motivo_paro, _nombres_ciclo, _salidas_sin_confirmar_pendiente,
    _terminacion_y_alarmas)
from autoclave.auth.roles import ROL_INGENIERO

# Mismo nombre de logger que antes de partir server.py (ORG-12): los
# registros conservan su origen "autoclave.backend.server".
logger = logging.getLogger("autoclave.backend.server")

router = APIRouter()


@router.get("/cycle")
def get_selected_cycle():
    cycle = context.cycle_manager.get_selected_cycle()

    if cycle is None:
        raise HTTPException(status_code=404, detail="No hay ciclo seleccionado")

    return {
        "id": cycle.id,
        "name": cycle.name,
        "nombres": _nombres_ciclo(cycle),
        "number": getattr(cycle, "number", None),
        "parameters": cycle.parameters,
        **_entradas_mostradas_de(cycle),
    }


def _entradas_mostradas_de(cycle) -> dict:
    """O3 (tanda 6): entradas mostradas (1 a 3) del programa para Preciclo,
    Ciclo y gráfica, y las que tienen el sensor "No en uso" en el programa.
    Tanda 17 (SON-01, revierte O11 / D11-7): una sonda instalada No en uso se
    muestra y se registra como monitoreo; `entradas_no_en_uso` (solo las de
    sondas instaladas, AI habilitadas por el perfil) ya no filtra: la UI la
    usa para el rótulo «(monitoreo)». Solo presentación; ante cualquier
    error, la omisión del programa."""
    from autoclave.core.managers import gestion_programas as gp
    try:
        habilitadas = _ai_habilitadas()
    except Exception:
        habilitadas = None
    try:
        no_en_uso = gp.entradas_no_en_uso(cycle, habilitadas)
    except Exception:
        no_en_uso = []
    try:
        if habilitadas is None:
            raise ValueError("sin AI habilitadas")
        entradas = gp.entradas_de(cycle, habilitadas)
    except Exception:
        try:
            entradas = gp.entradas_por_omision(cycle)
        except Exception:
            entradas = [e for e in gp.ENTRADAS_POR_OMISION if e not in no_en_uso]
    return {"entradas_mostradas": entradas, "entradas_no_en_uso": no_en_uso}


# S2 (tanda 2): origen declarado por el cliente (no autenticado) del cambio de
# programa, para la bitácora. Lista cerrada: un valor desconocido se rechaza.
ORIGENES_SELECCION = ("puerta_1", "puerta_2", "remoto", "desconocido")


class _SelectCycleBody(BaseModel):
    cycle_id: str
    # Opcional: el endpoint sigue sin sesión (decisión 2 de Cristian Cubides)
    origen: str | None = None


@router.post("/cycle/select")
def select_cycle(body: _SelectCycleBody, request: Request):
    """Cambia el programa activo. Sin sesión y permitido en FALLA (decisión 2
    de Cristian Cubides, 19-oct: ningún fallo exige técnico). Rechazado con un ciclo
    en curso en sentido amplio (ControlLoop._motivo_no_cambiar_ciclo), con un
    programa dañado (RB-04.4) y con un programa de líquidos en un equipo sin
    esa capacidad (T11). El cambio y todos sus rechazos quedan en audit_log
    con el origen DECLARADO (no autenticado), el cliente HTTP y el estado (S2).
    Lectura del programa anterior, cambio en el lazo y en el CycleManager van
    juntos bajo el lock de la máquina; la bitácora se escribe al soltarlo."""
    entidad = "/cycle/select"
    detalle = {"origen": body.origen or "desconocido",
               "origen_autenticado": False,
               "cliente": request.client.host if request.client else ""}
    cycle = context.cycle_manager.cycles.get(body.cycle_id)
    nombre = getattr(cycle, "name", None)

    def rechazar(status: int, codigo: str, motivo: str, anterior=None, estado=""):
        # D9-6 (tanda 9): solo log de desarrollo
        _log_desarrollo("PROGRAMA_SELECCION_RECHAZADA", entidad=entidad,
                        anterior=anterior, nuevo=body.cycle_id,
                        detalle={**detalle, "estado": estado or _nombre_estado(),
                                 "codigo": codigo, "motivo": motivo, "programa": nombre})
        raise RechazoApi(status, codigo, motivo)

    if detalle["origen"] not in ORIGENES_SELECCION:
        rechazar(422, "origen_invalido",
                 "Origen desconocido: %r (válidos: %s)"
                 % (detalle["origen"][:40], ", ".join(ORIGENES_SELECCION)))
    if cycle is None:
        rechazar(404, "programa_no_encontrado", f"Ciclo '{body.cycle_id}' no encontrado")
    if getattr(cycle, "source", "user") != "user":
        rechazar(422, "programa_de_fabrica", "Solo se pueden seleccionar ciclos de usuario")
    # RB-04.4 (T10): un programa dañado no es ejecutable
    if getattr(cycle, "danado", None):
        rechazar(409, "PROGRAMA_NO_EDITABLE",
                 f"Programa dañado (fuera del catálogo): {cycle.danado[0]}")
    # O1 (tanda 5): un programa deshabilitado no se selecciona
    if getattr(cycle, "habilitado", True) is False:
        rechazar(409, "programa_deshabilitado", "Programa deshabilitado")
    # T11 (revisión de S2): líquidos solo en equipos con esa capacidad
    if _carga_liquida(cycle) and getattr(getattr(context, "cap", None), "has_liquids", None) is False:
        rechazar(409, "carga_liquida_no_disponible",
                 "Este equipo no admite programas de carga líquida")

    loop = context.control_loop
    with loop.bloqueo_maquina():
        anterior = getattr(getattr(loop, "cycle", None), "id", None)
        estado = _nombre_estado()
        ok, reason = loop.set_active_cycle(cycle)
        if ok:
            context.cycle_manager.set_default_cycle(body.cycle_id)
    detalle["estado"] = estado
    if not ok:
        rechazar(409, "cambio_no_permitido", reason, anterior=anterior, estado=estado)

    # D9-6 (tanda 9): solo log de desarrollo
    _log_desarrollo("PROGRAMA_SELECCIONADO", entidad=entidad, anterior=anterior,
                    nuevo=body.cycle_id, detalle={**detalle, "programa": nombre})
    return {"ok": True, "id": cycle.id, "name": cycle.name}


@router.get("/cycle/current/progress")
def get_current_cycle_progress():
    """Progreso del ciclo en curso para la pantalla QML (fases que aplican,
    fase activa, duración por fase, transcurrido y restante en segundos
    monotónicos). Separado de /status para no cargar su sondeo de 200 ms.
    Sigue respondiendo con el ciclo terminado mientras la máquina espera la
    confirmación del operador. Sin ciclo: {"activo": false}."""
    ciclo_id = _ciclo_de_pantalla()
    transcurrido = context.cycle_logger.transcurrido_s() if ciclo_id is not None else None
    if ciclo_id is None or transcurrido is None:
        return {"activo": False}

    # las fases que aplican salen de la copia con la que corre el ciclo (T-17)
    cycle = context.control_loop.programa_en_ejecucion()
    aplicables = progreso_ciclo.fases_aplicables(cycle, context.cap)
    filas = [dict(f) for f in context.db.get_fases_ciclo(ciclo_id)]

    fila_ciclo = context.db.get_ciclo(ciclo_id)
    tipo = fila_ciclo["tipo_ciclo"] if fila_ciclo is not None else getattr(cycle, "id", "")
    referencias = {}
    for fase, duracion in context.db.get_duraciones_referencia(tipo).items():
        fase_ui = progreso_ciclo.fase_ui(fase)
        if fase_ui is not None:
            referencias[fase_ui] = referencias.get(fase_ui, 0.0) + duracion

    fase_ciclo = getattr(context.estado, "fase_ciclo", "") or ""
    # C-13.7 (tanda 12): restante de exposición que publica ESTERILIZACION
    # (refleja el reinicio del conteo tras una excursión de Referencia)
    restante_exp = getattr(context.estado, "exposicion_restante_s", None)
    if not isinstance(restante_exp, (int, float)) or isinstance(restante_exp, bool):
        restante_exp = None
    # LLF A-1: total del conteo de exposición (referencia_s de la esterilización activa)
    total_exp = getattr(context.estado, "exposicion_total_s", None)
    if not isinstance(total_exp, (int, float)) or isinstance(total_exp, bool):
        total_exp = None
    progreso = progreso_ciclo.armar_progreso(aplicables, filas, fase_ciclo, transcurrido,
                                             referencias, restante_exp,
                                             total_exposicion_s=total_exp)
    # T30-02: avance crudo de la fase activa (el texto lo arma la UI)
    progreso["detalle_fase"] = progreso_ciclo.detalle_fase(
        progreso.get("fase_activa"), context.estado, cycle, context.cap,
        getattr(context, "config_manager", None))
    # F0E-05 (12-dic): F0 en vivo de todo el ciclo (None fuera de laboratorio)
    progreso["f0"] = progreso_ciclo.f0_ciclo(context.estado, cycle, context.cap)
    # FC-06/FC-13 (tanda 21): con el ciclo terminado, la fase en que terminó,
    # cómo terminó y las alarmas del ciclo. P4 (NO CONFORME) se retiró (FC-08).
    if progreso.get("resultado") is not None:
        progreso.update(_terminacion_y_alarmas(ciclo_id, fase_ciclo, progreso))
        # ENT-12 (tanda 31): entrega de la cámara, solo con resultado
        progreso["entrega"] = _entrega_publicada(_entrega_actual())
    return {
        "activo": True,
        "ciclo_db_id": ciclo_id,
        "fase_ciclo": fase_ciclo,
        **progreso,
    }


@router.get("/cycle/current/graph")
def get_current_cycle_graph(desde_id: int | None = None):
    """Serie de la gráfica del ciclo en curso (~1 s, t_s monotónico, con
    temp_ref). Sin desde_id devuelve el histórico completo (al entrar o tras
    reiniciar la UI); con desde_id solo las lecturas posteriores a ese id."""
    ciclo_id = _ciclo_de_pantalla()
    if ciclo_id is None:
        return {"ciclo_db_id": None, "lecturas": []}
    rows = context.db.get_lecturas_grafica(ciclo_id, desde_id)
    # Tanda 17 (SON-01): las sondas instaladas, también las No en uso (monitoreo)
    sondas = sc.sondas_grafica(getattr(context, "profile", None))
    return {
        "ciclo_db_id": ciclo_id,
        "lecturas": [
            {
                "id":          r["id"],
                "t_s":         r["t_s"],
                "fase":        r["fase"],
                "fase_ui":     progreso_ciclo.fase_ui(r["fase"]),
                **sc.temperaturas_grafica(r, sondas),
                "pres_camara": r["pres_camara"],
            }
            for r in rows
        ],
    }


@router.post("/cycle/start")
def start_cycle(body: dict | None = Body(default=None),
                authorization: str | None = Header(None)):
    """
    Solicita el inicio del ciclo de esterilización.
    Sólo tiene efecto cuando el sistema está en estado PREPARADO y
    la flag LISTO_PARA_CICLO es True.  La máquina de estados gestiona
    la transición real.
    Sin base de datos (T8, §7.6) exige {"confirmar_sin_registro": true} en
    cada ciclo: queda sin operador y sin registro en la base (respaldo y ticket).
    O1 (tanda 3): si la petición trae un token de sesión válido, ese usuario es
    el operador del ciclo (se guarda en la base, el respaldo y el ticket). El
    inicio sigue sin exigir sesión: sin token (o con uno vencido) el ciclo queda
    sin operador identificado; el token no se valida como requisito.
    """
    sesion_operador = tokens.obtener(_token_de(authorization))
    estado = context.estado
    _rechazar_si_config_invalida("/cycle/start")
    if getattr(context, "sin_base_de_datos", False) is True:
        if not (isinstance(body, dict) and body.get("confirmar_sin_registro") is True):
            _rechazar(409, "confirmar_sin_registro",
                      "Base de datos no disponible: confirme que desea iniciar el ciclo "
                      "sin registro en la base", "/cycle/start")
        # SAF-01 de T8: sin base, el respaldo es el único registro electrónico
        error = context.respaldo_ciclos.probar_escritura()
        if error is not None:
            _rechazar(503, "respaldo_no_disponible",
                      f"Sin base de datos y sin respaldo del ciclo ({error}): no se puede "
                      "iniciar un ciclo", "/cycle/start")
    if getattr(context.control_loop, "apagando", False) is True:
        _rechazar(409, "apagado_en_curso", "El equipo se está apagando", "/cycle/start")
    # ACT, SAF-A1: con el Setup de una actualización aún abierto (tope
    # vencido) o un instalador abierto a mano no se inicia: al instalar
    # cerraría el software a mitad del ciclo (el Setup, a su vez, se niega
    # con un ciclo en curso: tools/instalador/act_ciclo.iss)
    if _setup_de_actualizacion_abierto():
        _rechazar(409, "actualizacion_pendiente",
                  "El instalador de una actualización sigue abierto: ciérrelo o termine "
                  "la instalación antes de iniciar un ciclo", "/cycle/start")
    # T30-01: sin sesión válida y con operadores activos, el operador elegido
    # (operador_id) es obligatorio; falla cerrada
    operador_lista = None
    if sesion_operador is None:
        operador_lista = _operador_de_la_lista(body)
    # RCB-04.3: catálogo activo leído antes del lock (la base no se consulta
    # con el lock de la máquina tomado); la resolución va bajo el lock
    catalogo_carga = _catalogo_carga_activo(body)

    # S2 (revisión): la validación del programa y START_CICLO van juntas bajo
    # el lock de la máquina: un /cycle/select concurrente no puede cambiar el
    # programa entre la validación y el inicio. La bitácora del rechazo se
    # escribe al soltar el lock.
    with context.control_loop.bloqueo_maquina():
        # TMG-04 / SAF-02 de la revisión S2b (D8-2.11): ni con el modo prueba
        # activo ni con el ALL_OFF de su salida sin confirmar (la máquina está
        # pausada: START_CICLO quedaría pendiente y el ciclo arrancaría solo)
        rechazo = _rechazo_salidas_pendientes() or _validar_inicio(estado)
        carga, rechazo_carga = (None, None) if rechazo is not None else _carga_del_inicio(
            body, catalogo_carga)
        if rechazo is None and rechazo_carga is None:
            if sesion_operador is not None:
                operador = sesion_operador.usuario
            else:
                operador = operador_lista["nombre"] if operador_lista else ""
            estado.operador_inicio = operador
            # RCB-04.1/04.3: la carga va con este mismo inicio (None si no hay);
            # se fija siempre para que nunca quede la de un inicio anterior
            estado.carga_inicio = carga
            estado.set_flag("START_CICLO", True)
    if rechazo_carga is not None:
        status, codigo, motivo, extra = rechazo_carga
        _rechazar(status, codigo, motivo, "/cycle/start", extra=extra)
    if rechazo is not None:
        if rechazo[0] is None:
            raise HTTPException(status_code=409, detail=rechazo[1])
        _rechazar(409, rechazo[0], rechazo[1], "/cycle/start")
    # T30-01: fila del inicio con el operador (sesión, lista o ninguno).
    # DECISIÓN SIN CONFIRMAR: sin sesión, el usuario de la fila es el
    # operador elegido (rol vacío), para que el filtro Usuario lo encuentre.
    detalle = {"origen_operador": ("sesion" if sesion_operador is not None
                                   else "lista" if operador_lista else "sin_operador"),
               "operador": operador,
               "programa": getattr(getattr(context.control_loop, "cycle", None), "id", None)}
    if operador_lista:
        detalle["operador_id"] = operador_lista["id"]
    if carga is not None:
        # RCB-04.6: lote y cantidad de elementos, sin la lista
        from autoclave.core.runtime import registro_carga as rc
        detalle["lote"] = carga["lote"]
        detalle["n_elementos"] = rc.total_elementos(carga)
    _auditar("ciclo_iniciado", sesion_operador,
             usuario="" if sesion_operador is not None else operador,
             entidad="/cycle/start", valor_nuevo=operador or "—", detalle=detalle)
    _registrar_laboratorio(body)
    return {"ok": True, "action": "START_CICLO"}


def _registrar_laboratorio(body) -> None:
    """LAB (2-dic): unidades del Software de laboratorio de este inicio
    (`laboratorio.unidades`, lista de identificadores). Después de aceptar
    el inicio y fuera del lock de la máquina; nunca lanza ni demora el
    inicio (no habla con la red: el trabajador del servicio enlaza las
    unidades con el ciclo y lo envía). Sin laboratorio habilitado, nada."""
    try:
        datos = body.get("laboratorio") if isinstance(body, dict) else None
        if not isinstance(datos, dict) or not datos.get("unidades"):
            return
        context.laboratorio.registrar_inicio(datos.get("unidades"))
    except Exception:
        logger.exception("/cycle/start: no se pudieron registrar las unidades de laboratorio")


CARGA_REQUERIDA = "carga_requerida"
CARGA_INVALIDA = "carga_invalida"


def _catalogo_carga_activo(body) -> dict:
    """RCB-04.3: {codigo: nombre} del catálogo activo, solo si el inicio trae
    carga. Sin base o ante un error, {} (los códigos quedan «sin catálogo»;
    el nombre no decide nada del ciclo). Nunca lanza."""
    if not (isinstance(body, dict) and body.get("carga")):
        return {}
    if getattr(context, "sin_base_de_datos", False) is True:
        return {}
    try:
        catalogo = context.db.catalogo_carga_activo()
        return catalogo if isinstance(catalogo, dict) else {}
    except Exception:
        logger.exception("/cycle/start: no se pudo leer el catálogo de carga")
        return {}


def _carga_del_inicio(body, catalogo: dict):
    """RCB-04.2: (carga resuelta | None, None) o (None, rechazo) con rechazo =
    (status, código, texto, extra). 422 carga_invalida si la carga no cumple
    las reglas; 409 carga_requerida si el programa la exige y falta el lote o
    no hay al menos un elemento. Llamar bajo bloqueo_maquina(). Falla
    cerrada: un error al leer el programa o al validar rechaza."""
    from autoclave.core.managers import catalogo_parametros as cp
    from autoclave.core.runtime import registro_carga as rc
    try:
        cruda = body.get("carga") if isinstance(body, dict) else None
        try:
            carga = rc.validar_carga(cruda)
        except rc.CargaInvalida as e:
            return None, (422, CARGA_INVALIDA, _i18n_t("registro_carga.err_invalida"),
                          {"motivo": e.motivo, "campo": e.campo})
        programa = getattr(context.control_loop, "cycle", None)
        parametros = getattr(programa, "parameters", None)
        if cp.registro_carga_obligatorio(parametros) and not rc.tiene_lote_y_elementos(carga):
            return None, (409, CARGA_REQUERIDA, _i18n_t("registro_carga.err_requerida"), None)
        return rc.resolver(carga, catalogo, cp.impresion_carga(parametros)), None
    except Exception:
        logger.exception("/cycle/start: no se pudo validar la carga")
        return None, (422, CARGA_INVALIDA, _i18n_t("registro_carga.err_invalida"),
                      {"motivo": "error", "campo": ""})


OPERADOR_REQUERIDO = "operador_requerido"
OPERADOR_INVALIDO = "operador_invalido"
OPERADOR_NO_VERIFICABLE = "operador_no_verificable"


def _operador_de_la_lista(body) -> dict | None:
    """T30-01: operador elegido para un inicio sin sesión válida.
    None si no se exige (sin base de datos, como hoy, o sin operadores
    activos); {"id", "nombre"} si `operador_id` es un operador activo. Si no,
    rechaza: 409 operador_requerido (falta), 422 operador_invalido (inactivo,
    inexistente o mal formado) o 503 operador_no_verificable (no se pudo leer
    la lista: falla cerrada, DECISIÓN SIN CONFIRMAR)."""
    if getattr(context, "sin_base_de_datos", False) is True:
        return None
    try:
        activos = [o for o in list(context.db.listar_operadores(solo_activos=True))
                   if isinstance(o, dict) and o.get("activo") is not False]
    except Exception:
        logger.exception("/cycle/start: no se pudo leer la lista de operadores")
        _rechazar(503, OPERADOR_NO_VERIFICABLE, _i18n_t("operador_ciclo.err_no_verificable"),
                  "/cycle/start")
    if not activos:
        return None
    ident = body.get("operador_id") if isinstance(body, dict) else None
    if ident is None:
        _rechazar(409, OPERADOR_REQUERIDO, _i18n_t("operador_ciclo.err_requerido"),
                  "/cycle/start")
    if not isinstance(ident, int) or isinstance(ident, bool):
        _rechazar(422, OPERADOR_INVALIDO, _i18n_t("operador_ciclo.err_invalido"), "/cycle/start")
    for o in activos:
        if o.get("id") == ident and isinstance(o.get("nombre"), str) and o["nombre"].strip():
            return {"id": ident, "nombre": o["nombre"]}
    _rechazar(422, OPERADOR_INVALIDO, _i18n_t("operador_ciclo.err_invalido"), "/cycle/start")


PRINCIPAL_SIN_LECTURA = "PRINCIPAL_SIN_LECTURA"


def _rechazo_principal_sin_lectura(estado) -> tuple | None:
    """(código, motivo) si el sensor Principal del programa seleccionado está
    declarado y sin lectura válida; None si lee (o no está declarado: ese
    caso lo rechaza verificar_inicio con su propio código, igual que un error
    al evaluar)."""
    seleccionado = getattr(context.control_loop, "cycle", None)
    try:
        principal = sc.sensor_principal(seleccionado)
        if sc.estado_sensor(getattr(context, "profile", None), estado, principal) != sc.SIN_SENAL:
            return None
    except Exception:
        # sin rechazo propio: verificar_inicio (RS-06) vuelve a exigir lectura
        logger.exception("/cycle/start: no se pudo evaluar el sensor Principal")
        return None
    from autoclave import i18n
    return PRINCIPAL_SIN_LECTURA, i18n.t("ciclo.principal_sin_lectura")


def _setup_de_actualizacion_abierto() -> bool:
    try:
        from autoclave.core.runtime import actualizacion as act
        from autoclave.utils.paths import app_root
        # marca del tope de la actualización o un instalador abierto a mano
        if act.setup_pendiente(app_root() / "data") or act.setup_en_ejecucion():
            return True
        # ASI (8-dic): paquete en preparación o cuenta regresiva de reinicio
        from autoclave.backend.rutas.actualizacion import asi_activa
        return asi_activa()
    except Exception:
        logger.exception("/cycle/start: no se pudo comprobar la actualización pendiente")
        return True


def _validar_inicio(estado) -> tuple | None:
    """(código, motivo) si el programa seleccionado no puede iniciarse; código
    None = rechazo sin código (no listo). Llamar bajo bloqueo_maquina()."""
    # P-2 (tanda 6): sin lectura válida del Principal del programa no se
    # inicia; el motivo se da antes que "no está listo" (con el estado seguro
    # de la pérdida del Principal en curso, el equipo nunca queda listo)
    principal_sin_lectura = _rechazo_principal_sin_lectura(estado)
    if principal_sin_lectura is not None:
        return principal_sin_lectura
    # S1 (tanda 8, D8-1.3): transductor de presión (cámara, o chaqueta si
    # io_enabled la declara) sin lectura: "llame a servicio", también antes
    # que "no está listo". Falla cerrada: un error al evaluar no inicia.
    try:
        from autoclave.core.runtime import presion_sin_lectura
        presion = presion_sin_lectura.rechazo_inicio(estado)
    except Exception:
        logger.exception("/cycle/start: no se pudo evaluar la presión sin lectura")
        presion = ("PRESION_NO_VERIFICABLE", _i18n_t("ciclo.presion_no_verificable"))
    if presion is not None:
        return presion
    if not estado.get_flag("LISTO_PARA_CICLO"):
        return None, "El sistema no está listo para iniciar un ciclo"

    # RB-04.4 (T10): un programa dañado no se inicia
    seleccionado = getattr(context.control_loop, "cycle", None)
    danado = getattr(seleccionado, "danado", None)
    if isinstance(danado, list) and danado:
        return "PROGRAMA_NO_EDITABLE", f"Programa dañado (fuera del catálogo): {danado[0]}"

    # T11: un programa de carga líquida solo en equipos con capacidad de líquidos
    if seleccionado is not None and _carga_liquida(seleccionado):
        cap = getattr(context, "cap", None)
        if cap is not None and getattr(cap, "has_liquids", None) is False:
            return "carga_liquida_no_disponible", "Este equipo no admite programas de carga líquida"

    # 2-dic (segundo seguro, aprobado por Cristian Cubides): solo se inicia un
    # programa que el operador podría elegir en Preciclo (es_seleccionable:
    # de usuario, con número, habilitado; líquidos solo con capacidad). Antes
    # una copia de fábrica preseleccionada al arrancar se podía iniciar.
    # Falla cerrada: sin programa seleccionado tampoco se inicia.
    if seleccionado is None or not es_seleccionable(seleccionado, getattr(context, "cap", None)):
        logger.warning("/cycle/start rechazado: programa no seleccionable (id %s, origen %s, "
                       "número %s, habilitado %s)", getattr(seleccionado, "id", None),
                       getattr(seleccionado, "source", None), getattr(seleccionado, "number", None),
                       getattr(seleccionado, "habilitado", None))
        return ("programa_no_seleccionable",
                _i18n_t("ciclo.err_programa_no_seleccionable"))

    # RS-06 (tanda §1.1): asignación de sensores válida y todos los sensores
    # en uso del programa seleccionado con lectura
    return sc.verificar_inicio(seleccionado, getattr(context, "profile", None), estado)


@router.post("/cycle/abort")
def abort_cycle(authorization: str | None = Header(None)):
    """
    Solicita el aborto del ciclo en curso.
    Activa la flag CICLO_CANCELADO; el CicloState ejecutará el
    protocolo de fallo en el siguiente tick del control loop.
    FC-12 (tanda 21): como /cycle/start (O1, tanda 3), acepta un token de
    sesión opcional en la cabecera `Authorization: Bearer <token>`. Si es
    válido, su usuario queda como `cancelado_por` (estado, bitácora y
    ticket). No es requisito: sin token o con uno vencido la cancelación
    funciona igual (plan §10) y queda sin usuario identificado.
    """
    sesion = tokens.obtener(_token_de(authorization))
    # P-7 (tanda 6): 409 con motivo cuando no tendría efecto (resultado ya
    # pendiente o paro); el indicador no queda puesto
    entidad = "/cycle/abort"
    with guard_estado(frozenset(), entidad) as actual:
        estado = context.estado
        if actual != GlobalState.CICLO:
            raise _Rechazo(409, "estado_no_permitido", "No hay un ciclo en curso")
        fase = getattr(estado, "fase_ciclo", "")
        pendiente = isinstance(fase, str) and progreso_ciclo.resultado(fase) is not None
        en_espera_datos = False
        if estado.get_flag("PARO_EMERGENCIA") is True:
            # R1-P5 (tanda 7): sin datos de las entradas pero dentro de la
            # tolerancia por DI vencida, la cancelación se acepta y queda en
            # espera; con el paro real (o fuera de la tolerancia), 409.
            # D8-2.13 (tanda 8): igual con el módulo E/S totalmente desconectado
            # antes de COM-02 (tolerancia de desconexión del ControlLoop)
            en_espera_datos = (not pendiente and estado.get_flag("PARO_REAL") is not True
                               and (_ciclo_en_tolerancia_di()
                                    or _desconexion_en_tolerancia()))
            if not en_espera_datos:
                raise _Rechazo(409, "paro_emergencia",
                               _motivo_paro("Paro de emergencia activado: el ciclo ya se detuvo"))
        if pendiente:
            raise _Rechazo(409, "resultado_pendiente",
                           "El ciclo ya terminó: confirme el resultado")
        # Idempotencia (revisión T21): comprobación y marcado atómicos bajo
        # _sm_lock. Si la cancelación ya está pedida y el tick aún no la
        # consumió, esta llamada no vuelve a auditar ni pisa `cancelado_por`.
        ya_pedida = estado.get_flag("CICLO_CANCELADO") is True
        if not ya_pedida:
            # FC-12: antes de la bandera, así CicloState y CycleLogger ya lo ven
            estado.cancelado_por = sesion.usuario if sesion is not None else None
            estado.set_flag("CICLO_CANCELADO", True)
        detalle = {"fase": fase if isinstance(fase, str) else ""}
        operador = getattr(estado, "operador_inicio", "") or ""
        detalle["operador_ciclo"] = operador if isinstance(operador, str) else ""
        if sesion is None:
            detalle["sin_sesion"] = True
        if en_espera_datos:
            detalle["en_espera_datos"] = True
    if not ya_pedida:
        ciclo_id = None
        try:
            ciclo_id = _ciclo_de_pantalla()
            fila = context.db.get_ciclo(ciclo_id) if isinstance(ciclo_id, int) else None
            if fila is not None:
                detalle["ciclo_db_id"] = ciclo_id
                detalle["numero_ciclo"] = fila["numero_ciclo"]
        except Exception as e:
            logger.debug("/cycle/abort: sin número de ciclo para la bitácora")
            # Sin base de datos (u otro fallo de lectura) la cancelación sigue
            # su curso, pero no queda fila ni número de ciclo: dejarlo claro
            logger.warning("/cycle/abort: cancelación aceptada, pero la bitácora queda sin "
                           "número de ciclo o sin fila (ciclo_id=%s): %s",
                           ciclo_id if ciclo_id is not None else "desconocido",
                           type(e).__name__)
        # FC-12 (tanda 21): fila de la cancelación, con el usuario si lo hay
        _auditar("ciclo_cancelado", sesion, entidad=entidad,
                 valor_nuevo=detalle.get("numero_ciclo"), detalle=detalle)
    else:
        logger.info("/cycle/abort: cancelación ya pedida; segunda llamada sin efecto "
                    "(usuario=%s)", sesion.usuario if sesion is not None else "-")
    if en_espera_datos:
        logger.warning("/cycle/abort: cancelación aceptada sin datos del módulo E/S "
                       "(tolerancia por DI vencida o desconexión antes de COM-02)")
        return {"ok": True, "action": "CICLO_CANCELADO", "pendiente": True,
                "codigo": "cancelacion_en_espera_datos",
                "mensaje": _i18n_t("ciclo.cancelacion_en_espera_datos")}
    return {"ok": True, "action": "CICLO_CANCELADO"}


def _rechazo_salidas_pendientes() -> tuple | None:
    """TMG-04 de la revisión S2b: (código, motivo) para /cycle/start con el
    modo prueba activo o con el ALL_OFF de su salida sin confirmar."""
    if getattr(context.control_loop, "test_mode_active", False) is True:
        return "modo_prueba_activo", "No permitido con el modo prueba activo"
    if _salidas_sin_confirmar_pendiente():
        return "salidas_sin_confirmar", _i18n_t("ciclo.salidas_sin_confirmar_pendiente")
    return None


def _ciclo_en_tolerancia_di() -> bool:
    """R1-P5: el ciclo está en la tolerancia por DI vencida. Llamar bajo
    _sm_lock. Ante cualquier duda, False (se rechaza como antes)."""
    try:
        return context.control_loop.state_machine.ciclo.tolerancia_di_activa is True
    except Exception:
        return False


def _desconexion_en_tolerancia() -> bool:
    """D8-2.13: el módulo E/S está desconectado y no venció la tolerancia de
    COM-02. Llamar bajo _sm_lock. Ante cualquier duda, False."""
    try:
        return context.control_loop.desconexion_en_tolerancia is True
    except Exception:
        return False


_MOTIVO_PARO = "Paro de emergencia activado: suéltelo antes de reconocer"


@router.post("/fault/reset")
def reset_fault():
    """Reconoce el estado de falla y solicita retornar a PREPARACION. Sin
    identificación (decisión 16). Con el paro de emergencia activo, 409 y no
    se guarda RESET_FALLA: tras soltarlo hay que reconocer de nuevo (§5.9)."""
    entidad = "/fault/reset"
    with guard_estado(frozenset(), entidad) as estado:
        if context.estado.get_flag("PARO_EMERGENCIA"):
            raise _Rechazo(409, "paro_emergencia", _motivo_paro(_MOTIVO_PARO))
        # con el modo prueba la máquina está pausada: el reconocimiento se
        # aplicaría al salir, sin uno posterior a las pruebas (TMG-07)
        if context.control_loop.test_mode_active is True:
            raise _Rechazo(409, "modo_prueba_activo", "No permitido con el modo prueba activo")
        # SAF-01 de la revisión S2b (D8-2.11): igual mientras se reintenta el
        # ALL_OFF de la salida del modo prueba (la máquina sigue pausada)
        if _salidas_sin_confirmar_pendiente():
            raise _Rechazo(409, "salidas_sin_confirmar",
                           _i18n_t("ciclo.salidas_sin_confirmar_pendiente"))
        if estado != GlobalState.FALLA:
            raise _Rechazo(409, "estado_no_permitido", "El sistema no está en estado de falla",
                           extra={"estado": getattr(estado, "name", str(estado))})
        context.estado.set_flag("RESET_FALLA", True)
    # Fin de ciclo §15.2: reconocer la falla tras soltar el paro es también
    # "Confirmar y llevar a estado seguro" (fusionados, cualquier operador)
    context.control_loop.confirmar_estado_seguro()
    _auditar("falla_reconocida", entidad=entidad)
    return {"ok": True, "action": "RESET_FALLA"}


@router.post("/safe-state/confirm")
def confirm_safe_state():
    """"Confirmar y llevar a estado seguro" (fin de ciclo §15.2): tras soltar
    el paro, el protocolo de estado seguro no avanza hasta esta confirmación.
    Cualquier operador, sin rol. 409 con el paro activo o si no hace falta."""
    entidad = "/safe-state/confirm"
    if context.estado.get_flag("PARO_EMERGENCIA"):
        _rechazar(409, "paro_emergencia",
                  _motivo_paro("Paro de emergencia activado: suéltelo antes de confirmar"),
                  entidad)
    if context.control_loop.confirmar_estado_seguro() is not True:
        _rechazar(409, "sin_confirmacion_pendiente",
                  "No hay un estado seguro pendiente de confirmación", entidad)
    return {"ok": True}


@router.post("/outputs/reset")
def reset_outputs():
    """
    Apaga todas las salidas digitales y detiene el control loop.
    Llamar antes de cerrar la aplicación o ante cualquier apagado seguro.
    409 en CICLO: para detener un ciclo existe /cycle/abort.
    """
    # Solo la comprobación va dentro de _sm_lock: stop() espera al hilo del
    # loop, que puede estar esperando ese mismo lock. Si un ciclo arrancara
    # justo después, stop() lo deja con todo apagado (estado seguro).
    with guard_estado(DISTINTO_DE_CICLO, "/outputs/reset"):
        pass
    try:
        context.control_loop.stop()   # evita que el loop re-active salidas durante el reset
        context.setdo.reset_all_outputs()
        logger.info("outputs/reset: todas las salidas apagadas")
        return {"ok": True}
    except Exception as e:
        logger.error("outputs/reset error: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


# ── Tanda 31 (ENT-03/04/05/12): entrega de la cámara ───────────────────────

_MOTIVO_SIN_ENTREGA = "La cámara aún no está en condiciones seguras"
_MOTIVO_ESPERA = "Esperando condiciones de apertura: {s} s"


def _entrega_actual() -> dict:
    """estado.entrega_camara, normalizado y fallando cerrado: sin dato o con
    un valor que no se entiende, no entregada (ENT-03)."""
    e = getattr(context.estado, "entrega_camara", None)
    if not isinstance(e, dict):
        return {"entregada": False, "motivos": [], "espera_restante_s": None, "forzable": True}
    espera = e.get("espera_restante_s")
    if isinstance(espera, bool) or not isinstance(espera, int):
        espera = None
    motivos = e.get("motivos")
    return {"entregada": e.get("entregada") is True,
            "motivos": list(motivos) if isinstance(motivos, (list, tuple)) else [],
            "espera_restante_s": espera,
            "forzable": e.get("forzable") is True}


def _entrega_publicada(e: dict) -> dict:
    """ENT-12: {entregada, motivos (texto), espera_restante_s, forzable} y, para
    presentarlos en el idioma y las unidades vigentes, `motivos_detalle`
    (código, valores y textos es/en de cada motivo, como NO ABRIR)."""
    return {"entregada": e["entregada"],
            "motivos": [str(m) for m in e["motivos"]],
            "motivos_detalle": [_campos_motivo(m) for m in e["motivos"]],
            "espera_restante_s": e["espera_restante_s"],
            "forzable": e["forzable"]}


def _motivo_vigente(e: dict) -> str:
    """Texto del motivo por el que la cámara no está entregada (para el 409, la
    bitácora y el pie del ticket)."""
    if e["motivos"]:
        return "; ".join(str(m) for m in e["motivos"])
    if e["espera_restante_s"] is not None:
        return _MOTIVO_ESPERA.format(s=e["espera_restante_s"])
    return _MOTIVO_SIN_ENTREGA


def _ack_confirma_paro() -> bool:
    """P-6 / ENT-05: paro soltado con el resultado pendiente (CicloState)."""
    try:
        return getattr(context.control_loop.state_machine.ciclo,
                       "ack_confirma_estado_seguro", False) is True
    except Exception:
        return False


class _AckBody(BaseModel):
    # ENT-04: confirmación forzada (solo ingeniero, con su contraseña)
    forzar: bool = False
    clave: str | None = None


@router.post("/cycle/acknowledge")
def acknowledge_cycle(request: Request, body: _AckBody | None = Body(None),
                      authorization: str | None = Header(None)):
    """
    El operador confirmó que vio el resultado del ciclo.
    Activa CICLO_CONFIRMADO para que CicloState libere la transición.
    Solo tiene efecto mientras el estado sea CICLO (esperando confirmación).

    Tanda 31: solo con la cámara entregada (ENT-01/02); si no, 409
    `camara_no_entregada` con el motivo vigente (ENT-03, falla cerrada: sin
    dato, no entregada). Excepciones: el paro soltado con el resultado
    pendiente (ENT-05, `estado.confirmado_tras_paro`) y la confirmación
    forzada `{forzar: true, clave}` de un ingeniero reautenticado (ENT-04:
    401/403 de la sesión, 403 `reautenticacion_*`; bitácora
    `ciclo_confirmado_sin_entrega` y `estado.confirmacion_forzada`). Sin
    cuerpo, como antes salvo la compuerta.
    """
    entidad = "/cycle/acknowledge"
    forzar = body is not None and body.forzar is True
    sesion = None
    if forzar:
        # fuera del lock: la verificación de la contraseña es lenta
        sesion = requiere_rol(ROL_INGENIERO)(request, authorization)
        reautenticar(body.clave or "", sesion, entidad, origen="confirmacion_forzada")
    rechazo = None
    forzada = None
    with guard_estado(frozenset(), entidad) as actual:
        if actual != GlobalState.CICLO:
            raise _Rechazo(409, "estado_no_permitido", "No hay un ciclo esperando confirmación",
                           extra={"estado": getattr(actual, "name", str(actual))})
        # §5.9: con el paro activo no se confirma ni se guarda RESET_FALLA
        if context.estado.get_flag("PARO_EMERGENCIA"):
            raise _Rechazo(409, "paro_emergencia", _motivo_paro(_MOTIVO_PARO))
        # solo con el ciclo ya terminado: una confirmación a mitad de ciclo
        # quedaba guardada y la máquina salía al terminar sin que el operador
        # viera el resultado (TMG-03/SAF-07)
        fase = getattr(context.estado, "fase_ciclo", "")
        if progreso_ciclo.resultado(fase) is None:
            raise _Rechazo(409, "sin_resultado", "No hay un ciclo esperando confirmación")
        # FC-08 (tanda 21): se retiró el 409 no_conforme_sin_reconocer (P4)

        # ENT-03/04/05 (tanda 31): compuerta de la entrega de la cámara
        entrega = _entrega_actual()
        tras_paro = False
        if not entrega["entregada"]:
            if _ack_confirma_paro():
                tras_paro = True
            elif sesion is not None:
                forzada = {"usuario": sesion.usuario, "motivo": _motivo_vigente(entrega)}
            else:
                rechazo = entrega
        if rechazo is None:
            context.estado.set_flag("CICLO_CONFIRMADO", True)
            if tras_paro:
                context.estado.confirmado_tras_paro = True
            if forzada is not None:
                context.estado.confirmacion_forzada = dict(forzada)

        # El operador ya vio el resultado en la pantalla del ciclo: si terminó
        # en cualquier FALLO (FALLO_*, EMERGENCIA, SENSOR_AUSENTE, ...), se
        # pre-arma RESET_FALLA para no exigir un segundo reconocimiento
        # (§5.9; antes solo FALLO_* y EMERGENCIA, y SENSOR_AUSENTE dejaba la
        # máquina en FALLA sin salida desde QML, OPC-22).
        reconoce_falla = rechazo is None and progreso_ciclo.resultado(fase) == "fallo"
        if reconoce_falla:
            context.estado.set_flag("RESET_FALLA", True)
    if rechazo is not None:
        # fuera del lock: los textos leen la configuración de unidades
        primero = rechazo["motivos"][0] if rechazo["motivos"] else None
        _rechazar(409, "camara_no_entregada", _motivo_vigente(rechazo), entidad,
                  extra={**_campos_motivo(primero),
                         "entrega": _entrega_publicada(rechazo)})
    if forzada is not None:
        _auditar("ciclo_confirmado_sin_entrega", sesion, entidad=entidad,
                 valor_nuevo=forzada["motivo"],
                 detalle={"fase": fase, "motivo": forzada["motivo"],
                          "ciclo": _ciclo_de_pantalla()})
    if reconoce_falla:
        _auditar("falla_reconocida", entidad=entidad, detalle={"fase": fase})
    return {"ok": True, "action": "CICLO_CONFIRMADO"}


# ── P4 (tanda 16, D-14.4) retirado en la tanda 21 (FC-08): ya no existen
# POST /cycle/acknowledge-no-conforme ni el 409 no_conforme_sin_reconocer.
# El evento de bitácora ciclo_no_conforme_reconocido se conserva solo para
# leer las filas históricas.
