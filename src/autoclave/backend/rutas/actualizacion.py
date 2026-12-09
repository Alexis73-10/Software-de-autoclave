# autoclave/backend/rutas/actualizacion.py
#
# Actualización del software desde una USB (ACT, 2-dic). Solo el ingeniero.
#
#   GET  /system/update  versión instalada, si se puede actualizar desde aquí
#                        y los Setups de la raíz de cada USB con su estado.
#   POST /system/update  {unidad, archivo, clave}: reautenticación, Setup
#                        verificado y copiado al disco local, pedido para el
#                        lanzador y cierre ordenado de «Reiniciar software»
#                        con CODIGO_ACTUALIZAR (rechazado en CICLO, en modo
#                        prueba, con la confirmación del paro pendiente o con
#                        un apagado o reinicio en marcha).
#
# La lógica de archivos vive en core/runtime/actualizacion.py; el lanzador
# (exe_unico.lanzar_actualizacion) abre el Setup. Solo en el ejecutable
# compilado (o con AUTOCLAVE_ACTUALIZACION_REAL=1): desde las pruebas o en
# desarrollo el pedido nunca llega a un Setup.

import logging
import os
import sys
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel

from autoclave import _version as ver
from autoclave.auth.roles import ROL_INGENIERO
from autoclave.backend import reinicio
from autoclave.backend.autenticacion import Sesion
from autoclave.backend.dependencias import (DISTINTO_DE_CICLO, _rechazar, context,
                                            guard_estado, reautenticar, requiere_rol)
from autoclave.backend.rutas import apagado
# mismo descubrimiento de unidades que el respaldo (las pruebas lo parchean)
from autoclave.backend.rutas import respaldo as _respaldo
from autoclave.core.runtime import actualizacion as act
from autoclave.core.runtime import camara_segura
from autoclave.core.runtime import paquete_actualizacion as pa
from autoclave.utils.paths import app_root

logger = logging.getLogger("autoclave.backend.server")

router = APIRouter()

ENTIDAD = "/system/update"
VARIABLE_REAL = "AUTOCLAVE_ACTUALIZACION_REAL"

# Una sola preparación a la vez (la copia puede tardar decenas de segundos)
_lock_preparacion = threading.Lock()


def carpeta_datos() -> Path:
    return app_root() / "data"


def actualizacion_habilitada() -> bool:
    """El Setup solo se abre en el ejecutable compilado (o a propósito con la
    variable): nunca desde las pruebas ni en desarrollo."""
    return bool(getattr(sys, "frozen", False)) or os.environ.get(VARIABLE_REAL) == "1"


def motivo_camara() -> tuple[str, str] | None:
    """SAF-01 (revisión de seguridad): con el software cerrado nada vigila la
    cámara ni muestra NO ABRIR, y el Setup puede tardar minutos; por eso solo
    se actualiza con la cámara segura (mismo criterio que el botón CONFIRMAR
    y «NO ABRIR») y datos vigentes. Falla cerrada: cualquier error cuenta como
    no segura.

    Modo fábrica (3-dic, decisión de Cristian Cubides): en FÁBRICA no se exige
    la cámara segura, porque en el armado suelen faltar sensores y sin ellos la
    cámara nunca es segura. Solo cuenta un True estricto de
    `context.modo_fabrica()`; un error o cualquier otro valor exige la cámara
    segura (ENTREGADO nunca se exime). Siguen rigiendo el rol ingeniero, la
    reautenticación, fuera de ciclo y la firma."""
    if _en_modo_fabrica():
        return None
    try:
        loop = context.control_loop
        vigentes = getattr(loop, "datos_vigentes", False) is True
        if not vigentes:
            return "camara_no_segura", "Sin lecturas vigentes de la cámara"
        segura, motivo = camara_segura.evaluar(
            context.estado, context.config_manager, context.programas_para_seguridad(),
            getattr(context, "profile", None), datos_vigentes=vigentes,
            temp_max_ciclo=context.temp_max_tras_ciclo())
    except Exception:
        logger.exception("Actualización: no se pudo evaluar la cámara; se asume no segura")
        return "camara_no_segura", "No se pudo evaluar la cámara"
    if segura is not True:
        return "camara_no_segura", str(motivo or "Cámara no segura")
    return None


