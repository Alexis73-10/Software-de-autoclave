# autoclave/services/ui/ui_service_backend.py

import threading
import logging
import time
import requests

logger = logging.getLogger(__name__)

# Servicio del proceso (el último creado; app.py crea uno por ventana). Lo
# leen los controladores QML que se crean desde QML y no reciben el servicio
# por constructor (Opciones › Entradas/Salidas, AJUSTES 2026-11-02).
_servicio_activo = None


def servicio_activo():
    """UIServiceBackend del proceso, o None si aún no hay ninguno."""
    return _servicio_activo


def instalar_servicio(servicio) -> None:
    """Fija el servicio del proceso (pruebas); None lo quita."""
    global _servicio_activo
    _servicio_activo = servicio


# T30-01: rechazo del último POST /cycle/start, por hilo (cada envío corre en
# su propio hilo de trabajo; las dos ventanas no se pisan)
_rechazo_inicio = threading.local()
# Tanda 31 (ENT-03/04): último rechazo de POST /cycle/acknowledge, por hilo
_rechazo_ack = threading.local()

# D8-2.15 (tanda 8): rechazo de DESPEJAR (POST /alarms/{clave}/acknowledge)
# por código HTTP → clave del catálogo i18n. 409: el enlace con el módulo E/S no
# ha vuelto (T2-b de la tanda 7); 404: la alarma ya no está activa.
_MOTIVO_DESPEJAR = {
    409: "notificaciones.despejar_sin_enlace",
    404: "notificaciones.despejar_no_activa",
}

# Apagar equipo sin respuesta del backend (TMG-02 de T7): no es un rechazo
APAGADO_INCIERTO = ("Sin respuesta del controlador: el apagado puede estar en curso. "
                    "Espere antes de volver a intentarlo.")


