# ui_qml/app.py
#
# Punto de entrada de la UI QML (F1 de planeacion_migracion_qml.md):
#   python -m autoclave.ui_qml.app --door N --screen I
#
# Solo se conecta al backend en BACKEND_URL; no lo arranca ni lo apaga. Los
# únicos comandos que envía son abrir/cerrar la puerta de esta ventana, iniciar
# ciclo (con LISTO_PARA_CICLO) y, desde la pantalla de ciclo en curso,
# cancelar (con confirmación) y confirmar el fin del ciclo; no toca salidas.
# La sesión de la ventana (login, logout, cambio de contraseña, crear
# usuarios) va contra /auth/* y /usuarios con su token (sesion_backend, T-8);
# al salir se cierra con /auth/logout.
# El backend se lanza aparte con `python -m autoclave.backend.main`.
# Sin módulo E/S, AUTOCLAVE_BACKEND_URL=http://127.0.0.1:8001 apunta la UI al backend
# simulado (`python -m autoclave.simulador`, herramienta de desarrollo).

import argparse
import logging
import os
import sys


def preparar_fuentes_offscreen(entorno=None, plataforma=None) -> None:
    """FOF: en Windows, la plataforma ``offscreen`` de Qt no usa la base de
    fuentes de Windows sino la de FreeType, que busca en ``QT_QPA_FONTDIR``
    (por defecto ``<PySide6>/lib/fonts``, que no existe). Sin esto faltan
    Tahoma y Consolas y las capturas y detectores miden con otra letra.
    Solo afecta a ``offscreen`` en Windows (pruebas y bancos); nunca pisa un
    ``QT_QPA_FONTDIR`` ya fijado. Debe correr antes de crear la
    ``QGuiApplication``; se llama al importar este módulo."""
    entorno = os.environ if entorno is None else entorno
    plataforma = sys.platform if plataforma is None else plataforma
    if plataforma != "win32":
        return
    if not (entorno.get("QT_QPA_PLATFORM") or "").strip().lower().startswith("offscreen"):
        return
    windir = entorno.get("WINDIR") or entorno.get("SystemRoot") or r"C:\Windows"
    entorno.setdefault("QT_QPA_FONTDIR", os.path.join(windir, "Fonts"))


preparar_fuentes_offscreen()

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Slot
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine

from autoclave import i18n
from autoclave.cliente.backend_client import BackendClient
from autoclave.cliente.ui_service_backend import UIServiceBackend
from autoclave.services.domain.puertas.door_command_service import DoorCommandService
from autoclave.ui_pyside.views.nuevo_usuario.puente import NuevoUsuarioBridge
from autoclave.ui_qml.bridge.acciones_ciclos import AccionesCiclos
from autoclave.ui_qml.bridge.ciclos_historial import CiclosHistorial
from autoclave.ui_qml.bridge.comandos_ciclo import ComandoIniciarCiclo
from autoclave.ui_qml.bridge.comandos_falla import ComandoReconocerFalla
from autoclave.ui_qml.bridge.comandos_ciclo_en_curso import ComandosCicloEnCurso
from autoclave.ui_qml.bridge.comandos_puerta import ComandosPuerta
from autoclave.ui_qml.bridge.registro_carga_qml import RegistroCarga
from autoclave.ui_qml.bridge.selector_ciclo import SelectorCiclo
from autoclave.ui_qml.bridge.comandos_sistema import ComandosSistema
from autoclave.ui_qml.bridge.puente_instalacion import (
    MOTIVO_PERFIL_INVALIDO, PuenteInstalacion, motivo_instalacion,
    requiere_instalacion,
)
from autoclave.ui_qml.bridge.info_equipo import InfoEquipo, cargar_perfil, version_software
from autoclave.ui_qml.bridge.lanzador_ajustes import LanzadorAjustes
from autoclave.ui_qml.bridge.progreso_arranque import (
    ProgresoArranqueBackend, ProgresoArranqueSinPerfil, SimuladorProgresoArranque, parse_simulacion,
)
from autoclave.ui_qml.bridge.progreso_ciclo import ProgresoCiclo
from autoclave.ui_qml.bridge.reporte_dashboard import ReporteDashboard
from autoclave.ui_qml.bridge.reporte_resumen import ReporteResumen
from autoclave.ui_qml.bridge.resumen_sistema import ResumenSistema
from autoclave.ui_qml.bridge.standby import Standby
from autoclave.ui_qml.bridge.ui_bridge import UiBridge
from autoclave.ui_qml import sesion_backend
from autoclave.ui_qml.doble_pantalla import CODIGO_INSTALACION_TERMINADA
# Registra el singleton de textos I18n en Autoclave.I18n (al importar); lo usan
# todas las pantallas QML.
from autoclave.ui_qml.bridge import i18n_qml  # noqa: F401
# U1 (tanda 5): singleton Unidades en Autoclave.Unidades
from autoclave.ui_qml.bridge import unidades_qml  # noqa: F401
# Modo oscuro: singleton Apariencia en Autoclave.Apariencia; lo enlazan las
# raíces de ventana con Colores.oscuro
from autoclave.ui_qml.bridge import apariencia_qml  # noqa: F401
# Registran los controladores de los teclados en Autoclave.Controllers
# (qmlRegisterType al importar); los usa PanelTeclado de Main.qml.
from autoclave.ui_qml.controllers import teclado_alfanumerico_controller  # noqa: F401
from autoclave.ui_qml.controllers import teclado_numerico_controller  # noqa: F401
from autoclave.utils.resources import resource_path

