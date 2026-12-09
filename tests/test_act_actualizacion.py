"""ACT (2-dic): actualización del software desde la USB.

core/runtime/actualizacion.py (versiones, sumas, candidatos, copia, pedido,
proceso de espera, bitácora del arranque siguiente), el lanzador
(exe_unico.lanzar_actualizacion), la vigilancia del código de salida y la ruta
/system/update. Ninguna prueba abre un Setup ni reinicia nada de verdad."""

import base64
import hashlib
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from autoclave.backend import reinicio
from autoclave.core.runtime import actualizacion as act
from autoclave.state_machine.machine.enum_global import GlobalState
from tests.helpers.backend_doble import cabecera, cargar_servidor, modulo_backend


def _sha(datos: bytes) -> str:
    return hashlib.sha256(datos).hexdigest()


# Clave de PRUEBA (la real de Especifika está en especifika_secretos, nunca aquí)
from cryptography.hazmat.primitives import serialization as _ser  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402
from autoclave.core.runtime import firma_actualizacion as firma  # noqa: E402

_PRIVADA = Ed25519PrivateKey.generate()
_PUBLICA = _PRIVADA.public_key().public_bytes(_ser.Encoding.Raw, _ser.PublicFormat.Raw)


@pytest.fixture(autouse=True)
def _clave_de_prueba(monkeypatch):
    monkeypatch.setattr(firma, "CLAVE_PUBLICA_HEX", _PUBLICA.hex())
    # Las pruebas instalan la beta.11 sobre la beta.10: la versión instalada
    # se fija aquí para que no dependa de la versión real del programa (con la
    # beta.12 el lanzador las rechazaba por «versión anterior»). La que
    # necesita otra la vuelve a fijar.
    from autoclave import exe_unico
    monkeypatch.setattr(exe_unico, "_version_instalada", lambda: "1.0.0-beta.10")


def _firmar(carpeta: Path, privada=None) -> None:
    mensaje = (Path(carpeta) / act.ARCHIVO_SUMAS).read_bytes()
    sello = (privada or _PRIVADA).sign(mensaje)
    (Path(carpeta) / firma.ARCHIVO_FIRMA).write_text(base64.b64encode(sello).decode() + "\n")


def _usb(tmp_path, version="1.0.0-beta.11", contenido=b"setup nuevo", con_suma=True,
         suma=None, firmar=True) -> tuple[Path, str]:
    usb = tmp_path / "usb"
    usb.mkdir(exist_ok=True)
    nombre = f"Autoclave_Setup_{version}.exe"
    (usb / nombre).write_bytes(contenido)
    if con_suma:
        (usb / act.ARCHIVO_SUMAS).write_text(f"{suma or _sha(contenido)} *{nombre}\n",
                                             encoding="utf-8")
        if firmar:
            _firmar(usb)
    return usb, nombre


# ── versiones y nombres ─────────────────────────────────────────────────────

@pytest.mark.parametrize("a,b,esperado", [
    ("1.0.0-beta.11", "1.0.0-beta.10", "nueva"),
    ("1.0.0-beta.10", "1.0.0-beta.10", "igual"),
    ("1.0.0-beta.9", "1.0.0-beta.10", "anterior"),
    ("1.0.0-rc.1", "1.0.0-beta.99", "nueva"),
    ("1.0.0", "1.0.0-rc.3", "nueva"),
    ("1.0.0-alpha.30", "1.0.0-beta.1", "anterior"),
    ("1.0.1-alpha.1", "1.0.0", "nueva"),
])
def test_relacion_de_versiones(a, b, esperado):
    assert act.relacion(a, b) == esperado


@pytest.mark.parametrize("nombre,version", [
    ("Autoclave_Setup_1.0.0-beta.10.exe", "1.0.0-beta.10"),
    ("autoclave_setup_1.0.0.EXE", "1.0.0"),
    ("Autoclave_Setup_1.0.0-gamma.1.exe", None),
    ("Autoclave_Setup_1.0.0-beta.10.exe.txt", None),
    ("Otro_Setup_1.0.0.exe", None),
    ("", None),
])
def test_version_de_nombre(nombre, version):
    assert act.version_de_nombre(nombre) == version


def test_leer_sumas_formato_de_la_entrega_y_ambiguos():
    a, b = "a" * 64, "b" * 64
    texto = (f"\ufeff{a} *Autoclave_Setup_1.0.0-beta.10.exe\n"
             f"{b}  carpeta/Otro.exe\n"
             "basura\n"
             f"{a} *Dup.exe\n{b} *Dup.exe\n")
    sumas = act.leer_sumas(texto)
    assert sumas == {"autoclave_setup_1.0.0-beta.10.exe": a, "otro.exe": b}


# ── candidatos en la USB ────────────────────────────────────────────────────

def test_candidatos_en_la_raiz_con_su_estado(tmp_path):
    usb, nuevo = _usb(tmp_path, "1.0.0-beta.11")
    (usb / "Autoclave_Setup_1.0.0-beta.9.exe").write_bytes(b"viejo")
    (usb / "Autoclave_Setup_1.0.0-beta.12.exe").write_bytes(b"sin suma")
    (usb / "sub").mkdir()
    (usb / "sub" / "Autoclave_Setup_2.0.0.exe").write_bytes(b"en subcarpeta")
    lista = act.candidatos_en(usb, "1.0.0-beta.10")
    assert [(c["version"], c["relacion"], c["motivo"]) for c in lista] == [
        ("1.0.0-beta.12", "nueva", "sin_suma"),
        ("1.0.0-beta.11", "nueva", None),
        ("1.0.0-beta.9", "anterior", "version_anterior"),
    ]


def test_candidatos_sin_usb_legible_no_lanza(tmp_path):
    assert act.candidatos_en(tmp_path / "no_existe", "1.0.0") == []


