# ui_qml/bridge/puente_instalacion.py
#
# Puente real del asistente de instalación QML (Pantallas/Instalacion.qml;
# contrato en planeacion_menu_instalacion_ui.md §5; tanda 2026-10-14 T9,
# ARR-02 / MIG-07). Único asistente de instalación (el anterior se retiró en R1
# de la tanda 2):
#
#   clases                         capacidades por clase (get_capabilities);
#                                  solo piso y piso_lab (M1, AM-3)
#   validarCodigo(serie, codigo, modo, serieOriginal, modeloOriginal) -> "" o clave i18n
#                                  código de instalación v1/v2 (activacion_v2.py); modo
#                                  "fabricacion" | "automatizacion" (automatización: solo v2
#                                  INSA/REIA atado a la serie y el modelo originales)
#   calcularModelo(clase, litros, carga, puertas) -> nombre o "" (vista previa)
#   validarContrasenas(admin, conf_admin, ingeniero, conf_ingeniero) -> {campo: error_ui}
#   instalar(perfil) -> {ok, error}   (perfil.contrasenas: las 4 de arriba)
#
# instalar() vuelve a validar todo lo que la pantalla ya validó (la UI no es
# la barrera): código del día, clase, puertas y enfriamiento dentro de la
# capacidad de la clase, tipo de puerta, fuente de vapor y la sonda de cámara
# obligatoria. Nunca sobrescribe un perfil válido. Un perfil existente pero
# inválido no se borra: se aparta como installation_profile.json.invalido-<fecha>.
# Sin diálogo de clave de fabricante (decisión 1.7).
#
# LIC-02 (licencia L0): paso obligatorio de contraseñas de Admin e Ingeniero,
# también en reinstalación. Reglas de contraseña nueva del backend
# (validacion_usuario), distintas de las semilla y entre sí. instalar() las
# guarda en la base (hash, debe_cambiar_clave=0, auditoría) ANTES de escribir
# el perfil: si el guardado falla, el asistente no termina. El asistente
# corre sin backend (exe_unico), así que escribe la base directamente.
#
# M1 (tanda 7, planeacion_asistente_modelo.md): el puente recibe
# capacidad_litros y tipo_carga y calcula model_id él mismo con
# installation/modelo.py; ignora cualquier model_id que mande la pantalla
# (AM-6: no hay texto libre). Una clase de mesa se rechaza con un error i18n.

import logging
import os
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

from autoclave.devices.puertas.door_type import DoorType
from autoclave.installation import storage
from autoclave.installation.activacion_v2 import (Modo, OriginalInvalido, ResultadoCodigo,
                                                  normalizar_modelo_original,
                                                  normalizar_serie_original, sellar_identidad,
                                                  verificar_codigo_instalacion)
from autoclave.installation.bootstrap import get_installation_profile
from autoclave.installation.clock_guard import ClockTamperedError
from autoclave import i18n
from autoclave.installation.equipment import EquipmentClass, get_capabilities
from autoclave.installation.modelo import (CAPACIDAD_MAX, CAPACIDAD_MIN, TIPOS_CARGA,
                                           calcular_modelo, clase_instalable)
from autoclave.installation.profile import (SUPPLY_INPUT_KEYS, InstallationProfile, Role,
                                            normalizar_supply_inputs,
                                            normalizar_temperature_probes)
from autoclave.backend.contrasenas import hash_password
from autoclave.services.domain.logging.db_manager import es_clave_semilla
from autoclave.auth.validacion_usuario import (codigo_clave, codigo_confirmacion,
                                                            error_ui)

logger = logging.getLogger(__name__)

FUENTES_VAPOR = ("generator", "boiler", "mixed")
SONDA_OBLIGATORIA = "temp_camara"

# LIC-02: campos del paso de contraseñas (mismos nombres en la pantalla)
CAMPOS_CONTRASENAS = ("clave_admin", "confirmacion_admin",
                      "clave_ingeniero", "confirmacion_ingeniero")
COD_SEMILLA = "semilla"      # es la contraseña de fábrica de alguna de las dos cuentas
COD_IGUALES = "iguales"      # la de Ingeniero es igual a la de Admin


def clases_disponibles() -> list[dict]:
    """Capacidades por clase, con los nombres del contrato de la pantalla."""
    salida = []
    for ec in EquipmentClass:
        if not clase_instalable(ec):        # AM-3: los equipos de mesa no se instalan
            continue
        cap = get_capabilities(ec)
        salida.append({
            "valor": ec.value,
            "vacio": cap.has_vacuum,
            "chaqueta": cap.has_full_jacket,
            "liquidos": cap.has_liquids,
            "puertasMax": cap.door_count_max,
            "enfriamientoMax": cap.cooling_level_max,
        })
    return salida


