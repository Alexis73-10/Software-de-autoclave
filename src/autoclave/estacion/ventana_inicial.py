# autoclave/estacion/ventana_inicial.py
#
# ARV-01 (arranque rápido, 29-dic): primera imagen del arranque. El lanzador
# abre, antes de cargar Qt, una ventana Win32 por pantalla con el mismo fondo,
# logo y riel de la intro (Pantallas/IntroArranque.qml) y un tramo que se mueve
# por el riel. No lleva textos ni porcentaje: solo dice que Autoclave está
# abriendo. Aprobada por Cristian Cubides el 29-dic; reemplaza la decisión
# EST-08 (que retiró la ventana negra con texto).
#
# Cierre de cada ventana, lo primero que ocurra:
#   - la interfaz de esa puerta dibujó su primer cuadro (evento de Windows con
#     nombre propio de este lanzador; lo señala avisar_interfaz_visible);
#   - TOPE_S desde que se abrió (nunca queda tapando la interfaz);
#   - el lanzador la cierra o termina (Windows destruye sus ventanas).
#
# Es solo presentación: corre en su propio hilo, nadie la espera y cualquier
# fallo queda en el log y el arranque sigue sin ella. No usa el backend.
#
# Activa solo en Windows y, por defecto, solo en el build congelado;
# AUTOCLAVE_VENTANA_INICIAL=0 la desactiva y =1 la activa en desarrollo.

import ctypes
import logging
import math
import os
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from autoclave.estacion import _win32 as w

logger = logging.getLogger(__name__)

VARIABLE_ENTORNO = "AUTOCLAVE_VENTANA_INICIAL"
# La recibe cada pantalla: PID del lanzador que abrió las ventanas
VARIABLE_PID = "AUTOCLAVE_VENTANA_INICIAL_PID"
TOPE_S = 30.0            # DECISIÓN SIN CONFIRMAR
RETARDO_CIERRE_S = 0.1   # el primer cuadro ya entregado llega al monitor
CUADRO_MS = 33
PERIODO_S = 2.4          # ida y vuelta del tramo por el riel
FRACCION_TRAMO = 0.29

# Medidas de diseño de IntroArranque.qml y Tema/Escala.qml (px del lienzo);
# tests/test_arv_ventana_inicial.py las compara con la intro real
ANCHO_VERTICAL, ALTO_VERTICAL = 1200, 1920
ANCHO_LOGO = 480
PROPORCION_LOGO = 446 / 1666
ALTO_RIEL = 14
ALFA_RIEL, ALFA_TRAMO = 0.25, 0.90


def activa(entorno=None, congelado=None, plataforma=None) -> bool:
    entorno = os.environ if entorno is None else entorno
    plataforma = sys.platform if plataforma is None else plataforma
    congelado = bool(getattr(sys, "frozen", False)) if congelado is None else congelado
    if plataforma != "win32":
        return False
    valor = str(entorno.get(VARIABLE_ENTORNO, "")).strip()
    return valor == "1" or (congelado and valor != "0")


def nombre_evento(pid, puerta: int) -> str:
    return f"Local\\EspecifikaAutoclaveInterfaz-{pid}-{puerta}"


def geometria(ancho: int, alto: int) -> SimpleNamespace:
    """Logo y riel, en px físicos, con las mismas reglas que la intro QML."""
    horizontal = ancho >= alto
    diseno = (ALTO_VERTICAL, ANCHO_VERTICAL) if horizontal else (ANCHO_VERTICAL, ALTO_VERTICAL)
    f = min(ancho / diseno[0], alto / diseno[1])
    ancho_logo = ANCHO_LOGO * f
    alto_logo = ancho_logo * PROPORCION_LOGO
    if horizontal:
        centro_logo = alto / 2 - 270 * f
        centro_riel = centro_logo + (0.665 - 0.38) * ALTO_VERTICAL * f
        referencia = ANCHO_VERTICAL * f
    else:
        centro_logo = 0.38 * alto
        centro_riel = 0.665 * alto
        referencia = min(ancho, ANCHO_VERTICAL * f)
    ancho_riel = 0.72 * referencia
    alto_riel = ALTO_RIEL * f
    return SimpleNamespace(
        logo=((ancho - ancho_logo) / 2, centro_logo - alto_logo / 2, ancho_logo, alto_logo),
        riel=((ancho - ancho_riel) / 2, centro_riel - alto_riel / 2, ancho_riel, alto_riel))


