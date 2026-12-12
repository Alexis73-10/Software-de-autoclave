# autoclave/backend/rutas/io.py
#
# Entradas/salidas: modo prueba, calibración de sensores y unidades
# (/io, /calibration, /units).
# ORG-12 (tanda 15): movido sin cambios desde backend/server.py; se registra
# en server.py con app.include_router.

import logging
import json
import os
import threading
import time
from pathlib import Path
from datetime import datetime
from typing import Literal
from fastapi import Depends, HTTPException, Body
from pydantic import BaseModel, StrictBool
from autoclave.backend.autenticacion import Sesion
from autoclave.core.runtime.status import EstadoAutoclave
from autoclave.core.runtime import io_names
from autoclave.core.runtime import asignacion_io as _aio
from autoclave.core.runtime import aire_atmosferico_prueba
from autoclave.core.runtime import salidas_prueba_seguridad
from autoclave.hal.measures.calibration_tools import invert_user_calibration, fit_two_point
from autoclave.core.managers.catalogo_parametros import (evaluar_calibracion,
    evaluar_desviacion_acumulada)
from autoclave.config.calibration_writer import write_user_calibration
from autoclave.config import load_config
from autoclave.state_machine.machine.enum_global import GlobalState
from autoclave.auth.roles import ROL_INGENIERO, ROL_TECNICO
from fastapi import APIRouter

from autoclave.backend.dependencias import (CALIBRATION_PATH, DISTINTO_DE_CICLO,
    DISTINTO_DE_CICLO_E_HIBERNACION, _MOTIVO_SESION_INVALIDA, _Rechazo, _auditar,
    _lock_archivos, _rechazar, context, guard_estado, requiere_rol, tokens)
from autoclave.backend.rutas._comun import (_contexto_ciclo, _motivo_paro, _p_atm_vigente,
    _reasignacion)

# Mismo nombre de logger que antes de partir server.py (ORG-12): los
# registros conservan su origen "autoclave.backend.server".
logger = logging.getLogger("autoclave.backend.server")

router = APIRouter()

# Tanda 23 (AIN-05): numeración de puertos de los registros de calibración
# (= asignacion_io.FORMATO). Un registro sin "formato" es de la numeración
# anterior (presión 9-16): server_reasignacion.puerto_de_registro.
_FORMATO_PUERTO = _aio.FORMATO


# Token de la sesión que activó el modo prueba: solo ella enciende salidas y
# sale (§5.4). Se lee y escribe con _sm_lock tomado (bloqueo_maquina).
_token_modo_prueba: str | None = None


# R1-P1 (tanda 7): ACK del ALL_OFF de la última salida del modo prueba, para la
# bitácora. Se escribe bajo _sm_lock en _salir_modo_prueba; quien registra
# modo_prueba_sale lo lee al soltar el lock (no hay otra salida en medio: para
# salir de nuevo habría que volver a entrar).
_ack_salida_prueba: bool | None = None


def _salir_modo_prueba() -> bool:
    """Apaga las salidas, reanuda la máquina y olvida la sesión dueña. Llamar
    con _sm_lock tomado; quien llama registra modo_prueba_sale al soltarlo
    (con `_detalle_salida_prueba`). Devuelve True si el módulo E/S confirmó el
    ALL_OFF (R1-P1)."""
    global _token_modo_prueba, _ack_salida_prueba
    _ack_salida_prueba = context.control_loop.exit_test_mode() is True
    _token_modo_prueba = None
    _cierres_invertidos.clear()
    _cancelar_vigilancias_prueba()
    return _ack_salida_prueba


def _detalle_salida_prueba(motivo: str) -> dict:
    """Detalle de modo_prueba_sale con el ACK del ALL_OFF (R1-P1)."""
    return {"motivo": motivo, "all_off_confirmado": _ack_salida_prueba is True}


def _prueba_cancelada_por_paro() -> None:
    """Aviso del ControlLoop (hilo del loop, fuera de _sm_lock): el paro de
    emergencia canceló el modo prueba. Olvida la sesión dueña y lo registra."""
    global _token_modo_prueba
    with context.control_loop.bloqueo_maquina():
        if context.control_loop.test_mode_active:
            return   # ya se volvió a entrar: no es esta cancelación
        token, _token_modo_prueba = _token_modo_prueba, None
    _cancelar_vigilancias_prueba()
    sesion = tokens.obtener(token, renovar=False) if token else None
    dueno = tokens.quien_fue(token) if sesion is None else None
    _auditar("modo_prueba_sale", sesion, usuario=dueno[0] if dueno else "",
             detalle={"motivo": "paro de emergencia"})


# SAF-01 (revisión de B7): si la sesión dueña del modo prueba caduca (o se
# invalida por otra vía que no lo cerró), el modo prueba no puede quedar con
# salidas manuales y la máquina pausada sin nadie que pueda salir: un vigilante
# del backend lo cierra igual que la salida normal (ALL_OFF y se reanuda la
# máquina). Orden de candados: _sm_lock -> tokens (nunca al revés).
VIGILANCIA_DUENO_PRUEBA_S = 2.0
_hilo_vigilancia_dueno = None


def _revisar_dueno_modo_prueba() -> bool:
    """Una pasada del vigilante. True si sacó del modo prueba. Nunca lanza
    hacia el hilo (el bucle lo protege)."""
    token = _token_modo_prueba
    if token is None or tokens.existe(token):
        return False
    with context.control_loop.bloqueo_maquina():
        if (not context.control_loop.test_mode_active or _token_modo_prueba != token
                or tokens.existe(token)):
            return False
        _salir_modo_prueba()
    dueno = tokens.quien_fue(token)
    logger.warning("Modo prueba cerrado: la sesión dueña (%s) ya no es válida",
                   dueno[0] if dueno else "?")
    _auditar("modo_prueba_sale", usuario=dueno[0] if dueno else "",
             detalle=_detalle_salida_prueba("sesión del dueño caducada o cerrada"))
    return True


def _vigilar_dueno_modo_prueba(cada_s: float = VIGILANCIA_DUENO_PRUEBA_S) -> None:
    while True:
        try:
            _revisar_dueno_modo_prueba()
        except Exception:
            logger.exception("Vigilancia del dueño del modo prueba")
        time.sleep(cada_s)


_lock_vigilancia_dueno = threading.Lock()


def _iniciar_vigilancia_dueno_prueba() -> None:
    """Un solo vigilante por proceso (H5 de la revisión ARQ, tanda 26: la
    comprobación y la creación van bajo un lock)."""
    global _hilo_vigilancia_dueno
    with _lock_vigilancia_dueno:
        if _hilo_vigilancia_dueno is not None:
            return
        _hilo_vigilancia_dueno = threading.Thread(
            target=_vigilar_dueno_modo_prueba, name="vigilancia-dueno-prueba", daemon=True)
        _hilo_vigilancia_dueno.start()