def test_validar_candidato(tmp_path):
    usb, nombre = _usb(tmp_path)
    ruta, version, suma = act.validar_candidato(usb, nombre, "1.0.0-beta.10")
    assert ruta == usb / nombre and version == "1.0.0-beta.11" and suma == _sha(b"setup nuevo")
    for archivo, codigo in (("..\\x.exe", "archivo_invalido"), ("a/b.exe", "archivo_invalido"),
                            ("nada.exe", "archivo_invalido"),
                            ("Autoclave_Setup_1.0.0-beta.20.exe", "archivo_no_encontrado")):
        with pytest.raises(act.ErrorActualizacion) as e:
            act.validar_candidato(usb, archivo, "1.0.0-beta.10")
        assert e.value.codigo == codigo
    with pytest.raises(act.ErrorActualizacion) as e:
        act.validar_candidato(usb, nombre, "1.0.0-beta.12")
    assert e.value.codigo == "version_anterior"
    (usb / act.ARCHIVO_SUMAS).unlink()
    with pytest.raises(act.ErrorActualizacion) as e:
        act.validar_candidato(usb, nombre, "1.0.0-beta.10")
    assert e.value.codigo == "sin_suma"


# ── copia local ─────────────────────────────────────────────────────────────

def test_preparar_copia_verifica_antes_y_despues(tmp_path):
    usb, nombre = _usb(tmp_path)
    destino = tmp_path / "copia"
    destino.mkdir()
    (destino / "Autoclave_Setup_1.0.0-beta.3.exe").write_bytes(b"de antes")
    copia = act.preparar_copia(usb / nombre, _sha(b"setup nuevo"), destino)
    assert copia == destino / nombre and copia.read_bytes() == b"setup nuevo"
    assert sorted(p.name for p in destino.iterdir()) == sorted(
        [nombre, act.ARCHIVO_SUMAS, firma.ARCHIVO_FIRMA])   # sin restos


def test_preparar_copia_suma_distinta_no_copia(tmp_path):
    usb, nombre = _usb(tmp_path)
    with pytest.raises(act.ErrorActualizacion) as e:
        act.preparar_copia(usb / nombre, "0" * 64, tmp_path / "copia")
    assert e.value.codigo == "suma_no_coincide"
    assert not (tmp_path / "copia" / nombre).exists()


def test_preparar_copia_sin_espacio(tmp_path):
    usb, nombre = _usb(tmp_path)
    with pytest.raises(act.ErrorActualizacion) as e:
        act.preparar_copia(usb / nombre, _sha(b"setup nuevo"), tmp_path / "copia",
                           espacio_libre=lambda _p: 10)
    assert e.value.codigo == "sin_espacio"


def test_la_copia_va_fuera_de_la_carpeta_de_datos():
    # la «Instalación limpia» del Setup aparta la carpeta de datos entera
    assert act.carpeta_copia().name == act.SUBCARPETA_COPIA
    assert "datos" not in act.carpeta_copia().parts


# ── pedido y resultado ──────────────────────────────────────────────────────

def _pedido(tmp_path):
    setup = tmp_path / "copia" / "Autoclave_Setup_1.0.0-beta.11.exe"
    return act.escribir_pedido(tmp_path / "data", setup, "A" * 64, "1.0.0-beta.11",
                               "1.0.0-beta.10", "ing1")


def test_el_pedido_se_toma_una_sola_vez(tmp_path):
    p = _pedido(tmp_path)
    assert p["sha256"] == "a" * 64
    tomado = act.tomar_pedido(tmp_path / "data")
    assert tomado["version_nueva"] == "1.0.0-beta.11"
    assert act.tomar_pedido(tmp_path / "data") is None
    pendiente = act.resultado_pendiente(tmp_path / "data")
    assert pendiente["lanzado"] is False
    act.marcar_lanzado(tmp_path / "data", tomado, True)
    assert act.resultado_pendiente(tmp_path / "data")["lanzado"] is True


def test_pedido_invalido_no_se_usa(tmp_path):
    carpeta = act.carpeta_pedido(tmp_path / "data")
    carpeta.mkdir(parents=True)
    (carpeta / act.NOMBRE_PEDIDO).write_text('{"setup": "x.exe", "sha256": "zz"}', encoding="utf-8")
    assert act.tomar_pedido(tmp_path / "data") is None
    assert not (carpeta / act.NOMBRE_PEDIDO).exists()


def test_pedido_no_tomado_cuenta_como_no_lanzado(tmp_path):
    _pedido(tmp_path)
    pendiente = act.resultado_pendiente(tmp_path / "data")
    assert pendiente["lanzado"] is False and pendiente["motivo"] == "pedido_no_tomado"


@pytest.mark.parametrize("vigente,aplicada", [("1.0.0-beta.11", True), ("1.0.0-beta.10", False)])
def test_registrar_resultado_una_fila_y_limpia(tmp_path, vigente, aplicada):
    act.marcar_lanzado(tmp_path / "data", act.tomar_pedido(tmp_path / "data") or _tomado(tmp_path),
                       True)
    db = MagicMock()
    db.registrar_auditoria.return_value = 7
    act.registrar_resultado(db, tmp_path / "data", vigente)
    [llamada] = db.registrar_auditoria.call_args_list
    assert llamada.args[0] == "software_actualizado"
    assert llamada.kwargs["usuario"] == "ing1"
    assert llamada.kwargs["valor_anterior"] == "1.0.0-beta.10"
    assert llamada.kwargs["valor_nuevo"] == vigente
    assert llamada.kwargs["detalle"]["aplicada"] is aplicada
    assert llamada.kwargs["detalle"]["setup_abierto"] is True
    assert act.resultado_pendiente(tmp_path / "data") is None


def _tomado(tmp_path):
    _pedido(tmp_path)
    return act.tomar_pedido(tmp_path / "data")


def test_registrar_resultado_sin_fila_conserva_el_archivo(tmp_path):
    _tomado(tmp_path)
    db = MagicMock()
    db.registrar_auditoria.return_value = 0          # instalación sin terminar
    act.registrar_resultado(db, tmp_path / "data", "1.0.0-beta.11")
    assert act.resultado_pendiente(tmp_path / "data") is not None
    db.registrar_auditoria.side_effect = RuntimeError("base")
    act.registrar_resultado(db, tmp_path / "data", "1.0.0-beta.11")   # nunca lanza


