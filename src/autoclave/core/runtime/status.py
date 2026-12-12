#este archivo sera un cofre sonde se almacenaran los estados tanto de sensores como del sistema en general
#estos estados seran accedidos por los diferentes modulos del sistema para su funcionamiento
#estos estados podran ser actualizados por el modulo control loop

#Actualizacion : 
    #se agregaran los estados de las (DI) entradas digitales
import logging
import math

from autoclave.devices.puertas.advanced_door import DoorState
from autoclave.state_machine.machine.enum_global import GlobalState

logger = logging.getLogger(__name__)

# P7 / D-14.7 (tanda 16): rangos de plausibilidad de las lecturas vivas, los
# mismos "rango" de CALIBRACION_PLAUSIBLE (core/managers/catalogo_parametros.py;
# se fijan aquí para no acoplar el estado al catálogo; una prueba vigila que
# coincidan). Una lectura numérica finita fuera de rango se publica como None
# (sin lectura): de ahí actúan las rutas existentes (Principal -> SEN-02,
# Referencia -> SEN-11 / NO CONFORME, presión -> sin lectura). Un valor no
# numérico o no finito pasa como antes (lo trata lectura_valida). 0 tampoco
# cambia (sigue siendo "sin señal" en otras rutas).
RANGO_PLAUSIBLE_TEMP_C = (0.0, 200.0)
RANGO_PLAUSIBLE_PRES_KPA = (-10.0, 450.0)


def _fuera_de_rango(valor, rango) -> bool:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return False
    if not math.isfinite(valor):
        return False
    return not (rango[0] <= valor <= rango[1])