def _en_modo_fabrica() -> bool:
    try:
        fabrica = context.modo_fabrica() is True
    except Exception:
        logger.exception("Actualización: no se pudo leer el modo fábrica; se exige la cámara segura")
        return False
    if fabrica:
        logger.warning("Actualización en modo fábrica: no se exige la cámara segura")
    return fabrica


def _motivo_no_disponible() -> str | None:
    if not actualizacion_habilitada():
        return "solo_equipo_instalado"
    if not reinicio.disponible():
        return "reinicio_no_disponible"
    return None


class _ActualizarBody(BaseModel):
    unidad: str = ""
    archivo: str = ""
    clave: str = ""


@router.get("/system/update")
def get_actualizacion(sesion: Sesion = Depends(requiere_rol(ROL_INGENIERO))):
    instalada = ver.VERSION_SEMVER
    unidades = []
    for u in _respaldo._unidades_usb():
        unidades.append({"ruta": u["ruta"],
                         "candidatos": act.candidatos_en(Path(u["ruta"]), instalada)})
    for u in unidades:   # ASI (8-dic): paquetes firmados de la misma raíz
        u["paquetes"] = pa.candidatos_en(Path(u["ruta"]), instalada)
    camara = motivo_camara()
    return {"instalada": instalada, "version_completa": ver.version_completa(),
            "motivo_no_disponible": _motivo_no_disponible(),
            "camara_no_segura": camara[1] if camara else None, "unidades": unidades,
            "asi": estado_asi()}


@router.post("/system/update", status_code=202)
def post_actualizacion(body: _ActualizarBody = Body(default=_ActualizarBody()),
                       sesion: Sesion = Depends(requiere_rol(ROL_INGENIERO))):
    """Prepara la actualización y cierra el software para abrir el Setup."""
    reautenticar(body.clave or "", sesion, ENTIDAD, origen="actualizacion")
    motivo = _motivo_no_disponible()
    if motivo is not None:
        _rechazar(503, motivo, "La actualización solo se hace desde el equipo instalado",
                  ENTIDAD, sesion)
    # rechazos baratos ANTES de copiar (bloquear_para_reinicio los repite bajo el lock)
    apagado.comprobar_reinicio_disponible(ENTIDAD, sesion)
    with guard_estado(DISTINTO_DE_CICLO, ENTIDAD, sesion):
        pass
    camara = motivo_camara()
    if camara is not None:
        _rechazar(409, camara[0], camara[1], ENTIDAD, sesion)
    if body.unidad not in {u["ruta"] for u in _respaldo._unidades_usb()}:
        _rechazar(404, "usb_no_detectada", "Unidad USB no detectada", ENTIDAD, sesion)
    if not _lock_preparacion.acquire(blocking=False):
        _rechazar(409, "actualizacion_en_curso", "Ya se está preparando una actualización",
                  ENTIDAD, sesion)
    datos = carpeta_datos()
    try:
        instalada = ver.VERSION_SEMVER
        try:
            origen, version, suma = act.validar_candidato(Path(body.unidad), body.archivo,
                                                           instalada)
            copia = act.preparar_copia(origen, suma)
        except act.ErrorActualizacion as e:
            estado_http = 422 if e.codigo in ("archivo_invalido",) else 409
            _rechazar(estado_http, e.codigo, e.detalle or e.codigo, ENTIDAD, sesion)
        try:
            act.escribir_pedido(datos, copia, suma, version, instalada, sesion.usuario)
        except OSError as e:
            _borrar(copia)
            _rechazar(409, "copia_fallida", f"No se pudo escribir el pedido: {e}", ENTIDAD, sesion)

        def deshacer():
            act.borrar_pedido(datos)
            _borrar(copia)

        estado = apagado.bloquear_para_reinicio(ENTIDAD, sesion, deshacer=deshacer,
                                                comprobar=motivo_camara)
        logger.warning("Actualización a %s pedida por %s desde %s", version, sesion.usuario,
                       origen)
        apagado.lanzar_reinicio(
            f"actualización a {version}", estado, sesion, entidad=ENTIDAD,
            detalle={"version_anterior": instalada, "version_nueva": version,
                     "archivo": origen.name, "sha256": suma,
                     "modo_fabrica": _en_modo_fabrica()},
            evento="actualizacion_iniciada", codigo=reinicio.CODIGO_ACTUALIZAR)
        return {"ok": True, "version": version}
    finally:
        _lock_preparacion.release()


