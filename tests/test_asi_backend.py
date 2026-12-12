# Actualización silenciosa (ASI): rutas del backend, lanzador y rol de
# verificación. El paquete se arma con el núcleo (tests/test_asi_paquete.py).
import base64
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from cryptography.hazmat.primitives import serialization as _ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from autoclave.backend import reinicio
from autoclave.core.runtime import actualizacion as act
from autoclave.core.runtime import firma_actualizacion as firma
from autoclave.core.runtime import paquete_actualizacion as pa
from autoclave.state_machine.machine.enum_global import GlobalState
from tests.helpers.backend_doble import cabecera, cargar_servidor, modulo_backend

_PRIVADA = Ed25519PrivateKey.generate()
_PUBLICA = _PRIVADA.public_key().public_bytes(_ser.Encoding.Raw, _ser.PublicFormat.Raw)
V_NUEVA = "1.0.0-beta.20"
V_INST = "1.0.0-beta.19"


@pytest.fixture(autouse=True)
def _clave(monkeypatch):
    monkeypatch.setattr(firma, "CLAVE_PUBLICA_HEX", _PUBLICA.hex())


def _usb(tmp_path) -> Path:
    prog = tmp_path / "dist" / "Autoclave"
    (prog / "_internal").mkdir(parents=True)
    (prog / "Autoclave.exe").write_bytes(b"exe nuevo")
    (prog / "_internal" / "lib.dll").write_bytes(b"dll" * 100)
    usb = tmp_path / "usb"
    usb.mkdir()
    z, m = pa.crear_paquete(prog, V_NUEVA, usb)
    (usb / act.ARCHIVO_SUMAS).write_text(
        f"{act.sha256_archivo(z)} *{z.name}\n{act.sha256_archivo(m)} *{m.name}\n")
    sello = _PRIVADA.sign((usb / act.ARCHIVO_SUMAS).read_bytes())
    (usb / firma.ARCHIVO_FIRMA).write_text(base64.b64encode(sello).decode() + "\n")
    return usb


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
                        lambda *a, **k: (True, None) if camara["segura"]
                        else (False, "Temperatura 92 °C, máximo 80 °C"))
    usb = _usb(tmp_path)
    monkeypatch.setattr(modulo_backend("rutas.respaldo"), "_unidades_usb",
                        lambda: [{"ruta": str(usb), "libre_bytes": 10 ** 9}])
    monkeypatch.setattr(mod, "reautenticar", lambda clave, *a, **k: orden.append("clave:" + clave))
    monkeypatch.setattr(mod, "carpeta_datos", lambda: tmp_path / "data")
    monkeypatch.setattr(mod.ver, "VERSION_SEMVER", V_INST)
    monkeypatch.setenv(mod.VARIABLE_REAL, "1")
    monkeypatch.setattr(reinicio, "_al_reiniciar", None)
    reinicio.registrar(lambda: None)
    # el hilo de preparación corre en línea; el de reinicio se guarda
    hilos = []
    real = threading.Thread

    def falso(target, **k):
        args = k.get("args", ())
        if k.get("name") == "ReiniciarSoftware":
            return SimpleNamespace(start=lambda: hilos.append(lambda: target(*args)))
        if k.get("name") == "ActualizacionPaquete":
            return SimpleNamespace(start=lambda: target(*args))
        return real(target=target, **k)
    monkeypatch.setattr(mod.threading, "Thread", falso)
    monkeypatch.setattr(modulo_backend("rutas.apagado").threading, "Thread", falso)
    # cuenta regresiva sin esperar de verdad
    reloj = {"t": 1000.0}

    def dormir(s):
        reloj["t"] += s
    real_preparar = mod._preparar_y_contar
    monkeypatch.setattr(mod, "_preparar_y_contar",
                        lambda raiz, archivo: real_preparar(raiz, archivo, dormir=dormir,
                                                            reloj=lambda: reloj["t"]))
    solicitudes = []
    monkeypatch.setattr(reinicio, "solicitar",
                        lambda motivo, retraso_s=1.0, dormir=None, codigo=0:
                        solicitudes.append(codigo) or True)
    mod._fijar(fase="inactiva", progreso=0.0, version=None, motivo=None, reinicio_en=None)
    yield SimpleNamespace(client=TestClient(srv.app), srv=srv, ctx=ctx, orden=orden, usb=usb,
                          hilos=hilos, solicitudes=solicitudes, tmp=tmp_path, mod=mod,
                          camara=camara)
    mod._fijar(fase="inactiva", progreso=0.0, version=None, motivo=None, reinicio_en=None)
    monkeypatch.setattr(reinicio, "_al_reiniciar", None)