def _invalidar_sesion(sesion: Sesion) -> bool:
    """Invalida el token y, si esta sesión tenía el modo prueba, sale de él
    (decisión 30: nadie más podría salir). Bajo el lock: un /io/test/enter de
    esta misma sesión en vuelo vuelve a validar el token dentro del lock y se
    rechaza. Devuelve True si salió del modo prueba; quien llama lo registra."""
    with context.control_loop.bloqueo_maquina():
        tokens.invalidar(sesion.token)
        salio = (_token_modo_prueba == sesion.token
                 and context.control_loop.test_mode_active)
        if salio:
            _salir_modo_prueba()
    return salio


def _resolve_sensor_index(tipo: str, sensor: str) -> int:
    name_map = {"temperature": EstadoAutoclave.map_temp, "pressure": EstadoAutoclave.map_pres}.get(tipo)
    if name_map is None:
        raise HTTPException(status_code=404, detail=f"Tipo de sensor desconocido: {tipo}")
    if sensor not in name_map:
        raise HTTPException(status_code=404, detail=f"Sensor desconocido: {sensor}")
    return name_map[sensor]


@router.get("/calibration/{tipo}/{sensor}")
def get_calibration(tipo: str, sensor: str):
    # P1 (tanda 7): la pantalla QML pide el sensor con el nombre de /io/channels
    # (temp_referencia); se usa la clave canónica (temp_ref) para el canal, los
    # límites por canal y la auditoría
    sensor = io_names.clave_estado(sensor)
    index = _resolve_sensor_index(tipo, sensor)
    config = load_config(CALIBRATION_PATH)
    calib = (config.calibration.user.temperature if tipo == "temperature"
             else config.calibration.user.pressure)[index]
    last = _ultimo_cambio_calibracion(tipo, sensor)
    return {
        "sensor": sensor,
        "tipo": tipo,
        "is_poly": bool(calib.poly),
        "gain": calib.gain,
        "offset": calib.offset,
        "poly": calib.poly,
        "last_change": last,
    }


def _ultimo_cambio_calibracion(tipo: str, sensor: str) -> dict | None:
    """Último cambio: primero audit_log; si no hay, la tabla histórica
    sensor_calibration_audit (§5.10), que ya no recibe escrituras."""
    try:
        filas = context.db.get_auditoria(evento="calibracion_cambio",
                                         entidad=f"{tipo}/{sensor}", limite=1)
    except Exception:
        logger.exception("No se pudo leer audit_log")
        filas = []
    if isinstance(filas, list) and filas:
        fila = filas[0]
        try:
            ts = datetime.fromisoformat(fila["ts"]).strftime("%Y-%m-%d %H:%M")
        except (TypeError, ValueError):
            ts = fila["ts"]
        return {"usuario": fila["usuario"], "timestamp": ts}
    return context.calibration_audit.get_last_change(tipo, sensor)


def _en_ciclo() -> bool:
    """CICLO leído bajo el lock de la máquina. Ante un error, True (falla
    cerrada: la calibración que depende de esto no se aplica)."""
    try:
        with context.control_loop.bloqueo_maquina():
            return context.estado.get_machine_state() == GlobalState.CICLO
    except Exception:
        logger.exception("No se pudo leer el estado de la máquina: se asume CICLO")
        return True


def _rechazar_forzado_en_ciclo(entidad: str, sesion: Sesion) -> None:
    """SAF-B03: 409 propio, con registro de rechazo como los demás."""
    _rechazar(409, "CALIBRACION_FORZADA_EN_CICLO",
              "Hay un ciclo en curso: una calibración fuera de los límites de "
              "plausibilidad solo se aplica fuera de ciclo",
              f"/calibration/{entidad}", sesion)


def _restaurar_archivo(previo: bytes) -> None:
    """Restauración atómica del YAML (SAF-05/TMG-05 de T8): temporal + fsync + replace."""
    ruta = Path(CALIBRATION_PATH)
    tmp = ruta.with_name(ruta.name + ".restaurar")
    with open(tmp, "wb") as f:
        f.write(previo)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, ruta)


def _recargar_calibracion(forzado: bool, previo: bytes, ruta_api: str, sesion: Sesion) -> None:
    """Pone en efecto el YAML ya escrito. SAF-B03 (revisión, SAF-02): una
    calibración forzada se recarga bajo bloqueo_maquina con el estado leído
    en el mismo bloque, así un ciclo no puede arrancar entre la última
    comprobación y la recarga; si ya hay CICLO, el archivo vuelve al previo
    sin haberse cargado y se rechaza. Lo no forzado, como antes."""
    if not forzado:
        context.units.reload_calibration(CALIBRATION_PATH)
        return
    try:
        with context.control_loop.bloqueo_maquina():
            en_ciclo = context.estado.get_machine_state() == GlobalState.CICLO
            if not en_ciclo:
                context.units.reload_calibration(CALIBRATION_PATH)
    except Exception:
        logger.exception("Calibración forzada: no se pudo comprobar el estado; no se aplica")
        en_ciclo = True                       # falla cerrada
    if en_ciclo:
        _restaurar_archivo(previo)
        _rechazar(409, "CALIBRACION_FORZADA_EN_CICLO",
                  "Hay un ciclo en curso: una calibración fuera de los límites de "
                  "plausibilidad solo se aplica fuera de ciclo", ruta_api, sesion)