def test_los_eventos_tienen_categoria_y_texto():
    import json
    from autoclave.core.runtime import bitacora
    for ev in ("actualizacion_iniciada", "software_actualizado"):
        assert bitacora.se_registra(ev)
        assert bitacora.categoria_de(ev) == "sistema"
    raiz = Path(bitacora.__file__).resolve().parents[2] / "i18n"
    for idioma in ("es", "en"):
        datos = json.loads((raiz / f"{idioma}.json").read_text(encoding="utf-8"))
        for ev in ("actualizacion_iniciada", "software_actualizado"):
            assert datos["bitacora"]["ev"][ev] and datos["bitacora"]["tipo"][ev]
        assert datos["manejo_ciclos"]["segmento_actualizacion"]


# ── proceso de espera ───────────────────────────────────────────────────────

def test_script_fijo_lee_todo_del_entorno():
    cmd = act.comando_espera(entorno={"SystemRoot": r"C:\Windows"})
    assert cmd[0] == r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    assert cmd[-2] == "-EncodedCommand"
    script = base64.b64decode(cmd[-1]).decode("utf-16-le")
    assert script == act.SCRIPT_ESPERA
    for var in act.VARIABLES_ESPERA:
        assert f"'{var}'" in script
    # SAF-02: vuelve a verificar la suma justo antes de abrir el Setup
    assert script.index("Get-FileHash") < script.index("Start-Job")
    # Tope: pasado ACT_TOPE_SETUP_S se vuelve a abrir Autoclave con el Setup abierto
    assert script.index("Wait-Job -Job $job -Timeout ([int]$v['ACT_TOPE_SETUP_S']") \
        < script.index("ACT_MARCA'] -Value") \
        < script.index("AbrirAutoclave\n    Wait-Job -Job $job | Out-Null")
    # SAF-M1: la suma se calcula sobre el archivo abierto sin permitir escribir
    assert "[System.IO.File]::Open($setup, 'Open', 'Read', 'Read')" in script
    assert "Get-FileHash -InputStream $fs" in script
    # SAF-03: señal de vida primero; con Desinstalar no se vuelve a abrir
    assert script.index("ACT_VIVO'] -Value") < script.index("Wait-Process")
    assert "Desinstalar" in script and "unins*" in script
    assert script.index("Remove-Item") < script.rindex("AbrirAutoclave")


def test_entorno_espera_sin_interpolar_rutas():
    import json
    raro = "D:\\Esp\u2019eci'fika"
    env = act.entorno_espera(Path(r"C:\T\Autoclave_Setup_1.0.0.exe"), "AB" * 32,
                             [raro + "\\Autoclave.exe", "--una-pantalla"],
                             raro, [101, None, 202], Path(r"C:\T\a.log"),
                             Path(r"C:\T\vivo.txt"))
    assert set(env) == set(act.VARIABLES_ESPERA)
    assert env["ACT_PIDS"] == "101,202" and env["ACT_SHA256"] == "ab" * 32
    assert env["ACT_EXE"] == raro + "\\Autoclave.exe"
    assert env["ACT_ARGS"] == "--una-pantalla"
    assert act.ruta_apta(r"C:\a\b.exe") and not act.ruta_apta(r"C:\a[1]\b.exe")


# ── lanzador ────────────────────────────────────────────────────────────────

def _preparar_pedido_real(tmp_path, firmar=True):
    copia = tmp_path / "copia" / "Autoclave_Setup_1.0.0-beta.11.exe"
    copia.parent.mkdir()
    copia.write_bytes(b"setup")
    (copia.parent / act.ARCHIVO_SUMAS).write_text(f"{_sha(b'setup')} *{copia.name}\n")
    if firmar:
        _firmar(copia.parent)
    act.escribir_pedido(tmp_path / "data", copia, _sha(b"setup"), "1.0.0-beta.11",
                        "1.0.0-beta.10", "ing1")
    return copia


class _ProcEspera:
    """Proceso de PowerShell falso: escribe la señal de vida si `vive`."""

    def __init__(self, env, vive=True):
        self.env, self.matado = env, False
        if vive:
            Path(env["ACT_VIVO"]).write_text("1")

    def poll(self):
        return None

    def kill(self):
        self.matado = True


def _lanzar(tmp_path, monkeypatch, vive=True, carpeta=None, argv=("--una-pantalla",)):
    from autoclave import exe_unico
    relanzados, llamadas = [], []
    monkeypatch.setattr(exe_unico, "relanzar_software",
                        lambda argv, pids, **k: relanzados.append(pids) or True)

    def popen(cmd, **k):
        proc = _ProcEspera(k["env"], vive)
        llamadas.append((cmd, k, proc))
        return proc
    reloj = iter(range(0, 10_000))
    ok = exe_unico.lanzar_actualizacion(list(argv) + ["--esperar-pid", "5"], [11, 22],
                                        datos=tmp_path / "data", popen=popen, log=MagicMock(),
                                        carpeta=carpeta or tmp_path / "copia",
                                        dormir=lambda s: None, reloj=lambda: next(reloj))
    return ok, relanzados, llamadas


def test_lanzador_abre_el_proceso_de_espera_fuera_del_programa(tmp_path, monkeypatch):
    _preparar_pedido_real(tmp_path)
    ok, relanzados, llamadas = _lanzar(tmp_path, monkeypatch)
    assert ok is True and relanzados == []
    [(cmd, k, _proc)] = llamadas
    assert cmd[0].lower().endswith("powershell.exe")
    assert k["cwd"] == str(tmp_path / "copia")
    env = k["env"]
    assert env["ACT_PIDS"] == "11,22" and "--esperar-pid" not in env["ACT_ARGS"]
    assert "--una-pantalla" in env["ACT_ARGS"] and env["ACT_SHA256"] == _sha(b"setup")
    assert act.resultado_pendiente(tmp_path / "data")["lanzado"] is True


def test_lanzador_sin_senal_de_vida_mata_y_relanza(tmp_path, monkeypatch):
    _preparar_pedido_real(tmp_path)
    ok, relanzados, llamadas = _lanzar(tmp_path, monkeypatch, vive=False)
    assert ok is False and relanzados == [[11, 22]]
    assert llamadas[0][2].matado is True
    assert act.resultado_pendiente(tmp_path / "data")["lanzado"] is False


