# devices/printer/ticket_prueba.py
#
# Ajuste 27-nov: tira de prueba de Opciones › Parámetros del equipo ›
# Impresión («Imprimir prueba»), para verificar una impresora nueva o de otro
# modelo: logo (el mismo modo de imagen que el ticket de arranque), regla de
# 32 columnas (papel de 56/58 mm), acentos y símbolos de cp437.

from datetime import datetime

ANCHO = 32
_REGLA = "".join(str(i % 10) for i in range(1, ANCHO + 1))


def texto_prueba(ahora: datetime | None = None, idioma: str = "es") -> str:
    ahora = ahora or datetime.now()
    titulo = "PRUEBA DE IMPRESORA" if idioma == "es" else "PRINTER TEST"
    fin = "Si ve esto completo, la" if idioma == "es" else "If this is complete, the"
    fin2 = "impresora esta lista." if idioma == "es" else "printer is ready."
    lineas = [
        "=" * ANCHO,
        titulo.center(ANCHO),
        "=" * ANCHO,
        ahora.strftime("%Y-%m-%d %H:%M:%S"),
        _REGLA,
        "-" * ANCHO,
        "Acentos: áéíóú ñÑ ü °C",
        "Presión 121 kPa  Cámara 134 °C",
        "-" * ANCHO,
        fin,
        fin2,
        "=" * ANCHO,
    ]
    return "\n".join(lineas) + "\n" * 5
