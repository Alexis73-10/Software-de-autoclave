# autoclave/backend/server_reasignacion.py
#
# R8 (tanda 8, D8-5.12; planeacion_opciones.md v4 R-03 y OPC-03): API de
# Opciones avanzadas = reasignación de entradas y salidas.
#
#   GET  /io/assignment          tabla: función, puerto actual, de fábrica,
#                                tipo, crítica; puertos ofrecidos y ocupados;
#                                verificación tras el último reinicio
#   POST /io/assignment          aplicar cambios {cambios, clave, confirmar, nombres}
#   POST /io/assignment/factory  restaurar la asignación de fábrica {clave, confirmar}
#   POST /io/assignment/verify   el ingeniero da por verificada una función
#                                reasignada {funcion, clave, nombre}
#
# Reglas (el backend es la autoridad, la UI solo las refleja):
#   - solo el INGENIERO (403 a técnico y admin);
#   - solo fuera de CICLO (PREPARACION, PREPARADO o FALLA), sin modo prueba y
#     sin apagado en curso (409, en ese orden: ciclo, estado, modo_prueba,
#     apagando). Tanda 24 (RSB-01/02, decisión de Cristian Cubides del 29-oct, riesgo
#     aceptado HAZ-IO-05): NINGUNA otra condición bloquea. Se permite con
#     sensores sin lectura, el Principal dañado, la cámara no segura, el paro
#     de emergencia activo, la confirmación «Confirmar y llevar a estado
#     seguro» pendiente y el estado seguro actuando, también sobre una carga
#     líquida o sellada (se retiraron SAF-01, SAF-03 y H1 de ESS-07). GET
#     publica `aviso_camara` (RSB-03, no bloqueante: cámara no confirmada
#     segura o paro activo; la pantalla pide verificar en el manómetro). El
#     reinicio del backend que sigue a la reasignación apaga todas las salidas
#     y el proceso nuevo corre el estado seguro de arranque (S9); con el paro
#     activo, el protocolo no mueve válvulas;
#   - conflictos (dos funciones en el mismo puerto) y puertos inexistentes en
#     el módulo E/S se rechazan aquí (422), no solo en la UI;
#   - doble confirmación: `confirmar` (alerta de criticidad, 428) y, para el
#     interlock de puerta, el paro de emergencia y los finales de carrera,
#     el nombre de la función escrito (428 / 422);
#   - reautenticación con la contraseña del usuario de la sesión (403; los
#     fallos suman al bloqueo del login, como en el cambio de contraseña);
#   - se guarda en la carpeta de datos (data/asignacion_io.json), se registra
#     cada cambio en audit_log (función, puerto anterior, nuevo, usuario) y se
#     reinicia el backend: la asignación nunca se aplica en caliente;
#   - tras el reinicio, cada función reasignada queda "sin verificar" (alarma
#     SEN-09 y ningún ciclo puede iniciar) hasta que el ingeniero la verifica
#     con evidencia (revisión R8, SAF-01/SAF-02): una entrada digital, con un
#     cambio de estado observado en su puerto nuevo; una salida, accionada en
#     modo prueba después de reasignar; una analógica, con lectura válida en
#     su puerto nuevo (tanda 24, RSB-07: ya no hace falta calibrarla de nuevo;
#     la pantalla muestra la lectura y la auditoría la guarda). Un puerto
#     analógico sin calibración (tampoco la nominal) se rechaza (SEN-01).
#
# Lo carga rutas/_comun.py mientras se importa server.py (ORG-12, tanda 15) y
# sus rutas se registran al final de server.py con registrar(app). El nombre
# empieza por "server" para que tests/helpers/backend_doble.py lo recargue
# junto con server.py. Solo lee srv.<nombre> al atender peticiones y dentro
# de registrar(): no debe leer srv a nivel de módulo (server.py aún no está
# completo cuando se importa).

import json
import logging
import threading
import unicodedata

from fastapi import Depends
from pydantic import BaseModel, StrictBool, StrictInt

import sys

from autoclave.backend import reinicio
from autoclave.core.runtime import asignacion_io as aio
from autoclave.core.runtime import io_names
from autoclave.state_machine.machine.enum_global import GlobalState
from autoclave.auth.roles import ROL_INGENIERO

logger = logging.getLogger(__name__)

# El server.py que está importando este módulo (a medio cargar: ver arriba).
# Por sys.modules y no con `from autoclave.backend import server`: tras recargar
# server.py (pruebas), el atributo del paquete seguiría apuntando al anterior.
srv = sys.modules["autoclave.backend.server"]

ENTIDAD = "/io/assignment"
ENTIDAD_FABRICA = "/io/assignment/factory"
_ESTADOS_PERMITIDOS = frozenset(
    {GlobalState.PREPARACION, GlobalState.PREPARADO, GlobalState.FALLA}
)
ENTIDAD_VERIFICAR = "/io/assignment/verify"

# TMG-01 (revisión R8): una sola escritura del archivo a la vez (dos ingenieros,
# doble envío, restauración de respaldo); no es _sm_lock (no detiene el tick)
_lock_escritura = threading.Lock()


class _AplicarBody(BaseModel):
    # SPU-01: null = «Sin puerto» (solo funciones que el equipo no usa)
    cambios: dict[str, StrictInt | None] = {}
    clave: str = ""
    confirmar: StrictBool = False
    nombres: dict[str, str] = {}


class _FabricaBody(BaseModel):
    clave: str = ""
    confirmar: StrictBool = False


class _VerificarBody(BaseModel):
    funcion: str
    clave: str = ""
    nombre: str = ""


# ── utilidades ─────────────────────────────────────────────────────────────

def clave_nombre(funcion: str, tipo: str) -> str:
    """Clave del catálogo con el nombre visible de la función."""
    from autoclave import i18n
    funcion = aio.base(funcion)
    clave = f"io.{tipo.lower()}.{funcion}"
    return clave if i18n.existe(clave, "es") else f"reasignacion.funcion_{funcion}"


def _normalizar(texto: str) -> str:
    sin_tildes = "".join(c for c in unicodedata.normalize("NFKD", str(texto or ""))
                         if not unicodedata.combining(c))
    return " ".join(sin_tildes.casefold().split())


def nombre_coincide(funcion: str, tipo: str, escrito: str) -> bool:
    """El nombre escrito coincide con el visible (español o inglés), sin
    distinguir mayúsculas, tildes ni espacios repetidos."""
    from autoclave import i18n
    clave = clave_nombre(funcion, tipo)
    validos = {_normalizar(i18n.t(clave, idioma)) for idioma in ("es", "en")}
    validos.discard("")
    return bool(escrito) and _normalizar(escrito) in validos


def _ctx():
    return srv.context


def _archivo():
    arch = getattr(_ctx(), "archivo_asignacion", None)
    return arch if isinstance(arch, aio.ArchivoAsignacion) else aio.ArchivoAsignacion()


def _fabrica() -> dict:
    """La base de la asignación: la asignación por defecto del equipo si
    existe (CMP-12; leída del archivo, no del contexto, para que los cambios
    se calculen siempre respecto de la misma base que usa el arranque, SAF-03
    de la revisión de la composición), si no la de fábrica del contexto. Con
    el archivo por defecto dañado, la del contexto (las escrituras se
    rechazan antes: _rechazar_si_configuracion_bloqueada)."""
    try:
        defecto = _archivo_defecto().leer()
        if defecto is not None:
            return defecto
    except aio.ErrorAsignacion:
        pass
    f = getattr(_ctx(), "asignacion_fabrica", None)
    return f if isinstance(f, dict) else aio.fabrica()


def _archivo_defecto():
    from autoclave.core.runtime import compactacion_io as cio
    arch = getattr(_ctx(), "archivo_defecto_equipo", None)
    return arch if isinstance(arch, cio.ArchivoDefectoEquipo) else cio.ArchivoDefectoEquipo(
        _archivo().ruta.with_name(cio.NOMBRE_ARCHIVO))