logger = logging.getLogger(__name__)

# 127.0.0.1 y no "localhost": en Windows "localhost" se prueba primero como IPv6
# (::1), donde el backend no escucha, y cada petición tardaba 0.8–2 s.
BACKEND_URL = "http://127.0.0.1:8000"


def url_backend(entorno=os.environ) -> str:
    """BACKEND_URL, o AUTOCLAVE_BACKEND_URL si está definida (p. ej. el simulador)."""
    return (entorno.get("AUTOCLAVE_BACKEND_URL") or "").strip() or BACKEND_URL

QML_DIR = resource_path("autoclave/ui_qml/qml")
FUENTES_DIR = resource_path("autoclave/ui_qml/assets/fuentes")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Autoclave — interfaz de operador (QML)")
    parser.add_argument("--door", type=int, choices=(1, 2), default=None,
                        help="Puerta que representa esta ventana (defecto: 1)")
    parser.add_argument("--screen", type=int, default=0,
                        help="Índice del monitor en QGuiApplication.screens() (defecto: 0)")
    args = parser.parse_args(argv)
    if args.door is None:
        # --screen solo elige el monitor: la puerta NO se deduce de él
        logger.warning("Sin --door: esta ventana representa la PUERTA 1 (monitor %d)", args.screen)
        args.door = 1
    return args


def elegir_pantalla(pantallas, indice: int, primaria):
    """Pantalla por índice; si no existe, la primaria (y se registra aviso)."""
    if 0 <= indice < len(pantallas):
        return pantallas[indice]
    logger.warning("Monitor %d no existe (%d detectados) — se usa el primario",
                   indice, len(pantallas))
    return primaria


# Familias de Tema/Tipografia.qml (familia, familiaReloj, familiaMono); la
# prueba test_fof_fuentes_offscreen las compara con el QML.
FAMILIAS_TIPOGRAFIA = ("Montserrat", "Tahoma", "Consolas")


def fuentes_faltantes(familias_requeridas=None) -> list[str]:
    """Familias requeridas (por defecto las de Tipografia.qml) que no están en
    ``QFontDatabase.families()``. Requiere una ``QGuiApplication`` creada y,
    para Montserrat, haber llamado a ``_cargar_fuentes()``. Una revisión
    visual con faltantes no es válida (FOF)."""
    requeridas = FAMILIAS_TIPOGRAFIA if familias_requeridas is None else familias_requeridas
    disponibles = set(QFontDatabase.families())
    return [f for f in requeridas if f not in disponibles]