def requiere_instalacion() -> bool:
    """True si falta el perfil o es inválido (ARR-02). Un reloj alterado no
    abre el asistente: lo informa el arranque (ARR_RELOJ, bloqueante)."""
    try:
        return get_installation_profile() is None
    except ClockTamperedError:
        return False
    except Exception:
        # SAF-06 de T9: JSON con raíz que no es objeto, permisos, etc.: perfil inválido
        logger.exception("Perfil de instalación ilegible: se abre el asistente")
        return True


MOTIVO_SIN_PERFIL = "sin_perfil"
MOTIVO_PERFIL_INVALIDO = "invalido"


def motivo_instalacion() -> str:
    """ARR-06 (tanda 18): por qué se abre el asistente, para el mensaje de la
    intro y el log; solo tiene sentido si requiere_instalacion() es True y no
    cambia su resultado. Sin archivo de perfil → "sin_perfil"; con archivo
    (inválido, ilegible o con otro problema) → "invalido"."""
    try:
        return MOTIVO_PERFIL_INVALIDO if storage.exists() else MOTIVO_SIN_PERFIL
    except Exception:
        return MOTIVO_PERFIL_INVALIDO


def _entero(datos: dict, clave: str) -> int:
    valor = datos.get(clave)
    if isinstance(valor, bool):
        raise ValueError(clave)
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    if not isinstance(valor, int):
        raise ValueError(clave)
    return valor


_MOTIVO_A_CLAVE = {
    "serie_original": "instalacion.error_serie_original",
    "modelo_original": "instalacion.error_modelo_original",
    "v1_en_automatizacion": "instalacion.error_codigo_v1_automatizacion",
    "serial_formato": "instalacion.error_serial_v2",
}


def clave_error_codigo(resultado: ResultadoCodigo, modo: Modo) -> str:
    """Clave i18n del rechazo de un código. `sin_transporte` no revela la causa
    (queda en el log del verificador); en automatización cualquier otro rechazo
    da el mensaje genérico que no dice qué dato falló."""
    motivo = resultado.motivo
    if motivo == "sin_transporte":
        logger.error("Código v2 rechazado: la compilación no tiene el transporte de activación v2")
        return "instalacion.error_codigo"
    if motivo in _MOTIVO_A_CLAVE:
        return _MOTIVO_A_CLAVE[motivo]
    if modo is Modo.AUTOMATIZACION:
        return "instalacion.error_codigo_automatizacion"
    return "instalacion.error_codigo"


def _modo(valor) -> Modo:
    """Cualquier cosa que no sea exactamente "automatizacion" es fabricación."""
    return Modo.AUTOMATIZACION if valor in (Modo.AUTOMATIZACION, Modo.AUTOMATIZACION.value) else Modo.FABRICACION


def ahora_local() -> datetime:
    """Único origen de la hora de la instalación (local, sin zona): lo usan el
    perfil y la validación en vivo del código, para que ambos vean el mismo día."""
    return datetime.now()


def es_primera_instalacion(resultado: ResultadoCodigo | None) -> bool:
    """Modo fábrica (DF-02, condición 1): el código validado es de primera
    instalación: v2 de tipo INS (también INSA, que el verificador devuelve
    como INS con originales). Corrección SAF-04 de la revisión de seguridad:
    un código v1 ya NO cuenta (no distingue instalación de reinstalación). Un
    REI/REIA nunca; sin resultado o con uno no válido, False (falla segura:
    el equipo queda en ENTREGADO)."""
    if not isinstance(resultado, ResultadoCodigo) or resultado.ok is not True:
        return False
    return resultado.formato == "v2" and resultado.tipo == "INS"


def hay_evidencia_entregado(carpeta) -> bool:
    """SAF-04: evidencia de ENTREGADO fuera de la base. Un cierre de
    fabricación deja en la carpeta de datos los dos archivos de la base de
    fábrica del equipo (fe.NOMBRE_PARAMETROS y fe.NOMBRE_CALIBRACION; ver
    fabrica_equipo.ruta_parametros()/ruta_calibracion()). Si alguno existe,
    el equipo ya se entregó y el asistente no entra en FÁBRICA aunque la base
    esté vacía (base perdida en campo). Ante un error, True (falla segura)."""
    from autoclave.core.runtime import fabrica_equipo as fe
    try:
        carpeta = Path(carpeta)
        return any((carpeta / n).exists() for n in (fe.NOMBRE_PARAMETROS, fe.NOMBRE_CALIBRACION))
    except Exception:
        logger.exception("Modo fábrica: no se pudo buscar la evidencia de ENTREGADO; se toma "
                         "como entregado")
        return True


