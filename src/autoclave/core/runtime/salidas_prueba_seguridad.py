# core/runtime/salidas_prueba_seguridad.py
#
# S9 (tanda 9), revisión ★ SAF-01 (DECISIÓN SIN CONFIRMAR de la sesión
# principal): D9-1.3 permite el modo prueba con el estado seguro activo, y
# D-ES-15 permite en él todas las salidas. Así, con la cámara presurizada, un
# técnico podía desbloquear y abrir la puerta desde Entradas / Salidas (las
# puertas no se actualizan en pausa y el interlock de ServicioPuertas no
# aplica a las órdenes directas).
#
# Tanda 17 (ESG-02, decisión de Cristian Cubides, 26-oct 16:46) reemplaza SAF-01:
#
# - Bloqueos PROPIOS del estado seguro (código ESTADO_SEGURO; también con la
#   recuperación de arranque pendiente, que usa el mismo código): con LECTURA
#   VIGENTE de presión de cámara se retiran (el modo prueba ya pausa el
#   protocolo): quedan libres la descompresión rápida, la de chaqueta, el aire
#   comprimido de cámara, el vapor de generador y de caldera, y el vapor de
#   cámara salvo la protección 3. Sin lectura vigente de presión se mantienen
#   TODOS los bloqueos de antes (también las puertas).
# - Protecciones del modo prueba que rigen SIEMPRE (con o sin estado seguro).
#   Fallan cerradas: sin dato no se permite.
#   1. abrir_puerta_N y 2. desbloqueo_puerta_N (vacío al empaque): se rechazan
#      si la cámara no es segura EN PRESIÓN según camara_segura (fuera de
#      presion_atmosferica ± rango_presion_atm, también en vacío, o sin
#      lectura vigente): CAMARA_PRESURIZADA.
#      Además se conserva la regla anterior de puertas con la cámara no segura
#      por otra causa (temperatura del Principal, configuración):
#      CAMARA_NO_SEGURA (DECISIÓN SIN CONFIRMAR: ESG-02 no la retira).
#      bomba_vacio no se bloquea: solo lleva vacío al empaque con
#      desbloqueo_puerta_N abierto (AdvancedDoor enciende las dos), que ya está
#      protegido; sola evacúa la cámara por vacio_camara (DECISIÓN SIN CONFIRMAR).
#   3. vapor_camara: se rechaza si alguna puerta instalada no está confirmada
#      cerrada (puerta_N_cerrada falso, sin lectura o DI no vigente):
#      PUERTA_ABIERTA.
#   El lazo (ControlLoop, paso 2e) apaga en el mismo tick una salida que pasa
#   a estar bloqueada con la orden ya dada, y avisa en Entradas / Salidas.
# - Se conserva el corte del aire atmosférico (D8-3.19, aire_atmosferico_prueba).
#   La descompresión lenta (el venteo seguro) y el bloqueo de puerta (cerrar el
#   cerrojo) no se tocan. Pura: no toca salidas.

SALIDAS_PUERTA = ("abrir_puerta_1", "abrir_puerta_2", "desbloqueo_puerta_1", "desbloqueo_puerta_2")
SALIDAS_VAPOR = ("descompresion_rapida", "descompresion_chaqueta", "vapor_camara",
                 # revisión ★ pasada 2, P-a (DECISIÓN SIN CONFIRMAR): pueden
                 # presurizar o calentar la cámara; vapor_chaqueta no entra a
                 # la cámara y sigue permitida (PREGUNTA PARA CRISTIAN CUBIDES)
                 "aire_comprimido_camara", "vapor_generador", "vapor_caldera")
# ESG-02, protección 3
SALIDA_VAPOR_CAMARA = "vapor_camara"

# Códigos de rechazo (catálogo: io.err_*, vía sesion_backend)
CAMARA_NO_SEGURA = "salida_prueba_camara_no_segura"
ESTADO_SEGURO = "salida_prueba_estado_seguro"
# ESG-02 (textos F3: io.err_puerta_camara_presurizada, io.err_vapor_puerta_abierta)
CAMARA_PRESURIZADA = "salida_prueba_camara_presurizada"
PUERTA_ABIERTA = "salida_prueba_puerta_abierta"

MOTIVOS = {
    CAMARA_NO_SEGURA: "La cámara no es segura: no se puede desbloquear ni abrir la puerta",
    ESTADO_SEGURO: ("La cámara se está llevando a estado seguro: no se puede encender "
                    "esta salida"),
    CAMARA_PRESURIZADA: ("No se puede abrir ni desbloquear la puerta: la cámara está "
                         "presurizada o en vacío, o no hay lectura de presión"),
    PUERTA_ABIERTA: ("No se puede abrir el vapor de cámara: hay una puerta abierta o sin "
                     "confirmación de cerrada"),
}

