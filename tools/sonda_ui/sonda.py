# tools/sonda_ui/sonda.py
#
# Sonda de interacción con la UI (SUI, 25-nov), dentro del proceso de una
# pantalla QML. Un servidor TCP en 127.0.0.1 (hilo propio, SUI-L4) recibe
# peticiones JSON por líneas con el token de la sesión; cada petición válida
# pasa al hilo de la GUI por una señal en cola y se atiende de a una.
#
# Operaciones (SUI-04): ping, ventanas, instantanea, buscar, leer, tocar,
# tocar_en, arrastrar, dos_dedos, teclear, esperar, captura, avisos_qml.
# Solo LEE propiedades y genera eventos de QTest como un dedo (SUI-D2/L2): no
# fija propiedades ni invoca métodos o slots de la interfaz. Los controles de
# arbol.PROHIBIDOS no se accionan (SUI-L3). Cada acción va a la bitácora de la
# sesión (SUI-L5).

import collections
import json
import socketserver
import threading
import time
from datetime import datetime
from pathlib import Path

import shiboken6
from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtGui import QAccessible  # noqa: F401  (registra QAccessible.Role para leer Accessible.role)
from PySide6.QtQml import QQmlProperty, qmlContext
from PySide6.QtTest import QTest

from tools.sonda_ui import arbol, limites

TOPE_NODOS = 250
TOPE_TEXTO = 60
TOPE_BUSCAR = 20
ESPERA_RESPUESTA_S = 120.0
NO_ACCIONADO = "no accionado por seguridad"


class ErrorSonda(Exception):
    def __init__(self, codigo, detalle=""):
        super().__init__(f"{codigo}: {detalle}")
        self.codigo = codigo
        self.detalle = detalle


def _texto_corto(t):
    t = " ".join(str(t).split())
    return t if len(t) <= TOPE_TEXTO else t[:TOPE_TEXTO - 1] + "~"


def _jsonable(v, nivel=0):
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return round(v, 3)
    if nivel < 2 and isinstance(v, (list, tuple)):
        return [_jsonable(x, nivel + 1) for x in list(v)[:50]]
    if nivel < 2 and isinstance(v, dict):
        return {str(k): _jsonable(x, nivel + 1) for k, x in list(v.items())[:50]}
    nombre = getattr(v, "name", None)
    if isinstance(nombre, str):
        return nombre
    return _texto_corto(repr(v))


def _tipo(it):
    """Tipo QML legible: QQuickRectangle -> Rectangle, Boton_QMLTYPE_12 -> Boton."""
    n = it.metaObject().className()
    n = n.split("_QMLTYPE_")[0].split("_QML_")[0]
    return n[6:] if n.startswith("QQuick") else n


def _accesible(it, campo):
    try:
        ctx = qmlContext(it)
        if ctx is None:
            return None
        p = QQmlProperty(it, "Accessible." + campo, ctx)
        if not p.isValid():
            return None
        return p.read()
    except Exception:  # noqa: BLE001
        return None


def _rol(it):
    r = _accesible(it, "role")
    nombre = getattr(r, "name", None)
    if not nombre or nombre == "NoRole":
        return None
    return nombre


def _valido(it):
    return it is not None and shiboken6.isValid(it)


class _Puente(QObject):
    pedido = Signal(object)