def construir_perfil(datos: dict, codigo: str, ahora: datetime | None = None,
                     verificar_codigo=verificar_codigo_instalacion,
                     sellar=sellar_identidad) -> InstallationProfile:
    """Valida los datos de la pantalla y arma el perfil (bloqueado). Lanza
    ValueError con el motivo en español. Ver `construir_perfil_y_codigo`."""
    return construir_perfil_y_codigo(datos, codigo, ahora, verificar_codigo, sellar)[0]


def construir_perfil_y_codigo(datos: dict, codigo: str, ahora: datetime | None = None,
                              verificar_codigo=verificar_codigo_instalacion,
                              sellar=sellar_identidad) -> tuple[InstallationProfile, ResultadoCodigo]:
    """Valida los datos de la pantalla y arma el perfil (bloqueado). Lanza
    ValueError con el motivo en español. Devuelve además el `ResultadoCodigo`
    del código validado (modo fábrica, DF-02: decide si es primera instalación).

    Automatización: el código (INSA/REIA) se verifica atado a la serie y el
    modelo originales; el perfil lleva los originales normalizados y el sello
    de identidad. En fabricación los originales que mande la pantalla se
    ignoran. `machine_id` y `serial_number` usan siempre la serie Especifika
    (SNAANNNN)."""
    serie = str(datos.get("serial_number") or "").strip().upper()
    if not serie:
        raise ValueError("Número de serie vacío")
    modo = _modo(datos.get("tipo_instalacion"))
    # Hora local sin zona (TMG-01 de T9): clock_guard compara date.today()
    # (local) con created_at.date(); en UTC, instalar después de las 19:00 en
    # Colombia daba ARR_RELOJ hasta la medianoche. Se calcula una sola vez.
    ahora = ahora or ahora_local()
    if modo is Modo.AUTOMATIZACION:
        resultado = verificar_codigo(serie, str(codigo or ""), modo,
                                     datos.get("serial_original"), datos.get("modelo_original"),
                                     hoy=ahora.date())
    else:
        resultado = verificar_codigo(serie, str(codigo or ""), modo, hoy=ahora.date())
    if not resultado.ok:
        raise ValueError(i18n.t(clave_error_codigo(resultado, modo)))
    originales = None
    if modo is Modo.AUTOMATIZACION:
        # lo que el verificador firmó; si no los devuelve (doble de prueba), se normalizan aquí
        originales = resultado.originales
        if originales is None:
            try:
                originales = (normalizar_serie_original(datos.get("serial_original")),
                              normalizar_modelo_original(datos.get("modelo_original")))
            except OriginalInvalido as e:
                raise ValueError(i18n.t(_MOTIVO_A_CLAVE[f"{e.campo}_original"])) from None
    try:
        clase = EquipmentClass(datos.get("equipment_class"))
    except ValueError:
        raise ValueError("Tipo de equipo inválido") from None
    if not clase_instalable(clase):
        raise ValueError(i18n.t("instalacion.error_clase_fuera_alcance"))
    cap = get_capabilities(clase)
    try:
        puertas = _entero(datos, "door_count")
        puerta_pc = _entero(datos, "door_id")
        enfriamiento = _entero(datos, "cooling_level")
    except ValueError as e:
        raise ValueError(f"Valor inválido: {e}") from None
    if not 1 <= puertas <= cap.door_count_max:
        raise ValueError(f"Número de puertas fuera de la capacidad del equipo (1 a {cap.door_count_max})")
    if puertas == 1:
        puerta_pc = 1
    if not 1 <= puerta_pc <= puertas:
        raise ValueError("Puerta de este PC inválida")
    try:
        capacidad = _entero(datos, "capacidad_litros")
    except ValueError:
        raise ValueError(i18n.t("instalacion.error_capacidad")) from None
    if not CAPACIDAD_MIN <= capacidad <= CAPACIDAD_MAX:
        raise ValueError(i18n.t("instalacion.error_capacidad"))
    carga = datos.get("tipo_carga")
    if not isinstance(carga, str) or carga not in TIPOS_CARGA:
        raise ValueError(i18n.t("instalacion.error_tipo_carga"))
    # El nombre lo calcula el software (AM-6): el model_id de la pantalla se ignora
    modelo = calcular_modelo(clase, capacidad, carga, puertas)
    if not 0 <= enfriamiento <= cap.cooling_level_max:
        raise ValueError(f"Nivel de enfriamiento fuera de la capacidad del equipo (0 a {cap.cooling_level_max})")
    try:
        tipo_puerta = DoorType(datos.get("door_type"))
    except ValueError:
        raise ValueError("Tipo de puerta inválido") from None
    vapor = datos.get("vapor_source")
    if vapor not in FUENTES_VAPOR:
        raise ValueError("Fuente de vapor inválida")
    suministros = datos.get("supply_inputs") or {}
    sondas = datos.get("temperature_probes") or {}
    if not isinstance(suministros, dict) or not isinstance(sondas, dict):
        raise ValueError("Suministros o sondas inválidos")
    suministros = {k: suministros.get(k, True) is not False for k in SUPPLY_INPUT_KEYS}
    sondas = normalizar_temperature_probes({k: v is not False for k, v in sondas.items()})
    sondas[SONDA_OBLIGATORIA] = True      # la sonda de cámara no se puede desactivar
    extra = {}
    if originales is not None:
        extra = {"tipo_instalacion": Modo.AUTOMATIZACION.value,
                 "serial_original": originales[0], "modelo_original": originales[1],
                 "sello_identidad": sellar(Modo.AUTOMATIZACION.value, serie, *originales)}
    perfil = InstallationProfile(
        machine_id=f"ACV-{ahora.strftime('%Y')}-{serie}",
        model_id=modelo,
        serial_number=serie,
        equipment_class=clase,
        door_count=puertas,
        door_type=tipo_puerta,
        cooling_level=enfriamiento,
        door_id=puerta_pc,
        role=Role.OPERATOR_FRONT,
        created_at=ahora,
        locked=True,
        supply_inputs=normalizar_supply_inputs(suministros),
        temperature_probes=sondas,
        vapor_source=vapor,
        capacidad_litros=capacidad,
        tipo_carga=carga,
        **extra,
    )
    return perfil, resultado