def _post(a, rol="ingeniero", **cuerpo):
    datos = {"unidad": str(a.usb), "archivo": pa.nombre_paquete(V_NUEVA), "clave": "secreta",
             **cuerpo}
    return a.client.post("/system/update/paquete", headers=cabecera(a.srv, rol), json=datos)


def test_get_lista_los_paquetes(api):
    r = api.client.get("/system/update", headers=cabecera(api.srv, "ingeniero"))
    assert r.status_code == 200, r.text
    [u] = r.json()["unidades"]
    assert [p["version"] for p in u["paquetes"]] == [V_NUEVA]
    assert r.json()["asi"]["fase"] == "inactiva"


def test_paquete_prepara_cuenta_y_reinicia_windows(api):
    r = _post(api)
    assert r.status_code == 202, r.text
    assert r.json()["segundos_reinicio"] == 10
    datos = api.tmp / "data"
    nuevo = act.carpeta_pedido(datos) / pa.SUBCARPETA_NUEVO
    assert (nuevo / "Autoclave.exe").read_bytes() == b"exe nuevo"
    assert pa.aplicacion_pendiente(datos)["version_nueva"] == V_NUEVA
    assert api.orden[:3] == ["clave:secreta", "iniciar_apagado", "auditar:actualizacion_iniciada"]
    assert api.mod.estado_asi()["fase"] == "reiniciando"
    [secuencia] = api.hilos
    secuencia()
    assert api.solicitudes == [reinicio.CODIGO_ACTUALIZAR_REINICIAR]
    [llamada] = [c for c in api.ctx.db.registrar_auditoria.call_args_list
                 if c.args[0] == "actualizacion_iniciada"]
    assert llamada.kwargs["detalle"]["metodo"] == "paquete"


def test_paquete_en_ciclo_rechazado_sin_preparar(api):
    api.ctx.estado.get_machine_state.return_value = GlobalState.CICLO
    assert _post(api).status_code == 409
    assert not (api.tmp / "data").exists() or pa.aplicacion_pendiente(api.tmp / "data") is None
    assert api.mod.estado_asi()["fase"] == "inactiva"


def test_paquete_camara_no_segura_rechazado(api):
    api.camara["segura"] = False
    r = _post(api)
    assert r.status_code == 409 and r.json()["codigo"] == "camara_no_segura"


def test_paquete_solo_ingeniero(api):
    assert _post(api, rol="tecnico").status_code == 403


def test_paquete_alterado_queda_en_error_sin_pedido(api):
    z = api.usb / pa.nombre_paquete(V_NUEVA)
    z.write_bytes(z.read_bytes() + b"x")
    assert _post(api).status_code == 202
    e = api.mod.estado_asi()
    assert e["fase"] == "error" and e["motivo"]
    assert pa.aplicacion_pendiente(api.tmp / "data") is None
    assert "iniciar_apagado" not in api.orden and api.hilos == []


def test_cuenta_regresiva_rechazada_al_final_anula_todo(api, monkeypatch):
    # la cámara deja de ser segura durante la cuenta: el bloqueo la rechaza
    real = api.mod._reiniciar_para_aplicar

    def con_camara_mala(m):
        api.camara["segura"] = False
        real(m)
    monkeypatch.setattr(api.mod, "_reiniciar_para_aplicar", con_camara_mala)
    assert _post(api).status_code == 202
    e = api.mod.estado_asi()
    assert e["fase"] == "error" and e["motivo"] == "camara_no_segura"
    datos = api.tmp / "data"
    assert pa.aplicacion_pendiente(datos) is None
    assert not (act.carpeta_pedido(datos) / pa.SUBCARPETA_NUEVO).exists()


