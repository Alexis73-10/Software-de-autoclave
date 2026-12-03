"""ACT (2-dic): el instalador se niega durante un ciclo, y no se inicia un
ciclo con un instalador abierto.

- tools/instalador/act_ciclo.iss (incluido en autoclave.iss): se compila con
  ISCC en un Setup mínimo y se ejecuta en silencio contra un backend falso.
- core/runtime/actualizacion.setup_en_ejecucion: lo usa POST /cycle/start.
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from autoclave.core.runtime import actualizacion as act

RAIZ = Path(__file__).resolve().parents[1]
ISS = RAIZ / "tools" / "instalador" / "autoclave.iss"
ACT_ISS = RAIZ / "tools" / "instalador" / "act_ciclo.iss"
ISCC = Path(os.environ.get("AUTOCLAVE_ISCC") or
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe")


# ── backend ─────────────────────────────────────────────────────────────────

def test_setup_en_ejecucion_por_nombre_de_proceso():
    assert act.setup_en_ejecucion(["explorer.exe", "Autoclave_Setup_1.0.0-beta.11.exe"])
    assert act.setup_en_ejecucion(["AUTOCLAVE_SETUP_1.0.0.tmp"])      # proceso interno de Inno
    assert not act.setup_en_ejecucion(["Autoclave.exe", "unins000.exe", "setup.exe"])
    assert not act.setup_en_ejecucion([])


def test_setup_en_ejecucion_falla_cerrada(monkeypatch):
    import psutil

    def romper(*a, **k):
        raise RuntimeError("sin procesos")
    monkeypatch.setattr(psutil, "process_iter", romper)
    assert act.setup_en_ejecucion() is True


def test_inicio_de_ciclo_mira_tambien_el_instalador_abierto(monkeypatch, tmp_path):
    from unittest.mock import MagicMock
    from tests.helpers.backend_doble import cargar_servidor, modulo_backend
    import autoclave.utils.paths as paths
    cargar_servidor(MagicMock())
    rutas_ciclo = modulo_backend("rutas.ciclo")
    monkeypatch.setattr(paths, "app_root", lambda: tmp_path)
    monkeypatch.setattr(act, "setup_en_ejecucion", lambda: True)
    assert rutas_ciclo._setup_de_actualizacion_abierto() is True
    monkeypatch.setattr(act, "setup_en_ejecucion", lambda: False)
    assert rutas_ciclo._setup_de_actualizacion_abierto() is False


# ── instalador: código y textos ─────────────────────────────────────────────

def _texto_iss() -> str:
    return ISS.read_text(encoding="utf-8-sig")


def _funcion(texto: str, firma: str) -> str:
    i = texto.index(firma)
    return texto[i:texto.index("\nend;", i)]


def test_el_instalador_comprueba_el_ciclo_en_los_tres_momentos():
    t = _texto_iss()
    codigo = t[t.index("[Code]"):]
    assert codigo.index('#include "act_ciclo.iss"') < codigo.index("function InitializeSetup")
    for firma in ("function InitializeSetup: Boolean;",
                  "function PrepareToInstall(var NeedsRestart: Boolean): String;",
                  "function NextButtonClick(CurPageID: Integer): Boolean;"):
        cuerpo = _funcion(t, firma)
        assert "MotivoCicloEnCurso" in cuerpo, firma
    # en InitializeSetup y PrepareToInstall, antes que cualquier otra cosa
    for firma in ("function InitializeSetup: Boolean;",
                  "function PrepareToInstall(var NeedsRestart: Boolean): String;"):
        cuerpo = _funcion(t, firma)
        cuerpo = cuerpo[cuerpo.index("begin"):]
        assert re.search(r"begin\s+(Result := True;\s+)?(//[^\n]*\n\s*)*(MotivoCiclo|Result) := "
                         r"MotivoCicloEnCurso;", cuerpo), firma
    assert "CurPageID = wpPreparing" in _funcion(t, "function NextButtonClick(CurPageID: Integer): Boolean;")


def test_textos_del_instalador_en_los_dos_idiomas():
    t = _texto_iss()
    for clave in ("CicloEnCurso", "CicloNoVerificable"):
        for idioma in ("es", "en"):
            assert re.search(rf"^{idioma}\.{clave}=.+$", t, re.MULTILINE), (idioma, clave)


# ── instalador: compilado y ejecutado de verdad ─────────────────────────────

class _Backend:
    def __init__(self):
        self.codigo, self.cuerpo = 200, "{}"
        dueno = self

        class Manejador(BaseHTTPRequestHandler):
            def do_GET(self):
                datos = dueno.cuerpo.encode()
                self.send_response(dueno.codigo)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(datos)))
                self.end_headers()
                self.wfile.write(datos)

            def log_message(self, *a):
                pass

        self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self.puerto = self.servidor.server_address[1]
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()

    def cerrar(self):
        self.servidor.shutdown()
        self.servidor.server_close()


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _compilar(tmp: Path, url: str, nombre: str) -> Path:
    mensajes = "\n".join(l for l in _texto_iss().splitlines()
                         if re.match(r"^(es|en)\.(CicloEnCurso|CicloNoVerificable)=", l))
    iss = tmp / f"{nombre}.iss"
    iss.write_text(f"""#define UrlEstadoAutoclave "{url}"
