"""RCB: un código de carga se muestra tal cual, aunque parezca HTML.

Banco con el lector real (1-dic): `<a>@b^c` se veía como `@b^c` porque los
`Text` de QML usan AutoText y toman `<a>` como marcado. Todo `Text` que muestra
un dato de la carga (código, nombre, lote, aviso de lectura, resumen, búsqueda)
lleva `textFormat: Text.PlainText`.
"""
import re
from pathlib import Path

import pytest

QML = Path(__file__).resolve().parents[1] / "src" / "autoclave" / "ui_qml" / "qml"

# (archivo, patrón del enlace `text:` que muestra datos de la carga)
CASOS = [
    ("Componentes/VentanaCarga.qml", r"text: \(raiz\.registro\?\.lote.*\? raiz\.registro\.lote"),
    ("Componentes/VentanaCarga.qml", r"text: raiz\.registro\?\.aviso"),
    ("Componentes/VentanaCarga.qml", r"text: fila\.modelData\.enCatalogo"),
    ("Componentes/VentanaCarga.qml", r"text: fila\.modelData\.codigo"),
    ("Componentes/DetalleCiclo.qml", r"text: \(raiz\.carga\.titulo"),
    ("Componentes/DetalleCiclo.qml", r"^\s{28}text: modelData$"),
    ("Pantallas/PantallaPreciclo.qml", r"text: raiz\.cargaRequerida && \(raiz\.registroCarga"),
    ("Pantallas/MenuPrincipal.qml", r"text: ventanaHistorial\.avisoBusqueda"),
    ("Pantallas/OpcionesCatalogoCarga.qml", r"text: fila\.modelData\.codigo"),
    ("Pantallas/OpcionesCatalogoCarga.qml", r"text: fila\.modelData\.nombre"),
    ("Pantallas/OpcionesCatalogoCarga.qml", r"text: raiz\.texto\(dialogoAlta\.aviso\)"),
    ("Pantallas/OpcionesCatalogoCarga.qml", r"text: dialogoEditar\.fila\.codigo"),
    ("Pantallas/OpcionesCatalogoCarga.qml", r"text: dialogoEditar\.fila\.nombre"),
    ("Pantallas/OpcionesCatalogoCarga.qml", r"text: I18n\.t\(\"registro_carga\.vista_linea\""),
]


def _bloque(lineas, i):
    """Líneas del ítem que contiene la línea i (desde su `{` hasta su `}`)."""
    prof, ini = 0, i
    while ini > 0:
        s = lineas[ini]
        prof += s.count("}") - s.count("{")
        if prof < 0:
            break
        ini -= 1
    prof, fin = 0, ini
    while fin < len(lineas):
        prof += lineas[fin].count("{") - lineas[fin].count("}")
        if prof <= 0 and fin > ini:
            break
        fin += 1
    return lineas[ini:fin + 1]


@pytest.mark.parametrize("archivo,patron", CASOS)
def test_texto_de_carga_en_texto_plano(archivo, patron):
    lineas = (QML / archivo).read_text(encoding="utf-8").splitlines()
    hallados = [i for i, s in enumerate(lineas) if re.search(patron, s)]
    assert hallados, f"{archivo}: no se encontró {patron!r}"
    for i in hallados:
        bloque = "\n".join(_bloque(lineas, i))
        assert "textFormat: Text.PlainText" in bloque, f"{archivo}:{i + 1} sin PlainText"
