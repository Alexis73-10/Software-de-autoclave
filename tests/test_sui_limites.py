# tests/test_sui_limites.py
#
# Sonda de interacción con la UI (SUI, 25-nov): límites obligatorios.
#   SUI-L1: se niega fuera de un worktree, congelado, con URL del backend no
#           local y con el modbus_link.json del worktree en otra IP.
#   SUI-L2: ningún módulo que atiende operaciones fija propiedades ni invoca
#           métodos (por AST).
#   SUI-L3: la lista de prohibidos incluye la del arnés RV más impresión y
#           cierre de fábrica.
#   SUI-L4: la sonda solo escucha en 127.0.0.1.
#   SUI-L6: nada de src/ ni de packaging/*.spec menciona la sonda.

import ast
import json
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
SONDA = RAIZ / "tools" / "sonda_ui"

from tools.sonda_ui import arbol, limites  # noqa: E402


def _worktree(tmp_path, ip="127.0.0.1"):
    (tmp_path / ".git").write_text("gitdir: X:/no/existe/.git/worktrees/w\n", encoding="utf-8")
    cfg = tmp_path / "src" / "autoclave" / "config"
    cfg.mkdir(parents=True)
    (cfg / "modbus_link.json").write_text(json.dumps({"ip": ip, "puerto": 15020}), encoding="utf-8")
    return tmp_path


def test_l1_acepta_worktree_local(tmp_path):
    limites.verificar(_worktree(tmp_path), entorno={}, congelado=False)


def test_l1_niega_fuera_de_worktree(tmp_path):
    (tmp_path / ".git").mkdir()       # repositorio principal: .git es carpeta
    with pytest.raises(limites.SondaRechazada, match="worktree"):
        limites.verificar(tmp_path, entorno={}, modbus=False, congelado=False)
    sin_git = tmp_path / "otro"
    sin_git.mkdir()
    with pytest.raises(limites.SondaRechazada, match="worktree"):
        limites.verificar(sin_git, entorno={}, modbus=False, congelado=False)


def test_l1_niega_congelado(tmp_path):
    with pytest.raises(limites.SondaRechazada, match="frozen"):
        limites.verificar(_worktree(tmp_path), entorno={}, congelado=True)


@pytest.mark.parametrize("url", ["http://192.168.3.7:8000", "http://10.0.0.5:8000",
                                 "http://localhost:8000", "http://equipo.local:8000",
                                 "http://0.0.0.0:8000"])
def test_l1_niega_url_no_local(tmp_path, url):
    with pytest.raises(limites.SondaRechazada, match="AUTOCLAVE_BACKEND_URL"):
        limites.verificar(_worktree(tmp_path), entorno={"AUTOCLAVE_BACKEND_URL": url}, congelado=False)


def test_l1_acepta_url_local(tmp_path):
    limites.verificar(_worktree(tmp_path), entorno={"AUTOCLAVE_BACKEND_URL": "http://127.0.0.1:8001"},
                      congelado=False)


@pytest.mark.parametrize("ip", ["192.168.3.7", "localhost", "10.1.1.1", None])
def test_l1_niega_modbus_no_local(tmp_path, ip):
    with pytest.raises(limites.SondaRechazada, match="modbus_link"):
        limites.verificar(_worktree(tmp_path, ip), entorno={}, congelado=False)


def test_l1_niega_modbus_ilegible(tmp_path):
    w = _worktree(tmp_path)
    limites.ruta_modbus(w).write_text("{no es json", encoding="utf-8")
    with pytest.raises(limites.SondaRechazada, match="ilegible"):
        limites.verificar(w, entorno={}, congelado=False)


def test_l1_preparar_datos_niega_fuera_de_worktree(tmp_path):
    from tools.sonda_ui import preparar_datos
    (tmp_path / ".git").mkdir()
    with pytest.raises(limites.SondaRechazada):
        preparar_datos.preparar(tmp_path)


def test_l4_sonda_solo_en_loopback():
    from tools.sonda_ui.sonda import Sonda
    for host in ("0.0.0.0", "192.168.3.10", "localhost", "::1"):
        with pytest.raises(limites.SondaRechazada):
            Sonda(1, None, "t", 0, host=host)


def test_token():
    t = limites.nuevo_token()
    assert len(t) == 32 and limites.token_valido(t, t)
    assert not limites.token_valido(t[:-1] + "x", t)
    assert not limites.token_valido(None, t)
    assert not limites.token_valido("", "")
    assert not limites.token_valido(t, None)


