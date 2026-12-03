# core/runtime/laboratorio/cliente.py
#
# Cliente HTTP del Software de laboratorio con la biblioteca estándar
# (urllib: no suma SOUP). Tiempos de espera cortos y sin proxy (la conexión
# es por cable a la red del laboratorio, D-12; DECISIÓN SIN CONFIRMAR). Nunca
# se llama desde el hilo del lazo de control ni con `_sm_lock` /
# `bloqueo_maquina()` tomado.
#
# Respuesta HTTP (cualquier código) → `Respuesta(status, datos)`; sin
# respuesta (sin red, rechazo de conexión, tiempo agotado, cuerpo ilegible)
# → `SinConexion`. El token solo va en la cabecera Authorization: no aparece
# en los mensajes de error ni en el log.

import json
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

PREFIJO_API = "/api/v1/autoclave"
MAX_BYTES_RESPUESTA = 256 * 1024


@dataclass(frozen=True)
class Respuesta:
    status: int
    datos: dict


class SinConexion(Exception):
    """No hubo respuesta HTTP utilizable. `motivo` sin datos sensibles."""

    def __init__(self, motivo: str):
        super().__init__(motivo)
        self.motivo = motivo


_ABRIDOR = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _leer_json(cuerpo: bytes) -> dict:
    if not cuerpo:
        return {}
    datos = json.loads(cuerpo.decode("utf-8"))
    return datos if isinstance(datos, dict) else {"datos": datos}


class ClienteLaboratorio:
    def __init__(self, config, abridor=None):
        self._config = config
        self._abrir = (abridor or _ABRIDOR).open

    def _pedir(self, metodo: str, ruta: str, cuerpo: dict | None, tiempo: float) -> Respuesta:
        url = self._config.url + PREFIJO_API + ruta
        datos = json.dumps(cuerpo, ensure_ascii=True).encode("ascii") if cuerpo is not None else None
        cabeceras = {"Authorization": "Bearer " + self._config.token, "Accept": "application/json"}
        if datos is not None:
            cabeceras["Content-Type"] = "application/json"
        peticion = urllib.request.Request(url, data=datos, method=metodo, headers=cabeceras)
        try:
            with self._abrir(peticion, timeout=tiempo) as r:
                return Respuesta(int(r.status), _leer_json(r.read(MAX_BYTES_RESPUESTA)))
        except urllib.error.HTTPError as e:
            try:
                cuerpo_error = _leer_json(e.read(MAX_BYTES_RESPUESTA))
            except Exception:
                cuerpo_error = {}
            return Respuesta(int(e.code), cuerpo_error)
        except (socket.timeout, TimeoutError):
            raise SinConexion("tiempo_agotado") from None
        except urllib.error.URLError as e:
            razon = e.reason
            if isinstance(razon, (socket.timeout, TimeoutError)):
                raise SinConexion("tiempo_agotado") from None
            raise SinConexion("sin_red") from None
        except (ValueError, UnicodeDecodeError):
            raise SinConexion("respuesta_ilegible") from None
        except OSError:
            raise SinConexion("sin_red") from None

    def estado(self) -> Respuesta:
        return self._pedir("GET", "/estado", None, self._config.tiempo_verificar_s)

    def verificar(self, identificador: str, borrador_id: str = "") -> Respuesta:
        return self._pedir("POST", "/verificar",
                           {"equipo": self._config.equipo,
                            "ciclo_borrador_id": str(borrador_id or "")[:64],
                            "identificador": identificador},
                           self._config.tiempo_verificar_s)

    def enviar_ciclo(self, numero_ciclo: int, cuerpo: dict) -> Respuesta:
        ruta = "/ciclos/{}/{}".format(urllib.parse.quote(self._config.equipo, safe=""),
                                      int(numero_ciclo))
        return self._pedir("PUT", ruta, cuerpo, self._config.tiempo_envio_s)