class UIServiceBackend:
    """
    Servicio de UI que mantiene un cache del estado del backend.
    Las peticiones HTTP se hacen en un hilo de fondo para no bloquear
    el hilo principal de Tkinter.
    """

    # Intervalo de polling para /status (sensores en tiempo real)
    _STATUS_INTERVAL = 0.2   # 200 ms
    # /global_params y /cycle cambian raramente; se refrescan cada N ciclos de status
    _STATIC_EVERY    = 25    # cada 25 × 200 ms = 5 s

    def __init__(self, backend_client):
        self.backend   = backend_client
        self._lock     = threading.Lock()
        self._cache    = {}
        self._config   = {}
        self._cycle    = {}
        self.connected = False
        self._t_status = None        # monotonic de llegada del último /status
        self._t_envio_status = None  # monotonic de envío de la petición de ese /status

        # Hilo de actualización en segundo plano
        self._stop   = threading.Event()
        # Fuerza un refresh inmediato de _fetch_static() (en vez de esperar
        # hasta 5s) — usado por select_cycle() para que el cambio de ciclo
        # optimista en la UI no sea revertido por el cache viejo.
        self._force_static = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        instalar_servicio(self)

    # ==============================
    # HILO DE FONDO
    # ==============================

    def _loop(self):
        _counter = 0
        while not self._stop.is_set():
            self._fetch_status()
            if _counter == 0 or self._force_static.is_set():
                self._fetch_static()
                self._force_static.clear()
            _counter = (_counter + 1) % self._STATIC_EVERY
            self._stop.wait(self._STATUS_INTERVAL)

    def _fetch_status(self):
        """Obtiene /status (sensores, estado, fases) — alta frecuencia."""
        # Instante de ENVÍO: un /status pedido antes de una orden (modo prueba,
        # salida) no la refleja aunque llegue después (AJUSTES 2026-11-02)
        t_envio = time.monotonic()
        try:
            cache = self.backend.get_status()
            with self._lock:
                self._cache    = cache
                self.connected = True
                self._t_status = time.monotonic()
                self._t_envio_status = t_envio
        except Exception as e:
            with self._lock:
                self.connected = False
            logger.warning("⚠️ Backend no disponible: %s", e)

    def _fetch_static(self):
        """Obtiene /global_params y /cycle — baja frecuencia."""
        try:
            config = self.backend.get_config()
            cycle  = self.backend.get_cycle()
            with self._lock:
                self._config = config
                self._cycle  = cycle
        except Exception as e:
            logger.debug("_fetch_static error: %s", e)

    def update(self):
        """Compatibilidad: el hilo de fondo ya actualiza el cache."""
        pass

    def stop(self):
        """Detiene el hilo de fondo. Llamar al cerrar la aplicación."""
        self._stop.set()
        if servicio_activo() is self:
            instalar_servicio(None)

    # ==============================
    # LECTURA THREAD-SAFE DEL CACHE
    # ==============================

    def status_vigente(self):
        """(último /status, conectado, segundos desde que llegó o None,
        monotonic del envío de su petición o None). Solo lectura del caché, sin
        red; el dict no se modifica en sitio (cada consulta lo reemplaza
        entero), así que no debe mutarse."""
        with self._lock:
            t = self._t_status
            return (self._cache, self.connected,
                    None if t is None else time.monotonic() - t, self._t_envio_status)

    # ==============================
    # SENSORES
    # ==============================

    def get_sensores_temp(self):
        with self._lock:
            temp = self._cache.get("sensors", {}).get("temperature", {})
        return {
            "temp_camara":  temp.get("camara"),
            "temp_ref":     temp.get("ref"),
        }

    def get_sensores_pres(self):
        with self._lock:
            pres = self._cache.get("sensors", {}).get("pressure", {})
        return {
            "pres_camara":  pres.get("camara"),
            "pres_chaqueta":pres.get("chaqueta"),
        }

    # ==============================
    # ALARMAS
    # ==============================

    def get_alarmas(self):
        with self._lock:
            return list(self._cache.get("alarms", []))

    # ==============================
    # ESTADO GLOBAL
    # ==============================

    def get_estado_global(self):
        with self._lock:
            return self._cache.get("machine_state", "DESCONOCIDO")

    def get_inactividad_ui(self):
        """Segundos sin actividad en ninguna pantalla QML (reloj del backend),
        o None si nadie ha tocado desde que arrancó el backend. Standby simultáneo."""
        with self._lock:
            return self._cache.get("ui_inactividad_s")

    # ==============================
    # PUERTAS
    # ==============================

    def get_estado_puerta(self, nombre_puerta):
        with self._lock:
            return self._cache.get("doors", {}).get(nombre_puerta)

    def get_estado_flag(self, flag):
        with self._lock:
            return self._cache.get("sensors", {}).get("flags", {}).get(flag)

    # ==============================
    # CONFIGURACION
    # ==============================

    def get_config(self):
        with self._lock:
            return dict(self._config)

    def get_config_param(self, name):
        """
        Retorna el valor del parámetro global.
        Desenvuelve automáticamente la estructura {"value": x, "type": ...}
        que devuelve el endpoint /global_params.
        """
        with self._lock:
            val = self._config.get(name)
        if isinstance(val, dict) and "value" in val:
            return val["value"]
        return val

    # ==============================
    # CICLO ACTUAL
    # ==============================

    def get_cycle(self):
        with self._lock:
            return dict(self._cycle)

    def get_cycle_param(self, param):
        with self._lock:
            return self._cycle.get(param)

    # ==============================
    # ACCIONES DE CICLO
    # ==============================

    def start_cycle(self, confirmar_sin_registro: bool = False, operador_id: int | None = None,
                    carga: dict | None = None, laboratorio: dict | None = None) -> bool:
        """Envía POST /cycle/start. Retorna True si tuvo éxito. Sin base de
        datos (T8) el backend exige `confirmar_sin_registro` en cada ciclo.
        T30-01: `operador_id` = operador elegido sin sesión. El rechazo HTTP
        (estado, cuerpo JSON) queda en `ultimo_rechazo_inicio()`, por hilo."""
        _rechazo_inicio.valor = None
        try:
            # O1 (tanda 3): con sesión abierta en esta ventana, su token identifica al
            # operador del ciclo; sin sesión, el operador elegido (T30-01)
            from autoclave.cliente.session_manager import SessionManager
            token = SessionManager.token()
            extra = {"headers": {"Authorization": f"Bearer {token}"}} if token else {}
            cuerpo = {}
            if confirmar_sin_registro:
                cuerpo["confirmar_sin_registro"] = True
            if operador_id is not None:
                cuerpo["operador_id"] = operador_id
            # RCB-04.1: la carga va en el mismo inicio (nunca en una ruta aparte)
            if carga is not None:
                cuerpo["carga"] = carga
            # LAB (2-dic): unidades del Software de laboratorio, mismo inicio
            if laboratorio is not None:
                cuerpo["laboratorio"] = laboratorio
            if cuerpo:
                self.backend.post(path="/cycle/start", body=cuerpo, **extra)
            else:
                self.backend.post(path="/cycle/start", **extra)
            return True
        except Exception as e:
            respuesta = getattr(e, "response", None)
            if respuesta is not None:
                try:
                    datos = respuesta.json()
                except Exception:
                    datos = {}
                _rechazo_inicio.valor = (respuesta.status_code, datos if isinstance(datos, dict) else {})
            logger.warning("start_cycle error: %s", e)
            return False

    def ultimo_rechazo_inicio(self):
        """T30-01: (estado HTTP, cuerpo) del último start_cycle rechazado en
        este hilo; None si fue aceptado o no hubo respuesta HTTP."""
        return getattr(_rechazo_inicio, "valor", None)

    def operadores_activos(self):
        """T30-01: [{"id", "nombre"}] de GET /operadores?activos=true, o None
        si no se pudo leer (falla cerrada: quien llama no inicia)."""
        try:
            r = self.backend.get("/operadores?activos=true")
            filas = r.get("operadores") if isinstance(r, dict) else None
            if not isinstance(filas, list):
                return None
            return [{"id": o["id"], "nombre": o["nombre"]} for o in filas
                    if isinstance(o, dict) and isinstance(o.get("id"), int)
                    and not isinstance(o.get("id"), bool)
                    and isinstance(o.get("nombre"), str) and o["nombre"].strip()
                    and o.get("activo", True) is not False]
        except Exception as e:
            logger.warning("operadores_activos error: %s", e)
            return None

    def abort_cycle(self):
        """Envía POST /cycle/abort. Si tuvo éxito devuelve la respuesta (dict,
        siempre verdadera; D8-2.15: `pendiente` = cancelación en espera de los
        datos del módulo E/S); si no, False. FC-12 (tanda 21): con sesión abierta
        en esta ventana, su token identifica a quien cancela; sin sesión la
        cancelación va igual (no pide credencial, plan §10)."""
        try:
            from autoclave.cliente.session_manager import SessionManager
            token = SessionManager.token()
            extra = {"headers": {"Authorization": f"Bearer {token}"}} if token else {}
            r = self.backend.post(path="/cycle/abort", **extra)
            return r if isinstance(r, dict) and r else {"ok": True}
        except Exception as e:
            logger.warning("abort_cycle error: %s", e)
            return False

    def acknowledge_cycle(self, forzar: bool = False, clave: str | None = None) -> bool:
        """Envía POST /cycle/acknowledge. Retorna True si tuvo éxito.

        Tanda 31 (ENT-03/04): `forzar=True` con `clave` pide la confirmación
        forzada (solo ingeniero con sesión en esta ventana; la contraseña no se
        registra). El rechazo HTTP (estado, cuerpo JSON: p. ej. 409
        `camara_no_entregada` con `detail`, `motivo_textos` y `entrega`) queda
        en `ultimo_rechazo_ack()`, por hilo."""
        _rechazo_ack.valor = None
        try:
            from autoclave.cliente.session_manager import SessionManager
            token = SessionManager.token()
            extra = {"headers": {"Authorization": f"Bearer {token}"}} if token else {}
            if forzar:
                self.backend.post(path="/cycle/acknowledge",
                                  body={"forzar": True, "clave": clave or ""}, **extra)
            else:
                self.backend.post(path="/cycle/acknowledge", **extra)
            return True
        except Exception as e:
            respuesta = getattr(e, "response", None)
            if respuesta is not None:
                try:
                    datos = respuesta.json()
                except Exception:
                    datos = {}
                _rechazo_ack.valor = (respuesta.status_code, datos if isinstance(datos, dict) else {})
            # sin el texto de la excepción: nunca la contraseña
            logger.warning("acknowledge_cycle error: %s", type(e).__name__)
            return False

    def ultimo_rechazo_ack(self):
        """Tanda 31: (estado HTTP, cuerpo) del último acknowledge_cycle
        rechazado en este hilo; None si fue aceptado o no hubo respuesta HTTP."""
        return getattr(_rechazo_ack, "valor", None)

    def get_campo(self, clave, defecto=None):
        """Campo de primer nivel de /status (caché), o `defecto`."""
        with self._lock:
            return self._cache.get(clave, defecto)

    def confirmar_estado_seguro(self) -> bool:
        """POST /safe-state/confirm (fin de ciclo §15.2). True si lo aceptó."""
        try:
            self.backend.post(path="/safe-state/confirm")
            return True
        except Exception as e:
            logger.warning("confirmar_estado_seguro error: %s", e)
            return False

    def reiniciar_actualizacion(self) -> bool:
        """ASI (9-dic): «Reiniciar ahora» de la cuenta regresiva de la
        actualización (POST /system/update/reiniciar-ahora). True si lo aceptó."""
        try:
            self.backend.post(path="/system/update/reiniciar-ahora")
            return True
        except Exception as e:
            logger.warning("reiniciar_actualizacion error: %s", e)
            return False

    def reconocer_alarma(self, clave: str, usuario: str) -> tuple[bool, str]:
        """POST /alarms/{clave}/acknowledge (P-5, tanda 6: despeje manual de
        COM-02/COM-03). (ok, motivo del rechazo). D8-2.15 (tanda 8): el motivo
        es una clave del catálogo i18n (la QML la traduce), nunca el texto de
        la excepción HTTP."""
        from urllib.parse import quote
        try:
            self.backend.post(path=f"/alarms/{quote(clave, safe='')}/acknowledge",
                              body={"usuario": usuario})
            return True, ""
        except Exception as e:
            logger.warning("reconocer_alarma error: %s", e)
            # TMG-10 / SAF-05 de la revisión S2b: sin respuesta a tiempo no se
            # sabe si el backend la despejó
            if isinstance(e, requests.Timeout):
                return False, "notificaciones.despejar_sin_confirmacion"
            estado_http = getattr(getattr(e, "response", None), "status_code", None)
            return False, _MOTIVO_DESPEJAR.get(estado_http, "notificaciones.despejar_rechazado"
                                               if estado_http is not None
                                               else "notificaciones.despejar_sin_respuesta")

    def apagar_equipo(self, ventana: str) -> tuple[bool, str]:
        """POST /system/shutdown (fin de ciclo §16). (ok, motivo del rechazo)."""
        try:
            # TMG-02 de T7: la petición espera el lock de la máquina y la
            # bitácora; con 0.8 s se mostraba "falló" mientras se apagaba
            self.backend.post(path="/system/shutdown", body={"ventana": ventana}, timeout=10.0)
            return True, ""
        except Exception as e:
            respuesta = getattr(e, "response", None)
            if respuesta is None:
                # sin respuesta HTTP no se sabe si el backend lo aceptó
                logger.warning("apagar_equipo sin respuesta: %s", e)
                return False, APAGADO_INCIERTO
            motivo = ""
            try:
                # SAF-02 de T7: RechazoApi responde {"detail", "codigo"}
                motivo = str(respuesta.json().get("detail", "") or "")
            except Exception:
                motivo = ""
            logger.warning("apagar_equipo rechazado: %s", motivo or e)
            return False, motivo or str(e)

    def estado_apagado(self) -> dict | None:
        """GET /system/shutdown/estado (D8-3.21). None sin respuesta (el
        backend ya se detuvo o Windows se está apagando)."""
        try:
            r = self.backend.get(path="/system/shutdown/estado")
            return r if isinstance(r, dict) else None
        except Exception as e:
            logger.debug("estado_apagado sin respuesta: %s", e)
            return None

    def reset_fault(self) -> bool:
        """Envía POST /fault/reset para salir del estado FALLA. Retorna True si tuvo éxito."""
        try:
            self.backend.post(path="/fault/reset")
            return True
        except Exception as e:
            logger.warning("reset_fault error: %s", e)
            return False

    def reset_outputs(self) -> bool:
        """Apaga todas las salidas digitales. Llamar al cerrar la aplicación."""
        return self.reset_outputs_al_cerrar() == "apagado"

    def reset_outputs_al_cerrar(self) -> str:
        """POST /outputs/reset al cerrar. Devuelve "apagado" si el backend apagó
        las salidas, "ciclo" si lo rechazó con 409 por un ciclo en curso (no se
        debe terminar el backend: mataría el ciclo sin apagar nada) y "error"
        en cualquier otro caso (p. ej. backend inaccesible)."""
        try:
            self.backend.post(path="/outputs/reset")
            return "apagado"
        except requests.HTTPError as e:
            if getattr(e.response, "status_code", None) == 409:
                logger.warning("reset_outputs rechazado: ciclo en curso")
                return "ciclo"
            logger.warning("reset_outputs error: %s", e)
            return "error"
        except Exception as e:
            logger.warning("reset_outputs error: %s", e)
            return "error"

    # ==============================
    # SELECCIÓN DE CICLO ACTIVO
    # ==============================

    def refrescar_cache(self) -> None:
        """Pide un refresco inmediato de /cycle y /global_params (no espera al
        siguiente sondeo estático). Lo usa el selector de ciclo de Preciclo (B6)
        tras un POST /cycle/select propio, para ver el nombre nuevo enseguida."""
        self._force_static.set()

    def select_cycle(self, cycle_id: str) -> tuple[bool, str]:
        """Cambia el ciclo activo. Retorna (ok, motivo — vacío si ok).

        Al tener éxito, dispara un refresh inmediato de /cycle y
        /global_params (en vez de esperar hasta 5s al próximo ciclo de
        _fetch_static) para que el nombre optimista ya pintado en la UI no
        sea revertido por el cache viejo poco después."""
        try:
            self.backend.post(path="/cycle/select", body={"cycle_id": cycle_id})
            self._force_static.set()
            return True, ""
        except requests.HTTPError as e:
            try:
                detail = e.response.json().get("detail", str(e))
            except Exception:
                detail = str(e)
            return False, detail
        except requests.RequestException as e:
            return False, f"No se pudo contactar al backend: {e}"
        except Exception as e:
            return False, f"Error inesperado: {e}"