def test_lanzador_no_usa_detached_process_y_cierra_stdio(tmp_path, monkeypatch):
    """ACT-FIX 9-dic: con DETACHED_PROCESS powershell.exe sale con 0 sin ejecutar
    el comando (verificado en Windows). Debe ir con CREATE_NO_WINDOW y stdio en
    DEVNULL."""
    import subprocess
    from autoclave import exe_unico
    monkeypatch.setattr(exe_unico.sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "DETACHED_PROCESS", 0x08, raising=False)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200, raising=False)
    _preparar_pedido_real(tmp_path)
    ok, _rel, llamadas = _lanzar(tmp_path, monkeypatch)
    assert ok is True
    [(_cmd, k, _proc)] = llamadas
    assert k["creationflags"] & 0x08 == 0
    assert k["creationflags"] & 0x08000000 and k["creationflags"] & 0x200
    for flujo in ("stdin", "stdout", "stderr"):
        assert k[flujo] is subprocess.DEVNULL


def test_lanzador_anota_el_codigo_de_salida_de_powershell(tmp_path, monkeypatch):
    class _Salio(_ProcEspera):
        def poll(self):
            return 0
    from autoclave import exe_unico
    monkeypatch.setattr(exe_unico, "relanzar_software", lambda argv, pids, **k: True)
    _preparar_pedido_real(tmp_path)
    reloj = iter(range(0, 10_000))
    ok = exe_unico.lanzar_actualizacion(
        ["--una-pantalla", "--esperar-pid", "5"], [11], datos=tmp_path / "data",
        popen=lambda cmd, **k: _Salio(k["env"], vive=False), log=MagicMock(),
        carpeta=tmp_path / "copia", dormir=lambda s: None, reloj=lambda: next(reloj))
    assert ok is False
    motivo = act.resultado_pendiente(tmp_path / "data")["motivo"]
    assert "código 0" in motivo


def test_lanzador_rechaza_un_setup_fuera_de_la_carpeta_de_copia(tmp_path, monkeypatch):
    _preparar_pedido_real(tmp_path)
    ok, relanzados, llamadas = _lanzar(tmp_path, monkeypatch, carpeta=tmp_path / "otra")
    assert ok is False and relanzados == [[11, 22]] and llamadas == []


def test_lanzador_con_copia_alterada_relanza_sin_actualizar(tmp_path, monkeypatch):
    copia = _preparar_pedido_real(tmp_path)
    copia.write_bytes(b"cambiado")
    ok, relanzados, llamadas = _lanzar(tmp_path, monkeypatch)
    assert ok is False and relanzados == [[11, 22]] and llamadas == []
    pendiente = act.resultado_pendiente(tmp_path / "data")
    assert pendiente["lanzado"] is False and "suma" in pendiente["motivo"]


def test_lanzador_sin_pedido_relanza(tmp_path, monkeypatch):
    ok, relanzados, llamadas = _lanzar(tmp_path, monkeypatch)
    assert ok is False and relanzados == [[11, 22]] and llamadas == []


def test_vigilancia_con_codigo_de_actualizar_cierra_las_pantallas():
    proc = SimpleNamespace(poll=lambda: reinicio.CODIGO_ACTUALIZAR)
    avisos = []
    reinicio.vigilar_reinicios(lambda: proc, lambda: avisos.append("relanzar"), threading.Event(),
                               log=MagicMock(), al_reiniciar_software=lambda: avisos.append("cerrar"))
    assert avisos == ["cerrar"]


# ── ruta /system/update ─────────────────────────────────────────────────────

@pytest.fixture
def api(monkeypatch, tmp_path):
    orden = []
    ctx = MagicMock()
    ctx.estado.get_machine_state.return_value = GlobalState.PREPARADO
    ctx.estado.get_flag.return_value = False
    ctx.sin_base_de_datos = False
    ctx.control_loop.apagando = False
    ctx.control_loop.test_mode_active = False
    ctx.control_loop.estado_seguro.requiere_confirmacion = False
    ctx.control_loop.estado_seguro.activo = False
    ctx.control_loop.bloqueo_maquina.return_value = threading.RLock()
    ctx.control_loop.datos_vigentes = True
    ctx.control_loop.iniciar_apagado.side_effect = lambda: orden.append("iniciar_apagado")
    ctx.db.registrar_auditoria.side_effect = lambda ev, **k: orden.append("auditar:" + ev)
    srv, _ = cargar_servidor(ctx)
    mod = modulo_backend("rutas.actualizacion")
    camara = {"segura": True}
    monkeypatch.setattr(mod.camara_segura, "evaluar",
                        lambda *a, **k: (True, None) if camara["segura"] is True
                        else (False, "Temperatura 92 °C, máximo 80 °C"))
    usb, nombre = _usb(tmp_path)
    monkeypatch.setattr(modulo_backend("rutas.respaldo"), "_unidades_usb",
                        lambda: [{"ruta": str(usb), "libre_bytes": 10 ** 9}])
    monkeypatch.setattr(mod, "reautenticar", lambda clave, *a, **k: orden.append("clave:" + clave))
    monkeypatch.setattr(mod, "carpeta_datos", lambda: tmp_path / "data")
    monkeypatch.setattr(mod.ver, "VERSION_SEMVER", "1.0.0-beta.10")
    monkeypatch.setattr(act, "carpeta_copia", lambda: tmp_path / "copia")
    monkeypatch.setenv(mod.VARIABLE_REAL, "1")
    monkeypatch.setattr(reinicio, "_al_reiniciar", None)
    reinicio.registrar(lambda: None)
    hilos = []
    real = threading.Thread

    def falso(target, **k):
        if k.get("name") == "ReiniciarSoftware":
            args = k.get("args", ())
            return SimpleNamespace(start=lambda: hilos.append(lambda: target(*args)))
        return real(target=target, **k)
    monkeypatch.setattr(modulo_backend("rutas.apagado").threading, "Thread", falso)
    solicitudes = []
    monkeypatch.setattr(reinicio, "solicitar",
                        lambda motivo, retraso_s=1.0, dormir=None, codigo=0:
                        solicitudes.append(codigo) or True)
    yield SimpleNamespace(client=TestClient(srv.app), srv=srv, ctx=ctx, orden=orden, usb=usb,
                          nombre=nombre, hilos=hilos, solicitudes=solicitudes, tmp=tmp_path,
                          mod=mod, camara=camara)
    monkeypatch.setattr(reinicio, "_al_reiniciar", None)