def _cargar_fuentes() -> None:
    if not os.path.isdir(FUENTES_DIR):
        logger.warning("Carpeta de fuentes no encontrada: %s", FUENTES_DIR)
        return
    for nombre in os.listdir(FUENTES_DIR):
        if nombre.lower().endswith(".otf"):
            QFontDatabase.addApplicationFont(os.path.join(FUENTES_DIR, nombre))


def forzar_tema_claro(app: QGuiApplication) -> None:
    """La UI usa siempre el tema claro del diseñador, aunque Windows esté en
    modo oscuro. Sin esto, los controles estándar de Qt (TextField, etc.)
    toman la paleta oscura del sistema y, por ejemplo, pintan el texto en
    blanco sobre los campos blancos."""
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)


# ARV-01: tope por si el primer cuadro no llega a avisarse
RESPALDO_INTERFAZ_VISIBLE_MS = 3000


class _AvisoVisible(QObject):
    def __init__(self, ventana, puerta: int, avisar):
        super().__init__(ventana)
        self._ventana, self._puerta, self._avisar = ventana, puerta, avisar
        # frameSwapped sale del hilo de dibujo: en cola, para correr en este
        ventana.frameSwapped.connect(self.avisar, Qt.ConnectionType.QueuedConnection)
        QTimer.singleShot(RESPALDO_INTERFAZ_VISIBLE_MS, self.avisar)

    @Slot()
    def avisar(self) -> None:
        if self._avisar is None:
            return
        avisar, self._avisar = self._avisar, None
        self._ventana.frameSwapped.disconnect(self.avisar)
        avisar(self._puerta)
        logger.info("Interfaz visible — puerta %d", self._puerta)


def avisar_al_verse(ventana, puerta: int, avisar=None) -> None:
    """Con el primer cuadro dibujado (o el respaldo) avisa al lanzador que la
    interfaz de esta puerta ya se ve y cierra la ventana inicial. Una vez."""
    if avisar is None:
        from autoclave.estacion.ventana_inicial import avisar_interfaz_visible as avisar
    _AvisoVisible(ventana, puerta, avisar)


def _tema_inicial() -> None:
    """ARV-02: la intro ya no empieza con un cuadro oscuro que tapaba el cambio
    de tema: el tema guardado se aplica antes del primer cuadro. Después sigue
    a GET /theme como siempre."""
    try:
        from autoclave.core.runtime.config_tema import ConfigTema
        from autoclave.utils.paths import app_root
        apariencia_qml.instancia.fijar(ConfigTema(app_root() / "data" / "tema.json").leer())
    except Exception:
        logger.exception("No se pudo leer el tema guardado; se empieza en claro")


def _intro_sin_perfil(motivo: str):
    """ARR-06 (tanda 18): fuente de la intro de arranque sin perfil (solo las
    etapas del lanzador; se detiene en verificando_instalacion con el motivo y
    luego termina). None si no se puede crear: la ventana abre sin intro."""
    try:
        progreso = ProgresoArranqueSinPerfil(motivo)
        progreso.iniciar()
        return progreso
    except Exception:
        logger.exception("Intro de arranque sin perfil no disponible: se abre sin ella")
        return None


def _propiedades_intro(progreso) -> dict:
    if progreso is None:
        return {}
    return {"progresoArranque": progreso, "versionSoftware": version_software() or ""}


