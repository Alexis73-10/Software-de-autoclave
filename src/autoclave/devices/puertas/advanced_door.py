#aqui vienen las abstracciones fisicas de las puertas
#No habla directamente con el enlace de E/S, eso lo hace el modulo de hardware
#aqui se definiran:
#- estados
#- validaciones
#- timers
#- deteccion de errores
#esto es logica de maquina, no logica de hardware ni de comunicacion
#rol:
#- define que es una puerta
#- mapea sensores y actuadores asociados a la puerta
#- interpreta estados de la puerta en status.py
#- mantiene estados logico: abiertos/cerrados/erroneos/en transicion
#- detecta inconsistencias y errores en la puerta
#- maneja timaouts y fallos asociados a la puerta
#aqui vive la logica de la puerta


#Aqui estara la maquina de estados de la puerta

#Maquina de estados :
#Entradas 
    # * Posición
    #    * DI3        Puerta 1 cerrada
    #    * DI4         Puerta 1 abierta
    # * Seguridad
    #    * DI7         Atrapamiento 1
    # * Condición
    #    * AI11         Presión del empaque 1 ( Bloqueo )




# Salidas
    # * DO19         Bomba de Vacío
    # * DO20        Actuador 1 apertura
    # * DO9        Vacio empaque 1
    # * DO11        Aire comprimido empaque 1
    # * DO22         Actuador 1 cierre


# Parámetros
    # * Presión atmosférica
    # * Tiempo de apertura
    # * Tiempo de cierre
    # * Presion baja de empaque


# Acciones
    # * Desbloquear
    # * Bloquear
    # * Abrir
    # * Cerrar
    # * Rebote-atrapamiento


# Eventos
    # * Comando Abrir
    # * Comando Cerrar
    # * Atrapamiento detectado
    # * Tiempo agotado
    # * Apertura Detectada
    # * Cierre detectado


# Estados
    # * Desconocido
    #    * Salidas 
    #       * Ninguna
    #    * Entradas
    #       * Puerta cerrada 1 = 0
    #       * Puerta abierta 1 = 0
    #       * Atrapamiento 1 = 0
    #    * Eventos
    #       * Comando Abrir
    # * Cerrada
    #    * Salidas
    #       * ninguna
    #    * Entradas
    #       * Puerta cerrada 1 = 1
    #       * Puerta abierta 1 = 0
    #       * Presión Empaque 1 >= 300 kPa
    #    * Eventos
    #       * Comando Abrir
    # * Abierta
    #    * Salidas
    #       * Ninguna
    #    * Entradas
    #       * Puerta cerrada 1 = 0
    #       * Puerta abierta 1 = 1
    #    * Eventos 
    #       * Comando cerrar
    # * Cerrando
    #    * Salidas
    #       * Bomba de vacío
    #       * Vacio empaque
    #       * Actuador de Cierre
    #    * Entradas
    #       * Puerta cerrada 1 = 0 
    #       * Puerta abierta 1 = 0
    #       * Presión empaque 1 < Presión atmosférica
    #    * Eventos
    #       * Cierre detectado
    #       * Atrapamiento detectado
    #       * Tiempo agotado
    # * Abriendo
    #    * Salidas
    #       * Bomba de vacío
    #       * Vacio empaque
    #       * Actuador de apertura
    #    * Entradas
    #       * Puerta cerrada 1 = 0
    #       * Puerta abierta 1 = 0
    #       * Presión empaque 1 < Presión atmosférica
    #    * Eventos 
    #       * Cierre detectado
    #       * Tiempo agotado
    # * Error
    # * Atrapada
    #    * Salidas
    #       * ninguna
    #    * Entradas
    #       * Atrapamiento 1 = 1
    #    * Eventos
    #       * Apertura automatica


# Transiciones
    # * Desconocido -> Abriendo
    # * Abriendo -> Abierta
    # * Abierta -> Cerrando
    # * Cerrando -> Cerrado
    # * Cerrada -> Abriendo
    # * Abriendo -> Error
    # * Cerrando -> Error
    # * Cerrando -> Atrapada
    # * Atrapada -> Abriendo
    