def configuracion_bloqueada() -> str:
    """SAF-03: "" o el motivo por el que la asignación NO se puede escribir:
    composición de módulos dañada o no admitida, o asignación por defecto del
    equipo dañada (en esos estados los cambios se calcularían contra otra
    base o con otra capacidad). Ante un error, "configuracion"."""
    from autoclave.core.runtime import composicion_modulos as cm
    try:
        try:
            comp = _archivo_composicion().leer()
            if not cm.admitida(comp):
                return "composicion_invalida"
        except cm.ErrorComposicion:
            return "composicion_invalida"
        try:
            defecto = _archivo_defecto().leer()
        except aio.ErrorAsignacion:
            return "defecto_invalido"
        if defecto is None and comp.get("compactada"):
            return "defecto_invalido"
        return ""
    except Exception:
        logger.exception("Reasignación: no se pudo comprobar la configuración de E/S")
        return "configuracion"


def _rechazar_si_configuracion_bloqueada() -> None:
    motivo = configuracion_bloqueada()
    if motivo:
        raise srv.RechazoApi(409, "configuracion_bloqueada",
                             "Composición o asignación por defecto del equipo inválida",
                             extra={"motivo": motivo})


def _guardada() -> tuple[dict, str]:
    """(asignación guardada en data/, código de error o ""). Un archivo dañado
    se trata como la de fábrica a efectos de editar: solo se puede reescribir."""
    try:
        asignacion, _ = aio.vigente(_fabrica(), _archivo())
        return asignacion, ""
    except aio.ErrorAsignacion as e:
        return _fabrica(), (e.errores[0].get("codigo") if e.errores else "archivo_invalido")


def _verificacion() -> dict:
    """Estado de la verificación de cada función reasignada en el último
    arranque: pendiente / trama_presente / sin_respuesta / verificada, con
    lo que falta para verificarla ("falta")."""
    v = getattr(_ctx(), "verificacion_asignacion", None)
    v = v if isinstance(v, dict) else {"estado": "sin_cambios", "funciones": {}}
    funciones = dict(v.get("funciones") or {})
    pendientes = [f for f in (getattr(_ctx(), "asignacion_pendiente", None) or []) if isinstance(f, str)]
    detalle = {}
    for f in sorted(set(funciones) | set(pendientes)):
        estado = funciones.get(f, "pendiente")
        if f in pendientes and estado == "verificada":
            estado = "pendiente"
        falta = ""
        if f in pendientes:
            try:
                falta = _evidencia_que_falta(f, aio.funciones().get(f, ""))
            except Exception:
                logger.exception("Evidencia de la verificación de %s", f)
                falta = "error"
        detalle[f] = {"estado": estado, "falta": falta}
        # Tanda 24 (RSB-07): la lectura actual de una analógica pendiente, para
        # que el ingeniero compruebe en Verificar que es la esperada
        if f in pendientes and aio.funciones().get(f) == "AI":
            detalle[f]["lectura"] = lectura_actual(f)
    return {"estado": v.get("estado", "sin_cambios"), "funciones": detalle}


def _listadas() -> list[tuple[str, str, str, bool]]:
    """(clave, tipo, nombre, habilitada) de TODAS las funciones con puerto
    (SEN-06 de la revisión R8: una función que este equipo no usa también
    ocupa su puerto y se puede mover). Primero las habilitadas en el equipo
    (io_enabled), en su orden; sin io_enabled, todas como habilitadas. Un
    nombre que está en dos tipos (agua_bomba) da dos filas."""
    todas = aio.funciones()
    # SPU-01 (10-dic): habilitada = la usa el perfil del equipo (io_enabled
    # filtrado por el perfil, como la composición); antes el YAML completo
    io = _io_habilitadas()
    claves = [aio.clave(t, aio.canonico(n)) for t in aio.TIPOS for n in io.get(t, [])]
    habilitadas = [c for c in dict.fromkeys(claves) if c in todas]
    if not habilitadas:
        return [(c, todas[c], aio.base(c), True) for c in todas]
    resto = [c for c in todas if c not in habilitadas]
    return ([(c, todas[c], aio.base(c), True) for c in habilitadas]
            + [(c, todas[c], aio.base(c), False) for c in resto])


def _motivo_bloqueo() -> tuple[str, str]:
    """("", "") si se puede reasignar ahora; si no, (código, texto). Llamar
    con _sm_lock tomado para una decisión firme (lo hace _comprobar_estado).
    Tanda 24 (RSB-01/02): solo estas cuatro condiciones, en este orden; los
    sensores, el paro y el estado seguro ya no bloquean (HAZ-IO-05)."""
    loop = _ctx().control_loop
    estado = _ctx().estado.get_machine_state()
    if estado == GlobalState.CICLO:
        return "ciclo", "No permitido con un ciclo en curso"
    if estado not in _ESTADOS_PERMITIDOS:
        return "estado", "No disponible en el estado actual del equipo"
    if getattr(loop, "test_mode_active", False) is True:
        return "modo_prueba", "Salga primero del modo prueba de salidas"
    if getattr(loop, "apagando", False) is True:
        return "apagando", "El equipo se está apagando"
    return "", ""


def aviso_camara() -> bool:
    """Tanda 24 (RSB-03), aviso NO bloqueante: True si la cámara no está
    confirmada como segura (camara_segura.motivos no vacío, con los mismos
    argumentos que usaba SAF-01 de ESS-07) o el paro de emergencia está
    activo. Ante cualquier error, True (falla hacia mostrar el aviso)."""
    try:
        from autoclave.core.runtime import camara_segura
        ctx = _ctx()
        if ctx.estado.get_flag("PARO_EMERGENCIA") is not False:
            return True
        vigentes = getattr(ctx.control_loop, "presion_vigente", False) is True
        motivos = camara_segura.motivos(ctx.estado, ctx.config_manager, ctx.programas_para_seguridad(),
                                        getattr(ctx, "profile", None), datos_vigentes=vigentes,
                                        temp_max_ciclo=ctx.temp_max_tras_ciclo())
        return bool(list(motivos))
    except Exception:
        logger.exception("Reasignación: no se pudo evaluar la cámara segura para el aviso")
        return True


def _comprobar_estado(entidad: str, sesion, al_pasar=None) -> None:
    """Rechaza (409 estado_no_permitido, `motivo` ciclo/estado/modo_prueba/
    apagando) en CICLO o fuera de PREPARACION/PREPARADO/FALLA, en modo prueba
    o apagando. Con `al_pasar`, lo ejecuta bajo el mismo _sm_lock que validó
    (p. ej. detener el lazo antes del reinicio)."""
    with srv.guard_estado(frozenset(), entidad, sesion):
        codigo, texto = _motivo_bloqueo()
        if codigo:
            raise srv._Rechazo(409, "estado_no_permitido", texto, extra={"motivo": codigo})
        if al_pasar is not None:
            al_pasar()


def _reautenticar(clave: str, sesion, entidad: str) -> None:
    """Contraseña del usuario de la sesión. Tanda 31 (ENT-04): la lógica pasó a
    dependencias.reautenticar (la comparte la confirmación forzada del ciclo);
    mismos códigos (403 reautenticacion_requerida / reautenticacion_fallida,
    429 al bloquearse) y mismo origen en la bitácora."""
    from autoclave.backend.dependencias import reautenticar
    reautenticar(clave, sesion, entidad, origen="reasignacion_io")


def _orientar(errores: list[dict], cambios: dict) -> list[dict]:
    """En un conflicto, `funcion` es la que el usuario movió y `ocupado_por`
    la que ya estaba (validar() las ordena por nombre, no por quién cambió)."""
    salida = []
    for e in errores:
        if (e.get("codigo") == "conflicto" and e.get("funcion") not in cambios
                and e.get("ocupado_por") in cambios):
            e = {**e, "funcion": e["ocupado_por"], "ocupado_por": e["funcion"]}
        salida.append(e)
    return salida


