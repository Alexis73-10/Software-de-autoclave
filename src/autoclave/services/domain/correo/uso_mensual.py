# services/domain/correo/uso_mensual.py
#
# CB-09 (COR, 3-dic): Brevo da de baja una clave API tras 90 días seguidos sin
# uso. Un hilo del backend, fuera del lazo de control, hace una vez cada 30
# días una consulta de solo lectura (brevo.consultar_uso, estadísticas
# agregadas de un día, dentro del permiso «Emails transaccionales»).
#   - La fecha del último intento se guarda en data/correo_uso.json (fecha de
#     calendario: monotonic no aplica entre reinicios). Un archivo ausente o
#     dañado = nunca: se consulta en la siguiente revisión.
#   - Sin clave no consulta ni anota.
#   - Solo log, sin bitácora; un fallo no se muestra al operador.
# DECISIÓN SIN CONFIRMAR hasta el banco COR-B5.

import json
import logging
import threading
from datetime import datetime, timedelta
from pathlib import Path

from autoclave.services.domain.correo import brevo

logger = logging.getLogger(__name__)

PERIODO = timedelta(days=30)
REVISION_S = 6 * 3600          # cada cuánto se revisa si toca
ESPERA_INICIAL_S = 300         # no compite con el arranque


def _leer(ruta: Path) -> datetime | None:
    try:
        datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
        return datetime.fromisoformat(datos["ultimo_intento"])
    except Exception:
        return None


def _guardar(ruta: Path, cuando: datetime, resultado: str) -> None:
    try:
        Path(ruta).parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(str(ruta) + ".tmp")
        tmp.write_text(json.dumps({"ultimo_intento": cuando.isoformat(timespec="seconds"),
                                   "resultado": resultado}), encoding="utf-8")
        tmp.replace(ruta)
    except OSError as e:
        logger.warning("Correo: no se pudo anotar el uso mensual de la clave (%s)",
                       type(e).__name__)


def toca(ruta: Path, ahora: datetime) -> bool:
    """True si nunca se consultó, si pasaron 30 días o si la fecha guardada
    está en el futuro (reloj cambiado)."""
    ultimo = _leer(ruta)
    return ultimo is None or ultimo > ahora or ahora - ultimo >= PERIODO


def revisar(ruta: Path, leer_clave, consultar=brevo.consultar_uso, ahora=datetime.now) -> str | None:
    """Una revisión: consulta si toca y hay clave. Devuelve el código o None
    si no consultó. Nunca lanza."""
    try:
        momento = ahora()
        if not toca(ruta, momento):
            return None
        try:
            clave = leer_clave()
        except Exception:
            clave = None
        if not clave:
            return None
        codigo = consultar(clave)
        _guardar(ruta, momento, codigo)
        if codigo == brevo.ENVIADO:
            logger.info("Correo: consulta mensual de la clave de Brevo correcta")
        else:
            logger.warning("Correo: consulta mensual de la clave de Brevo fallida (%s)", codigo)
        return codigo
    except Exception:
        logger.exception("Correo: error en la consulta mensual de la clave")
        return None


class UsoMensual:
    def __init__(self, ruta: Path, leer_clave):
        self._ruta = Path(ruta)
        self._leer_clave = leer_clave
        self._detener = threading.Event()
        self._hilo = None

    def iniciar(self) -> None:
        if self._hilo is not None:
            return
        self._hilo = threading.Thread(target=self._bucle, name="correo-uso-mensual", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._detener.set()

    def _bucle(self) -> None:
        if self._detener.wait(ESPERA_INICIAL_S):
            return
        while not self._detener.is_set():
            revisar(self._ruta, self._leer_clave)
            if self._detener.wait(REVISION_S):
                return
