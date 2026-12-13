# autoclave/backend/context.py

from autoclave.core.runtime.status import EstadoAutoclave
from autoclave.services.domain.puertas.ser_puertas import ServicioPuertas
from autoclave.installation.bootstrap import get_installation_profile
from autoclave.installation.clock_guard import ClockTamperedError
from autoclave.installation.equipment import get_capabilities
from autoclave.installation.profile import (entradas_no_monitoreadas, sondas_no_vigiladas,
                                           modulo_es_emparejado)
from autoclave.devices.factory.factory import build_doors_cfg, build_enlace
from autoclave.devices.puertas.advanced_door import AdvancedDoor
from autoclave.devices.puertas.door_factory import create_door
from autoclave.devices.io.set_io import SetOutput
from autoclave.hal.measures.units import Units
from autoclave.services.domain.loop.control_loop import ControlLoop
from autoclave.state_machine.alarms.alarm_manager import AlarmManager
from autoclave.state_machine.machine.enum_global import GlobalState
from autoclave.state_machine.alarms.catalogo import (CONFIGURACION_INVALIDA, CONTRASENA_SEMILLA,
                                                    MIGRACION_CORRECTIVA,
                                                    OPERANDO_SIN_BD, SEN_09, SIS_03)
from autoclave.core.managers.cycle_manager import CycleManager
from autoclave.core.managers.config_manager import ConfigManager
from autoclave.core.managers.validacion_config import errores_config_arranque
from autoclave.services.domain.logging.db_manager import (DB_DEFAULT, BdBloqueadaError, DbManager,
                                                          apartar_base_corrupta, es_base_corrupta)
from autoclave.core.runtime.respaldo_ciclos import RespaldoCiclos, reimportar
from autoclave.services.domain.logging.cycle_logger import CycleLogger, EscritorBD
from autoclave.services.domain.logging.historial_alarmas import HistorialAlarmas
from autoclave.services.domain.logging.sensor_calibration_audit import SensorCalibrationAuditDB
from autoclave.devices.printer.realtime_printer import RealtimePrinter
from autoclave.backend.arranque import secuencia
from autoclave.backend.arranque.secuencia import ErrorArranque
from autoclave.backend.arranque.sin_bd import BdNoDisponible
from autoclave.utils.paths import app_root, calibration_path
from autoclave.core.runtime.contador_ciclos import ContadorCiclos
from autoclave.core.runtime.sensores_ciclo import interpretar_asignacion
from autoclave.core.managers.cycle_manager import Cycle

import os
import json
import logging
import threading
import time
import sys
from pathlib import Path

import yaml


def instalacion_en_curso() -> bool:
    """BIT-02 (tanda 17): la instalación no ha terminado mientras no haya un
    perfil válido (mismo criterio que `requiere_instalacion` del asistente).
    Con el reloj alterado el perfil existe: no se suprime la bitácora."""
    try:
        return get_installation_profile() is None
    except ClockTamperedError:
        return False


class SupresionInstalacion:
    """BIT-02 con enclavamiento (revisión V17-s3-01): en cuanto se ve un
    perfil válido, la instalación terminó para siempre en este proceso y no se
    vuelve a leer el perfil (ni en el hilo del lazo ni con el lock de la base).
    Un perfil que se corrompe con el equipo en marcha NO suprime la bitácora."""

    def __init__(self, consulta=None):
        self._consulta = consulta or instalacion_en_curso
        self._terminada = False

    def __call__(self) -> bool:
        if self._terminada:
            return False
        if self._consulta():
            return True
        self._terminada = True
        return False

logger = logging.getLogger(__name__)

def _programa_desconocido():
    """Programa del ciclo interrumpido cuando no se puede reconstruir: se
    trata como carga líquida (nunca la rápida) con el modo de descompresión
    por omisión (lenta). Lado seguro (TMG-03 de T6)."""
    return Cycle("desconocido", "Programa desconocido",
                 {"globals": {"tipo_carga": {"value": "liquido"}}})


MOTIVO_INTERRUMPIDO = ("Ciclo interrumpido: el equipo se reinició o perdió energía "
                       "sin cerrarlo. El ciclo no se reanuda; la carga NO está estéril.")


def avisar_entradas_no_monitoreadas(profile) -> None:
    """Deja constancia al arrancar de las entradas de suministro que el
    perfil declara sin cablear (E1-1): el equipo no las vigila."""
    no_monitoreadas = entradas_no_monitoreadas(profile)
    if no_monitoreadas:
        logger.warning("Entradas de suministro no monitoreadas (perfil de instalación): %s",
                       ", ".join(no_monitoreadas))
    # Canales de temperatura sin sonda declarada (A-2): no se vigilan
    sin_sonda = sondas_no_vigiladas(profile)
    if sin_sonda:
        logger.warning("Sondas de temperatura no vigiladas (perfil de instalación): %s",
                       ", ".join(sin_sonda))


_LOCK_MANTENIMIENTO = threading.RLock()