def errores_contrasenas(claves: dict, es_semilla=es_clave_semilla) -> dict[str, str]:
    """LIC-02: {campo: código} del paso de contraseñas; vacío si es válido.
    Reglas de contraseña nueva del backend (obligatoria, longitud,
    confirmación), más: ninguna es la contraseña semilla de alguna de las dos
    cuentas, y la de Ingeniero es distinta de la de Admin."""
    claves = {c: str((claves or {}).get(c) or "") for c in CAMPOS_CONTRASENAS}
    admin, ingeniero = claves["clave_admin"], claves["clave_ingeniero"]
    errores = {}
    for campo, clave in (("clave_admin", admin), ("clave_ingeniero", ingeniero)):
        codigo = codigo_clave(clave)
        if codigo is None and campo == "clave_ingeniero" and clave == admin:
            codigo = COD_IGUALES
        if codigo is None and es_semilla(clave):
            codigo = COD_SEMILLA
        if codigo:
            errores[campo] = codigo
    for campo, clave in (("confirmacion_admin", admin), ("confirmacion_ingeniero", ingeniero)):
        codigo = codigo_confirmacion(claves[campo], clave)
        if codigo:
            errores[campo] = codigo
    return errores


def _abrir_bd():
    from autoclave.services.domain.logging.db_manager import DbManager
    return DbManager()


def fijar_contrasenas(claves: dict, abrir_bd=_abrir_bd) -> list[str]:
    """LIC-02: guarda el hash de las dos contraseñas (ya validadas), baja
    debe_cambiar_clave y audita, en una sola transacción. Lanza si falla."""
    hashes = {"admin": hash_password(claves["clave_admin"]),
              "ingeniero": hash_password(claves["clave_ingeniero"])}
    db = abrir_bd()
    try:
        return db.fijar_claves_instalacion(hashes)
    finally:
        db.close()