def test_status_y_estado_publican_la_fase(api):
    api.mod._fijar(fase="preparando", progreso=0.42, version=V_NUEVA)
    assert api.client.get("/system/update/estado").json()["progreso"] == 0.42
    assert api.client.get("/status").json()["actualizacion"]["fase"] == "preparando"


def test_inicio_de_ciclo_rechazado_mientras_se_prepara(api):
    api.mod._fijar(fase="preparando")
    ciclo = modulo_backend("rutas.ciclo")
    assert ciclo._setup_de_actualizacion_abierto() is True
    api.mod._fijar(fase="error")
    assert api.mod.asi_activa() is False


def test_reiniciar_ahora_solo_con_cuenta_pendiente(api):
    r = api.client.post("/system/update/reiniciar-ahora")
    assert r.status_code == 409 and r.json()["codigo"] == "sin_reinicio_pendiente"
    api.mod._fijar(fase="lista", reinicio_en=10 ** 9)
    assert api.client.post("/system/update/reiniciar-ahora").status_code == 200
    assert api.mod._reiniciar_ya.is_set()


def test_segundo_pedido_mientras_se_prepara_rechazado(api):
    api.mod._fijar(fase="preparando")
    r = _post(api)
    assert r.status_code == 409 and r.json()["codigo"] == "actualizacion_en_curso"


# ── lanzador ────────────────────────────────────────────────────────────────

def test_lanzador_no_abre_con_pedido_reciente_y_aparta_el_vencido(tmp_path):
    from autoclave import exe_unico
    log = MagicMock()
    pa.escribir_pedido_aplicar(tmp_path, {"version": V_NUEVA}, V_INST, "ing", ahora=1000.0)
    assert exe_unico.aplicacion_pendiente_frena(log, datos=tmp_path, ahora=1100.0) is True
    assert exe_unico.aplicacion_pendiente_frena(log, datos=tmp_path,
                                                ahora=1000.0 + pa.TOPE_PENDIENTE_S + 1) is False
    assert pa.aplicacion_pendiente(tmp_path, ahora=1100.0) is None


def test_lanzador_sin_reinicio_de_windows_anula_y_relanza(tmp_path):
    from autoclave import exe_unico
    pa.escribir_pedido_aplicar(tmp_path, {"version": V_NUEVA}, V_INST, "ing")
    (act.carpeta_pedido(tmp_path) / pa.SUBCARPETA_NUEVO).mkdir(parents=True)
    relanzados = []
    exe_unico.reiniciar_para_actualizar(["--x"], [1], MagicMock(), datos=tmp_path,
                                        reiniciar=lambda log: False, esperar=lambda: None,
                                        relanzar=lambda a, p, log=None: relanzados.append(a))
    assert relanzados == [["--x"]]
    assert pa.aplicacion_pendiente(tmp_path) is None
    assert not (act.carpeta_pedido(tmp_path) / pa.SUBCARPETA_NUEVO).exists()


def test_vigilancia_con_codigo_78_cierra_las_pantallas():
    proc = MagicMock()
    proc.poll.return_value = reinicio.CODIGO_ACTUALIZAR_REINICIAR
    avisos = []
    reinicio.vigilar_reinicios(lambda: proc, lambda: avisos.append("relanzar"), threading.Event(),
                               log=MagicMock(), al_reiniciar_software=lambda: avisos.append("cerrar"))
    assert avisos == ["cerrar"]


# ── rol verificar-actualizacion ─────────────────────────────────────────────

def test_rol_verificar_actualizacion(tmp_path, monkeypatch):
    from autoclave import _version as ver
    from autoclave.estacion import verificar_actualizacion as va
    monkeypatch.setattr(ver, "VERSION_SEMVER", V_INST)
    usb = _usb(tmp_path)
    datos = tmp_path / "data"
    pa.preparar(usb, pa.nombre_paquete(V_NUEVA), V_INST, datos)
    nuevo = act.carpeta_pedido(datos) / pa.SUBCARPETA_NUEVO
    res = tmp_path / "r.json"
    assert va.main(["--carpeta", str(nuevo), "--resultado", str(res)]) == 0
    assert json.loads(res.read_text())["version"] == V_NUEVA
    (nuevo / "Autoclave.exe").write_bytes(b"cambiado")
    assert va.main(["--carpeta", str(nuevo), "--resultado", str(res)]) == 3
    assert json.loads(res.read_text())["ok"] is False
    assert va.main([]) == 2