def _largos_calibracion() -> dict:
    """Entradas de calibración por grupo analógico (el menor entre fábrica y
    usuario). Sin poder leerla, 0: ningún puerto analógico nuevo pasa."""
    try:
        cal = srv.load_config(srv.CALIBRATION_PATH).calibration
        return {"temperatura": min(len(cal.factory.temperature), len(cal.user.temperature)),
                "presion": min(len(cal.factory.pressure), len(cal.user.pressure))}
    except Exception:
        logger.exception("No se pudo leer la calibración para validar la asignación de E/S")
        return {"temperatura": 0, "presion": 0}


def _errores_calibracion(nueva: dict, base: dict) -> list[dict]:
    """SEN-01: puertos analógicos SIN calibración, solo de las funciones que
    cambian de puerto (las que siguen donde estaban ya funcionan así)."""
    cambian = aio.diferencias(base, nueva)
    return [e for e in aio.puertos_sin_calibracion(nueva, _largos_calibracion())
            if e["funcion"] in cambian]


def _pendientes_tras(nueva: dict) -> list[str]:
    """Funciones que quedarán sin verificar al arrancar con `nueva`: las que
    cambian respecto de lo que usa este proceso, más las que ya estaban sin
    verificar (SAF-03 de la revisión R8: lo restaurado de un respaldo y no
    aplicado aún no se pierde de la verificación)."""
    ya = [f for f in (getattr(_ctx(), "asignacion_pendiente", None) or []) if isinstance(f, str)]
    # SAF-05 de la revisión de la composición: también lo pendiente del
    # archivo (en un arranque bloqueado la lista del contexto queda vacía)
    try:
        ya += list(_archivo().leer().get("verificacion_pendiente") or [])
    except (OSError, aio.ErrorAsignacion):
        pass
    # SPU-01: una función sin puerto no tiene nada que verificar
    sin_puerto = {aio.clave(t, f) for t in aio.TIPOS
                  for f, p in (nueva.get(t) or {}).items() if p is aio.SIN_PUERTO}
    return sorted((set(aio.diferencias(aio.en_memoria(), nueva)) | set(ya)) - sin_puerto)


def _rechazo_validacion(errores: list[dict]):
    codigo = errores[0].get("codigo", "asignacion_invalida") if errores else "asignacion_invalida"
    limpios = [{k: v for k, v in e.items() if k in ("codigo", "funcion", "puerto", "tipo", "grupo", "ocupado_por")}
               for e in errores]
    raise srv.RechazoApi(422, codigo, "Asignación de E/S inválida", extra={"errores": limpios})


def movimientos_analogicos(anterior: dict, nueva: dict) -> dict:
    """P-5 (a): {clave de función analógica: (puerto anterior, puerto nuevo)}
    de las que cambian de puerto (la calibración las acompaña, CMP-16 recomienda
    calibrarlas)."""
    salida = {}
    for f, d in aio.diferencias(anterior, nueva).items():
        if d[0] == "AI" and isinstance(d[1], int) and isinstance(d[2], int):
            salida[f] = (d[1], d[2])
    return salida


def _movimientos_calibracion(movidos: dict) -> dict:
    """{"temperature"|"pressure": [(índice origen, índice destino)]}."""
    salida: dict = {}
    for f, (desde, hasta) in sorted(movidos.items()):
        tipo = "temperature" if aio.es_temperatura(aio.base(f)) else "pressure"
        salida.setdefault(tipo, []).append((desde - 1, hasta - 1))
    return salida


def _mover_calibracion(movidos: dict) -> bytes | None:
    """Mueve la calibración de usuario y de fábrica con cada función analógica
    reasignada (P-5 a). Devuelve el contenido previo del archivo (para
    deshacer) o None si no había nada que mover. Lanza si no se pudo."""
    if not movidos:
        return None
    from autoclave.config.calibration_writer import mover_entradas
    ruta = srv.CALIBRATION_PATH
    with open(ruta, "rb") as f:
        previo = f.read()
    mover_entradas(ruta, _movimientos_calibracion(movidos))
    return previo


def _deshacer_calibracion(previo: bytes | None) -> None:
    if previo is None:
        return
    try:
        from autoclave.utils.archivos import escribir_texto_atomico
        escribir_texto_atomico(srv.CALIBRATION_PATH, previo.decode("utf-8"))
    except Exception:
        # SAF-09: la calibración quedó movida y la asignación no: equipo bloqueado
        logger.critical("No se pudo deshacer el movimiento de la calibración", exc_info=True)
        try:
            from autoclave.state_machine.alarms.catalogo import CONFIGURACION_INVALIDA
            motivo = ("Calibración movida sin su reasignación de E/S: restaure el archivo de "
                      "calibración (.bak) antes de operar")
            _ctx().alarm_manager.activar(CONFIGURACION_INVALIDA, motivo=motivo)
            _ctx().control_loop.bloquear_por_configuracion(motivo)
        except Exception:
            logger.exception("No se pudo bloquear el equipo tras el deshacer fallido")


def _guardar_y_reiniciar(entidad: str, sesion, evento: str, nueva: dict, cambios: dict,
                         diferencias: dict) -> dict:
    """Escribe data/asignacion_io.json, vuelve a comprobar el estado bajo el
    lock (si ya no se puede, deshace la escritura), detiene el lazo en ese
    mismo bloque, audita y pide el reinicio."""
    arch = _archivo()
    if reinicio.solicitado():
        srv._rechazar(409, "reinicio_en_curso", "El control ya se está reiniciando", entidad, sesion)
    # TMG-05: en bytes (un archivo dañado con bytes no UTF-8 no impide
    # restaurar la de fábrica, que es justo la salida de ese bloqueo)
    try:
        previo = arch.ruta.read_bytes() if arch.ruta.exists() else None
    except OSError:
        srv._rechazar(503, "no_se_pudo_guardar", "No se pudo leer la asignación guardada", entidad, sesion)
    pendiente = _pendientes_tras(nueva)
    # RSB-03: el aviso de la cámara se evalúa antes de escribir y de detener
    # el lazo (con los datos de este proceso); queda en la fila reinicio_control
    # (revisión R, SAF-03: nada entre la escritura y el bloque que la deshace)
    aviso = aviso_camara()
    # P-5 (a) de la composición de módulos: la calibración viaja con la función
    # analógica, en la misma operación (se deshace junto con la asignación).
    # SAF-06 de la revisión: el origen es la asignación GUARDADA, que es la que
    # corresponde al archivo de calibración (la de la memoria puede ser la de
    # fábrica en un arranque bloqueado o la anterior a un reinicio pendiente);
    # con la guardada ilegible no se mueve nada y solo se recomienda calibrar.
    guardada, error = _guardada()
    movidos = movimientos_analogicos(guardada, nueva) if not error else {}
    recomendar = sorted(movidos) if not error else sorted(movimientos_analogicos(aio.en_memoria(),
                                                                                 nueva))
    disponible = reinicio.disponible()

    def detener_lazo():
        # TMG-01/SAF-01 de T7, como "Apagar equipo": ningún tick posterior
        # puede pasar a CICLO ni mover salidas
        if disponible:
            _ctx().control_loop.iniciar_apagado()
    # SAF-09: el lock de archivos se mantiene desde el movimiento hasta que el
    # lazo queda detenido (ninguna calibración se intercala). Orden de locks:
    # _lock_escritura -> _lock_archivos -> _sm_lock (el de programas.py).
    with srv._lock_archivos:
        try:
            cal_previa = _mover_calibracion(movidos)
        except Exception:
            logger.exception("No se pudo mover la calibración con las funciones reasignadas")
            srv._rechazar(503, "no_se_pudo_guardar", "No se pudo mover la calibración", entidad,
                          sesion)
        try:
            arch.guardar(cambios, sesion.usuario, pendiente)
        except OSError:
            _deshacer_calibracion(cal_previa)
            srv._rechazar(503, "no_se_pudo_guardar", "No se pudo guardar la asignación", entidad,
                          sesion)
        try:
            _comprobar_estado(entidad, sesion, al_pasar=detener_lazo)
        except BaseException:
            # TMG-07: ante cualquier error, no ante solo un rechazo
            try:
                if previo is None:
                    arch.ruta.unlink(missing_ok=True)
                else:
                    arch.guardar_bytes(previo)
            except OSError:
                logger.exception("No se pudo deshacer la escritura de la asignación de E/S")
            _deshacer_calibracion(cal_previa)
            raise
    for funcion, (tipo, anterior, nuevo) in sorted(diferencias.items()):
        nombre = aio.base(funcion)
        detalle = {"tipo": tipo, "critica": aio.es_critica(funcion),
                   "reforzada": aio.es_reforzada(funcion)}
        if funcion in movidos:
            detalle["calibracion_movida"] = True
        if nuevo is aio.SIN_PUERTO:
            detalle["sin_puerto"] = True     # SPU-01
        srv._auditar(evento, sesion, entidad=funcion,
                     valor_anterior=aio.etiqueta(tipo, anterior, nombre) if anterior else None,
                     valor_nuevo=(aio.etiqueta(tipo, nuevo, nombre) if nuevo is not aio.SIN_PUERTO
                                  else "sin puerto"), detalle=detalle)
    if recomendar:
        # CMP-16 (D10): la pantalla recomienda calibrar las analógicas movidas
        # (aviso no bloqueante, en el diálogo de confirmación y en la respuesta)
        srv._auditar("recomendacion_calibracion", sesion, entidad=entidad,
                     detalle={"funciones": recomendar, "motivo": evento,
                              "calibracion_movida": bool(movidos)})
    srv._auditar("reinicio_control", sesion, entidad=entidad,
                 detalle={"motivo": evento, "funciones": pendiente, "reinicio": disponible,
                          "aviso_camara": aviso})
    if disponible:
        disponible = reinicio.solicitar(f"{evento} por {sesion.usuario}")
    return {"ok": True, "reinicio": disponible,
            "cambios": [{"funcion": f, "tipo": d[0], "anterior": d[1], "nuevo": d[2]}
                        for f, d in sorted(diferencias.items())],
            "recomendar_calibracion": recomendar}