def _borrar(ruta: Path) -> None:
    try:
        Path(ruta).unlink()
    except OSError:
        pass


# ── ASI (8-dic): actualización silenciosa con paquete firmado ──────────────
#
#   POST /system/update/paquete   {unidad, archivo, clave}: mismas condiciones
#                                 que arriba; prepara el paquete en un hilo
#                                 (barra de progreso) y, listo, cuenta
#                                 SEGUNDOS_REINICIO y reinicia Windows.
#   POST /system/update/reiniciar-ahora   adelanta el reinicio ya autorizado.
#   GET  /system/update/estado    fase, progreso y segundos (sin sesión: lo
#                                 lee también la pantalla 2; va en /status).
#
# Fases: inactiva → preparando → lista (cuenta regresiva) → reiniciando; o
# error (motivo) si algo falla, sin tocar el programa. Mientras no esté
# inactiva ni en error no se inicia un ciclo (rutas/ciclo.py).

SEGUNDOS_REINICIO = 10      # decisión de Cristian Cubides (8-dic)
_FASES_ACTIVAS = ("preparando", "lista", "reiniciando")
_lock_asi = threading.Lock()
_asi = {"fase": "inactiva", "progreso": 0.0, "version": None, "motivo": None,
        "reinicio_en": None}
_asi_sesion = {"sesion": None, "instalada": None}
_reiniciar_ya = threading.Event()


def estado_asi(reloj=time.monotonic) -> dict:
    with _lock_asi:
        e = dict(_asi)
    restante = None
    if e["fase"] == "lista" and e["reinicio_en"] is not None:
        restante = max(0, int(round(e["reinicio_en"] - reloj())))
    return {"fase": e["fase"], "progreso": round(float(e["progreso"]), 3),
            "version": e["version"], "motivo": e["motivo"], "segundos": restante}


def asi_activa() -> bool:
    with _lock_asi:
        return _asi["fase"] in _FASES_ACTIVAS


def _fijar(**cambios) -> None:
    with _lock_asi:
        _asi.update(cambios)


class _PaqueteBody(BaseModel):
    unidad: str = ""
    archivo: str = ""
    clave: str = ""


@router.get("/system/update/estado")
def get_estado_asi():
    return estado_asi()


@router.post("/system/update/paquete", status_code=202)
def post_paquete(body: _PaqueteBody = Body(default=_PaqueteBody()),
                 sesion: Sesion = Depends(requiere_rol(ROL_INGENIERO))):
    """Prepara el paquete en segundo plano; listo, cuenta y reinicia Windows."""
    reautenticar(body.clave or "", sesion, ENTIDAD, origen="actualizacion")
    motivo = _motivo_no_disponible()
    if motivo is not None:
        _rechazar(503, motivo, "La actualización solo se hace desde el equipo instalado",
                  ENTIDAD, sesion)
    apagado.comprobar_reinicio_disponible(ENTIDAD, sesion)
    with guard_estado(DISTINTO_DE_CICLO, ENTIDAD, sesion):
        pass
    camara = motivo_camara()
    if camara is not None:
        _rechazar(409, camara[0], camara[1], ENTIDAD, sesion)
    if body.unidad not in {u["ruta"] for u in _respaldo._unidades_usb()}:
        _rechazar(404, "usb_no_detectada", "Unidad USB no detectada", ENTIDAD, sesion)
    version = pa.version_de_paquete(body.archivo)
    if not version or Path(body.archivo).name != body.archivo:
        _rechazar(422, "archivo_invalido", "Paquete de actualización no válido", ENTIDAD, sesion)
    with _lock_asi:
        if _asi["fase"] in _FASES_ACTIVAS:
            _rechazar(409, "actualizacion_en_curso", "Ya se está preparando una actualización",
                      ENTIDAD, sesion)
        _asi.update(fase="preparando", progreso=0.0, version=version, motivo=None,
                    reinicio_en=None)
    _reiniciar_ya.clear()
    _asi_sesion.update(sesion=sesion, instalada=ver.VERSION_SEMVER)
    logger.warning("Actualización silenciosa a %s pedida por %s desde %s", version,
                   sesion.usuario, body.unidad)
    threading.Thread(target=_preparar_y_contar, args=(Path(body.unidad), body.archivo),
                     name="ActualizacionPaquete", daemon=True).start()
    return {"ok": True, "version": version, "segundos_reinicio": SEGUNDOS_REINICIO}