@router.patch("/calibration/{tipo}/{sensor}")
def update_calibration(tipo: str, sensor: str, body: dict = Body(...),
                       sesion: Sesion = Depends(requiere_rol(ROL_TECNICO, ROL_INGENIERO))):
    """Técnico e ingeniero (tanda 2026-10-14 §1.1, C-5; antes solo ingeniero).
    Técnico solo fuera de CICLO; el ingeniero también en CICLO, donde aplica de
    inmediato (§5.8). El usuario sale del token: un `usuario` en el cuerpo se
    ignora."""
    # P1 (tanda 7): la pantalla QML pide el sensor con el nombre de /io/channels
    # (temp_referencia); se usa la clave canónica (temp_ref) para el canal, los
    # límites por canal y la auditoría
    sensor = io_names.clave_estado(sensor)
    index = _resolve_sensor_index(tipo, sensor)

    try:
        shown_low  = float(body["shown_low"]);  real_low  = float(body["real_low"])
        shown_high = float(body["shown_high"]); real_high = float(body["real_high"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(
            status_code=422,
            detail="shown_low, real_low, shown_high, real_high son obligatorios y numericos",
        )
    origen_lectura = body.get("origen_lectura")
    if "origen_lectura" in body and not (
            isinstance(origen_lectura, dict) and set(origen_lectura) == {"bajo", "alto"}
            and all(v in ("capturada", "escrita") for v in origen_lectura.values())):
        raise HTTPException(
            status_code=422,
            detail='origen_lectura debe ser {"bajo": "capturada"|"escrita", "alto": "capturada"|"escrita"}',
        )
    entidad = f"{tipo}/{sensor}"

    # S3a (tanda 2): plausibilidad por tipo de canal (catálogo). Lo imposible
    # se rechaza; una corrección grande pide confirmación explícita
    # CAL-F (9-dic, decisión de Cristian): el ingeniero puede aplicar una
    # calibración fuera de los límites de plausibilidad con confirmación
    # explícita; queda en la bitácora con nivel "forzado". El técnico sigue
    # con los límites. Lo matemáticamente imposible se rechaza para todos.
    forzar = sesion.rol == ROL_INGENIERO
    nivel, motivo = evaluar_calibracion(tipo, body, sensor, permitir_forzar=forzar)
    if nivel == "forzable":
        nivel, motivo = "forzado", f"fuera de los límites de plausibilidad: {motivo}"
    if nivel == "rechazo":
        _rechazar(422, "CALIBRACION_IMPLAUSIBLE", f"Calibración no plausible: {motivo}",
                  f"/calibration/{entidad}", sesion)
    confirmado = body.get("confirmar_fuera_de_rango") is True
    if nivel in ("aviso", "forzado") and not confirmado:
        _rechazar(409, "CALIBRACION_REQUIERE_CONFIRMACION",
                  f"Calibración fuera del rango habitual: {motivo}",
                  f"/calibration/{entidad}", sesion)

    # Solo comprobación bajo _sm_lock: el guard solo deja pasar en CICLO al
    # ingeniero (el técnico recibe 409), así que la escritura no necesita ser
    # atómica con la comprobación. YAML y recarga van fuera del
    # lock para no detener el tick (revisión de la etapa 1, hallazgo D).
    # SAF-05 de T8: sin base no hay auditoría; no se toca el archivo
    if getattr(context, "sin_base_de_datos", False) is True:
        _rechazar(503, "sin_base_de_datos", "Base de datos no disponible: calibración no aplicada",
                  f"/calibration/{entidad}", sesion)
    with guard_estado(DISTINTO_DE_CICLO, f"/calibration/{entidad}", sesion,
                      excepcion_ingeniero=True):
        contexto_ciclo = _contexto_ciclo()
    # SAF-B03 (cierre de la beta, 9-dic, decisión de Cristian): una
    # calibración forzada fuera de los límites de plausibilidad no se aplica
    # con un ciclo en curso, ni siquiera por el ingeniero (cambiaría la
    # medida que controla la exposición). Se vuelve a comprobar bajo
    # bloqueo_maquina justo antes de escribir.
    if nivel == "forzado" and _en_ciclo():
        _rechazar_forzado_en_ciclo(entidad, sesion)

    with _lock_archivos:
        config = load_config(CALIBRATION_PATH)
        user_list = (config.calibration.user.temperature if tipo == "temperature"
                     else config.calibration.user.pressure)
        old_calib = user_list[index]
        old_gain, old_offset = old_calib.gain, old_calib.offset

        try:
            fv_low  = invert_user_calibration(shown_low, old_calib.gain, old_calib.offset, old_calib.poly)
            fv_high = invert_user_calibration(shown_high, old_calib.gain, old_calib.offset, old_calib.poly)
            new_gain, new_offset = fit_two_point(fv_low, real_low, fv_high, real_high)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

        # S3a (revisión): desviación ACUMULADA de la calibración resultante
        # respecto de la neutra, y canal con polinomio vigente (la recta nueva
        # lo reemplaza fuera de los puntos): aviso confirmable o rechazo
        nivel_acum, motivo_acum = evaluar_desviacion_acumulada(tipo, new_gain, new_offset, sensor,
                                                               permitir_forzar=forzar)
        if nivel_acum == "forzable":
            nivel_acum, motivo_acum = "forzado", f"fuera de los límites de plausibilidad: {motivo_acum}"
        if old_calib.poly and nivel_acum is None:
            nivel_acum, motivo_acum = "aviso", ("el canal tiene un polinomio de calibración vigente: "
                                                 "la recta nueva lo reemplaza")
        if nivel_acum == "rechazo":
            _rechazar(422, "CALIBRACION_IMPLAUSIBLE", f"Calibración no plausible: {motivo_acum}",
                      f"/calibration/{entidad}", sesion)
        if nivel_acum in ("aviso", "forzado") and not confirmado:
            _rechazar(409, "CALIBRACION_REQUIERE_CONFIRMACION",
                      f"Calibración fuera del rango habitual: {motivo_acum}",
                      f"/calibration/{entidad}", sesion)
        if nivel_acum is not None and (nivel is None or (nivel_acum == "forzado" and nivel != "forzado")):
            nivel, motivo = nivel_acum, motivo_acum

        # SAF-03 de T3: si un ciclo arrancó entre la comprobación y este
        # punto, el técnico no puede cambiar la calibración en curso.
        # SAF-B03: tampoco una calibración forzada (el nivel puede venir de la
        # desviación acumulada, calculada recién aquí)
        if sesion.rol != ROL_INGENIERO or nivel == "forzado":
            if _en_ciclo():
                if nivel == "forzado":
                    _rechazar_forzado_en_ciclo(entidad, sesion)
                raise HTTPException(status_code=409,
                                    detail="Hay un ciclo en curso: calibración no aplicada")
        detalle = {"puntos": {"shown_low": shown_low, "real_low": real_low,
                              "shown_high": shown_high, "real_high": real_high},
                   # R8: puerto físico calibrado (la calibración es por puerto).
                   # Tanda 23 (AIN-05): numeración RTD 01-06 / AI 01-16, con la
                   # marca "formato" 2 (un registro sin ella es de la anterior)
                   "puerto": index + 1, "formato": _FORMATO_PUERTO}
        if nivel is not None:
            detalle["plausibilidad"] = {"nivel": nivel, "motivo": motivo,
                                        "confirmado": confirmado}
        if origen_lectura is not None:
            detalle["origen_lectura"] = dict(origen_lectura)
        detalle.update(contexto_ciclo)
        # BD-03 (T8, §7.6): sin registro en audit_log la calibración no queda
        # activa. Se guarda el archivo previo y se restaura si la auditoría falla.
        previo = Path(CALIBRATION_PATH).read_bytes()
        write_user_calibration(
            CALIBRATION_PATH, tipo, index, new_gain, new_offset,
            shown_low, real_low, shown_high, real_high,
        )
        _recargar_calibracion(nivel == "forzado", previo, f"/calibration/{entidad}", sesion)
        try:
            context.db.registrar_auditoria(
                "calibracion_cambio", usuario=sesion.usuario, rol=sesion.rol,
                entidad=entidad,
                valor_anterior={"gain": old_gain, "offset": old_offset},
                valor_nuevo={"gain": new_gain, "offset": new_offset},
                detalle=detalle)
        except Exception:
            logger.exception("Calibración %s sin auditoría: se revierte", entidad)
            # restauración atómica (SAF-05/TMG-05 de T8): temporal + fsync + replace
            ruta = Path(CALIBRATION_PATH)
            tmp = ruta.with_name(ruta.name + ".restaurar")
            with open(tmp, "wb") as f:
                f.write(previo)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, ruta)
            context.units.reload_calibration(CALIBRATION_PATH)
            _rechazar(503, "auditoria_no_disponible",
                      "No se pudo registrar el cambio: calibración no aplicada",
                      f"/calibration/{entidad}", sesion)
        # Tanda 24 (RSB-07): calibrar ya no es la evidencia para verificar una
        # analógica reasignada (basta su lectura válida en el puerto nuevo)
    return {"ok": True, "gain": new_gain, "offset": new_offset}


@router.post("/calibration/{tipo}/{sensor}/restaurar")
def restaurar_calibracion(tipo: str, sensor: str, body: dict = Body(...),
                          sesion: Sesion = Depends(requiere_rol(ROL_TECNICO, ROL_INGENIERO))):
    """B-ES-4 / §7.4: devuelve el sensor a la calibración neutra ("defecto":
    ganancia 1.0, offset 0.0) o a los valores previos a la última modificación
    ("ultimo", de valor_anterior en audit_log). Mismas reglas que el PATCH:
    rol, estado, auditoría obligatoria con reversión del archivo."""
    # Modo fábrica E3 (D-08, FAB-08, DF-07): "defecto" es la calibración de
    # fábrica del equipo (`fabrica_equipo.entrada_calibracion_equipo`) y solo
    # sin ella (archivo ausente, sin el sensor, inválida o de otro canal) la
    # neutra; la auditoría y la respuesta dicen `origen` ("fabrica_equipo" |
    # "neutro"). El docstring de arriba queda igual: es la descripción de la
    # ruta en la base OpenAPI de la tanda 15.
    # P1 (tanda 7): la pantalla QML pide el sensor con el nombre de /io/channels
    # (temp_referencia); se usa la clave canónica (temp_ref) para el canal, los
    # límites por canal y la auditoría
    sensor = io_names.clave_estado(sensor)
    index = _resolve_sensor_index(tipo, sensor)
    destino = body.get("destino")
    if destino not in ("ultimo", "defecto"):
        raise HTTPException(status_code=422, detail='destino debe ser "ultimo" o "defecto"')
    entidad = f"{tipo}/{sensor}"
    ruta = f"/calibration/{entidad}/restaurar"

    if getattr(context, "sin_base_de_datos", False) is True:
        _rechazar(503, "sin_base_de_datos", "Base de datos no disponible: calibración no aplicada",
                  ruta, sesion)
    with guard_estado(DISTINTO_DE_CICLO, ruta, sesion, excepcion_ingeniero=True):
        contexto_ciclo = _contexto_ciclo()

    nuevo_poly, origen = None, None
    with _lock_archivos:
        if destino == "defecto":
            # Modo fábrica E3 (D-08, FAB-08, DF-07): la calibración de fábrica
            # del equipo si existe y vale para el canal vigente; si no, neutro
            from autoclave.core.runtime import fabrica_equipo
            entrada = fabrica_equipo.entrada_calibracion_equipo(tipo, sensor, index)
            if entrada is not None:
                nuevo_gain, nuevo_offset = entrada["gain"], entrada["offset"]
                nuevo_poly, origen = entrada["poly"], "fabrica_equipo"
            else:
                nuevo_gain, nuevo_offset, origen = 1.0, 0.0, "neutro"
        else:
            try:
                filas = context.db.get_auditoria(evento="calibracion_cambio",
                                                 entidad=entidad, limite=1)
                # R8 (SEN-02 de la re-revisión): tras reasignar, el último
                # cambio puede ser del puerto viejo; no se copia al nuevo
                if filas and not _reasignacion.ultimo_es_del_puerto_vigente(tipo, sensor, filas[0]):
                    filas = []
                previo_json = filas[0]["valor_anterior"] if filas else None
                anterior = json.loads(previo_json) if isinstance(previo_json, str) else previo_json
                nuevo_gain, nuevo_offset = float(anterior["gain"]), float(anterior["offset"])
            except (IndexError, KeyError, TypeError, ValueError):
                _rechazar(409, "sin_calibracion_previa",
                          "No hay una calibración anterior que restaurar", ruta, sesion)

        config = load_config(CALIBRATION_PATH)
        user_list = (config.calibration.user.temperature if tipo == "temperature"
                     else config.calibration.user.pressure)
        old_gain, old_offset = user_list[index].gain, user_list[index].offset

        # SAF-B03 (revisión, SAF-01): «Restaurar último» puede devolver una
        # calibración que se aplicó forzada; con un ciclo en curso se rechaza
        # igual que el PATCH forzado. «Defecto» (neutro o fábrica validada,
        # SAF-08) no se evalúa.
        forzado = False
        if destino == "ultimo":
            nivel_r, _ = evaluar_desviacion_acumulada(tipo, nuevo_gain, nuevo_offset, sensor,
                                                      permitir_forzar=True)
            forzado = nivel_r in ("forzable", "rechazo")
            if forzado and _en_ciclo():
                _rechazar_forzado_en_ciclo(entidad, sesion)
        if sesion.rol != ROL_INGENIERO:
            with context.control_loop.bloqueo_maquina():
                en_ciclo = context.estado.get_machine_state() == GlobalState.CICLO
            if en_ciclo:
                raise HTTPException(status_code=409,
                                    detail="Hay un ciclo en curso: calibración no aplicada")
        # R8 (3.ª vuelta, SEN): puerto físico también al restaurar
        detalle = {"accion": f"restaurar_{destino}",
                   "puerto": index + 1, "formato": _FORMATO_PUERTO}
        if origen is not None:
            detalle["origen"] = origen
        if forzado:
            detalle["plausibilidad"] = {"nivel": "forzado",
                                        "motivo": "restaura una calibración fuera de los "
                                                  "límites de plausibilidad"}
        detalle.update(contexto_ciclo)
        valor_nuevo = {"gain": nuevo_gain, "offset": nuevo_offset}
        if nuevo_poly:
            valor_nuevo["poly"] = nuevo_poly
        previo = Path(CALIBRATION_PATH).read_bytes()
        write_user_calibration(CALIBRATION_PATH, tipo, index, nuevo_gain, nuevo_offset,
                               0.0, 0.0, 0.0, 0.0, nota=f"restaurada ({destino})",
                               poly=nuevo_poly)
        _recargar_calibracion(forzado, previo, ruta, sesion)
        try:
            context.db.registrar_auditoria(
                "calibracion_cambio", usuario=sesion.usuario, rol=sesion.rol,
                entidad=entidad,
                valor_anterior={"gain": old_gain, "offset": old_offset},
                valor_nuevo=valor_nuevo,
                detalle=detalle)
        except Exception:
            logger.exception("Restauración %s sin auditoría: se revierte", entidad)
            archivo = Path(CALIBRATION_PATH)
            tmp = archivo.with_name(archivo.name + ".restaurar")
            with open(tmp, "wb") as f:
                f.write(previo)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, archivo)
            context.units.reload_calibration(CALIBRATION_PATH)
            _rechazar(503, "auditoria_no_disponible",
                      "No se pudo registrar el cambio: calibración no aplicada", ruta, sesion)

    respuesta = {"ok": True, "gain": nuevo_gain, "offset": nuevo_offset}
    if origen is not None:
        respuesta["origen"] = origen
    return respuesta