def _abrir_instalacion(app: QGuiApplication, args, motivo: str | None = None) -> int:
    motivo = motivo or motivo_instalacion()
    puente_instalacion = PuenteInstalacion()
    progreso = _intro_sin_perfil(motivo)
    engine = QQmlApplicationEngine()
    engine.addImportPath(QML_DIR)
    engine.setInitialProperties({"puenteInstalacion": puente_instalacion, **_propiedades_intro(progreso)})
    engine.load(QUrl.fromLocalFile(f"{QML_DIR}/InstalacionVentana.qml"))
    if not engine.rootObjects():
        logger.error("No se pudo cargar %s/InstalacionVentana.qml", QML_DIR)
        return 1
    ventana = engine.rootObjects()[0]
    pantalla = elegir_pantalla(app.screens(), args.screen, app.primaryScreen())
    ventana.setScreen(pantalla)
    ventana.setGeometry(pantalla.geometry())
    avisar_al_verse(ventana, args.door)
    ventana.showFullScreen()
    ventana.requestActivate()
    logger.warning("%s: intro de arranque y luego el asistente de instalación",
                   _texto_motivo(motivo))
    codigo = app.exec()
    if progreso is not None:
        progreso.detener()
    return codigo


def _texto_motivo(motivo: str) -> str:
    return ("Perfil de instalación inválido" if motivo == MOTIVO_PERFIL_INVALIDO
            else "Sin perfil de instalación")


# W10 (D10-4): cada cuánto la pantalla 2 en Reposo de instalación mira si ya hay perfil
REVISAR_FIN_INSTALACION_MS = 2000


def reposo_sale_solo(entorno=os.environ) -> bool:
    """Bajo el ejecutable único el lanzador cierra la pantalla 2 de Reposo al
    terminar el asistente y la vuelve a abrir con el flujo normal; así no queda
    el monitor vacío mientras la pantalla 1 muestra «Instalación completada».
    Lanzada por doble_pantalla (desarrollo), sale sola al aparecer el perfil."""
    return entorno.get("AUTOCLAVE_EXE_UNICO") != "1"


def revisar_fin_instalacion(requiere, salir) -> None:
    """Con perfil válido, sale con CODIGO_INSTALACION_TERMINADA (igual que el
    asistente de la pantalla 1): el lanzador no lo cuenta como caída."""
    if not requiere():
        salir(CODIGO_INSTALACION_TERMINADA)


def avisar_fin_instalacion(requiere, ventana) -> bool:
    """REI-01 (tanda 18): bajo el ejecutable único, con perfil válido la
    pantalla 2 muestra el mismo aviso de reinicio que el asistente (el
    lanzador la cierra al salir el asistente). True si ya avisó."""
    if requiere():
        return False
    ventana.setProperty("instalacionTerminada", True)
    return True


