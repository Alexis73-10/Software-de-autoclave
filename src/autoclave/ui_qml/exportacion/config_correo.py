# ui_qml/exportacion/config_correo.py
#
# Configuración del envío de ciclos por correo (COR, 3-dic: API de Brevo).
#   - config/correo.json: proveedor, remitente verificado, nombre del remitente,
#     «responder a» y destinos semilla (vacíos).
#   - La clave API de Brevo: almacén de credenciales de Windows (keyring),
#     servicio SERVICIO_KEYRING. La carga el ingeniero en Opciones ›
#     Conectividad (backend: PUT /email/key). Nunca va en logs ni respuestas.
#   - data/correo_equipo.json (O2g): interruptor de envío y destinatarios del
#     equipo; se conserva tal cual.
# La entrada vieja del keyring (SMTP, «Especifika-Autoclave-Email») no se
# borra: solo deja de leerse (CB-05).
#
# Sin Qt: lo usan la UI y el backend.

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from autoclave.utils.paths import app_root
from autoclave.utils.resources import resource_path

logger = logging.getLogger(__name__)

RUTA = Path(resource_path("autoclave/config/correo.json"))
SERVICIO_KEYRING = "Especifika-Autoclave-Brevo"
USUARIO_KEYRING = "clave_api"
RUTA_EQUIPO = app_root() / "data" / "correo_equipo.json"

REMITENTE_DEFECTO = "ciclos@notificaciones.especifika.com"
NOMBRE_REMITENTE_DEFECTO = "Especifika"
RESPONDER_A_DEFECTO = "soporte@especifika.com"      # D3
LARGO_MAX_CLAVE = 256

_CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CLAVE = re.compile(r"^[\x21-\x7e]+$")              # ASCII imprimible sin espacios


def correo_valido(texto: str) -> bool:
    return bool(_CORREO.match(texto or ""))


def clave_valida(texto) -> bool:
    return isinstance(texto, str) and 0 < len(texto) <= LARGO_MAX_CLAVE \
        and bool(_CLAVE.match(texto))


def leer_clave() -> str | None:
    import keyring
    return keyring.get_password(SERVICIO_KEYRING, USUARIO_KEYRING) or None


def guardar_clave(clave: str) -> None:
    import keyring
    keyring.set_password(SERVICIO_KEYRING, USUARIO_KEYRING, clave)


def borrar_clave() -> None:
    import keyring
    try:
        keyring.delete_password(SERVICIO_KEYRING, USUARIO_KEYRING)
    except keyring.errors.PasswordDeleteError:
        pass                                          # ya no estaba


@dataclass
class ConfigCorreo:
    proveedor: str = "brevo"
    remitente: str = REMITENTE_DEFECTO
    nombre_remitente: str = NOMBRE_REMITENTE_DEFECTO
    responder_a: str = RESPONDER_A_DEFECTO
    destinos: list = field(default_factory=list)   # [{"nombre", "correo"}]
    clave: str | None = field(default=None, repr=False)   # nunca en logs
    envio_activo: bool = True        # O2g: interruptor de envío del equipo

    @property
    def configurado(self) -> bool:
        """CB-04: envío activo + remitente + clave."""
        return bool(self.envio_activo and self.remitente and self.clave)


def _texto(datos: dict, clave: str, defecto: str) -> str:
    v = datos.get(clave)
    return v.strip() if isinstance(v, str) and v.strip() else defecto


def cargar(ruta: Path = RUTA, clave=leer_clave, ruta_equipo=None) -> ConfigCorreo:
    """Lee la configuración; un archivo ausente o dañado deja los valores por
    defecto (remitente verificado de Especifika) y el envío sin clave hasta
    que el ingeniero la cargue."""
    datos = {}
    try:
        leido = json.loads(Path(ruta).read_text(encoding="utf-8"))
        if isinstance(leido, dict):
            datos = leido
    except (OSError, ValueError) as e:
        logger.warning("Configuración de correo no disponible (%s): %s", ruta, e)
    remitente = _texto(datos, "remitente", REMITENTE_DEFECTO)
    responder_a = _texto(datos, "responder_a", RESPONDER_A_DEFECTO)
    destinos = [
        {"nombre": d["nombre"], "correo": d["correo"]}
        for d in datos.get("destinos") or []
        if isinstance(d, dict) and isinstance(d.get("nombre"), str) and d["nombre"]
        and correo_valido(d.get("correo"))
    ]
    config = ConfigCorreo(
        proveedor="brevo",
        remitente=remitente if correo_valido(remitente) else "",
        nombre_remitente=_texto(datos, "nombre_remitente", NOMBRE_REMITENTE_DEFECTO),
        responder_a=responder_a if correo_valido(responder_a) else RESPONDER_A_DEFECTO,
        destinos=destinos,
    )
    # O2g: destinatarios guardados del equipo (si existen) e interruptor de envío
    from autoclave.core.runtime.config_correo_equipo import ConfigCorreoEquipo
    equipo = ConfigCorreoEquipo(ruta_equipo or RUTA_EQUIPO, semilla=lambda: destinos).leer()
    config.destinos = equipo["destinatarios"]
    config.envio_activo = equipo["envio_activo"]
    try:
        config.clave = clave() or None
    except Exception as e:
        logger.warning("No se pudo leer la clave de correo: %s", type(e).__name__)
    return config
