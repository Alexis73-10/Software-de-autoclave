# autoclave/core/runtime/ed25519_verificar.py
#
# Verificación de firmas Ed25519 (RFC 8032, §5.1.7) en Python puro, sin
# dependencias: el producto no lleva `cryptography` (sería un SOUP de clase C
# más) y solo necesita VERIFICAR la firma de la entrega (ACT, 2-dic). Firmar
# lo hace la herramienta de entrega (tools/entrega/firma_actualizacion.py).
# Adaptado del código de referencia de la §6 del RFC. No es de tiempo
# constante: solo se usa con datos públicos (clave pública, mensaje y firma).
# Pruebas: vectores de la §7.1 del RFC y cruce con `cryptography`
# (tests/test_act_firma.py).

from __future__ import annotations

import hashlib

_P = 2 ** 255 - 19
_Q = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)


def _inv(x: int) -> int:
    return pow(x, _P - 2, _P)


def _sumar(a, b):
    p_a = (a[1] - a[0]) * (b[1] - b[0]) % _P
    p_b = (a[1] + a[0]) * (b[1] + b[0]) % _P
    p_c = 2 * a[3] * b[3] * _D % _P
    p_d = 2 * a[2] * b[2] % _P
    e, f, g, h = p_b - p_a, p_d - p_c, p_d + p_c, p_b + p_a
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _multiplicar(s: int, punto):
    q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            q = _sumar(q, punto)
        punto = _sumar(punto, punto)
        s >>= 1
    return q


def _iguales(a, b) -> bool:
    return ((a[0] * b[2] - b[0] * a[2]) % _P == 0
            and (a[1] * b[2] - b[1] * a[2]) % _P == 0)


def _recuperar_x(y: int, signo: int):
    if y >= _P:
        return None
    x2 = (y * y - 1) * _inv(_D * y * y + 1) % _P
    if x2 == 0:
        return None if signo else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = x * _SQRT_M1 % _P
    if (x * x - x2) % _P != 0:
        return None
    if (x & 1) != signo:
        x = _P - x
    return x


_GY = 4 * _inv(5) % _P
_GX = _recuperar_x(_GY, 0)
_G = (_GX, _GY, 1, _GX * _GY % _P)


def _descomprimir(s: bytes):
    if len(s) != 32:
        return None
    y = int.from_bytes(s, "little")
    signo = y >> 255
    y &= (1 << 255) - 1
    x = _recuperar_x(y, signo)
    if x is None:
        return None
    return (x, y, 1, x * y % _P)


def verificar(publica: bytes, mensaje: bytes, firma: bytes) -> bool:
    """True solo si `firma` (64 bytes) es la firma Ed25519 de `mensaje` con la
    clave `publica` (32 bytes). Cualquier dato mal formado → False; nunca lanza."""
    try:
        if not isinstance(publica, (bytes, bytearray)) or len(publica) != 32:
            return False
        if not isinstance(firma, (bytes, bytearray)) or len(firma) != 64:
            return False
        a = _descomprimir(bytes(publica))
        if a is None:
            return False
        r_bytes = bytes(firma[:32])
        r = _descomprimir(r_bytes)
        if r is None:
            return False
        s = int.from_bytes(firma[32:], "little")
        if s >= _Q:
            return False
        h = int.from_bytes(hashlib.sha512(r_bytes + bytes(publica) + bytes(mensaje)).digest(),
                           "little") % _Q
        return _iguales(_multiplicar(s, _G), _sumar(r, _multiplicar(h, a)))
    except Exception:
        return False
