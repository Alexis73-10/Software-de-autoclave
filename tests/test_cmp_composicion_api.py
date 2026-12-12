"""CMP-13, CMP-14: cambio de la composición de módulos desde Opciones (API).
Solo el ingeniero, fuera de ciclo, con salidas apagadas, sin reinicio de
módulo pendiente y con la autonegociación hecha; persiste, audita, deja todas
las salidas habilitadas sin verificar y reinicia el control. Hasta el banco
solo se admite la composición base."""

import json

import pytest

from autoclave.core.runtime import asignacion_io as aio
from autoclave.core.runtime import composicion_modulos as cm
from autoclave.state_machine.machine.enum_global import GlobalState
from tests.test_r8_reasignacion_api import CLAVE, _auditoria, api  # noqa: F401

BASE_LEIDA = ["GXAXX0A00", "GAXXXA000", "GXXAX00A0", "GXXAX00A0", "GXDXX0600", "NONE"]


@pytest.fixture(autouse=True)
def _limpio():
    aio.restablecer_memoria_fabrica_codigo()
    aio.fijar_capacidad(None)
    yield
    aio.restablecer_memoria_fabrica_codigo()
    aio.fijar_capacidad(None)


def _modulo(ctx, detectada=BASE_LEIDA, codigo=0, mascara=0, do=None, pendiente=False):
    ctx.serial.get_diagnostico.return_value = {"modulos": {
        "modelos": {"principal": "XAXX0A00G", "expansiones": detectada[:5], "detectada": detectada},
        "codigo_error": codigo, "mascara_expansores": mascara}}
    ctx.serial.get_state.return_value = {"do": do if do is not None else [0] * 32}
    ctx.serial.reinicio_modulo_pendiente.return_value = pendiente
    ctx.archivo_composicion = cm.ArchivoComposicion(
        ctx.archivo_asignacion.ruta.with_name(cm.NOMBRE_ARCHIVO))


def _confirmar(cliente, cab, esclavos=None, **extra):
    cuerpo = {"esclavos": esclavos if esclavos is not None else BASE_LEIDA[:5], "clave": CLAVE,
              "confirmar": True, **extra}
    return cliente.post("/io/composition", json=cuerpo, headers=cab)


@pytest.mark.req("CMP-13")
def test_get_muestra_vigente_y_detectada(api):
    cliente, _srv, ctx, cab, _p = api
    _modulo(ctx)
    d = cliente.get("/io/composition", headers=cab()).json()
    assert d["vigente"]["migrada"] is True
    assert d["detectada"]["esclavos"] == BASE_LEIDA[:5]
    assert d["detectada"]["en_catalogo"] == [True] * 5
    assert d["iguales"] is True and d["rechazo"] == "" and d["editable"] is True
    assert d["detectada"]["capacidad"]["DO"] == 32


@pytest.mark.req("CMP-13")
@pytest.mark.parametrize("rol", ["tecnico", "admin"])
def test_solo_el_ingeniero(api, rol):
    cliente, _srv, ctx, cab, pedidos = api
    _modulo(ctx)
    assert cliente.get("/io/composition", headers=cab(rol, "tomas")).status_code == 403
    assert _confirmar(cliente, cab(rol, "tomas")).status_code == 403
    assert not ctx.archivo_composicion.existe() and pedidos == []


@pytest.mark.req("CMP-13")
def test_confirmar_persiste_audita_marca_salidas_y_reinicia(api):
    cliente, _srv, ctx, cab, pedidos = api
    _modulo(ctx)
    r = _confirmar(cliente, cab(), confirmar=False)
    assert r.status_code == 428
    r = _confirmar(cliente, cab())
    assert r.status_code == 200, r.text
    assert r.json()["reinicio"] is True and r.json()["puertos_inexistentes"] == []
    leida = ctx.archivo_composicion.leer()
    assert leida["esclavos"] == BASE_LEIDA[:5] and leida["confirmado_por"] == "ines"
    [fila] = _auditoria(ctx, "composicion_modulos_cambiada")
    assert "GXXAX00A0" in fila["valor_nuevo"] and "(sin confirmar)" in fila["valor_anterior"]
    datos = json.loads(ctx.archivo_asignacion.ruta.read_text(encoding="utf-8"))
    # sin perfil, io_enabled del YAML: todas sus salidas quedan sin verificar
    assert "vapor_camara" in datos["verificacion_pendiente"]
    assert datos["cambios"] == {}
    ctx.control_loop.iniciar_apagado.assert_called_once()
    assert pedidos