def _post(a, rol="ingeniero", **cuerpo):
    datos = {"unidad": str(a.usb), "archivo": a.nombre, "clave": "secreta", **cuerpo}
    return a.client.post("/system/update", headers=cabecera(a.srv, rol), json=datos)


def test_get_lista_los_instaladores_solo_ingeniero(api):
    r = api.client.get("/system/update", headers=cabecera(api.srv, "ingeniero"))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["instalada"] == "1.0.0-beta.10" and d["motivo_no_disponible"] is None
    [u] = d["unidades"]
    assert [c["version"] for c in u["candidatos"]] == ["1.0.0-beta.11"]
    for rol in ("tecnico", "administrador", "operador"):
        assert api.client.get("/system/update", headers=cabecera(api.srv, rol)).status_code == 403


def test_post_copia_deja_pedido_cierra_y_sale_con_el_codigo_de_actualizar(api):
    r = _post(api)
    assert r.status_code == 202, r.text
    assert r.json()["version"] == "1.0.0-beta.11"
    assert (api.tmp / "copia" / api.nombre).read_bytes() == b"setup nuevo"
    pedido = act.tomar_pedido(api.tmp / "data")
    assert pedido["version_anterior"] == "1.0.0-beta.10" and pedido["usuario"]
    assert api.orden[:3] == ["clave:secreta", "iniciar_apagado", "auditar:actualizacion_iniciada"]
    [secuencia] = api.hilos
    secuencia()
    assert api.solicitudes == [reinicio.CODIGO_ACTUALIZAR]
    [llamada] = [c for c in api.ctx.db.registrar_auditoria.call_args_list
                 if c.args[0] == "actualizacion_iniciada"]
    assert llamada.kwargs["detalle"]["version_nueva"] == "1.0.0-beta.11"
    assert llamada.kwargs["detalle"]["sha256"] == _sha(b"setup nuevo")


def test_post_en_ciclo_no_copia_ni_cierra(api):
    api.ctx.estado.get_machine_state.return_value = GlobalState.CICLO
    r = _post(api)
    assert r.status_code == 409
    assert not (api.tmp / "copia").exists()
    assert "iniciar_apagado" not in api.orden and api.hilos == []
    assert act.resultado_pendiente(api.tmp / "data") is None


def test_post_en_modo_prueba_rechazado(api):
    api.ctx.control_loop.test_mode_active = True
    r = _post(api)
    assert r.status_code == 409 and r.json()["codigo"] == "modo_prueba_activo"
    assert api.hilos == []


def test_post_con_suma_alterada_rechazado_sin_pedido(api):
    (api.usb / api.nombre).write_bytes(b"cambiado en la usb")
    r = _post(api)
    assert r.status_code == 409 and r.json()["codigo"] == "suma_no_coincide"
    assert act.resultado_pendiente(api.tmp / "data") is None
    assert "iniciar_apagado" not in api.orden


def test_post_version_anterior_rechazada(api, monkeypatch):
    monkeypatch.setattr(api.mod.ver, "VERSION_SEMVER", "1.0.0-beta.12")
    r = _post(api)
    assert r.status_code == 409 and r.json()["codigo"] == "version_anterior"


def test_post_usb_no_detectada(api):
    r = _post(api, unidad="Z:\\")
    assert r.status_code == 404 and r.json()["codigo"] == "usb_no_detectada"


def test_post_fuera_del_ejecutable_no_disponible(api, monkeypatch):
    monkeypatch.delenv(api.mod.VARIABLE_REAL)
    r = _post(api)
    assert r.status_code == 503 and r.json()["codigo"] == "solo_equipo_instalado"


def test_post_solo_ingeniero(api):
    assert _post(api, rol="tecnico").status_code == 403
    assert api.hilos == []


def test_bloqueo_rechazado_deshace_pedido_y_copia(api, monkeypatch):
    apagado = modulo_backend("rutas.apagado")
    real = apagado.bloquear_para_reinicio

    def rechazar(entidad, sesion=None, deshacer=None, comprobar=None):
        api.ctx.control_loop.apagando = True     # otro apagado entró justo antes
        return real(entidad, sesion, deshacer, comprobar)
    monkeypatch.setattr(apagado, "bloquear_para_reinicio", rechazar)
    r = _post(api)
    assert r.status_code == 409
    assert act.resultado_pendiente(api.tmp / "data") is None
    assert not (api.tmp / "copia" / api.nombre).exists()


# ── controlador de la pantalla ──────────────────────────────────────────────

def test_controlador_aplana_los_candidatos():
    # ASI (9-dic): la pantalla lista los paquetes, no los Setups
    from autoclave.ui_qml.controllers.actualizacion_controller import (candidatos, mensaje_post,
                                                                       solo_setups)
    datos = {"unidades": [{"ruta": "E:\\", "candidatos": [{"archivo": "x.exe"}], "paquetes": [
        {"archivo": "Autoclave_Actualizacion_1.0.0-beta.11.zip", "version": "1.0.0-beta.11",
         "relacion": "nueva", "bytes": 150_000_000, "estado": "ok"},
        {"archivo": "Autoclave_Actualizacion_1.0.0-beta.9.zip", "version": "1.0.0-beta.9",
         "relacion": "anterior", "bytes": 1, "estado": "version_anterior"}]}]}
    assert solo_setups(datos) is False
    assert solo_setups({"unidades": [{"candidatos": [{"archivo": "x.exe"}], "paquetes": []}]})
    lista = candidatos(datos)
    assert lista[0]["instalable"] is True and lista[0]["estado"] == "actualizacion.estado_nueva"
    assert lista[0]["tamano"] == "150 MB" and lista[0]["unidad"] == "E:\\"
    assert lista[1]["instalable"] is False
    assert lista[1]["motivo"] == "actualizacion.motivo_version_anterior"
    assert candidatos({}) == [] and candidatos({"unidades": "x"}) == []
    assert mensaje_post("suma_no_coincide") == "actualizacion.err_suma_no_coincide"
    assert mensaje_post("modo_prueba_activo") == "actualizacion.err_modo_prueba_activo"


