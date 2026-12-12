from autoclave.core.runtime.asignacion_io import canal_do, tiene_puerto_do
from autoclave.hal.measures.units import Units
from autoclave.utils.paths import calibration_path
from autoclave.devices.puertas.door_type import DoorType

def _canales_do_puerta(n: int) -> dict:
    """Canales físicos de las salidas de la puerta `n` según la asignación de
    E/S en memoria (R8, D8-5.12). Con la de fábrica: puerta 1 = 20/22/9/11,
    puerta 2 = 21/23/10/12, como antes."""
    nombres = {"abrir": f"abrir_puerta_{n}", "cerrar": f"cerrar_puerta_{n}",
               "desbloquear": f"desbloqueo_puerta_{n}", "bloquear": f"bloqueo_puerta_{n}"}
    # SPU-01: una salida sin puerto da None; _build_door_cfg rechaza la que
    # el tipo de puerta necesita
    return {k: (canal_do(v) if tiene_puerto_do(v) else None) for k, v in nombres.items()}


def _build_door_cfg(n: int, door_type: DoorType) -> dict:
    do_ch = _canales_do_puerta(n)
    cfg = {
        "name": f"Puerta {n}",
        "type": door_type,
        "di": {
            "abierta": f"puerta_{n}_abierta",
            "cerrada": f"puerta_{n}_cerrada",
        },
    }

    has_motor  = door_type in (DoorType.MOTORIZED, DoorType.MOTORIZED_LOCKING, DoorType.ADVANCED)
    has_lock   = door_type in (DoorType.LOCKING, DoorType.MOTORIZED_LOCKING, DoorType.ADVANCED)
    has_sensor = door_type == DoorType.ADVANCED
    has_mech_lock_sensor = door_type in (DoorType.MOTORIZED, DoorType.MOTORIZED_LOCKING)

    if has_motor or has_lock:
        do = {}
        if has_motor:
            do["abrir"]  = do_ch["abrir"]
            do["cerrar"] = do_ch["cerrar"]
        if has_lock:
            do["desbloquear"] = do_ch["desbloquear"]
            do["bloquear"]    = do_ch["bloquear"]
        faltan = sorted(k for k, c in do.items() if c is None)
        if faltan:
            # SPU-01, falla cerrada: el perfil usa estas salidas y la
            # validación de la asignación ya lo impide; si llegara aquí, no
            # se construye una puerta con órdenes perdidas
            raise ValueError(f"Puerta {n}: salidas sin puerto asignado: {', '.join(faltan)}")
        cfg["do"] = do

    if has_sensor:
        cfg["di"]["atrapamiento"] = f"atrapamiento_puerta_{n}"
        cfg["ai"] = {"presion_empaque": f"pres_empaque_{n}"}

    if has_mech_lock_sensor:
        cfg["di"]["bloqueo"] = f"bloqueo_puerta_{n}"

    return cfg


def build_modbus(units, al_conectar=None):
    """Enlace Modbus TCP con los módulos M31-U (tanda 19), ya iniciado.
    `al_conectar(modulo_es)` se registra antes de start() para no perder la
    primera conexión verificada (audit_log y emparejamiento, FW-D7)."""
    try:
        from autoclave.protocols.modbus_link import ModbusLink
    except ImportError as e:
        raise RuntimeError(
            "enlace de E/S: el enlace Modbus no está disponible en esta "
            f"compilación (autoclave.protocols.modbus_link: {e})") from e
    enlace = ModbusLink(on_update=lambda data: units.update_from_serial(data),
                        config=_config_enlace())
    enlace.al_conectar = al_conectar
    enlace.start()
    return enlace


def _config_enlace():
    """CMP-03 (composición de módulos): la conexión verificada compara contra
    la composición persistida del equipo (data/composicion_modulos.json, ya
    cargada por el backend), no contra `composicion_esperada` de
    modbus_link.json, que viaja con el paquete y se ignora (aviso si
    difiere)."""
    import dataclasses
    from autoclave.core.runtime import composicion_modulos as cm
    # el mismo punto de carga que usa ModbusLink cuando no recibe config
    # (modbus_link.cargar_config), para no cambiar de dónde sale la
    # configuración del enlace (IP, puerto, tiempos)
    from autoclave.protocols import modbus_link
    from autoclave.utils.logging import logger
    config = modbus_link.cargar_config()
    esperada = cm.para_enlace(cm.vigente())
    if not cm.iguales({"principal": config.composicion_esperada["principal"],
                       "esclavos": config.composicion_esperada["expansiones"]},
                      {"principal": esperada["principal"], "esclavos": esperada["expansiones"]}):
        logger.warning("modbus_link.json trae una composicion_esperada distinta de la del equipo "
                       "(data/composicion_modulos.json); rige la del equipo")
    return dataclasses.replace(config, composicion_esperada=esperada)


def build_enlace(units, al_conectar=None):
    """Construye e inicia el enlace de E/S: ModbusLink (MOD-01; enlace único
    desde la tanda 20, T20-03, sin selección por
    archivo). Cumple protocols.enlace.EnlaceES."""
    return build_modbus(units, al_conectar=al_conectar)


def build_doors_cfg(profile, bloqueado: bool = False) -> list[dict]:
    """`bloqueado` (arranque con CONFIGURACION_INVALIDA, 12-dic): una puerta
    cuyas salidas no tienen puerto (p. ej. composición menor que la base con
    la asignación de fábrica) se construye sin actuador (SIMPLE) en lugar de
    impedir el arranque; en ese estado no hay control ni órdenes."""
    cfgs = []
    for n in range(1, profile.door_count + 1):
        try:
            cfgs.append(_build_door_cfg(n, profile.door_type))
        except ValueError:
            if not bloqueado:
                raise
            cfgs.append(_build_door_cfg(n, DoorType.SIMPLE))
    return cfgs


def build_hardware(profile):
    units = Units(calibration_path())
    enlace = build_enlace(units)
    return units, enlace, build_doors_cfg(profile)