@pytest.mark.req("CMP-13")
def test_rechazado_en_ciclo(api):
    cliente, _srv, ctx, cab, pedidos = api
    _modulo(ctx)
    ctx.estado.get_machine_state.return_value = GlobalState.CICLO
    r = _confirmar(cliente, cab())
    assert r.status_code == 409 and r.json()["motivo"] == "ciclo"
    assert not ctx.archivo_composicion.existe() and pedidos == []


@pytest.mark.req("CMP-13")
@pytest.mark.parametrize("modulo, codigo", [
    ({"do": [0] * 5 + [1] + [0] * 26}, "salidas_encendidas"),
    ({"pendiente": True}, "reinicio_modulo_pendiente"),
    ({"codigo": 2}, "negociacion_pendiente"),
    ({"mascara": 4}, "negociacion_pendiente"),
    ({"detectada": ["GXAXX0A00", "GAXXXA000", "GXXAX00A0", "GXXAX00A0", "NONE"]},
     "composicion_no_admitida"),               # sin PT100 (12-dic)
    ({"detectada": ["GXAXX0A00", "GZZZZ0000", "NONE"]}, "composicion_modelo_desconocido"),
    ({"detectada": []}, "sin_deteccion"),
])
def test_rechazos(api, modulo, codigo):
    cliente, _srv, ctx, cab, pedidos = api
    _modulo(ctx, **modulo)
    esclavos = [m for m in modulo.get("detectada", BASE_LEIDA) if m != "NONE"]
    r = _confirmar(cliente, cab(), esclavos=esclavos)
    assert r.status_code == 409 and r.json()["codigo"] == codigo, r.text
    assert not ctx.archivo_composicion.existe() and pedidos == []


def test_lo_confirmado_debe_ser_lo_detectado(api):
    cliente, _srv, ctx, cab, pedidos = api
    _modulo(ctx)
    r = _confirmar(cliente, cab(), esclavos=BASE_LEIDA[:4])
    assert r.status_code == 409 and r.json()["codigo"] == "composicion_cambio"


def test_reautenticacion(api):
    cliente, _srv, ctx, cab, pedidos = api
    _modulo(ctx)
    r = _confirmar(cliente, cab(), clave="mala")
    assert r.status_code == 403
    assert not ctx.archivo_composicion.existe() and pedidos == []


@pytest.mark.req("CMP-13")
def test_capacidad_insuficiente_para_el_perfil(api, monkeypatch):
    """CMP-13 e): la necesidad del perfil supera la capacidad detectada. Con
    la compuerta del banco solo se ve si la necesidad supera la base."""
    import autoclave.backend.server_reasignacion as sr
    cliente, _srv, ctx, cab, pedidos = api
    _modulo(ctx)
    monkeypatch.setattr(sr, "_necesidad", lambda: {"DI": 3, "DO": 40, "AI_TEMP": 1, "AI_PRES": 1})
    r = _confirmar(cliente, cab())
    assert r.status_code == 409 and r.json()["codigo"] == "capacidad_insuficiente"
    assert r.json()["faltantes"] == {"DO": {"necesidad": 40, "capacidad": 32}}


def test_composicion_con_asignacion_danada_no_la_reescribe(api):
    """SAF-03 de la revisión."""
    cliente, _srv, ctx, cab, pedidos = api
    _modulo(ctx)
    ctx.archivo_asignacion.ruta.parent.mkdir(parents=True, exist_ok=True)
    ctx.archivo_asignacion.ruta.write_text("{roto", encoding="utf-8")
    r = _confirmar(cliente, cab())
    assert r.status_code == 409 and r.json()["codigo"] == "asignacion_invalida"
    assert ctx.archivo_asignacion.ruta.read_text(encoding="utf-8") == "{roto"
    assert not ctx.archivo_composicion.existe() and pedidos == []


