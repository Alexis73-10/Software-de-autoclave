# tools/sonda_ui/arbol.py
#
# Sonda de interacción con la UI (SUI, 25-nov): lógica común sobre el árbol de
# ítems de una ventana QML, movida de tests/banco/rv_interaccion.py (RV,
# 19-nov) sin cambiar su comportamiento; rv_interaccion.py la importa.
#
# Solo LEE el árbol (propiedades, geometría) y genera eventos de QTest
# (presionar, mover, soltar, toques táctiles). No fija propiedades ni invoca
# métodos o slots de la interfaz (SUI-D2, SUI-L2; lo vigila
# tests/test_sui_limites.py por AST). Herramienta de desarrollo: nada de src/
# la importa.

import unicodedata

from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

# controles que nunca se accionan (se reportan «no accionado por seguridad»):
# la lista de siempre del arnés RV
PROHIBIDOS_RV = ("apagar", "reiniciar", "restaurar", "configurarModulo", "redModulo", "respaldo",
                 "instalacion", "fechaHora", "enviarCorreo", "botonEnviar")
# SUI-L3: la sonda suma impresión y cierre de fábrica
PROHIBIDOS = PROHIBIDOS_RV + ("imprimir", "impresion", "reimprimir", "cierreFabrica",
                              "cerrarFabrica", "liberacion")
# revisión F (hallazgos 3 y 4): la sonda compara sin tildes, espacios ni
# guiones bajos, también en inglés, y cubre lo que reactiva el correo o la
# impresora (preparar_datos los deja apagados)
PROHIBIDOS_SONDA = PROHIBIDOS + (
    "correo", "destinatario", "impresora", "reddelmodulo", "fechayhora", "cierredefabrica",
    "shutdown", "poweroff", "restart", "reboot", "restore", "backup", "install",
    "factory", "network", "email", "print", "datetime")


def normalizar(texto):
    """Minúsculas, sin tildes y solo letras y dígitos («Red del módulo» ->
    «reddelmodulo»)."""
    t = unicodedata.normalize("NFKD", str(texto))
    t = "".join(c for c in t if not unicodedata.combining(c))
    return "".join(c for c in t.lower() if c.isalnum())


def termino_prohibido(texto):
    """Término de PROHIBIDOS_SONDA contenido en el texto normalizado, o None."""
    v = normalizar(texto)
    if not v:
        return None
    for t in PROHIBIDOS_SONDA:
        if normalizar(t) in v:
            return t
    return None


def items(raiz):
    """Recorrido de `raiz` y sus descendientes (pila, como el arnés RV)."""
    pila = [raiz]
    while pila:
        it = pila.pop()
        yield it
        pila.extend(it.childItems())


def items_preorden(raiz, profundidad=None):
    """Preorden con hermanos por z ascendente (orden de pintado); da (ítem,
    nivel). Es el orden que numera las referencias de la instantánea."""
    pila = [(raiz, 0)]
    while pila:
        it, nivel = pila.pop()
        yield it, nivel
        if profundidad is not None and nivel >= profundidad:
            continue
        hijos = sorted(it.childItems(), key=lambda h: h.z())
        for h in reversed(hijos):
            pila.append((h, nivel + 1))


def visible(it, ancho, alto):
    """Visible, opaco, con tamaño y con el centro dentro de la ventana."""
    if not it.isVisible() or it.opacity() <= 0.01 or it.width() <= 0 or it.height() <= 0:
        return False
    c = it.mapToScene(QPointF(it.width() / 2, it.height() / 2))
    return 0 <= c.x() <= ancho and 0 <= c.y() <= alto


def centro(it):
    p = it.mapToScene(QPointF(it.width() / 2, it.height() / 2))
    return p.x(), p.y()


def rectangulo(it):
    p = it.mapToScene(QPointF(0, 0))
    return [round(p.x()), round(p.y()), round(it.width()), round(it.height())]


def manejadores(it):
    """Nombres de clase de los manejadores de puntero hijos (TapHandler,
    DragHandler, PinchHandler...)."""
    nombres = []
    for h in it.children():
        try:
            nombre = h.metaObject().className()
        except Exception:  # noqa: BLE001
            continue
        if "Handler" in nombre and "QQuick" in nombre:
            nombres.append(nombre)
    return nombres


def es_texto(it):
    """Text acepta el botón izquierdo solo para sus enlaces: deja pasar el
    toque al ítem de abajo, así que para la sonda no es un receptor."""
    try:
        return it.inherits("QQuickText")
    except Exception:  # noqa: BLE001
        return False


def habilitado(it):
    """MouseArea tiene su propia propiedad `enabled` (no la de Item): con
    `enabled: false` isEnabled() sigue en True pero no recibe toques."""
    try:
        return it.isEnabled() and it.property("enabled") is not False
    except Exception:  # noqa: BLE001
        return False


def acepta_toques(it):
    """True si el ítem recibe toques: botones del ratón, eventos táctiles o un
    manejador de puntero propio (sin contar los Text)."""
    if es_texto(it) or not habilitado(it):
        return False
    try:
        if it.acceptedMouseButtons() != Qt.NoButton:
            return True
        if it.acceptTouchEvents():
            return True
    except Exception:  # noqa: BLE001
        return False
    return bool(manejadores(it))