# ── Unidades de presentación (U1, tanda 5; decisión 6 de Cristian Cubides) ─────────
# Solo presentación y entrada de datos: el control, la BD, los JSON y esta API
# siguen en °C y kPa absolutos. P_atm es la calibrada del equipo; sin valor
# vigente se publica null y la UI no muestra psi.

class _UnidadesBody(BaseModel):
    temperatura: Literal["C", "F"]
    presion: Literal["kPa", "bar", "mbar", "psi"]


@router.get("/units")
def get_units():
    return {**context.config_unidades.leer(), "p_atm": _p_atm_vigente()}


@router.put("/units")
def put_units(body: _UnidadesBody,
              sesion: Sesion = Depends(requiere_rol(ROL_INGENIERO))):
    """Decisión 1.9 (tanda 6): solo el ingeniero, y solo fuera de ciclo (también el ingeniero: un
    cambio de unidades a mitad de ciclo se presta a leer mal un valor)."""
    entidad = "/units"
    with guard_estado(DISTINTO_DE_CICLO, entidad, sesion):
        anterior = context.config_unidades.leer()
    try:
        nuevo = context.config_unidades.guardar(body.temperatura, body.presion)
    except OSError:
        _rechazar(503, "ARCHIVO_NO_ESCRIBIBLE", "No se pudo guardar la configuración",
                  entidad, sesion)
    _auditar("unidades_configuradas", sesion, entidad=entidad,
             valor_anterior=anterior, valor_nuevo=nuevo)
    return {"ok": True, **nuevo}


