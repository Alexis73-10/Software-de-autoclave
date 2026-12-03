# tools/entrega/progreso.py
"""Porcentaje de avance de la compilación de una entrega.

Cada cambio se imprime (`[ 42%] paso`) y se escribe en
`build/progreso_compilacion.json`, que lee el mod `progreso-compilacion`.
Sin `iniciar()` no hace nada. Nunca interrumpe la entrega: un error al
escribir el archivo se ignora.

El porcentaje es una estimación: cada paso tiene un peso fijo y, dentro de
PyInstaller y de la suite, avanza con la salida del proceso."""

import json
import os
import re
import time
from pathlib import Path

ARCHIVO = Path("build") / "progreso_compilacion.json"

# (clave, peso relativo): duración aproximada de cada paso
PESOS = {
    "suite": 40,
    "Autoclave": 14,
    "AutoclaveBackend": 8,
    "AutoclaveSettings": 18,
    "GeneradorCodigos": 5,
    "verificar": 1,
    "version": 2,
    "setup": 10,
    "carpeta": 6,
    "etiqueta": 1,
}
_PORCENTAJE_PYTEST = re.compile(r"\[\s*(\d+)%\]")


def fraccion_pytest(linea: str) -> float | None:
    m = _PORCENTAJE_PYTEST.search(linea)
    return min(int(m.group(1)), 100) / 100 if m else None


class Progreso:
    def __init__(self):
        self._archivo = None

    def iniciar(self, raiz: Path, version: str, claves: list[str]) -> None:
        self._archivo = Path(raiz) / ARCHIVO
        self._version = version
        self._claves = [c for c in claves if c in PESOS]
        self._total = sum(PESOS[c] for c in self._claves) or 1
        self._hecho = 0
        self._clave = None
        self._paso = "Inicio"
        self._pct = 0
        self._escribir("en_curso")

    def empezar(self, clave: str, texto: str) -> None:
        if self._archivo is None:
            return
        # los pasos anteriores quedan completos aunque no hayan informado avance
        if clave in self._claves:
            self._hecho = sum(PESOS[c] for c in self._claves[:self._claves.index(clave)])
        self._clave, self._paso = clave, texto
        self._pct = max(self._pct, int(100 * self._hecho / self._total))
        self._escribir("en_curso")
        self._imprimir()

    def avanzar(self, fraccion: float) -> None:
        if self._archivo is None or self._clave not in self._claves:
            return
        parte = PESOS[self._clave] * max(0.0, min(fraccion, 0.99))
        pct = int(100 * (self._hecho + parte) / self._total)
        if pct > self._pct:   # nunca retrocede
            self._pct = pct
            self._escribir("en_curso")
            self._imprimir()

    def terminar(self, ok: bool) -> None:
        if self._archivo is None:
            return
        if ok:
            self._pct, self._paso = 100, "Entrega lista"
        self._escribir("hecho" if ok else "fallo")
        self._imprimir()
        self._archivo = None

    def _imprimir(self) -> None:
        print(f"[{self._pct:3d}%] {self._paso}", flush=True)

    def _escribir(self, estado: str) -> None:
        datos = {"porcentaje": self._pct, "paso": self._paso, "estado": estado,
                 "version": self._version, "actualizado": int(time.time())}
        try:
            self._archivo.parent.mkdir(parents=True, exist_ok=True)
            temporal = self._archivo.with_suffix(".tmp")
            temporal.write_text(json.dumps(datos), encoding="utf-8")
            os.replace(temporal, self._archivo)
        except OSError:
            pass   # p. ej. el lector tiene el archivo abierto: se escribe en el siguiente


PROGRESO = Progreso()