def test_l3_prohibidos():
    for p in ("apagar", "reiniciar", "restaurar", "configurarModulo", "redModulo", "respaldo",
              "instalacion", "fechaHora", "enviarCorreo", "botonEnviar"):
        assert p in arbol.PROHIBIDOS_RV and p in arbol.PROHIBIDOS
    for p in ("imprimir", "impresion", "cierreFabrica"):
        assert p in arbol.PROHIBIDOS


# ── SUI-L2 por AST ──────────────────────────────────────────────────────────

MODULOS_OPERACION = ("sonda.py", "arbol.py", "despachador.py", "cli.py", "mcp_server.py")
# escrituras permitidas: archivos y socket propios (bitácora, respuesta)
ESCRITURA_PERMITIDA = {"f", "wfile"}
LLAMADAS_PROHIBIDAS = {"setattr", "eval", "exec", "delattr"}
METODOS_PROHIBIDOS = {"invokeMethod", "invoke", "setProperty", "write", "reset", "clicked",
                      "toggle", "forceActiveFocus", "emit", "deleteLater", "destroy"}


def _receptor(nodo):
    v = nodo.func.value
    if isinstance(v, ast.Name):
        return v.id
    if isinstance(v, ast.Attribute):
        return v.attr
    return ""


def _infracciones(ruta):
    arbol_ast = ast.parse(ruta.read_text(encoding="utf-8"))
    malas = []
    for nodo in ast.walk(arbol_ast):
        if isinstance(nodo, ast.Call):
            if isinstance(nodo.func, ast.Name) and nodo.func.id in LLAMADAS_PROHIBIDAS:
                malas.append(f"{ruta.name}:{nodo.lineno} {nodo.func.id}()")
            if isinstance(nodo.func, ast.Attribute):
                nombre = nodo.func.attr
                rec = _receptor(nodo)
                if re.match(r"^set[A-Z]", nombre):
                    malas.append(f"{ruta.name}:{nodo.lineno} .{nombre}()")
                elif nombre in METODOS_PROHIBIDOS:
                    if nombre == "write" and rec in ESCRITURA_PERMITIDA:
                        continue
                    if nombre == "emit" and rec == "pedido":
                        continue      # señal interna de la propia sonda (hilo -> GUI)
                    malas.append(f"{ruta.name}:{nodo.lineno} {rec}.{nombre}()")
        if isinstance(nodo, ast.Attribute) and nodo.attr in ("QMetaObject",):
            malas.append(f"{ruta.name}:{nodo.lineno} QMetaObject")
        if isinstance(nodo, ast.Name) and nodo.id == "QMetaObject":
            malas.append(f"{ruta.name}:{nodo.lineno} QMetaObject")
    return malas


@pytest.mark.parametrize("modulo", MODULOS_OPERACION)
def test_l2_sin_escritura_de_propiedades_ni_invocacion(modulo):
    ruta = SONDA / modulo
    if not ruta.exists():
        pytest.skip(f"{modulo} aún no existe")
    assert _infracciones(ruta) == []


def test_l2_el_detector_ve_las_infracciones(tmp_path):
    f = tmp_path / "malo.py"
    f.write_text("it.setProperty('x', 1)\nQQmlProperty(it, 'x').write(2)\n"
                 "QMetaObject.invokeMethod(it, 'abrir')\nsetattr(it, 'x', 3)\nit.setVisible(False)\n",
                 encoding="utf-8")
    assert len(_infracciones(f)) >= 5


def test_l2_operaciones_de_la_sonda_son_las_de_sui04():
    from tools.sonda_ui.sonda import Sonda
    ops = sorted(n[3:] for n in dir(Sonda) if n.startswith("op_"))
    assert ops == sorted(["ping", "ventanas", "instantanea", "buscar", "leer", "tocar", "tocar_en",
                          "arrastrar", "dos_dedos", "teclear", "esperar", "captura", "avisos_qml",
                          "cobertura"])


# ── SUI-L6: fuera del producto ──────────────────────────────────────────────

def test_l6_src_y_specs_no_mencionan_la_sonda():
    malos = []
    for f in list((RAIZ / "src").rglob("*")) + list((RAIZ / "packaging").glob("*.spec")):
        if f.is_file() and f.suffix in (".py", ".qml", ".spec", ".json", ".yaml", ".js", ".mjs", ".txt"):
            if "sonda_ui" in f.read_text(encoding="utf-8", errors="ignore"):
                malos.append(str(f.relative_to(RAIZ)))
    assert malos == []