# Direct hardware access — bypasses control_loop, for bench validation only

class _OutputSetBody(BaseModel):
    value: bool
    # Tanda 27 (A4): ya no hay salidas momentáneas; el campo se conserva para no
    # cambiar el esquema OpenAPI fijado (tanda 15) y se ignora con aviso en el log
    momentanea: bool = False


# P-ES-4 (propuesta pendiente de confirmar): el modo prueba se cierra sin
# actividad de la sesión dueña. La caducidad de las salidas momentáneas
# (P-ES-3) se retiró en la tanda 27 (A4, HAZ-IO-07): todas son interruptor.
INACTIVIDAD_MODO_PRUEBA_S = 90.0
_timer_inactividad: threading.Timer | None = None
_lock_vigilancias = threading.Lock()


def _cancelar_vigilancias_prueba() -> None:
    global _timer_inactividad
    with _lock_vigilancias:
        if _timer_inactividad is not None:
            _timer_inactividad.cancel()
            _timer_inactividad = None


# TMG-07 / revisión P1 (TMG-03): cada entrada al modo prueba es una generación
# nueva; un temporizador armado en otra generación (que ya pasó su chequeo de
# identidad mientras esperaba el candado) no actúa sobre la sesión actual.
_generacion_prueba = 0


# Tanda 27 (A4), DECISIÓN SIN CONFIRMAR: enclavamiento abrir/cerrar de cada
# puerta en modo prueba. Encender abrir_puerta_N apaga antes cerrar_puerta_N en
# la misma orden, y al revés, para no alimentar el motor en los dos sentidos.
_OPUESTA_PUERTA = {"abrir": "cerrar", "cerrar": "abrir"}


def _salida_opuesta(clave: str) -> str | None:
    """Clave de EstadoAutoclave de la salida opuesta de la misma puerta
    (abrir_puerta_N <-> cerrar_puerta_N), o None si no es de movimiento de
    puerta o la opuesta no tiene posición en el mapa."""
    partes = clave.split("_puerta_")
    if len(partes) != 2 or partes[0] not in _OPUESTA_PUERTA or not partes[1].isdigit():
        return None
    opuesta = f"{_OPUESTA_PUERTA[partes[0]]}_puerta_{partes[1]}"
    return opuesta if opuesta in EstadoAutoclave.map_do else None


def _opuesta_de_puerta(clave: str, canal: int) -> tuple[int, str] | None:
    """Tanda 27 (A4, revisión): (canal DO, nombre) del sentido contrario de la
    salida de movimiento de puerta `clave` (canal `canal`). Se toma de door.do
    de la puerta que declara ese canal, como el seguro de atrapamiento; si
    ninguna lo declara, por el nombre (_salida_opuesta)."""
    if clave.split("_puerta_")[0] not in _OPUESTA_PUERTA:
        return None
    for door in (context.doors or []):
        do = getattr(door, "do", None)
        if not isinstance(do, dict):
            continue
        for sentido, contrario in _OPUESTA_PUERTA.items():
            otro = do.get(contrario)
            if do.get(sentido) == canal and isinstance(otro, int) and not isinstance(otro, bool):
                nombre = next((k for k, i in EstadoAutoclave.map_do.items() if i + 1 == otro),
                              f"DO{otro}")
                return otro, nombre
    opuesta = _salida_opuesta(clave)
    return (EstadoAutoclave.map_do[opuesta] + 1, opuesta) if opuesta is not None else None


# Tanda 27 (A4, revisión): el enlace no aceptó el apagado del sentido contrario
OPUESTA_SIN_APAGAR = "salida_prueba_opuesta_sin_apagar"
_MOTIVO_OPUESTA_SIN_APAGAR = ("No se encendió la salida: no se confirmó el apagado del "
                              "sentido contrario de la puerta")


def _apagar_opuesta(canal: int, nombre: str) -> None:
    """Apaga el sentido contrario y exige que el enlace acepte la orden (True);
    si no, 409 sin encender nada (falla cerrada)."""
    if context.setdo.set_output(canal, False) is not True:
        logger.warning("Modo prueba: el apagado de %s (DO%d) no se confirmó; "
                       "no se enciende el sentido contrario", nombre, canal)
        raise _Rechazo(409, OPUESTA_SIN_APAGAR, _MOTIVO_OPUESTA_SIN_APAGAR)