# ESG-02: aviso (clave i18n, F3) para la pantalla de Entradas / Salidas cuando
# el lazo apaga una salida ya encendida
AVISOS_CORTE = {
    CAMARA_PRESURIZADA: "io.ui.aviso_salida_cortada_presion",
    PUERTA_ABIERTA: "io.ui.aviso_vapor_cortado_puerta",
}

# Tanda 27 (A4, revisión; DECISIÓN SIN CONFIRMAR): con las salidas de puerta
# como interruptor, el seguro de atrapamiento (D-ES-16) ya no se reevalúa con
# la renovación de la UI. El lazo apaga cerrar_puerta_N en el mismo tick si la
# puerta tiene la señal de atrapamiento activa (NC: 0 = atrapada; sin dato
# también, falla cerrada) o si la trama DI no está vigente. Solo apaga: la
# inversión a abrir NO se enciende sola (la sigue dando la ruta al pedir cerrar).
CIERRE_ATRAPAMIENTO = "salida_prueba_cierre_atrapamiento"
CIERRE_SIN_DATOS = "salida_prueba_cierre_sin_datos"
MOTIVOS.update({
    CIERRE_ATRAPAMIENTO: "Cierre de puerta apagado: se detectó atrapamiento",
    CIERRE_SIN_DATOS: "Cierre de puerta apagado: sin lectura vigente de las entradas de la puerta",
})
AVISOS_CORTE.update({
    CIERRE_ATRAPAMIENTO: "io.ui.aviso_cierre_cortado_atrapamiento",
    CIERRE_SIN_DATOS: "io.ui.aviso_cierre_cortado_sin_datos",
})


def _uno(valor) -> bool:
    return valor is True or (type(valor) is int and valor == 1)


def cierres_a_cortar(puertas, sensores_di, di_vigentes: bool) -> dict[int, str]:
    """{canal DO de cerrar_puerta_N: código} que el lazo debe apagar ahora en
    modo prueba. Por puerta con door.do["cerrar"] entero: sin trama DI vigente
    → CIERRE_SIN_DATOS; con di["atrapamiento"] declarado y su entrada distinta
    de 1 (0 = atrapada, sin lectura = falla cerrada) → CIERRE_ATRAPAMIENTO.
    Pura: no toca salidas."""
    resultado = {}
    for door in (puertas or []):
        do, di = getattr(door, "do", None), getattr(door, "di", None)
        if not isinstance(do, dict):
            continue
        canal = do.get("cerrar")
        if not isinstance(canal, int) or isinstance(canal, bool):
            continue
        if di_vigentes is not True:
            resultado[canal] = CIERRE_SIN_DATOS
        elif isinstance(di, dict) and "atrapamiento" in di:
            valor = sensores_di.get(di["atrapamiento"]) if isinstance(sensores_di, dict) else None
            if not _uno(valor):
                resultado[canal] = CIERRE_ATRAPAMIENTO
    return resultado


def bloqueadas(estado_seguro_activo: bool, recuperacion_pendiente: bool,
               camara_segura: bool, presion_vigente: bool = False,
               presion_segura: bool | None = None,
               puertas_cerradas: bool | None = None) -> dict[str, str]:
    """{clave de salida: código de rechazo} de las salidas que el modo prueba
    no puede encender ahora. Falla cerrada: cualquier valor distinto de True
    cuenta como no seguro / sin dato.

    - `camara_segura`: camara_segura.evaluar completo (presión y temperatura).
    - `presion_vigente`: hay lectura vigente de presión de cámara (ESG-02: solo
      así se retiran los bloqueos propios del estado seguro). Por omisión
      False: se mantienen todos los de antes.
    - `presion_segura`: la presión (vigente) está en atm ± rango (ESG-02,
      protecciones 1 y 2). None = no evaluada aparte: rige `camara_segura`,
      que ya incluye la presión.
    - `puertas_cerradas`: todas las puertas instaladas confirmadas cerradas
      (ESG-02, protección 3). None = sin dato: vapor de cámara bloqueado."""
    protocolo = estado_seguro_activo is not False or recuperacion_pendiente is not False
    # ESG-02: sin lectura vigente de presión, los bloqueos del estado seguro siguen
    bloqueo_protocolo = protocolo and presion_vigente is not True
    resultado = {}
    if presion_segura is not None and presion_segura is not True:
        codigo_puerta = CAMARA_PRESURIZADA
    elif camara_segura is not True:
        codigo_puerta = CAMARA_NO_SEGURA
    elif bloqueo_protocolo:
        codigo_puerta = ESTADO_SEGURO
    else:
        codigo_puerta = None
    if codigo_puerta is not None:
        resultado.update({k: codigo_puerta for k in SALIDAS_PUERTA})
    if bloqueo_protocolo:
        resultado.update({k: ESTADO_SEGURO for k in SALIDAS_VAPOR})
    if puertas_cerradas is not True and SALIDA_VAPOR_CAMARA not in resultado:
        resultado[SALIDA_VAPOR_CAMARA] = PUERTA_ABIERTA
    return resultado


