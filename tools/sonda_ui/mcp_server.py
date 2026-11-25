# tools/sonda_ui/mcp_server.py
#
# Sonda de interacción con la UI (SUI, 25-nov): servidor MCP (SDK oficial
# `mcp` 2.x, MCPServer, transporte stdio) para Claude Code. Mismas funciones
# que la CLI (SUI-04/05), por el mismo despachador. Dependencia solo de
# desarrollo (tools/sonda_ui/requirements-dev.txt): fuera del lock del
# producto y de la lista SOUP (SUI-L6). Registrado en .mcp.json.
#
#   python tools/sonda_ui/mcp_server.py
#
# Las respuestas son JSON compacto. Refs como p1e37 (puerta 1, ítem 37);
# estables mientras el ítem viva.

import json
import subprocess
import sys
import uuid
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
for _p in (str(RAIZ / "src"), str(RAIZ)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from mcp.server.mcpserver import MCPServer  # noqa: E402

from tools.sonda_ui import despachador, limites  # noqa: E402

servidor = MCPServer(
    name="sonda-ui",
    instructions=("Opera las dos pantallas QML del autoclave como un operador (toques, arrastres, "
                  "teclado en pantalla). Inicie con sesion_iniciar. Prefiera instantanea y buscar a "
                  "captura; pida una instantánea nueva tras cada acción. Nunca fija propiedades."))


def _j(datos) -> str:
    return json.dumps(datos, ensure_ascii=False, separators=(",", ":"))


def _op(op, **args) -> str:
    args = {k: v for k, v in args.items() if v is not None}
    sesion = limites.leer_sesion(RAIZ) or {}
    return _j(despachador.despachar({"id": uuid.uuid4().hex[:12], "token": sesion.get("token", ""),
                                     "op": op, "args": args}, raiz=RAIZ, origen="mcp"))


def _sesion(*argv) -> str:
    p = subprocess.run([sys.executable, str(RAIZ / "tools" / "sonda_ui" / "sesion.py"), *argv],
                       cwd=str(RAIZ), capture_output=True, text=True, encoding="utf-8", timeout=300)
    salida = (p.stdout or "").strip().splitlines()
    return salida[-1] if salida else _j({"ok": False, "error": (p.stderr or "")[-400:]})


@servidor.tool(description="Inicia backend simulado + puerta 1 + puerta 2 (offscreen).")
def sesion_iniciar(visible: bool = False, escala: float = 0.4) -> str:
    argv = ["iniciar"] + (["--visible", "--escala", str(escala)] if visible else [])
    return _sesion(*argv)


@servidor.tool(description="Detiene la sesión y restaura el worktree.")
def sesion_detener() -> str:
    return _sesion("detener")


@servidor.tool(description="Estado de la sesión, sondas y backend.")
def sesion_estado() -> str:
    return _op("sesion_estado")


@servidor.tool(description="Ventanas de la puerta.")
def ventanas(puerta: int) -> str:
    return _op("ventanas", puerta=puerta)


@servidor.tool(description="Árbol de la puerta: lista plana con ref, tipo, objectName, texto, rol, "
                           "rect. raiz: ref u objectName.")
def instantanea(puerta: int, raiz: str | None = None, solo_interactivos: bool = True,
                profundidad: int | None = None, tope: int = 250) -> str:
    return _op("instantanea", puerta=puerta, raiz=raiz, solo_interactivos=solo_interactivos,
               profundidad=profundidad, tope=tope)


@servidor.tool(description="Busca ítems visibles por objectName, texto, rol, nombre accesible o prefijo.")
def buscar(puerta: int, objectName: str | None = None, texto: str | None = None, rol: str | None = None,
           nombre: str | None = None, prefijo: str | None = None) -> str:
    return _op("buscar", puerta=puerta, objectName=objectName, texto=texto, rol=rol, nombre=nombre,
               prefijo=prefijo)


@servidor.tool(description="Lee una propiedad (solo lectura; Accessible.x también).")
def leer(ref: str, propiedad: str = "text") -> str:
    return _op("leer", ref=ref, propiedad=propiedad)


@servidor.tool(description="Toca el centro del ítem.")
def tocar(ref: str | None = None, puerta: int | None = None, objectName: str | None = None) -> str:
    return _op("tocar", ref=ref, puerta=puerta, objectName=objectName)


@servidor.tool(description="Toca en coordenadas de la ventana (1200x1920 lógicos).")
def tocar_en(puerta: int, x: float, y: float) -> str:
    return _op("tocar_en", puerta=puerta, x=x, y=y)


@servidor.tool(description="Arrastra desde el centro del ítem dx, dy píxeles.")
def arrastrar(ref: str, dx: float, dy: float = 0, pasos: int = 20) -> str:
    return _op("arrastrar", ref=ref, dx=dx, dy=dy, pasos=pasos)


@servidor.tool(description="Pellizco de dos dedos en el centro: separación sep0 -> sep1, eje x|y|diag.")
def dos_dedos(ref: str, sep0: float = 120, sep1: float = 360, eje: str = "x", dx: float = 0,
              dy: float = 0) -> str:
    return _op("dos_dedos", ref=ref, sep0=sep0, sep1=sep1, eje=eje, dx=dx, dy=dy)


@servidor.tool(description="Escribe tocando el teclado en pantalla (ábralo antes tocando el campo).")
def teclear(puerta: int, texto: str) -> str:
    return _op("teclear", puerta=puerta, texto=texto)


@servidor.tool(description="Espera (tope <= 30 s) un ítem visible (o ausente), o un campo de /status "
                           "con campo+igual.")
def esperar(puerta: int | None = None, objectName: str | None = None, texto: str | None = None,
            ausente: bool = False, campo: str | None = None, igual: str | None = None,
            tope: float = 10) -> str:
    if campo:
        return _op("esperar", campo=campo, igual=igual, tope=tope)
    return _op("esperar", puerta=puerta, objectName=objectName, texto=texto, ausente=ausente, tope=tope)


@servidor.tool(description="Captura PNG de la puerta (apoyo; prefiera instantanea). Devuelve la ruta.")
def captura(puerta: int) -> str:
    return _op("captura", puerta=puerta)


@servidor.tool(description="Avisos del motor QML desde la última consulta.")
def avisos_qml(puerta: int) -> str:
    return _op("avisos_qml", puerta=puerta)


@servidor.tool(description="Accesibilidad: ítems interactivos visibles sin rol o nombre.")
def cobertura(puerta: int) -> str:
    return _op("cobertura", puerta=puerta)


@servidor.tool(description="Campos principales de GET /status del backend.")
def backend_status(completo: bool = False) -> str:
    return _op("backend_status", completo=completo)


@servidor.tool(description="M31 simulado: tipo di|ai|rtd, canal (DI/AI 1-16, RTD 1-6); valor, o kpa "
                           "(ai) o celsius (rtd).")
def m31(tipo: str, canal: int, valor: float | None = None, kpa: float | None = None,
        celsius: float | None = None) -> str:
    return _op("m31", tipo=tipo, canal=canal, valor=valor, kpa=kpa, celsius=celsius)


if __name__ == "__main__":
    servidor.run("stdio")