def _salir_por_inactividad(timer: threading.Timer, generacion: int = -1) -> None:
    global _timer_inactividad
    with _lock_vigilancias:
        if _timer_inactividad is not timer:
            return
        _timer_inactividad = None
    with context.control_loop.bloqueo_maquina():
        if not context.control_loop.test_mode_active or generacion != _generacion_prueba:
            return
        token = _token_modo_prueba
        _salir_modo_prueba()
    sesion = tokens.obtener(token, renovar=False) if token else None
    dueno = tokens.quien_fue(token) if sesion is None else None   # TMG-08
    _auditar("modo_prueba_sale", sesion, usuario=dueno[0] if dueno else "",
             detalle=_detalle_salida_prueba("sin actividad de la sesión (keepalive)"))


def _marcar_actividad_prueba() -> None:
    """Rearma el plazo de inactividad del modo prueba (cada orden y keepalive)."""
    global _timer_inactividad
    with _lock_vigilancias:
        if _timer_inactividad is not None:
            _timer_inactividad.cancel()
        generacion = _generacion_prueba
        timer = threading.Timer(INACTIVIDAD_MODO_PRUEBA_S,
                                lambda: _salir_por_inactividad(timer, generacion))
        timer.daemon = True
        _timer_inactividad = timer
        timer.start()


_requiere_rol_prueba = requiere_rol(ROL_TECNICO, ROL_INGENIERO)


def _rechazar_si_sin_datos_vigentes() -> None:
    """Modo prueba con el enlace caído o con la trama DI vencida: las órdenes
    se darían sobre lecturas viejas (adenda E0/E1, A-8, TMG-05). Mismo código
    de rechazo que las órdenes de puerta con el enlace caído."""
    cl = context.control_loop
    if cl.desconectado is True or cl.datos_vigentes is False:
        raise _Rechazo(409, "sin_conexion_modulo_es",
                       "Sin conexión con el módulo E/S o datos no vigentes")


@router.get("/io/channels")
def io_channels(sesion: Sesion = Depends(_requiere_rol_prueba)):
    """B-ES-2: canales de Entradas / Salidas del equipo (io_enabled) con id
    físico, clave i18n y si la salida es momentánea (D-ES-02, D-ES-03, D-ES-09).
    D8-3.17: solo los canales que declara el perfil de instalación."""
    # Tanda 27 (A4): D-ES-09 se retiró; el campo "momentanea" ya no se publica.
    # El docstring no se toca porque forma parte del OpenAPI fijado (tanda 15).
    perfil = getattr(context, "profile", None)
    salidas = io_names.canales_digitales("DO", profile=perfil)
    for c in salidas:
        canal = EstadoAutoclave.map_do[c["estado_key"]] + 1
        # fuente de vapor que el equipo no usa (E1b / S1): se muestra deshabilitada
        c["bloqueada"] = context.setdo.salida_bloqueada(canal) is True
    return {
        "DI": io_names.canales_digitales("DI", profile=perfil),
        "DO": salidas,
        "temperature": io_names.sensores("temperature", profile=perfil),
        "pressure": io_names.sensores("pressure", profile=perfil),
    }


@router.post("/io/test/enter")
def io_test_enter(sesion: Sesion = Depends(_requiere_rol_prueba)):
    """Activa el modo prueba: pausa la máquina de estados (sin importar la
    fase — PREPARACION, PREPARADO o FALLA) y apaga todas las salidas para
    permitir control manual. Rechazado en CICLO o con
    el paro de emergencia activo. Recuerda la sesión que entró (§5.4).

    El ALL_OFF de enter_test_mode corre con _sm_lock tomado (espera el ACK
    hasta 1 s); es aceptable porque el guard excluye CICLO."""
    global _token_modo_prueba, _generacion_prueba
    with guard_estado(DISTINTO_DE_CICLO_E_HIBERNACION, "/io/test/enter", sesion):
        motivo_config = context.control_loop.bloqueo_configuracion
        if isinstance(motivo_config, str) and motivo_config:
            raise _Rechazo(409, "configuracion_invalida",
                           f"Configuración inválida: {motivo_config}")
        _rechazar_si_sin_datos_vigentes()
        # un logout de esta sesión pudo llegar mientras esta petición esperaba
        if not tokens.existe(sesion.token):
            raise _Rechazo(401, "sesion_invalida", _MOTIVO_SESION_INVALIDA)
        # sin esto, otra sesión le quitaría la propiedad a la que entró
        if (context.control_loop.test_mode_active
                and _token_modo_prueba not in (None, sesion.token)):
            raise _Rechazo(409, "modo_prueba_otra_sesion",
                           "El modo prueba ya está activo en otra sesión")
        ya_activo = context.control_loop.test_mode_active
        ok, reason = context.control_loop.enter_test_mode()
        if not ok:
            raise _Rechazo(409, "modo_prueba_rechazado", reason)
        _token_modo_prueba = sesion.token
        if not ya_activo:     # reentrada de la misma sesión: misma generación
            _generacion_prueba += 1
        _marcar_actividad_prueba()
    _auditar("modo_prueba_entra", sesion)
    return {"ok": True}


# B-ES-8: causas que la UI puede declarar al salir (lista cerrada, §6.5)
_CAUSAS_SALIDA_UI = frozenset({"salida solicitada", "abandono de la sección",
                               "inactividad de la interfaz", "cierre de sesión"})


@router.post("/io/test/exit")
def io_test_exit(sesion: Sesion = Depends(_requiere_rol_prueba),
                 body: dict | None = Body(None)):
    """Sale del modo prueba: apaga todas las salidas y reanuda la máquina de
    estados. 409 si no se estaba en modo prueba o si lo pide otra sesión.
    Comprobación y salida bajo _sm_lock: ninguna orden de encendido ya
    validada puede llegar después del apagado."""
    with guard_estado(frozenset(), "/io/test/exit", sesion):
        if not context.control_loop.test_mode_active:
            raise _Rechazo(409, "modo_prueba_inactivo", "El modo prueba no está activo")
        if _token_modo_prueba != sesion.token:
            raise _Rechazo(409, "modo_prueba_no_dueno",
                           "Solo la sesión que activó el modo prueba puede salir de él")
        confirmado = _salir_modo_prueba()
    causa = body.get("motivo") if isinstance(body, dict) else None
    if causa not in _CAUSAS_SALIDA_UI:
        causa = "salida solicitada"
    _auditar("modo_prueba_sale", sesion, detalle=_detalle_salida_prueba(causa))
    return {"ok": True, "all_off_confirmado": confirmado}


def _en_modo_fabrica() -> bool:
    """3-dic: True solo con context.modo_fabrica() is True; un error, False."""
    try:
        return context.modo_fabrica() is True
    except Exception:
        logger.exception("Modo prueba: no se pudo leer el modo fábrica; "
                         "rigen las protecciones de puerta")
        return False


# canales cerrar_puerta_N cuya orden se invirtió y siguen pulsados (P-ES-8)
_cierres_invertidos: set[int] = set()


