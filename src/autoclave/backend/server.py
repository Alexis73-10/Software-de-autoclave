# autoclave/backend/server.py
#
# Aplicación FastAPI del backend: `app`, ciclo de vida, compuerta de arranque,
# manejadores de excepción y registro de las rutas. Punto de entrada:
# autoclave.backend.server:app (backend/main.py).
#
# ORG-12 (tanda 15): las rutas viven en backend/rutas/<área>.py (un APIRouter
# por área) y lo compartido en backend/dependencias.py y backend/rutas/_comun.py;
# aquí solo se registran, en el orden de aparición que tenían en este archivo.

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from autoclave.backend.arranque import retencion
from autoclave.backend.arranque.secuencia import ejecutar_arranque
from autoclave.backend.arranque.sin_bd import BdNoDisponibleError
from autoclave.backend.dependencias import (RechazoApi, _cierre_ordenado_hecho,
    _contexto_operable, _detener_arranque, context, registro_arranque)
from autoclave.backend.rutas import (actualizacion, alarmas, apagado, carga, ciclo, fabrica,
    historial, mantenimiento, parametros_ciclo, programas, puertas, reportes, respaldo, sistema, usuarios)
from autoclave.backend.rutas import laboratorio as rutas_laboratorio
from autoclave.backend.rutas import arranque as rutas_arranque
from autoclave.backend.rutas import io as rutas_io
from autoclave.backend.rutas._comun import _reasignacion
from autoclave.backend.rutas.io import _iniciar_vigilancia_dueno_prueba, _prueba_cancelada_por_paro

# server_reasignacion.py lee estos nombres como `srv.<nombre>` en el momento de
# usarlos (srv = este módulo, por sys.modules): se importan aquí para conservar
# ese contrato sin tocar server_reasignacion.py (ORG-12).
from autoclave.backend.contrasenas import verificar_password  # noqa: F401
from autoclave.backend.dependencias import (CALIBRATION_PATH, _Rechazo,  # noqa: F401
    _auditar, _lock_archivos, _rechazar, guard_estado, intentos_login, requiere_rol)
from autoclave.backend.rutas.usuarios import _bloquear_por_cambio_clave  # noqa: F401
from autoclave.config import load_config  # noqa: F401

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _ciclo_de_vida(_app):
    yield
    # Apagado ordenado del backend (Ctrl+C, SIGTERM de uvicorn): detiene el
    # loop y apaga todas las salidas. Un TerminateProcess de Windows no pasa
    # por aquí; por eso la UI no termina el backend con un ciclo en curso
    # (revisión de la etapa 1 de autenticación, hallazgo B).
    _detener_arranque.set()
    if _cierre_ordenado_hecho.is_set():
        # R11: reiniciar_software ya corrió el cierre ordenado (lazo detenido,
        # ALL_OFF, puerto y base cerrados); otro stop() solo dejaría errores
        logger.info("Backend detenido tras el cierre ordenado del reinicio del software")
        return
    control_loop = getattr(context, "control_loop", None)
    if control_loop is None:
        # el arranque no llegó a construirlo: no hay loop ni orden al módulo E/S
        logger.info("Backend detenido antes de construir el control loop")
        return
    try:
        control_loop.stop()
        logger.info("Backend detenido: control loop parado y salidas apagadas")
    except Exception:
        logger.exception("Error al detener el control loop en el apagado del backend")


app = FastAPI(title="Autoclave Backend", lifespan=_ciclo_de_vida)
_compuerta_arranque = False
_hilo_arranque: threading.Thread | None = None
_lock_hilo_arranque = threading.Lock()
_RUTAS_SIN_COMPUERTA = frozenset({"/arranque", "/ui/activity", "/arranque/interfaz-lista",
                                  "/arranque/iniciar"})   # tanda 26, ARQ-D1

# Tanda 26 (ARQ-D2): GET /arranque publica si el control ya está liberado
if getattr(context, "arranque_liberado", None) is not None:
    registro_arranque.vincular_liberacion(context.arranque_liberado)


def preparar_arranque() -> None:
    """Activa la compuerta 503 (y el rechazo de órdenes con el control
    retenido, tanda 26): llamar antes de abrir el puerto."""
    global _compuerta_arranque
    _compuerta_arranque = True


def iniciar_arranque() -> None:
    """Lanza la secuencia de etapas en su hilo. Tanda 26 (ARQ-D1): la llama
    POST /arranque/iniciar (la UI, por el puerto ya enlazado) o, sin espera
    (AUTOCLAVE_ESPERA_INTERFAZ=0 fuera del compilado), backend/main.py en
    cuanto el puerto escucha. Si el enlace del puerto falla, nunca se abre el
    de E/S. Idempotente y segura entre hilos (dos peticiones a la vez)."""
    global _hilo_arranque
    with _lock_hilo_arranque:
        if _hilo_arranque is not None:
            return
        registro_arranque.marcar_iniciado()
        _hilo_arranque = threading.Thread(
            target=ejecutar_arranque,
            args=(context, registro_arranque),
            kwargs={"al_cancelar_prueba": _prueba_cancelada_por_paro,
                    "al_operable": _contexto_operable.set,
                    "detener": _detener_arranque},
            name="arranque", daemon=True)
        _hilo_arranque.start()
        # SAF-01 (revisión de B7). H5 (revisión ARQ): dentro del lock y solo
        # la primera vez (las siguientes salen arriba): un solo vigilante
        _iniciar_vigilancia_dueno_prueba()
        # LAB (2-dic): trabajador del Software de laboratorio (solo con la
        # configuración habilitada; envía los ciclos pendientes tras un
        # reinicio). Un error aquí nunca detiene el arranque.
        try:
            context.laboratorio.iniciar()
        except Exception:
            logger.exception("Laboratorio: no se pudo iniciar el trabajador")
        # COR (CB-09): consulta mensual de la clave de Brevo para que no se dé
        # de baja por inactividad. Fuera del lazo; un error no detiene nada.
        try:
            from autoclave.services.domain.correo.uso_mensual import UsoMensual
            from autoclave.ui_qml.exportacion import config_correo
            UsoMensual(config_correo.RUTA_EQUIPO.parent / "correo_uso.json",
                       config_correo.leer_clave).iniciar()
        except Exception:
            logger.exception("Correo: no se pudo iniciar la consulta mensual de la clave")