def test_arranque_ok_se_marca_al_construir_el_control_sin_esperar_al_modulo():
    import threading as th
    from autoclave.backend.arranque import secuencia
    ctx = MagicMock()
    ctx.verificar_instalacion.return_value = None
    marcas = []
    ctx.marcar_arranque_actualizacion_ok.side_effect = lambda: marcas.append("ok")
    conectado = {"n": 0}
    detener = th.Event()

    def es_conectada():   # el módulo E/S nunca conecta: se detiene a mano
        conectado["n"] += 1
        if conectado["n"] > 3:
            detener.set()
        return False
    ctx.es_conectada.side_effect = es_conectada
    registro = MagicMock()
    monkey = secuencia._correr_etapa
    try:
        secuencia._correr_etapa = lambda *a, **k: True
        secuencia.ejecutar_arranque(ctx, registro, al_cancelar_prueba=None,
                                    al_operable=lambda: None, detener=detener,
                                    esperar_interfaz=False, dormir=lambda s: None)
    finally:
        secuencia._correr_etapa = monkey
    assert marcas == ["ok"]


# ── SAF-B05 (cierre de la beta, 9-dic): sin marca en verificación, el
#    arranque se detiene antes de liberar el control ─────────────────────────

def _arrancar_con_marca(resultado_marca):
    """Corre la secuencia con el contexto doble; devuelve (registro, liberado)."""
    import threading as th
    from autoclave.backend.arranque import secuencia
    ctx = MagicMock()
    ctx.arranque_liberado = th.Event()
    if isinstance(resultado_marca, Exception):
        ctx.marcar_arranque_actualizacion_ok.side_effect = resultado_marca
    else:
        ctx.marcar_arranque_actualizacion_ok.return_value = resultado_marca
    ctx.es_conectada.return_value = True
    registro = MagicMock()
    registro.fallo_bloqueante = False
    monkey = secuencia._correr_etapa
    try:
        secuencia._correr_etapa = lambda *a, **k: True
        secuencia.ejecutar_arranque(ctx, registro, al_cancelar_prueba=None,
                                    al_operable=lambda: None, detener=th.Event(),
                                    esperar_interfaz=True, dormir=lambda s: None,
                                    reloj=lambda: 0.0)
    finally:
        secuencia._correr_etapa = monkey
    return registro, ctx


@pytest.mark.req("REQ-150")
@pytest.mark.parametrize("marca", [False, RuntimeError("marca")])
def test_saf_b05_sin_marca_en_verificacion_detiene_el_arranque(marca):
    from autoclave.backend.arranque import secuencia
    registro, ctx = _arrancar_con_marca(marca)
    registro.fallar.assert_called_once_with("conectando_modulos_es", secuencia.ARR_ACTUALIZACION)
    registro.completar.assert_not_called()
    assert not ctx.arranque_liberado.is_set()
    ctx.es_conectada.assert_not_called()


@pytest.mark.parametrize("marca", [True, None])
def test_saf_b05_con_marca_el_arranque_sigue(marca):
    registro, _ = _arrancar_con_marca(marca)
    registro.fallar.assert_not_called()
    registro.completar.assert_any_call("conectando_modulos_es")


def _resultado(datos, nombre, obj):
    carpeta = act.carpeta_pedido(datos)
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / nombre).write_text(obj if isinstance(obj, str) else json.dumps(obj),
                                  encoding="utf-8")


@pytest.mark.req("REQ-150")
@pytest.mark.parametrize("nombre", [pa.NOMBRE_RESULTADO_ASI, pa.NOMBRE_RESULTADO_ASI + ".visto"])
def test_saf_b05_en_verificacion_por_el_resultado_aplicada(tmp_path, nombre):
    datos = tmp_path / "data"
    assert pa.actualizacion_en_verificacion(datos, V_NUEVA) is False      # sin evidencia
    _resultado(datos, nombre, {"resultado": "aplicada", "version_nueva": V_NUEVA})
    assert pa.actualizacion_en_verificacion(datos, V_NUEVA) is True
    assert pa.actualizacion_en_verificacion(datos, V_INST) is False       # otra versión
    assert pa.marcar_arranque_ok(datos, V_NUEVA) is True
    assert pa.actualizacion_en_verificacion(datos, V_NUEVA) is False      # ya confirmada


