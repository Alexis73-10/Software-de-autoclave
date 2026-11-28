from autoclave.state_machine.alarms.catalogo import (
    PRE_01, PRE_02, PRE_03, PRE_04, PRE_06, PUE_01, SEN_01, SIS_01,
    SUM_02, SUM_03, SUM_04, SUM_05, SUM_06, nombre_legible,
)
from autoclave.state_machine.states.control_banda import (evaluar_banda, ConfirmadorApagado,
                                                          carga_liquida, aplicar_venteo,
                                                          cerrar_lenta_propia,
                                                          CondicionSostenida, leer_tiempo_estable,
                                                          puertas_confirmadas_cerradas)
from autoclave.core.runtime import vigencia_ai
from autoclave.state_machine.states import vaciado_chaqueta
from autoclave.core.managers import limites_equipo
from autoclave.core.runtime.lectura import lectura_valida
from autoclave.core.runtime import camara_segura
from autoclave.core.runtime import presion_sin_lectura
from autoclave.core.runtime.sensores_ciclo import (
    SENSORES as SENSORES_CICLO, programas_para_sen03, vigilar_en_uso_fuera_de_ciclo,
)
from autoclave.installation.profile import (entrada_requerida, numero_puertas, sensores_empaque,
                                            sonda_instalada)
import logging
import time

logger = logging.getLogger(__name__)

_ESTADO = "Preparado"
_SUMINISTROS = {"agua_bomba": SUM_03, "agua_generador": SUM_04, "aire_comprimido": SUM_05}


