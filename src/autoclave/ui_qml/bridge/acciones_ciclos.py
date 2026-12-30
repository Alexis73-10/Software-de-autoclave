# ui_qml/bridge/acciones_ciclos.py
#
# Acciones de impresión y correo del Menú Principal, fuera del hilo de la GUI,
# sobre ciclos del Historial y sobre el resumen por periodo de Reportes:
#   - Imprimir: POST /cycle/history/print; el backend los encola en la impresora
#     térmica (lo rechaza con 409 durante un ciclo y con 503 si Windows no
#     reporta la impresora lista: desconectada, sin papel, no instalada o error).
#   - Enviar por correo: por cada ciclo pide GET /cycle/history/{id}/ticket y
#     /graph, arma un PDF con la gráfica y el ticket (exportacion/pdf_ciclo.py) y
#     lo envía por la API de Brevo (COR, 3-dic; exportacion/correo.py y
#     services/domain/correo/brevo.py) con el remitente de
#     exportacion/config_correo.py (un PDF, o varios en un ZIP).
#   - Resumen por periodo: POST /report/summary/print (mismas reglas que la
#     reimpresión) o GET /report/summary -> PDF (exportacion/pdf_resumen.py) -> correo.
#   - Reporte consolidado de un periodo: resumen + /cycle/list + ticket y curva de
#     cada ciclo -> un solo PDF (exportacion/pdf_consolidado.py) -> correo, con el
#     avance en `progreso` mientras trabaja.
# Las gráficas de los PDF llevan las consignas de esterilización (domain/consignas.py).
# Una acción a la vez (`ocupado`); el resultado llega por accionTerminada(éxito,
# mensaje) para que la pantalla lo muestre.
# C2 (tanda 7): `destino` puede traer varias direcciones separadas por coma
# (las guardadas y/o una escrita a mano). Todas se validan antes de enviar;
# "Enviado" solo con 201 y messageId de Brevo (COR, CB-07; el envío es uno
# solo para todos) y cada intento queda en la bitácora del backend (POST
# /email/sent) con las direcciones, el resultado y el message_id, nunca la
# clave. Una
# dirección escrita a mano NO se guarda: los destinatarios guardados siguen
# siendo de admin e ingeniero (OPCIONES › Conectividad).

import logging
import tempfile
from datetime import date, timedelta
import threading
from pathlib import Path

import requests
from PySide6.QtCore import Property, QObject, Signal, Slot

from autoclave import i18n
from autoclave.cliente.backend_client import BackendClient
from autoclave.cliente.session_manager import SessionManager
from autoclave.core.runtime.progreso_ciclo import FASES_UI
from autoclave.core.runtime import alarmas_i18n
from autoclave.installation.identidad import identidad_de_ciclo, rotulo_serial_especifika
from autoclave.installation.modelo import desglosar_modelo
from autoclave.services.domain.correo import brevo
from autoclave.services.domain.logging import ticket_formatter
from autoclave.services.domain.logging.ticket_formatter import format_ticket
from autoclave.ui_qml.domain import registro_carga as dominio_carga
from autoclave.ui_qml.domain.alarmas_ciclo import seccion_alarmas
from autoclave.ui_qml.domain import informes_correo
from autoclave.utils import periodos
from autoclave.ui_qml.domain import reporte_resumen
from autoclave.ui_qml.domain.consignas import consigna_esterilizacion
from autoclave.ui_qml.domain import resumen_sistema as dominio
from autoclave.ui_qml.domain.ciclo_en_curso import AcumuladorGrafica
from autoclave.ui_qml.domain.fin_de_ciclo import con_codigo_visible
from autoclave.ui_qml.exportacion import config_correo, correo
from autoclave.ui_qml.exportacion import unidades_pdf
from autoclave.ui_qml.exportacion.textos import textos_ciclo

# tope de ciclos del consolidado (el adjunto sigue sujeto al tope de Brevo, COR)
MAX_CICLOS_CONSOLIDADO = 200
# C2: todos los guardados (config_correo_equipo.MAX_DESTINATARIOS = 10) más uno a mano
MAX_DESTINOS_ENVIO = 11

logger = logging.getLogger(__name__)


def texto_empresa(modelo, serie, idioma: str | None = None,
                  serial_especifika: str | None = None) -> str:
    """Línea de empresa de la cabecera del PDF. E2 (tanda 8; D8-0 y D8-3.23):
    si el modelo sigue la regla "SPK-SAT …", se agregan la familia
    ("Hospitalario"/"Laboratorio"), la capacidad y el tipo de carga, deducidos
    del nombre guardado; un modelo anterior queda como antes."""
    # Automatización: modelo y serie originales de un equipo ajeno; no se dice que
    # Especifika lo fabricó, y el serial Especifika se agrega
    clave = "exportacion.empresa_automatizacion" if serial_especifika else "exportacion.empresa"
    texto = i18n.t(clave, idioma, modelo=modelo or "", serie=serie or "")
    if serial_especifika:
        texto += f" · {rotulo_serial_especifika(idioma)}: {serial_especifika}"
    datos = desglosar_modelo(modelo)
    if datos is None:
        return texto
    return texto + " · " + i18n.t(
        "exportacion.equipo_pdf", idioma,
        clase=i18n.t("equipo.clase_" + datos["clase"], idioma),
        capacidad=datos["capacidad_litros"],
        carga=i18n.t("exportacion.carga_" + datos["tipo_carga"], idioma))


def mensaje_resultado(codigo: str) -> str:
    """CB-07: aviso al operador para un código de brevo.CODIGOS."""
    if codigo not in brevo.CODIGOS or codigo == brevo.ENVIADO:
        codigo = brevo.PROVEEDOR
    return i18n.t("correo_brevo.error_" + codigo)


def _en_hilo(tarea) -> None:
    threading.Thread(target=tarea, daemon=True, name="acciones-ciclos").start()


