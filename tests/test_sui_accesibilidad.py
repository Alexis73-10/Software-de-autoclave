# tests/test_sui_accesibilidad.py
#
# Sonda de interacción con la UI (SUI, 25-nov), SUI-A1/A3: cada componente de
# Componentes/ que acepta toques o arrastres (MouseArea, TapHandler,
# DragHandler, MultiPointTouchArea) declara en su raíz `Accessible.role` y
# `Accessible.name`, y el nombre sale de I18n (I18n.t(..., I18n.lang)) o de una
# propiedad de texto del componente, nunca de un literal. Las excepciones van
# listadas con su motivo.
#
# La raíz es el primer objeto del archivo; sus propiedades son las líneas con
# exactamente cuatro espacios de sangría dentro de él.

import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
COMPONENTES = RAIZ / "src" / "autoclave" / "ui_qml" / "qml" / "Componentes"
TOQUE = re.compile(r"\b(MouseArea|TapHandler|DragHandler|MultiPointTouchArea)\s*\{")

# componente -> motivo (SUI-A3)
EXCEPCIONES = {
}


def _con_toque():
    return sorted(f for f in COMPONENTES.glob("*.qml") if TOQUE.search(f.read_text(encoding="utf-8")))


def _propiedades_raiz(texto):
    """Líneas de propiedades de la raíz (sangría de 4 espacios), uniendo las
    que siguen en líneas más sangradas."""
    lineas = texto.splitlines()
    inicio = next(i for i, l in enumerate(lineas) if re.match(r"^[A-Z][\w.]*\s*\{", l))
    props = {}
    actual = None
    for l in lineas[inicio + 1:]:
        if l.startswith("}"):
            break
        m = re.match(r"^    (Accessible\.\w+)\s*:\s*(.*)$", l)
        if m:
            actual = m.group(1)
            props[actual] = m.group(2)
        elif actual and l.startswith("        ") and not re.match(r"^    \S", l):
            props[actual] += " " + l.strip()
        elif re.match(r"^    \S", l):
            actual = None
    return props


def test_hay_componentes_con_toque():
    assert len(_con_toque()) > 30


@pytest.mark.parametrize("archivo", [f.name for f in _con_toque()])
def test_componente_con_toque_declara_rol_y_nombre(archivo):
    if archivo in EXCEPCIONES:
        pytest.skip(EXCEPCIONES[archivo])
    props = _propiedades_raiz((COMPONENTES / archivo).read_text(encoding="utf-8"))
    assert "Accessible.role" in props, f"{archivo}: falta Accessible.role en la raíz"
    assert "Accessible.name" in props, f"{archivo}: falta Accessible.name en la raíz"
    rol = props["Accessible.role"]
    assert re.search(r"Accessible\.\w+", rol), f"{archivo}: rol no es un Accessible.<Rol>: {rol}"


@pytest.mark.parametrize("archivo", [f.name for f in _con_toque()])
def test_nombre_accesible_sin_literales(archivo):
    """El nombre no es un texto fijo: I18n.t(..., I18n.lang) o una propiedad."""
    props = _propiedades_raiz((COMPONENTES / archivo).read_text(encoding="utf-8"))
    for campo in ("Accessible.name", "Accessible.description"):
        valor = props.get(campo)
        if valor is None:
            continue
        sin_i18n = re.sub(r'I18n\.(t|existe)\([^)]*\)', "", valor)
        # cadenas tomadas de izquierda a derecha (así `"" ? x : ""` no se lee
        # como un literal entre las comillas de dos cadenas distintas)
        literales = [c for c in re.findall(r'"((?:[^"\\]|\\.)*)"', sin_i18n)
                     if re.search(r"[A-Za-zÁÉÍÓÚáéíóúñÑ]", c)]
        assert not literales, f"{archivo}: {campo} con texto literal: {valor}"
        if "I18n.t(" in valor:
            for m in re.finditer(r"I18n\.t\(([^)]*)\)", valor):
                assert "I18n.lang" in m.group(1), f"{archivo}: {campo} sin I18n.lang: {valor}"


def test_excepciones_existen_y_tienen_motivo():
    for archivo, motivo in EXCEPCIONES.items():
        assert (COMPONENTES / archivo).exists(), archivo
        assert len(motivo) > 15, archivo