def test_lo_pendiente_del_archivo_no_se_pierde(api):
    """SAF-05: la marca del archivo se conserva aunque el contexto no la tenga."""
    cliente, _srv, ctx, cab, _p = api
    _modulo(ctx)
    ctx.archivo_asignacion.guardar({}, "instalacion", ["paro_emergencia"])
    ctx.asignacion_pendiente = []
    assert _confirmar(cliente, cab()).status_code == 200
    datos = json.loads(ctx.archivo_asignacion.ruta.read_text(encoding="utf-8"))
    assert "paro_emergencia" in datos["verificacion_pendiente"]


@pytest.mark.parametrize("danado", ["composicion", "defecto"])
def test_reasignar_con_configuracion_bloqueada_se_rechaza(api, danado):
    """SAF-03: con la composición o la asignación por defecto dañadas no se
    escribe la asignación (los cambios saldrían contra otra base)."""
    from autoclave.core.runtime import compactacion_io as cio
    cliente, _srv, ctx, cab, pedidos = api
    _modulo(ctx)
    carpeta = ctx.archivo_asignacion.ruta.parent
    carpeta.mkdir(parents=True, exist_ok=True)
    nombre = cm.NOMBRE_ARCHIVO if danado == "composicion" else cio.NOMBRE_ARCHIVO
    (carpeta / nombre).write_text("{roto", encoding="utf-8")
    cuerpo = {"cambios": {"vapor_camara": 27}, "clave": CLAVE, "confirmar": True}
    r = cliente.post("/io/assignment", json=cuerpo, headers=cab())
    assert r.status_code == 409 and r.json()["codigo"] == "configuracion_bloqueada"
    r = cliente.post("/io/assignment/factory", json={"clave": CLAVE, "confirmar": True}, headers=cab())
    assert r.status_code == 409 and r.json()["codigo"] == "configuracion_bloqueada"
    assert not ctx.archivo_asignacion.existe() and pedidos == []


def test_respaldo_lleva_la_asignacion_completa_y_no_mezcla_bases(api):
    """SAF-04: un respaldo de un equipo compactado restaurado en uno sin la
    asignación por defecto da la misma asignación completa."""
    import autoclave.backend.server_reasignacion as sr
    from autoclave.core.runtime import compactacion_io as cio
    cliente, _srv, ctx, cab, _p = api
    fab = aio.fabrica_codigo()
    io = {"DI": ["paro_emergencia"], "DO": ["vapor_camara", "buzer_alarma"], "AI": ["temp_camara"]}
    comp = cio.compactar(fab, io, cm.capacidad(cm.base()))
    defecto = cio.ArchivoDefectoEquipo(ctx.archivo_asignacion.ruta.with_name(cio.NOMBRE_ARCHIVO))
    defecto.guardar(comp, "instalacion")
    ctx.archivo_asignacion.guardar({**cio.cambios_respecto_a(fab, comp), "vapor_camara": 27}, "ing", [])
    contenido = sr.contenido_respaldo()
    assert b"asignacion_completa" in contenido
    defecto.ruta.unlink()                     # otro disco: sin la asignación por defecto
    cambios = sr.validar_respaldo(contenido)
    resultado = aio.combinar(fab, cambios)
    esperado = aio.combinar(comp, {"vapor_camara": 27})
    assert resultado == esperado


@pytest.mark.req("CMP-13")
def test_puertos_inexistentes_se_informan(api, monkeypatch):
    """D8: con una capacidad menor, la función en un puerto que no existe se
    informa (el arranque la bloqueará con CONFIGURACION_INVALIDA)."""
    import autoclave.backend.server_reasignacion as sr
    assert sr._puertos_inexistentes({"DI": 16, "DO": 16, "AI_TEMP": 6, "AI_PRES": 16}) == sorted(
        aio.clave("DO", f) for f, p in aio.fabrica_codigo()["DO"].items() if p > 16)