def _evidencias() -> dict:
    """{clave de función: puerto} probadas EN ESTE ARRANQUE (en memoria, no en
    la bitácora: SAF-01/TMG-11 de la re-revisión; una prueba hecha antes de
    que la asignación entrara en vigor no cuenta, y no depende del reloj)."""
    ctx = _ctx()
    ev = getattr(ctx, "asignacion_evidencia", None)
    if not isinstance(ev, dict):
        ev = {}
        try:
            ctx.asignacion_evidencia = ev
        except Exception:
            pass
    return ev


def _registrar_evidencia(clave: str, tipo: str) -> None:
    pendientes = getattr(_ctx(), "asignacion_pendiente", None) or []
    if clave not in pendientes:
        return
    puerto = (aio.en_memoria().get(tipo) or {}).get(aio.base(clave))
    if puerto:
        _evidencias()[clave] = puerto


def evidencia_do(nombre_estado: str) -> None:
    """Gancho de /io/test/output: la salida se encendió en modo prueba."""
    try:
        _registrar_evidencia(aio.clave("DO", aio.canonico(nombre_estado)), "DO")
    except Exception:
        logger.exception("Evidencia de la salida %s", nombre_estado)


# Tanda 24 (RSB-07): se retiraron los ganchos evidencia_ai, anular_evidencia_ai
# y anular_evidencias_ai (calibrar ya no es la evidencia de una analógica).


def puerto_de_registro(nombre: str, detalle) -> int | None:
    """Puerto (numeración vigente) de un registro de calibración. Desde la
    tanda 23 (AIN-05) el registro lleva `"formato": 2`; uno sin esa marca es
    de la numeración anterior: la presión iba en 9-16 y se le resta 8 (la
    temperatura no cambió). None si no trae puerto."""
    puerto = detalle.get("puerto") if isinstance(detalle, dict) else None
    if not isinstance(puerto, int) or isinstance(puerto, bool):
        return puerto
    if "formato" not in detalle:
        return puerto if aio.es_temperatura(nombre) else puerto - 8
    # SAF-04 de la revisión R: una marca de numeración desconocida no se interpreta
    return puerto if detalle.get("formato") == aio.FORMATO else None


def ultimo_es_del_puerto_vigente(grupo: str, sensor_estado: str, fila: dict) -> bool:
    """Para restaurar «último»: True si ese registro de calibración es del
    puerto que la función usa hoy. Un registro sin puerto (anterior a R8)
    solo vale si la función sigue en su puerto de fábrica."""
    try:
        nombre = aio.canonico(sensor_estado)
        actual = aio.en_memoria()["AI"].get(nombre)
        detalle = fila.get("detalle") if isinstance(fila, dict) else None
        puerto = puerto_de_registro(nombre, detalle)
        if puerto is not None:
            return puerto == actual
        return actual == _fabrica()["AI"].get(nombre)
    except Exception:
        logger.exception("Último registro de calibración de %s", sensor_estado)
        return False


def _datos_modulo() -> dict:
    """Lectura actual del módulo E/S (Units.get_all()); {} si no hay."""
    try:
        datos = _ctx().units.get_all() if getattr(_ctx(), "units", None) is not None else {}
    except Exception:
        datos = {}
    return datos if isinstance(datos, dict) else {}


def lectura_actual(funcion: str, datos: dict | None = None) -> float | None:
    """RSB-07: valor que lee una analógica en su puerto vigente (None sin
    lectura válida, fuera del rango que publica el control o si no es
    analógica). `datos`: una instantánea de Units.get_all() (si no, se lee).
    Para la pantalla, la evidencia y la auditoría."""
    try:
        from autoclave.core.runtime.status import RANGO_PLAUSIBLE_PRES_KPA, RANGO_PLAUSIBLE_TEMP_C
        valor = aio.lectura(funcion, aio.en_memoria(), _datos_modulo() if datos is None else datos)
        if valor is None:
            return None
        # Revisión R, SAF-02: la misma plausibilidad con la que el control
        # publica la lectura (P7 de la tanda 16); 0,0 °C es "sin señal"
        if aio.es_temperatura(aio.base(funcion)):
            bajo, alto = RANGO_PLAUSIBLE_TEMP_C
            return valor if bajo < valor <= alto else None
        bajo, alto = RANGO_PLAUSIBLE_PRES_KPA
        return valor if bajo <= valor <= alto else None
    except Exception:
        logger.exception("Lectura de %s para la verificación", funcion)
        return None


def _evidencia_que_falta(funcion: str, tipo: str, datos: dict | None = None) -> str:
    """"" si hay prueba de que la función responde en su puerto nuevo; si no,
    el código de lo que falta (SAF-01/SAF-02 de la revisión R8).
    Tanda 24 (RSB-07): una analógica se verifica con lectura válida en su
    puerto nuevo y calibración vigente en ese puerto (la nominal cuenta); ya
    no hace falta calibrarla de nuevo (no existe calibracion_requerida)."""
    nombre = aio.base(funcion)
    puerto = (aio.en_memoria().get(tipo) or {}).get(nombre)
    if tipo == "DI":
        cambios = getattr(_ctx(), "asignacion_di_cambio", None) or set()
        return "" if funcion in cambios else "sin_cambio_observado"
    if tipo == "DO":
        return "" if puerto and _evidencias().get(funcion) == puerto else "sin_prueba_de_salida"
    if not puerto:
        return "error"                  # revisión R, SAF-06: sin puerto en memoria
    memoria = aio.en_memoria()
    if any(e["funcion"] == funcion for e in
           aio.puertos_sin_calibracion(memoria, _largos_calibracion())):
        return "puerto_sin_calibracion"
    datos = _datos_modulo() if datos is None else datos
    if not aio.responde(funcion, memoria, datos) or lectura_actual(funcion, datos) is None:
        return "sin_lectura"
    return ""