class Sonda(QObject):
    """Sonda de una ventana QML. `puerta` 1 o 2; `token` de la sesión;
    `puerto` en 127.0.0.1 (0 = libre, para pruebas)."""

    def __init__(self, puerta, ventana, token, puerto=0, bitacora=None, capturas=None,
                 capturas_buzon=None, avisos=None, host=limites.HOST):
        super().__init__()
        if host != limites.HOST:
            raise limites.SondaRechazada(f"la sonda solo escucha en {limites.HOST}")
        self.puerta = int(puerta)
        self.v = ventana
        self._token = token
        self.bitacora = Path(bitacora) if bitacora else None
        self.capturas = Path(capturas) if capturas else None
        self.capturas_buzon = Path(capturas_buzon) if capturas_buzon else None
        self.avisos = avisos if avisos is not None else collections.deque(maxlen=500)
        # referencias estables: dirección C++ -> (n, ítem, ruta); n -> dirección
        self._por_dir = {}
        self._por_n = {}
        self._siguiente = 1
        self._cola = collections.deque()
        self._ocupado = False
        self._puente = _Puente()
        self._puente.pedido.connect(self._al_pedido, Qt.QueuedConnection)
        self._servidor = None
        self._hilo = None
        self.puerto = None
        self._iniciar_servidor(host, puerto)

    # ── servidor (hilo propio) ──────────────────────────────────────────────

    def _iniciar_servidor(self, host, puerto):
        sonda = self

        class Manejador(socketserver.StreamRequestHandler):
            def handle(self):
                for linea in self.rfile:
                    if not linea.strip():
                        continue
                    resp = sonda.solicitar_desde_hilo(linea)
                    self.wfile.write((json.dumps(resp, ensure_ascii=False, separators=(",", ":"))
                                      + "\n").encode("utf-8"))
                    self.wfile.flush()

        class Servidor(socketserver.ThreadingTCPServer):
            daemon_threads = True
            allow_reuse_address = False

        self._servidor = Servidor((host, puerto), Manejador)
        self.puerto = self._servidor.server_address[1]
        self._hilo = threading.Thread(target=self._servidor.serve_forever, name="sonda_ui",
                                      daemon=True)
        self._hilo.start()

    def detener(self):
        if self._servidor is not None:
            self._servidor.shutdown()
            self._servidor.server_close()
            self._servidor = None

    def solicitar_desde_hilo(self, linea):
        """Valida y espera la respuesta del hilo de la GUI (hilo del servidor)."""
        try:
            pet = json.loads(linea)
            if not isinstance(pet, dict):
                raise ValueError("no es un objeto")
        except Exception as ex:  # noqa: BLE001
            return {"ok": False, "error": "peticion_invalida", "detalle": repr(ex)[:200]}
        pid = pet.get("id")
        if not limites.token_valido(pet.get("token"), self._token):
            self._anotar({"op": pet.get("op"), "ok": False, "error": "token_invalido"})
            return {"id": pid, "ok": False, "error": "token_invalido"}
        caja = {"pet": pet, "evento": threading.Event(), "resp": None}
        self._puente.pedido.emit(caja)
        if not caja["evento"].wait(ESPERA_RESPUESTA_S):
            return {"id": pid, "ok": False, "error": "tiempo_agotado"}
        return caja["resp"]

    @Slot(object)
    def _al_pedido(self, caja):
        self._cola.append(caja)
        if self._ocupado:
            return      # un qWait interno lo entregó: se atiende al terminar la actual
        self._ocupado = True
        try:
            while self._cola:
                c = self._cola.popleft()
                try:
                    c["resp"] = self.atender(c["pet"], token_verificado=True)
                finally:
                    c["evento"].set()
        finally:
            self._ocupado = False

    # ── atención (hilo de la GUI) ───────────────────────────────────────────

    def atender(self, pet, token_verificado=False):
        pid = pet.get("id")
        if not token_verificado and not limites.token_valido(pet.get("token"), self._token):
            return {"id": pid, "ok": False, "error": "token_invalido"}
        op = pet.get("op")
        args = pet.get("args") or {}
        fn = getattr(self, "op_" + str(op), None) if isinstance(op, str) and op.isidentifier() else None
        t0 = time.monotonic()
        if fn is None:
            resp = {"id": pid, "ok": False, "error": "operacion_desconocida", "detalle": str(op)}
        else:
            try:
                resp = {"id": pid, "ok": True, "r": fn(**args)}
            except ErrorSonda as ex:
                resp = {"id": pid, "ok": False, "error": ex.codigo, "detalle": ex.detalle}
            except TypeError as ex:
                resp = {"id": pid, "ok": False, "error": "argumentos", "detalle": str(ex)[:200]}
            except Exception as ex:  # noqa: BLE001
                resp = {"id": pid, "ok": False, "error": "excepcion", "detalle": repr(ex)[:300]}
        if op not in ("ping", "instantanea", "buscar", "leer", "ventanas", "avisos_qml", "cobertura"):
            if op == "teclear" and isinstance(args, dict):
                # revisión F (hallazgo 7): el texto tecleado puede ser una
                # contraseña; en la bitácora solo queda su largo
                args = {**args, "texto": "*" * len(str(args.get("texto", "")))}
            self._anotar({"op": op, "args": args, "ok": resp["ok"], "ms": int((time.monotonic() - t0) * 1000),
                          "r": resp.get("r") if resp["ok"] else None, "error": resp.get("error"),
                          "detalle": resp.get("detalle")})
        return resp

    def _anotar(self, entrada):
        if self.bitacora is None:
            return
        try:
            self.bitacora.parent.mkdir(parents=True, exist_ok=True)
            entrada = {"ts": datetime.now().isoformat(timespec="milliseconds"), "puerta": self.puerta,
                       **entrada}
            with open(self.bitacora, "a", encoding="utf-8") as f:
                f.write(json.dumps(_jsonable(entrada), ensure_ascii=False) + "\n")
        except Exception:  # noqa: BLE001
            pass

    # ── utilidades ──────────────────────────────────────────────────────────

    @property
    def raiz(self):
        return self.v.contentItem()

    def _dim(self):
        return self.v.width(), self.v.height()

    def _visible(self, it):
        a, h = self._dim()
        return arbol.visible(it, a, h)

    def _ruta(self, it):
        nombres = []
        x = it
        while x is not None and x != self.raiz:
            on = x.objectName()
            if on:
                nombres.append(on)
            x = x.parentItem()
        return "/".join(reversed(nombres))

    def _ref(self, it):
        clave = shiboken6.getCppPointer(it)[0]
        previo = self._por_dir.get(clave)
        # la misma dirección con el envoltorio anterior vivo es el mismo ítem;
        # si murió, la dirección se reutilizó: ref nueva
        if previo is not None and _valido(previo[1]):
            n = previo[0]
        else:
            n = self._siguiente
            self._siguiente += 1
        self._por_dir[clave] = (n, it, self._ruta(it))
        self._por_n[n] = clave
        return f"p{self.puerta}e{n}"

    def _por_ruta(self, ruta):
        hallados = [it for it in arbol.items(self.raiz)
                    if it.objectName() and self._visible(it) and self._ruta(it) == ruta]
        return hallados[0] if len(hallados) == 1 else None

    def _resolver(self, ref=None, objectName=None, ruta=None):
        """Ítem de una ref (p1e37), de un objectName visible o de una ruta.
        Devuelve (ítem, via)."""
        if ref:
            ref = str(ref)
            prefijo = f"p{self.puerta}e"
            if not ref.startswith(prefijo) or not ref[len(prefijo):].isdigit():
                raise ErrorSonda("ref_invalida", f"{ref} no es de la puerta {self.puerta}")
            n = int(ref[len(prefijo):])
            clave = self._por_n.get(n)
            dato = self._por_dir.get(clave) if clave is not None else None
            if dato is not None and dato[0] == n and _valido(dato[1]):
                return dato[1], "ref"
            if dato is not None and dato[2]:
                it = self._por_ruta(dato[2])
                if it is not None:
                    return it, "ruta"
            raise ErrorSonda("ref_vencida", "pida una instantánea nueva")
        if ruta:
            it = self._por_ruta(ruta)
            if it is None:
                raise ErrorSonda("no_encontrado", f"ruta {ruta}")
            return it, "ruta"
        if objectName:
            for it in arbol.items(self.raiz):
                if it.objectName() == objectName and self._visible(it):
                    return it, "objectName"
            raise ErrorSonda("no_encontrado", f"objectName {objectName}")
        raise ErrorSonda("argumentos", "falta ref, objectName o ruta")

    def _texto_propio(self, it):
        t = it.property("text")
        if isinstance(t, str) and t.strip():
            return t
        return None

    def _textos_de(self, it, limite=4):
        textos = []
        for x in arbol.items(it):
            if x is it or not x.isVisible():
                continue
            t = self._texto_propio(x)
            if t:
                textos.append(t)
                if len(textos) >= limite:
                    break
        return " · ".join(textos)

    def _texto_unidad(self, it):
        t = self._texto_propio(it)
        if t:
            return t
        t = self._textos_de(it)
        if t:
            return t
        p = it.parentItem()
        if p is not None and p.width() * p.height() <= 4 * max(1.0, it.width() * it.height()):
            return self._textos_de(p)
        return ""

    def _prohibido(self, *items):
        """SUI-L3: objectName, texto o nombre accesible del ítem o de sus 3
        ancestros, o el texto de su unidad (descendientes), contiene un
        término de arbol.PROHIBIDOS_SONDA (sin tildes, espacios ni guiones
        bajos; también en inglés)."""
        for it in items:
            if it is None:
                continue
            x, nivel = it, 0
            while x is not None and nivel <= 3:
                for valor in (x.objectName(), x.property("text"), _accesible(x, "name")):
                    if isinstance(valor, str) and valor and arbol.termino_prohibido(valor):
                        return f"{NO_ACCIONADO}: {valor}"
                x, nivel = x.parentItem(), nivel + 1
            unidad = self._texto_unidad(it)
            if unidad and arbol.termino_prohibido(unidad):
                return f"{NO_ACCIONADO}: {_texto_corto(unidad)}"
        return None

    def _nodo(self, it, receptores=None, con_ruta=False):
        n = {"ref": self._ref(it), "t": _tipo(it)}
        on = it.objectName()
        if on:
            n["on"] = on
        else:
            x = it.parentItem()
            while x is not None and x != self.raiz and not x.objectName():
                x = x.parentItem()
            if x is not None and x != self.raiz:
                n["ctx"] = x.objectName()
        interactivo = arbol.acepta_toques(it)
        tx = self._texto_unidad(it) if interactivo else (self._texto_propio(it) or "")
        if tx:
            n["tx"] = _texto_corto(tx)
        # rol y nombre del control: del propio ítem o, en una zona táctil sin
        # ellos, de su padre o abuelo (la raíz del componente)
        fuente = it
        if interactivo and not _rol(it):
            x = it.parentItem()
            for _ in range(2):
                if x is None or x == self.raiz:
                    break
                if _rol(x):
                    fuente = x
                    break
                x = x.parentItem()
        rol = _rol(fuente)
        if rol:
            n["rol"] = rol
        nom = _accesible(fuente, "name")
        if isinstance(nom, str) and nom:
            n["nom"] = _texto_corto(nom)
        des = _accesible(fuente, "description")
        if isinstance(des, str) and des:
            n["des"] = _texto_corto(des)
        if rol and _accesible(fuente, "checkable"):
            n["chk"] = bool(_accesible(fuente, "checked"))
        n["r"] = arbol.rectangulo(it)
        if not it.isEnabled():
            n["en"] = 0
        for prop in ("checked", "value", "currentIndex"):
            v = it.property(prop)
            if isinstance(v, (bool, int, float)):
                n.setdefault("val", {})[prop] = _jsonable(v)
        if interactivo:
            n["i"] = 1
            if receptores is not None:
                x, y = arbol.centro(it)
                r = self._receptor_en(receptores, x, y)
                if r is not None and not arbol.relacionados(it, r):
                    n["desv"] = f"{_tipo(r)}:{r.objectName()}"
        if con_ruta:
            n["ruta"] = self._ruta(it)
        return n

    def _candidatos(self):
        """Ítems que pueden recibir un toque, en orden de pintado, con su
        rectángulo recortado por el clip de sus ancestros."""
        a, h = self._dim()
        lista = []

        def rec(it, recorte):
            hijos = sorted(it.childItems(), key=lambda c: c.z())
            for c in hijos:
                if not c.isVisible() or c.opacity() <= 0.01 or not c.isEnabled():
                    continue
                if not arbol.habilitado(c):
                    rec(c, recorte)       # una MouseArea apagada no recibe, sus hijos sí
                    continue
                x0, y0, w, hh = arbol.rectangulo(c)
                rect = (x0, y0, x0 + w, y0 + hh)
                propio = (max(rect[0], recorte[0]), max(rect[1], recorte[1]),
                          min(rect[2], recorte[2]), min(rect[3], recorte[3]))
                if not arbol.es_texto(c) and (c.acceptedMouseButtons() != Qt.NoButton
                                              or arbol.manejadores(c)):
                    lista.append((c, propio))
                rec(c, propio if c.clip() else recorte)
        rec(self.raiz, (0, 0, a, h))
        return lista

    @staticmethod
    def _receptor_en(candidatos, x, y):
        for it, (x0, y0, x1, y1) in reversed(candidatos):
            if x0 <= x <= x1 and y0 <= y <= y1:
                return it
        return None

    def _receptor(self, x, y):
        return arbol.receptor(self.raiz, x, y, con_manejadores=True)

    def _accionable(self, it):
        if not self._visible(it):
            raise ErrorSonda("no_visible", self._ruta(it) or _tipo(it))
        motivo = self._prohibido(it)
        if motivo:
            raise ErrorSonda("prohibido", motivo)
        x, y = arbol.centro(it)
        r = self._receptor(x, y)
        if r is not None:
            motivo = self._prohibido(r)
            if motivo:
                raise ErrorSonda("prohibido", motivo)
        desv = None
        if r is None:
            desv = "ningún ítem acepta el toque en el centro"
        elif not arbol.relacionados(it, r):
            desv = (f"toque_desviado: el centro lo recibe {_tipo(r)}:{r.objectName()} "
                    f"(padre {r.parentItem().objectName() if r.parentItem() else ''})")
        return x, y, desv

    # ── operaciones ─────────────────────────────────────────────────────────

    def op_ping(self):
        import os
        return {"puerta": self.puerta, "pid": os.getpid(), "w": self.v.width(), "h": self.v.height()}

    def op_ventanas(self):
        from PySide6.QtGui import QGuiApplication
        return [{"titulo": w.title(), "clase": w.metaObject().className(), "visible": w.isVisible(),
                 "r": [w.x(), w.y(), w.width(), w.height()], "sondeada": w is self.v}
                for w in QGuiApplication.topLevelWindows()]

    def op_instantanea(self, raiz=None, solo_interactivos=True, profundidad=None, tope=TOPE_NODOS,
                       con_ruta=False):
        base = self.raiz
        if raiz:
            base, _ = (self._resolver(ref=raiz) if str(raiz).startswith(f"p{self.puerta}e")
                       else self._resolver(objectName=raiz))
        tope = max(1, min(int(tope), 2000))
        receptores = self._candidatos()
        nodos, truncado = [], False
        pila = [(base, 0)]
        while pila:
            it, nivel = pila.pop()
            if not it.isVisible() or it.opacity() <= 0.01:
                continue
            incluir = it is not self.raiz and self._visible(it) and (
                not solo_interactivos or arbol.acepta_toques(it))
            if incluir and not solo_interactivos:
                incluir = bool(it.objectName() or self._texto_propio(it) or arbol.acepta_toques(it)
                               or _rol(it))
            if incluir:
                if len(nodos) >= tope:
                    truncado = True
                    break
                nodo = self._nodo(it, receptores, con_ruta)
                if not solo_interactivos:
                    nodo["d"] = nivel
                nodos.append(nodo)
            if profundidad is not None and nivel >= int(profundidad):
                continue
            hijos = sorted(it.childItems(), key=lambda h: h.z())
            for h in reversed(hijos):
                pila.append((h, nivel + 1))
        r = {"puerta": self.puerta, "w": self.v.width(), "h": self.v.height(), "n": len(nodos),
             "nodos": nodos}
        if truncado:
            r["truncado"] = True
        return r

    def op_buscar(self, objectName=None, texto=None, rol=None, nombre=None, prefijo=None,
                  con_ruta=True):
        if not any((objectName, texto, rol, nombre, prefijo)):
            raise ErrorSonda("argumentos", "falta objectName, texto, rol, nombre o prefijo")
        hallados = []
        for it in arbol.items(self.raiz):
            if it is self.raiz or not self._visible(it):
                continue
            on = it.objectName()
            if objectName is not None and on != objectName:
                continue
            if prefijo is not None and not on.startswith(prefijo):
                continue
            if texto is not None:
                t = it.property("text")
                if not isinstance(t, str) or str(texto).lower() not in t.lower():
                    continue
            if rol is not None and (_rol(it) or "").lower() != str(rol).lower():
                continue
            if nombre is not None:
                nom = _accesible(it, "name")
                if not isinstance(nom, str) or str(nombre).lower() not in nom.lower():
                    continue
            hallados.append(it)
            if len(hallados) >= TOPE_BUSCAR:
                break
        receptores = self._candidatos()
        return [self._nodo(it, receptores, con_ruta) for it in hallados]

    def op_leer(self, ref=None, propiedad="text", objectName=None, ruta=None):
        it, via = self._resolver(ref, objectName, ruta)
        if str(propiedad).startswith("Accessible."):
            valor = _accesible(it, str(propiedad).split(".", 1)[1])
        else:
            valor = it.property(str(propiedad))
        return {"ref": self._ref(it), "propiedad": propiedad, "valor": _jsonable(valor), "via": via}

    def op_tocar(self, ref=None, objectName=None, ruta=None):
        it, via = self._resolver(ref, objectName, ruta)
        x, y, desv = self._accionable(it)
        arbol.presionar_soltar(self.v, x, y)
        r = {"ref": self._ref(it) if _valido(it) else ref, "x": round(x), "y": round(y), "via": via}
        if desv:
            r["aviso"] = desv
        return r

    def op_tocar_en(self, x, y):
        x, y = float(x), float(y)
        a, h = self._dim()
        if not (0 <= x <= a and 0 <= y <= h):
            raise ErrorSonda("fuera_de_ventana", f"({x},{y})")
        r = self._receptor(x, y)
        if r is not None:
            motivo = self._prohibido(r)
            if motivo:
                raise ErrorSonda("prohibido", motivo)
        arbol.presionar_soltar(self.v, x, y)
        res = {"x": round(x), "y": round(y)}
        if r is None:
            res["aviso"] = "ningún ítem acepta el toque"
        else:
            res["receptor"] = f"{_tipo(r)}:{r.objectName()}"
        return res

    def op_arrastrar(self, dx, dy=0, ref=None, objectName=None, ruta=None, pasos=20, soltar=True):
        it, via = self._resolver(ref, objectName, ruta)
        x, y, desv = self._accionable(it)
        arbol.arrastrar(self.v, x, y, float(dx), float(dy), pasos=max(2, min(int(pasos), 200)),
                        soltar=bool(soltar))
        r = {"desde": [round(x), round(y)], "hasta": [round(x + float(dx)), round(y + float(dy))],
             "via": via}
        if desv:
            r["aviso"] = desv
        return r

    def op_dos_dedos(self, ref=None, objectName=None, ruta=None, sep0=120, sep1=360, eje="x",
                     dx=0, dy=0, pasos=12):
        it, via = self._resolver(ref, objectName, ruta)
        cx, cy, desv = self._accionable(it)
        s0, s1 = float(sep0) / 2, float(sep1) / 2
        if eje == "x":
            u = (1.0, 0.0)
        elif eje == "y":
            u = (0.0, 1.0)
        elif eje == "diag":
            u = (0.7071, 0.7071)
        else:
            raise ErrorSonda("argumentos", "eje debe ser x, y o diag")
        a0 = (cx - u[0] * s0, cy - u[1] * s0)
        b0 = (cx + u[0] * s0, cy + u[1] * s0)
        a1 = (cx - u[0] * s1 + float(dx), cy - u[1] * s1 + float(dy))
        b1 = (cx + u[0] * s1 + float(dx), cy + u[1] * s1 + float(dy))
        # revisión F (hallazgo 2): cada dedo apoya o suelta en un punto que
        # puede ser otro control (un toque sintetizado): los cuatro deben
        # estar en la ventana y ninguno sobre un control prohibido
        a, h = self._dim()
        for px, py in (a0, b0, a1, b1):
            if not (0 <= px <= a and 0 <= py <= h):
                raise ErrorSonda("fuera_de_ventana", f"({round(px)},{round(py)})")
            motivo = self._prohibido(self._receptor(px, py))
            if motivo:
                raise ErrorSonda("prohibido", motivo)
        arbol.pellizcar(self.v, a0, b0, a1, b1, pasos=max(2, min(int(pasos), 100)))
        r = {"a": [[round(v) for v in a0], [round(v) for v in a1]],
             "b": [[round(v) for v in b0], [round(v) for v in b1]], "via": via}
        if desv:
            r["aviso"] = desv
        return r

    def op_teclear(self, texto):
        a, h = self._dim()
        if not any(arbol.buscar_nombre(self.raiz, n, a, h) is not None
                   for n in ("tecladoAlfanumerico", "tecladoNumerico")):
            raise ErrorSonda("sin_teclado", "abra el teclado tocando el campo")
        notas = []

        def tocar(it):
            if it is None:
                return
            try:
                x, y, desv = self._accionable(it)
            except ErrorSonda as ex:
                notas.append(f"{ex.codigo}: {ex.detalle}")
                return
            if desv:
                notas.append(desv)
            arbol.presionar_soltar(self.v, x, y)
        arbol.teclear(self.raiz, str(texto), a, h, tocar, notas.append)
        return {"n": len(str(texto)), "notas": notas[:20]}

    def _condicion(self, objectName=None, texto=None, rol=None, nombre=None, prefijo=None):
        try:
            return bool(self.op_buscar(objectName, texto, rol, nombre, prefijo, con_ruta=False))
        except ErrorSonda:
            raise
        except Exception:  # noqa: BLE001
            return False

    def op_esperar(self, objectName=None, texto=None, rol=None, nombre=None, prefijo=None,
                   ausente=False, tope=10):
        if not any((objectName, texto, rol, nombre, prefijo)):
            raise ErrorSonda("argumentos", "falta objectName, texto, rol, nombre o prefijo")
        tope = max(0.1, min(float(tope), limites.TOPE_ESPERA_S))
        t0 = time.monotonic()
        while True:
            hay = self._condicion(objectName, texto, rol, nombre, prefijo)
            if hay != bool(ausente):
                return {"cumplida": True, "s": round(time.monotonic() - t0, 2)}
            if time.monotonic() - t0 >= tope:
                return {"cumplida": False, "s": round(time.monotonic() - t0, 2)}
            QTest.qWait(150)

    def op_captura(self, destino=None, nombre=None):
        carpeta = self.capturas_buzon if destino == "buzon" else self.capturas
        if carpeta is None:
            raise ErrorSonda("sin_carpeta", "la sesión no fijó carpeta de capturas")
        carpeta.mkdir(parents=True, exist_ok=True)
        base = "".join(c for c in str(nombre or "") if c.isalnum() or c in "-_")[:40]
        archivo = carpeta / f"p{self.puerta}_{datetime.now():%H%M%S_%f}{('_' + base) if base else ''}.png"
        QTest.qWait(200)
        if not self.v.grabWindow().save(str(archivo)):
            raise ErrorSonda("captura_fallida", str(archivo))
        return {"archivo": str(archivo)}

    def op_cobertura(self, maximo=40):
        """SUI-A3: ítems visibles que aceptan toques sin rol o sin nombre
        accesible (propio o de su padre/abuelo, como la instantánea)."""
        r = self.op_instantanea(tope=2000)
        faltan = [{k: n[k] for k in ("ref", "t", "on", "ctx", "tx", "r") if k in n}
                  for n in r["nodos"] if not (n.get("rol") and n.get("nom"))]
        total = r["n"]
        return {"interactivos": total, "sin_rol_o_nombre": len(faltan),
                "cobertura": round(1 - len(faltan) / total, 3) if total else 1.0,
                "faltan": faltan[:int(maximo)]}

    def op_avisos_qml(self, limpiar=True, maximo=50):
        lista = list(self.avisos)
        if limpiar:
            self.avisos.clear()
        return {"n": len(lista), "avisos": [str(a)[:300] for a in lista[-int(maximo):]]}
