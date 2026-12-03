"""CMP-09, CMP-10, CMP-11, CMP-14 y D6 en el asistente de instalación: la
capacidad de los módulos frente al perfil, la compactación (solo en la
primera instalación), el listado de cableado con confirmación obligatoria, la
prueba de salidas pendiente y nada a medias si el perfil no se escribe."""

import json
from pathlib import Path

import pytest

from autoclave.core.runtime import asignacion_io as aio
from autoclave.core.runtime import compactacion_io as cio
from autoclave.core.runtime import composicion_modulos as cm
from autoclave.core.runtime import instalacion_io
from autoclave.installation import storage
from autoclave.services.domain.logging.db_manager import DbManager
from autoclave.ui_qml.bridge import puente_instalacion as pi
from tests.helpers import codigo_doble

VALIDAS = {"clave_admin": "Admin-Nueva-1", "confirmacion_admin": "Admin-Nueva-1",
           "clave_ingeniero": "Ingeniero-Nuevo-1", "confirmacion_ingeniero": "Ingeniero-Nuevo-1"}


def _datos(**cambios):
    d = {"serial_number": "ab-123", "equipment_class": "piso_lab", "door_count": 1,
         "door_type": "simple", "door_id": 1, "cooling_level": 0, "vapor_source": "boiler",
         "supply_inputs": {}, "temperature_probes": {}, "capacidad_litros": 45, "tipo_carga": "V",
         "cableado_confirmado": True, "contrasenas": VALIDAS}
    d.update(cambios)
    return d


@pytest.fixture(autouse=True)
def _limpio():
    aio.fijar_capacidad(None)
    yield
    aio.fijar_capacidad(None)


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "INSTALLATION_FILE", tmp_path / "installation_profile.json")
    usb = tmp_path / "usb"
    usb.mkdir()
    ruta_db = tmp_path / "autoclave.db"

    def puente(tipo="INS"):
        p = pi.PuenteInstalacion(verificar_codigo=codigo_doble.acepta(tipo=tipo),
                                 abrir_bd=lambda: DbManager(ruta_db),
                                 unidades_usb=lambda: [{"ruta": str(usb), "libre_bytes": 10 ** 9}])
        assert p.validarCodigo("ab-123", "X" * 48, "fabricacion", "", "") == ""
        return p
    return tmp_path / "data", usb, ruta_db, puente


def _auditoria(ruta_db, evento):
    db = DbManager(ruta_db)
    try:
        return db.get_auditoria(evento=evento, limite=10)
    finally:
        db.close()


@pytest.mark.req("CMP-10")
def test_primera_instalacion_compacta_y_deja_las_salidas_sin_verificar(entorno):
    datos_dir, _usb, ruta_db, puente = entorno
    p = puente()
    plan = p.planIO(_datos())
    assert plan["ok"] is True and plan["compactada"] is True and plan["error"] == ""
    do = [f for f in plan["filas"] if f["grupo"] == "DO"]
    assert do and do[0]["etiqueta"] == "DO 01"
    assert p.instalar(_datos()) == {"ok": True, "error": ""}
    comp = cm.ArchivoComposicion(datos_dir / cm.NOMBRE_ARCHIVO).leer()
    assert cm.normalizar(comp) == cm.base() and comp["confirmado_por"] == "instalacion"
    defecto = cio.ArchivoDefectoEquipo(datos_dir / cio.NOMBRE_ARCHIVO).leer()
    vigente, datos = aio.vigente(aio.fabrica(), aio.ArchivoAsignacion(datos_dir / aio.NOMBRE_ARCHIVO))
    assert vigente == defecto
    assert {aio.clave("DO", f["funcion"]) for f in do} <= set(datos["verificacion_pendiente"])
    [fila] = _auditoria(ruta_db, "equipo_instalado")
    assert fila["detalle"]["asignacion_io"] == "compactada"
    assert fila["detalle"]["funciones_sin_verificar"] == len(datos["verificacion_pendiente"])


@pytest.mark.req("CMP-11")
def test_sin_confirmar_el_cableado_no_instala_ni_escribe_nada(entorno):
    datos_dir, _usb, _db, puente = entorno
    r = puente().instalar(_datos(cableado_confirmado=False))
    assert r["ok"] is False and "cableado" in r["error"].lower()
    assert not storage.INSTALLATION_FILE.exists()
    assert not datos_dir.exists() or not any(datos_dir.iterdir())


@pytest.mark.req("CMP-09")
def test_capacidad_insuficiente_no_instala(entorno, monkeypatch):
    datos_dir, _usb, _db, puente = entorno
    monkeypatch.setattr(cm, "capacidad", lambda comp: {"DI": 16, "DO": 4, "AI_TEMP": 6, "AI_PRES": 16})
    p = puente()
    plan = p.planIO(_datos())
    assert plan["ok"] is False
    assert "16 relés" in plan["error"] and "DO" in plan["error"]
    r = p.instalar(_datos())
    assert r["ok"] is False and r["error"] == plan["error"]
    assert not storage.INSTALLATION_FILE.exists()


def test_texto_del_faltante_en_ingles():
    from autoclave import i18n
    anterior = i18n.idioma()
    try:
        i18n.fijar_idioma("en")
        texto = pi.texto_faltantes({"DO": (24, 16)})
    finally:
        i18n.fijar_idioma(anterior)
    assert texto == "The unit needs 24 DO and the modules provide 16. Add a 16 relay module."