class preparado_state:
    def __init__(self, alarm_manager, estado, set_do, cycle, config, profile=None):
        self.cycle = cycle
        self.alarm_manager = alarm_manager
        self.estado = estado
        self.set_do = set_do
        self.config = config
        # Perfil de instalación (E1): entradas de suministro y puertas.
        # None = comportamiento previo (todo requerido, 2 puertas con empaque).
        self.profile = profile
        # Callable -> programas cuyos Principales deciden "cámara segura"
        # (T3/T4). Lo fija la StateMachine; None = el programa seleccionado.
        self.programas_seguridad = None
        self.temp_max_ciclo = None      # callable: temp_max del último ciclo (SAF-04 de T4)


        # Timer de estabilidad
        self.timer_estabilidad = None

        # Confirmadores de apagado (evitan chattering de valvula)
        self._confirmador_chaqueta = ConfirmadorApagado()
        self._confirmador_drenaje = ConfirmadorApagado()
        self._confirmador_aire_camara = ConfirmadorApagado()
        # T29-02: PRE-03/PRE-04 solo si la condición dura tiempo_estable seguido
        self._sostenida_pre03 = CondicionSostenida()
        self._sostenida_pre04 = CondicionSostenida()
        # T29-08: DI vigentes del tick (las fija run()) y aire abierto por la
        # regla de puertas cerradas (para cerrarlo sin lectura de presión)
        self._di_vigentes = False
        self._aire_reposo = False

    # ==============================
    # RUN PRINCIPAL
    # ==============================

    @property
    def tiempo_estable(self):
        """Tiempo requerido para considerar estable; se lee en cada uso para
        que un cambio en Parámetros del equipo aplique sin reiniciar (OPC-11).
        TMG-03: sin valor, el de fábrica (5 s)."""
        return leer_tiempo_estable(self.config, getattr(self, "_tiempo_estable_fijo", None))

    @tiempo_estable.setter
    def tiempo_estable(self, valor):
        """Solo para pruebas: fija un valor en lugar del vigente."""
        self._tiempo_estable_fijo = valor

    def run(self, datos_vigentes: bool = True):
        vaciado = vaciado_chaqueta.de_estado(self.estado)
        self._di_vigentes = datos_vigentes is True     # T29-08
        if self.estado.get_flag("PARO_EMERGENCIA"):
            # el paro ya apaga todo (aire incluido): la regla T29-08 retoma
            # después y las cuentas de PRE-03/PRE-04 empiezan de cero
            self._aire_reposo = False
            self._sostenida_pre03.reset()
            self._sostenida_pre04.reset()
            # Vaciado de chaqueta: el paro lo cancela sin reintento, con sus
            # dos salidas en OFF además del apagado por paro
            if vaciado is not None and vaciado.activo:
                vaciado.terminar("paro de emergencia")
                self._apagar_salidas_vaciado()
            # ALL_OFF limitado: no esperar el ACK en cada tick (A-7)
            self.set_do.apagar_por_paro()
            # U4: SIS-01 solo se activa con el paro real; sin datos de la
            # módulo E/S se bloquea igual, con sus propias alarmas (COM-01 / sin
            # tramas). Un SIS-01 ya activo no se resuelve por perder los datos
            # (el botón puede seguir pulsado; revisión SAF-03 de U4)
            if self.estado.get_flag("PARO_REAL"):
                self.alarm_manager.activar(SIS_01, estado=_ESTADO)
            self.set_do.buzer_emergencia()
            self.timer_estabilidad = None
            return False
        else:
            # Ajuste 27-nov: el buzzer de emergencia lo detiene el lazo al
            # soltar el paro (un buzer_off en cada tick cortaba otros patrones)
            self.alarm_manager.resolver(SIS_01)

        # Suministro eléctrico caído: causa propia de la chaqueta (2026-11-04)
        sin_electrico = self._sin_suministro_electrico()
        if sin_electrico:
            self.set_do.vapor_chaqueta_off()
            self._confirmador_chaqueta.reset()

        if not self.supervisor():
            self.timer_estabilidad = None
            # El tick en que el vaciado termina ya dejó el vapor en OFF;
            # mantener_chaqueta() vuelve desde el tick siguiente
            vaciado_termina = vaciado is not None and vaciado.activo
            if vaciado_termina:
                vaciado.terminar("supervisor en falla")
                self._apagar_salidas_vaciado()
            self._salidas_seguras_supervisor(
                controlar_chaqueta=not (sin_electrico or vaciado_termina))
            return False

        # Vaciado de chaqueta tras ciclo líquido 4/5: mientras esté pendiente
        # o en curso es el único dueño de vapor_chaqueta (la chaqueta no
        # queda lista); al terminar vuelve mantener_chaqueta()
        controlar_chaqueta = (not self._vaciado_chaqueta(vaciado, datos_vigentes)
                              and not sin_electrico)

        # R1-P2 (tanda 7): cada lazo corre una sola vez por tick; la validación
        # final usa su resultado (antes los volvía a llamar y el debounce del
        # aire avanzaba de a 2)
        lazos = self.ejecutor(controlar_chaqueta=controlar_chaqueta)

        return self.esta_preparado(lazos)

    # ==============================
    # VACIADO DE CHAQUETA (ciclo líquido, modo 4/5)
    # ==============================
    def _puertas_di(self, datos_vigentes):
        """("abierta" | "cerradas" | None) según las DI de puerta del perfil.
        "abierta": alguna puerta_N_cerrada == 0 explícito; "cerradas": todas
        == 1; None: datos no vigentes o alguna sin dato (no dispara nada). No
        usa estado_puertas: SimpleDoor publica ABIERTO sin lectura."""
        if datos_vigentes is not True:
            return None
        valores = [self.estado.sensores_di.get(f"puerta_{n}_cerrada")
                   for n in range(1, numero_puertas(self.profile) + 1)]
        if any(v is not None and v == 0 for v in valores):
            return "abierta"
        if valores and all(v is not None and v == 1 for v in valores):
            return "cerradas"
        return None

    def _cancelar_vaciado_si_corre_o_abre(self, vaciado, datos_vigentes, motivo):
        if vaciado is None or not vaciado.activo:
            return
        if (vaciado.estado == vaciado_chaqueta.EN_CURSO
                or self._puertas_di(datos_vigentes) == "abierta"):
            vaciado.terminar(motivo)
            self._apagar_salidas_vaciado()

    def _apagar_salidas_vaciado(self):
        """Fin o cancelación del vaciado: las dos salidas en OFF ya, sin
        esperar al ConfirmadorApagado de mantener_chaqueta (que retoma en el
        tick siguiente con su cuenta desde cero)."""
        self.set_do.descompresion_chaqueta_off()
        self.set_do.vapor_chaqueta_off()
        self._confirmador_chaqueta.reset()

    def _vaciado_chaqueta(self, vaciado, datos_vigentes) -> bool:
        """Conduce el vaciado en este tick. True si fue el dueño de
        vapor_chaqueta (pendiente, en curso o el tick en que termina, que deja
        el vapor en OFF); False si rige mantener_chaqueta()."""
        if vaciado is None or not vaciado.activo:
            return False
        puertas = self._puertas_di(datos_vigentes)
        ahora = time.monotonic()

        if vaciado.estado == vaciado_chaqueta.PENDIENTE:
            self._vigilar_suministro_vaciado()
            # BAJO 3: _TICKS_APERTURA ticks seguidos de puerta abierta con DI
            # vigente; un tick sin dato o con todas cerradas reinicia la cuenta
            if not vaciado.contar_apertura(puertas == "abierta"):
                self.set_do.vapor_chaqueta_off()
                self.set_do.descompresion_chaqueta_off()
                self._confirmador_chaqueta.reset()
                return True
            vaciado.iniciar(ahora)

        # EN_CURSO
        if puertas is None:
            vaciado.terminar("datos de puerta no vigentes")
            self._apagar_salidas_vaciado()
            return True
        # 12-nov (Cristian Cubides): cerrar la puerta ya no corta el vaciado; corre sus
        # _DURACION_S completos y luego retoma mantener_chaqueta()
        transcurrido = vaciado.transcurrido(ahora)
        if vaciado_chaqueta.terminado(transcurrido):
            vaciado.terminar("tiempo cumplido")
            self._apagar_salidas_vaciado()
            return True

        if vaciado_chaqueta.valvula_abierta(transcurrido):
            self.set_do.descompresion_chaqueta_on()
        else:
            self.set_do.descompresion_chaqueta_off()

        if self._vapor_vaciado_permitido():
            self.set_do.vapor_chaqueta_on()
        else:
            self.set_do.vapor_chaqueta_off()
        self._confirmador_chaqueta.reset()
        return True

    def _vigilar_suministro_vaciado(self) -> bool:
        """SUM-06 durante el vaciado, igual que mantener_chaqueta(): se activa
        sin suministro de vapor y se resuelve con él (solo si el perfil
        declara el presostato). True = hay suministro (o no se vigila)."""
        if not entrada_requerida(self.profile, "vapor_suministro"):
            return True
        if not self.estado.sensores_di.get("vapor_suministro", 0):
            self.alarm_manager.activar(SUM_06, estado=_ESTADO)
            return False
        self.alarm_manager.resolver(SUM_06)
        return True

    def _vapor_vaciado_permitido(self) -> bool:
        """vapor_chaqueta en el vaciado: lectura válida y positiva de
        pres_chaqueta, bajo el corte D-CHQ, con suministro de vapor (SUM-06)
        y con suministro eléctrico (2026-11-04, revisor). Un error = no
        (falla cerrada)."""
        try:
            suministro = self._vigilar_suministro_vaciado()
            if self._sin_suministro_electrico():
                return False
            pres = self.estado.sensores_pres.get("pres_chaqueta")
            # 0 = sensor sin señal (como en verificar_sensores)
            if not lectura_valida(pres) or pres <= 0:
                return False
            if pres >= limites_equipo.presion_max_chaqueta_control(self.config):
                return False
            return suministro
        except Exception:
            logger.exception("PREPARADO: vaciado de chaqueta sin evaluar el vapor; vapor OFF")
            return False

    # ==============================
    # SUPERVISIÓN GENERAL
    # ==============================
    def supervisor(self) -> bool:
        ok = True

        if not self.verificar_sensores():
            ok = False

        if not self.verificar_suministros():
            ok = False

        return ok

    # ==============================
    # EJECUCIÓN CONTINUA (SIN STEPS)
    # ==============================
    def ejecutor(self, controlar_chaqueta=True):
        """Corre los lazos una vez y devuelve (chaqueta, presión de cámara,
        drenaje) en banda (R1-P2). Sin control de chaqueta, esta cuenta como
        no lista."""
        chaqueta = self.mantener_chaqueta() if controlar_chaqueta else False
        presion = self.mantener_presion_camara()
        drenaje = self.mantener_drenaje()
        return (chaqueta is True, presion is True, drenaje is True)

    def _sin_suministro_electrico(self) -> bool:
        """True si el perfil declara la entrada de suministro eléctrico y no
        hay suministro (flag FALLO_SUMINISTRO_ELECTRICO o la DI ausente o en 0).
        Un error = sin suministro (falla cerrada)."""
        if not entrada_requerida(self.profile, "suministro_electrico"):
            return False
        try:
            if self.estado.get_flag("FALLO_SUMINISTRO_ELECTRICO") is True:
                return True
            # 2026-11-04 (revisor, decidió el usuario): falla cerrada como A-9
            # en verificar_suministros: sin la entrada = sin suministro
            return not self.estado.sensores_di.get("suministro_electrico")
        except Exception:
            logger.exception("PREPARADO: no se pudo leer el suministro eléctrico; chaqueta OFF")
            return True

    def _salidas_seguras_supervisor(self, controlar_chaqueta=True):
        """Supervisor falló por un sensor analógico (adenda E0/E1, A-2) o por
        un suministro (P4): las salidas no pueden quedar congeladas.
        Vapor de cámara a OFF; siguen los demás lazos (presión de cámara y
        enfriamiento del drenaje, este con A-4).
        2026-11-04 (usuario, revierte A-2.2/P4 para la chaqueta): la chaqueta
        sigue con su propio lazo; solo la cortan sus causas propias
        (pres_chaqueta sin lectura o en 0, D-CHQ, suministro de vapor o
        eléctrico, paro, estado seguro, vaciado). Así un sensor ajeno caído no
        deja la chaqueta fría ni el drenaje sin enfriar."""
        self.set_do.vapor_camara_off()
        self.ejecutor(controlar_chaqueta=controlar_chaqueta)

    # ==============================
    # CONTROL CHAQUETA
    # ==============================
    def mantener_chaqueta(self):
        press_chaqueta = self.estado.sensores_pres.get("pres_chaqueta")
        press_obj = self.cycle.get_param("globals", "presion_chaqueta")
        rango=self.cycle.get_param("globals","rango_presion_chaqueta")

        # Sin dato: no lista y vapor OFF; la alarma ERROR_AI_PRES_CHAQUETA la
        # emite verificar_sensores() (E0-3, A-5). 0 = sensor sin señal: también
        # OFF, ya que la chaqueta sigue aunque el supervisor esté en falla
        if not lectura_valida(press_chaqueta) or press_chaqueta <= 0:
            self.set_do.vapor_chaqueta_off()
            self._confirmador_chaqueta.reset()
            return False

        # Suministro. Sin vapor, no insistir en abrir la válvula: se deja
        # "pendiente", no bloqueante (no debe frenar esta_preparado()).
        # Sin presostato declarado (E1-1): la chaqueta se controla solo por
        # presión, sin OFF forzado ni alarma SUMINISTRO_VAPOR.
        vigilar_vapor = entrada_requerida(self.profile, "vapor_suministro")
        if vigilar_vapor and not self.estado.sensores_di["vapor_suministro"]:
            self.set_do.vapor_chaqueta_off()
            self._confirmador_chaqueta.reset()
            self.alarm_manager.activar(SUM_06, estado=_ESTADO)
            self.alarm_manager.resolver(PRE_01)
            self.alarm_manager.resolver(PRE_02)
            return True
        elif vigilar_vapor:
            self.alarm_manager.resolver(SUM_06)

        r = evaluar_banda(press_chaqueta, press_obj, rango, activar_si_bajo=True)

        # Válvula: reacciona en el objetivo, sin esperar a cruzar la banda.
        # Corte único D-CHQ: en o sobre presion_max_chaqueta_control, OFF ya
        if press_chaqueta >= limites_equipo.presion_max_chaqueta_control(self.config):
            self.set_do.vapor_chaqueta_off()
            self._confirmador_chaqueta.reset()
        elif r.debe_activar:
            self.set_do.vapor_chaqueta_on()
            self._confirmador_chaqueta.reset()
        elif self._confirmador_chaqueta.confirmar(True):
            self.set_do.vapor_chaqueta_off()

        # Alarma bloqueante: solo al cruzar el borde de la banda.
        if r.fuera_por_debajo:
            self.generar_alarma_temporizada(PRE_01, pres=press_chaqueta,
                                            minimo=press_obj - rango,
                                            objetivo=press_obj, rango=rango)
        else:
            self.alarm_manager.resolver(PRE_01)

        if r.fuera_por_encima:
            self.generar_alarma_temporizada(PRE_02, pres=press_chaqueta,
                                            maximo=press_obj + rango,
                                            objetivo=press_obj, rango=rango)
        else:
            self.alarm_manager.resolver(PRE_02)

        return r.dentro_de_banda

    # ==============================
    # CONTROL PRESIÓN CÁMARA
    # ==============================
    def mantener_presion_camara(self):
        presion_camara = self.estado.sensores_pres.get("pres_camara")
        pres_atm = self.config.get("presion_admosferica")
        rango = self.config.get("rango_presion_atm")

        # T29-08 (tanda 29, DECISIÓN SIN CONFIRMAR en los detalles): con todas
        # las puertas instaladas confirmadas cerradas (DI vigentes) el aire
        # atmosférico queda abierto mientras la presión esté en banda o por
        # debajo; se cierra en el mismo tick con sobrepresión (12-nov: sin
        # lectura o con la trama AI vencida queda abierto). Con alguna puerta
        # abierta o sin dato de puerta, como antes.
        puertas = puertas_confirmadas_cerradas(self.estado, self.profile, self._di_vigentes)
        ai_vigente, _ = vigencia_ai.leer(self.estado)

        # Sin dato (antes de la primera trama): sin órdenes y no lista (E0-3).
        # 12-nov (Cristian Cubides): con las puertas confirmadas cerradas el aire queda
        # abierto (la toma tiene una check en serie: no sale vapor); si no, el
        # aire abierto por la regla de puertas se cierra (T29-08)
        if not lectura_valida(presion_camara):
            if puertas:
                self._abrir_aire_reposo()
            else:
                self._cerrar_aire_reposo(False)
            self._sostenida_pre03.reset()
            self._sostenida_pre04.reset()
            cerrar_lenta_propia(self, self.set_do)      # T1: lenta propia, cerrada
            return False

        min_p = pres_atm - rango
        max_p = pres_atm + rango

        if min_p <= presion_camara <= max_p:
            if puertas:
                self.set_do.aire_admosferico_camara_on()
                self._confirmador_aire_camara.reset()
                self._aire_reposo = True
            elif not ai_vigente and self._aire_reposo:
                # presión posiblemente congelada con alguna puerta abierta: el
                # aire de la regla, cerrado ya (12-nov: con puertas cerradas
                # queda abierto, rama anterior)
                self._cerrar_aire_reposo(True)
            elif self._confirmador_aire_camara.confirmar(True):
                self.set_do.aire_admosferico_camara_off()
                self._aire_reposo = False
            aplicar_venteo(self, self.set_do, False, False)
            self._sostenida_pre03.reset()
            self._sostenida_pre04.reset()
            self.alarm_manager.resolver(PRE_03)
            self.alarm_manager.resolver(PRE_04)
            return True

        if presion_camara < min_p:
            self.set_do.aire_admosferico_camara_on()
            self._confirmador_aire_camara.reset()
            aplicar_venteo(self, self.set_do, False, False)
            self._sostenida_pre04.reset()
            self.alarm_manager.resolver(PRE_04)
            # T29-02: solo si dura tiempo_estable seguido (antes, el temporizador
            # compartido de generar_alarma_temporizada, que no se reiniciaba)
            if self._sostenida_pre03.evaluar(True, self.tiempo_estable):
                self.alarm_manager.activar(PRE_03, pres=presion_camara, minimo=min_p)

        elif presion_camara > max_p:
            self.set_do.aire_admosferico_camara_off()
            self._confirmador_aire_camara.reset()
            self._aire_reposo = False
            aplicar_venteo(self, self.set_do, True,
                           carga_liquida(self.programas_seguridad, self.cycle))
            self._sostenida_pre03.reset()
            self.alarm_manager.resolver(PRE_03)
            if self._sostenida_pre04.evaluar(True, self.tiempo_estable):
                self.alarm_manager.activar(PRE_04, pres=presion_camara, maximo=max_p)

        return False

    def _abrir_aire_reposo(self) -> None:
        """12-nov (Cristian Cubides): puertas confirmadas cerradas y presión en banda
        o sin lectura (también con la trama AI vencida): aire abierto."""
        self.set_do.aire_admosferico_camara_on()
        self._confirmador_aire_camara.reset()
        self._aire_reposo = True

    def _cerrar_aire_reposo(self, puertas_cerradas: bool) -> None:
        """T29-08: sin lectura de presión válida, el aire atmosférico se cierra
        si rige la regla de puertas cerradas o si esa regla lo abrió; con
        alguna puerta abierta y el aire abierto por vacío, como antes (sin
        orden)."""
        if puertas_cerradas or self._aire_reposo:
            self.set_do.aire_admosferico_camara_off()
            self._confirmador_aire_camara.reset()
            self._aire_reposo = False

    # ==============================
    # CONTROL DRENAJE
    # ==============================
    def mantener_drenaje(self):
        temp = self.estado.sensores_temp.get("temp_drenaje")
        temp_obj = self.config.get("temp_segura_drenaje")
        rango = self.config.get("rango_temp_drenaje")

        # Sin sonda declarada o sin lectura válida: enfriar siempre (A-4,
        # reemplaza lo pedido en E0-2). Apagar después exige otra vez la
        # confirmación completa. Sin sonda no bloquea; con sonda caída no
        # queda listo (la alarma la emite verificar_sensores()).
        instalada = sonda_instalada(self.profile, "temp_drenaje")
        if not instalada or not lectura_valida(temp):
            self.set_do.agua_intercambiador_on()
            self._confirmador_drenaje.reset()
            return not instalada

        r = evaluar_banda(temp, temp_obj, rango, activar_si_bajo=False)

        # Válvula: reacciona en el objetivo, sin esperar a cruzar la banda.
        if r.debe_activar:
            self.set_do.agua_intercambiador_on()
            self._confirmador_drenaje.reset()
        elif self._confirmador_drenaje.confirmar(True):
            self.set_do.agua_intercambiador_off()

        # Alarma bloqueante: solo al cruzar el borde superior de la banda.
        # No hay alarma de lado bajo: no existe accion fisica para "drenaje
        # muy frio" (no hay calefactor), pero el lado bajo si participa del
        # gate de listo/inicio via dentro_de_banda.
        if r.fuera_por_encima:
            self.generar_alarma_temporizada(PRE_06, temp=temp, maximo=temp_obj + rango)
        else:
            self.alarm_manager.resolver(PRE_06)

        return not r.fuera_por_encima

    # ==============================
    # TEMPORIZADOR DE ALARMAS
    # ==============================
    def generar_alarma_temporizada(self, codigo, **valores):
        if self.timer_estabilidad is None:
            self.timer_estabilidad = time.monotonic() + self.tiempo_estable

        if time.monotonic() >= self.timer_estabilidad:
            self.alarm_manager.activar(codigo, **valores)

    # ==============================
    # PUERTAS CERRADAS
    # ==============================
    def puertas_cerradas(self) -> bool:
        """Todas las puertas del perfil (door_count, E1-2) deben estar
        cerradas para que el ciclo pueda arrancar. Sin dato = abierta."""
        todas = True
        for num in range(1, numero_puertas(self.profile) + 1):
            cerrada = bool(self.estado.sensores_di.get(f"puerta_{num}_cerrada", 0))
            puerta = f"Puerta {num}"
            if not cerrada:
                self.alarm_manager.activar(PUE_01, origen=puerta, puerta=puerta)
                todas = False
            else:
                self.alarm_manager.resolver(PUE_01, origen=puerta)
        return todas

    # ==============================
    # VALIDACIÓN FINAL
    # ==============================
    def esta_preparado(self, lazos=None):
        """`lazos`: resultado de ejecutor() en este tick (R1-P2, tanda 7): no
        se vuelven a correr los lazos, para que los confirmadores de apagado
        cuenten ticks reales. Sin él (llamada directa, pruebas) se corren una
        vez aquí."""
        if lazos is None:
            lazos = (self.mantener_chaqueta() is True,
                     self.mantener_presion_camara() is True,
                     self.mantener_drenaje() is True)

        condiciones = (
            self.puertas_cerradas() and
            all(v is True for v in lazos) and
            not self.estado.get_flag("PARO_EMERGENCIA") and
            # Sin entrada de suministro eléctrico declarada, no aplica (E1-1)
            not (entrada_requerida(self.profile, "suministro_electrico")
                 and self.estado.get_flag("FALLO_SUMINISTRO_ELECTRICO")) and
            # P-4 (tanda 6): ninguna alarma activa con bloquea_inicio
            not self._alarma_bloquea_inicio() and
            # D-04 (fin de ciclo §5): no se inicia sin cámara segura; al final
            # para no saltar la actualización de las alarmas de las demás
            self.camara_segura()
        )

        if condiciones:
            self.timer_estabilidad = None
            return True

        return False

    def _alarma_bloquea_inicio(self) -> bool:
        """P-4 (tanda 6): alguna alarma ACTIVA cuyo catálogo dice
        bloquea_inicio (p. ej. TARJETA_WATCHDOG fuera de ciclo). Un error al
        consultar bloquea (falla cerrada)."""
        try:
            return self.alarm_manager.has_blocking_alarm() is True
        except Exception:
            logger.exception("PREPARADO: no se pudo consultar las alarmas que bloquean el inicio")
            return True

    def camara_segura(self) -> bool:
        programas = [self.cycle]
        if self.programas_seguridad is not None:
            try:
                programas = self.programas_seguridad()
            except Exception:
                logger.exception("PREPARADO: no se pudieron obtener los programas de seguridad")
                return False
        temp_max_ciclo = None
        if self.temp_max_ciclo is not None:
            try:
                temp_max_ciclo = self.temp_max_ciclo()
            except Exception:
                logger.exception("PREPARADO: no se pudo leer temp_max_apertura del ciclo")
                return False
        segura, _ = camara_segura.evaluar(self.estado, self.config, programas, self.profile,
                                          temp_max_ciclo=temp_max_ciclo)
        return segura

    # ==============================
    # REUTILIZADOS DE PREPARACIÓN
    # ==============================
    def verificar_sensores(self):
        ok = True
        # Empaque solo de las puertas declaradas y si el tipo lo tiene (E1-2)
        empaque = set(sensores_empaque(self.profile))
        # S1 (tanda 8, D8-1.3): transductor de presión sin lectura con alarma
        # propia (SEN-06/07, "llame a servicio"), no SEN-01
        sin_senal = presion_sin_lectura.vigilar_fuera_de_ciclo(self.alarm_manager, self.estado)
        if sin_senal:
            ok = False

        for sensor, value in self.estado.sensores_pres.items():
            if sensor.startswith("pres_empaque_") and sensor not in empaque:
                continue
            legible = nombre_legible(sensor)
            if sensor in sin_senal:
                self.alarm_manager.resolver(SEN_01, origen=legible)
                continue
            # Sin dato / no finito = error de sensor, igual que un 0 (A-5)
            if not lectura_valida(value) or value == 0:
                self.alarm_manager.activar(SEN_01, origen=legible, sensor=legible,
                                           valor=value)
                ok = False
            else:
                self.alarm_manager.resolver(SEN_01, origen=legible)

        # Sensores del ciclo: alerta no bloqueante (tanda §1.1, RS-06), solo
        # los en uso de los programas vigentes (S11, D11-3)
        vigilar_en_uso_fuera_de_ciclo(
            self.alarm_manager, self.profile, self.estado,
            programas_para_sen03(self.programas_seguridad, self.cycle))
        for sensor, value in self.estado.sensores_temp.items():
            if sensor in SENSORES_CICLO:
                continue
            # Canal sin sonda declarado en el perfil: no se vigila (A-2)
            if not sonda_instalada(self.profile, sensor):
                continue
            legible = nombre_legible(sensor)
            # None / no finito = sensor desconectado, igual que un 0 (E0-1)
            if not lectura_valida(value) or value == 0:
                self.alarm_manager.activar(SEN_01, origen=legible, sensor=legible,
                                           valor=value)
                ok = False
            else:
                self.alarm_manager.resolver(SEN_01, origen=legible)

        return ok

    def verificar_suministros(self):
        ok = True

        for suministro, estado in self.estado.sensores_di.items():
            if suministro in _SUMINISTROS:
                # Entrada declarada "no aplica" en el perfil: no se vigila (E1-1)
                if not entrada_requerida(self.profile, suministro):
                    continue
                if not estado:
                    self.alarm_manager.activar(_SUMINISTROS[suministro])
                    ok = False
                else:
                    self.alarm_manager.resolver(_SUMINISTROS[suministro])

        # Suministro eléctrico (se omite si el perfil no tiene la entrada)
        if not entrada_requerida(self.profile, "suministro_electrico"):
            pass
        # Sin la entrada en la trama = sin suministro, no "presente" (A-9).
        # 2026-11-04 (usuario): misma condición que corta la chaqueta (flag
        # FALLO_SUMINISTRO_ELECTRICO o DI ausente/0), para que no diverjan
        elif self._sin_suministro_electrico():
            self.alarm_manager.activar(SUM_02)
            ok = False
        else:
            self.alarm_manager.resolver(SUM_02)

        return ok