# ── pantalla (offscreen, banco de Opciones) ─────────────────────────────────

_GET_UI = {"instalada": "1.0.0-beta.10", "version_completa": "1.0.0-beta.10 (abc1234)",
           "motivo_no_disponible": None,
           "unidades": [{"ruta": "E:\\", "candidatos": [], "paquetes": [
               {"archivo": "Autoclave_Actualizacion_1.0.0-beta.11.zip", "version": "1.0.0-beta.11",
                "relacion": "nueva", "bytes": 150_000_000, "estado": "ok"},
               {"archivo": "Autoclave_Actualizacion_1.0.0-beta.9.zip", "version": "1.0.0-beta.9",
                "relacion": "anterior", "bytes": 1, "estado": "version_anterior"}]}]}

_PASOS_UI = r'''
from autoclave import i18n as _i18n
from PySide6.QtQml import QQmlComponent, qmlEngine
from PySide6.QtCore import QUrl
_i18n.fijar_idioma(IDIOMA); esperar(100)
raiz.setProperty("seccionActiva", "opciones_avanzadas"); esperar(400)
av = buscar("opcionesAvanzadas")
seg = buscar("segmentoAvanzadas_actualizacion", av)
salida["segmento"] = seg is not None and seg.isVisible()
if salida["segmento"]:
    av.elegirSegmento("actualizacion"); esperar(400)
    p = buscar("opcionesActualizacion")
    salida["pantalla"] = p is not None
    salida["textos"] = textos(p)
    capturar("actualizacion_" + IDIOMA + ".png")
    c = QQmlComponent(qmlEngine(p))
    c.setData(b'import QtQuick\nQtObject { property var abiertos: []\n'
              b' function abrirAlfanumericoAccion(t, v, l, o, cb) { abiertos = [t, o]; cb("secreta") } }',
              QUrl.fromLocalFile("teclado_falso.qml"))
    tec = c.create()
    p.setProperty("teclado", tec)
    esperar(100)
    viejo = buscar("candidatoActualizacion_1.0.0-beta.9", p)
    salida["viejo_habilitado"] = viejo.property("habilitado")
    fila = buscar("candidatoActualizacion_1.0.0-beta.11", p)
    salida["nuevo_habilitado"] = fila.property("habilitado")
    p.setProperty("_elegido", fila.property("modelData"))
    m = buscar("modalConfirmarActualizacion", p)
    m.abrir(); esperar()
    salida["modal"] = m.isVisible()
    m.aceptado.emit(); esperar(300)
    abiertos = tec.property("abiertos")
    salida["teclado"] = abiertos.toVariant() if hasattr(abiertos, "toVariant") else abiertos
'''


def _correr_ui(rol, idioma="es"):
    from tests.banco import opciones_qml_banco as banco
    rutas = {"GET /system/update": [200, _GET_UI], "GET /programas": [200, {"programas": []}],
             "POST /system/update/paquete": [202, {"ok": True, "version": "1.0.0-beta.11"}],
             "GET /system/update/estado": [200, {"fase": "preparando", "progreso": 0.5}]}
    pasos = "from PySide6.QtCore import QObject\n" + f"IDIOMA = {idioma!r}\n" + _PASOS_UI
    return banco.correr(rol, pasos, rutas=rutas, modo_fabrica=False)


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_pantalla_ingeniero_confirma_pide_clave_y_envia(idioma):
    r = _correr_ui("ingeniero", idioma)
    assert r["segmento"] is True and r["pantalla"] is True
    textos = " ".join(r["textos"])
    assert "1.0.0-beta.11" in textos and "1.0.0-beta.10 (abc1234)" in textos
    assert r["viejo_habilitado"] is False and r["nuevo_habilitado"] is True
    assert r["modal"] is True
    assert ["POST", "/system/update/paquete", {"unidad": "E:\\", "archivo":
            "Autoclave_Actualizacion_1.0.0-beta.11.zip", "clave": "secreta"}] in r["enviados"]
    assert r["teclado"][1] is True          # contraseña oculta
    assert r["avisos"] == []


def test_pantalla_sin_actualizacion_para_el_tecnico():
    r = _correr_ui("tecnico")
    assert r["segmento"] is False
    assert not [e for e in r["enviados"] if e[1] == "/system/update"]
    assert r["avisos"] == []


# ── SAF-01: cámara no segura ────────────────────────────────────────────────

def test_post_con_camara_no_segura_no_copia(api):
    api.camara["segura"] = False
    r = api.client.get("/system/update", headers=cabecera(api.srv, "ingeniero"))
    assert r.json()["camara_no_segura"] == "Temperatura 92 °C, máximo 80 °C"
    r = _post(api)
    assert r.status_code == 409 and r.json()["codigo"] == "camara_no_segura"
    assert not (api.tmp / "copia").exists() and api.hilos == []


def test_post_sin_datos_vigentes_rechazado(api):
    api.ctx.control_loop.datos_vigentes = False
    r = _post(api)
    assert r.status_code == 409 and r.json()["codigo"] == "camara_no_segura"


def test_camara_que_deja_de_ser_segura_durante_la_copia_rechaza_bajo_el_lock(api, monkeypatch):
    real = act.preparar_copia

    def copiar(*a, **k):
        copia = real(*a, **k)
        api.camara["segura"] = False       # sube la temperatura mientras se copia
        return copia
    monkeypatch.setattr(act, "preparar_copia", copiar)
    r = _post(api)
    assert r.status_code == 409 and r.json()["codigo"] == "camara_no_segura"
    assert "iniciar_apagado" not in api.orden and api.hilos == []
    assert act.resultado_pendiente(api.tmp / "data") is None
    assert not (api.tmp / "copia" / api.nombre).exists()