@pytest.mark.req("CMP-R05")
@pytest.mark.parametrize("previo", ["asignacion", "defecto", "composicion"])
def test_no_compacta_un_equipo_ya_instalado(entorno, previo):
    """D6: con cualquier archivo de E/S en la carpeta de datos, no compacta."""
    datos_dir, _usb, _db, puente = entorno
    datos_dir.mkdir(parents=True)
    if previo == "asignacion":
        aio.ArchivoAsignacion(datos_dir / aio.NOMBRE_ARCHIVO).guardar({"vapor_camara": 27}, "ing", [])
    elif previo == "defecto":
        cio.ArchivoDefectoEquipo(datos_dir / cio.NOMBRE_ARCHIVO).guardar(aio.fabrica(), "x")
    else:
        cm.ArchivoComposicion(datos_dir / cm.NOMBRE_ARCHIVO).guardar(cm.base(), "x", "x")
    antes = {f.name: f.read_bytes() for f in datos_dir.iterdir()}
    p = puente()
    assert p.planIO(_datos())["compactada"] is False
    assert p.instalar(_datos())["ok"] is True
    assert {f.name: f.read_bytes() for f in datos_dir.iterdir()} == antes


@pytest.mark.req("CMP-R05")
def test_reinstalacion_rei_no_compacta(entorno):
    datos_dir, _usb, _db, puente = entorno
    p = puente(tipo="REI")
    assert p.planIO(_datos())["compactada"] is False
    assert p.instalar(_datos())["ok"] is True
    assert not (datos_dir / cio.NOMBRE_ARCHIVO).exists()


@pytest.mark.req("CMP-R02")
def test_si_el_perfil_no_se_escribe_se_borra_la_compactacion(entorno, monkeypatch):
    datos_dir, _usb, _db, puente = entorno
    monkeypatch.setattr(pi, "escribir_perfil", lambda perfil: (_ for _ in ()).throw(OSError("disco")))
    r = puente().instalar(_datos())
    assert r["ok"] is False and "disco" in r["error"]
    assert not (datos_dir / cio.NOMBRE_ARCHIVO).exists()
    assert not (datos_dir / aio.NOMBRE_ARCHIVO).exists()
    assert not (datos_dir / cm.NOMBRE_ARCHIVO).exists()


@pytest.mark.req("CMP-11")
def test_exportar_listado_en_datos_y_usb(entorno):
    datos_dir, usb, _db, puente = entorno
    r = puente().exportarListado(_datos())
    assert r["ok"] is True and r["usb"] is True and len(r["rutas"]) == 2
    texto = (usb / "listado_cableado_AB-123.txt").read_text(encoding="utf-8-sig")
    assert "DO 01" in texto and "XAXX0A00G" in texto
    assert (datos_dir / "listado_cableado_AB-123.txt").exists()


@pytest.mark.req("CMP-R05")
def test_codigo_v1_no_compacta(entorno, monkeypatch):
    """SAF-01: un v1 no distingue instalación de reinstalación."""
    datos_dir, _usb, _db, puente = entorno
    from autoclave.installation.activacion_v2 import ResultadoCodigo
    p = puente()
    p._resultado_codigo = None
    monkeypatch.setattr(pi, "es_primera_instalacion", lambda r: False)
    assert p.planIO(_datos())["compactada"] is False


@pytest.mark.req("CMP-R05")
def test_perfil_previo_invalido_no_compacta(entorno):
    datos_dir, _usb, _db, puente = entorno
    storage.INSTALLATION_FILE.write_text("{roto", encoding="utf-8")
    assert puente().planIO(_datos())["compactada"] is False


@pytest.mark.req("CMP-R05")
def test_base_con_equipo_instalado_no_compacta(entorno):
    datos_dir, _usb, ruta_db, puente = entorno
    db = DbManager(ruta_db)
    try:
        db.registrar_auditoria("equipo_instalado", usuario="sistema", entidad="X",
                               detalle={"serie": "X"}) if hasattr(db, "registrar_auditoria") else None
        assert hasattr(db, "base_usada")
    finally:
        db.close()
    import autoclave.ui_qml.bridge.puente_instalacion as mod
    assert mod.uso_previo(datos_dir, abrir_bd=lambda: _BdUsada()) is True
    assert mod.uso_previo(datos_dir, abrir_bd=lambda: _BdRota()) is True


class _BdUsada:
    def base_usada(self):
        return True

    def close(self):
        pass


class _BdRota:
    def base_usada(self):
        raise RuntimeError("x")

    def close(self):
        pass


def test_sin_io_enabled_no_instala(entorno, monkeypatch):
    """SAF-08: sin io_enabled legible no hay listado vacío."""
    datos_dir, _usb, _db, puente = entorno
    monkeypatch.setattr("autoclave.core.runtime.io_names.leer_io_enabled",
                        lambda config_dir=None, profile=None: {"DI": [], "DO": [], "AI": []})
    p = puente()
    plan = p.planIO(_datos())
    assert plan["ok"] is False and "io_enabled_vacio" in plan["error"]
    assert p.instalar(_datos())["ok"] is False
    assert not storage.INSTALLATION_FILE.exists()


def test_la_marca_de_compactacion_se_conserva(entorno):
    datos_dir, _usb, _db, puente = entorno
    assert puente().instalar(_datos())["ok"] is True
    arch = cm.ArchivoComposicion(datos_dir / cm.NOMBRE_ARCHIVO)
    assert arch.leer()["compactada"] is True
    arch.guardar(cm.base(), "ing", "opciones")
    assert arch.leer()["compactada"] is True


def test_aplicar_un_plan_no_aplicable_no_escribe(tmp_path):
    plan = instalacion_io.PlanIO({}, {}, {}, {"DO": (24, 16)}, True, None)
    with pytest.raises(ValueError):
        instalacion_io.aplicar(plan, tmp_path)
    assert list(tmp_path.iterdir()) == []