[Setup]
AppName=PruebaACT
AppVersion=1
DefaultDirName={{tmp}}\\prueba_act
OutputDir={tmp}
OutputBaseFilename={nombre}
PrivilegesRequired=lowest
Uninstallable=no
DisableReadyPage=yes
[Languages]
Name: "es"; MessagesFile: "compiler:Languages\\Spanish.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"
[CustomMessages]
{mensajes}
[Code]
#include "{ACT_ISS}"

function InitializeSetup: Boolean;
begin
  SaveStringToFile(ExpandConstant('{{param:SALIDA}}'), 'R:' + MotivoCicloEnCurso, False);
  Result := False;
end;
""", encoding="utf-8-sig")
    r = subprocess.run([str(ISCC), "/Q", str(iss)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return tmp / f"{nombre}.exe"


def _correr(setup: Path, tmp: Path) -> str:
    salida = tmp / "salida.txt"
    salida.unlink(missing_ok=True)
    subprocess.run([str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", f"/SALIDA={salida}"],
                   timeout=60)
    return salida.read_text(encoding="cp1252")[2:]      # SaveStringToFile escribe en ANSI


@pytest.fixture(scope="module")
def setups(tmp_path_factory):
    if sys.platform != "win32" or not ISCC.is_file():
        pytest.skip("hace falta ISCC.exe de Inno Setup 6 (Windows)")
    tmp = tmp_path_factory.mktemp("act_setup")
    backend = _Backend()
    con = _compilar(tmp, f"http://127.0.0.1:{backend.puerto}/status", "con_backend")
    sin = _compilar(tmp, f"http://127.0.0.1:{_puerto_libre()}/status", "sin_backend")
    yield backend, con, sin, tmp
    backend.cerrar()


def test_sin_autoclave_abierto_se_instala(setups):
    _b, _con, sin, tmp = setups
    assert _correr(sin, tmp) == ""


@pytest.mark.parametrize("codigo,cuerpo,niega", [
    (200, json.dumps({"machine_state": "CICLO", "fase_ciclo": "ESTERILIZACION"}), "ciclo"),
    (200, '{\n  "machine_state" : "CICLO"\n}', "ciclo"),                  # con espacios
    (200, json.dumps({"machine_state": "PREPARADO"}), ""),
    (200, json.dumps({"machine_state": "FALLA"}), ""),
    (503, json.dumps({"detail": "Arranque en curso", "codigo": "arranque_en_curso"}), ""),
    (503, json.dumps({"detail": "Arranque fallido", "codigo": "arranque_fallido"}), ""),
    (503, json.dumps({"detail": "otro"}), "verificar"),
    (500, "error", "verificar"),
    (200, json.dumps({"otra": 1}), "verificar"),
])
def test_el_instalador_se_niega_durante_un_ciclo(setups, codigo, cuerpo, niega):
    backend, con, _sin, tmp = setups
    backend.codigo, backend.cuerpo = codigo, cuerpo
    motivo = _correr(con, tmp)
    if niega == "ciclo":
        assert "ciclo de esterilización en curso" in motivo
    elif niega == "verificar":
        assert "no se pudo comprobar" in motivo
    else:
        assert motivo == ""