@pytest.mark.parametrize("resultado", ["revertida", "rechazada"])
def test_saf_b05_resultado_no_aplicado_no_es_verificacion(tmp_path, resultado):
    datos = tmp_path / "data"
    _resultado(datos, pa.NOMBRE_RESULTADO_ASI, {"resultado": resultado, "version_nueva": V_NUEVA})
    assert pa.actualizacion_en_verificacion(datos, V_NUEVA) is False


def test_saf_b05_resultado_ilegible_falla_cerrado(tmp_path):
    datos = tmp_path / "data"
    _resultado(datos, pa.NOMBRE_RESULTADO_ASI, "{no es json")
    assert pa.actualizacion_en_verificacion(datos, V_NUEVA) is True


def test_saf_b05_marca_que_no_se_escribe_devuelve_false(tmp_path, monkeypatch):
    datos = tmp_path / "data"

    def falla(*a, **k):
        raise PermissionError("acceso denegado")
    monkeypatch.setattr(act, "_escribir_json", falla)
    assert pa.marcar_arranque_ok(datos, V_NUEVA) is False


def test_saf_b05_marca_que_no_se_relee_igual_devuelve_false(tmp_path, monkeypatch):
    datos = tmp_path / "data"
    monkeypatch.setattr(act, "_leer_json", lambda ruta: {"version": "otra"})
    assert pa.marcar_arranque_ok(datos, V_NUEVA) is False


@pytest.mark.req("REQ-150")
def test_saf_b05_contexto(tmp_path, monkeypatch):
    from autoclave.backend import context as ctx_mod
    from autoclave import _version as ver
    datos = tmp_path / "data"
    monkeypatch.setattr(ctx_mod, "app_root", lambda: tmp_path)
    contexto = SimpleNamespace()
    marcar = ctx_mod.BackendContext.marcar_arranque_actualizacion_ok
    assert marcar(contexto) is True                                       # se escribe
    monkeypatch.setattr(pa, "marcar_arranque_ok", lambda *a, **k: False)
    assert marcar(contexto) is True        # no se escribe, pero ya hay marca de esta versión
    (act.carpeta_pedido(datos) / pa.NOMBRE_ARRANQUE_OK).unlink()
    assert marcar(contexto) is True        # sin actualización en verificación: solo log
    _resultado(datos, pa.NOMBRE_RESULTADO_ASI + ".visto",
               {"resultado": "aplicada", "version_nueva": ver.VERSION_SEMVER})
    assert marcar(contexto) is False       # en verificación y sin marca


@pytest.mark.req("REQ-150")
def test_saf_b05_marca_de_verificacion_del_programa(tmp_path):
    """Revisión SAF-03: sin resultado legible en la carpeta de datos, la marca
    de <programa>\\.asi basta (Usuarios no la escribe)."""
    datos, programa = tmp_path / "data", tmp_path / "programa"
    ruta = programa / pa.SUBCARPETA_ASI_PROGRAMA / pa.NOMBRE_VERIFICANDO
    ruta.parent.mkdir(parents=True)
    assert pa.actualizacion_en_verificacion(datos, V_NUEVA, programa) is False
    ruta.write_text(json.dumps({"version": V_NUEVA}), encoding="ascii")
    assert pa.actualizacion_en_verificacion(datos, V_NUEVA, programa) is True
    assert pa.actualizacion_en_verificacion(datos, V_INST, programa) is False
    ruta.write_text("{roto", encoding="ascii")
    assert pa.actualizacion_en_verificacion(datos, V_INST, programa) is True   # falla cerrada
    assert pa.marcar_arranque_ok(datos, V_INST) is True
    assert pa.actualizacion_en_verificacion(datos, V_INST, programa) is False  # ya confirmada