def todas() -> dict[str, str]:
    """Falla cerrada (error al evaluar): todas bloqueadas."""
    return bloqueadas(True, True, False)


# Modo fábrica (3-dic, decisiones de Cristian Cubides; HAZ-FAB-08): en el
# armado faltan sensores y la cámara nunca resulta segura, así que el modo
# prueba no podía mover las puertas. Solo con el equipo en FÁBRICA
# (modo_fabrica() is True):
# - abrir_puerta_N y desbloqueo_puerta_N se permiten cuando la cámara no es
#   segura SOLO por falta de lectura (sensor sin lectura o trama AI vencida);
#   una lectura que mide sobrepresión, vacío o temperatura alta, la falta de
#   configuración o el secado tras fallo siguen bloqueando;
# - cerrar_puerta_N solo se corta con atrapamiento leído (DI vigentes y la
#   entrada en 0); sin lectura no se corta, y el cierre no se invierte;
# - enclavamiento propio: con una salida de puerta encendida no se encienden
#   vapor_camara ni aire_comprimido_camara, y al revés (el lazo apaga las dos).
# Lo demás sigue igual (vapor de cámara con puerta abierta, estado seguro sobre
# el vapor, aire atmosférico, paro, datos vigentes).
CODIGOS_SIN_LECTURA = frozenset({"sin_presion_camara", "sin_temp_camara", "sin_datos_vigentes"})
SALIDAS_PRESURIZAN = ("vapor_camara", "aire_comprimido_camara")
PUERTA_EN_APERTURA = "salida_prueba_puerta_en_apertura"
VAPOR_ENCENDIDO = "salida_prueba_vapor_encendido"
MOTIVOS.update({
    PUERTA_EN_APERTURA: ("No se puede encender: hay una puerta abriéndose o desbloqueada "
                         "(modo fábrica)"),
    VAPOR_ENCENDIDO: ("No se puede abrir ni desbloquear la puerta: el vapor o el aire "
                      "comprimido de cámara están encendidos (modo fábrica)"),
})
AVISOS_CORTE.update({
    PUERTA_EN_APERTURA: "io.ui.aviso_cortado_puerta_y_vapor",
    VAPOR_ENCENDIDO: "io.ui.aviso_cortado_puerta_y_vapor",
})


def solo_sin_lectura(codigos) -> bool:
    """True si la cámara no es segura solo por falta de lectura (lista no
    vacía y todos sus códigos en CODIGOS_SIN_LECTURA). Falla cerrada."""
    try:
        lista = list(codigos)
    except Exception:
        return False
    return bool(lista) and all(c in CODIGOS_SIN_LECTURA for c in lista)


def ajustar_fabrica(bloqueos: dict[str, str], codigos_camara, salidas_do) -> dict[str, str]:
    """Bloqueos del modo prueba en FÁBRICA a partir de los de siempre. Pura.
    `codigos_camara`: códigos de camara_segura.motivos; `salidas_do`: salidas
    reportadas por el módulo E/S (clave → 0/1)."""
    resultado = dict(bloqueos)
    if solo_sin_lectura(codigos_camara):
        for k in SALIDAS_PUERTA:
            resultado.pop(k, None)
    do = salidas_do if isinstance(salidas_do, dict) else {}
    if any(_uno(do.get(k)) for k in SALIDAS_PUERTA):
        for k in SALIDAS_PRESURIZAN:
            resultado.setdefault(k, PUERTA_EN_APERTURA)
    if any(_uno(do.get(k)) for k in SALIDAS_PRESURIZAN):
        for k in SALIDAS_PUERTA:
            resultado.setdefault(k, VAPOR_ENCENDIDO)
    return resultado


def cierres_a_cortar_fabrica(puertas, sensores_di, di_vigentes: bool) -> dict[int, str]:
    """Como cierres_a_cortar, pero solo con atrapamiento leído: DI vigentes y
    la entrada declarada en 0. Sin lectura no corta (modo fábrica). Pura."""
    if di_vigentes is not True:
        return {}
    resultado = {}
    for canal, codigo in cierres_a_cortar(puertas, sensores_di, True).items():
        if codigo != CIERRE_ATRAPAMIENTO:
            continue
        for door in (puertas or []):
            do, di = getattr(door, "do", None), getattr(door, "di", None)
            if (isinstance(do, dict) and do.get("cerrar") == canal and isinstance(di, dict)
                    and isinstance(sensores_di, dict)):
                valor = sensores_di.get(di.get("atrapamiento"))
                if type(valor) is int and not isinstance(valor, bool) and valor == 0:
                    resultado[canal] = codigo
    return resultado
