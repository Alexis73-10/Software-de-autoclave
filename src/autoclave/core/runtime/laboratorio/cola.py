# core/runtime/laboratorio/cola.py
#
# Estado persistente de los envíos al Software de laboratorio, en
# `<datos>/data/laboratorio_envios.json` (escritura atómica: temporal +
# reemplazo, utils/archivos). No usa la base del autoclave (evita una
# migración de esquema; DECISIÓN SIN CONFIRMAR).
#
#   {"version": 1,
#    "abiertos":   [{"id_ciclo", "numero_ciclo", "unidades": [...]}],
#    "cola":       [{"numero_ciclo", "id_ciclo", "cuerpo", "intentos"}],
#    "rechazados": [{"numero_ciclo", "codigo", "detalle", "fecha", "cuerpo"}]}
#
# - abiertos: ciclos con unidades de laboratorio a la espera de su cierre en
#   la base (para armar el envío final, también tras un reinicio).
# - cola: un envío por ciclo; el cuerpo más reciente reemplaza al anterior.
# - rechazados: 409/422 del servidor (no se reintentan), hasta 200.
# Un archivo ilegible se aparta (`.ilegible`) y se empieza vacío. Un fallo de
# escritura queda en el log y el estado sigue en memoria. Nunca lanza hacia
# quien lo usa.

import json
import logging
import os
import threading
from datetime import datetime
from pathlib import Path

from autoclave.utils.archivos import escribir_texto_atomico

logger = logging.getLogger(__name__)

NOMBRE_ARCHIVO = "laboratorio_envios.json"
MAX_RECHAZADOS = 200


def _vacio() -> dict:
    return {"version": 1, "abiertos": [], "cola": [], "rechazados": []}


class ColaLaboratorio:
    def __init__(self, ruta):
        self._ruta = Path(ruta)
        self._lock = threading.Lock()
        self._datos = self._cargar()

    # ── persistencia ────────────────────────────────────────────────────
    def _cargar(self) -> dict:
        try:
            if not self._ruta.exists():
                return _vacio()
            datos = json.loads(self._ruta.read_text(encoding="utf-8"))
            if not isinstance(datos, dict):
                raise ValueError("formato")
            limpio = _vacio()
            for clave in ("abiertos", "cola", "rechazados"):
                lista = datos.get(clave)
                if isinstance(lista, list):
                    limpio[clave] = [e for e in lista if isinstance(e, dict)]
            return limpio
        except Exception:
            logger.exception("Laboratorio: estado de envíos ilegible; se aparta y se empieza vacío")
            try:
                os.replace(self._ruta, self._ruta.with_name(self._ruta.name + ".ilegible"))
            except OSError:
                pass
            return _vacio()

    def _guardar(self) -> None:
        try:
            escribir_texto_atomico(self._ruta, json.dumps(self._datos, ensure_ascii=False,
                                                          indent=1))
        except Exception:
            logger.exception("Laboratorio: no se pudo guardar el estado de envíos")

    # ── ciclos abiertos ─────────────────────────────────────────────────
    def abrir_ciclo(self, id_ciclo: int, numero_ciclo: int, unidades: list) -> None:
        with self._lock:
            self._datos["abiertos"] = [a for a in self._datos["abiertos"]
                                       if a.get("id_ciclo") != id_ciclo]
            self._datos["abiertos"].append({"id_ciclo": int(id_ciclo),
                                            "numero_ciclo": int(numero_ciclo),
                                            "unidades": list(unidades)})
            self._guardar()

    def abiertos(self) -> list:
        with self._lock:
            return [dict(a) for a in self._datos["abiertos"]]

    def ids_enlazados(self) -> set:
        """id de ciclo ya enlazados (abiertos o en cola)."""
        with self._lock:
            return ({a.get("id_ciclo") for a in self._datos["abiertos"]}
                    | {c.get("id_ciclo") for c in self._datos["cola"]})

    def cerrar_ciclo(self, id_ciclo: int) -> None:
        with self._lock:
            self._datos["abiertos"] = [a for a in self._datos["abiertos"]
                                       if a.get("id_ciclo") != id_ciclo]
            self._guardar()

    # ── cola de envíos ──────────────────────────────────────────────────
    def encolar(self, numero_ciclo: int, id_ciclo, cuerpo: dict) -> None:
        """El cuerpo más reciente de un ciclo reemplaza al anterior (en su
        mismo lugar de la cola)."""
        with self._lock:
            entrada = {"numero_ciclo": int(numero_ciclo), "id_ciclo": id_ciclo,
                       "cuerpo": cuerpo, "intentos": 0}
            for i, e in enumerate(self._datos["cola"]):
                if e.get("numero_ciclo") == int(numero_ciclo):
                    self._datos["cola"][i] = entrada
                    break
            else:
                self._datos["cola"].append(entrada)
            self._guardar()

    def entradas(self) -> list:
        with self._lock:
            return [dict(e) for e in self._datos["cola"]]

    def pendientes(self) -> int:
        with self._lock:
            return len(self._datos["cola"])

    def _sacar(self, numero_ciclo: int, cuerpo: dict) -> bool:
        """Saca la entrada solo si sigue siendo ese mismo cuerpo (si otro la
        reemplazó mientras se enviaba, queda para el próximo envío)."""
        for i, e in enumerate(self._datos["cola"]):
            if e.get("numero_ciclo") == numero_ciclo and e.get("cuerpo") == cuerpo:
                del self._datos["cola"][i]
                return True
        return False

    def enviado(self, numero_ciclo: int, cuerpo: dict) -> None:
        with self._lock:
            if self._sacar(numero_ciclo, cuerpo):
                self._guardar()

    def rechazado(self, numero_ciclo: int, cuerpo: dict, codigo: int, detalle: str) -> None:
        with self._lock:
            if self._sacar(numero_ciclo, cuerpo):
                self._datos["rechazados"].append({
                    "numero_ciclo": numero_ciclo, "codigo": int(codigo),
                    "detalle": str(detalle or "")[:300],
                    "fecha": datetime.now().isoformat(timespec="seconds"),
                    "cuerpo": cuerpo})
                self._datos["rechazados"] = self._datos["rechazados"][-MAX_RECHAZADOS:]
                self._guardar()

    def fallido(self, numero_ciclo: int, cuerpo: dict) -> int:
        """Cuenta un intento fallido (se reintenta); devuelve los intentos."""
        with self._lock:
            for e in self._datos["cola"]:
                if e.get("numero_ciclo") == numero_ciclo and e.get("cuerpo") == cuerpo:
                    e["intentos"] = int(e.get("intentos") or 0) + 1
                    self._guardar()
                    return e["intentos"]
            return 0

    def rechazados(self) -> list:
        with self._lock:
            return [dict(r) for r in self._datos["rechazados"]]