def recorte_fondo(ancho_img: int, alto_img: int, ancho: int, alto: int) -> tuple:
    """Parte de la imagen que cubre la ventana (Image.PreserveAspectCrop)."""
    f = max(ancho / ancho_img, alto / alto_img)
    sw, sh = ancho / f, alto / f
    return ((ancho_img - sw) / 2, (alto_img - sh) / 2, sw, sh)


def inicio_tramo(t: float) -> float:
    """0–1: posición del tramo en su recorrido, suave en los extremos."""
    return 0.5 - 0.5 * math.cos(2 * math.pi * t / PERIODO_S)


def repartir(monitores, puertas) -> list:
    """[(rect, [puertas])]: qué ventana cubre a qué puerta. `puertas` es
    [(puerta, índice de monitor)] con el orden de Qt (el principal primero) y
    la misma regla que ui_qml.app.elegir_pantalla: índice inexistente = el
    principal. Dos puertas en un monitor comparten ventana."""
    orden = sorted(monitores, key=lambda m: not getattr(m, "primario", False))
    salida: dict = {}
    for puerta, indice in puertas:
        if not orden:
            break
        i = indice if 0 <= indice < len(orden) else 0
        salida.setdefault(i, []).append(puerta)
    return [(orden[i].rect, ps) for i, ps in salida.items()]


# ── lado de la interfaz ────────────────────────────────────────────────────

def avisar_interfaz_visible(puerta: int, entorno=None, api=None) -> bool:
    """La interfaz de `puerta` ya se ve: su ventana inicial se cierra. Sin
    ventana inicial (desarrollo, relanzamiento, tope vencido) no hace nada."""
    entorno = os.environ if entorno is None else entorno
    pid = entorno.get(VARIABLE_PID)
    if not pid:
        return False
    try:
        a = api or w.api()
        h = a.OpenEventW(w.EVENT_MODIFY_STATE, False, nombre_evento(pid, puerta))
        if not h:
            return False
        try:
            return bool(a.SetEvent(h))
        finally:
            a.CloseHandle(h)
    except Exception:
        logger.exception("No se pudo avisar que la interfaz ya se ve")
        return False


# ── lado del lanzador ──────────────────────────────────────────────────────

class VentanaInicial:
    """abrir() y cerrar() se llaman desde cualquier hilo y no esperan nada;
    las ventanas viven y mueren en el hilo propio (regla de Win32)."""

    def __init__(self, puertas, tema: str = "claro", tope_s: float = TOPE_S, crear_pintor=None,
                 reloj=time.monotonic):
        self._puertas = list(puertas)
        self._tema = tema
        self._tope_s = tope_s
        self._crear_pintor = crear_pintor or (lambda: _Pintor(self._puertas, self._tema))
        self._reloj = reloj
        self._fin = threading.Event()
        self._hilo = None

    def abrir(self) -> None:
        if self._hilo is not None:
            return
        try:
            self._hilo = threading.Thread(target=self._correr, daemon=True, name="ventana-inicial")
            self._hilo.start()
        except Exception:
            logger.exception("Ventana inicial no disponible")

    def cerrar(self, espera_s: float = 1.0) -> None:
        self._fin.set()
        hilo = self._hilo
        if hilo is not None and hilo.is_alive():
            hilo.join(espera_s)

    def _correr(self) -> None:
        pintor = None
        try:
            pintor = self._crear_pintor()
            pintor.crear()
            inicio = self._reloj()
            logger.info("Ventana inicial visible")
            cierres: dict = {}
            while pintor.abiertas() and not self._fin.is_set():
                pintor.esperar(CUADRO_MS)
                ahora = self._reloj()
                if ahora - inicio >= self._tope_s:
                    logger.warning("Ventana inicial: la interfaz no se vio en %.0f s; se cierra",
                                   self._tope_s)
                    break
                for v in pintor.abiertas():
                    if v not in cierres and pintor.interfaz_visible(v):
                        cierres[v] = ahora + RETARDO_CIERRE_S
                    if ahora >= cierres.get(v, math.inf):
                        pintor.cerrar(v)
                        logger.info("Ventana inicial cerrada: la interfaz ya se ve")
                pintor.animar(ahora - inicio)
        except Exception:
            logger.exception("Ventana inicial no disponible: el arranque sigue sin ella")
        finally:
            if pintor is not None:
                try:
                    pintor.destruir()
                except Exception:
                    logger.exception("Ventana inicial: error al cerrarla")