def _es_no_conforme(ciclo) -> bool:
    """P4 (tanda 16, D-14.4): el ciclo guardado quedó NO CONFORME (campo
    no_conforme del backend o, en su defecto, su avisos_ticket)."""
    if not isinstance(ciclo, dict):
        return False
    return ciclo.get("no_conforme") is True or ticket_formatter.ciclo_no_conforme(ciclo)


def _numero(c) -> str:
    try:
        return f"{int(c.get('numero_ciclo')):06d}"
    except (TypeError, ValueError, AttributeError):
        return dominio.SIN_DATO


def _observaciones_cuerpo(ciclos) -> list[str]:
    """FC-08 (tanda 21): una línea por observación de Referencia sin lectura
    de cada ciclo («Ciclo NNNNNN: Observación: ...»). Nunca lanza."""
    lineas = []
    try:
        p = _presentacion_vigente()
        for c in ciclos or []:
            if not isinstance(c, dict):
                continue
            for o in ticket_formatter.ciclo_observaciones(c):
                lineas.append(i18n.t("exportacion.cuerpo_observacion", numero=_numero(c),
                                     linea=ticket_formatter.linea_observacion(o, p)))
    except Exception:
        logger.exception("correo: no se pudieron armar las observaciones")
    return lineas


# COR (D6): resultado real en el asunto, con el texto de pantalla y ticket.
# Nunca «aprobado», «conforme» ni «apto» (DR-H01): un ciclo NO CONFORME
# registrado antes de la tanda 21 sale con su propio texto («referencia sin
# verificar»), y el aviso completo va en el cuerpo.
MAX_CICLOS_ASUNTO = 5


def resultado_visible(ciclo) -> str:
    if _es_no_conforme(ciclo):
        return i18n.t("exportacion.resultado_asunto_no_conforme")
    clave = str((ciclo or {}).get("resultado") or "").lower()
    if clave in ("completado", "fallo", "cancelado"):
        return i18n.t("menu.resultado_" + clave)
    if clave == "interrumpido":
        return i18n.t("exportacion.resultado_interrumpido")
    return i18n.t("exportacion.resultado_sin_dato")


def asunto_ciclos(ciclos, serie: str) -> str:
    """«Ciclo 000123 Completado - SN260001» o, con varios, «Ciclos 000123
    Completado, 000124 Fallo - SN260001» (los primeros MAX_CICLOS_ASUNTO y
    «y N más»)."""
    partes = [f"{_numero(c)} {resultado_visible(c)}" for c in ciclos[:MAX_CICLOS_ASUNTO]]
    texto = ", ".join(partes)
    if len(ciclos) > MAX_CICLOS_ASUNTO:
        texto += " " + i18n.t("exportacion.asunto_mas", n=len(ciclos) - MAX_CICLOS_ASUNTO)
    clave = "exportacion.asunto_ciclo" if len(ciclos) == 1 else "exportacion.asunto_ciclos"
    return i18n.t(clave, ciclos=texto, serie=serie or "-")


def cuerpo_ciclos(ciclos) -> str:
    """CB-06: cuerpo breve con programa, fecha y resultado de cada ciclo."""
    lineas = [i18n.t("exportacion.cuerpo")]
    for c in ciclos:
        p = dominio.ciclo_presentable({
            "id": c.get("id"), "numero_ciclo": c.get("numero_ciclo"),
            "fecha_inicio": c.get("fecha_inicio"), "fecha_fin": c.get("fecha_fin"),
            "programa_nombre": c.get("nombre_ciclo"), "resultado": c.get("resultado")})
        lineas.append(i18n.t("exportacion.cuerpo_linea_ciclo", numero=_numero(c),
                             programa=c.get("nombre_ciclo") or dominio.SIN_DATO,
                             fecha=f"{p['fecha']} {p['hora']}", resultado=resultado_visible(c)))
    return "\n".join(lineas)


def _marcar_no_conforme(asunto: str, cuerpo: str, ciclos) -> tuple[str, str]:
    """P4 (D-14.4): con algún ciclo NO CONFORME (registrado antes de la tanda
    21), el cuerpo nombra esos ciclos (el asunto no cambia: COR, D6). FC-08 (tanda 21):
    las observaciones de Referencia sin lectura van al cuerpo, una por línea.
    Sin nada de eso, asunto y cuerpo quedan igual."""
    numeros = [_numero(c) for c in ciclos or [] if _es_no_conforme(c)]
    observaciones = _observaciones_cuerpo(ciclos)
    if observaciones:
        cuerpo = cuerpo + "\n\n" + "\n".join(observaciones)
    # RCB-07.1: lote de cada ciclo con carga y, si no terminó COMPLETADO, el
    # aviso de carga no estéril (la lista completa va en el PDF adjunto)
    try:
        cargas = dominio_carga.lineas_cuerpo_correo(ciclos, i18n.t)
    except Exception:
        logger.exception("correo: no se pudieron armar las líneas de la carga")
        cargas = []
    if cargas:
        cuerpo = cuerpo + "\n\n" + "\n".join(cargas)
    if not numeros:
        return asunto, cuerpo
    cuerpo = cuerpo + "\n\n" + i18n.t("exportacion.cuerpo_no_conforme", ciclos=", ".join(numeros))
    # COR (D6, DR-H01): el asunto no lleva «conforme»; el aviso va en el cuerpo
    return asunto, cuerpo


def _presentacion_vigente() -> "ticket_formatter.Presentacion":
    """I4 (tanda 6): idioma de la UI y unidades del singleton Unidades (que
    sigue a GET /units). Ante cualquier error, español en °C y kPa."""
    try:
        from autoclave.ui_qml.bridge.unidades_qml import instancia
        p = ticket_formatter.Presentacion(i18n.idioma(), instancia.temperatura,
                                          instancia.presion, instancia._p_atm)
        from autoclave.core.runtime import unidades as u
        u.validar(p.temperatura, p.presion)
        return p
    except Exception:
        return ticket_formatter.Presentacion()