# ── endpoints ──────────────────────────────────────────────────────────────

def registrar(app) -> None:
    requiere_ingeniero = srv.requiere_rol(ROL_INGENIERO)
    _registrar_composicion(app, requiere_ingeniero)

    @app.get("/io/assignment")
    def get_io_assignment(sesion=Depends(requiere_ingeniero)):
        memoria = aio.en_memoria()
        fabrica = _fabrica()
        guardada, error = _guardada()
        filas = []
        for clave, tipo, nombre, habilitada in _listadas():
            filas.append({
                "funcion": clave, "tipo": tipo, "i18n": clave_nombre(nombre, tipo),
                "habilitada": habilitada,
                "puerto_actual": memoria[tipo][nombre],
                "id_actual": aio.etiqueta(tipo, memoria[tipo][nombre], nombre),
                "puerto_guardado": guardada[tipo].get(nombre),
                # tanda 23 (AIN-01): etiqueta del guardado («RTD 01», «AI 09»)
                "id_guardado": (aio.etiqueta(tipo, guardada[tipo][nombre], nombre)
                                if guardada[tipo].get(nombre) else ""),
                "puerto_fabrica": fabrica[tipo].get(nombre),
                "id_fabrica": (aio.etiqueta(tipo, fabrica[tipo][nombre], nombre)
                               if fabrica[tipo].get(nombre) else ""),
                "critica": aio.es_critica(clave), "reforzada": aio.es_reforzada(clave),
                # SPU-01: la pantalla ofrece «Sin puerto» solo si es True
                "sin_puerto_permitido": aio.puede_quedar_sin_puerto(clave),
                "temperatura": tipo == "AI" and aio.es_temperatura(nombre),
                "grupo": aio.grupo(tipo, nombre),
            })
        # Tanda 23 (AIN-R1): ocupados POR GRUPO (DI, DO, AI_TEMP, AI_PRES):
        # RTD 01 y AI 01 son puertos distintos
        ocupados = {g: {} for g in aio.GRUPOS}
        for t in aio.TIPOS:
            for f, p in guardada[t].items():
                if p is aio.SIN_PUERTO:
                    continue                 # SPU-01: no ocupa ningún puerto
                ocupados[aio.grupo(t, f)][str(p)] = aio.clave(t, f)
        codigo, _texto = _motivo_bloqueo()
        # Tanda 19 (MOD-05): los puertos que ofrece el enlace de E/S activo
        puertos = aio.puertos()
        return {
            "filas": filas,
            "enlace": aio.enlace(),
            "puertos": {"DI": list(puertos["DI"]), "DO": list(puertos["DO"]),
                        "AI_TEMP": list(puertos["AI_TEMP"]), "AI_PRES": list(puertos["AI_PRES"])},
            "ocupados": ocupados,
            "cambios_guardados": aio.cambios_respecto_a(fabrica, guardada),
            "reinicio_pendiente": not error and guardada != memoria,
            "error_archivo": error,
            "bloqueo": getattr(_ctx(), "motivo_asignacion", "") or "",
            "verificacion": _verificacion(),
            "pendientes": [f for f in (getattr(_ctx(), "asignacion_pendiente", None) or [])
                           if isinstance(f, str)],
            "editable": codigo == "", "motivo": codigo,
            # Tanda 24 (RSB-03): aviso no bloqueante para los diálogos
            "aviso_camara": aviso_camara(),
            "reinicio_disponible": reinicio.disponible(),
        }

    @app.post("/io/assignment")
    def post_io_assignment(body: _AplicarBody, sesion=Depends(requiere_ingeniero)):
        _comprobar_estado(ENTIDAD, sesion)
        _rechazar_si_configuracion_bloqueada()
        if not body.cambios:
            raise srv.RechazoApi(422, "sin_cambios", "No hay cambios que aplicar")
        base, _error = _guardada()
        try:
            nueva = aio.combinar(base, body.cambios)
        except aio.ErrorAsignacion as e:
            _rechazo_validacion(e.errores)
        errores = _orientar(aio.validar(nueva) or _errores_calibracion(nueva, base), body.cambios)
        if errores:
            srv._auditar("reasignacion_io_rechazada", sesion, entidad=ENTIDAD,
                         detalle={"cambios": body.cambios, "errores": errores})
            _rechazo_validacion(errores)
        diferencias = aio.diferencias(base, nueva)
        if not diferencias:
            raise srv.RechazoApi(422, "sin_cambios", "No hay cambios que aplicar")
        criticas = sorted(f for f in diferencias if aio.es_critica(f))
        reforzadas = sorted(f for f in diferencias if aio.es_reforzada(f))
        if body.confirmar is not True:
            raise srv.RechazoApi(428, "confirmacion_requerida", "Confirme la reasignación",
                                 extra={"criticas": criticas, "reforzadas": reforzadas})
        sin_nombre = [f for f in reforzadas
                      if not nombre_coincide(f, diferencias[f][0], body.nombres.get(f, ""))]
        if sin_nombre:
            escritos = [f for f in sin_nombre if body.nombres.get(f)]
            raise srv.RechazoApi(422 if escritos else 428,
                                 "nombre_no_coincide" if escritos else "confirmacion_reforzada",
                                 "Escriba el nombre de la función para confirmar",
                                 extra={"funciones": sin_nombre})
        _reautenticar(body.clave, sesion, ENTIDAD)
        cambios = aio.cambios_respecto_a(_fabrica(), nueva)
        with _lock_escritura:
            return _guardar_y_reiniciar(ENTIDAD, sesion, "reasignacion_io", nueva, cambios, diferencias)

    @app.post("/io/assignment/factory")
    def post_io_assignment_factory(body: _FabricaBody, sesion=Depends(requiere_ingeniero)):
        _comprobar_estado(ENTIDAD_FABRICA, sesion)
        _rechazar_si_configuracion_bloqueada()
        base, error = _guardada()
        # SAF-04 (SPU-01): las no usadas en puertos que el módulo vigente no
        # tiene quedan sin puerto, como al confirmar la composición
        fabrica, _ = liberar_no_usadas(_fabrica(), _capacidad_vigente())
        diferencias = aio.diferencias(aio.en_memoria(), fabrica)
        if not diferencias and not error and not _archivo().existe():
            raise srv.RechazoApi(422, "sin_cambios", "Ya rige la asignación de fábrica")
        if body.confirmar is not True:
            raise srv.RechazoApi(428, "confirmacion_requerida", "Confirme la restauración",
                                 extra={"funciones": sorted(diferencias)})
        _reautenticar(body.clave, sesion, ENTIDAD_FABRICA)
        with _lock_escritura:
            return _guardar_y_reiniciar(ENTIDAD_FABRICA, sesion, "reasignacion_io_fabrica",
                                        fabrica, {}, diferencias)

    @app.post("/io/assignment/verify")
    def post_io_assignment_verify(body: _VerificarBody, sesion=Depends(requiere_ingeniero)):
        _comprobar_estado(ENTIDAD_VERIFICAR, sesion)
        funcion = body.funcion
        pendientes = list(getattr(_ctx(), "asignacion_pendiente", None) or [])
        if funcion not in pendientes:
            raise srv.RechazoApi(422, "no_pendiente", "Esa función no está pendiente de verificar")
        tipo = aio.funciones().get(funcion, "")
        if aio.es_reforzada(funcion) and not nombre_coincide(funcion, tipo, body.nombre):
            raise srv.RechazoApi(422 if body.nombre else 428,
                                 "nombre_no_coincide" if body.nombre else "confirmacion_reforzada",
                                 "Escriba el nombre de la función para confirmar",
                                 extra={"funciones": [funcion]})
        faltan = _evidencia_que_falta(funcion, tipo)
        if faltan:
            raise srv.RechazoApi(409, faltan, "Falta la prueba de la función en su puerto nuevo",
                                 extra={"funcion": funcion, "tipo": tipo})
        _reautenticar(body.clave, sesion, ENTIDAD_VERIFICAR)
        # TMG-01/SAF-01 (4.ª vuelta): la evidencia se vuelve a mirar con el
        # lock de archivos tomado (calibrar y restaurar la cambian bajo él),
        # así una restauración concurrente no deja pasar evidencia vieja
        with _lock_escritura, srv._lock_archivos:
            # revisión R, SAF-04: una sola lectura para la evidencia y la auditoría
            instantanea = _datos_modulo() if tipo == "AI" else None
            faltan = _evidencia_que_falta(funcion, tipo, instantanea)
            if faltan:
                srv._rechazar(409, faltan, "Falta la prueba de la función en su puerto nuevo",
                              ENTIDAD_VERIFICAR, sesion)
            # RSB-07: la lectura con la que el ingeniero verificó la analógica
            valor = lectura_actual(funcion, instantanea) if tipo == "AI" else None
            # TMG-10/SAF-03 de la re-revisión: con una asignación guardada que
            # aún no rige (reinicio pendiente o en curso), verificar quitaría la
            # marca de lo que rige en el próximo arranque
            guardada, error = _guardada()
            if reinicio.solicitado() or error or guardada != aio.en_memoria():
                srv._rechazar(409, "reinicio_pendiente",
                              "Hay una asignación guardada que aún no rige: reinicie el control",
                              ENTIDAD_VERIFICAR, sesion)
            try:
                quedan = _archivo().quitar_pendiente([funcion])
            except (OSError, aio.ErrorAsignacion):
                srv._rechazar(503, "no_se_pudo_guardar", "No se pudo guardar la verificación",
                              ENTIDAD_VERIFICAR, sesion)
            ctx = _ctx()
            ctx.asignacion_pendiente = [f for f in pendientes if f in quedan]
            verif = dict(getattr(ctx, "verificacion_asignacion", None) or {})
            funciones = dict(verif.get("funciones") or {})
            funciones[funcion] = "verificada"
            ctx.verificacion_asignacion = {
                "estado": "verificada" if not ctx.asignacion_pendiente else verif.get("estado", "pendiente"),
                "funciones": funciones}
        nombre = aio.base(funcion)
        puerto = (aio.en_memoria().get(tipo) or {}).get(nombre)
        detalle = {"resultado": "verificada", "tipo": tipo, "metodo": "ingeniero"}
        if tipo == "AI":
            detalle.update({"metodo": "lectura", "lectura": valor,
                            "unidad": "°C" if aio.es_temperatura(nombre) else "kPa"})
        srv._auditar("reasignacion_io_verificada", sesion, entidad=funcion,
                     valor_nuevo=aio.etiqueta(tipo, puerto, nombre) if puerto else None,
                     detalle=detalle)
        try:
            ctx.alarma_asignacion_sin_verificar()
            ctx.inhibir_salidas_sin_verificar()
        except Exception:
            logger.exception("No se pudo actualizar la alarma de la reasignación de E/S")
        return {"ok": True, "pendientes": ctx.asignacion_pendiente}