def abrir_en_lanzador(puertas, carpeta_datos, entorno_hijos: dict):
    """La abre el lanzador. Deja en `entorno_hijos` lo que necesita cada
    pantalla para avisar. None si no está activa; nunca lanza."""
    try:
        if not activa():
            return None
        from autoclave.core.runtime.config_tema import ConfigTema
        v = VentanaInicial(puertas, ConfigTema(Path(carpeta_datos) / "tema.json").leer())
        entorno_hijos[VARIABLE_PID] = str(os.getpid())
        v.abrir()
        return v
    except Exception:
        logger.exception("Ventana inicial no disponible: el arranque sigue sin ella")
        return None


# ── dibujo (GDI y GDI+, solo Windows; siempre en el hilo de la ventana) ─────

_SRCCOPY = 0x00CC0020
_BICUBICO = 7                       # InterpolationModeHighQualityBicubic
_SUAVE = 4                          # SmoothingModeAntiAlias
_MEDIO_PIXEL = 4                    # PixelOffsetModeHalf
_PUNTA_REDONDA = 2                  # LineCapRound
_UNIDAD_PIXEL = 2                   # UnitPixel
_DPI_POR_MONITOR_V2 = -4


class _Gdi:
    """GDI y GDI+ (gdiplus.dll viene con Windows): sin librerías nuevas."""

    def __init__(self):
        t, c = w.wintypes, ctypes
        u = c.WinDLL("user32", use_last_error=True)
        g = c.WinDLL("gdi32", use_last_error=True)
        self.p = p = c.WinDLL("gdiplus")
        firmar = w._firmar
        self.GetDC = firmar(u.GetDC, (t.HWND,), t.HDC)
        self.ReleaseDC = firmar(u.ReleaseDC, (t.HWND, t.HDC), c.c_int)
        self.CreateCompatibleDC = firmar(g.CreateCompatibleDC, (t.HDC,), t.HDC)
        self.CreateCompatibleBitmap = firmar(g.CreateCompatibleBitmap, (t.HDC, c.c_int, c.c_int), t.HBITMAP)
        self.DeleteDC = firmar(g.DeleteDC, (t.HDC,), t.BOOL)
        self.BitBlt = firmar(g.BitBlt, (t.HDC, c.c_int, c.c_int, c.c_int, c.c_int, t.HDC,
                                        c.c_int, c.c_int, t.DWORD), t.BOOL)
        # sin esto, con la escala de Windows > 100 % la imagen saldría reescalada.
        # Solo cambia el hilo de la ventana; no existe antes de Windows 10 1607
        try:
            dpi = firmar(u.SetThreadDpiAwarenessContext, (c.c_void_p,), c.c_void_p)
            dpi(c.c_void_p(_DPI_POR_MONITOR_V2))
        except AttributeError:
            pass
        f, v, i = c.c_float, c.c_void_p, c.c_int
        for nombre, tipos in {
            "GdiplusStartup": (v, v, v),
            "GdipCreateBitmapFromFile": (t.LPCWSTR, v),
            "GdipGetImageWidth": (v, v), "GdipGetImageHeight": (v, v),
            "GdipDisposeImage": (v,),
            "GdipCreateFromHDC": (t.HDC, v), "GdipDeleteGraphics": (v,),
            "GdipSetInterpolationMode": (v, i), "GdipSetSmoothingMode": (v, i),
            "GdipSetPixelOffsetMode": (v, i),
            "GdipDrawImageRectRect": (v, v, f, f, f, f, f, f, f, f, i, v, v, v),
            "GdipCreatePen1": (c.c_uint32, f, i, v), "GdipDeletePen": (v,),
            "GdipSetPenStartCap": (v, i), "GdipSetPenEndCap": (v, i),
            "GdipDrawLine": (v, v, f, f, f, f),
        }.items():
            firmar(getattr(p, nombre), tipos, c.c_int)
        firmar(p.GdiplusShutdown, (c.c_size_t,), None)

        class _Inicio(c.Structure):
            _fields_ = [("version", c.c_uint32), ("depurar", v), ("hilo", t.BOOL), ("codecs", t.BOOL)]

        self._ficha = c.c_size_t()
        self.exigir(p.GdiplusStartup(c.byref(self._ficha), c.byref(_Inicio(1, None, False, False)), None))

    @staticmethod
    def exigir(codigo: int) -> None:
        if codigo:
            raise OSError(f"GDI+ devolvió el error {codigo}")

    def cerrar(self) -> None:
        self.p.GdiplusShutdown(self._ficha)

    def imagen(self, ruta):
        img, ancho, alto = ctypes.c_void_p(), ctypes.c_uint32(), ctypes.c_uint32()
        self.exigir(self.p.GdipCreateBitmapFromFile(str(ruta), ctypes.byref(img)))
        self.p.GdipGetImageWidth(img, ctypes.byref(ancho))
        self.p.GdipGetImageHeight(img, ctypes.byref(alto))
        return SimpleNamespace(h=img, ancho=ancho.value, alto=alto.value)

    def lienzo(self, hdc):
        g = ctypes.c_void_p()
        self.exigir(self.p.GdipCreateFromHDC(hdc, ctypes.byref(g)))
        self.p.GdipSetInterpolationMode(g, _BICUBICO)
        self.p.GdipSetSmoothingMode(g, _SUAVE)
        self.p.GdipSetPixelOffsetMode(g, _MEDIO_PIXEL)
        return g

    def dibujar(self, g, img, destino, origen) -> None:
        self.exigir(self.p.GdipDrawImageRectRect(g, img.h, *destino, *origen, _UNIDAD_PIXEL,
                                                 None, None, None))

    def barra(self, g, x, y, ancho, alto, alfa) -> None:
        """Barra blanca de puntas redondas, como el riel de la intro."""
        pluma = ctypes.c_void_p()
        color = (round(alfa * 255) << 24) | 0xFFFFFF
        self.exigir(self.p.GdipCreatePen1(color, alto, _UNIDAD_PIXEL, ctypes.byref(pluma)))
        try:
            self.p.GdipSetPenStartCap(pluma, _PUNTA_REDONDA)
            self.p.GdipSetPenEndCap(pluma, _PUNTA_REDONDA)
            cy = y + alto / 2
            self.exigir(self.p.GdipDrawLine(g, pluma, x + alto / 2, cy, x + ancho - alto / 2, cy))
        finally:
            self.p.GdipDeletePen(pluma)