def _generar_pdf(*args) -> None:
    # importación diferida: QtGui solo hace falta al enviar
    from autoclave.ui_qml.exportacion.pdf_ciclo import generar_pdf
    generar_pdf(*args)


def _capturar_detalle(datos, ruta, idioma) -> bool:
    # RAC-01: perezoso, como los PDF (no importa el módulo hasta usarlo)
    from autoclave.ui_qml.exportacion.captura_detalle import capturar
    return capturar(datos, ruta, idioma)


def _generar_pdf_listado(*args) -> None:
    from autoclave.ui_qml.exportacion.pdf_listado import generar_pdf_listado
    generar_pdf_listado(*args)


def _generar_pdf_resumen(*args) -> None:
    from autoclave.ui_qml.exportacion.pdf_resumen import generar_pdf_resumen
    generar_pdf_resumen(*args)


def _generar_pdf_consolidado(*args, **kwargs) -> list:
    from autoclave.ui_qml.exportacion.pdf_consolidado import generar_pdf_consolidado
    return generar_pdf_consolidado(*args, **kwargs)


class _ErrorConMensaje(Exception):
    """Fallo ya traducido al mensaje que verá el usuario."""


class AccionesCiclos(QObject):
    ocupadoChanged = Signal()
    correoChanged = Signal()
    accionTerminada = Signal(bool, str)
    progresoChanged = Signal()
    _terminado = Signal(bool, str)          # emitidas desde el hilo de trabajo
    _avance = Signal(str)

    def __init__(self, backend_client, parent=None, cargar_config=config_correo.cargar,
                 ejecutar=_en_hilo, generar_pdf=_generar_pdf, enviar=correo.enviar,
                 generar_pdf_resumen=_generar_pdf_resumen,
                 generar_pdf_consolidado=_generar_pdf_consolidado,
                 presentacion=_presentacion_vigente,
                 sesion_activa=lambda: SessionManager.is_authenticated(),
                 capturar_detalle=_capturar_detalle, generar_pdf_listado=_generar_pdf_listado,
                 backend_sesion=None, rol_actual=lambda: SessionManager.current_role()):
        super().__init__(parent)
        # RAC-03/RAC-04: bitácora e informe de fallos, solo ingeniero o admin;
        # sus lecturas y su registro van con el token de la sesión
        self._generar_pdf_listado = generar_pdf_listado
        self._rol_actual = rol_actual
        self._backend_sesion = backend_sesion or BackendClient(
            getattr(backend_client, "base_url", "http://127.0.0.1:8000"),
            token_provider=SessionManager.token)
        # RAC-01: imagen de la vista del ciclo (primera página del PDF del correo)
        self._capturar_detalle = capturar_detalle
        self._presentacion = presentacion
        # REP-13 (DR-H08): sin sesión solo se envía a los guardados
        self._sesion_activa = sesion_activa
        self._backend = backend_client
        self._cargar_config = cargar_config
        self._ejecutar = ejecutar
        self._generar_pdf = generar_pdf
        self._generar_pdf_resumen = generar_pdf_resumen
        self._generar_pdf_consolidado = generar_pdf_consolidado
        self._progreso = ""
        self._enviar = enviar
        self._ocupado = False
        self._config = cargar_config()
        self._terminado.connect(self._al_terminar)
        self._avance.connect(self._fijar_progreso)

    # ── estado ───────────────────────────────────────────────────────────

    @Property(bool, notify=ocupadoChanged)
    def ocupado(self) -> bool:
        return self._ocupado

    @Property(str, notify=progresoChanged)
    def progreso(self) -> str:
        """Avance de la acción en curso ("Preparando ciclo 3 de 40…"); "" si no hay."""
        return self._progreso

    def _fijar_progreso(self, texto: str) -> None:
        if texto != self._progreso:
            self._progreso = texto
            self.progresoChanged.emit()

    @Property(bool, notify=correoChanged)
    def correoConfigurado(self) -> bool:
        return self._config.configurado

    @Property("QVariantList", notify=correoChanged)
    def destinos(self) -> list:
        """Destinos por defecto: [{nombre, correo}]."""
        return self._config.destinos

    @Slot()
    def actualizarCorreo(self) -> None:
        """Relee la configuración (al abrir la ventana: se edita a mano por ahora)."""
        self._config = self._cargar_config()
        self.correoChanged.emit()

    def _empezar(self, tarea) -> bool:
        if self._ocupado:
            return False
        self._ocupado = True
        self.ocupadoChanged.emit()

        def envoltura():
            try:
                exito, mensaje = tarea()
            except _ErrorConMensaje as e:
                exito, mensaje = False, str(e)
            except Exception:
                logger.exception("Acción sobre ciclos fallida")
                exito, mensaje = False, i18n.t("exportacion.error_envio")
            self._terminado.emit(exito, mensaje)

        self._ejecutar(envoltura)
        return True

    def _al_terminar(self, exito: bool, mensaje: str) -> None:
        self._fijar_progreso("")
        self._ocupado = False
        self.ocupadoChanged.emit()
        self.accionTerminada.emit(exito, mensaje)

    # ── imprimir ─────────────────────────────────────────────────────────

    @Slot("QVariantList")
    def imprimir(self, ids: list) -> None:
        ids = [int(i) for i in ids]
        if not ids:
            return

        def tarea():
            r = self._post_impresion("/cycle/history/print", {"ids": ids})
            return True, i18n.t("exportacion.impreso", n=r.get("impresos", len(ids)))

        self._empezar(tarea)

    @Slot(str, str)
    def imprimirResumen(self, periodo: str, fecha: str) -> None:
        """Resumen del periodo de calendario que contiene `fecha` (ISO)."""
        def tarea():
            self._post_impresion("/report/summary/print", {"periodo": periodo, "fecha": fecha})
            return True, i18n.t("exportacion.impreso_resumen")

        self._empezar(tarea)

    def _post_impresion(self, ruta: str, cuerpo: dict) -> dict:
        """POST de impresión con sus errores traducidos al aviso de la pantalla."""
        try:
            return self._backend.post(ruta, cuerpo)
        except requests.HTTPError as e:
            codigo = getattr(e.response, "status_code", None)
            if codigo == 409:
                raise _ErrorConMensaje(i18n.t("exportacion.imprimir_en_ciclo"))
            if codigo == 503:
                raise _ErrorConMensaje(self._mensaje_impresora(e.response))
            raise _ErrorConMensaje(i18n.t("exportacion.imprimir_error"))
        except Exception as e:
            logger.debug("impresión no disponible: %s", e)
            raise _ErrorConMensaje(i18n.t("exportacion.imprimir_error"))

    def _mensaje_impresora(self, respuesta) -> str:
        """Aviso del estado de la impresora que devolvió el backend (503)."""
        try:
            estado = respuesta.json()["detail"]["impresora"]
        except Exception:
            estado = "error"
        if estado not in ("desconectada", "sin_papel", "no_instalada"):
            estado = "error"
        return i18n.t("exportacion.impresora_" + estado)

    # ── enviar por correo ────────────────────────────────────────────────

    @Slot("QVariantList", str)
    def enviarCorreo(self, ids: list, destino: str) -> None:
        ids = [int(i) for i in ids]
        if not ids:
            return
        config = self._config

        def tarea():
            destinos = self._validar_envio(config, destino)
            pdfs, ciclos = self._pdfs(ids)
            serie = identidad_de_ciclo(ciclos[0])["serie"] or ""
            asunto, cuerpo = _marcar_no_conforme(
                asunto_ciclos(ciclos, serie),
                cuerpo_ciclos(ciclos), ciclos)
            r = self._enviar_mensaje(config, destinos, asunto, cuerpo,
                                     correo.adjunto(pdfs, i18n.t("exportacion.nombre_zip")),
                                     tipo="ciclos", ciclos=ids, serie=serie)
            return self._resultado(r, "exportacion.enviado", destinos, n=len(ids))

        self._empezar(tarea)

    @Slot(str, str, str)
    def enviarResumen(self, periodo: str, fecha: str, destino: str) -> None:
        """PDF del resumen del periodo que contiene `fecha` (ISO), por correo."""
        config = self._config

        def tarea():
            destinos = self._validar_envio(config, destino)
            try:
                r = self._backend.get("/report/summary", params={"periodo": periodo, "fecha": fecha})
            except Exception as e:
                logger.debug("resumen del periodo no disponible: %s", e)
                raise _ErrorConMensaje(i18n.t("exportacion.error_datos"))
            desde, hasta = r.get("desde", ""), r.get("hasta", "")
            texto_periodo = i18n.t("exportacion.periodo_resumen",
                                   desde=dominio.formatear_fecha(desde),
                                   hasta=dominio.formatear_fecha(hasta))
            nombre = f"resumen_{desde}_{hasta}.pdf"
            with tempfile.TemporaryDirectory() as carpeta:
                ruta = Path(carpeta) / nombre
                self._generar_pdf_resumen(ruta, {
                    "empresa": texto_empresa(r.get("modelo"), r.get("serie"),
                                             serial_especifika=r.get("serial_especifika")),
                    "titulo": i18n.t("exportacion.titulo_resumen"),
                    "periodo": texto_periodo,
                    "resumen": reporte_resumen.presentable(r),
                }, dict(i18n.valor("reportes")))
                contenido = ruta.read_bytes()
            envio = self._enviar_mensaje(config, destinos,
                                         i18n.t("exportacion.asunto_resumen",
                                                serie=r.get("serie") or "", periodo=texto_periodo),
                                         i18n.t("exportacion.cuerpo_resumen"),
                                         (nombre, contenido, "pdf"), tipo="resumen",
                                         serie=r.get("serie") or "")
            return self._resultado(envio, "exportacion.enviado_resumen", destinos)

        self._empezar(tarea)

    @Slot(str, str, str)
    def enviarConsolidado(self, periodo: str, fecha: str, destino: str) -> None:
        """Un solo PDF con el resumen, el índice y las páginas de cada ciclo del
        periodo que contiene `fecha` (ISO), por correo."""
        config = self._config

        def tarea():
            destinos = self._validar_envio(config, destino)
            try:
                r = self._backend.get("/report/summary", params={"periodo": periodo, "fecha": fecha})
            except Exception as e:
                logger.debug("resumen del periodo no disponible: %s", e)
                raise _ErrorConMensaje(i18n.t("exportacion.error_datos"))
            total = (r.get("totales") or {}).get("total", 0)
            if not total:
                raise _ErrorConMensaje(i18n.t("exportacion.consolidado_vacio"))
            if total > MAX_CICLOS_CONSOLIDADO:
                raise _ErrorConMensaje(i18n.t("exportacion.consolidado_demasiados", n=total,
                                              maximo=MAX_CICLOS_CONSOLIDADO))
            try:
                lista = self._backend.get("/cycle/list", params={
                    "periodo": periodo, "terminados": "false", "fecha": fecha,
                    "limite": MAX_CICLOS_CONSOLIDADO})
            except Exception as e:
                logger.debug("listado del periodo no disponible: %s", e)
                raise _ErrorConMensaje(i18n.t("exportacion.error_datos"))
            filas = list(reversed(lista.get("ciclos") or []))   # el más antiguo primero
            # ENT-11 (tanda 31): sin los ciclos aún no cerrados (sin fecha de fin)
            filas = [f for f in filas if f.get("fecha_fin")]
            ciclos = []
            for i, fila in enumerate(filas, start=1):
                self._avance.emit(i18n.t("exportacion.preparando", i=i, n=len(filas)))
                c = self._datos_ciclo(fila["id"])
                p = dominio.ciclo_presentable(fila)
                c["indice"] = [f"{c['ciclo']['numero_ciclo']:06d}", p["fecha"], p["hora"],
                               " · ".join(x for x in (p["programa"], p["programa_nombre"])
                                          if x != dominio.SIN_DATO) or dominio.SIN_DATO,
                               dict(c["datos"]["campos"])[i18n.t("exportacion.resultado")]]
                ciclos.append(c)

            desde, hasta = r.get("desde", ""), r.get("hasta", "")
            texto_periodo = i18n.t("exportacion.periodo_resumen",
                                   desde=dominio.formatear_fecha(desde),
                                   hasta=dominio.formatear_fecha(hasta))
            portada = {
                "empresa": texto_empresa(r.get("modelo"), r.get("serie"),
                                             serial_especifika=r.get("serial_especifika")),
                "titulo": i18n.t("exportacion.titulo_consolidado"),
                "periodo": texto_periodo,
                "resumen": reporte_resumen.presentable(r),
            }
            nombre = f"consolidado_{desde}_{hasta}.pdf"
            with tempfile.TemporaryDirectory() as carpeta:
                ruta = Path(carpeta) / nombre
                self._generar_pdf_consolidado(
                    ruta, portada, ciclos, i18n.catalogo(),
                    progreso=lambda f: self._avance.emit(
                        i18n.t("exportacion.generando", porcentaje=round(100 * f))))
                contenido = ruta.read_bytes()
            self._avance.emit(i18n.t("menu.enviando"))
            asunto, cuerpo = _marcar_no_conforme(
                i18n.t("exportacion.asunto_consolidado",
                       serie=r.get("serie") or "", periodo=texto_periodo),
                i18n.t("exportacion.cuerpo_consolidado"), [c["ciclo"] for c in ciclos])
            envio = self._enviar_mensaje(config, destinos, asunto, cuerpo,
                                         (nombre, contenido, "pdf"), tipo="consolidado",
                                         serie=r.get("serie") or "")
            return self._resultado(envio, "exportacion.enviado_consolidado", destinos, n=len(ciclos))

        self._empezar(tarea)

    # ── RAC-03/RAC-04: bitácora e informe de fallos (solo guardados) ─────
    @Slot(bool, result=bool)
    def puedeEnviarInformes(self, sesion_activa: bool = True) -> bool:
        """Ingeniero o admin con sesión iniciada. `sesion_activa` solo obliga
        a QML a reevaluar el enlace al iniciar o cerrar sesión."""
        if not sesion_activa:
            return False
        try:
            return informes_correo.rol_permite_informes(self._rol_actual())
        except Exception:
            return False

    def _destinos_guardados(self, config) -> list[str]:
        """Solo los destinatarios guardados (RAC-03/04: no se escribe a mano)."""
        destinos = [str(d.get("correo", "")).strip() for d in (config.destinos or [])
                    if isinstance(d, dict) and d.get("correo")]
        if not config.configurado:
            raise _ErrorConMensaje(i18n.t("exportacion.correo_no_configurado"))
        if not destinos:
            raise _ErrorConMensaje(i18n.t("reportes.destino_sin_guardados"))
        return destinos[:MAX_DESTINOS_ENVIO]

    def _exigir_rol(self) -> None:
        if not self.puedeEnviarInformes(self._hay_sesion()):
            raise _ErrorConMensaje(i18n.t("informes_correo.sin_permiso"))

    def _identidad_equipo(self) -> dict:
        """Modelo, serie y serial Especifika del equipo (GET /report/summary)
        para la línea de empresa; {} si no responde (el PDF sale sin ellos)."""
        try:
            r = self._backend.get("/report/summary", params={"periodo": "dia"})
            return r if isinstance(r, dict) else {}
        except Exception:
            return {}

    @Slot(str, str, str, str, str, str)
    def enviarBitacora(self, desde: str, hasta: str, usuario: str, categoria: str,
                       texto_usuario: str, texto_categoria: str) -> None:
        """RAC-03: PDF de la bitácora con los filtros de la pantalla (fechas
        AAAA-MM-DD; hasta inclusivo), a los destinatarios guardados, solo
        ingeniero o admin; el envío queda en la bitácora (correo_enviado o
        correo_fallido con tipo «bitacora»)."""
        config = self._config

        def tarea():
            self._exigir_rol()
            destinos = self._destinos_guardados(config)
            filas, truncado = self._filas_bitacora(desde, hasta, usuario, categoria)
            ident = self._identidad_equipo()
            serie = ident.get("serie") or ""
            filtros = {"desde": dominio.formatear_fecha(desde) if desde else "",
                       "hasta": dominio.formatear_fecha(hasta) if hasta else "",
                       "usuario": texto_usuario if usuario else "",
                       "categoria": texto_categoria if categoria else ""}
            documento = informes_correo.documento_bitacora(
                filas, filtros, texto_empresa(ident.get("modelo"), serie,
                                              serial_especifika=ident.get("serial_especifika")),
                truncado, i18n.t)
            nombre = f"bitacora_{desde or 'inicio'}_{hasta or 'hoy'}.pdf"
            contenido = self._pdf_listado(nombre, documento)
            alcance = f"{desde or '-'}..{hasta or '-'} usuario={usuario or '*'} tipo={categoria or '*'}"
            r = self._enviar_mensaje(config, destinos,
                                     i18n.t("informes_correo.asunto_bitacora", serie=serie or "-"),
                                     i18n.t("informes_correo.cuerpo_bitacora", n=len(filas)),
                                     (nombre, contenido, "pdf"), tipo="bitacora", serie=serie,
                                     alcance=alcance, filas=len(filas))
            return self._resultado(r, "informes_correo.enviado_bitacora", destinos)

        self._empezar(tarea)

    def _filas_bitacora(self, desde: str, hasta: str, usuario: str, categoria: str):
        """Todas las filas de GET /audit_log con esos filtros (páginas de 100)
        hasta MAX_FILAS_BITACORA; (filas, truncado)."""
        filas: list = []
        pagina, paginas = 1, 1
        tope = informes_correo.MAX_FILAS_BITACORA
        while pagina <= paginas and len(filas) < tope:
            params = {"pagina": pagina, "por_pagina": 100}
            for clave, valor in (("desde", desde), ("hasta", hasta), ("usuario", usuario),
                                 ("categoria", categoria)):
                if valor:
                    params[clave] = valor
            try:
                r = self._backend_sesion.get("/audit_log", params=params)
            except Exception as e:
                logger.debug("bitácora no disponible: %s", type(e).__name__)
                raise _ErrorConMensaje(i18n.t("exportacion.error_datos"))
            if not isinstance(r, dict) or not isinstance(r.get("filas"), list):
                raise _ErrorConMensaje(i18n.t("exportacion.error_datos"))
            filas += [f for f in r["filas"] if isinstance(f, dict)]
            paginas = max(1, int(r.get("paginas") or 1))
            pagina += 1
        truncado = len(filas) > tope or pagina <= paginas
        return filas[:tope], truncado

    @Slot(str, str)
    def enviarInformeFallos(self, periodo: str, fecha: str) -> None:
        """RAC-04: informe de fallos del equipo del periodo de Reportes (alarmas
        y fallos del periodo y ciclos que no terminaron COMPLETADO), en PDF, a
        los destinatarios guardados, solo ingeniero o admin; el envío queda en
        la bitácora (tipo «informe_fallos»)."""
        config = self._config

        def tarea():
            self._exigir_rol()
            destinos = self._destinos_guardados(config)
            try:
                dia = date.fromisoformat(fecha)
                inicio, fin = periodos.rango(periodo, dia)
                alarmas = self._backend_sesion.get("/alarms/history", params={
                    "desde": inicio.isoformat(), "hasta": fin.isoformat(),
                    "limite": informes_correo.MAX_ALARMAS_INFORME}).get("alarmas")
                lista = self._backend_sesion.get("/cycle/list", params={
                    "periodo": periodo, "fecha": fecha, "limite": 2000})
            except Exception as e:
                logger.debug("datos del informe de fallos no disponibles: %s", type(e).__name__)
                raise _ErrorConMensaje(i18n.t("exportacion.error_datos"))
            alarmas = alarmas if isinstance(alarmas, list) else []
            # aparecida < fin: el límite superior de la ruta es inclusivo
            alarmas = [a for a in alarmas if isinstance(a, dict)
                       and str(a.get("aparecida") or "") < fin.isoformat()]
            ciclos = lista.get("ciclos") if isinstance(lista, dict) else []
            ultimo = fin - timedelta(days=1)
            rotulo = i18n.t("exportacion.periodo_resumen", desde=dominio.formatear_fecha(
                inicio.isoformat()), hasta=dominio.formatear_fecha(ultimo.isoformat()))
            ident = self._identidad_equipo()
            serie = ident.get("serie") or ""
            documento = informes_correo.documento_fallos(
                alarmas, ciclos, rotulo,
                texto_empresa(ident.get("modelo"), serie,
                              serial_especifika=ident.get("serial_especifika")),
                len(alarmas) >= informes_correo.MAX_ALARMAS_INFORME, i18n.idioma(), i18n.t)
            nombre = f"informe_fallos_{inicio.isoformat()}_{ultimo.isoformat()}.pdf"
            contenido = self._pdf_listado(nombre, documento)
            r = self._enviar_mensaje(config, destinos,
                                     i18n.t("informes_correo.asunto_fallos", serie=serie or "-",
                                            periodo=rotulo),
                                     i18n.t("informes_correo.cuerpo_fallos", periodo=rotulo,
                                            n=len(alarmas)),
                                     (nombre, contenido, "pdf"), tipo="informe_fallos",
                                     serie=serie, alcance=f"{periodo} {inicio}..{ultimo}",
                                     filas=len(alarmas))
            return self._resultado(r, "informes_correo.enviado_fallos", destinos)

        self._empezar(tarea)

    def _pdf_listado(self, nombre: str, documento: dict) -> bytes:
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / nombre
            self._generar_pdf_listado(ruta, documento)
            return ruta.read_bytes()

    def _validar_envio(self, config, destino) -> list[str]:
        """Direcciones del envío ("a@x.com,b@y.com" o lista), todas con formato
        válido; si una no lo tiene, no se envía a ninguna y el aviso la nombra."""
        destinos = correo.separar_destinos(destino)
        if destinos and not self._hay_sesion():
            # REP-13 (DR-H08): la pantalla no ofrece escribir una dirección sin
            # sesión; si llega una, se ignora y solo quedan las guardadas
            manuales = self._manuales(config, destinos)
            if manuales:
                logger.warning("Envío sin sesión: se ignoran %d dirección(es) escrita(s) a mano",
                               len(manuales))
                destinos = [d for d in destinos if d not in manuales]
                if not destinos:
                    raise _ErrorConMensaje(i18n.t("reportes.destino_inicie_sesion"))
        if not destinos or len(destinos) > MAX_DESTINOS_ENVIO:
            raise _ErrorConMensaje(i18n.t("exportacion.correo_invalido"))
        invalidas = [d for d in destinos if not config_correo.correo_valido(d)]
        if invalidas:
            raise _ErrorConMensaje(i18n.t("correo_c2.direccion_invalida",
                                          correo=", ".join(invalidas)))
        if not config.configurado:
            raise _ErrorConMensaje(i18n.t("exportacion.correo_no_configurado"))
        return destinos

    def _enviar_mensaje(self, config, destinos: list, asunto: str, cuerpo: str, archivo,
                        tipo: str, ciclos=None, serie: str = "", alcance: str | None = None,
                        filas: int | None = None) -> "brevo.Resultado":
        """Envía por Brevo (COR) y registra el intento. «Enviado» solo con
        201 y messageId; cualquier otro código lanza su aviso (CB-07)."""
        cuerpo = correo.con_aviso(cuerpo, i18n.t("exportacion.aviso_automatico",
                                                 serie=serie or "-"))
        mensaje = correo.armar_mensaje(destinos, asunto, cuerpo, archivo)
        registro = {"tipo": tipo, "destinatarios": list(destinos),
                    "manuales": self._manuales(config, destinos), "ciclos": list(ciclos or [])}
        if alcance is not None:
            registro["alcance"] = str(alcance)[:200]
        if filas is not None:
            registro["filas"] = int(filas)
        if correo.adjunto_excede(mensaje):
            r = brevo.Resultado(brevo.ADJUNTO_GRANDE)
        else:
            try:
                r = self._enviar(config, mensaje)
            except Exception as e:
                # solo el tipo: nunca el cuerpo ni la clave
                logger.warning("Envío de correo fallido (%s)", type(e).__name__)
                r = brevo.Resultado(brevo.SIN_RED)
        if not isinstance(r, brevo.Resultado):
            r = brevo.Resultado(brevo.PROVEEDOR)
        self._auditar_envio({**registro, "resultado": r.codigo,
                             "message_id": r.message_id or None})
        if not r.enviado:
            raise _ErrorConMensaje(mensaje_resultado(r.codigo))
        return r

    @staticmethod
    def _resultado(r, clave: str, destinos=(), **kw) -> tuple[bool, str]:
        return True, i18n.t(clave, destino=", ".join(destinos), **kw)

    def _hay_sesion(self) -> bool:
        """Sesión de esta ventana; ante un error, sin sesión (falla cerrado)."""
        try:
            return bool(self._sesion_activa())
        except Exception:
            logger.exception("No se pudo consultar la sesión para el envío de correo")
            return False

    @staticmethod
    def _manuales(config, destinos: list) -> list:
        """Las direcciones del envío que no están entre las guardadas."""
        guardados = {str(d.get("correo", "")).lower() for d in (config.destinos or [])
                     if isinstance(d, dict)}
        return [d for d in destinos if d.lower() not in guardados]

    def _auditar_envio(self, registro: dict) -> None:
        """Bitácora del intento en el backend. Si el backend no responde, el
        resultado del envío no cambia (queda en el log de texto). RAC-03/04:
        la bitácora y el informe de fallos se registran con el token de la
        sesión (quién lo envió)."""
        cliente = (self._backend_sesion if registro.get("tipo") in ("bitacora", "informe_fallos")
                   else self._backend)
        try:
            cliente.post("/email/sent", registro)
        except Exception as e:
            logger.warning("Envío de correo sin registro en la bitácora (%s): %s -> %s",
                           type(e).__name__, registro.get("destinatarios"),
                           registro.get("resultado"))

    def _pdfs(self, ids: list) -> tuple[list, list]:
        """[(nombre, bytes)] de cada ciclo y sus datos, en el orden pedido."""
        pdfs, ciclos = [], []
        with tempfile.TemporaryDirectory() as carpeta:
            for ciclo_id in ids:
                c = self._datos_ciclo(ciclo_id)
                nombre = f"ciclo_{c['ciclo']['numero_ciclo']:06d}.pdf"
                ruta = Path(carpeta) / nombre
                # RAC-01: primera página con la vista del ciclo como en
                # pantalla; si la captura falla, el PDF sale como antes
                captura = Path(carpeta) / f"vista_{c['ciclo']['numero_ciclo']:06d}.png"
                if self._capturar_vista(c, captura):
                    c["datos"]["captura"] = str(captura)
                self._generar_pdf(ruta, c["datos"], c["ticket"], c["grafica"], c["fases"],
                                  self._textos_pdf(c), c["consigna"])
                pdfs.append((nombre, ruta.read_bytes()))
                ciclos.append(c["ciclo"])
        return pdfs, ciclos

    def _capturar_vista(self, c: dict, ruta: Path) -> bool:
        """RAC-01: imagen de la vista del ciclo del Historial (mismos textos,
        curva sin convertir y carga que DetalleCiclo); nunca lanza."""
        try:
            from autoclave.ui_qml.exportacion.captura_detalle import datos_captura
            ciclo = c["ciclo"]
            carga = dominio_carga.seccion_carga(ciclo.get("carga"), ciclo.get("resultado"),
                                                ciclo.get("operador"))
            datos = datos_captura(ciclo, c.get("grafica_vista"), c.get("fases"), carga,
                                  c["datos"].get("terminacion"))
            p = c.get("presentacion")
            return bool(self._capturar_detalle(datos, ruta, getattr(p, "idioma", None)
                                               or i18n.idioma()))
        except Exception:
            logger.exception("No se pudo capturar la vista del ciclo")
            return False

    def _datos_ciclo(self, ciclo_id: int) -> dict:
        """Lo que necesitan las páginas de un ciclo: {ciclo, datos, ticket,
        grafica, fases, consigna} (GET /cycle/history/{id}/ticket y /graph)."""
        try:
            ticket = self._backend.get(f"/cycle/history/{ciclo_id}/ticket")
            grafica = self._backend.get(f"/cycle/history/{ciclo_id}/graph")
        except Exception as e:
            logger.debug("datos del ciclo %s no disponibles: %s", ciclo_id, e)
            raise _ErrorConMensaje(i18n.t("exportacion.error_datos"))
        ciclo = ticket["ciclo"]
        # ENT-11 (tanda 31): un ciclo sin fecha de fin (resultado sin entrega
        # de la cámara) aún no tiene el ticket cerrado: no se exporta
        if not ciclo.get("fecha_fin"):
            raise _ErrorConMensaje(i18n.t("manejo_ciclos.en_ciclo"))
        p = self._presentacion()             # una vez por ciclo: ticket, gráfica y datos iguales
        acumulador = AcumuladorGrafica()
        acumulador.incorporar(grafica)
        datos_grafica = acumulador.datos()
        fases = acumulador.inicios_de_fase(FASES_UI)
        t_fin = datos_grafica["t_min"][-1] if datos_grafica["t_min"] else 0.0
        # MFG (1.1): minuto del fallo o la cancelación; la consigna termina ahí
        terminacion = acumulador.terminacion(ciclo.get("resultado"))
        consigna = consigna_esterilizacion(ciclo.get("temp_esterilizacion"), fases, t_fin,
                                           terminacion.get("min"))
        return {
            "ciclo": ciclo,
            "datos": {**self._datos_pdf(ciclo, p), "terminacion": terminacion},
            "ticket": format_ticket(ciclo, ticket["lecturas"], p),
            # I4 (tanda 6): gráfica y consigna en las unidades vigentes
            "grafica": unidades_pdf.grafica(datos_grafica, p.temperatura, p.presion, p.p_atm),
            "fases": fases,
            # RAC-01: la curva tal como la dibuja el Historial (sin convertir)
            "grafica_vista": datos_grafica,
            "consigna": unidades_pdf.consigna(consigna, p.temperatura, p.presion, p.p_atm),
            "presentacion": p,
        }

    @staticmethod
    def _textos_pdf(c: dict) -> dict:
        """Rótulos del PDF de un ciclo, con los ejes en sus unidades."""
        p = c.get("presentacion") or ticket_formatter.Presentacion()
        return unidades_pdf.textos_ejes(textos_ciclo(i18n.catalogo()), p.temperatura, p.presion)

    def _datos_pdf(self, ciclo: dict, p=None) -> dict:
        p = p or ticket_formatter.Presentacion()
        fila = dominio.ciclo_presentable({
            "id": ciclo.get("id"), "numero_ciclo": ciclo.get("numero_ciclo"),
            "fecha_inicio": ciclo.get("fecha_inicio"), "fecha_fin": ciclo.get("fecha_fin"),
            "programa_nombre": ciclo.get("nombre_ciclo"), "resultado": ciclo.get("resultado")})
        clave = fila["resultado"]
        resultado = i18n.t("menu.resultado_" + clave.lower()) if clave else dominio.SIN_DATO
        if fila["resultado_detalle"]:
            resultado += f" ({fila['resultado_detalle']})"
        # P4 (tanda 16, D-14.4): NO CONFORME delante del resultado técnico
        if _es_no_conforme(ciclo):
            resultado = i18n.t("exportacion.no_conforme_resultado", resultado=resultado)
        fin = dominio.formatear_fecha(ciclo.get("fecha_fin"))
        hora_fin = dominio.formatear_hora(ciclo.get("fecha_fin"))
        ident = identidad_de_ciclo(ciclo)    # automatización: originales + serial Especifika
        return {
            "empresa": texto_empresa(ident["modelo"], ident["serie"],
                                     serial_especifika=ident["serial_especifika"]),
            "titulo": i18n.t("exportacion.titulo", numero=f"{ciclo['numero_ciclo']:06d}",
                             programa=ciclo.get("nombre_ciclo") or dominio.SIN_DATO),
            "campos": [
                (i18n.t("exportacion.inicio"), f"{fila['fecha']}  {fila['hora']}"),
                (i18n.t("exportacion.fin"),
                 f"{fin}  {hora_fin}" if fin != dominio.SIN_DATO else dominio.SIN_DATO),
                (i18n.t("exportacion.resultado"), resultado),
            ] + AccionesCiclos._campo_lote(ciclo) + [
                # I4 (tanda 6): unidades del documento en la cabecera
                (i18n.t("exportacion.unidades"), unidades_pdf.rotulo_unidades(p.temperatura, p.presion)),
            ] + self._campo_motivo(ciclo),
            # RCB-07.1: sección «Carga del ciclo» (None sin carga)
            "carga": dominio_carga.seccion_carga(ciclo.get("carga"), ciclo.get("resultado"),
                                                 ciclo.get("operador"), i18n.t),
            # RAC-02: sección «Alarmas del ciclo» (None sin alarmas)
            "alarmas": seccion_alarmas(ciclo.get("alarmas"), p.idioma, i18n.t),
        }

    @staticmethod
    def _campo_lote(ciclo: dict) -> list:
        """RCB-07.1: el lote en la cabecera del PDF; [] sin carga."""
        carga = ciclo.get("carga")
        if isinstance(carga, dict) and carga.get("lote"):
            return [(i18n.t("exportacion.lote"), str(carga["lote"]))]
        return []

    @staticmethod
    def _campo_motivo(ciclo: dict) -> list:
        """I4 (tanda 6): el motivo de fallo en el idioma vigente, desde su
        código y sus parámetros (ciclos.valores_fallo); [] si no hay."""
        motivo = alarmas_i18n.motivo_fallo(ciclo.get("codigo_fallo"), ciclo.get("valores_fallo"),
                                           ciclo.get("motivo_fallo"), i18n.idioma())
        # Tanda 23 (MES-04): un TARJETA_<x> se muestra MODULO_ES_<x>
        motivo = con_codigo_visible(motivo, ciclo.get("codigo_fallo"))
        return [(i18n.t("exportacion.motivo"), motivo)] if motivo else []