def zona_horaria_windows() -> str:
    """Id de la zona horaria de Windows (el que muestra `tzutil /g`), leído
    del registro sin modificarlo; "" si no se puede leer."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Control\TimeZoneInformation") as clave:
            valor, _ = winreg.QueryValueEx(clave, "TimeZoneKeyName")
        return str(valor).strip("\x00 ")
    except (ImportError, OSError):
        return ""


def registrar_equipo_instalado(perfil: InstallationProfile, abrir_bd=_abrir_bd,
                               zona=zona_horaria_windows,
                               primera_instalacion: bool = False, *,
                               detalle_io: dict | None = None) -> str:
    """BIT-02 (tanda 17): la única fila de la instalación en audit_log, al
    terminarla, con serie, modelo, versión y zona horaria de Windows. Un error
    no deshace la instalación (el perfil ya está escrito): queda en el log.

    Modo fábrica (DF-02): con `primera_instalacion` (código INS; SAF-04: un v1
    ya no), una base sin uso y sin evidencia de un cierre anterior en la
    carpeta de datos (SAF-04), la misma transacción deja el equipo en FÁBRICA
    (`DbManager.entrar_modo_fabrica_e_instalar`). Devuelve el estado
    resultante; ante un error, "ENTREGADO" (sin fila)."""
    from autoclave._version import version_completa
    # solo en automatización: la fila de fabricación queda como antes
    extra = ({"tipo_instalacion": perfil.tipo_instalacion,
              "serie_original": perfil.serial_original,
              "modelo_original": perfil.modelo_original}
             if perfil.tipo_instalacion == Modo.AUTOMATIZACION.value else {})
    try:
        db = abrir_bd()
        try:
            primera = primera_instalacion is True
            if primera:
                # SAF-04: la carpeta de datos es la de la base (en el equipo,
                # la misma que fabrica_equipo.carpeta_datos())
                ruta_db = getattr(db, "_path", None)
                carpeta = (Path(ruta_db) if isinstance(ruta_db, (str, os.PathLike))
                           else _ruta_base_por_defecto()).parent
                if hay_evidencia_entregado(carpeta):
                    logger.warning("Modo fábrica: hay base de fábrica del equipo en %s (cierre "
                                   "anterior): no se entra en FÁBRICA", carpeta)
                    primera = False
            estado = db.entrar_modo_fabrica_e_instalar(
                primera_instalacion=primera, usuario="sistema",
                entidad=perfil.serial_number,
                detalle={"serie": perfil.serial_number, "modelo": perfil.model_id,
                         "version": version_completa(), "zona_horaria": zona(),
                         **extra, **(detalle_io or {})})
        finally:
            db.close()
    except Exception:
        logger.exception("No se pudo registrar equipo_instalado en la bitácora")
        return "ENTREGADO"
    logger.info("Estado del equipo al terminar la instalación: %s", estado)
    return estado


# ── E/S de la instalación (composición de módulos, CMP-09/10/11/14) ─────────

def carpeta_datos() -> Path:
    """Carpeta de datos de la asignación de E/S: app_root()/data, junto al
    perfil (storage.INSTALLATION_FILE = app_root()/installation_profile.json),
    la misma que usa el backend (asignacion_io.ruta_por_defecto)."""
    return storage.INSTALLATION_FILE.parent / "data"


def es_reinstalacion(resultado: ResultadoCodigo | None) -> bool:
    """D6 con SAF-01 de la revisión: solo un código v2 de primera instalación
    (INS/INSA) puede compactar; REI/REIA, v1 (no distingue instalación de
    reinstalación) o sin resultado cuentan como reinstalación (falla segura,
    como es_primera_instalacion)."""
    return not es_primera_instalacion(resultado)


def uso_previo(carpeta: Path, abrir_bd=None) -> bool:
    """SAF-01: el equipo ya estuvo instalado: hay un perfil (aunque sea
    inválido) o una copia apartada, evidencia de un cierre de fábrica, o la
    base tiene ciclos o `equipo_instalado`. Ante un error, True."""
    try:
        perfil = storage.INSTALLATION_FILE
        if perfil.exists() or any(perfil.parent.glob(perfil.name + ".*")):
            return True
        if hay_evidencia_entregado(carpeta):
            return True
        if abrir_bd is not None:
            db = abrir_bd()
            try:
                usada = getattr(db, "base_usada", None)
                return usada() is not False if callable(usada) else True
            finally:
                db.close()
        return False
    except Exception:
        logger.exception("Instalación: no se pudo comprobar el uso previo del equipo")
        return True


def planear_io(perfil: InstallationProfile, resultado: ResultadoCodigo | None,
               carpeta: Path | None = None, abrir_bd=None):
    from autoclave.core.runtime import instalacion_io
    from autoclave.core.runtime.io_names import leer_io_enabled
    carpeta = carpeta or carpeta_datos()
    return instalacion_io.planear(leer_io_enabled(profile=perfil), carpeta,
                                  es_reinstalacion(resultado),
                                  uso_previo=lambda: uso_previo(carpeta, abrir_bd))


def texto_faltantes(faltantes: dict) -> str:
    """CMP-09: «El equipo necesita 24 DO y los módulos dan 16. Agregue un
    módulo de 16 relés.» por cada grupo que no alcanza."""
    partes = []
    for g, (necesidad, capacidad) in faltantes.items():
        partes.append(i18n.t("instalacion.error_capacidad_modulos",
                             tipo=i18n.t(f"instalacion.io_grupo_{g}"),
                             necesidad=necesidad, capacidad=capacidad,
                             modulo=i18n.t(f"instalacion.io_modulo_{g}")))
    return " ".join(partes)


def _nombre_funcion(fila: dict) -> str:
    clave = fila.get("clave_i18n") or ""
    return i18n.t(clave) if clave and i18n.existe(clave) else fila.get("funcion", "")


def texto_listado(plan, perfil: InstallationProfile, ahora: datetime | None = None) -> str:
    from autoclave.core.runtime import compactacion_io as cio
    from autoclave.core.runtime import composicion_modulos as cm
    encabezado = "\r\n".join([
        i18n.t("instalacion.cableado_titulo"),
        f"{perfil.serial_number} · {perfil.model_id} · "
        f"{(ahora or ahora_local()).strftime('%Y-%m-%d %H:%M')}",
        i18n.t("instalacion.cableado_composicion", composicion=cm.texto(plan.composicion))])
    return cio.texto_listado(plan.listado, nombre=_nombre_funcion, encabezado=encabezado)


def plan_ui(plan) -> dict:
    """Plan para la pantalla del paso Cableado."""
    if plan.faltantes:
        error = texto_faltantes(plan.faltantes)
    elif plan.error:
        error = i18n.t("instalacion.error_plan_io", codigo=plan.error)
    else:
        error = ""
    from autoclave.core.runtime import asignacion_io as aio
    tipos = aio.funciones()
    return {"ok": plan.ok, "error": error, "compactada": plan.compactar,
            "pendientes": len(plan.pendientes),
            "salidas": sum(1 for f in plan.pendientes if tipos.get(f) == "DO"),
            "filas": [{"grupo": f["grupo"], "etiqueta": f["etiqueta"], "funcion": f["funcion"],
                       "nombre": _nombre_funcion(f)} for f in plan.listado]}


def _ruta_base_por_defecto() -> Path:
    from autoclave.services.domain.logging.db_manager import DB_DEFAULT
    return Path(DB_DEFAULT)


def _hay_perfil_valido() -> bool:
    if not storage.exists():
        return False
    try:
        return get_installation_profile() is not None
    except ClockTamperedError:
        return True       # el perfil existe y es legible: no se toca


def escribir_perfil(perfil: InstallationProfile, ahora: datetime | None = None) -> None:
    """Escribe el perfil. Nunca sobrescribe uno válido; uno inválido se
    aparta con fecha (no se borra)."""
    if storage.exists():
        if _hay_perfil_valido():
            raise RuntimeError("El equipo ya tiene un perfil de instalación válido")
        sello = (ahora or datetime.now()).strftime("%Y%m%d-%H%M%S")
        destino = storage.INSTALLATION_FILE.with_name(
            f"{storage.INSTALLATION_FILE.name}.invalido-{sello}")
        os.replace(storage.INSTALLATION_FILE, destino)
        logger.warning("Perfil de instalación inválido apartado en %s", destino.name)
    storage.save(perfil)


class PuenteInstalacion(QObject):
    instalado = Signal()

    def __init__(self, parent=None, verificar_codigo=verificar_codigo_instalacion,
                 abrir_bd=_abrir_bd, es_semilla=es_clave_semilla, sellar=sellar_identidad,
                 carpeta=None, unidades_usb=None):
        super().__init__(parent)
        # CMP-10/11: carpeta de datos de la E/S y memorias USB (pruebas)
        self._carpeta_explicita = Path(carpeta) if carpeta is not None else None
        if unidades_usb is None:
            from autoclave.core.runtime.respaldo import unidades_usb
        self._unidades_usb = unidades_usb
        self._verificar_codigo = verificar_codigo
        self._sellar = sellar
        self._abrir_bd = abrir_bd
        self._es_semilla = es_semilla
        self._clases = clases_disponibles()
        self._codigo = ""
        # DF-02: resultado del código con que se instaló (lo fija instalar())
        self._resultado_codigo: ResultadoCodigo | None = None

    @Property("QVariantList", constant=True)
    def clases(self) -> list:
        return self._clases

    @Slot(str, str, str, str, str, result=str)
    def validarCodigo(self, serie: str, codigo: str, modo: str = "fabricacion",
                      serieOriginal: str = "", modeloOriginal: str = "") -> str:
        """"" si el código es válido para la serie (y, en automatización, para
        la serie y el modelo originales); si no, la clave i18n del error.
        instalar() lo revalida todo."""
        serie = serie.strip().upper()
        modo_v = _modo(modo)
        hoy = ahora_local().date()
        if modo_v is Modo.AUTOMATIZACION:
            resultado = self._verificar_codigo(serie, codigo, modo_v, serieOriginal, modeloOriginal,
                                               hoy=hoy)
        else:
            resultado = self._verificar_codigo(serie, codigo, modo_v, hoy=hoy)
        if resultado.ok:
            self._codigo = codigo
            return ""
        self._codigo = ""
        logger.warning("Código de instalación inválido para la serie '%s' (%s): %s",
                       serie, modo_v.value, resultado.motivo)
        return clave_error_codigo(resultado, modo_v)

    @Slot(str, str, result=str)
    def normalizarOriginal(self, campo: str, texto: str) -> str:
        """Forma que guardará el perfil de la serie ("serie") o el modelo
        originales (mayúsculas, espacios normalizados); si es inválido, el
        texto tal cual."""
        try:
            if campo == "serie":
                return normalizar_serie_original(texto)
            return normalizar_modelo_original(texto)
        except OriginalInvalido:
            return texto

    @Slot(str, str, result=str)
    def validarOriginal(self, campo: str, texto: str) -> str:
        """Validación en vivo de la serie ("serie") o el modelo ("modelo")
        originales: "" si es válido, si no la clave i18n del error."""
        try:
            if campo == "serie":
                normalizar_serie_original(texto)
            else:
                normalizar_modelo_original(texto)
        except OriginalInvalido as e:
            return _MOTIVO_A_CLAVE[f"{e.campo}_original"]
        return ""

    @Slot(str, "QVariant", str, int, result=str)
    def calcularModelo(self, clase: str, capacidad, carga: str, puertas: int) -> str:
        """Vista previa del nombre (paso Cámara). "" si falta o sobra un dato:
        la pantalla muestra "—". Misma regla que instalar()."""
        if isinstance(capacidad, float) and capacidad.is_integer():
            capacidad = int(capacidad)
        try:
            return calcular_modelo(clase, capacidad, carga, puertas)
        except ValueError:
            return ""

    @Slot(str, str, str, str, result="QVariantMap")
    def validarContrasenas(self, clave_admin: str, confirmacion_admin: str,
                           clave_ingeniero: str, confirmacion_ingeniero: str) -> dict:
        """LIC-02: {campo: {clave, valores}} (error_ui) para pintar cada campo;
        vacío si todo es válido. Nunca registra las contraseñas."""
        errores = errores_contrasenas(
            {"clave_admin": clave_admin, "confirmacion_admin": confirmacion_admin,
             "clave_ingeniero": clave_ingeniero, "confirmacion_ingeniero": confirmacion_ingeniero},
            es_semilla=self._es_semilla)
        return {campo: error_ui("clave", codigo) for campo, codigo in errores.items()}

    @property
    def _carpeta_datos(self) -> Path:
        return self._carpeta_explicita if self._carpeta_explicita is not None else carpeta_datos()

    def _plan(self, datos: dict):
        datos = dict(datos or {})
        datos.pop("contrasenas", None)
        datos.pop("cableado_confirmado", None)
        perfil, resultado = construir_perfil_y_codigo(
            datos, self._codigo, verificar_codigo=self._verificar_codigo, sellar=self._sellar)
        return perfil, resultado, planear_io(perfil, resultado, self._carpeta_datos, self._abrir_bd)

    @Slot("QVariantMap", result="QVariantMap")
    def planIO(self, datos) -> dict:
        """CMP-09/11: capacidad de los módulos frente al perfil y listado de
        cableado (paso Cableado). {ok, error, compactada, pendientes, filas}."""
        try:
            _perfil, _r, plan = self._plan(datos)
        except Exception as e:
            if not isinstance(e, (ValueError, OSError)):
                logger.exception("Instalación: no se pudo planear la asignación de E/S")
            return {"ok": False, "error": str(e), "compactada": False, "pendientes": 0, "salidas": 0,
                    "filas": []}
        return plan_ui(plan)

    @Slot("QVariantMap", result="QVariantMap")
    def exportarListado(self, datos) -> dict:
        """CMP-11: listado de cableado en texto plano, en la carpeta de datos y
        en la raíz de la primera memoria USB. {ok, rutas, usb, error}."""
        try:
            perfil, _r, plan = self._plan(datos)
            if not plan.ok:
                return {"ok": False, "rutas": [], "usb": False, "error": plan_ui(plan)["error"]}
            texto = texto_listado(plan, perfil)
            local = self._carpeta_datos / f"listado_cableado_{perfil.serial_number}.txt"
            local.parent.mkdir(parents=True, exist_ok=True)
            local.write_text(texto, encoding="utf-8-sig")
            rutas, usb = [str(local)], False
            for u in self._unidades_usb():
                destino = Path(u["ruta"]) / local.name
                try:
                    destino.write_text(texto, encoding="utf-8-sig")
                    rutas.append(str(destino))
                    usb = True
                    break
                except OSError:
                    logger.exception("Instalación: no se pudo escribir el listado en %s", u["ruta"])
            return {"ok": True, "rutas": rutas, "usb": usb, "error": ""}
        except Exception as e:
            logger.exception("Instalación: no se pudo exportar el listado de cableado")
            return {"ok": False, "rutas": [], "usb": False, "error": str(e)}

    @Slot("QVariantMap", result="QVariantMap")
    def instalar(self, datos) -> dict:
        from autoclave.core.runtime import composicion_modulos as cm
        from autoclave.core.runtime import instalacion_io
        datos = dict(datos or {})
        claves = datos.pop("contrasenas", None)
        claves = dict(claves) if hasattr(claves, "keys") else {}
        cableado_confirmado = datos.pop("cableado_confirmado", None) is True
        detalle_io = {}
        try:
            self._resultado_codigo = None
            perfil, self._resultado_codigo = construir_perfil_y_codigo(
                datos, self._codigo, verificar_codigo=self._verificar_codigo, sellar=self._sellar)
            if errores_contrasenas(claves, es_semilla=self._es_semilla):
                raise ValueError(i18n.t("instalacion.error_contrasenas"))
            if _hay_perfil_valido():
                raise RuntimeError("El equipo ya tiene un perfil de instalación válido")
            # CMP-09/11 (D5): sin capacidad o sin el cableado confirmado no se instala
            plan = planear_io(perfil, self._resultado_codigo, self._carpeta_datos, self._abrir_bd)
            if plan.faltantes:
                raise ValueError(texto_faltantes(plan.faltantes))
            if not plan.ok:
                raise ValueError(i18n.t("instalacion.error_plan_io", codigo=plan.error))
            if not cableado_confirmado:
                raise ValueError(i18n.t("instalacion.error_cableado_sin_confirmar"))
            # LIC-02: primero las contraseñas; sin ellas no hay perfil
            usuarios = fijar_contrasenas(claves, abrir_bd=self._abrir_bd)
            logger.info("Contraseñas fijadas en la instalación: %s", ", ".join(usuarios))
            # CMP-10/14: la compactación se escribe antes del perfil y se borra
            # si el perfil no se puede escribir (nada a medias)
            creadas = instalacion_io.aplicar(plan, self._carpeta_datos)
            try:
                escribir_perfil(perfil)
            except BaseException:
                instalacion_io.deshacer(creadas)
                raise
            detalle_io = {"composicion": cm.texto(plan.composicion),
                          "asignacion_io": "compactada" if plan.compactar else "existente",
                          "funciones_sin_verificar": len(plan.pendientes)}
        except (ValueError, RuntimeError, OSError) as e:
            logger.error("Instalación rechazada: %s", e)
            return {"ok": False, "error": str(e)}
        except Exception as e:
            # p. ej. sqlite3.Error o BdBloqueadaError al guardar las contraseñas
            logger.exception("Instalación rechazada: no se pudieron guardar las contraseñas")
            return {"ok": False, "error": i18n.t("instalacion.error_guardar_contrasenas", detalle=str(e))}
        logger.info("Instalación completada para la serie '%s'", perfil.serial_number)
        registrar_equipo_instalado(
            perfil, abrir_bd=self._abrir_bd,
            primera_instalacion=es_primera_instalacion(self._resultado_codigo),
            detalle_io=detalle_io)
        self.instalado.emit()
        return {"ok": True, "error": ""}