class BackendContext:
    """Objetos del backend. El constructor no hace E/S, para que el puerto 8000
    abra desde t = 0: cada parte se construye en su etapa de arranque
    (arranque/secuencia.py), que llama a los métodos de abajo en orden.
    Mientras una parte no existe, su atributo vale None."""

    def __init__(self):
        self.estado = EstadoAutoclave()
        self.alarm_manager = AlarmManager(self.estado)
        self.profile = None
        self.cap = None
        self.cycle_manager = None
        self.config_manager = None
        self.units = None
        self.serial = None
        self.setdo = None
        self.doors = []
        self.servicio_puertas = None
        self.db = None
        self.calibration_audit = None
        self.realtime_printer = None
        self.cycle_logger = None
        self.control_loop = None
        # Tanda 26 (ARQ-D2/D3): liberación del control. El ControlLoop se
        # construye con este evento SIN fijar y queda retenido (ninguna salida
        # ON, máquina de estados quieta) hasta que la secuencia de arranque lo
        # fija: etapas terminadas sin fallo bloqueante y POST
        # /arranque/interfaz-lista (backend/arranque/secuencia.py)
        self.arranque_liberado = threading.Event()
        self.sin_base_de_datos = False
        self._lock_sin_bd = threading.Lock()
        # Modo fábrica (DF-03): estado leído de la base al abrirla; sin base o
        # ante un error, ENTREGADO. Lo publica /status.modo_fabrica
        self._estado_fabrica = "ENTREGADO"
        self.db_real = None
        # R8: asignación de E/S (cargar_asignacion_io, etapa de configuración)
        self.archivo_asignacion = None
        self.asignacion_fabrica = None
        # CMP-02/12: composición de módulos y asignación por defecto del equipo
        self.archivo_composicion = None
        self.composicion_modulos = None
        self.archivo_defecto_equipo = None
        self.motivo_asignacion = ""
        self.errores_asignacion = []
        self.asignacion_pendiente = []
        self.verificacion_asignacion = {"estado": "sin_cambios", "funciones": {}}

    # ── 1. verificando_instalacion ───────────────────────────────────────────

    def verificar_instalacion(self) -> None:
        # Modo fábrica (SAF-02): con un cierre de fabricación pendiente que no
        # pudo terminar el equipo no opera (antes: BD_BLOQUEADA y modo sin
        # base, que permitía ciclos). Bloqueante antes de leer nada más.
        from autoclave.core.runtime import cierre_fabrica
        if cierre_fabrica.cierre_incompleto():
            raise ErrorArranque(secuencia.ARR_CIERRE_FABRICA,
                                "Cierre de fabricación incompleto: reinicie el equipo")
        try:
            profile = get_installation_profile()
        except ClockTamperedError as e:
            raise ErrorArranque(secuencia.ARR_RELOJ, str(e)) from e
        if profile is None:
            raise ErrorArranque(secuencia.ARR_PERFIL, "Backend sin InstallationProfile")
        self.profile = profile
        self.cap = get_capabilities(profile.equipment_class)
        avisar_entradas_no_monitoreadas(profile)

    # ── 4. cargando_configuracion ────────────────────────────────────────────

    def cargar_configuracion(self) -> str | None:
        """Bloqueante: global_params.json ilegible, ciclo por defecto
        inexistente o configuración inválida. Degradable: un ciclo corrupto."""
        config_manager = ConfigManager()
        try:
            config_manager.load_config()
        except (OSError, ValueError) as e:
            raise ErrorArranque(secuencia.ARR_CONFIG_ILEGIBLE, f"global_params.json: {e}") from e
        self.config_manager = config_manager
        # DEU-01 (tanda 16): los límites de presión de los programas (al
        # cargarlos, migrarlos y guardarlos) son los de Parámetros del equipo;
        # se fija ANTES de cargar los programas. Aquí todavía rigen los
        # valores de global_params.json; los de system_params llegan al
        # vincular la base (abrir_base_datos revalida los programas).
        from autoclave.core.managers import catalogo_parametros
        catalogo_parametros.fijar_config_equipo(config_manager)

        self.cycle_manager = CycleManager()
        self.cycle_manager.load_all_cycles()
        logger.info(f"Ciclos cargados: {list(self.cycle_manager.cycles.keys())}")
        degradado = None
        # 2-dic (Cristian Cubides): un equipo puede no llevar Bowie & Dick (o
        # tenerlo deshabilitado). Es una configuración normal: se preselecciona
        # el primer programa habilitado, sin degradar el arranque. Un JSON
        # ilegible ya degrada la etapa con ARR_CICLO_CORRUPTO (errores_carga);
        # solo sin ningún programa disponible el fallo es bloqueante.
        # 2-dic (prueba en el equipo): solo se preselecciona un programa que el
        # operador puede elegir en Preciclo (es_seleccionable, la misma regla
        # de /programas/seleccionables). Antes bastaba con que existiera
        # cycles["bowe_dick"]: una copia de fábrica sin copia de usuario, o un
        # Bowie & Dick sin número, salía preseleccionado sin estar en el listado.
        from autoclave.core.managers.cycle_manager import es_seleccionable
        defecto = getattr(self.cycle_manager, "cycles", {}).get("bowe_dick")
        if defecto is not None and es_seleccionable(defecto, self.cap):
            self.cycle_manager.set_default_cycle("bowe_dick")
        else:
            buscar = getattr(self.cycle_manager, "primer_programa_disponible", None)
            alterno = buscar(self.cap) if callable(buscar) else None
            if alterno is None:
                raise ErrorArranque(secuencia.ARR_CICLO_DEFECTO,
                                    "sin Bowie & Dick ni otro programa habilitado")
            self.cycle_manager.selected_cycle = alterno
            logger.info("Bowie & Dick %s: se preselecciona '%s'",
                        "no instalado" if defecto is None else
                        "no seleccionable (origen %s, número %s, habilitado %s, dañado %s)" % (
                            getattr(defecto, "source", None), getattr(defecto, "number", None),
                            getattr(defecto, "habilitado", None),
                            bool(getattr(defecto, "danado", None))),
                        alterno.id)

        self._avisar_migraciones_correctivas()
        motivo = self._validar_configuracion()
        if motivo:
            raise ErrorArranque(secuencia.CONFIGURACION_INVALIDA, motivo)
        self.cargar_asignacion_io()
        if self.cycle_manager.errores_carga:
            logger.warning("Ciclos omitidos por JSON corrupto: %s",
                           ", ".join(self.cycle_manager.errores_carga))
            return degradado or secuencia.ARR_CICLO_CORRUPTO
        return degradado

    # ── J12 (tanda 12, C-04.4): migración correctiva de programas ────────────

    def _avisar_migraciones_correctivas(self) -> None:
        """Aviso no bloqueante SIS-06 por cada parámetro que la carga corrigió
        (bandeja de Preciclo y campana, vía las alarmas activas). Nunca lanza:
        no debe romper el arranque."""
        try:
            for cycle, m in self.cycle_manager.migraciones_correctivas():
                if getattr(cycle, "danado", None):
                    continue        # V12 (SAF-07c): un programa dañado no se avisa
                # tanda 16: `unidad` y `motivo` para la plantilla generalizada
                # de SIS-06 (la de la tanda 12 los ignora)
                self.alarm_manager.activar(
                    MIGRACION_CORRECTIVA, origen=f"{cycle.id}/{m['fase']}.{m['parametro']}",
                    programa=cycle.name, parametro=m["parametro"],
                    anterior=f"{m['anterior']:g}", nuevo=f"{m['nuevo']:g}",
                    unidad=m.get("unidad", "kPa"), motivo=m.get("origen", ""))
        except Exception:
            logger.exception("No se pudo activar el aviso de migración correctiva")
        # P2 (tanda 16, D-14.2): migración no aplicada por la salvaguarda del
        # alivio: el programa queda como está y se avisa (aunque quede dañado
        # por P1: es justamente lo que hay que revisar)
        try:
            no_aplicadas = getattr(self.cycle_manager, "migraciones_no_aplicadas", None)
            for cycle, m in (no_aplicadas() if callable(no_aplicadas) else []):
                for c in m.get("cambios", []):
                    self.alarm_manager.activar(
                        MIGRACION_CORRECTIVA,
                        origen=f"{cycle.id}/{m['fase']}.{c['parametro']}",
                        programa=cycle.name, parametro=c["parametro"],
                        anterior=f"{c['anterior']:g}", nuevo=f"{c['anterior']:g}",
                        unidad=c.get("unidad", ""),
                        motivo=f"no se migró a {c['nuevo']:g}: {m.get('motivo', '')}")
        except Exception:
            logger.exception("No se pudo activar el aviso de migración no aplicada")
        # CRI-03 (tanda 35): brecha_segura_presion >= presion_add_esterilizacion
        # - 3 al cargar: no se migra; aviso SIS-06 para que el operador lo
        # corrija en Parámetros del ciclo
        try:
            incoherencias = getattr(self.cycle_manager, "incoherencias_brecha_recuperacion", None)
            for cycle, m in (incoherencias() if callable(incoherencias) else []):
                self.alarm_manager.activar(
                    MIGRACION_CORRECTIVA,
                    origen=f"{cycle.id}/esterilizacion.brecha_segura_presion",
                    programa=cycle.name, parametro="brecha_segura_presion",
                    anterior=f"{m['segura']:g}", nuevo=f"{m['segura']:g}", unidad="kPa",
                    motivo=f"no se migró: debe ser menor que presion_add_esterilizacion - 3 "
                           f"({m['add'] - 3:g} kPa); corríjalo en Parámetros del ciclo")
        except Exception:
            logger.exception("No se pudo activar el aviso de la brecha de recuperación (CRI-03)")

    # ── LIC-02 (licencia L0): contraseña de fábrica vigente ──────────────────

    def revisar_contrasenas_semilla(self) -> None:
        """Aviso no bloqueante SIS-07 si Admin o Ingeniero conservan la
        contraseña semilla (equipos instalados antes de que el asistente
        obligara a fijarlas; no se fuerza nada). Se despeja solo cuando ya no
        queda ninguna. Nunca lanza: no debe romper el arranque ni un cambio
        de contraseña."""
        try:
            cuentas = self.db.cuentas_con_clave_semilla()
        except Exception:
            logger.exception("No se pudo revisar si quedan contraseñas de fábrica")
            return
        try:
            if cuentas:
                self.alarm_manager.activar(CONTRASENA_SEMILLA, cuentas=", ".join(cuentas))
            else:
                self.alarm_manager.resolver(CONTRASENA_SEMILLA)
        except Exception:
            logger.exception("No se pudo actualizar el aviso de contraseña de fábrica")

    def auditar_migraciones_correctivas(self) -> None:
        """Con la base abierta: una fila de auditoría de parámetros por cada
        corrección (programa, parámetro, valor anterior y nuevo, origen
        "migración tanda 12"). Registrada la bitácora, el JSON de un programa
        de usuario se reescribe con el valor migrado (archivo = memoria =
        bitácora; la versión anterior queda en .bak), para no repetir la
        migración en cada arranque. DECISIÓN SIN CONFIRMAR (J12). Si la
        bitácora falla, el archivo no se toca (se repite en el siguiente
        arranque). Nunca lanza.

        A12 (tanda 28): los parámetros nuevos del prevacío agregados con su
        defecto (`migraciones_agregadas`) se auditan igual (valor anterior
        vacío, causa "migracion_parametro_nuevo") y reescriben el archivo; no
        llevan aviso SIS-06."""
        from autoclave.core.managers import catalogo_parametros as cp
        from autoclave.core.managers.cycle_manager import escribir_parametros
        por_programa: dict = {}
        try:
            for cycle, m in self.cycle_manager.migraciones_correctivas():
                if getattr(cycle, "danado", None):
                    continue        # V12 (SAF-07c): ni se audita ni se reescribe
                por_programa.setdefault(cycle.id, (cycle, []))[1].append(
                    (m, "migracion_correctiva"))
            agregadas = getattr(self.cycle_manager, "migraciones_agregadas", None)
            for cycle, m in (agregadas() if callable(agregadas) else []):
                if getattr(cycle, "danado", None):
                    continue
                por_programa.setdefault(cycle.id, (cycle, []))[1].append(
                    (m, "migracion_parametro_nuevo"))
        except Exception:
            logger.exception("No se pudieron leer las migraciones correctivas")
            return
        for cycle, correcciones in por_programa.values():
            filas = [{"evento": "param_ciclo_cambio", "usuario": "sistema", "rol": "",
                      "entidad": f"{cycle.id}/{m['fase']}/{m['parametro']}",
                      "valor_anterior": m["anterior"], "valor_nuevo": m["nuevo"],
                      "detalle": {"programa": cycle.id, "fase": m["fase"], "aplica": "siguiente",
                                  "automatico": True, "origen": m.get("origen", cp.ORIGEN_MIGRACION_T12),
                                  "causa": causa}}
                     for m, causa in correcciones]
            try:
                self.db.registrar_auditoria_lote(filas)
            except Exception:
                logger.exception("Programa %s: migración correctiva sin auditoría; el archivo "
                                 "no se reescribe", cycle.id)
                continue
            # V12 (SAF-07a/b): auditada la corrección, se vacía la lista para
            # que un reintento de abrir_base_datos no duplique las filas ni
            # reescriba de nuevo el archivo (pisaría el .bak con el original)
            cycle.migraciones_correctivas = []
            cycle.migraciones_agregadas = []
            if getattr(cycle, "source", None) == "user" and getattr(cycle, "_path", None):
                try:
                    escribir_parametros(cycle)
                    logger.warning("Programa %s: archivo reescrito con la migración correctiva",
                                   cycle.id)
                except Exception:
                    logger.exception("Programa %s: no se pudo reescribir el archivo migrado",
                                     cycle.id)

    # ── R8 (tanda 8, D8-5.12): asignación de E/S ─────────────────────────────

    def _fijar_funciones_habilitadas(self) -> None:
        """SPU-01: fija en asignacion_io las funciones que el perfil usa
        (io_enabled filtrado por el perfil). Ante un error, ninguna (todas
        cuentan como habilitadas: una función sin puerto invalida la
        asignación, falla cerrada)."""
        from autoclave.core.runtime import asignacion_io as aio
        from autoclave.core.runtime import compactacion_io as cio
        from autoclave.core.runtime import io_names
        try:
            io = io_names.leer_io_enabled(profile=getattr(self, "profile", None))
            aio.fijar_habilitadas(cio.claves_habilitadas(io, aio.fabrica_codigo()))
        except Exception:
            logger.exception("Asignación de E/S: no se pudieron leer las funciones habilitadas")
            aio.fijar_habilitadas(None)

    def cargar_asignacion_io(self, archivo=None, config_dir=None) -> None:
        """Aplica la asignación vigente (fábrica + data/asignacion_io.json) a
        los mapas de EstadoAutoclave, UNA vez, antes de construir SetOutput,
        puertas y ControlLoop. Fábrica inválida: fallo bloqueante del
        arranque. Archivo de la vigente ilegible o inválido: NO se usa la de
        fábrica en silencio (el puerto dañado volvería a usarse): alarma
        CONFIGURACION_INVALIDA y equipo bloqueado (construir_control), con la
        API disponible para que el ingeniero restaure la de fábrica."""
        from autoclave.core.runtime import asignacion_io as aio
        self.archivo_asignacion = archivo or aio.ArchivoAsignacion()
        self.motivo_asignacion = ""
        self.errores_asignacion = []
        self.asignacion_pendiente = []
        self.asignacion_modificada_en = ""
        self.verificacion_asignacion = {"estado": "sin_cambios", "funciones": {}}
        # SAF-01/SAF-02 (revisión R8): mientras quede una función reasignada sin
        # verificar por el ingeniero, no se inicia ningún ciclo, aunque la
        # alarma SEN-09 se resuelva con el reconocimiento de una FALLA
        if not getattr(self, "_bloqueo_asignacion_registrado", False):
            self.alarm_manager.condiciones_bloqueo.append(
                lambda: bool(getattr(self, "asignacion_pendiente", None)))
            self._bloqueo_asignacion_registrado = True
        try:
            self.asignacion_fabrica = aio.fabrica(config_dir)
        except aio.ErrorAsignacion as e:
            raise ErrorArranque(secuencia.CONFIGURACION_INVALIDA,
                                f"Asignación de E/S de fábrica inválida: {e}") from e
        # CMP-02..05 (composición de módulos): la composición persistida, en la
        # misma carpeta de datos que la asignación, fija los puertos que existen
        # ANTES de validar la asignación (D8: una función en un puerto que la
        # composición no tiene es CONFIGURACION_INVALIDA). Archivo dañado o
        # composición no admitida (compuerta del 23-nov): bloqueo, nunca la
        # base en silencio (CMP-R06).
        # SPU-01 (10-dic): funciones que el perfil usa, ANTES de validar
        # cualquier asignación (las demás pueden quedar sin puerto)
        self._fijar_funciones_habilitadas()
        if not self._cargar_composicion_modulos():
            aio.aplicar_para_construir(self.asignacion_fabrica)   # bloqueado; 12-dic
            return
        # CMP-12: la asignación por defecto del equipo (compactada en la
        # instalación) reemplaza a la de fábrica como base y como destino de
        # «Restablecer asignación por defecto». Dañada: bloqueo.
        from autoclave.core.runtime import compactacion_io as cio
        self.archivo_defecto_equipo = cio.ArchivoDefectoEquipo(
            self.archivo_asignacion.ruta.with_name(cio.NOMBRE_ARCHIVO))
        try:
            defecto = self.archivo_defecto_equipo.leer()
        except aio.ErrorAsignacion as e:
            self.motivo_asignacion = (f"Asignación de E/S por defecto del equipo inválida "
                                      f"({self.archivo_defecto_equipo.ruta.name}): {e}")
            self.errores_asignacion = e.errores
            aio.aplicar_para_construir(self.asignacion_fabrica)   # bloqueado; 12-dic
            self.alarm_manager.activar(CONFIGURACION_INVALIDA, motivo=self.motivo_asignacion)
            logger.critical("%s", self.motivo_asignacion)
            return
        if defecto is None and (self.composicion_modulos or {}).get("compactada"):
            # SAF-04 de la revisión: la instalación compactó la asignación y el
            # archivo por defecto falta: la de fábrica no corresponde al cableado
            self.motivo_asignacion = (f"Falta la asignación de E/S por defecto del equipo "
                                      f"({self.archivo_defecto_equipo.ruta.name}) de una "
                                      f"instalación compactada")
            self.errores_asignacion = [{"codigo": "defecto_ausente", "funcion": "", "puerto": None}]
            aio.aplicar_para_construir(self.asignacion_fabrica)   # bloqueado; 12-dic
            self.alarm_manager.activar(CONFIGURACION_INVALIDA, motivo=self.motivo_asignacion)
            logger.critical("%s", self.motivo_asignacion)
            return
        if defecto is not None:
            self.asignacion_fabrica = defecto
        # AIN-05 (tanda 23): un asignacion_io.json FORMATO 1 (presión AI 09-16)
        # se reescribe en FORMATO 2 (AI 01-16, mismo canal físico) con .bak; la
        # fila de la bitácora va cuando la base esté abierta
        # (registrar_migracion_asignacion). Si no se puede migrar (puerto de
        # presión fuera de 09-16), vigente() da el mismo error: asignación
        # inválida, como antes. Si no se puede escribir, leer() la migra en
        # memoria igual.
        try:
            self.archivo_asignacion.migrar_formato()
        except aio.ErrorAsignacion:
            pass
        except OSError:
            logger.exception("Asignación de E/S: no se pudo reescribir %s en el formato nuevo; "
                             "se usa migrada en memoria", self.archivo_asignacion.ruta.name)
        try:
            asignacion, datos = aio.vigente(self.asignacion_fabrica, self.archivo_asignacion)
        except aio.ErrorAsignacion as e:
            self.motivo_asignacion = (f"Asignación de E/S inválida "
                                      f"({self.archivo_asignacion.ruta.name}): {e}")
            self.errores_asignacion = e.errores
            aio.aplicar_para_construir(self.asignacion_fabrica)   # bloqueado; 12-dic
            self.alarm_manager.activar(CONFIGURACION_INVALIDA, motivo=self.motivo_asignacion)
            logger.critical("%s", self.motivo_asignacion)
            return
        aio.aplicar_en_memoria(asignacion)
        if datos["cambios"]:
            logger.warning("Asignación de E/S distinta de la de fábrica: %s",
                           ", ".join(f"{f}={aio.etiqueta(aio.funciones().get(f, ''), p, aio.base(f))}"
                                     if isinstance(p, int) else f"{f}={p!r}"
                                     for f, p in sorted(datos["cambios"].items())))
        # SPU-01: una función sin puerto no queda pendiente de verificar
        self.asignacion_pendiente = [f for f in datos["verificacion_pendiente"]
                                     if f in aio.funciones()
                                     and not self._sin_puerto(asignacion, f)]
        self.asignacion_modificada_en = str(datos.get("modificado_en") or "")
        if self.asignacion_pendiente:
            self.verificacion_asignacion = {"estado": "pendiente",
                                            "funciones": {f: "pendiente" for f in self.asignacion_pendiente}}
            self.alarma_asignacion_sin_verificar()

    @staticmethod
    def _sin_puerto(asignacion: dict, f: str) -> bool:
        """True solo si la función figura en la asignación con puerto None
        (SAF-05: una clave ausente no cuenta como sin puerto)."""
        from autoclave.core.runtime import asignacion_io as aio
        mapa = asignacion.get(aio.funciones()[f]) or {}
        return aio.base(f) in mapa and mapa[aio.base(f)] is aio.SIN_PUERTO

    def registrar_resultado_actualizacion(self) -> None:
        """ACT (2-dic): fila `software_actualizado` por la actualización pedida
        en el arranque anterior (backend/rutas/actualizacion.py). Nunca lanza."""
        db = getattr(self, "db", None)
        if db is None or getattr(self, "sin_base_de_datos", False):
            return
        try:
            from autoclave.core.runtime.actualizacion import registrar_resultado
            registrar_resultado(db, app_root() / "data")
        except Exception:
            logger.exception("No se pudo registrar el resultado de la actualización")

    def marcar_arranque_actualizacion_ok(self) -> bool:
        """ASI (8-dic): backend y pantallas arrancaron con esta versión; la
        tarea de sistema de actualización ya no la revierte.
        SAF-B05 (cierre de la beta, 9-dic, decisión de Cristian): devuelve
        False solo si hay una actualización en verificación y la marca no
        quedó escrita; la secuencia detiene entonces el arranque (sin
        liberar el control) para que la vuelta atrás de la tarea no mate un
        ciclo. Sin actualización en verificación, una marca fallida solo va
        al log. Nunca lanza."""
        from autoclave import _version as ver
        from autoclave.core.runtime import paquete_actualizacion as pa
        datos = app_root() / "data"
        try:
            if pa.marcar_arranque_ok(datos, ver.VERSION_SEMVER):
                return True
        except Exception:
            logger.exception("No se pudo marcar el arranque correcto de la versión")
        try:   # la carpeta del programa solo existe en el compilado
            programa = Path(sys.executable).parent if getattr(sys, "frozen", False) else None
            en_verificacion = pa.actualizacion_en_verificacion(datos, ver.VERSION_SEMVER, programa)
        except Exception:
            en_verificacion = True        # falla cerrada
        if en_verificacion:
            logger.error("Actualización %s en verificación sin marca de arranque escrita: "
                         "el arranque se detiene [%s]", ver.VERSION_SEMVER,
                         "ARR_ACTUALIZACION")
            return False
        logger.warning("No se pudo escribir la marca de arranque (sin actualización en "
                       "verificación: el arranque sigue)")
        return True

    def registrar_resultado_actualizacion_asi(self) -> None:
        """ASI (8-dic): fila de bitácora por lo que hizo la tarea de sistema en
        este arranque (aplicada, revertida o rechazada). Nunca lanza."""
        try:   # lo extraído que quedó de una aplicación ya hecha o rechazada
            from autoclave.core.runtime import paquete_actualizacion as pa
            pa.limpiar_sobrante(app_root() / "data")
        except Exception:
            logger.exception("No se pudo limpiar la preparación de la actualización")
        db = getattr(self, "db", None)
        if db is None or getattr(self, "sin_base_de_datos", False):
            return
        try:
            from autoclave.core.runtime import paquete_actualizacion as pa
            pa.registrar_resultado_asi(db, app_root() / "data")
        except Exception:
            logger.exception("No se pudo registrar el resultado de la actualización silenciosa")

    def _cargar_composicion_modulos(self) -> bool:
        """CMP-02..05: lee data/composicion_modulos.json (sin archivo, la base:
        CMP-04), la fija como vigente (enlace) y fija la capacidad de puertos.
        False (con CONFIGURACION_INVALIDA y `motivo_asignacion`) si el archivo
        está dañado o la composición no se admite todavía."""
        from autoclave.core.runtime import asignacion_io as aio
        from autoclave.core.runtime import composicion_modulos as cm
        self.archivo_composicion = cm.ArchivoComposicion(
            self.archivo_asignacion.ruta.with_name(cm.NOMBRE_ARCHIVO))
        self.composicion_modulos = None
        try:
            comp = self.archivo_composicion.leer()
            if not cm.admitida(comp):
                raise cm.ErrorComposicion(
                    "no_admitida", f"{cm.texto(comp)}: solo se admite la composición base hasta "
                                   f"validar otras en banco (BCO-02..04)")
        except cm.ErrorComposicion as e:
            cm.fijar_vigente(None)
            aio.fijar_capacidad(None)
            self.motivo_asignacion = f"Composición de módulos inválida: {e}"
            self.errores_asignacion = [{"codigo": f"composicion_{e.codigo}", "funcion": "",
                                        "puerto": None}]
            self.alarm_manager.activar(CONFIGURACION_INVALIDA, motivo=self.motivo_asignacion)
            logger.critical("%s", self.motivo_asignacion)
            return False
        cm.fijar_vigente(comp)
        aio.fijar_capacidad(cm.capacidad(comp))
        self.composicion_modulos = comp
        if comp.get("migrada"):
            logger.info("Composición de módulos: sin %s, rige la base (CMP-04): %s",
                        cm.NOMBRE_ARCHIVO, cm.texto(comp))
        else:
            logger.info("Composición de módulos del equipo: %s", cm.texto(comp))
        return True

    def registrar_migracion_asignacion(self) -> None:
        """AIN-05 (tanda 23): con la base abierta, UNA fila
        `asignacion_io_migrada` por la migración FORMATO 1 -> 2 de
        asignacion_io.json. La anotación queda en el propio archivo hasta que
        la fila se escribe, así no se pierde si la base no estaba lista ni se
        duplica en el siguiente arranque. Con la instalación sin terminar
        (SupresionInstalacion) el escritor no registra nada: la anotación se
        conserva y se registra en un arranque posterior. Nunca lanza."""
        from autoclave.core.runtime import asignacion_io as aio
        arch = getattr(self, "archivo_asignacion", None)
        db = getattr(self, "db", None)
        if not isinstance(arch, aio.ArchivoAsignacion) or db is None \
                or getattr(self, "sin_base_de_datos", False):
            return
        try:
            migracion = arch.migracion_sin_registrar()
            if not migracion:
                return
            movidos = {f: tuple(v) for f, v in (migracion.get("movidos") or {}).items()}
            fila = db.registrar_auditoria(
                "asignacion_io_migrada", usuario="sistema", entidad=arch.ruta.name,
                valor_anterior=aio.texto_movidos(movidos, aio.FORMATO_ANTERIOR) or None,
                valor_nuevo=aio.texto_movidos(movidos, aio.FORMATO) or None,
                detalle={"desde_formato": migracion.get("desde_formato"),
                         "a_formato": migracion.get("a_formato"), "en": migracion.get("en"),
                         "movidos": migracion.get("movidos")})
        except Exception:
            logger.exception("No se pudo registrar la migración de la asignación de E/S en audit_log")
            return
        if not fila:
            # filtrada por el escritor (instalación sin terminar): se reintenta
            logger.warning("Migración de la asignación de E/S sin fila en audit_log; se reintenta "
                           "en el siguiente arranque")
            return
        try:
            arch.marcar_migracion_registrada()
        except OSError:
            logger.exception("No se pudo marcar como registrada la migración de la asignación de E/S")

    # Salidas que aportan energía (vapor, aire comprimido): inhibidas mientras
    # haya una analógica reasignada sin verificar (SAF-02 de la re-revisión R8)
    # (aire_comprimido_chaqueta retirada en la tanda 11, D11-2)
    _SALIDAS_ENERGIA = ("vapor_generador", "vapor_caldera", "vapor_chaqueta", "vapor_camara",
                        "aire_comprimido_camara")
    _SALIDAS_VENTEO = ("descompresion_rapida", "descompresion_lenta", "descompresion_chaqueta",
                       "aire_admosferico_camara")

    def inhibir_salidas_sin_verificar(self) -> None:
        """SAF-02 (re-revisión R8): fuera de ciclo los lazos de PREPARACION y
        PREPARADO accionan salidas solos. Mientras queden funciones sin
        verificar, el control automático no enciende las salidas reasignadas
        sin verificar ni, si hay una analógica sin verificar, las que aportan
        energía a cámara o chaqueta. Abrir o cerrar sin verificar inhibe las
        dos de esa puerta. El venteo y el alivio no se inhiben nunca. El modo
        prueba sí puede encenderlas (para verificarlas).

        TMG-02 (4.ª vuelta): bajo el mismo lock que SEN-09 y leyendo los
        pendientes dentro de él, para que dos verificaciones simultáneas no
        dejen un conjunto viejo como último escrito."""
        with self.__dict__.setdefault("_lock_alarma_asignacion", threading.Lock()):
            self._inhibir_salidas_sin_verificar()

    def _inhibir_salidas_sin_verificar(self) -> None:
        from autoclave.core.runtime import asignacion_io as aio
        setdo = getattr(self, "setdo", None)
        if setdo is None:
            return
        pendientes = list(getattr(self, "asignacion_pendiente", []) or [])
        inhibidas = {aio.nombre_estado(aio.base(f)) for f in pendientes
                     if aio.funciones().get(f) == "DO"}
        if any(aio.funciones().get(f) == "AI" for f in pendientes):
            inhibidas |= set(self._SALIDAS_ENERGIA)
        # Tanda 24, revisión R (SAF-01): desde RSB-01 se puede reasignar el
        # propio paro de emergencia con el paro pulsado; hasta verificarlo,
        # su puerto nuevo podría leer "liberado" sin serlo: el control
        # automático no aporta energía (el venteo sigue, como con una AI)
        if any(aio.base(f) == "paro_emergencia" and aio.funciones().get(f) == "DI"
               for f in pendientes):
            inhibidas |= set(self._SALIDAS_ENERGIA)
        # SAF-02 (3.ª vuelta): abrir o cerrar sin verificar detiene todo
        # movimiento automático de esa puerta (sin cierre sin reapertura)
        for n in ("1", "2"):
            if {f"abrir_puerta_{n}", f"cerrar_puerta_{n}"} & inhibidas:
                inhibidas |= {f"abrir_puerta_{n}", f"cerrar_puerta_{n}"}
        # SAF-01 (3.ª vuelta): el venteo y el alivio nunca se inhiben, aunque
        # estén pendientes (el puerto viejo puede estar dañado: sin ellos no
        # habría venteo automático ni estado seguro)
        inhibidas -= set(self._SALIDAS_VENTEO)
        setdo.inhibidas = frozenset(inhibidas)
        if inhibidas:
            logger.warning("Reasignación de E/S sin verificar: control automático sin %s",
                           ", ".join(sorted(inhibidas)))

    def alarma_asignacion_sin_verificar(self) -> None:
        """Activa (o despeja, si ya no queda ninguna) SEN-09 con las funciones
        reasignadas sin verificar. Bajo un lock propio y leyendo los
        pendientes dentro de él (TMG-12 de la re-revisión R8)."""
        with self.__dict__.setdefault("_lock_alarma_asignacion", threading.Lock()):
            self._alarma_asignacion_sin_verificar()

    def _alarma_asignacion_sin_verificar(self) -> None:
        from autoclave.core.runtime import asignacion_io as aio
        pendientes = list(getattr(self, "asignacion_pendiente", []) or [])
        if not pendientes:
            self.alarm_manager.resolver(SEN_09)
            return
        memoria = aio.en_memoria()
        partes = []
        for f in pendientes:
            tipo, nombre = aio.separar(f)
            tipo = tipo or aio.funciones().get(f, "")
            puerto = (memoria.get(tipo) or {}).get(nombre)
            partes.append(f"{f} ({aio.etiqueta(tipo, puerto, nombre)})" if puerto else f)
        texto = ", ".join(partes)
        inst = self.alarm_manager.obtener(SEN_09)
        activa = inst is not None and getattr(getattr(inst, "estado", None), "name", "") == "ACTIVA"
        if not activa or (getattr(inst, "valores", None) or {}).get("funciones") != texto:
            self.alarm_manager.activar(SEN_09, funciones=texto)

    def observar_entradas_reasignadas(self, datos: dict) -> None:
        """SAF-02 (revisión R8): una entrada digital reasignada solo se puede
        dar por verificada si se vio cambiar en su puerto nuevo (el operador
        acciona el paro, abre y cierra la puerta...). Guarda el primer valor
        visto y marca la función al ver otro distinto."""
        from autoclave.core.runtime import asignacion_io as aio
        if not isinstance(datos, dict) or not datos.get("connected"):
            return
        raw = datos.get("raw_di") or []
        vistos = self.__dict__.setdefault("_di_primer_valor", {})
        cambio = self.__dict__.setdefault("asignacion_di_cambio", set())
        memoria = aio.en_memoria()
        for f in list(getattr(self, "asignacion_pendiente", None) or []):
            if aio.funciones().get(f) != "DI" or f in cambio:
                continue
            puerto = memoria["DI"].get(aio.base(f))
            if not puerto or puerto > len(raw):
                continue
            valor = raw[puerto - 1]
            if f not in vistos:
                vistos[f] = valor
            elif valor != vistos[f]:
                cambio.add(f)
                logger.info("Reasignación de E/S: %s cambió de estado en su puerto nuevo", f)

    def iniciar_vigilancia_asignacion(self, cada_s: float = 0.5, alarma_cada: int = 10) -> None:
        """Mientras queden funciones sin verificar: observa los cambios de las
        entradas digitales reasignadas y vuelve a activar SEN-09 si se
        resolvió (p. ej. al reconocer una FALLA). El inicio de ciclo ya está
        bloqueado por la condición registrada en el AlarmManager; la alarma
        solo mantiene visible el motivo."""
        if not getattr(self, "asignacion_pendiente", None) or                 getattr(self, "_hilo_alarma_asignacion", None) is not None:
            return

        def vigilar():
            vuelta = 0
            while getattr(self, "asignacion_pendiente", None):
                try:
                    if self.units is not None:
                        self.observar_entradas_reasignadas(self.units.get_all())
                    if vuelta % alarma_cada == 0:
                        self.alarma_asignacion_sin_verificar()
                except Exception:
                    logger.exception("Vigilancia de la reasignación de E/S")
                vuelta += 1
                time.sleep(cada_s)
            try:
                self.alarma_asignacion_sin_verificar()     # la despeja (TMG-12)
            except Exception:
                logger.exception("Vigilancia de la reasignación de E/S")
        self._hilo_alarma_asignacion = threading.Thread(
            target=vigilar, name="VigilanciaReasignacionIO", daemon=True)
        self._hilo_alarma_asignacion.start()

    def iniciar_verificacion_asignacion(self, plazo_s: float = 60.0, pausa_s: float = 1.0,
                                        reloj=time.monotonic, dormir=time.sleep) -> None:
        """Tras reiniciar por una reasignación: comprueba en un hilo que la
        módulo E/S envía el puerto nuevo de cada función (y, en las analógicas,
        una lectura válida), sin accionar nada, y lo registra en audit_log
        como "trama_presente" o "sin_respuesta". NO da la función por
        verificada (SAF-02/SEN-03 de la revisión R8: en DI/DO la trama siempre
        trae todos los puertos): la marca pendiente solo la quita el ingeniero
        (POST /io/assignment/verify). Plazo con time.monotonic()."""
        pendientes = list(getattr(self, "asignacion_pendiente", []) or [])
        if not pendientes or getattr(self, "_hilo_verificacion_io", None) is not None:
            return

        def verificar():
            from autoclave.core.runtime import asignacion_io as aio
            try:
                asignacion = aio.en_memoria()
                fin = reloj() + plazo_s
                resultado = {f: False for f in pendientes}
                conectado_desde = None
                while True:
                    datos = self.units.get_all() if self.units is not None else {}
                    if datos.get("connected"):
                        conectado_desde = conectado_desde if conectado_desde is not None else reloj()
                        # unas tramas después de conectar (AI/DI/DO cada 500 ms)
                        if reloj() - conectado_desde >= 2.0:
                            resultado = {f: aio.responde(f, asignacion, datos) for f in pendientes}
                            if all(resultado.values()):
                                break
                    else:
                        conectado_desde = None
                    if reloj() >= fin:
                        break
                    dormir(pausa_s)
                self._registrar_verificacion(resultado, asignacion)
            except Exception:
                logger.exception("Verificación de la reasignación de E/S")
                self.verificacion_asignacion = {"estado": "fallida",
                                                "funciones": {f: "sin_respuesta" for f in pendientes}}

        self.verificacion_asignacion = {"estado": "en_curso",
                                        "funciones": {f: "pendiente" for f in pendientes}}
        self._hilo_verificacion_io = threading.Thread(target=verificar, name="VerificacionReasignacionIO",
                                                      daemon=True)
        self._hilo_verificacion_io.start()

    def _registrar_verificacion(self, resultado: dict, asignacion: dict) -> None:
        from autoclave.core.runtime import asignacion_io as aio
        todas_ok = all(resultado.values())
        previas = (getattr(self, "verificacion_asignacion", None) or {}).get("funciones") or {}
        self.verificacion_asignacion = {
            "estado": "trama_presente" if todas_ok else "fallida",
            "funciones": {f: ("verificada" if previas.get(f) == "verificada"
                              else "trama_presente" if ok else "sin_respuesta")
                          for f, ok in resultado.items()}}
        for funcion, ok in sorted(resultado.items()):
            tipo, nombre = aio.separar(funcion)
            tipo = tipo or next((t for t in aio.TIPOS if nombre in asignacion.get(t, {})), "")
            puerto = (asignacion.get(tipo) or {}).get(nombre)
            try:
                self.db.registrar_auditoria(
                    "reasignacion_io_verificada", usuario="sistema", entidad=funcion,
                    valor_nuevo=aio.etiqueta(tipo, puerto, nombre) if puerto else None,
                    detalle={"resultado": "trama_presente" if ok else "sin_respuesta", "tipo": tipo,
                             "metodo": "automatico"})
            except Exception:
                logger.exception("No se pudo registrar la verificación de %s en audit_log", funcion)
        if todas_ok:
            logger.info("Reasignación de E/S: el módulo E/S envía el puerto nuevo de %s; falta la "
                        "verificación del ingeniero", ", ".join(sorted(resultado)))
        else:
            logger.error("Reasignación de E/S: sin respuesta en %s",
                         ", ".join(f for f, ok in sorted(resultado.items()) if not ok))

    # ── 5. verificando_calibracion ───────────────────────────────────────────

    def verificar_calibracion(self) -> None:
        """Sin valores por defecto silenciosos (§4.5): load_config() aceptaría
        un YAML vacío con los valores de AppConfig; aquí es un fallo."""
        ruta = calibration_path()
        try:
            with open(ruta, "r", encoding="utf-8") as f:
                datos = yaml.safe_load(f)
        except (OSError, yaml.YAMLError) as e:
            raise ErrorArranque(secuencia.ARR_CALIBRACION, f"{ruta}: {e}") from e
        if not datos:
            raise ErrorArranque(secuencia.ARR_CALIBRACION, f"{ruta}: archivo vacío")
        try:
            self.units = Units(ruta)
        except Exception as e:
            raise ErrorArranque(secuencia.ARR_CALIBRACION, f"{ruta}: {e}") from e

    # ── 6. abriendo_base_datos ───────────────────────────────────────────────

    def abrir_base_datos(self, intentos: int = secuencia.INTENTOS_BD) -> str | None:
        """Degradable: agotados los intentos, el backend sigue sin BD."""
        for intento in range(1, intentos + 1):
            try:
                self.db = DbManager()
                try:
                    # BIT-02 (tanda 17): sin perfil válido no se escribe en audit_log
                    self.db.instalacion_en_curso = SupresionInstalacion()
                except AttributeError:
                    logger.warning("La base no admite la supresión de la bitácora durante la instalación")
                self.releer_estado_fabrica()                   # DF-03 (modo fábrica)
                self.calibration_audit = SensorCalibrationAuditDB()
                self._numeracion_y_ciclos_interrumpidos()
                # O2a: valores vigentes de los parámetros del equipo (system_params).
                # DEU-01 (tanda 16): antes de auditar las migraciones, para que
                # los programas se revaliden con los límites vigentes del
                # equipo y uno incoherente (alivio bajado) quede dañado y no
                # se audite ni se reescriba.
                if self.config_manager is not None:
                    self.config_manager.vincular_bd(self.db)
                if self.cycle_manager is not None:
                    self.cycle_manager.revalidar_programas()   # DEU-01 (tanda 16)
                    self.auditar_migraciones_correctivas()     # C-04.4 (tanda 12)
                self.revisar_contrasenas_semilla()             # LIC-02 (licencia L0)
                self.registrar_migracion_asignacion()          # AIN-05 (tanda 23)
                self.registrar_resultado_actualizacion()       # ACT (2-dic)
                self.registrar_resultado_actualizacion_asi()   # ASI (8-dic)
                return None
            except BdBloqueadaError as e:
                logger.critical("%s", e)
                break
            except Exception as e:
                if es_base_corrupta(e):
                    # §7.7: se aparta (nunca se borra) y no se reintenta
                    try:
                        destino = apartar_base_corrupta(DB_DEFAULT)
                        logger.critical("Base de datos corrupta apartada en %s", destino)
                    except Exception:
                        logger.exception("No se pudo apartar la base de datos corrupta")
                    break
                logger.exception("Base de datos no disponible (intento %d de %d)", intento, intentos)
        # T8 (§7, D-03): el equipo opera sin base; los ciclos van al respaldo
        # JSONL y al ticket, con confirmación explícita en cada inicio
        self.db = BdNoDisponible()
        self.calibration_audit = BdNoDisponible()
        self.sin_base_de_datos = True
        self.contador_ciclos.sincronizar(None)
        self._marca_interrumpido = (self.contador_ciclos.en_curso()
                                    or getattr(self, "_marca_interrumpido", None))
        self.alarm_manager.activar(OPERANDO_SIN_BD)
        return secuencia.ARR_SIN_BD

    # ── modo fábrica (DF-03) ─────────────────────────────────────────────────

    def releer_estado_fabrica(self) -> str:
        """Lee de la base el estado del equipo ('FABRICA' | 'ENTREGADO') y lo
        guarda para /status. Sin base, con una base que no lo sabe leer o ante
        cualquier error, 'ENTREGADO'. Nunca lanza. Se llama al abrir la base;
        el cierre de fabricación (Etapa 5) reinicia el software, así que no
        hace falta releer en caliente."""
        estado = "ENTREGADO"
        try:
            lector = getattr(self.db, "estado_fabrica", None)
            if callable(lector) and lector() == "FABRICA":
                estado = "FABRICA"
        except Exception:
            logger.exception("No se pudo leer el estado de fábrica: se toma ENTREGADO")
        self._estado_fabrica = estado
        if estado == "FABRICA":
            logger.warning("El equipo está en MODO FÁBRICA")
        return estado

    def modo_fabrica(self) -> bool:
        """True solo con el estado FÁBRICA leído de una base disponible (DF-03:
        sin base o en el modo sin base, False)."""
        return self.sin_base_de_datos is not True and self._estado_fabrica == "FABRICA"

    # ── 7. conectando_modulos_es ─────────────────────────────────────────────

    def construir_control(self, al_cancelar_prueba=None) -> None:
        """Abre el enlace de E/S, construye puertas, registro de ciclo y ControlLoop,
        y arranca el loop. `al_cancelar_prueba` se registra antes de start(),
        para no perder un paro que llegue en el primer tick."""
        # MOD-01 (tanda 19): enlace de E/S (Modbus, único desde la tanda 20,
        # T20-03); el atributo conserva el nombre `serial` (decisión T20-03) para no
        # tocar a los llamadores
        self.serial = build_enlace(self.units, al_conectar=self._al_conectar_modulo_es)
        # V20-s1-04 (corrector r1 de la tanda 20, DECISIÓN SIN CONFIRMAR): el
        # enlace no reinicia el módulo (ADB-04) mientras la máquina esté en
        # CICLO; la conexión queda sin verificar hasta salir del ciclo. Se
        # asigna tras build_enlace (firma sin cambios): hasta aquí la máquina
        # no puede estar en CICLO y el defecto del enlace (permitir) equivale.
        self.serial.reinicio_permitido = self.reinicio_modulo_permitido
        self.setdo = SetOutput(self.serial, self.estado, profile=self.profile)
        self.inhibir_salidas_sin_verificar()     # R8: SAF-02 de la re-revisión

        self.doors = [
            create_door(
                config=self.config_manager,
                io={
                    "cfg":           cfg,
                    "estado":        self.estado,
                    "setdo":         self.setdo,
                    "alarm_manager": self.alarm_manager,
                }
            )
            for cfg in (build_doors_cfg(self.profile, bloqueado=True) if self.motivo_asignacion
                        else build_doors_cfg(self.profile))
        ]

        # Servicio de dominio (ÚNICO)
        self.servicio_puertas = ServicioPuertas(
            doors=self.doors,
            estado=self.estado,
            profile=self.profile,
            logger=logger,
            config = self.config_manager,
            programas=self.programas_para_seguridad,
            temp_max_ciclo=self.temp_max_tras_ciclo,
            estado_seguro_activo=self.estado_seguro_activo,
            # S9, revisión ★ pasada 2 R2-M3: la apertura evalúa la cámara con
            # la presión al día (sin ControlLoop todavía: no vigente)
            presion_vigente=self.presion_vigente,
            # Hotfix ES (revisión, ALTA): sin puertas tras soltar un paro real
            # hasta "Confirmar"
            paro_sin_confirmar=self.paro_sin_confirmar,
            # 9-dic: PUE-08, las dos puertas abiertas a la vez
            alarm_manager=self.alarm_manager,
        )

        # Data logger (SQLite) + impresión en tiempo real
        # Ajuste 27-nov: la cola de la impresora se reasocia sola a la
        # impresora USB conectada y no se envía a una cola sin conexión
        try:
            from autoclave.devices.printer import win32_printer
            win32_printer.activar_autocorreccion()
        except Exception:
            logger.exception("No se pudo activar la autocorrección de la impresora")
        self.realtime_printer = RealtimePrinter()
        self.cycle_logger = CycleLogger(
            db            = self.db,
            estado        = self.estado,
            config        = self.config_manager,
            profile       = self.profile,
            cycle_manager = self.cycle_manager,
            printer       = self.realtime_printer,
            contador      = self.contador_ciclos,
            respaldo      = self.respaldo_ciclos,
            sin_base_de_datos = self.sin_base_de_datos,
            # TMG-01 de T8: la base del ciclo se escribe fuera del hilo del lazo
            ejecutar_bd   = EscritorBD(),
            # S3d: el respaldo (con su fsync) en su propio hilo FIFO, sin límite
            ejecutar_respaldo = EscritorBD(maximo=0, nombre="CycleLoggerRespaldo"),
        )
        # S3c (tanda 2): una base que falla en caliente activa OPERANDO_SIN_BD
        self.cycle_logger.al_fallar_bd = self.bd_fallo_en_caliente
        # Historial persistente de alarmas (spec 2026-10-06 §6). El ciclo en
        # curso se lee al aparecer cada alarma. FC-03 (tanda 21): toda alarma
        # que aparece en CICLO queda con su ciclo, también antes de que la base
        # fije el id y después del cierre mientras se espera la confirmación
        # (el id pendiente se resuelve en el hilo escritor del historial).
        self.historial_alarmas = HistorialAlarmas(
            self.db, self.alarm_manager,
            ciclo_actual=self.cycle_logger.ciclo_para_alarma,
        )

        self.control_loop = ControlLoop(
            units=self.units,
            door_service=self.servicio_puertas,
            doors=self.doors,
            estado=self.estado,
            link=self.serial,
            set_do=self.setdo,
            alarm_manager=self.alarm_manager,
            cycle_manager=self.cycle_manager,
            config_manager=self.config_manager,
            cycle_logger=self.cycle_logger,
            cap=self.cap,
            realtime_printer=self.realtime_printer,
            profile=self.profile,
            arranque_liberado=self.arranque_liberado,   # tanda 26, ARQ-D2
        )
        if al_cancelar_prueba is not None:
            self.control_loop.al_cancelar_modo_prueba(al_cancelar_prueba)
        # R8: asignación de E/S vigente ilegible o inválida: bloqueado hasta
        # restaurar la de fábrica (Opciones avanzadas) y reiniciar
        if getattr(self, "motivo_asignacion", ""):
            self.control_loop.bloquear_por_configuracion(self.motivo_asignacion)
        # Fin de ciclo §15: paro, confirmación y estado seguro en audit_log
        self.control_loop.al_evento_seguridad = self._auditar_evento_seguridad
        # 3-dic: en modo fábrica el modo prueba mueve las puertas sin la cámara segura
        self.control_loop.modo_fabrica = self.modo_fabrica
        # T2-b (tanda 7): DESPEJAR de COM-02/03 exige el enlace de vuelta en "ok"
        self.alarm_manager.enlace_ok = self._enlace_confirmado_ok
        # E4 (D-08; SAF-01 de T6): el programa del ciclo interrumpido, si no
        # el del último ciclo registrado y, si no, uno conservador (líquido,
        # solo la lenta) cuenta para NO ABRIR hasta que la cámara sea segura.
        # Hotfix ES (6-nov) y unión con la tanda 28 (D1, D2, D5): ya no corre
        # ningún protocolo de arranque; si hubo un ciclo interrumpido (A9)
        # solo se informa en el log y en la bitácora.
        self.control_loop.recuperar_ciclo_interrumpido(
            self._programa_para_arranque(), interrumpido=self.hubo_ciclo_interrumpido())
        self.control_loop.start()
        self.iniciar_verificacion_asignacion()   # R8: solo tras una reasignación
        self.iniciar_vigilancia_asignacion()
        self.iniciar_vigilancia_mantenimiento()
        self.iniciar_vigilancia_impresora()
        self.registrar_presentacion_tickets()

    def reinicio_modulo_permitido(self) -> bool:
        """V20-s1-04: el enlace Modbus puede reiniciar el módulo de E/S
        (ADB-04) solo fuera de CICLO. Corre en el hilo del enlace; ante
        cualquier error, False (falla cerrada)."""
        try:
            return self.estado.get_machine_state() != GlobalState.CICLO
        except Exception:
            logger.exception("No se pudo consultar el estado de la máquina para el reinicio "
                             "del módulo de E/S")
            return False

    def _al_conectar_modulo_es(self, modulo_es: dict) -> None:
        """Cada handshake completo con el módulo E/S: registro en
        audit_log y comparación con el board_id del perfil (FW-D7). Un
        módulo E/S distinto o sin registrar es solo advertencia en la versión
        1.0 (no bloquea). Corre en el hilo de supervisión del enlace."""
        emparejada = modulo_es_emparejado(getattr(self, "profile", None), modulo_es.get("id"))
        board_id = getattr(getattr(self, "profile", None), "board_id", None)
        if not emparejada:
            logger.warning(
                "Módulo E/S %s no emparejado con el equipo (board_id del perfil: %s). "
                "Registrarlo con tools/emparejar_modulo_es.py si es el correcto.",
                modulo_es.get("id"), board_id or "sin registrar")
        db = getattr(self, "db", None)
        if db is None:
            return
        try:
            db.registrar_auditoria(
                "tarjeta_conectada",        # persistido (MES-03.2): evento de audit_log
                usuario="sistema",
                entidad="tarjeta_es",       # persistido (MES-03.2): entidad de audit_log
                valor_nuevo=dict(modulo_es),
                detalle={"emparejada": emparejada, "board_id": board_id},
            )
        except Exception:
            logger.exception("No se pudo registrar la conexión del módulo E/S en audit_log")

    def programa_para_sensores(self):
        """Programa del sensor Principal (tanda §1.1). Antes de construir el
        ControlLoop, el seleccionado; sin ninguno, None (= temp_camara)."""
        loop = getattr(self, "control_loop", None)
        if loop is not None:
            return loop.programa_para_sensores()
        cm = getattr(self, "cycle_manager", None)
        return getattr(cm, "selected_cycle", None)

    def _enlace_confirmado_ok(self) -> bool:
        """T2-b: el enlace con el módulo E/S volvió a "ok" (3 tramas vigentes
        seguidas). Sin lazo de control, False (falla cerrada)."""
        return getattr(getattr(self, "control_loop", None), "enlace_confirmado_ok", False) is True

    def _auditar_evento_seguridad(self, evento: str, detalle: dict) -> None:
        """Lo llama el tick del ControlLoop: la escritura en SQLite va en un
        hilo propio para no detener el lazo (eventos poco frecuentes)."""
        def escribir():
            try:
                self.db.registrar_auditoria(evento, usuario="sistema", entidad="estado_seguro",
                                            detalle=detalle or None)
            except Exception:
                logger.exception("No se pudo registrar %s en audit_log", evento)
        threading.Thread(target=escribir, name="AuditoriaEstadoSeguro", daemon=True).start()

    @property
    def contador_ciclos(self) -> ContadorCiclos:
        """Contador persistente de ciclos (E4, §7.5): data/ciclo_contador.json."""
        if getattr(self, "_contador_ciclos", None) is None:
            self._contador_ciclos = ContadorCiclos(app_root() / "data" / "ciclo_contador.json")
        return self._contador_ciclos

    @property
    def mantenimiento(self):
        """Servicio de próximo mantenimiento (M1, tanda 3). Solo informa:
        nunca interviene en un ciclo."""
        with _LOCK_MANTENIMIENTO:     # una sola instancia (hilo de vigilancia y HTTP)
            if getattr(self, "_mantenimiento", None) is None:
                from autoclave.core.runtime.servicio_mantenimiento import ServicioMantenimiento
                self._mantenimiento = ServicioMantenimiento(
                    app_root() / "data" / "mantenimiento.json",
                    db=lambda: self.db,
                    instalado_en=lambda: getattr(self.profile, "created_at", None),
                    contador_ciclos=self.contador_ciclos,
                    alarm_manager=self.alarm_manager)
            return self._mantenimiento

    @property
    def config_impresora(self):
        """Bandera `habilitada` de la impresora (B5, tanda 4): data/impresora.json."""
        with _LOCK_MANTENIMIENTO:
            if getattr(self, "_config_impresora", None) is None:
                from autoclave.core.runtime.vigilancia_impresora import ConfigImpresora
                self._config_impresora = ConfigImpresora(app_root() / "data" / "impresora.json")
            return self._config_impresora

    @property
    def config_correo_equipo(self):
        """O2g (tanda 6): destinatarios e interruptor del correo, data/correo_equipo.json."""
        with _LOCK_MANTENIMIENTO:
            if getattr(self, "_config_correo_equipo", None) is None:
                from autoclave.core.runtime.config_correo_equipo import ConfigCorreoEquipo
                from autoclave.ui_qml.exportacion import config_correo
                self._config_correo_equipo = ConfigCorreoEquipo(
                    config_correo.RUTA_EQUIPO,
                    semilla=lambda: config_correo.cargar(clave=lambda: None,
                                                         ruta_equipo=os.devnull).destinos)
            return self._config_correo_equipo

    @property
    def estado_red(self):
        """O2g (tanda 6): estado de red en solo lectura (cache de 10 s)."""
        with _LOCK_MANTENIMIENTO:
            if getattr(self, "_estado_red", None) is None:
                from autoclave.core.runtime.estado_red import EstadoRed
                self._estado_red = EstadoRed()
            return self._estado_red

    @property
    def config_idioma(self):
        """I1 (tanda 5): idioma de la interfaz y de las salidas, data/idioma.json."""
        with _LOCK_MANTENIMIENTO:
            if getattr(self, "_config_idioma", None) is None:
                from autoclave.core.runtime.config_idioma import ConfigIdioma
                self._config_idioma = ConfigIdioma(app_root() / "data" / "idioma.json")
            return self._config_idioma

    @property
    def config_tema(self):
        """Modo oscuro (OSC-02): tema de la interfaz QML, data/tema.json."""
        with _LOCK_MANTENIMIENTO:
            if getattr(self, "_config_tema", None) is None:
                from autoclave.core.runtime.config_tema import ConfigTema
                self._config_tema = ConfigTema(app_root() / "data" / "tema.json")
            return self._config_tema

    @property
    def laboratorio(self):
        """LAB (2-dic): servicio del Software de laboratorio. Lee
        data/laboratorio.json una vez (ausente o inválido = deshabilitado,
        sin error); el hilo trabajador solo arranca habilitado."""
        with _LOCK_MANTENIMIENTO:
            if getattr(self, "_laboratorio", None) is None:
                from autoclave.core.runtime.laboratorio import configuracion
                from autoclave.core.runtime.laboratorio.cola import ColaLaboratorio, NOMBRE_ARCHIVO
                from autoclave.core.runtime.laboratorio.servicio import ServicioLaboratorio
                datos = app_root() / "data"
                config = configuracion.leer(datos / configuracion.NOMBRE_ARCHIVO)
                if not config.habilitado and config.motivo not in ("sin_archivo", "deshabilitado"):
                    logger.warning("Laboratorio: configuración inválida (%s); queda deshabilitado",
                                   config.motivo)
                self._laboratorio = ServicioLaboratorio(
                    config, ColaLaboratorio(datos / NOMBRE_ARCHIVO),
                    obtener_db=lambda: getattr(self, "db", None))
            return self._laboratorio

    @property
    def config_unidades(self):
        """U1 (tanda 5): unidades de presentación, data/unidades.json."""
        with _LOCK_MANTENIMIENTO:
            if getattr(self, "_config_unidades", None) is None:
                from autoclave.core.runtime.unidades import ConfigUnidades
                self._config_unidades = ConfigUnidades(app_root() / "data" / "unidades.json")
            return self._config_unidades

    def registrar_presentacion_tickets(self) -> None:
        """I3 (tanda 5): el ticket usa el idioma y las unidades vigentes al
        generarlo. P_atm fuera de 50-110 kPa cuenta como ausente."""
        from autoclave.core.runtime.unidades import p_atm_valida
        from autoclave.services.domain.logging import ticket_formatter as tf

        def proveedor():
            unidades = self.config_unidades.leer()
            try:
                p_atm = p_atm_valida(self.config_manager.get("presion_admosferica"))
            except Exception:
                p_atm = None
            return tf.Presentacion(self.config_idioma.leer(), unidades["temperatura"],
                                   unidades["presion"], p_atm)
        tf.fijar_proveedor(proveedor)

        # X9 (tanda 9, D9-13.4): nombre de un programa de fábrica en el ticket
        def resolutor_nombre(cycle_id, nombre):
            from types import SimpleNamespace
            return self.cycle_manager.nombre_clave_de(
                SimpleNamespace(id=cycle_id, name=nombre, nombre_clave=None))
        tf.fijar_resolutor_nombre(resolutor_nombre)

    def iniciar_vigilancia_impresora(self) -> None:
        """B5 (tanda 4): verifica una vez, en un hilo con plazo de 5 s, que la
        impresora esté presente (solo si está habilitada) y avisa sin bloquear.
        Idempotente; un fallo se registra y no afecta nada más."""
        if getattr(self, "_vigilancia_impresora", None) is not None:
            return
        try:
            from autoclave.core.runtime.vigilancia_impresora import VigilanciaImpresora
            self._vigilancia_impresora = VigilanciaImpresora(self.config_impresora,
                                                             self.alarm_manager)
            self._vigilancia_impresora.iniciar()
        except Exception:
            logger.exception("No se pudo iniciar la verificación de la impresora")

    def aplicar_config_impresora(self) -> None:
        """P2 (tanda 5): la bandera cambió; el aviso se ajusta sin reiniciar."""
        vig = getattr(self, "_vigilancia_impresora", None)
        if vig is None:
            self.iniciar_vigilancia_impresora()
        else:
            vig.aplicar_configuracion()

    def iniciar_vigilancia_mantenimiento(self, cada_s: float = 600.0) -> None:
        """Evalúa el aviso de mantenimiento vencido al arrancar y cada 10 min
        (hilo daemon; un fallo se registra y no afecta nada más)."""
        if getattr(self, "_hilo_mantenimiento", None) is not None:
            return                       # idempotente
        self.mantenimiento               # instancia antes de lanzar el hilo
        try:
            self.mantenimiento.migrar_valores_provisionales()   # B3 (tanda 4)
        except Exception:
            logger.exception("Migración de intervalos de mantenimiento")

        def vigilar():
            while True:
                try:
                    self.mantenimiento.evaluar_alarma()
                except Exception:
                    logger.exception("Vigilancia de mantenimiento")
                time.sleep(cada_s)
        self._hilo_mantenimiento = threading.Thread(
            target=vigilar, name="VigilanciaMantenimiento", daemon=True)
        self._hilo_mantenimiento.start()

    @property
    def respaldo_ciclos(self) -> RespaldoCiclos:
        """Respaldo JSONL por ciclo (T8, §7.4): data/respaldo_ciclos/."""
        if getattr(self, "_respaldo_ciclos", None) is None:
            self._respaldo_ciclos = RespaldoCiclos(app_root() / "data" / "respaldo_ciclos",
                                                   al_fallar=self._respaldo_fallido)
        return self._respaldo_ciclos

    def bd_fallo_en_caliente(self, motivo: str) -> None:
        """S3c (tanda 2, T8 SAF-03): la base de datos falló con el equipo en
        marcha. Se pasa al modo sin base como si hubiera arrancado así: alarma
        no bloqueante OPERANDO_SIN_BD, el siguiente ciclo pide confirmación y
        lleva la leyenda "SIN OPERADOR / SIN BD", y calibración, parámetros y
        altas quedan bloqueados. El ciclo en curso NO se detiene: sigue en el
        respaldo JSONL y en el ticket. Idempotente; lo llama el hilo de
        escritura de la base."""
        with self._lock_sin_bd:
            if self.sin_base_de_datos:
                return
            self.sin_base_de_datos = True
        logger.critical("La base de datos falló en caliente (%s): se opera sin base", motivo)
        if getattr(self, "cycle_logger", None) is not None:
            self.cycle_logger.sin_base_de_datos = True
        # Como si hubiera arrancado sin base: los endpoints que usan context.db
        # (altas, historial, reportes...) responden 503 en vez de fallar al azar.
        # La referencia real se conserva para cerrarla al apagar; el logger y el
        # historial de alarmas mantienen la suya.
        self.db_real = self.db
        self.db = BdNoDisponible()
        self.calibration_audit = BdNoDisponible()
        try:
            self.alarm_manager.activar(OPERANDO_SIN_BD)
        except Exception:
            logger.exception("No se pudo activar OPERANDO_SIN_BD")

    def _respaldo_fallido(self, error: str) -> None:
        """SAF-01 de T8: alarma SIS-03 (aviso, despeje manual)."""
        try:
            self.alarm_manager.activar(SIS_03, error=error)
        except Exception:
            logger.exception("No se pudo activar la alarma de respaldo")

    def _reimportar_respaldos(self) -> None:
        """T8 (§7.4): ciclos del respaldo que no están en la base (ciclos sin
        base de datos o con la base caída a mitad de ciclo) se reimportan;
        idempotente por uuid."""
        try:
            r = reimportar(self.respaldo_ciclos, self.db, MOTIVO_INTERRUMPIDO)
        except Exception:
            logger.exception("No se pudieron reimportar los respaldos de ciclos")
            # A9-R3 (tanda 28): sin saber qué había en el respaldo, falla segura
            self._respaldo_interrumpido = True
            return
        # A9-R3 (tanda 28): un respaldo importado sin cierre quedó INTERRUMPIDO
        # (no lo vuelve a ver cerrar_ciclos_interrumpidos: ya tiene fecha de
        # fin). Uno que no se pudo reimportar tampoco se sabe: falla segura
        # (DECISIÓN SIN CONFIRMAR). Se acumula entre los intentos de la etapa 6.
        if r.get("interrumpidos") or r.get("errores"):
            self._respaldo_interrumpido = True
        for clave, evento in (("importados", "ciclo_reimportado"),
                              ("completados", "ciclo_completado_desde_respaldo")):
            for uuid_ciclo in r.get(clave, []):
                logger.warning("Ciclo %s: %s", uuid_ciclo, evento)
                try:
                    self.db.registrar_auditoria(evento, usuario="sistema",
                                                entidad=f"ciclo/{uuid_ciclo}")
                except Exception:
                    logger.exception("No se pudo auditar %s", evento)
        for nombre in r["errores"]:
            logger.error("Respaldo de ciclo %s no reimportado; se reintenta al arrancar", nombre)

    def _numeracion_y_ciclos_interrumpidos(self) -> None:
        """E4 (D-08, PF-17): sincroniza el contador con la base y cierra como
        INTERRUMPIDO todo ciclo sin fecha de fin. El último se recupera al
        construir el control: si la cámara no es segura, arranca en estado
        seguro con confirmación (nunca se reanuda el ciclo)."""
        try:
            self.contador_ciclos.sincronizar(self.db.max_numero_ciclo())
        except Exception:
            logger.exception("No se pudo sincronizar el contador de ciclos")
        # TMG-03 de T6: marca persistente, independiente de la base. A9-R3
        # (tanda 28): un segundo intento de la etapa 6 no olvida lo del primero
        self._marca_interrumpido = (self.contador_ciclos.en_curso()
                                    or getattr(self, "_marca_interrumpido", None))
        self._reimportar_respaldos()
        try:
            cerrados = self.db.cerrar_ciclos_interrumpidos(MOTIVO_INTERRUMPIDO)
        except Exception:
            logger.exception("No se pudieron cerrar los ciclos interrumpidos")
            self._cierre_interrumpidos_fallido = True     # A9: falla segura
            return
        self._cierre_interrumpidos_fallido = False
        for fila in cerrados:
            logger.error("Ciclo #%s (id %s) interrumpido: cerrado al arrancar",
                         fila.get("numero_ciclo"), fila.get("id"))
            try:
                self.db.registrar_auditoria("ciclo_interrumpido", usuario="sistema",
                                            entidad=f"ciclo/{fila.get('id')}",
                                            detalle={"numero": fila.get("numero_ciclo"),
                                                     "programa": fila.get("tipo_ciclo")})
            except Exception:
                logger.exception("No se pudo auditar el ciclo interrumpido")
        # A9-R3 (tanda 28): el segundo intento de la etapa 6 ya no ve los
        # ciclos que cerró el primero; se conserva el que cerró antes
        self._ciclo_interrumpido = (cerrados[-1] if cerrados
                                    else getattr(self, "_ciclo_interrumpido", None))

    def hubo_ciclo_interrumpido(self) -> bool:
        """Tanda 28 (A9): True si el arranque cerró un ciclo sin fecha de fin,
        la marca persistente del contador dice que había un ciclo en curso o
        un respaldo se importó sin cierre (A9-R3). Unión hotfix ES (D2): solo
        informa (log y bitácora de arranque_camara_no_segura); ya no decide
        ningún protocolo y la marca de estado seguro de A9-R1 se retiró.
        Falla segura (DECISIÓN SIN CONFIRMAR en lo no listado por el prompt): sin base de datos (OPERANDO_SIN_BD), si
        el cierre de ciclos o la reimportación fallaron o si nunca se
        consultó, se trata como interrumpido."""
        try:
            if getattr(self, "sin_base_de_datos", False) is not False:
                logger.warning("Arranque: sin base de datos; se trata como ciclo interrumpido "
                               "(A9, falla segura)")
                return True
            if not hasattr(self, "_ciclo_interrumpido"):
                logger.warning("Arranque: no se pudo saber si hubo un ciclo interrumpido; "
                               "se trata como interrumpido (A9, falla segura)")
                return True
            if getattr(self, "_cierre_interrumpidos_fallido", False) is not False:
                logger.warning("Arranque: el cierre de los ciclos interrumpidos falló; se trata "
                               "como interrumpido (A9, falla segura)")
                return True
            if getattr(self, "_respaldo_interrumpido", False) is not False:
                logger.warning("Arranque: respaldo de ciclo sin cierre o no reimportado; se "
                               "trata como interrumpido (A9-R3)")
                return True
            return bool(self._ciclo_interrumpido or getattr(self, "_marca_interrumpido", None))
        except Exception:
            logger.exception("Arranque: error al consultar el ciclo interrumpido; se trata "
                             "como interrumpido (A9, falla segura)")
            return True

    def _programa_del_ciclo_interrumpido(self):
        """Reconstruye el programa con el que corría el ciclo interrumpido:
        la instantánea (v3) o, en filas anteriores, el programa cargado con
        la asignación de sensores registrada (v2)."""
        fila = getattr(self, "_ciclo_interrumpido", None)
        marca = getattr(self, "_marca_interrumpido", None)
        if not fila and marca:
            # Sin fila en la base (base caída o bloqueada): la marca del contador
            if marca.get("programa"):
                try:
                    return Cycle.desde_instantanea(marca["programa"])
                except Exception:
                    logger.exception("Instantánea de la marca de ciclo ilegible")
            return _programa_desconocido()
        if not fila:
            return None
        try:
            if fila.get("programa_json"):
                return Cycle.desde_instantanea(json.loads(fila["programa_json"]))
            base = self.cycle_manager.cycles.get(fila.get("tipo_ciclo"))
            if base is None:
                return None
            programa = base.copia()
            if fila.get("asignacion_sensores"):
                programa.sensores, _ = interpretar_asignacion(json.loads(fila["asignacion_sensores"]))
            return programa
        except Exception:
            logger.exception("No se pudo reconstruir el programa del ciclo interrumpido")
            return None

    def _programa_para_arranque(self):
        programa = self._programa_del_ciclo_interrumpido()
        if programa is None:
            try:
                recientes = self.db.get_ciclos_recientes(1)
                fila = dict(recientes[0]) if recientes else None
                if fila and fila.get("programa_json"):
                    programa = Cycle.desde_instantanea(json.loads(fila["programa_json"]))
            except Exception:
                logger.exception("No se pudo leer el último ciclo registrado")
        if programa is None:
            return _programa_desconocido()
        # SAF-05 de T6: sin tipo de carga registrado, se recupera como líquido
        if programa.get_param("globals", "tipo_carga") is None:
            programa.parameters.setdefault("globals", {})["tipo_carga"] = {"value": "liquido"}
        return programa

    def programas_para_seguridad(self) -> list:
        """Programas cuyos Principales deciden apertura y cámara segura
        (SAF-01 de T3). Antes de construir el ControlLoop, el seleccionado."""
        loop = getattr(self, "control_loop", None)
        if loop is not None:
            return loop.programas_para_seguridad()
        cm = getattr(self, "cycle_manager", None)
        seleccionado = getattr(cm, "selected_cycle", None)
        return [seleccionado] if seleccionado is not None else []

    def presion_vigente(self) -> bool:
        """S9 (revisión ★ pasada 2 R2-M3): presión de cámara al día según el
        ControlLoop; False antes de construirlo (falla cerrada)."""
        loop = getattr(self, "control_loop", None)
        return loop is not None and loop.presion_vigente is True

    def estado_seguro_activo(self) -> bool:
        loop = getattr(self, "control_loop", None)
        return bool(loop is not None and loop.estado_seguro.activo)

    def paro_sin_confirmar(self) -> bool:
        """Hotfix ES (revisión, ALTA): paro real soltado y sin "Confirmar".
        Sin ControlLoop todavía no hay paro visto: False."""
        loop = getattr(self, "control_loop", None)
        return loop is not None and loop.estado_seguro.esperando_confirmacion() is True

    def temp_max_tras_ciclo(self):
        loop = getattr(self, "control_loop", None)
        return loop.temp_max_tras_ciclo() if loop is not None else None

    @property
    def enlace(self):
        """Alias de `serial` (MOD-01, tanda 19): el enlace de E/S."""
        return self.serial

    def es_conectada(self) -> bool:
        return self.serial is not None and self.serial.is_connected()

    def sensores_arranque_sin_lectura(self) -> list[str]:
        """Tanda 26 (ARQ-D8, DECISIÓN SIN CONFIRMAR: los criterios de la §6 de
        planeacion_arranque_y_modo_sin_bd.md no están cerrados): canales
        críticos sin lectura vigente para la etapa 8. Principal del programa
        seleccionado, presión de cámara y presión de chaqueta si el equipo la
        tiene (mismo criterio que presion_sin_lectura.canales_vigilados).
        Lectura vigente = el lazo publica datos al día con la trama AI vigente
        y el valor es válido y distinto de 0 (0 = sin señal, como en
        PREPARACION). Solo lee: no toca alarmas ni salidas."""
        from autoclave.core.runtime import presion_sin_lectura
        from autoclave.core.runtime.lectura import lectura_valida
        from autoclave.core.runtime.sensores_ciclo import sensor_principal
        loop = self.control_loop
        vigente = loop is not None and getattr(loop, "presion_vigente", False) is True
        try:
            principal = sensor_principal(self.cycle_manager.get_selected_cycle())
        except Exception:
            logger.exception("Arranque: no se pudo leer el Principal del programa seleccionado")
            principal = "temp_camara"
        canales = [("temp", principal)] + [("pres", c) for c in
                                            presion_sin_lectura.canales_vigilados()]
        faltan = []
        for tipo, canal in canales:
            lecturas = self.estado.sensores_temp if tipo == "temp" else self.estado.sensores_pres
            valor = lecturas.get(canal) if vigente else None
            if not lectura_valida(valor) or valor == 0:
                faltan.append(canal)
        return faltan

    def _validar_configuracion(self) -> str | None:
        """Configuración inválida (valores fuera de rango): alarma
        CONFIGURACION_INVALIDA y devuelve el motivo. En el arranque por etapas
        es un fallo bloqueante de "cargando_configuracion": la secuencia se
        detiene antes de construir el control. Si el ControlLoop ya existe,
        además se bloquea (sin puertas ni máquina de estados, todo apagado)."""
        errores = errores_config_arranque(self.config_manager)
        if not errores:
            return None
        motivo = "; ".join(errores)
        self.alarm_manager.activar(CONFIGURACION_INVALIDA, motivo=motivo)
        control_loop = getattr(self, "control_loop", None)
        if control_loop is not None:
            control_loop.bloquear_por_configuracion(motivo)
        return motivo