def receptor(raiz, x, y, con_manejadores=False):
    """Ítem que recibe el toque en (x, y): el más alto que acepta botones
    (como Arnes.receptor). Con `con_manejadores` (la sonda), cuenta también el
    dueño de un TapHandler/DragHandler (la manija del deslizador) y no cuenta
    los Text, que dejan pasar el toque."""
    def rec(it):
        hijos = sorted(it.childItems(), key=lambda h: h.z())
        for h in reversed(hijos):
            if not h.isVisible() or h.opacity() <= 0.01 or not h.isEnabled():
                continue
            p = h.mapFromScene(QPointF(x, y))
            if h.clip() and not h.contains(p):
                continue
            r = rec(h)
            if r is not None:
                return r
            if con_manejadores and (es_texto(h) or not habilitado(h)):
                continue
            if h.contains(p) and (h.acceptedMouseButtons() != Qt.NoButton
                                  or (con_manejadores and manejadores(h))):
                return h
        return None
    return rec(raiz)


def relacionados(a, b):
    """a y b son del mismo control. Una MouseArea hermana que cubre el control
    (patrón de los campos) cuenta como del control: se compara contra el
    subárbol del padre del control."""
    if a.parentItem() is not None:
        x = b
        while x is not None:
            if x == a.parentItem():
                return True
            x = x.parentItem()
    x = b
    while x is not None:
        if x == a:
            return True
        x = x.parentItem()
    x = a
    while x is not None:
        if x == b:
            return True
        x = x.parentItem()
    return False


def tecla(raiz, ch, ancho, alto):
    """Tecla visible del teclado en pantalla cuyo `texto` es `ch` (sin
    distinguir mayúsculas)."""
    for it in items(raiz):
        t = it.property("texto")
        if isinstance(t, str) and len(t) == 1 and t.lower() == ch.lower() and visible(it, ancho, alto):
            return it
    return None


def buscar_nombre(raiz, nombre, ancho, alto):
    for it in items(raiz):
        if visible(it, ancho, alto) and it.objectName() == nombre:
            return it
    return None


def teclear(raiz, texto, ancho, alto, tocar, nota):
    """Escribe con el teclado en pantalla: busca la tecla por su texto; si no
    está, cambia de capa (?123/ABC); si la mayúscula no coincide, toca Aa.
    `tocar(item)` acciona; `nota(texto)` registra lo que no se pudo."""
    def b(n):
        return buscar_nombre(raiz, n, ancho, alto)
    for ch in texto:
        if ch == " ":
            tocar(b("teclaEspacio"))
            continue
        t = tecla(raiz, ch, ancho, alto)
        if t is None and b("teclaCapa") is not None:
            tocar(b("teclaCapa"))
            t = tecla(raiz, ch, ancho, alto)
        if t is None:
            vistas = sorted({it.property("texto") for it in items(raiz)
                             if isinstance(it.property("texto"), str) and visible(it, ancho, alto)})
            nota(f"sin tecla para {ch!r}; visibles {vistas[:40]}")
            continue
        if ch.isalpha() and t.property("texto") != ch and b("teclaAa") is not None:
            tocar(b("teclaAa"))
            t = tecla(raiz, ch, ancho, alto) or t
        tocar(t)


# ── eventos de QTest (lo único que «actúa»: como un dedo) ──────────────────

def presionar_soltar(ventana, x, y, espera_ms=500):
    pt = QPointF(x, y).toPoint()
    QTest.mousePress(ventana, Qt.LeftButton, Qt.NoModifier, pt)
    QTest.qWait(60)
    QTest.mouseRelease(ventana, Qt.LeftButton, Qt.NoModifier, pt)
    QTest.qWait(espera_ms)


def arrastrar(ventana, x, y, dx, dy=0, pasos=20, soltar=True, espera_ms=700):
    p0 = QPointF(x, y).toPoint()
    QTest.mousePress(ventana, Qt.LeftButton, Qt.NoModifier, p0)
    for i in range(1, pasos + 1):
        QTest.mouseMove(ventana, QPointF(x + dx * i / pasos, y + dy * i / pasos).toPoint())
        QTest.qWait(25)
    if soltar:
        QTest.mouseRelease(ventana, Qt.LeftButton, Qt.NoModifier, QPointF(x + dx, y + dy).toPoint())
    QTest.qWait(espera_ms)


_DISPOSITIVO = []


def dispositivo_tactil():
    if not _DISPOSITIVO:
        _DISPOSITIVO.append(QTest.createTouchDevice())
    return _DISPOSITIVO[0]


def pellizcar(ventana, a0, b0, a1, b1, pasos=12, espera_ms=400):
    """Dos dedos: apoya en a0 y b0, los lleva a a1 y b1 en `pasos` y suelta
    (eventos táctiles reales, como tests/test_zom_grafica_zoom_qml.py)."""
    d = dispositivo_tactil()

    def P(x, y):
        return QPointF(x, y).toPoint()
    QTest.touchEvent(ventana, d).press(0, P(*a0), ventana).press(1, P(*b0), ventana).commit()
    QTest.qWait(30)
    for i in range(1, pasos + 1):
        f = i / pasos
        pa = (a0[0] + (a1[0] - a0[0]) * f, a0[1] + (a1[1] - a0[1]) * f)
        pb = (b0[0] + (b1[0] - b0[0]) * f, b0[1] + (b1[1] - b0[1]) * f)
        QTest.touchEvent(ventana, d).move(0, P(*pa), ventana).move(1, P(*pb), ventana).commit()
        QTest.qWait(30)
    QTest.touchEvent(ventana, d).release(0, P(*a1), ventana).release(1, P(*b1), ventana).commit()
    QTest.qWait(espera_ms)