# ── respaldo y restauración (O2h) ──────────────────────────────────────────

RUTA_EN_RESPALDO = "asignacion_io.json"


def contenido_respaldo() -> bytes | None:
    """El archivo de la vigente, si existe (va con la parte perfil_calibracion).
    SAF-04 de la revisión de la composición: lleva además la asignación
    completa (`asignacion_completa`), para que restaurarlo en un equipo sin la
    asignación por defecto (disco o PC cambiados) no mezcle puertos; también
    si solo existe la asignación por defecto."""
    arch = _archivo()
    try:
        defecto_existe = _archivo_defecto().existe()
    except Exception:
        defecto_existe = False
    if not arch.ruta.exists() and not defecto_existe:
        return None
    guardada, error = _guardada()
    if error:
        return arch.ruta.read_bytes() if arch.ruta.exists() else None
    try:
        obj = json.loads(arch.ruta.read_text(encoding="utf-8")) if arch.ruta.exists() else {
            "formato": aio.FORMATO, "cambios": {}, "verificacion_pendiente": []}
    except (OSError, ValueError):
        return arch.ruta.read_bytes()
    obj["asignacion_completa"] = guardada
    return json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")


def validar_respaldo(datos: bytes) -> dict:
    """{funcion: puerto} del respaldo, validado contra la fábrica de este
    equipo. Lanza ErrorAsignacion si no es válido."""
    try:
        obj = json.loads(datos.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise aio.ErrorAsignacion([{"codigo": "archivo_ilegible", "funcion": "", "puerto": None}])
    # AIN-05 (tanda 23): un respaldo FORMATO 1 (presión AI 09-16) se migra
    # (AI 01-16, mismo canal físico); uno con presión fuera de 09-16, inválido
    obj, movidos = aio.migrar_datos(obj)
    if movidos is not None:
        logger.warning("Respaldo con la asignación de E/S en FORMATO %d: se migra a %d (%s)",
                       aio.FORMATO_ANTERIOR, aio.FORMATO,
                       aio.texto_movidos(movidos, aio.FORMATO) or "sin presión movida")
    if not isinstance(obj, dict) or obj.get("formato") != aio.FORMATO \
            or not isinstance(obj.get("cambios"), dict):
        raise aio.ErrorAsignacion([{"codigo": "archivo_invalido", "funcion": "", "puerto": None}])
    # D11-2: un respaldo de antes con una función retirada se acepta sin ella
    cambios = aio.quitar_retiradas(obj["cambios"], "respaldo")
    completa = obj.get("asignacion_completa")
    if completa is not None:
        # SAF-04: con la asignación completa, los cambios se recalculan contra
        # la base de ESTE equipo (la del respaldo pudo ser otra)
        if not isinstance(completa, dict) or not all(isinstance(completa.get(t), dict)
                                                     for t in aio.TIPOS):
            raise aio.ErrorAsignacion([{"codigo": "archivo_invalido", "funcion": "",
                                        "puerto": None}])
        planos = {}
        for t in aio.TIPOS:
            for f, p in aio.quitar_retiradas(completa[t], "respaldo").items():
                planos[aio.clave(t, str(f))] = p
        cambios = aio.cambios_respecto_a(_fabrica(), aio.combinar(_fabrica(), planos))
    nueva = aio.combinar(_fabrica(), cambios)
    errores = aio.validar(nueva) or _errores_calibracion(nueva, aio.en_memoria())
    if errores:
        raise aio.ErrorAsignacion(errores)
    return {str(f): p for f, p in cambios.items()}


def restaurar_respaldo(datos: bytes, sesion, entidad: str) -> dict:
    """Restaura la asignación del respaldo SOLO con rol ingeniero (la sección
    es solo suya); valida antes de escribir y la deja para el próximo
    arranque (no reinicia: la restauración pide reiniciar). Devuelve lo
    aplicado para la respuesta y la bitácora."""
    if sesion.rol != ROL_INGENIERO:
        return {"asignacion_io": False, "asignacion_io_omitida": "rol"}
    try:
        cambios = validar_respaldo(datos)
    except aio.ErrorAsignacion as e:
        srv._auditar("respaldo_rechazado", sesion, entidad=entidad,
                     detalle={"motivo": "asignacion_io_invalida", "errores": e.errores})
        raise srv.RechazoApi(422, "asignacion_io_invalida", "Respaldo inválido")
    actual, _ = _guardada()
    nueva = aio.combinar(_fabrica(), cambios)
    diferencias = aio.diferencias(actual, nueva)
    if not diferencias:
        return {"asignacion_io": False, "asignacion_io_omitida": "sin_cambios"}
    with _lock_escritura:
        _archivo().guardar(cambios, sesion.usuario, _pendientes_tras(nueva))
    for funcion, (tipo, anterior, nuevo) in sorted(diferencias.items()):
        nombre = aio.base(funcion)
        srv._auditar("reasignacion_io", sesion, entidad=funcion,
                     valor_anterior=aio.etiqueta(tipo, anterior, nombre) if anterior else None,
                     valor_nuevo=(aio.etiqueta(tipo, nuevo, nombre) if nuevo is not aio.SIN_PUERTO
                                  else "sin puerto"),
                     detalle={"tipo": tipo, "origen": "respaldo",
                              **({"sin_puerto": True} if nuevo is aio.SIN_PUERTO else {})})
    return {"asignacion_io": True, "asignacion_io_funciones": sorted(diferencias)}


# ── composición de módulos (CMP-13) ────────────────────────────────────────
#
#   GET  /io/composition    vigente (persistida), detectada (la que leyó el
#                           enlace en la última conexión), capacidad, necesidad
#                           del perfil, faltantes, puertos inexistentes con la
#                           asignación guardada y el motivo si no se puede
#                           confirmar
#   POST /io/composition    confirmar la detectada {esclavos, clave, confirmar}
#
# Solo el ingeniero, con las mismas condiciones de estado que la reasignación
# (sin ciclo, PREPARACION/PREPARADO/FALLA, sin modo prueba ni apagado), además
# con todas las salidas leídas en OFF, sin reinicio de módulo pendiente y con
# el módulo sin código de error ni expansores fuera de línea (0x7587 = 0,
# máscara 0x7588 = 0: autonegociación hecha, manual V1.3 p. 27-28). La
# composición confirmada se guarda en data/composicion_modulos.json, va a la
# bitácora y todas las salidas habilitadas quedan sin verificar (CMP-14, D9);
# luego el control se reinicia y rehace la conexión verificada. Una función en
# un puerto que la nueva composición no tiene deja el equipo con
# CONFIGURACION_INVALIDA hasta reasignarla a mano (D8): nunca se compacta.
# Admitidas (composicion_modulos.admitida, 12-dic): la base o una composición
# que no la supera en ningún grupo; si no, 409 composicion_no_admitida.

ENTIDAD_COMPOSICION = "/io/composition"


class _ComposicionBody(BaseModel):
    esclavos: list[str] = []
    clave: str = ""
    confirmar: StrictBool = False


def _archivo_composicion():
    from autoclave.core.runtime import composicion_modulos as cm
    arch = getattr(_ctx(), "archivo_composicion", None)
    return arch if isinstance(arch, cm.ArchivoComposicion) else cm.ArchivoComposicion(
        _archivo().ruta.with_name(cm.NOMBRE_ARCHIVO))


def _diagnostico_modulos() -> dict:
    try:
        diag = _ctx().serial.get_diagnostico()
        modulos = diag.get("modulos") if isinstance(diag, dict) else None
        return modulos if isinstance(modulos, dict) else {}
    except Exception:
        logger.exception("Composición: no se pudo leer el diagnóstico del módulo E/S")
        return {}


def composicion_detectada() -> dict:
    """{principal, esclavos (hasta el primer NONE), codigo_error, mascara,
    leida} de la última conexión del enlace. Sin dato: leida False."""
    from autoclave.protocols.modbus_link_config import normalizar_modelo
    modulos = _diagnostico_modulos()
    modelos = modulos.get("modelos") if isinstance(modulos.get("modelos"), dict) else {}
    lista = modelos.get("detectada", modelos.get("expansiones")) or []
    esclavos = []
    for texto in lista:
        if not isinstance(texto, str) or normalizar_modelo(texto) == "NONE":
            break
        esclavos.append(normalizar_modelo(texto))
    principal = modelos.get("principal")
    return {"principal": normalizar_modelo(principal) if isinstance(principal, str) else None,
            "esclavos": esclavos, "codigo_error": modulos.get("codigo_error"),
            "mascara": modulos.get("mascara_expansores"),
            "leida": isinstance(principal, str) and bool(esclavos)}


def _io_habilitadas() -> dict:
    return io_names.leer_io_enabled(profile=getattr(_ctx(), "profile", None))


def _necesidad() -> dict:
    from autoclave.core.runtime import compactacion_io as cio
    return cio.necesidad(_io_habilitadas(), aio.fabrica_codigo())


def _puertos_inexistentes(capacidad: dict) -> list[str]:
    """D8: funciones de la asignación guardada en un puerto que la
    composición no tiene."""
    guardada, _error = _guardada()
    salida = []
    for t in aio.TIPOS:
        for f, p in (guardada.get(t) or {}).items():
            if p is aio.SIN_PUERTO:
                continue                     # SPU-01: sin puerto no es inexistente
            if not isinstance(p, int) or p > int(capacidad.get(aio.grupo(t, f), 0)):
                if aio.puede_quedar_sin_puerto(aio.clave(t, f)):
                    continue                 # SPU-01: se libera al confirmar
                salida.append(aio.clave(t, f))
    return sorted(salida)


def _capacidad_vigente() -> dict:
    """{grupo: puerto más alto} de la capacidad fijada (CMP-05)."""
    return {g: max(v, default=0) for g, v in aio.puertos().items()}


def liberar_no_usadas(asignacion: dict, capacidad: dict) -> tuple[dict, list[str]]:
    """SPU-01: (copia de `asignacion` con SIN_PUERTO en cada función que el
    equipo no usa y está en un puerto mayor que la capacidad de su grupo,
    claves liberadas). Las que el equipo usa no se tocan."""
    salida = {t: dict(asignacion.get(t) or {}) for t in aio.TIPOS}
    liberadas = []
    for t in aio.TIPOS:
        for f, p in sorted(salida[t].items()):
            if not isinstance(p, int) or isinstance(p, bool):
                continue
            c = aio.clave(t, f)
            if p > int(capacidad.get(aio.grupo(t, f), 0)) and aio.puede_quedar_sin_puerto(c):
                salida[t][f] = aio.SIN_PUERTO
                liberadas.append(c)
    return salida, sorted(liberadas)


def _salidas_apagadas() -> bool:
    try:
        do = _ctx().serial.get_state().get("do")
        return isinstance(do, list) and not any(do)
    except Exception:
        return False


def _reinicio_modulo_pendiente() -> bool:
    try:
        return _ctx().serial.reinicio_modulo_pendiente() is not False
    except Exception:
        return True


def _evaluar_composicion() -> dict:
    from autoclave.core.runtime import composicion_modulos as cm
    try:
        vigente = _archivo_composicion().leer()
        error_vigente = ""
    except cm.ErrorComposicion as e:
        vigente, error_vigente = None, e.codigo
    detectada = composicion_detectada()
    rechazo = ""
    cap_det, admitida, desc_det = None, False, []
    en_catalogo = [m in cm.CATALOGO and not cm.CATALOGO[m].principal for m in detectada["esclavos"]]
    if not detectada["leida"]:
        rechazo = "sin_deteccion"
    else:
        comp = {"principal": detectada["principal"] or "", "esclavos": detectada["esclavos"]}
        try:
            normal = cm.normalizar(comp)
            cap_det = cm.capacidad(normal)
            desc_det = cm.descripcion(normal)
            admitida = cm.admitida(normal)
        except cm.ErrorComposicion as e:
            rechazo = f"composicion_{e.codigo}"
        if not rechazo and (detectada["codigo_error"] != 0 or detectada["mascara"] != 0):
            rechazo = "negociacion_pendiente"
        if not rechazo and not admitida:
            rechazo = "composicion_no_admitida"
    necesidad = _necesidad()
    faltan = cm.faltantes(necesidad, cap_det) if cap_det is not None else {}
    if not rechazo and faltan:
        rechazo = "capacidad_insuficiente"
    codigo, _texto = _motivo_bloqueo()
    return {
        "vigente": ({"principal": vigente["principal"], "esclavos": vigente["esclavos"],
                     "descripcion": cm.descripcion(vigente), "capacidad": cm.capacidad(vigente),
                     "confirmado_en": vigente.get("confirmado_en", ""),
                     "confirmado_por": vigente.get("confirmado_por", ""),
                     "migrada": bool(vigente.get("migrada"))} if vigente else None),
        "error_vigente": error_vigente,
        "detectada": {**detectada, "descripcion": desc_det, "en_catalogo": en_catalogo,
                      "capacidad": cap_det, "admitida": admitida},
        "iguales": bool(vigente and detectada["leida"]
                        and cm.iguales(vigente, {"principal": detectada["principal"] or "",
                                                 "esclavos": detectada["esclavos"]})),
        "necesidad": necesidad,
        "faltantes": {g: {"necesidad": n, "capacidad": c} for g, (n, c) in faltan.items()},
        "puertos_inexistentes": _puertos_inexistentes(cap_det) if cap_det is not None else [],
        "rechazo": rechazo,
        "editable": codigo == "", "motivo": codigo,
    }


def _registrar_composicion(app, requiere_ingeniero) -> None:
    @app.get("/io/composition")
    def get_io_composition(sesion=Depends(requiere_ingeniero)):
        return _evaluar_composicion()

    @app.post("/io/composition")
    def post_io_composition(body: _ComposicionBody, sesion=Depends(requiere_ingeniero)):
        from autoclave.protocols.modbus_link_config import normalizar_modelo
        _comprobar_estado(ENTIDAD_COMPOSICION, sesion)
        if not _salidas_apagadas():
            raise srv.RechazoApi(409, "salidas_encendidas", "Todas las salidas deben estar apagadas")
        if _reinicio_modulo_pendiente():
            raise srv.RechazoApi(409, "reinicio_modulo_pendiente",
                                 "Hay un reinicio del módulo E/S pendiente")
        ev = _evaluar_composicion()
        if ev["rechazo"]:
            raise srv.RechazoApi(409, ev["rechazo"], "No se puede confirmar la composición",
                                 extra={"faltantes": ev["faltantes"]})
        det = ev["detectada"]
        if [normalizar_modelo(m) for m in body.esclavos] != det["esclavos"]:
            raise srv.RechazoApi(409, "composicion_cambio", "La composición detectada cambió")
        if body.confirmar is not True:
            raise srv.RechazoApi(428, "confirmacion_requerida", "Confirme la composición",
                                 extra={"puertos_inexistentes": ev["puertos_inexistentes"]})
        _reautenticar(body.clave, sesion, ENTIDAD_COMPOSICION)
        nueva = {"principal": det["principal"], "esclavos": det["esclavos"]}
        with _lock_escritura:
            return _guardar_composicion_y_reiniciar(sesion, nueva, ev)


def _guardar_composicion_y_reiniciar(sesion, nueva: dict, ev: dict) -> dict:
    from autoclave.core.runtime import compactacion_io as cio
    from autoclave.core.runtime import composicion_modulos as cm
    if reinicio.solicitado():
        srv._rechazar(409, "reinicio_en_curso", "El control ya se está reiniciando",
                      ENTIDAD_COMPOSICION, sesion)
    arch_comp = _archivo_composicion()
    arch = _archivo()
    try:
        previo_comp = arch_comp.ruta.read_bytes() if arch_comp.ruta.exists() else None
        previo_asig = arch.ruta.read_bytes() if arch.ruta.exists() else None
    except OSError:
        srv._rechazar(503, "no_se_pudo_guardar", "No se pudo leer la configuración guardada",
                      ENTIDAD_COMPOSICION, sesion)
    # CMP-14 (D9): todas las salidas habilitadas quedan sin verificar
    salidas = [aio.clave("DO", f) for f in cio.habilitadas(_io_habilitadas(), aio.fabrica_codigo())["DO"]]
    guardada, error = _guardada()
    if error:
        # SAF-03: con la asignación ilegible no se reescribe (se perdería la
        # reasignación); primero se restaura la asignación
        srv._rechazar(409, "asignacion_invalida", "La asignación de E/S guardada es inválida",
                      ENTIDAD_COMPOSICION, sesion)
    # SPU-01 (10-dic): las funciones que el equipo no usa y quedan en un
    # puerto que la composición nueva no tiene pasan a «Sin puerto»; las que
    # el equipo usa se reasignan a mano (D8, CONFIGURACION_INVALIDA)
    guardada, liberadas = liberar_no_usadas(guardada, cm.capacidad(nueva))
    ya = [f for f in (getattr(_ctx(), "asignacion_pendiente", None) or []) if isinstance(f, str)]
    anterior: dict = {}
    pendiente: list = []
    try:
        previos = arch.leer()["verificacion_pendiente"]
        pendiente = sorted(set(previos) | set(ya) | set(salidas))
        # SAF-05: primero la asignación con las salidas sin verificar, luego la
        # composición (un corte entre las dos nunca deja la composición nueva
        # sin la prueba de salidas pendiente)
        arch.guardar(aio.cambios_respecto_a(_fabrica(), guardada), sesion.usuario, pendiente)
        anterior = arch_comp.guardar(nueva, sesion.usuario, "opciones")
    except (OSError, cm.ErrorComposicion, aio.ErrorAsignacion):
        logger.exception("No se pudo guardar la composición de módulos")
        _restaurar_bytes(arch_comp.ruta, previo_comp)
        _restaurar_bytes(arch.ruta, previo_asig)
        srv._rechazar(503, "no_se_pudo_guardar", "No se pudo guardar la composición",
                      ENTIDAD_COMPOSICION, sesion)
    disponible = reinicio.disponible()

    def detener_lazo():
        if disponible:
            _ctx().control_loop.iniciar_apagado()
    try:
        _comprobar_estado(ENTIDAD_COMPOSICION, sesion, al_pasar=detener_lazo)
    except BaseException:
        _restaurar_bytes(arch_comp.ruta, previo_comp)
        _restaurar_bytes(arch.ruta, previo_asig)
        raise
    srv._auditar("composicion_modulos_cambiada", sesion, entidad=ENTIDAD_COMPOSICION,
                 valor_anterior=(cm.texto(anterior) if anterior.get("principal")
                                 else cm.texto(cm.base()) + " (sin confirmar)"),
                 valor_nuevo=cm.texto(nueva),
                 detalle={"puertos_inexistentes": ev["puertos_inexistentes"],
                          "salidas_sin_verificar": salidas,
                          "sin_puerto": liberadas})
    srv._auditar("reinicio_control", sesion, entidad=ENTIDAD_COMPOSICION,
                 detalle={"motivo": "composicion_modulos_cambiada", "funciones": pendiente,
                          "reinicio": disponible})
    if disponible:
        disponible = reinicio.solicitar(f"composicion_modulos_cambiada por {sesion.usuario}")
    return {"ok": True, "reinicio": disponible, "puertos_inexistentes": ev["puertos_inexistentes"],
            "salidas_sin_verificar": salidas, "sin_puerto": liberadas}


def _restaurar_bytes(ruta, previo: bytes | None) -> None:
    """SAF-13: deshacer con escritura atómica."""
    import os
    try:
        if previo is None:
            ruta.unlink(missing_ok=True)
        else:
            tmp = ruta.with_name(ruta.name + ".tmp")
            with open(tmp, "wb") as f:
                f.write(previo)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, ruta)
    except Exception:
        logger.exception("No se pudo deshacer la escritura de %s", ruta)