def _abrir_reposo_instalacion(app: QGuiApplication, args, motivo: str | None = None) -> int:
    """W10 (D10-4.1): pantalla 2 mientras la 1 está en el asistente. Solo logo,
    reloj y el aviso; no responde al toque ni usa el backend."""
    motivo = motivo or motivo_instalacion()
    progreso = _intro_sin_perfil(motivo)
    engine = QQmlApplicationEngine()
    engine.addImportPath(QML_DIR)
    engine.setInitialProperties(_propiedades_intro(progreso))
    engine.load(QUrl.fromLocalFile(f"{QML_DIR}/ReposoInstalacionVentana.qml"))
    if not engine.rootObjects():
        logger.error("No se pudo cargar %s/ReposoInstalacionVentana.qml", QML_DIR)
        return 1
    ventana = engine.rootObjects()[0]
    pantalla = elegir_pantalla(app.screens(), args.screen, app.primaryScreen())
    ventana.setScreen(pantalla)
    ventana.setGeometry(pantalla.geometry())
    avisar_al_verse(ventana, args.door)
    ventana.showFullScreen()   # sin requestActivate: el foco es del asistente (pantalla 1)
    temporizador = QTimer()
    temporizador.setInterval(REVISAR_FIN_INSTALACION_MS)
    if reposo_sale_solo():
        temporizador.timeout.connect(lambda: revisar_fin_instalacion(requiere_instalacion, app.exit))
    else:
        def _revisar():
            if avisar_fin_instalacion(requiere_instalacion, ventana):
                temporizador.stop()
        temporizador.timeout.connect(_revisar)
    temporizador.start()
    logger.warning("%s: la puerta %d muestra la intro y luego el Reposo de instalación",
                   _texto_motivo(motivo), args.door)
    codigo = app.exec()
    if progreso is not None:
        progreso.detener()
    return codigo


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO)
    args = parse_args(argv)

    # Sin catálogos de textos (es/en) la UI no arranca
    i18n.cargar()
    app = QGuiApplication(sys.argv[:1])
    forzar_tema_claro(app)
    _cargar_fuentes()
    _tema_inicial()

    # T9 (ARR-02 / MIG-07): sin perfil de instalación (o inválido), la ventana
    # principal abre el asistente en lugar del menú. W10 (D10-4.1): la puerta 2
    # muestra entretanto el Reposo con el aviso «Instalación en curso en la
    # pantalla 1» (antes seguía al menú, donde el arranque informaba ARR_PERFIL)
    # ARR-06 (tanda 18): antes, la intro de arranque con el motivo (sin bitácora)
    if requiere_instalacion():
        if args.door == 1:
            return _abrir_instalacion(app, args)
        return _abrir_reposo_instalacion(app, args)

    backend = BackendClient(url_backend())

    # Intro de arranque: sigue las etapas reales del backend (GET /arranque),
    # en paralelo con todo lo demás; no espera ni condiciona nada. Con
    # AUTOCLAVE_INTRO_SIMULACION, el simulador de tiempos fijos (pruebas).
    simulacion = os.environ.get("AUTOCLAVE_INTRO_SIMULACION")
    if simulacion:
        progreso_arranque = SimuladorProgresoArranque(**parse_simulacion(simulacion))
    else:
        # Solo la pantalla de la puerta 1 pide iniciar el arranque y avisa que
        # la interfaz está lista (tanda 26, ARQ-D1/D3: el backend no actúa
        # hasta ese aviso; también imprime entonces el ticket de arranque; los
        # dos son idempotentes). Las dos vigilan un reinicio del backend con
        # la pantalla abierta (ARQ-D5)
        progreso_arranque = ProgresoArranqueBackend(
            lambda: backend.get("/arranque"),
            avisar=(lambda: backend.post("/arranque/interfaz-lista", timeout=3.0))
            if args.door == 1 else None,
            iniciar_backend=(lambda: backend.post("/arranque/iniciar", timeout=3.0))
            if args.door == 1 else None,
            vigilar_reinicio=True)
    progreso_arranque.iniciar()
    # A1 (tanda 27): las unidades siguen a GET /units desde el arranque de la
    # ventana (antes solo al abrir una pantalla de Opciones), como idioma y tema
    unidades_qml.iniciar_sondeo()
    version = version_software()

    ui_service = UIServiceBackend(backend)
    puente = UiBridge(ui_service, door=args.door)
    comandos_puerta = ComandosPuerta(
        puente, DoorCommandService(backend_client=backend, source_door=args.door))
    # RCB-09 (registro de la carga): borrador de la carga, solo en la pantalla
    # de carga (puerta 1, DECISIÓN SIN CONFIRMAR); en la otra, None
    registro_carga = RegistroCarga(backend, ui_service) if args.door == 1 else None
    comando_ciclo = ComandoIniciarCiclo(puente, ui_service, registro_carga=registro_carga)
    selector_ciclo = SelectorCiclo(backend, door=args.door, ui_service=ui_service)   # B6: cambio de programa en Preciclo
    comando_falla = ComandoReconocerFalla(puente, ui_service)   # T-16
    # E5: Confirmar y llevar a estado seguro; Apagar equipo (solo puerta 1)
    comandos_sistema = ComandosSistema(puente, ui_service, args.door)
    info_equipo = InfoEquipo(cargar_perfil(), args.door, backend, version)
    ajustes = LanzadorAjustes()
    standby = Standby(ui_service, backend, mantener_despierto=lambda: ajustes.abierto,
                      registrar_suspension=True)       # O2e: suspension_entra/_sale
    if registro_carga is not None:
        # RCB-02.5: el borrador se limpia al entrar en standby
        standby.activoChanged.connect(
            lambda: registro_carga.limpiar() if standby.activo else None)
        # HAZ-RCB-01 (revisión SAF-01): y al entrar en CICLO, aunque no haya
        # llegado la respuesta del inicio
        puente.machineStateChanged.connect(
            lambda: registro_carga.seguir_estado(puente.machineState))
    progreso = ProgresoCiclo(backend)
    comandos_en_curso = ComandosCicloEnCurso(puente, ui_service)
    # Resumen del Sistema del Menú Principal: solo lectura; sondea solo mientras el menú está visible
    resumen = ResumenSistema(backend)
    # Listados de Ciclos hoy e Historial del menú: solo lectura, bajo demanda
    historial = CiclosHistorial(backend)
    # Historial: reimprimir en la térmica o enviar por correo los ciclos marcados
    acciones = AccionesCiclos(backend)
    # Reportes: resumen de ciclos por periodo, solo lectura, bajo demanda
    reporte = ReporteResumen(backend)
    # Dashboard de Reportes (pantalla completa): solo lectura, bajo demanda
    reporte_dashboard = ReporteDashboard(backend)
    # Sesión de esta ventana contra el backend (token solo en memoria) y el
    # puente de Nuevo usuario de OPCIONES › Usuarios, que escribe con ese token
    sesion = sesion_backend.SesionVentana()
    sesion_backend.instalar(sesion)
    puente_nuevo_usuario = NuevoUsuarioBridge(sesion=sesion)

    def _al_salir():
        puente.detener()
        standby.detener()
        progreso.detener()
        resumen.detener()
        ajustes.cerrar()
        progreso_arranque.detener()
        sesion.cerrar_al_salir()   # /auth/logout con plazo corto (decisión 31)
        ui_service.stop()   # solo detiene el hilo de lectura; no toca salidas ni backend

    app.aboutToQuit.connect(_al_salir)

    engine = QQmlApplicationEngine()
    engine.addImportPath(QML_DIR)   # visibiliza el módulo "Tema"
    engine.setInitialProperties({
        "puente": puente,
        "comandosPuerta": comandos_puerta,
        "comandoCiclo": comando_ciclo,
        "registroCarga": registro_carga,
        "selectorCiclo": selector_ciclo,
        "comandoFalla": comando_falla,
        "comandosSistema": comandos_sistema,
        "infoEquipo": info_equipo,
        "ajustes": ajustes,
        "standby": standby,
        "progreso": progreso,
        "comandosCicloEnCurso": comandos_en_curso,
        "resumen": resumen,
        "historial": historial,
        "acciones": acciones,
        "reporte": reporte,
        "reporteDashboard": reporte_dashboard,
        "sesion": sesion,
        "puenteNuevoUsuario": puente_nuevo_usuario,
        "progresoArranque": progreso_arranque,
        "versionSoftware": version or "",
    })
    engine.load(QUrl.fromLocalFile(f"{QML_DIR}/Main.qml"))
    if not engine.rootObjects():
        logger.error("No se pudo cargar %s/Main.qml", QML_DIR)
        _al_salir()
        return 1

    ventana = engine.rootObjects()[0]
    pantalla = elegir_pantalla(app.screens(), args.screen, app.primaryScreen())
    ventana.setScreen(pantalla)
    ventana.setGeometry(pantalla.geometry())
    avisar_al_verse(ventana, args.door)
    ventana.showFullScreen()
    # Solo la puerta 1 pide el foco: si ambas ventanas (procesos distintos) lo
    # piden, Windows se lo niega a una y hace parpadear su icono, lo que saca
    # la barra de tareas sobre la pantalla completa. La otra lo toma al tocarla.
    if args.door == 1:
        ventana.requestActivate()   # foco de teclado (login) aunque se lance desde una terminal
    ventana.installEventFilter(standby)   # todo toque/tecla de esta ventana cuenta como actividad
    ventana.installEventFilter(sesion)    # y mantiene viva la sesión de esta ventana (SAF-01)
    ajustes.ventana = ventana
    logger.info("UI QML iniciada — puerta %d, monitor %s", args.door, pantalla.name())
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