class EstadoAutoclave:
    # El índice es la posición de la lectura en la trama del módulo E/S. La
    # posición 3 (temp_chaqueta) ya no se lee: ese sensor se retiró de todos
    # los equipos (planeacion_backend_autenticacion.md, decisión 24, T-19).
    # Los demás conservan su posición.
    # temp_drenaje_cam (posición 4) era de una versión anterior y ya no existe:
    # su entrada la ocupa ahora temp_drenaje, y la posición 5 queda sin sensor
    # (decisión de Cristian Cubides, adenda E0/E1, 2026-10-12).
    map_temp = {
        "temp_camara": 0,
        "temp_2_camara": 1,
        "temp_ref": 2,
        "temp_drenaje": 4,
    }

    map_pres = {
        "pres_camara": 0,
        "pres_chaqueta": 1,
        "pres_empaque_1": 2,
        "pres_empaque_2": 3,
    }
    
    map_di = {
        "aire_comprimido": 0,
        "presion_agua": 1,
        "puerta_1_cerrada": 2,
        "puerta_1_abierta": 3,
        "puerta_2_cerrada": 4,
        "puerta_2_abierta": 5,
        "atrapamiento_puerta_1": 6,
        "atrapamiento_puerta_2": 7,
        "agua_bomba": 8, 
        "agua_generador": 9,
        "paro_emergencia": 10,
        "agua_camara": 11,
        "vapor_suministro": 12,
        "suministro_electrico": 13,
    }
    
    map_do = {
        "vapor_generador": 0,
        "vapor_caldera": 1,
        "vapor_chaqueta": 2,
        "vapor_camara": 3,
        "descompresion_rapida": 4,
        "descompresion_lenta": 5,
        "descompresion_chaqueta": 6,
        "vacio_camara": 7,
        "desbloqueo_puerta_1": 8,
        "desbloqueo_puerta_2": 9,
        "bloqueo_puerta_1": 10,
        "bloqueo_puerta_2": 11,
        # 12 (DO 13): libre. Era aire_comprimido_chaqueta, retirada en la
        # tanda 11 (D11-2); las demás conservan su número.
        "aire_comprimido_camara": 13,
        "aire_admosferico_camara": 14,
        "agua_chaqueta": 15,
        "agua_intercambiador": 16,
        "agua_bomba": 17,
        "bomba_vacio": 18,
        "abrir_puerta_1": 19,
        "abrir_puerta_2": 20,
        "cerrar_puerta_1": 21,
        "cerrar_puerta_2": 22,
        # 23 (DO 24): libre desde la tanda 19. Tanda 19 (decisión 4 de
        # Cristian Cubides, MOD-05): el buzzer es de 24 VDC y pasa a DO 25, para no
        # compartir común con las cargas de otra tensión del grupo 17-24.
        # Aplica a los dos enlaces de E/S.
        "buzer_alarma": 24,
    }
    
    state_doors = {
        "Puerta 1": 0,
        "Puerta 2": 1,
    }
    
    state_maquina = {
        "Estado":0,
    }
    
    _flags_map = {
        "LISTO_PARA_CICLO":             0,
        "START_CICLO":                  1,
        "FALLO_GENERAL":                2,
        "PARO_EMERGENCIA":              3,
        "CICLO_CANCELADO":              4,
        "CICLO_CONFIRMADO":             5,   # operador confirmó la visualización del resultado
        "RESET_FALLA":                  6,   # operador solicitó salir del estado FALLA
        "FALLO_SUMINISTRO_ELECTRICO":   7,
        # U4 (tanda 2): paro de verdad (enlace + DI vigente + entrada en 0).
        # PARO_EMERGENCIA también es True sin datos del módulo E/S (A-3).
        "PARO_REAL":                    8,
    }

    def __init__(self):
        self.data = {}
        self.sensores_temp = {k: None for k in self.map_temp}
        self.sensores_pres = {k: None for k in self.map_pres}
        self.sensores_di = {k: 0 for k in self.map_di}
        self.salidas_do = {k: 0 for k in self.map_do}
        self.estado_puertas = {k: DoorState.DESCONOCIDO for k in self.state_doors}
        self.estado_maquina = {k: GlobalState.PREPARACION for k in self.state_maquina}
        self.flags = {k: False for k in self._flags_map}
        # Fase actual del ciclo (string legible para la UI)
        self.fase_ciclo: str = ""
        # Motivo específico del último fallo de ciclo (para tickets/DB);
        # se limpia al iniciar cada ciclo nuevo
        self.motivo_fallo: str = ""
        self.codigo_fallo: str = ""
        # I4 (tanda 6): parámetros de la alarma del fallo (JSON en la BD)
        self.valores_fallo: dict = {}
        # True cuando la fase activa ya alcanzó las condiciones y está en sostenimiento
        self.fase_en_sostenimiento: bool = False
        # Progreso del pre-vacío: "A 1/4", "B 2/4", etc. (vacío cuando no aplica)
        self.prevacio_progreso: str = ""
        # Paso interno de la fase activa (p.ej. pasos de PRE_VACIO). Cuando cambia,
        # el CycleLogger imprime una línea de referencia aunque no se haya cumplido
        # el intervalo periódico de impresión. Vacío cuando la fase no lo usa.
        self.sub_estado_ciclo: str = ""
        # Letalidad acumulada (F0, min equivalentes a 121.1°C). F0E-03
        # (12-dic): f0_acumulado es el F0 total del ciclo (todas las fases,
        # solo registro) y f0_exposicion el de CALENTAMIENTO/ESTERILIZACION,
        # el que decide el fin con criterio F0. Se limpian al iniciar cada
        # ciclo nuevo (CicloState.reset())
        self.f0_acumulado: float = 0.0
        self.f0_exposicion: float = 0.0
        # C-13.7 / LLF A-1: restante y total del conteo de exposición que
        # publica ESTERILIZACION para la pantalla (None fuera de la fase).
        # Nada de control los lee.
        self.exposicion_restante_s = None
        self.exposicion_total_s = None
        # CAS-02/CAS-03 (tanda 33): {nivel, consigna, valvula} del control en
        # cascada de vapor_chaqueta (modo chaqueta, ESTERILIZACION y
        # ESTABLE_PREESTERILIZACION). Solo publicación; None fuera de esas fases.
        self.cascada_chaqueta = None
        # PAM-02 (9-nov): presión de trabajo (kPa abs) y d = P_trabajo -
        # Psat(t_obj) (kPa) fijados por CALENTAMIENTO al enclavar t_obj (con
        # sólidos, el desfase Principal/saturación; con el empuje de líquidos
        # incluye la presión que dejó el empuje, acotada al tope);
        # ESTERILIZACION lee d. Solo publicación; None fuera de ciclo y antes
        # del enclave.
        self.presion_trabajo = None
        self.desfase_trabajo = None
        # T30-02: datos de progreso de la fase activa que publican
        # CALENTAMIENTO (ventana de estabilización), DESCOMPRESION (modos 4/5
        # enfriando) y SECADO (conteo de la fase) para la pantalla de ciclo en
        # curso. Solo publicación: nada de control los lee. None = sin dato.
        self.estabilizacion_s = None
        self.estabilizacion_total_s = None
        self.descompresion_enfriando = False
        self.secado_transcurrido_s = None
        self.secado_total_s = None
        # O1 (tanda 3): usuario autenticado que pidió el inicio (POST /cycle/start).
        # Lo fija el backend junto con START_CICLO y lo toma el CycleLogger al
        # crear el ciclo. "" = sin sesión.
        self.operador_inicio: str = ""
        # RCB-04.3 (registro de la carga): carga del inicio ya validada y
        # resuelta contra el catálogo ({"lote", "elementos", "impresion"}) o
        # None. Como operador_inicio: la fija el backend junto con START_CICLO
        # (siempre, también en None) y la consume el CycleLogger al crear el ciclo.
        self.carga_inicio = None
        # Avisos del ciclo que van al pie del ticket (SAF-04 de T3)
        self.avisos_ciclo: list = []
        # A13 (tanda 28): resultado del secado tras fallo del protocolo de
        # fallo ({"estado", "motivo", "segundos"}) o None; lo publica
        # ProtocoloFallo y lo lleva el CycleLogger al ticket y a la base
        self.secado_tras_fallo = None
        # A13-M4 (tanda 28b): True mientras el secado tras fallo está en curso
        # (vacío, apagado escalonado o ruptura); lo publica ProtocoloFallo y lo
        # lee camara_segura (NO ABRIR, motivo secando_vapor_residual)
        self.secando_tras_fallo = False
        # T2-a (tanda 7): segundos del ciclo sin datos del módulo E/S (tolerancia
        # por DI vencida); pausan la exposición y van al pie del ticket
        self.sin_datos_modulo_es_s: float = 0.0
        # D8-2.9 (tanda 8): True si en el tick actual llegó una trama DI
        # vigente, distinta y nueva (lo publica ControlLoop antes de correr la
        # máquina de estados); None = sin información (se cuenta cada tick)
        self.trama_di_nueva = None
        # TMG-01 (revisión S2a): instante (time.monotonic) de la última trama
        # DI vigente; el tramo sin datos del ciclo empieza ahí. None = sin dato
        self.ultima_di_valida_mono = None
        # F4 (tanda 16), contratos del ciclo (los escribe CicloState):
        # - aislamiento_camara: AislamientoCamara del ciclo en curso (VCH-AIS),
        #   una instancia por ciclo, compartida por CALENTAMIENTO y ESTERILIZACION;
        # - inhibir_vapor_chaqueta: corte de chaqueta (D-CHQ / SAF-09) vigente en
        #   el tick; CICLO lo fija antes de fase.update() y las fases no
        #   encienden vapor_chaqueta mientras sea True;
        # - modo_vapor: "chaqueta" / "camara" en ciclo (VCH-SEL), None fuera.
        # FC-08 (tanda 21): no_conforme / motivo_no_conforme /
        # no_conforme_reconocido (C-13.7b, P4) se retiraron; la Referencia sin
        # lectura queda como observación en avisos_ciclo.
        self.aislamiento_camara = None
        self.inhibir_vapor_chaqueta: bool = False
        self.modo_vapor = None
        # FC-12 (tanda 21): usuario identificado que canceló el ciclo en curso
        # (lo fija POST /cycle/abort con un token válido; CicloState.reset()
        # lo limpia al iniciar cada ciclo)
        self.cancelado_por: str | None = None
        # Vaciado de chaqueta tras un ciclo líquido 4/5 (VaciadoChaqueta de
        # state_machine/states/vaciado_chaqueta.py). Lo arma CicloState al
        # confirmar el COMPLETADO y lo conduce PREPARADO; vive aquí porque
        # set_active_cycle reconstruye la StateMachine. None = inactivo.
        self.vaciado_chaqueta = None
        # Tanda 31 (ENT-01/02/04/05/12), contratos del fin de ciclo (los
        # escribe CicloState; POST /cycle/acknowledge fija los dos últimos;
        # CicloState.reset() los limpia al iniciar cada ciclo):
        # - entrega_camara: {"entregada", "motivos" (Motivo), "espera_restante_s",
        #   "forzable"} con el resultado pendiente; None antes del resultado;
        # - confirmacion_forzada: {"usuario", "motivo"} si un ingeniero confirmó
        #   sin la cámara entregada (ENT-04); None si no;
        # - confirmado_tras_paro: confirmado con el paro soltado sin la cámara
        #   entregada (ENT-05).
        self.entrega_camara = None
        self.confirmacion_forzada = None
        self.confirmado_tras_paro: bool = False

    def update(self, nuevos_datos):
        self.data.update(nuevos_datos)
        # P7 / D-14.7: canales fuera de rango en el episodio en curso (log del
        # valor crudo una vez por episodio y canal; se rearma al volver)
        fuera = self.__dict__.get("_p7_fuera_rango")
        if fuera is None:
            fuera = self.__dict__["_p7_fuera_rango"] = set()

        def plausible(tipo, nombre, valor, rango, unidad):
            clave = (tipo, nombre)
            if _fuera_de_rango(valor, rango):
                if clave not in fuera:
                    fuera.add(clave)
                    logger.warning(
                        "Lectura fuera del rango físico: %s = %r %s (rango %g a %g %s); "
                        "se publica sin lectura (P7)", nombre, valor, unidad,
                        rango[0], rango[1], unidad)
                return None
            if clave in fuera and isinstance(valor, (int, float)) and not isinstance(valor, bool) \
                    and math.isfinite(valor):
                fuera.discard(clave)
                logger.info("Lectura de nuevo en rango: %s = %r %s", nombre, valor, unidad)
            return valor

        #actualizamos los datos del cofre con los nuevos datos recibidos
        if "temperature" in nuevos_datos:
            temp_list = nuevos_datos["temperature"]
            for nombre, index in self.map_temp.items():
                try:
                    self.sensores_temp[nombre] = plausible(
                        "temperature", nombre, temp_list[index], RANGO_PLAUSIBLE_TEMP_C, "°C")
                except IndexError:
                    pass  # si falta un dato, lo ignora sin romper

        if "pressure" in nuevos_datos:
            pres_list = nuevos_datos["pressure"]
            for nombre, index in self.map_pres.items():
                try:
                    self.sensores_pres[nombre] = plausible(
                        "pressure", nombre, pres_list[index], RANGO_PLAUSIBLE_PRES_KPA, "kPa")
                except IndexError:
                    pass
                
        if "raw_di" in nuevos_datos:
            di_list = nuevos_datos["raw_di"]
            for nombre, index in self.map_di.items():
                try:
                    self.sensores_di[nombre] = di_list[index]
                except IndexError:
                    pass
            # SPU-01 (SAF-03): una DI sin puerto queda sin dato, no en 0
            for nombre in self.sensores_di:
                if nombre not in self.map_di:
                    self.sensores_di[nombre] = None
        
        if "raw_do" in nuevos_datos:
            do_list = nuevos_datos["raw_do"]
            for nombre, index in self.map_do.items():
                try:
                    self.salidas_do[nombre] = do_list[index]
                except IndexError:
                    pass
    
    def update_door_state(self, door_name, state: DoorState ):
        if door_name in self.estado_puertas:
            self.estado_puertas[door_name] = state
            
    def get_door_state(self, door_name):
        return self.estado_puertas.get(
            door_name,
            DoorState.DESCONOCIDO
        )

            
    def set_machine_state(self, state: GlobalState):
        self.estado_maquina["Estado"] = state
    
    def get_machine_state(self) -> GlobalState:
        return self.estado_maquina.get("Estado")
    
    def set_flag(self, flag, value: bool):
        if flag in self.flags:
            self.flags[flag] = value
        else:
            raise ValueError(f"Flag no definido: {flag}")

    def get_flag(self, flag):
        return self.flags.get(flag, False)


    def reset_flags(self):
        for key in self.flags:
            self.flags[key] = False