def _puerta_con_atrapamiento(canal_cerrar: int, encender: bool):
    """Seguro de atrapamiento en modo prueba (D-ES-16, §6.7). Devuelve
    (puerta, nueva): la puerta cuya orden de cerrar debe invertirse en abrir y
    si es la primera inversión de esta pulsación. Una vez invertida, sigue
    invertida hasta que el usuario suelta (OFF), aunque la señal se libere.
    Interpreta la entrada semántica (NC: 0 = atrapada), no el bit crudo."""
    if not encender:
        _cierres_invertidos.discard(canal_cerrar)
        return None, False
    if _en_modo_fabrica():
        # 3-dic: en FÁBRICA el cierre no se invierte por atrapamiento
        _cierres_invertidos.discard(canal_cerrar)
        return None, False
    for door in (context.doors or []):
        do, di = getattr(door, "do", None), getattr(door, "di", None)
        if not (isinstance(do, dict) and isinstance(di, dict)):
            continue
        if do.get("cerrar") != canal_cerrar or "atrapamiento" not in di or "abrir" not in do:
            continue
        if canal_cerrar in _cierres_invertidos:
            return door, False
        if context.estado.sensores_di.get(di["atrapamiento"]) == 0:
            _cierres_invertidos.add(canal_cerrar)
            return door, True
    return None, False


def _salidas_prueba_bloqueadas() -> dict:
    """S9, revisión ★ SAF-01: {salida: código} que el modo prueba no puede
    encender ahora (ControlLoop.salidas_prueba_bloqueadas). Falla cerrada:
    un error al evaluar o una respuesta que no es dict bloquean todas
    (revisión ★ pasada 2 R2-B1)."""
    try:
        bloqueadas = context.control_loop.salidas_prueba_bloqueadas()
    except Exception:
        logger.exception("Modo prueba: no se pudo evaluar las salidas bloqueadas")
        return salidas_prueba_seguridad.todas()
    if not isinstance(bloqueadas, dict):
        logger.error("Modo prueba: evaluación de salidas bloqueadas inválida; se bloquean todas")
        return salidas_prueba_seguridad.todas()
    return bloqueadas


@router.patch("/io/test/output/{name}")
def io_test_set_output(name: str, body: _OutputSetBody,
                       sesion: Sesion = Depends(_requiere_rol_prueba)):
    """Acciona una salida en modo prueba. Apagar siempre se permite dentro del
    modo prueba; encender exige además ser la sesión dueña y R-02 (§5.4)."""
    # P1 (tanda 7): /io/channels da el nombre del YAML; la posición se busca con
    # la clave de EstadoAutoclave (errata aire_admosferico_camara)
    clave = io_names.clave_estado(name)
    if clave not in EstadoAutoclave.map_do:
        raise HTTPException(status_code=404, detail=f"Output '{name}' no encontrado")
    entidad = f"/io/test/output/{name}"
    if body.momentanea:
        # Tanda 27 (A4): ya no hay salidas momentáneas; se acepta y se ignora
        logger.warning("Modo prueba: 'momentanea' en la orden de %s se ignora "
                       "(todas las salidas son interruptor desde la tanda 27)", name)
    with guard_estado(DISTINTO_DE_CICLO_E_HIBERNACION, entidad, sesion):
        if not context.control_loop.test_mode_active:
            raise _Rechazo(409, "modo_prueba_inactivo", "El modo prueba no está activo")
        if context.estado.get_flag("PARO_EMERGENCIA"):
            raise _Rechazo(409, "paro_emergencia", _motivo_paro("Paro de emergencia activado"))
        _rechazar_si_sin_datos_vigentes()
        if body.value:
            if getattr(context.control_loop, "apagando", False) is True:   # A1
                raise _Rechazo(409, "apagado_en_curso", "El equipo se está apagando")
            # encender solo desde la sesión que está a cargo de la prueba;
            # apagar queda abierto a cualquier sesión de prueba (es lo seguro)
            if _token_modo_prueba != sesion.token:
                raise _Rechazo(409, "modo_prueba_no_dueno",
                               "Solo la sesión que activó el modo prueba puede encender salidas")
            # D-ES-15: en modo prueba se permiten todas las salidas; R-02
            # (presión atmosférica y puertas cerradas) ya no se exige aquí.
            # D8-3.19 (tanda 8): ÚNICA excepción, el aire atmosférico de la
            # cámara: con presión sobre atm + brecha o sin lectura, no se abre.
            if clave == aire_atmosferico_prueba.CLAVE_ESTADO:   # SAF-04: por la clave resuelta
                # presión con la trama AI al día (revisión SAF-01/TMG-01/SEN-01)
                if getattr(context.control_loop, "presion_vigente", False) is not True:
                    permitido, codigo = False, aire_atmosferico_prueba.SIN_PRESION
                else:
                    permitido, codigo = aire_atmosferico_prueba.evaluar(
                        context.estado, context.config_manager,
                        senal_presente=aire_atmosferico_prueba.senal_camara(
                            getattr(context, "units", None),
                            leido_mono=getattr(context.control_loop, "estado_leido_mono", None)))
                if not permitido:
                    raise _Rechazo(409, codigo, aire_atmosferico_prueba.MOTIVOS[codigo])
            # S9 (tanda 9), revisión ★ SAF-01 (DECISIÓN SIN CONFIRMAR): con el
            # estado seguro activo, la recuperación pendiente o la cámara no
            # segura, ni apertura ni desbloqueo de puertas; con el estado
            # seguro, tampoco rápida, chaqueta ni vapor de cámara
            codigo = _salidas_prueba_bloqueadas().get(clave)
            if codigo is not None:
                raise _Rechazo(409, codigo, salidas_prueba_seguridad.MOTIVOS[codigo])
            if clave.startswith("cerrar_puerta_") and _en_modo_fabrica():
                # 3-dic (HAZ-FAB-08): en FÁBRICA el cierre no se invierte; con
                # atrapamiento leído (DI vigentes y entrada en 0) se rechaza
                canal = EstadoAutoclave.map_do[clave] + 1
                cortar = salidas_prueba_seguridad.cierres_a_cortar_fabrica(
                    context.doors, context.estado.sensores_di,
                    getattr(context.control_loop, "datos_vigentes", False) is True)
                if canal in cortar:
                    codigo = salidas_prueba_seguridad.CIERRE_ATRAPAMIENTO
                    raise _Rechazo(409, codigo, salidas_prueba_seguridad.MOTIVOS[codigo])
        # map_do es 0-indexado (posición en el bitstream DO), pero
        # el enlace (EnlaceES.set_output()) espera el número de canal DO físico
        # 1-indexado (DO1..DO32), igual que SetOutput y la fábrica de puertas.
        index = EstadoAutoclave.map_do[clave]
        if body.value and context.setdo.salida_bloqueada(index + 1) is True:
            # E1b: salida de una fuente de vapor que el equipo no tiene; S1 (tanda
            # 2): con generador interno ni DO1 ni DO2 (el generador se controla solo)
            raise _Rechazo(409, "fuente_vapor_no_instalada",
                           "Esta salida de fuente de vapor no la usa este equipo (vapor_source)")
        puerta_atrapada, nueva = _puerta_con_atrapamiento(index + 1, body.value)
        if puerta_atrapada is not None:
            # S9, revisión ★ SAF-01: la inversión de D-ES-16 abriría la puerta;
            # con la apertura bloqueada solo se suelta el cierre
            canales = {EstadoAutoclave.map_do[k] + 1: c
                       for k, c in _salidas_prueba_bloqueadas().items()
                       if k in EstadoAutoclave.map_do}   # SPU-01
            codigo = canales.get(puerta_atrapada.do["abrir"])
            if codigo is not None:
                context.setdo.set_output(index + 1, False)
                raise _Rechazo(409, codigo, salidas_prueba_seguridad.MOTIVOS[codigo])
            # D-ES-16: la orden de cerrar con atrapamiento activo se convierte
            # en abrir (el cierre se apaga antes: mismo orden que el enclavamiento;
            # sin confirmar ese apagado, no se abre y la inversión no queda armada)
            try:
                _apagar_opuesta(index + 1, clave)
            except _Rechazo:
                _cierres_invertidos.discard(index + 1)
                raise
            context.setdo.set_output(puerta_atrapada.do["abrir"], True)
            _marcar_actividad_prueba()
            if nueva:
                _auditar("atrapamiento_orden_invertida", sesion, entidad=name,
                         detalle={"puerta": getattr(puerta_atrapada, "name", None)})
            return {"ok": True, "name": name, "value": False, "invertida": True}
        contraria = _opuesta_de_puerta(clave, index + 1)
        if contraria is not None and clave.startswith("abrir_"):
            # Tanda 27 (A4): con interruptor, la inversión de D-ES-16 ya no
            # termina al soltar el dedo; una orden propia de abrir la da por
            # terminada (si no, el próximo cerrar seguiría abriendo)
            _cierres_invertidos.discard(contraria[0])
        enclavada = None
        if body.value and contraria is not None:
            # Tanda 27 (A4), DECISIÓN SIN CONFIRMAR: el sentido contrario se
            # apaga ANTES de encender este, en la misma orden y bajo el mismo
            # candado (el enlace escribe solo cambios: un OFF ya apagado no
            # genera tráfico). Revisión: sin confirmar ese apagado, 409 y no
            # se enciende este
            opuesta = contraria[1]
            _apagar_opuesta(*contraria)
            enclavada = opuesta
            logger.info("Modo prueba: %s encendida; %s apagada por enclavamiento", clave, opuesta)
        context.setdo.set_output(index + 1, body.value)
        if body.value:
            # R8 (revisión): evidencia de la salida accionada EN ESTE ARRANQUE
            _reasignacion.evidencia_do(clave)
        _marcar_actividad_prueba()
    _auditar("salida_prueba", sesion, entidad=name, valor_nuevo=body.value)
    respuesta = {"ok": True, "name": name, "value": body.value}
    if enclavada is not None:
        respuesta["apagada_por_enclavamiento"] = enclavada
    return respuesta


