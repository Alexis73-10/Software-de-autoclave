# core/runtime/laboratorio/identificador.py
#
# Identificador de una unidad del laboratorio (contrato §5 del Software de
# laboratorio): `<PREFIJO>-<NNNNNNN><C>`, PREFIJO de 2 a 4 letras A–Z, siete
# dígitos y un dígito de control Luhn calculado sobre los siete; 13 ASCII como
# máximo. Los lotes usan `<PREFIJO>L-` con la misma regla: en el autoclave un
# código de lote se rechaza localmente (no es una unidad que se esteriliza).
#
# Convivencia con RCB (decisión 2 de Cristian Cubides, 2-dic): una lectura es
# «de laboratorio» si, normalizada, empieza por `<P>-` o `<P>L-` para algún
# prefijo P configurado; cualquier otra sigue la regla del catálogo de carga.
# Puro: sin red, sin archivos, sin Qt.

import re

DIGITOS = 7
LONGITUD_MAX = 13
PREFIJO_DEFECTO = "LV"

# Motivos de rechazo local (claves `laboratorio.motivo_<motivo>` en i18n)
MOTIVO_FORMATO = "formato"
MOTIVO_CONTROL = "control"
MOTIVO_LOTE = "lote"
MOTIVO_PREFIJO = "prefijo"

_PREFIJO = re.compile(r"^[A-Z]{2,4}$")
_FORMATO = re.compile(r"^([A-Z]{2,5})-(\d{7})(\d)$")


def prefijo_valido(prefijo) -> bool:
    return isinstance(prefijo, str) and bool(_PREFIJO.match(prefijo))


def normalizar(texto) -> str:
    """Como lo entrega un lector en modo teclado: sin espacios ni saltos en
    los extremos, en mayúsculas. Un valor que no es texto da ""."""
    if not isinstance(texto, str):
        return ""
    return texto.strip(" \t\r\n").upper()


def digito_control(digitos: str) -> int:
    """Dígito de control Luhn de una cadena de dígitos (sin el control): el
    dígito más a la derecha se duplica."""
    if not isinstance(digitos, str) or not digitos.isdigit():
        raise ValueError("solo dígitos")
    total = 0
    for i, ch in enumerate(reversed(digitos)):
        n = int(ch)
        if i % 2 == 0:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return (10 - total % 10) % 10


def formar(prefijo: str, numero: int, lote: bool = False) -> str:
    """Identificador válido (para pruebas y ejemplos del informe)."""
    if not prefijo_valido(prefijo):
        raise ValueError("prefijo inválido")
    if not 1 <= int(numero) <= 10 ** DIGITOS - 1:
        raise ValueError("número fuera de rango")
    d = f"{int(numero):0{DIGITOS}d}"
    return f"{prefijo}{'L' if lote else ''}-{d}{digito_control(d)}"


def es_de_laboratorio(texto, prefijos) -> bool:
    """True si la lectura corresponde a un prefijo de laboratorio configurado
    (unidad `<P>-` o lote `<P>L-`). Sin prefijos (laboratorio deshabilitado)
    siempre False: la lectura sigue la regla de RCB."""
    t = normalizar(texto)
    if not t:
        return False
    for p in prefijos or ():
        if not prefijo_valido(p):
            continue
        if t.startswith(p + "-") or t.startswith(p + "L-"):
            return True
    return False


def analizar(texto, prefijos) -> tuple[str, str | None]:
    """(identificador normalizado, motivo o None). Motivos: `formato`
    (forma, longitud o caracteres), `control` (Luhn), `lote` (`<P>L-`),
    `prefijo` (bien formado pero de un prefijo no configurado)."""
    t = normalizar(texto)
    if not t or not t.isascii():
        return t, MOTIVO_FORMATO
    m = _FORMATO.match(t)
    if not m:
        return t, MOTIVO_FORMATO
    letras, digitos, control = m.groups()
    if digito_control(digitos) != int(control):
        return t, MOTIVO_CONTROL
    prefijos = tuple(p for p in (prefijos or ()) if prefijo_valido(p))
    if letras in prefijos:
        if int(digitos) == 0 or len(t) > LONGITUD_MAX:
            return t, MOTIVO_FORMATO
        return t, None
    if letras.endswith("L") and letras[:-1] in prefijos:
        return t, MOTIVO_LOTE
    return t, MOTIVO_PREFIJO