def test_evaluacion_que_falla_cuenta_como_no_segura(api, monkeypatch):
    def romper(*a, **k):
        raise RuntimeError("sin config")
    monkeypatch.setattr(api.mod.camara_segura, "evaluar", romper)
    assert api.mod.motivo_camara()[0] == "camara_no_segura"


# ── modo fábrica (3-dic): sin exigir la cámara segura ───────────────────────

def test_modo_fabrica_actualiza_con_camara_no_segura(api):
    api.camara["segura"] = False
    api.ctx.control_loop.datos_vigentes = False      # sensores sin conectar
    api.ctx.modo_fabrica.return_value = True
    r = api.client.get("/system/update", headers=cabecera(api.srv, "ingeniero"))
    assert r.json()["camara_no_segura"] is None
    r = _post(api)
    assert r.status_code == 202, r.text


@pytest.mark.parametrize("valor", [False, None, "FABRICA", 1, RuntimeError("base")])
def test_fuera_de_modo_fabrica_o_ante_error_se_exige_la_camara(api, valor):
    api.camara["segura"] = False
    if isinstance(valor, Exception):
        api.ctx.modo_fabrica.side_effect = valor
    else:
        api.ctx.modo_fabrica.return_value = valor
    r = _post(api)
    assert r.status_code == 409 and r.json()["codigo"] == "camara_no_segura"


# ── firma de Especifika (SAF-02) ────────────────────────────────────────────