@router.post("/io/test/keepalive")
def io_test_keepalive(sesion: Sesion = Depends(_requiere_rol_prueba)):
    """P-ES-4: la sesión dueña avisa que sigue ahí; sin avisos (ni órdenes) el
    backend sale solo del modo prueba."""
    with guard_estado(frozenset(), "/io/test/keepalive", sesion):
        if not context.control_loop.test_mode_active:
            raise _Rechazo(409, "modo_prueba_inactivo", "El modo prueba no está activo")
        if _token_modo_prueba != sesion.token:
            raise _Rechazo(409, "modo_prueba_no_dueno",
                           "Solo la sesión que activó el modo prueba puede mantenerlo")
        _marcar_actividad_prueba()
    return {"ok": True}


class _SalidaForzadaBody(BaseModel):
    confirmar: StrictBool = False         # SAF-06: solo el literal JSON true
    motivo: str = ""


@router.post("/io/test/force-exit")
def io_test_force_exit(body: _SalidaForzadaBody,
                       sesion: Sesion = Depends(requiere_rol(ROL_TECNICO, ROL_INGENIERO))):
    """B8 (tanda 4): salida forzada del modo prueba HUÉRFANO. Solo el dueño
    puede dejar el modo prueba; si ese usuario ya no tiene sesión (token vencido
    por inactividad, cierre de sesión, cambio de turno), un INGENIERO con sesión
    puede terminarlo con confirmación explícita (`confirmar: true`). Un técnico
    solo puede si es el mismo usuario dueño (SAF-03 de la revisión: salir es la
    dirección segura); otro técnico, 403. Con el dueño aún en sesión, 409: debe salir él (o esperar a
    que su sesión caduque). Misma salida que la normal: todas las salidas a
    seguro y se reanuda la máquina; un estado seguro en curso sigue su camino.
    Queda en audit_log quién fuerza, a quién se le sacó y por qué."""
    entidad = "/io/test/force-exit"
    if body.confirmar is not True:
        _rechazar(422, "confirmacion_requerida",
                  "Confirme explícitamente la salida forzada del modo prueba", entidad, sesion)
    motivo = (body.motivo or "").strip()[:200] or "modo prueba huérfano"
    with guard_estado(frozenset(), entidad, sesion):
        if not context.control_loop.test_mode_active:
            raise _Rechazo(409, "modo_prueba_inactivo", "El modo prueba no está activo")
        dueno_token = _token_modo_prueba
        if (dueno_token is not None and dueno_token != sesion.token
                and tokens.existe(dueno_token)):
            raise _Rechazo(409, "modo_prueba_dueno_vigente",
                           "El dueño del modo prueba sigue con sesión: debe salir él")
        dueno = tokens.quien_fue(dueno_token)
        if sesion.rol != ROL_INGENIERO and (dueno is None or dueno[0] != sesion.usuario):
            raise _Rechazo(403, "rol_sin_permiso",
                           "Solo un ingeniero o el propio dueño pueden forzar la salida")
        estado_seguro = getattr(getattr(context.control_loop, "estado_seguro", None), "activo", False)
        _salir_modo_prueba()
    _auditar("modo_prueba_salida_forzada", sesion, entidad=entidad,
             valor_anterior={"dueno": dueno[0] if dueno else None,
                             "rol_dueno": dueno[1] if dueno else None},
             detalle={"motivo": motivo, "forzada_por": sesion.usuario,
                      "dueno": dueno[0] if dueno else None,
                      "estado_seguro_activo": estado_seguro is True})
    _auditar("modo_prueba_sale", sesion,
             detalle=_detalle_salida_prueba("salida forzada por ingeniero"))
    return {"ok": True, "dueno": dueno[0] if dueno else None}