rutas_arranque.fijar_iniciador(iniciar_arranque)


@app.middleware("http")
async def _compuerta_de_arranque(request: Request, call_next):
    # Modo fábrica, Etapa 5: durante el cierre de fabricación toda escritura
    # (inicio de ciclo, modo prueba, puertas, configuración...) se rechaza,
    # salvo la sesión, la actividad de la UI, las alarmas y el apagado
    if fabrica.ruta_bloqueada_por_cierre(request.method, request.url.path):
        return JSONResponse(status_code=409, content={
            "detail": "Cierre de fabricación en curso",
            "codigo": "cierre_en_curso",
        })
    if _compuerta_arranque and request.url.path not in _RUTAS_SIN_COMPUERTA:
        if not _contexto_operable.is_set():
            fallido = registro_arranque.fallo_bloqueante
            return JSONResponse(status_code=503, content={
                "detail": "Arranque fallido" if fallido else "Arranque en curso",
                "codigo": "arranque_fallido" if fallido else "arranque_en_curso",
            })
        # Tanda 26 (ARQ-D2): con el control retenido, una orden que acabaría
        # encendiendo una salida (puertas, inicio de ciclo, modo prueba,
        # confirmación de estado seguro, reconocer falla) se rechaza: no queda
        # diferida para ejecutarse al liberar. Lecturas, sesión, configuración
        # y el apagado del equipo siguen disponibles.
        # Falla cerrada: solo un evento fijado de verdad cuenta como liberado
        liberado = getattr(context, "arranque_liberado", None)
        if (retencion.ruta_actuadora(request.method, request.url.path)
                and (liberado is None or liberado.is_set() is not True)):
            return JSONResponse(status_code=409, content={
                "detail": "Arranque en curso: el equipo aún no está liberado",
                "codigo": "arranque_retenido",
            })
    return await call_next(request)


@app.exception_handler(BdNoDisponibleError)
def _responder_sin_bd(_request: Request, _e: BdNoDisponibleError):
    # PROVISIONAL hasta el modo sin BD (§7 de planeacion_arranque_y_modo_sin_bd.md)
    return JSONResponse(status_code=503, content={
        "detail": "Base de datos no disponible", "codigo": "sin_base_de_datos"})


@app.exception_handler(RechazoApi)
def _responder_rechazo(_request: Request, r: RechazoApi):
    return JSONResponse(status_code=r.status, headers=r.headers,
                        content={"detail": r.motivo, "codigo": r.codigo, **r.extra})


# Solo lo usa server_reasignacion.py (srv._estado_seguro_en_marcha).
def _estado_seguro_en_marcha() -> bool:
    """True si el protocolo de estado seguro está ACTUANDO sobre las válvulas.
    Pausado por un paro, esperando la confirmación del operador o sin datos de
    el módulo E/S no mueve nada: el equipo ya está quieto y se puede apagar (A1)."""
    es = context.control_loop.estado_seguro
    if getattr(es, "activo", False) is not True:
        return False
    if context.estado.get_flag("PARO_EMERGENCIA"):
        return False
    if getattr(es, "requiere_confirmacion", False) is True:
        return False
    return getattr(context.control_loop, "datos_vigentes", False) is True


# ORG-12: cada área entra en el orden de su primera ruta y, dentro de cada
# router, en el orden original. El orden global cambia (también el de `paths`
# en /openapi.json), pero ninguna URL coincide con dos rutas del mismo método,
# así que cada petición la atiende la misma ruta que antes;
# tests/test_t15_rutas_equivalentes.py lo comprueba.
app.include_router(sistema.router)
app.include_router(rutas_arranque.router)   # tanda 26: POST /arranque/iniciar
app.include_router(usuarios.router)
app.include_router(rutas_io.router)
app.include_router(ciclo.router)
app.include_router(mantenimiento.router)
app.include_router(reportes.router)
app.include_router(respaldo.router)
app.include_router(historial.router)
app.include_router(apagado.router)
app.include_router(alarmas.router)
app.include_router(puertas.router)
app.include_router(parametros_ciclo.router)
app.include_router(programas.router)
app.include_router(carga.router)       # RCB-08: catálogo de carga
app.include_router(fabrica.router)     # modo fábrica, Etapa 5: cierre de fabricación
app.include_router(actualizacion.router)   # ACT (2-dic): actualización desde la USB
app.include_router(rutas_laboratorio.router)   # LAB (2-dic): Software de laboratorio

# ── R8 (tanda 8, D8-5.12): Opciones avanzadas = reasignación de E/S ───────────
# Sus rutas viven en server_reasignacion.py; se registran aquí, al final, con
# todo lo de este módulo ya definido (las usa). El módulo se carga en
# rutas/_comun.py (lo usan también io y respaldo).
_reasignacion.registrar(app)
