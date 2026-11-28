# preparacion.py
from autoclave.state_machine.alarms.catalogo import (
    PRE_01, PRE_02, PRE_03, PRE_04, PRE_05, PRE_06, SEN_01, SIS_01,
    SUM_02, SUM_03, SUM_04, SUM_05, SUM_06, nombre_legible,
)
from autoclave.state_machine.states.control_banda import (
    evaluar_banda, ConfirmadorApagado, CondicionSostenida, leer_tiempo_estable,
    puertas_confirmadas_cerradas,
)
from autoclave.core.managers import limites_equipo
from autoclave.core.runtime.lectura import lectura_valida
from autoclave.core.runtime import presion_sin_lectura, vigencia_ai
from autoclave.core.runtime.sensores_ciclo import (
    SENSORES as SENSORES_CICLO, programas_para_sen03, vigilar_en_uso_fuera_de_ciclo,
)
from autoclave.installation.profile import entrada_requerida, sensores_empaque, sonda_instalada
import logging

logger = logging.getLogger(__name__)

_ESTADO = "Preparación"
_SUMINISTROS = {"agua_bomba": SUM_03, "agua_generador": SUM_04, "aire_comprimido": SUM_05}


class preparacion_state:
    def __init__(self, alarm_manager, estado, set_do, cycle, config, profile=None):
        self.alarm_manager = alarm_manager
        self.estado = estado
        self.set_do = set_do
        self.cycle = cycle
        self.config = config
        # Perfil de instalación (E1): entradas de suministro y puertas.
        # None = comportamiento previo (todo requerido, 2 puertas con empaque).
        self.profile = profile

        # Confirmadores de apagado (evitan chattering de valvula)
        self._confirmador_chaqueta = ConfirmadorApagado()
        self._confirmador_drenaje = ConfirmadorApagado()
        self._confirmador_aire_camara = ConfirmadorApagado()
        # T29-02: PRE-03/PRE-04 solo si la condición dura tiempo_estable seguido
        # (también en FALLA, que usa este lazo vía nivelar_presion_camara)
        self._sostenida_pre03 = CondicionSostenida()
        self._sostenida_pre04 = CondicionSostenida()
        # T29-08: DI vigentes del tick (las fija la StateMachine antes de
        # correr PREPARACION o FALLA; sin ella, falso = regla inactiva) y aire
        # abierto por la regla de puertas cerradas
        self.di_vigentes = False
        self._aire_reposo = False

    @property
    def tiempo_estable(self):
        """`tiempo_estable_alarma` vigente (como PREPARADO)."""
        return leer_tiempo_estable(self.config, getattr(self, "_tiempo_estable_fijo", None))

    @tiempo_estable.setter
    def tiempo_estable(self, valor):
        """Solo para pruebas: fija un valor en lugar del vigente."""
        self._tiempo_estable_fijo = valor

    #definicion del estado preparacion:
    # Todas las condiciones se evalúan en paralelo, cada tick, sin bloquear
    # unas a otras (mismo patrón que preparado_state):
    # - verificar todas las señales de sensores
    # - verificar suministro de servicios (vapor, agua, aire comprimido)
    # - suministrar vapor a la chaqueta
    # - igualar la presión de cámara a la atmosférica si es necesario
    # - drenar la cámara si tiene agua residual
    # - enfriar el drenaje si su temperatura no es segura
    # PREPARACION termina cuando las 4 condiciones están OK en el mismo tick.

    #==============================
    # VERIFICACION INICIAL (SENSORES)
    #==============================
    # Verificar que todos los sonsores esten en funcionamiento (sin importar su valor)
    # - no pueden estar en 0 (fallo de sensor)
    
    def run(self):
        # Flag publicado por EmergencyStop, no el DI crudo (E1-5, D-16)
        if self.estado.get_flag("PARO_EMERGENCIA"):
            # T29-08 / T29-02: el paro apaga todo; la regla y las cuentas retoman de cero
            self._aire_reposo = False
            self._sostenida_pre03.reset()
            self._sostenida_pre04.reset()
            # ALL_OFF limitado: no esperar el ACK en cada tick (A-7)
            self.set_do.apagar_por_paro()
            # U4: SIS-01 solo se activa con el paro real; sin datos de la
            # módulo E/S se bloquea igual, con sus propias alarmas (COM-01 / sin
            # tramas). Un SIS-01 ya activo no se resuelve por perder los datos
            # (el botón puede seguir pulsado; revisión SAF-03 de U4)
            if self.estado.get_flag("PARO_REAL"):
                self.alarm_manager.activar(SIS_01, estado=_ESTADO)
            self.set_do.buzer_emergencia()
            return False
        else:
            # Ajuste 27-nov: el buzzer de emergencia lo detiene el lazo al
            # soltar el paro (un buzer_off en cada tick cortaba otros patrones)
            self.alarm_manager.resolver(SIS_01)

        # Suministro eléctrico caído: causa propia de la chaqueta (2026-11-04)
        controlar_chaqueta = not self._sin_suministro_electrico()
        if not controlar_chaqueta:
            self._chaqueta_off_forzada()

        if not self.supervisor():
            self._salidas_seguras_supervisor(controlar_chaqueta)
            return False

        return self.ejecutor(controlar_chaqueta=controlar_chaqueta)

    def _chaqueta_off_forzada(self):
        """vapor_chaqueta OFF ya, sin el ConfirmadorApagado; su cuenta vuelve
        a cero para cuando retome el lazo."""
        self.set_do.vapor_chaqueta_off()
        self._confirmador_chaqueta.reset()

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
            # de PREPARADO.verificar_suministros: sin la entrada = sin suministro
            return not self.estado.sensores_di.get("suministro_electrico")
        except Exception:
            logger.exception("PREPARACION: no se pudo leer el suministro eléctrico; chaqueta OFF")
            return True

    def _salidas_seguras_supervisor(self, controlar_chaqueta=True):
        """Supervisor falló por un sensor analógico (adenda E0/E1, A-2) o por
        un suministro (P4): las salidas no pueden quedar congeladas.
        Vapor de cámara a OFF; siguen los demás lazos (presión de cámara,
        drenaje de cámara y enfriamiento del drenaje, este con A-4).
        2026-11-04 (usuario, revierte A-2.2/P4 para la chaqueta): la chaqueta
        sigue con su propio lazo; solo la cortan sus causas propias
        (pres_chaqueta sin lectura o en 0, D-CHQ, suministro de vapor o
        eléctrico, paro, estado seguro). Así un sensor ajeno caído no deja
        la chaqueta fría ni el drenaje sin enfriar."""
        self.set_do.vapor_camara_off()
        self.ejecutor(controlar_chaqueta=controlar_chaqueta)

            
    def supervisor(self) -> bool:
        ok = True
        if not self.verificar_sensores():
            ok = False
        if not self.verificar_suministros():
            ok = False
            
        return ok
    
    def ejecutor(self, controlar_chaqueta=True):
        logger.info("Ejecución del estado PREPARACION (paralelo)")

        chaqueta_lista = self.suministrar_vapor_chaqueta() if controlar_chaqueta else False
        presion_ok, quiere_rapida_presion = self.igualar_presion_camara()
        drenaje_ok, quiere_rapida_drenaje = self.drenar_camara()
        temp_ok = self.verificar_temperatura_drenaje()

        # T1 (D-19): una sola decisión de venteo por tick; en líquidos, la lenta
        from autoclave.state_machine.states.control_banda import (
            aplicar_venteo, carga_liquida, cerrar_lenta_propia)
        # La lenta reemplaza a la rápida ante SOBREPRESIÓN en líquidos y, P-12
        # (tanda 6), también en el drenaje a presión atmosférica mientras la
        # carga líquida siga más caliente que temp_max_apertura
        programas = getattr(self, "programas_seguridad", None)
        drenaje_por_lenta = False
        if quiere_rapida_drenaje and not quiere_rapida_presion:
            drenaje_por_lenta = (carga_liquida(programas, self.cycle)
                                 and not self._liquido_frio_para_rapida(programas))
        else:
            self._lecturas_frio_drenaje = 0
        if quiere_rapida_presion or quiere_rapida_drenaje:
            liquida = drenaje_por_lenta or (bool(quiere_rapida_presion) and carga_liquida(
                programas, self.cycle))
            aplicar_venteo(self, self.set_do, True, liquida)
        elif quiere_rapida_presion is not None:
            aplicar_venteo(self, self.set_do, False, False)
        if presion_ok and not drenaje_por_lenta:
            self.set_do.descompresion_lenta_off()     # presión igualada (como antes)
        if quiere_rapida_presion is None and not drenaje_por_lenta:
            # sin dato de presión, sin orden (E0-3) salvo cerrar la lenta propia
            cerrar_lenta_propia(self, self.set_do)

        return chaqueta_lista and presion_ok and drenaje_ok and temp_ok
    
    def verificar_sensores(self):
            #==============================

            # Empaque solo de las puertas declaradas y si el tipo lo tiene
            # (door_type=simple no tiene sensor de empaque, E1-2)
            sensores_presion = [
                "pres_camara",
                "pres_chaqueta",
            ] + sensores_empaque(self.profile)
            
            sensores_temperatura = [
                "temp_camara",
                "temp_2_camara",
                "temp_ref",
                "temp_drenaje",
            ]
            ok=True
            # S1 (tanda 8, D8-1.3): transductor de presión sin lectura con
            # alarma propia (SEN-06/07, "llame a servicio"), no SEN-01
            sin_senal = presion_sin_lectura.vigilar_fuera_de_ciclo(self.alarm_manager, self.estado)
            if sin_senal:
                ok = False
            for sensor in sensores_presion:
                pres_value = self.estado.sensores_pres.get(sensor)
                legible = nombre_legible(sensor)
                if sensor in sin_senal:
                    self.alarm_manager.resolver(SEN_01, origen=legible)
                    continue
                # Sin dato / no finito = error de sensor, igual que un 0 (A-5)
                if not lectura_valida(pres_value) or pres_value == 0:
                    self.alarm_manager.activar(SEN_01, origen=legible, sensor=legible,
                                               valor=pres_value)
                    ok = False
                else:
                    self.alarm_manager.resolver(SEN_01, origen=legible)

            # Sensores del ciclo: alerta no bloqueante (tanda §1.1, RS-06),
            # solo los en uso de los programas vigentes (S11, D11-3)
            vigilar_en_uso_fuera_de_ciclo(
                self.alarm_manager, self.profile, self.estado,
                programas_para_sen03(getattr(self, "programas_seguridad", None), self.cycle))
            for sensor in sensores_temperatura:
                if sensor in SENSORES_CICLO:
                    continue
                # Canal sin sonda declarado en el perfil: no se vigila (A-2)
                if not sonda_instalada(self.profile, sensor):
                    continue
                temp_value = self.estado.sensores_temp.get(sensor)
                legible = nombre_legible(sensor)
                # None / no finito = sensor desconectado, igual que un 0 (E0-1)
                if not lectura_valida(temp_value) or temp_value == 0:
                    self.alarm_manager.activar(SEN_01, origen=legible, sensor=legible,
                                               valor=temp_value)
                    ok = False
                else:
                    self.alarm_manager.resolver(SEN_01, origen=legible)

            return ok
        
    def verificar_suministros(self):
        ok=True
        for suministro, codigo in _SUMINISTROS.items():
            # Entrada declarada "no aplica" en el perfil: no se vigila (E1-1)
            if not entrada_requerida(self.profile, suministro):
                continue
            estado_suministro = self.estado.sensores_di[suministro]
            if not estado_suministro:
                self.alarm_manager.activar(codigo)
                ok = False
            else:
                self.alarm_manager.resolver(codigo)

        # Suministro eléctrico: mismo patrón que PREPARADO.verificar_suministros
        # (2026-11-04, usuario). Se omite si el perfil no tiene la entrada;
        # sin la entrada en la trama = sin suministro, no "presente" (A-9).
        # Misma condición que corta la chaqueta (flag FALLO_SUMINISTRO_ELECTRICO
        # o DI ausente/0; 2026-11-04, usuario), para que no diverjan
        if not entrada_requerida(self.profile, "suministro_electrico"):
            pass
        elif self._sin_suministro_electrico():
            self.alarm_manager.activar(SUM_02)
            ok = False
        else:
            self.alarm_manager.resolver(SUM_02)

        return ok
                
        #==============================
        # PREPARACION DEL EQUIPO
        #==============================
        # se deben cumplir las siguientes condiciones:
        # Suministrar presion de vapor a la chaqueta segun el ciclo seleccionado
        # Verificar presion de la camara igual a la atmosferica
        # Verificar que no haya agua residual en la camara
        # Verificar temperatura de drenaje
    
    def suministrar_vapor_chaqueta(self):
            presion = self.estado.sensores_pres.get("pres_chaqueta")
            pres_obj=self.cycle.get_param("globals","presion_chaqueta")
            rango=self.cycle.get_param("globals","rango_presion_chaqueta")

            # Sin dato: no lista y vapor OFF; la alarma ERROR_AI_PRES_CHAQUETA
            # la emite verificar_sensores() (E0-3, A-5)
            # 0 = sensor sin señal (como en verificar_sensores): también OFF,
            # ya que la chaqueta sigue aunque el supervisor esté en falla
            if not lectura_valida(presion) or presion <= 0:
                self._chaqueta_off_forzada()
                return False

            # Verificar suministro. Si no hay vapor, no insistir en abrir la
            # válvula (generaría vapor demasiado húmedo por baja presión de
            # línea): se deja "pendiente", no bloqueante.
            # Sin presostato declarado (E1-1): la chaqueta se controla solo
            # por presión, sin OFF forzado ni alarma SUMINISTRO_VAPOR.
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

            r = evaluar_banda(presion, pres_obj, rango, activar_si_bajo=True)

            # Válvula: reacciona en el objetivo, sin esperar a cruzar la banda.
            # Corte único D-CHQ: en o sobre presion_max_chaqueta_control, OFF ya
            if presion >= limites_equipo.presion_max_chaqueta_control(self.config):
                self._chaqueta_off_forzada()
            elif r.debe_activar:
                self.set_do.vapor_chaqueta_on()
                self._confirmador_chaqueta.reset()
            elif self._confirmador_chaqueta.confirmar(True):
                self.set_do.vapor_chaqueta_off()

            # Alarma bloqueante: solo al cruzar el borde de la banda.
            if r.fuera_por_debajo:
                self.alarm_manager.activar(PRE_01, pres=presion, minimo=pres_obj - rango,
                                           objetivo=pres_obj, rango=rango)
            else:
                self.alarm_manager.resolver(PRE_01)

            if r.fuera_por_encima:
                self.alarm_manager.activar(PRE_02, pres=presion, maximo=pres_obj + rango,
                                           objetivo=pres_obj, rango=rango)
            else:
                self.alarm_manager.resolver(PRE_02)

            return r.dentro_de_banda
    
    def _liquido_frio_para_rapida(self, programas) -> bool:
        """P-12: True si la temperatura del Principal (el mayor de los
        programas de seguridad) lleva 3 lecturas seguidas en o por debajo de
        temp_max_apertura. T29-04 (tanda 29): el de los programas (el menor
        entre ellos); el del equipo solo si ninguno lo trae (antes, el menor
        entre el global y los de los programas).
        Sin lectura o sin configuración: False (sigue la lenta)."""
        from autoclave.core.runtime.sensores_ciclo import temp_seguridad
        from autoclave.core.runtime import camara_segura
        try:
            lista = programas() if programas is not None else [self.cycle]
            lista = [p for p in (lista or []) if p is not None] or [self.cycle]
            temp = temp_seguridad(self.estado, lista, self.profile)
            de_programas = [camara_segura._numero(
                p.get_param("finalizacion", "temp_max_apertura", default=None)) for p in lista]
            de_programas = [v for v in de_programas if v is not None]
            limite = camara_segura.temp_max_vigente(
                self.config, min(de_programas) if de_programas else None)
            frio = (lectura_valida(temp) and limite is not None
                    and float(temp) <= limite)
        except Exception:
            logger.exception("PREPARACION: no se pudo evaluar la temperatura del drenaje en líquidos")
            frio = False
        self._lecturas_frio_drenaje = getattr(self, "_lecturas_frio_drenaje", 0) + 1 if frio else 0
        return self._lecturas_frio_drenaje >= 3

    def igualar_presion_camara(self):
            """Retorna (ok, quiere_descompresion_rapida). No acciona la
            válvula descompresion_rapida directamente: esa salida es
            compartida con drenar_camara() y se combina en ejecutor(). Sin dato de presión retorna (False, None):
            no ordena nada, ni siquiera apagar la rápida."""
            presion_camara = self.estado.sensores_pres.get("pres_camara")
            # T29-08 (tanda 29, DECISIÓN SIN CONFIRMAR en los detalles): con
            # todas las puertas instaladas confirmadas cerradas (DI vigentes)
            # el aire atmosférico queda abierto en banda y por debajo; se
            # cierra en el mismo tick con sobrepresión (12-nov: sin lectura
            # queda abierto). Con
            # alguna puerta abierta o sin dato de puerta, como antes.
            puertas = puertas_confirmadas_cerradas(self.estado, self.profile, self.di_vigentes)
            # Sin dato (antes de la primera trama): sin órdenes (E0-3)
            # Hotfix ES (revisión, MEDIA): con la trama AI vencida la presión
            # puede estar congelada: se trata como sin dato (también en FALLA,
            # que usa este lazo vía nivelar_presion_camara)
            ai_vigente, _ = vigencia_ai.leer(self.estado)
            if not lectura_valida(presion_camara) or not ai_vigente:
                # 12-nov (Cristian Cubides): con las puertas confirmadas cerradas el
                # aire queda abierto (check en serie: no sale vapor); con alguna
                # puerta abierta se cierra el que abrió la regla (T29-08)
                if puertas:
                    self.set_do.aire_admosferico_camara_on()
                    self._confirmador_aire_camara.reset()
                    self._aire_reposo = True
                elif self._aire_reposo:
                    self.set_do.aire_admosferico_camara_off()
                    self._confirmador_aire_camara.reset()
                    self._aire_reposo = False
                self._sostenida_pre03.reset()
                self._sostenida_pre04.reset()
                return False, None
            presion_atmosferica = self.config.get("presion_admosferica")
            rango_presion_atmosferica = self.config.get("rango_presion_atm")
            pres_cam_min = presion_atmosferica - rango_presion_atmosferica
            pres_cam_max = presion_atmosferica + rango_presion_atmosferica

            if pres_cam_min <= presion_camara <= pres_cam_max:
                # Presión igualada
                if puertas:
                    self.set_do.aire_admosferico_camara_on()      # T29-08
                    self._confirmador_aire_camara.reset()
                    self._aire_reposo = True
                elif self._confirmador_aire_camara.confirmar(True):
                    self.set_do.aire_admosferico_camara_off()
                    self._aire_reposo = False
                # la lenta se cierra en ejecutor(), junto con el drenaje (T1)
                self._sostenida_pre03.reset()
                self._sostenida_pre04.reset()
                self.alarm_manager.resolver(PRE_03)
                self.alarm_manager.resolver(PRE_04)
                return True, False

            if presion_camara < pres_cam_min:
                # Abrir entrada de aire comprimido a la camara
                self.set_do.aire_admosferico_camara_on()
                self._confirmador_aire_camara.reset()
                self._sostenida_pre04.reset()
                self.alarm_manager.resolver(PRE_04)
                # T29-02: solo si dura tiempo_estable seguido
                if self._sostenida_pre03.evaluar(True, self.tiempo_estable):
                    self.alarm_manager.activar(PRE_03, pres=presion_camara, minimo=pres_cam_min)
                return False, False

            # presion_camara > pres_cam_max: requiere venteo/vacío
            self.set_do.aire_admosferico_camara_off()
            self._confirmador_aire_camara.reset()
            self._aire_reposo = False
            self._sostenida_pre03.reset()
            self.alarm_manager.resolver(PRE_03)
            if self._sostenida_pre04.evaluar(True, self.tiempo_estable):
                self.alarm_manager.activar(PRE_04, pres=presion_camara, maximo=pres_cam_max)
            return False, True
                
    def nivelar_presion_camara(self) -> bool:
            """Hotfix ES (6-nov): solo el lazo de presión de cámara, para FALLA.
            Misma decisión que ejecutor() sin el drenaje: sobrepresión → venteo
            (en líquidos por la lenta, carga_liquida); vacío → aire
            atmosférico; en banda → todo cerrado. Sin dato de presión no ordena
            nada salvo cerrar la lenta propia (E0-3). True si está nivelada."""
            from autoclave.state_machine.states.control_banda import (
                aplicar_venteo, carga_liquida, cerrar_lenta_propia)
            presion_ok, quiere_venteo = self.igualar_presion_camara()
            if quiere_venteo is None:
                cerrar_lenta_propia(self, self.set_do)
                return False
            if quiere_venteo:
                aplicar_venteo(self, self.set_do, True,
                               carga_liquida(getattr(self, "programas_seguridad", None), self.cycle))
            else:
                aplicar_venteo(self, self.set_do, False, False)
            if presion_ok:
                self.set_do.descompresion_lenta_off()
            return presion_ok

    def drenar_camara(self):
            """Retorna (ok, quiere_descompresion_rapida). No acciona la
            válvula descompresion_rapida directamente: esa salida es
            compartida con igualar_presion_camara() y se combina en
            ejecutor()."""
            agua_residual = self.estado.sensores_di["agua_camara"]
            if not agua_residual:
                self.alarm_manager.resolver(PRE_05)
                return True, False

            self.alarm_manager.activar(PRE_05)
            return False, True
        
    def verificar_temperatura_drenaje(self):
            temp_drenaje = self.estado.sensores_temp.get("temp_drenaje")
            temp_obj = self.config.get("temp_segura_drenaje")
            rango = self.config.get("rango_temp_drenaje")

            # Sin sonda declarada o sin lectura válida: enfriar siempre (A-4,
            # reemplaza lo pedido en E0-2). Apagar después exige otra vez la
            # confirmación completa. Sin sonda no bloquea; con sonda caída no
            # queda listo (la alarma la emite verificar_sensores()).
            instalada = sonda_instalada(self.profile, "temp_drenaje")
            if not instalada or not lectura_valida(temp_drenaje):
                self.set_do.agua_intercambiador_on()
                self._confirmador_drenaje.reset()
                return not instalada

            r = evaluar_banda(temp_drenaje, temp_obj, rango, activar_si_bajo=False)

            # Válvula: reacciona en el objetivo, sin esperar a cruzar la banda.
            if r.debe_activar:
                self.set_do.agua_intercambiador_on()
                self._confirmador_drenaje.reset()
            elif self._confirmador_drenaje.confirmar(True):
                self.set_do.agua_intercambiador_off()

            # Alarma bloqueante: solo al cruzar el borde superior de la banda.
            # No hay alarma de lado bajo: no existe accion fisica para
            # "drenaje muy frio", pero el lado bajo si participa del gate de
            # listo/inicio via dentro_de_banda.
            if r.fuera_por_encima:
                self.alarm_manager.activar(PRE_06, temp=temp_drenaje, maximo=temp_obj + rango)
            else:
                self.alarm_manager.resolver(PRE_06)

            return not r.fuera_por_encima
        
    def reset(self):
        pass