@router.post("/system/update/reiniciar-ahora")
def post_reiniciar_ahora():
    """«Reiniciar ahora» de la cuenta regresiva (cualquiera de las dos
    pantallas): solo adelanta un reinicio que el ingeniero ya autorizó."""
    if estado_asi()["fase"] != "lista":
        _rechazar(409, "sin_reinicio_pendiente", "No hay un reinicio pendiente", ENTIDAD, None)
    _reiniciar_ya.set()
    return {"ok": True}


def _preparar_y_contar(raiz: Path, archivo: str, dormir=time.sleep, reloj=time.monotonic) -> None:
    datos = carpeta_datos()
    try:
        m = pa.preparar(raiz, archivo, _asi_sesion["instalada"] or ver.VERSION_SEMVER, datos,
                        progreso=lambda f: _fijar(progreso=max(0.0, min(1.0, float(f)))))
    except pa.ErrorPaquete as e:
        logger.error("Actualización silenciosa: no se preparó el paquete: %s (%s)", e.codigo,
                     e.detalle)
        _fijar(fase="error", motivo=e.codigo)
        return
    except Exception as e:
        logger.exception("Actualización silenciosa: error inesperado al preparar el paquete")
        pa.borrar_preparacion(datos)
        _fijar(fase="error", motivo="error")
        return
    _fijar(fase="lista", progreso=1.0, reinicio_en=reloj() + SEGUNDOS_REINICIO)
    logger.warning("Actualización silenciosa: paquete %s preparado; reinicio en %d s",
                   m["version"], SEGUNDOS_REINICIO)
    while True:
        e = estado_asi(reloj)
        if e["fase"] != "lista":
            return
        if _reiniciar_ya.is_set() or (e["segundos"] is not None and e["segundos"] <= 0):
            break
        dormir(0.2)
    _reiniciar_para_aplicar(m)


def _reiniciar_para_aplicar(manifiesto: dict) -> None:
    """Pedido de aplicación + cierre ordenado con CODIGO_ACTUALIZAR_REINICIAR:
    el lanzador reinicia Windows. Ante un rechazo (ciclo, modo prueba, cámara
    no segura...) se anula todo y la pantalla muestra el motivo."""
    datos = carpeta_datos()
    sesion = _asi_sesion["sesion"]
    instalada = _asi_sesion["instalada"] or ver.VERSION_SEMVER
    _fijar(fase="reiniciando")
    try:
        pa.escribir_pedido_aplicar(datos, manifiesto, instalada,
                                   getattr(sesion, "usuario", "") or "")

        def deshacer():
            pa.borrar_preparacion(datos)

        estado = apagado.bloquear_para_reinicio(ENTIDAD, sesion, deshacer=deshacer,
                                                comprobar=motivo_camara)
        apagado.lanzar_reinicio(
            f"actualización a {manifiesto['version']}", estado, sesion, entidad=ENTIDAD,
            detalle={"version_anterior": instalada, "version_nueva": manifiesto["version"],
                     "metodo": "paquete", "modo_fabrica": _en_modo_fabrica()},
            evento="actualizacion_iniciada", codigo=reinicio.CODIGO_ACTUALIZAR_REINICIAR)
    except Exception as e:
        codigo = getattr(e, "codigo", None)          # RechazoApi
        if not isinstance(codigo, str):
            detalle = getattr(e, "detail", None)      # HTTPException con cuerpo
            codigo = detalle.get("codigo") if isinstance(detalle, dict) else None
        logger.error("Actualización silenciosa: no se pudo reiniciar para aplicarla (%s)",
                     codigo or type(e).__name__)
        pa.borrar_preparacion(datos)
        _fijar(fase="error", motivo=codigo or "reinicio_rechazado")