def test_ed25519_vector_del_rfc_8032():
    from autoclave.core.runtime.ed25519_verificar import verificar
    pk = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
    sello = bytes.fromhex("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a"
                          "33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
    assert verificar(pk, b"", sello) is True
    assert verificar(pk, b"\x00", sello) is False
    assert verificar(pk, b"", sello[:63] + bytes([sello[63] ^ 1])) is False
    assert verificar(b"corta", b"", sello) is False and verificar(pk, b"", b"x") is False


def test_ed25519_coincide_con_cryptography():
    import os
    from autoclave.core.runtime.ed25519_verificar import verificar
    for n in range(12):
        k = Ed25519PrivateKey.generate()
        pub = k.public_key().public_bytes(_ser.Encoding.Raw, _ser.PublicFormat.Raw)
        m = os.urandom(n * 13)
        assert verificar(pub, m, k.sign(m)) is True
        assert verificar(pub, m + b"!", k.sign(m)) is False
        assert verificar(_PUBLICA, m, k.sign(m)) is False


def test_el_programa_trae_la_clave_publica_de_especifika(monkeypatch):
    monkeypatch.undo()
    import importlib
    real = importlib.reload(firma)
    assert real.clave_publica() is not None and len(real.clave_publica()) == 32


def test_candidato_sin_firma_o_con_firma_ajena_no_se_instala(tmp_path):
    usb, nombre = _usb(tmp_path, firmar=False)
    [c] = act.candidatos_en(usb, "1.0.0-beta.10")
    assert c["motivo"] == "sin_firma"
    with pytest.raises(act.ErrorActualizacion) as e:
        act.validar_candidato(usb, nombre, "1.0.0-beta.10")
    assert e.value.codigo == "sin_firma"
    _firmar(usb, privada=Ed25519PrivateKey.generate())      # firmado por otro
    assert act.candidatos_en(usb, "1.0.0-beta.10")[0]["motivo"] == "firma_invalida"


def test_sumas_cambiadas_despues_de_firmar_no_valen(tmp_path):
    usb, nombre = _usb(tmp_path)
    (usb / act.ARCHIVO_SUMAS).write_text(f"{_sha(b'otro')} *{nombre}\n")
    assert act.candidatos_en(usb, "1.0.0-beta.10")[0]["motivo"] == "firma_invalida"


def test_programa_sin_clave_publica_no_acepta_nada(tmp_path, monkeypatch):
    monkeypatch.setattr(firma, "CLAVE_PUBLICA_HEX", None)
    usb, _ = _usb(tmp_path)
    assert act.candidatos_en(usb, "1.0.0-beta.10")[0]["motivo"] == "sin_clave"


def test_la_copia_lleva_las_sumas_y_la_firma(tmp_path):
    usb, nombre = _usb(tmp_path)
    copia = act.preparar_copia(usb / nombre, _sha(b"setup nuevo"), tmp_path / "copia")
    assert act.suma_firmada_de_copia(copia.parent, nombre) == (_sha(b"setup nuevo"), "")


def test_lanzador_rechaza_copia_sin_firma(tmp_path, monkeypatch):
    _preparar_pedido_real(tmp_path, firmar=False)
    ok, relanzados, llamadas = _lanzar(tmp_path, monkeypatch)
    assert ok is False and relanzados == [[11, 22]] and llamadas == []
    assert "firma" in act.resultado_pendiente(tmp_path / "data")["motivo"]


def test_lanzador_no_confia_en_la_suma_del_pedido(tmp_path, monkeypatch):
    """datos\\ es escribible: un pedido con otra suma (y una copia que coincide
    con ella) no pasa, porque manda el SHA256SUMS.txt firmado."""
    copia = _preparar_pedido_real(tmp_path)
    copia.write_bytes(b"otro setup")
    pedido = act._leer_json(act.carpeta_pedido(tmp_path / "data") / act.NOMBRE_PEDIDO)
    pedido["sha256"] = _sha(b"otro setup")
    act._escribir_json(act.carpeta_pedido(tmp_path / "data") / act.NOMBRE_PEDIDO, pedido)
    ok, relanzados, llamadas = _lanzar(tmp_path, monkeypatch)
    assert ok is False and llamadas == []
    assert "firmada" in act.resultado_pendiente(tmp_path / "data")["motivo"]


def test_herramienta_genera_firma_y_comprueba_el_par(tmp_path, monkeypatch):
    import importlib.util
    import sys as _sys
    ruta = Path(__file__).resolve().parents[1] / "tools" / "entrega" / "firma_actualizacion.py"
    spec = importlib.util.spec_from_file_location("firma_herramienta", ruta)
    herr = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(_sys.modules, "firma_herramienta", herr)
    spec.loader.exec_module(herr)
    modulo = tmp_path / "clave.py"
    modulo.write_text("x = 1\nCLAVE_PUBLICA_HEX = None\n")
    privada = tmp_path / "secretos" / "firma.json"
    publica = herr.generar(privada, modulo)
    assert f'CLAVE_PUBLICA_HEX = "{publica.hex()}"' in modulo.read_text()
    with pytest.raises(herr.ErrorFirma):
        herr.generar(privada, modulo)                       # nunca sobrescribe
    semilla = herr.leer_privada(privada)
    usb, _ = _usb(tmp_path, firmar=False)
    herr.firmar(usb, semilla, publica)
    assert herr.verificar(usb, publica) and not herr.verificar(usb, _PUBLICA)
    assert act.sumas_firmadas(usb, publica)[1] is None
    with pytest.raises(herr.ErrorFirma):
        herr.comprobar_par(semilla, _PUBLICA)               # privada de otro par
    with pytest.raises(herr.ErrorFirma):
        herr.comprobar_par(semilla, None)


# ── script real de PowerShell (solo Windows): cierre normal, tope, Desinstalar ──

@pytest.mark.skipif(__import__("sys").platform != "win32", reason="PowerShell de Windows")
@pytest.mark.parametrize("caso,dura,tope,args,esperado", [
    ("normal", 2, 40, ["--una-pantalla", "con espacio"], 1),
    ("tope", 12, 4, [], 2),
    ("desinstalar", 2, 40, ["--x"], 0),
    ("alterado", 2, 40, [], 1),
])
def test_script_real_de_powershell(tmp_path, caso, dura, tope, args, esperado):
    import os
    import subprocess
    exe = tmp_path / "Autoclave.cmd"
    marca = tmp_path / "abierto.txt"
    setup = tmp_path / "Autoclave_Setup_9.9.9.cmd"
    borrar = f'@del "{exe}"\r\n' if caso == "desinstalar" else ""
    setup.write_text(f"@ping -n {dura + 1} 127.0.0.1 >nul\r\n{borrar}@exit /b 3\r\n")
    marca_setup = tmp_path / "setup_abierto.json"
    # el Autoclave falso anota si al abrirse la marca «Setup abierto» existía
    exe.write_text(f'@if exist "{marca_setup}" (echo [%*] marca>>"{marca}") '
                   f'else (echo [%*]>>"{marca}")\r\n')
    suma = act.sha256_archivo(setup) if caso != "alterado" else "0" * 64
    env = {**os.environ, **act.entorno_espera(
        setup, suma, [str(exe), *args], str(tmp_path), [], tmp_path / "act.log",
        tmp_path / "vivo.txt", tope_s=1, tope_setup_s=tope, tope_des_s=5, marca=marca_setup)}
    subprocess.run(act.comando_espera(env), env=env, cwd=str(tmp_path), timeout=180,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    import time
    fin = time.monotonic() + 10      # Start-Process no espera al .cmd lanzado
    while True:
        lineas = marca.read_text().splitlines() if marca.exists() else []
        if len(lineas) >= esperado or time.monotonic() > fin:
            break
        time.sleep(0.2)
    if esperado == 0:
        time.sleep(2)
        lineas = marca.read_text().splitlines() if marca.exists() else []
    log = (tmp_path / "act.log").read_text(encoding="utf-8-sig")
    assert (tmp_path / "vivo.txt").exists() and not setup.exists()
    assert len(lineas) == esperado, log
    if caso == "normal":
        assert lineas == ['[--una-pantalla "con espacio"]'] and "codigo 3" in log
    assert not marca_setup.exists()                 # siempre se quita al final
    if caso == "tope":
        assert "Tope:" in log and "codigo 3" in log
        assert lineas == ["[] marca", "[]"]          # sin ciclos mientras el Setup sigue abierto
    if caso == "alterado":
        assert "no coincide" in log and "Abriendo" not in log


# ── SAF-A1/B1 (segunda revisión) ────────────────────────────────────────────

def test_setup_pendiente_segun_la_marca(tmp_path):
    datos = tmp_path / "data"
    assert act.setup_pendiente(datos) is False
    marca = act.marca_setup(datos)
    marca.parent.mkdir(parents=True)
    marca.write_text('{"pid": 4242}')
    assert act.setup_pendiente(datos, pid_vivo=lambda p: p == 4242) is True
    assert act.setup_pendiente(datos, pid_vivo=lambda p: False) is False
    assert not marca.exists()                       # marca de un proceso ya ido
    marca.write_text("ilegible")
    assert act.setup_pendiente(datos) is True       # falla cerrada


def test_inicio_de_ciclo_rechazado_con_el_setup_abierto(api, monkeypatch):
    rutas_ciclo = modulo_backend("rutas.ciclo")
    monkeypatch.setattr(rutas_ciclo, "_setup_de_actualizacion_abierto", lambda: True)
    r = api.client.post("/cycle/start", json={}, headers=cabecera(api.srv, "operador"))
    assert r.status_code == 409 and r.json()["codigo"] == "actualizacion_pendiente"
    from autoclave.ui_qml import sesion_backend
    assert sesion_backend.clave_mensaje("actualizacion_pendiente", "/cycle/start") == \
        "actualizacion.err_actualizacion_pendiente"


def test_lanzador_no_vuelve_a_una_version_anterior(tmp_path, monkeypatch):
    from autoclave import exe_unico
    _preparar_pedido_real(tmp_path)
    monkeypatch.setattr(exe_unico, "_version_instalada", lambda: "1.0.0-beta.12")
    ok, relanzados, llamadas = _lanzar(tmp_path, monkeypatch)
    assert ok is False and llamadas == [] and relanzados == [[11, 22]]


def test_el_lanzador_pasa_la_marca_y_argumentos_citados(tmp_path, monkeypatch):
    _preparar_pedido_real(tmp_path)
    ok, _r, [(cmd, k, _p)] = _lanzar(tmp_path, monkeypatch, argv=("--una-pantalla", "a b"))
    assert k["env"]["ACT_MARCA"] == str(act.marca_setup(tmp_path / "data"))
    assert k["env"]["ACT_ARGS"].endswith('--una-pantalla "a b"')

