# tests/test_sui_mcp.py
#
# Sonda de interacción con la UI (SUI, 25-nov): el servidor MCP expone las
# mismas funciones que la CLI (SUI-04/05), .mcp.json lo registra y la skill
# del repositorio existe.

import asyncio
import json
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]


def test_mcp_herramientas():
    pytest.importorskip("mcp")
    from tools.sonda_ui import mcp_server
    nombres = {t.name for t in asyncio.run(mcp_server.servidor.list_tools())}
    assert nombres == {"sesion_iniciar", "sesion_detener", "sesion_estado", "ventanas", "instantanea",
                       "buscar", "leer", "tocar", "tocar_en", "arrastrar", "dos_dedos", "teclear",
                       "esperar", "captura", "avisos_qml", "backend_status", "m31", "cobertura"}


def test_mcp_sin_sesion_responde_error():
    pytest.importorskip("mcp")
    from tools.sonda_ui import limites, mcp_server
    if (limites.leer_sesion(mcp_server.RAIZ) or {}).get("estado") == "lista":
        pytest.skip("hay una sesión abierta en este worktree")
    r = json.loads(mcp_server.tocar(ref="p1e1"))
    assert r["ok"] is False and r["error"] in ("sin_sesion", "rechazada", "excepcion")


def test_mcp_json_y_skill():
    cfg = json.loads((RAIZ / ".mcp.json").read_text(encoding="utf-8"))
    assert cfg["mcpServers"]["sonda-ui"]["args"] == ["tools/sonda_ui/mcp_server.py"]
    skill = (RAIZ / ".claude" / "skills" / "sonda-ui" / "SKILL.md").read_text(encoding="utf-8")
    assert skill.startswith("---\nname: sonda-ui\n")
    for clave in ("instantanea", "refresca", "prohibido", "worktree"):
        assert clave in skill.lower()


def test_dependencia_mcp_fuera_del_producto():
    req = (RAIZ / "tools" / "sonda_ui" / "requirements-dev.txt").read_text(encoding="utf-8")
    assert "mcp" in req
    for f in [RAIZ / "pyproject.toml", *RAIZ.glob("requirements*.txt"), *RAIZ.glob("*.lock")]:
        if f.exists():
            texto = f.read_text(encoding="utf-8", errors="ignore").lower()
            assert "\nmcp" not in texto and '"mcp' not in texto, f.name