class _Pintor:
    """Las ventanas de verdad. Cada ventana guarda su imagen fija en memoria y
    en cada cuadro solo se vuelve a pintar la franja del riel."""

    CLASE = "EspecifikaAutoclaveVentanaInicial"

    def __init__(self, puertas, tema):
        self.a = w.api()
        self.gdi = None
        self._puertas = puertas
        self._tema = tema
        self._ventanas: dict = {}
        self._wndproc = None
        self._hinst = None
        self._clase = False

    def crear(self) -> None:
        from autoclave.utils.resources import resource_path
        a = self.a
        self.gdi = gdi = _Gdi()
        self._hinst = a.GetModuleHandleW(None)
        self._wndproc = w.WNDPROC(self._proc)   # referencia viva mientras existan las ventanas
        wc = w.WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(w.WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = self._hinst
        wc.lpszClassName = self.CLASE
        if not a.RegisterClassExW(ctypes.byref(wc)):
            raise OSError(f"RegisterClassExW falló (error {ctypes.get_last_error()})")
        self._clase = True
        recursos = Path(resource_path("autoclave/ui_qml/assets"))
        oscuro = self._tema == "oscuro"
        fondo = logo = None
        try:
            fondo = gdi.imagen(recursos / "fondos" / ("fondo-arranque-oscuro.png" if oscuro
                                                      else "fondo-arranque.png"))
            logo = gdi.imagen(recursos / "logo" / "logo-especifika-blanco.png")
            for rect, puertas in repartir(w.monitores(a), self._puertas):
                self._abrir(rect, puertas, fondo, logo, estirar=oscuro)
        finally:
            for img in (fondo, logo):
                if img is not None:
                    gdi.p.GdipDisposeImage(img.h)
        if not self._ventanas:
            raise OSError("no se pudo crear ninguna ventana")

    def _abrir(self, rect, puertas, fondo, logo, estirar) -> None:
        a, gdi = self.a, self.gdi
        x, y, ancho, alto = rect
        hwnd = a.CreateWindowExW(w.WS_EX_TOPMOST | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE,
                                 self.CLASE, "Autoclave", w.WS_POPUP, x, y, ancho, alto,
                                 None, None, self._hinst, None)
        if not hwnd:
            logger.warning("Ventana inicial: CreateWindowExW falló (error %s)", ctypes.get_last_error())
            return
        geo = geometria(ancho, alto)
        rx, ry, rancho, ralto = geo.riel
        v = SimpleNamespace(ancho=ancho, alto=alto, riel=geo.riel, eventos=[], dcs=[], mapas=[],
                            franja=(int(rx) - 2, int(ry) - 2, int(rancho) + 5, int(ralto) + 5))
        self._ventanas[hwnd] = v
        pantalla = gdi.GetDC(hwnd)
        try:
            for an, al in ((ancho, alto), v.franja[2:]):   # imagen fija y franja del riel
                dc = gdi.CreateCompatibleDC(pantalla)
                mapa = gdi.CreateCompatibleBitmap(pantalla, an, al)
                v.dcs.append(dc)
                v.mapas.append(mapa)
                a.SelectObject(dc, mapa)
        finally:
            gdi.ReleaseDC(hwnd, pantalla)
        g = gdi.lienzo(v.dcs[0])
        try:
            origen = (0, 0, fondo.ancho, fondo.alto) if estirar else \
                recorte_fondo(fondo.ancho, fondo.alto, ancho, alto)
            gdi.dibujar(g, fondo, (0, 0, ancho, alto), origen)
            gdi.dibujar(g, logo, geo.logo, (0, 0, logo.ancho, logo.alto))
            gdi.barra(g, *geo.riel, ALFA_RIEL)
        finally:
            gdi.p.GdipDeleteGraphics(g)
        for puerta in puertas:
            h = a.CreateEventW(None, True, False, nombre_evento(os.getpid(), puerta))
            if h:
                v.eventos.append(h)
        # sin activar: el foco queda para la interfaz de la puerta 1
        a.ShowWindow(hwnd, w.SW_SHOWNOACTIVATE)
        a.SetWindowPos(hwnd, w.HWND_TOPMOST, x, y, ancho, alto, w.SWP_NOACTIVATE | w.SWP_SHOWWINDOW)
        a.UpdateWindow(hwnd)

    def abiertas(self) -> list:
        return list(self._ventanas)

    def interfaz_visible(self, hwnd) -> bool:
        return any(self.a.WaitForSingleObject(h, 0) == w.WAIT_OBJECT_0
                   for h in self._ventanas[hwnd].eventos)

    def esperar(self, ms: int) -> None:
        a = self.a
        a.MsgWaitForMultipleObjects(0, None, False, ms, w.QS_ALLINPUT)
        msg = w.wintypes.MSG()
        while a.PeekMessageW(ctypes.byref(msg), None, 0, 0, w.PM_REMOVE):
            a.TranslateMessage(ctypes.byref(msg))
            a.DispatchMessageW(ctypes.byref(msg))

    def animar(self, t: float) -> None:
        gdi = self.gdi
        for hwnd, v in self._ventanas.items():
            fx, fy, fancho, falto = v.franja
            rx, ry, rancho, ralto = v.riel
            fija, franja = v.dcs
            tramo = rancho * FRACCION_TRAMO
            gdi.BitBlt(franja, 0, 0, fancho, falto, fija, fx, fy, _SRCCOPY)
            g = gdi.lienzo(franja)
            try:
                gdi.barra(g, rx - fx + (rancho - tramo) * inicio_tramo(t), ry - fy, tramo, ralto,
                          ALFA_TRAMO)
            finally:
                gdi.p.GdipDeleteGraphics(g)
            pantalla = gdi.GetDC(hwnd)
            try:
                gdi.BitBlt(pantalla, fx, fy, fancho, falto, franja, 0, 0, _SRCCOPY)
            finally:
                gdi.ReleaseDC(hwnd, pantalla)

    def cerrar(self, hwnd) -> None:
        v = self._ventanas.pop(hwnd)
        self.a.DestroyWindow(hwnd)
        for h in v.eventos:
            self.a.CloseHandle(h)
        for dc in v.dcs:
            self.gdi.DeleteDC(dc)
        for mapa in v.mapas:
            self.a.DeleteObject(mapa)

    def destruir(self) -> None:
        for hwnd in self.abiertas():
            try:
                self.cerrar(hwnd)
            except Exception:
                logger.exception("Ventana inicial: error al cerrar una ventana")
        if self._clase:
            self.a.UnregisterClassW(self.CLASE, self._hinst)
            self._clase = False
        if self.gdi is not None:
            self.gdi.cerrar()
            self.gdi = None

    def _proc(self, hwnd, msg, wparam, lparam):
        a = self.a
        try:
            if msg == w.WM_PAINT:
                ps = w.PAINTSTRUCT()
                hdc = a.BeginPaint(hwnd, ctypes.byref(ps))
                v = self._ventanas.get(hwnd)
                if v is not None and v.dcs:
                    self.gdi.BitBlt(hdc, 0, 0, v.ancho, v.alto, v.dcs[0], 0, 0, _SRCCOPY)
                a.EndPaint(hwnd, ctypes.byref(ps))
                return 0
            if msg == w.WM_ERASEBKGND:
                return 1
            if msg == w.WM_CLOSE:
                return 0
            if msg == w.WM_SETCURSOR:
                a.SetCursor(None)
                return 1
            if msg == w.WM_MOUSEACTIVATE:
                return w.MA_NOACTIVATEANDEAT
            if (w.WM_MOUSE_PRIMERO <= msg <= w.WM_MOUSE_ULTIMO or msg == w.WM_TOUCH
                    or w.WM_POINTER_PRIMERO <= msg <= w.WM_POINTER_ULTIMO):
                return 0   # el toque no pasa a nada de debajo
        except Exception:
            logger.exception("Ventana inicial: error en el mensaje 0x%04X", msg)
        return a.DefWindowProcW(hwnd, msg, wparam, lparam)