# Timers
    # * Tiempo de apertura
    # * Tiempo de cierre
    
# Errores
    # * Tiempo de apertura agotado
    # * Tiempo de cierre agotado
    # * Inconsistencia de sensores

# Idea base antes de codigo:
    #La puerta debe porder decir en que estado esta
    #Que evento ocurrio
    #Que accion se esta realizando
    #A que estado nuevo pasar 
    
#Enum de estados de la puerta (Claridad absoluta)
#Nada de strings sueltos
#Esto evita errores tontos y hace el debug legible

from autoclave.devices.puertas.enum_doors import DoorState
from autoclave.devices.puertas.base_puertas import Door
from autoclave.state_machine.alarms.catalogo import PUE_04, PUE_05, PUE_06, PUE_07, PUE_09, PUE_10
from autoclave.core.runtime.motivos import Motivo
import logging
import time


logger = logging.getLogger(__name__)

#============================
# CLASE PUERTA
#============================
class AdvancedDoor(Door):
    def __init__(self, name, di, do, ai, estado, setdo, config, alarm_manager):
        # io: objeto que sabe escribir salidas digitales (hardware/mock)
        self.config = config
        self.name = name
        self.di = di
        self.do = do
        self.ai = ai
        self.estado = estado
        self.set_do = setdo
        self.alarm_manager = alarm_manager

        self.timer_start = None
        self._estabilizacion_start = None
        self._pulso_bloqueo_enviado = False
        self._pulso_desbloqueo_enviado = False
        # avisos PUE-06/PUE-07 activos (para resolverlos una sola vez)
        self._aviso_atrapada = False
        self._aviso_error = False   # False o el código de lectura de PUE-07 activo
        self._aviso_cierre = False  # PUE-09 activo (tiempo de cierre agotado)
        self._aviso_empaque = None  # PUE-10: última presión publicada (None = inactiva)
        # 9-dic: callable -> True si se puede reabrir tras un tiempo de cierre
        # agotado (ServicioPuertas._can_open_physical: paro, cámara segura con
        # datos vigentes y las demás puertas CERRADO). Sin él no se reabre
        # (falla cerrada).
        self.puede_reabrir = None
    #============================
    #LECTURA DE ENTRADAS
    #============================
    
    def puerta_abierta(self, ):
        val =self.estado.sensores_di.get(self.di["abierta"])
        return val if val is not None else False
    
    def puerta_cerrada(self, ):
        val = self.estado.sensores_di.get(self.di["cerrada"])
        return val if val is not None else False
    
    def atrapamiento(self, ):
        # Sensor NC: el equipo envía 0 cuando la puerta está atrapada y 1 en
        # operación normal, señal invertida respecto al resto de las DI.
        if "atrapamiento" not in self.di:
            return False
        val = self.estado.sensores_di.get(self.di["atrapamiento"])
        if val is None:
            return False
        return val == 0
    
    def presion_empaque(self, ):
        if "presion_empaque" not in self.ai:
            return 0.0
        val = self.estado.sensores_pres.get(self.ai["presion_empaque"])
        return val if val is not None else 0.0

    #============================
    #ACCIONES (SALIDAS)
    #============================
    
    def _accionar(self, clave: str, value: bool) -> None:
        """R8 (SAF-02, 3.ª vuelta): una salida de puerta reasignada sin
        verificar no la enciende la máquina de la puerta (el modo prueba manda
        por canal directo y sí puede, para verificarla)."""
        canal = self.do[clave]
        if value and canal in getattr(self.set_do, "canales_inhibidos", frozenset()):
            logger.warning("Puerta: DO%s (%s) reasignada sin verificar; se mantiene apagada",
                           canal, clave)
            value = False
        self.set_do.set_output(canal, value)

    #Activa actuador de apertura
    def abrir_on (self):
        if "abrir" in self.do:
            self._accionar("abrir", True)
        #logger.info("Actuador de apertura activado.")

    #Desactiva actuador de apertura
    def abrir_off (self):
        if "abrir" in self.do:
            self._accionar("abrir", False)
        #logger.info("Actuador de apertura desactivado.")
        

    #Activa actuador de cierre
    def cerrar_on (self):
        if "cerrar" in self.do:
            self._accionar("cerrar", True)
        #logger.info("Actuador de cierre activado.")
        
    #Desactiva actuador de cierre
    def cerrar_off (self):
        if "cerrar" in self.do:
            self._accionar("cerrar", False)
        #logger.info("Actuador de cierre desactivado.")
        
        
    #Bloquea la puerta (Aire comprimido al empaque)
    def bloquear_on(self):
        if "bloquear" in self.do:
            self._accionar("bloquear", True)
        #logger.info("Bloqueo de puerta activado.")
        
        
    def bloquear_off(self):
        if "bloquear" in self.do:
            self._accionar("bloquear", False)
        #logger.info("Bloqueo de puerta desactivado.")
        
        
    #Desbloquea la puerta (Corta aire comprimido al empaque)
    def desbloquear_on(self):
        if "desbloquear" in self.do:
            self._accionar("desbloquear", True)
        #logger.info("Desbloqueo de puerta activado.")
        
    
    def desbloquear_off(self):
        if "desbloquear" in self.do:
            self._accionar("desbloquear", False)
        #logger.info("Desbloqueo de puerta desactivado.")
        
    #Bomba encendida
    def vacio_on(self):
        self.set_do.bomba_vacio_on()
        #logger.info("Bomba de vacio encendida.")

        
    #Bomba apagada
    def vacio_off(self):
        self.set_do.bomba_vacio_off()
        #logger.info("Bomba de vacio apagada.")
        
    #============================
    #MAQUINA DE ESTADOS
    #============================
    
    def get_state(self):
        return self.estado.get_door_state(self.name)

    def set_state(self, new_state):
        self.estado.update_door_state(self.name, new_state)

    
    
    def update(self):
        self._actualizar_estado()
        self._vigilar_avisos()

    def _actualizar_estado(self):
        #Lógica de transición de estados basada en entradas y eventos
        if self.get_state() is None:
            logger.error("Error: Estado de puerta no definido.")
            self.set_state(DoorState.DESCONOCIDO)
            return       
        elif self.get_state() == DoorState.DESCONOCIDO:
            logger.info("Estado actual: DESCONOCIDO.")
            # Lógica para manejar transiciones desde DESCONOCIDO
            self._from_desconocido()
        
        elif self.get_state() == DoorState.CERRADO:
            #logger.info("Estado actual: CERRADO.")
            # Lógica para manejar comandos y transiciones desde CERRADO
            self._from_cerrado()
        
        elif self.get_state() == DoorState.ABIERTO:
            #logger.info("Estado actual: ABIERTO.")
            # Lógica para manejar comandos y transiciones desde ABIERTO
            self._from_abierto()
        
        elif self.get_state() == DoorState.CERRANDO:
            #logger.info("Estado actual: CERRANDO.")
            # Lógica para manejar transiciones desde CERRANDO
            self._from_cerrando()
        
        elif self.get_state() == DoorState.ABRIENDO:
            #logger.info("Estado actual: ABRIENDO.")
            # Lógica para manejar transiciones desde ABRIENDO
            self._from_abriendo()
        
        elif self.get_state() == DoorState.ATRAPADA:
            #logger.info("Estado actual: ATRAPADA.")
            # Lógica para manejar transiciones desde ATRAPADA
            self._from_atrapada()
        
        elif self.get_state() == DoorState.ERROR:
            #logger.info("Estado actual: ERROR.")
            # Lógica para manejar transiciones desde ERROR
            self._from_error()
            
    #============================
    #TRANSICIONES DE ESTADOS
    #============================
    
    def _from_desconocido(self):
        abierta = self.puerta_abierta()
        cerrada = self.puerta_cerrada()

        if abierta and not cerrada:
            self.vacio_off()
            self.set_state(DoorState.ABIERTO)
            return

        if cerrada and not abierta:
            # estabilización no bloqueante
            if self._estabilizacion_start is None:
                self._estabilizacion_start = time.monotonic()
                return  # esperar al próximo ciclo

            if time.monotonic() - self._estabilizacion_start < 0.3:
                return  # aún esperando

            self._estabilizacion_start = None  # reset
            bloqueo = self.presion_empaque()
            if bloqueo >= self.config.get("presion_empaque"):
                self.set_state(DoorState.CERRADO)
            else:
                self.set_state(DoorState.CERRANDO)
            return

        self.set_state(DoorState.ERROR)
        logger.error(f"Error: Estado inicial de puerta inconsistente.")

    
    def _from_abriendo(self):
        safe_mode = self.estado.get_flag("FALLO_SUMINISTRO_ELECTRICO")

        if self.timer_start is None:
            self.timer_start = time.monotonic() + self.config.get("timeout_puerta")
            self.bloquear_off()
            self.cerrar_off()
            if safe_mode:
                self._alarma_activar(PUE_04)
            else:
                self.vacio_on()
            self.desbloquear_on()
            logger.info("Iniciando apertura de puerta%s.", " (modo seguro)" if safe_mode else "")
            return

        # Mantener desbloquear activo hasta que el empaque alcance vacío
        if self.presion_empaque() > self.config.get("vacio_empaque"):
            self.desbloquear_on()
        else:
            self.desbloquear_off()

        umbral = (
            (self.config.get("presion_admosferica") or 101.3) +
            (self.config.get("rango_presion_atm") or 20.0)
            if safe_mode
            else self.config.get("vacio_empaque")
        )

        if self.presion_empaque() <= umbral:
            self.abrir_on()

        if self.puerta_abierta() and not self.puerta_cerrada():
            self.abrir_off()
            self.vacio_off()
            self._alarma_resolver(PUE_04)
            self.timer_start = None
            self._pulso_desbloqueo_enviado = False
            self.set_state(DoorState.ABIERTO)
            logger.info("Puerta abierta correctamente.")
            return

        if time.monotonic() > self.timer_start:
            self.abrir_off()
            self.vacio_off()
            self._alarma_resolver(PUE_04)
            self.timer_start = None
            self._pulso_desbloqueo_enviado = False
            self.set_state(DoorState.ERROR)
            logger.error("Error: Tiempo de apertura agotado.")
    
    def _from_abierto(self):
        # Apaga actuadores propios de esta puerta (no la bomba de vacío que es compartida)
        self.abrir_off()
        self.cerrar_off()
        self.desbloquear_off()
        self.bloquear_off()
        if not self.puerta_abierta():
            self.set_state(DoorState.ERROR)
            logger.error("Error: Inconsistencia detectada, puerta no está abierta.")
            return
        if self.puerta_cerrada():
            self.set_state(DoorState.ERROR)
            logger.error("Error: Inconsistencia detectada, puerta no puede estar abierta y cerrada a la vez.")
            return
    
    def _from_cerrado(self):
        self.cerrar_on()
        if not self.puerta_cerrada():
            self.set_state(DoorState.ERROR)
            logger.error("Error: Inconsistencia detectada, puerta no está cerrada.")
            return
        if self.puerta_abierta():
            self.set_state(DoorState.ERROR)
            logger.error("Error: Inconsistencia detectada, puerta no puede estar abierta y cerrada a la vez.")
            return
        if self.presion_empaque() < self.config.get("presion_empaque"):
            self.bloquear_on()
            logger.warning(f"Puerta {self.name}: presión de empaque baja, re-presurizando.")
        else:
            self.bloquear_off()
        
    
    def _from_cerrando(self):
        safe_mode = self.estado.get_flag("FALLO_SUMINISTRO_ELECTRICO")

        if self.timer_start is None:
            self.timer_start = time.monotonic() + self.config.get("timeout_puerta")
            self._pulso_bloqueo_enviado = False
            self._pulso_desbloqueo_enviado = False
            # 9-dic (revisión SAF-02): la válvula de inflado pudo quedar activa
            # en ERROR; nunca junto con desbloquear
            self.bloquear_off()
            if safe_mode:
                self._alarma_activar(PUE_05)
            else:
                self.vacio_on()
            self.desbloquear_on()
            logger.info("Iniciando cierre de puerta%s.", " (modo seguro)" if safe_mode else "")

        if not self._pulso_desbloqueo_enviado:
            self.desbloquear_on()
            self._pulso_desbloqueo_enviado = True

        if self.atrapamiento():
            self.cerrar_off()
            self._alarma_resolver(PUE_05)
            self.timer_start = None
            self._pulso_bloqueo_enviado = False
            self._pulso_desbloqueo_enviado = False
            self.set_state(DoorState.ATRAPADA)
            return

        umbral = (
            (self.config.get("presion_admosferica") or 101.3) +
            (self.config.get("rango_presion_atm") or 20.0)
            if safe_mode
            else self.config.get("vacio_empaque")
        )

        if self.presion_empaque() <= umbral and not self.puerta_cerrada():
            self.cerrar_on()

        if self.puerta_cerrada() and not self.puerta_abierta():
            self.desbloquear_off()
            self.vacio_off()
            self.bloquear_on()

            if self.presion_empaque() >= self.config.get("presion_empaque"):
                self.bloquear_off()
                self._alarma_resolver(PUE_05)
                self.timer_start = None
                self.set_state(DoorState.CERRADO)
                logger.info("Puerta cerrada correctamente.")
                return

        if time.monotonic() > self.timer_start:
            self.cerrar_off()
            self.vacio_off()
            self.desbloquear_off()
            self._alarma_resolver(PUE_05)
            self._pulso_bloqueo_enviado = False
            self.timer_start = None
            if self.puerta_cerrada() and not self.puerta_abierta():
                # 9-dic: cerrada pero el empaque no llegó a la presión: la
                # válvula de inflado sigue activa (también en ERROR) hasta
                # confirmar la presión; PUE-10 lo dice (_vigilar_avisos).
                self.bloquear_on()
                self.set_state(DoorState.ERROR)
                logger.error("Puerta %s cerrada sin presión de empaque (%.0f kPa); "
                             "válvula de inflado activa.", self.name, self.presion_empaque())
                return
            # 9-dic: no llegó a cerrada. Se reabre solo si se cumplen las
            # condiciones de una apertura manual (revisión SAF-01: cámara segura,
            # paro, las demás puertas cerradas, bloqueo mecánico); PUE-09 avisa.
            self.bloquear_off()
            segundos = self.config.get("timeout_puerta")
            if self._se_puede_reabrir():
                self._alarma_activar(PUE_09, segundos=segundos, lectura_codigo="reabierta")
                self._aviso_cierre = True
                self.set_state(DoorState.ABRIENDO)
                logger.error("Tiempo de cierre agotado en %s: se vuelve a abrir.", self.name)
            else:
                self._alarma_activar(PUE_09, segundos=segundos, lectura_codigo="no_reabierta")
                self._aviso_cierre = True
                self.set_state(DoorState.ERROR)
                logger.error("Tiempo de cierre agotado en %s: no se reabre (no se cumplen "
                             "las condiciones de apertura).", self.name)

    def _se_puede_reabrir(self) -> bool:
        """True solo si el servicio lo permite y no hay bloqueo mecánico. Sin
        el callable o ante un error, False (no se reabre)."""
        if "bloqueo" in self.di and self.estado.sensores_di.get(self.di["bloqueo"]):
            return False
        if self.puede_reabrir is None:
            return False
        try:
            return self.puede_reabrir() is True
        except Exception:
            logger.exception("Puerta %s: no se pudo consultar si puede reabrir", self.name)
            return False
            

    def _from_atrapada(self):
        self.cerrar_off()
        self.timer_start = None
        logger.info("Puerta atrapada, intentando apertura automática.")
        
        if not self.puerta_abierta() :
            self.set_state(DoorState.ABRIENDO)
            logger.info("Iniciando apertura automática de puerta atrapada.")
        
        else:
            self.vacio_off()
            self.set_state(DoorState.ABIERTO)
            logger.info("Puerta liberada y abierta correctamente.")
        
    def _from_error(self):
        #intenta recuperar a estado conocido
        abierta = self.puerta_abierta()
        cerrada = self.puerta_cerrada()
        
        if abierta and not cerrada:
            self.vacio_off()
            self.set_state(DoorState.ABIERTO)
            logger.info("Recuperación de error: Estado detectado ABIERTO.")
            return
        
        if cerrada and not abierta:
            
            if self._estabilizacion_start is None:
                self._estabilizacion_start = time.monotonic()
                return  # esperar al próximo ciclo
            
            if time.monotonic() - self._estabilizacion_start < 0.3:
                return  # aún esperando
            
            self._estabilizacion_start = None  # reset
            bloqueo = self.presion_empaque()
            if bloqueo >= self.config.get("presion_empaque"):
                self.set_state(DoorState.CERRADO)
                logger.info("Recuperación de error: Estado detectado CERRADO.")
                return
            
            else:
                # 9-dic: cerrada sin presión de empaque: la válvula de inflado
                # queda activa hasta confirmar la presión (PUE-10 lo dice)
                self.bloquear_on()
                return
            
        # 9-dic (revisión SAF-02): sin cerrada no se infla el empaque
        self.bloquear_off()
        self.set_state(DoorState.ERROR)
        logger.error("Error persistente: Estado de puerta inconsistente.")
        
        
    #============================
    #HELPERS DE ALARMAS
    #============================

    def _vigilar_avisos(self):
        """8-dic: avisos en pantalla de lo que antes solo iba al log; se
        despejan solos.
        - PUE-06: activo en ATRAPADA; se despeja cuando la puerta ya no se
          mueve ni está atrapada y el sensor de atrapamiento lee normal (un
          sensor que sigue en 0, p. ej. cable suelto, lo mantiene).
        - PUE-07 (ALARMA desde el 9-dic): activo mientras la puerta esté en
          ERROR, con la lectura de los finales de carrera."""
        estado = self.get_state()
        if estado == DoorState.ATRAPADA:
            if not self._aviso_atrapada:
                self._alarma_activar(PUE_06)
                self._aviso_atrapada = True
        elif (self._aviso_atrapada
              and estado not in (DoorState.CERRANDO, DoorState.ABRIENDO)
              and not self.atrapamiento()):
            self._alarma_resolver(PUE_06)
            self._aviso_atrapada = False

        # PUE-10 (9-dic): en ERROR, cerrada y con el empaque bajo la presión de
        # cierre. Se despeja sola al salir de esa condición (p. ej. CERRADO).
        sin_empaque = (estado == DoorState.ERROR and bool(self.puerta_cerrada())
                       and not bool(self.puerta_abierta())
                       and self.presion_empaque() < (self.config.get("presion_empaque") or 0))
        if sin_empaque:
            pres = round(float(self.presion_empaque()))
            if self._aviso_empaque != pres:   # actualiza el valor sin ocurrencia nueva
                self._alarma_activar(PUE_10, pres=pres,
                                     minimo=float(self.config.get("presion_empaque") or 0),
                                     lectura_codigo=self._codigo_empaque())
                self._aviso_empaque = pres
        elif self._aviso_empaque is not None:
            self._alarma_resolver(PUE_10)
            self._aviso_empaque = None

        # PUE-09 (9-dic): se despeja cuando esa puerta queda CERRADO
        if self._aviso_cierre and estado == DoorState.CERRADO:
            self._alarma_resolver(PUE_09)
            self._aviso_cierre = False

        # PUE-07: la lectura «cerrada sin empaque» la cubre PUE-10, más precisa
        if estado == DoorState.ERROR and not sin_empaque:
            # Se reactiva solo si cambia la lectura: activar() sobre la misma
            # instancia actualiza el texto sin crear una ocurrencia nueva.
            lectura = self._lectura_error()
            if self._aviso_error != lectura[0]:
                self._alarma_activar(PUE_07, lectura=lectura[1], lectura_codigo=lectura[0])
                self._aviso_error = lectura[0]
        elif self._aviso_error:
            self._alarma_resolver(PUE_07)
            self._aviso_error = False

    def _codigo_empaque(self) -> str:
        """'sin_lectura' si el sensor del empaque no da dato; si no, 'baja'."""
        if "presion_empaque" not in self.ai:
            return "sin_lectura"
        return ("sin_lectura" if self.estado.sensores_pres.get(self.ai["presion_empaque"]) is None
                else "baja")

    # 9-dic (Cristian Cubides): PUE-07 dice qué leen los finales de carrera.
    _LECTURAS_ERROR = {
        "ninguno": "no está ni en abierta ni en cerrada (ningún final de carrera activo)",
        "ambos": "marca abierta y cerrada a la vez",
        "sin_empaque": "marca cerrada, pero el empaque no llegó a la presión de cierre",
        "general": "los sensores de abierta y cerrada no coinciden o se agotó el "
                   "tiempo de movimiento",
    }

    def _lectura_error(self):
        """(código, texto en español) de la lectura de una puerta en ERROR."""
        abierta, cerrada = bool(self.puerta_abierta()), bool(self.puerta_cerrada())
        if not abierta and not cerrada:
            codigo = "ninguno"
        elif abierta and cerrada:
            codigo = "ambos"
        elif cerrada:
            codigo = "sin_empaque"   # _from_error no la da por CERRADO sin presión
        else:
            codigo = "general"       # solo abierta: transitorio, se recupera sola
        return codigo, self._LECTURAS_ERROR[codigo]

    def _alarma_activar(self, codigo, **extra):
        if self.alarm_manager is not None:
            self.alarm_manager.activar(codigo, origen=self.name, puerta=self.name, **extra)

    def _alarma_resolver(self, codigo):
        if self.alarm_manager is not None:
            self.alarm_manager.resolver(codigo, origen=self.name)

    #============================
    #COMANDOS EXTERNOS
    #============================

    # Orígenes desde los que se acepta abrir: la puerta quieta. En movimiento
    # (ABRIENDO, CERRANDO) o atrapada (ATRAPADA ya invierte sola) se rechaza:
    # abrir desde CERRANDO dejaba energizados a la vez cerrar y abrir (o
    # bloquear y desbloquear) y heredaba el plazo del cierre.
    _ABRIR_DESDE = frozenset({DoorState.CERRADO, DoorState.DESCONOCIDO, DoorState.ERROR})

    def cmd_abrir(self):
        """Devuelve (ok, motivo): el resultado real de la orden (T-18)."""
        estado = self.get_state()
        if estado == DoorState.ABIERTO:
            return False, Motivo("ya_abierta", "La puerta ya está abierta")
        if estado not in self._ABRIR_DESDE:
            logger.warning("Puerta %s: apertura denegada en %s.", self.name, estado.name)
            return False, Motivo("en_movimiento", f"La puerta está en movimiento ({estado.name})",
                                estado=estado.name)
        if "bloqueo" in self.di:
            if self.estado.sensores_di.get(self.di["bloqueo"]):
                logger.warning("Puerta %s: bloqueada mecánicamente, apertura denegada.", self.name)
                return False, Motivo("bloqueada", "Puerta bloqueada mecánicamente")
        # arranque limpio: _from_abriendo apaga cerrar/bloquear y fija un plazo nuevo
        self.timer_start = None
        self.set_state(DoorState.ABRIENDO)
        return True, ""

    # 8-dic (Cristian Cubides): también desde ERROR, para no dejar el equipo
    # sin ninguna orden posible (p. ej. sensores inconsistentes con la otra
    # puerta abierta, que impide abrir). El cierre conserva sus protecciones:
    # el atrapamiento lo corta (ATRAPADA → reapertura) y, si no confirma
    # cerrada en timeout_puerta, vuelve a ERROR.
    _CERRAR_DESDE = frozenset({DoorState.ABIERTO, DoorState.ERROR})

    def cmd_cerrar(self):
        """Devuelve (ok, motivo): se cierra desde ABIERTO o ERROR (T-18)."""
        if self.get_state() in self._CERRAR_DESDE:
            # arranque limpio: _from_cerrando fija un plazo nuevo
            self.timer_start = None
            self._pulso_bloqueo_enviado = False
            self._pulso_desbloqueo_enviado = False
            self.set_state(DoorState.CERRANDO)
            return True, ""
        estado = self.get_state().name
        return False, Motivo("no_abierta", f"La puerta no está abierta ({estado})", estado=estado)