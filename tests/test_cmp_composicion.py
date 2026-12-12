"""CMP-01..06, CMP-08..12: composición de módulos, capacidad, mapa,
compactación y asignación por defecto del equipo (núcleo puro y archivos)."""

import json

import pytest

from autoclave.core.runtime import asignacion_io as aio
from autoclave.core.runtime import compactacion_io as cio
from autoclave.core.runtime import composicion_modulos as cm
from autoclave.protocols import modbus_link as ml


@pytest.fixture(autouse=True)
def _capacidad_base():
    aio.fijar_capacidad(None)
    yield
    aio.fijar_capacidad(None)


UN_DO = {"principal": "XAXX0A00G",
         "esclavos": ["GXAXX0A00", "GAXXXA000", "GXXAX00A0", "GXDXX0600"]}


# ── catálogo y normalización (CMP-01) ─────────────────────────────────────
@pytest.mark.req("CMP-01")
def test_base_normalizada_con_prefijos():
    comp = cm.normalizar({"principal": "M31-XAXX0A00G-U",
                          "esclavos": ["m31-gxaxx0a00-u", "GAXXXA000", "GXXAX00A0",
                                       "GXXAX00A0", "GXDXX0600"]})
    assert comp == cm.base()


@pytest.mark.req("CMP-01")
@pytest.mark.parametrize("comp, codigo", [
    ({"principal": "XAXX0A00G", "esclavos": ["GZZZZ0000"]}, "modelo_desconocido"),
    ({"principal": "GXAXX0A00", "esclavos": ["GAXXXA000"]}, "principal_invalido"),
    ({"principal": "XAXX0A00G", "esclavos": ["XAXX0A00G"]}, "modelo_desconocido"),
    ({"principal": "XAXX0A00G", "esclavos": []}, "sin_esclavos"),
    ({"principal": "XAXX0A00G", "esclavos": ["GXDXX0600", "GXDXX0600"]}, "pt100_multiple"),
    ({"principal": 3, "esclavos": []}, "formato"),
    ("x", "formato"),
])
def test_composiciones_rechazadas(comp, codigo):
    with pytest.raises(cm.ErrorComposicion) as e:
        cm.normalizar(comp)
    assert e.value.codigo == codigo


# ── capacidad (CMP-05) y compuerta ────────────────────────────────────────
@pytest.mark.req("CMP-05")
def test_capacidad_base_igual_a_los_puertos_de_siempre():
    cap = cm.capacidad(cm.base())
    assert cap == {"DI": 16, "DO": 32, "AI_TEMP": 6, "AI_PRES": 16}
    assert {g: len(r) for g, r in aio.puertos().items()} == cap


@pytest.mark.req("CMP-05")
def test_capacidad_con_un_solo_modulo_de_do():
    assert cm.capacidad(UN_DO)["DO"] == 16


@pytest.mark.req("CMP-05")
def test_fijar_capacidad_cambia_los_puertos_validos():
    aio.fijar_capacidad(cm.capacidad(UN_DO))
    assert aio.puertos_validos("DO") == tuple(range(1, 17))
    errores = aio.validar(aio.fabrica_codigo())
    assert {e["codigo"] for e in errores} == {"puerto_inexistente"}
    assert {e["funcion"] for e in errores} >= {"buzer_alarma", "cerrar_puerta_2"}
    aio.fijar_capacidad(None)
    assert aio.validar(aio.fabrica_codigo()) == []


def test_fijar_capacidad_rechaza_valores_raros():
    with pytest.raises(ValueError):
        aio.fijar_capacidad({"DI": 16, "DO": "32", "AI_TEMP": 6, "AI_PRES": 16})
    with pytest.raises(ValueError):
        aio.fijar_capacidad({"DI": 16, "DO": 32, "AI_TEMP": 6})


def test_compuerta_admite_la_base_y_las_que_no_la_superan():
    # 12-dic (opción B de Cristian Cubides, sin banco)
    assert cm.admitida(cm.base())
    assert cm.admitida(UN_DO)
    assert cm.admitida({"principal": "XAXX0A00G",      # otro orden: direcciones por tipo
                        "esclavos": ["GXAXX0A00", "GAXXXA000", "GXDXX0600", "GXXAX00A0"]})
    assert not cm.admitida({"principal": "XAXX0A00G", "esclavos": ["GZZZZ"]})
    # un grupo sin canales
    assert not cm.admitida({"principal": "XAXX0A00G",
                            "esclavos": ["GXAXX0A00", "GAXXXA000", "GXXAX00A0", "GXXAX00A0"]})
    # más DO que la base (48)
    assert not cm.admitida({"principal": "XAXX0A00G",
                            "esclavos": ["GXAXX0A00", "GAXXXA000", "GXXAX00A0", "GXXAX00A0",
                                         "GXXAX00A0", "GXDXX0600"]})


# ── mapa de direcciones (CMP-06) ──────────────────────────────────────────
@pytest.mark.req("CMP-06")
def test_mapa_base_coincide_con_las_direcciones_fijas_del_enlace():
    mapa = {m["modelo"] + str(m["id"]): m["canales"] for m in cm.mapa_direcciones(cm.base())}
    assert mapa["GXAXX0A000"]["AI"] == {"direccion": ml.DIR_PRES, "n": ml.N_PRES, "primer_puerto": 1}
    assert mapa["GAXXXA0001"]["DI"] == {"direccion": ml.DIR_DI, "n": ml.N_DI, "primer_puerto": 1}
    assert mapa["GXXAX00A02"]["DO"]["direccion"] == ml.DIR_DO
    assert mapa["GXXAX00A03"]["DO"] == {"direccion": ml.DIR_DO + 16, "n": 16, "primer_puerto": 17}
    assert mapa["GXDXX06004"]["PT100"] == {"direccion": ml.DIR_TEMP, "n": ml.N_TEMP,
                                           "primer_puerto": 1}
    total_do = sum(m["canales"].get("DO", {}).get("n", 0) for m in cm.mapa_direcciones(cm.base()))
    assert total_do == ml.N_DO


@pytest.mark.req("CMP-06")
def test_mapa_sin_un_modulo_de_do_no_mueve_los_otros_tipos():
    base = {m["modelo"]: m["canales"] for m in cm.mapa_direcciones(cm.base())}
    uno = {m["modelo"]: m["canales"] for m in cm.mapa_direcciones(UN_DO)}
    for modelo, tipo in (("GXAXX0A00", "AI"), ("GAXXXA000", "DI"), ("GXDXX0600", "PT100")):
        assert uno[modelo][tipo] == base[modelo][tipo]
    assert uno["GXXAX00A0"]["DO"] == {"direccion": 0x0000, "n": 16, "primer_puerto": 1}


@pytest.mark.req("CMP-06")
def test_mapa_ai_como_expansion_en_otra_posicion_empieza_en_cero():
    comp = {"principal": "XAXX0A00G", "esclavos": ["GAXXXA000", "GXXAX00A0", "GXAXX0A00"]}
    ai = [m for m in cm.mapa_direcciones(comp) if m["modelo"] == "GXAXX0A00"][0]
    assert ai["canales"]["AI"]["direccion"] == 0x0000


# ── archivo (CMP-02, CMP-04, CMP-R06) ─────────────────────────────────────
@pytest.mark.req("CMP-04")
def test_sin_archivo_rige_la_base(tmp_path):
    arch = cm.ArchivoComposicion(tmp_path / "composicion_modulos.json")
    leida = arch.leer()
    assert leida["migrada"] is True
    assert cm.normalizar(leida) == cm.base()


@pytest.mark.req("CMP-02")
def test_guardar_respalda_y_registra(tmp_path):
    arch = cm.ArchivoComposicion(tmp_path / "composicion_modulos.json")
    assert arch.guardar(cm.base(), "ingeniero", "instalacion") == {}
    assert arch.leer()["confirmado_por"] == "ingeniero"
    anterior = arch.guardar(cm.base(), "otro", "opciones")
    assert anterior["confirmado_por"] == "ingeniero"
    assert list(tmp_path.glob("composicion_modulos.json.*.bak"))
    lineas = [json.loads(l) for l in arch.ruta_registro.read_text(encoding="utf-8").splitlines()]
    assert [l["origen"] for l in lineas] == ["instalacion", "opciones"]
    assert lineas[0]["anterior"] is None
    assert lineas[1]["anterior"]["esclavos"] == cm.base()["esclavos"]


@pytest.mark.req("CMP-02")
def test_guardar_rechaza_un_modelo_fuera_del_catalogo_sin_escribir(tmp_path):
    arch = cm.ArchivoComposicion(tmp_path / "composicion_modulos.json")
    with pytest.raises(cm.ErrorComposicion):
        arch.guardar({"principal": "XAXX0A00G", "esclavos": ["NUEVO"]}, "x", "opciones")
    assert not arch.existe()


@pytest.mark.parametrize("contenido", [
    "{no es json", json.dumps({"formato": 9, "principal": "XAXX0A00G", "esclavos": ["GXAXX0A00"]}),
    json.dumps({"formato": 1, "principal": "XAXX0A00G", "esclavos": ["DESCONOCIDO"]}),
])
def test_archivo_danado_es_error_nunca_la_base(tmp_path, contenido):
    ruta = tmp_path / "composicion_modulos.json"
    ruta.write_text(contenido, encoding="utf-8")
    with pytest.raises(cm.ErrorComposicion) as e:
        cm.ArchivoComposicion(ruta).leer()
    assert e.value.codigo == "archivo_invalido"


# ── necesidad, capacidad y compactación (CMP-08..10) ──────────────────────
IO_UNA_PUERTA = {
    "DI": ["aire_comprimido", "presion_agua", "puerta_1_cerrada", "puerta_1_abierta",
           "atrapamiento_puerta_1", "paro_emergencia", "suministro_electrico"],
    "DO": ["vapor_caldera", "vapor_camara", "descompresion_rapida", "descompresion_lenta",
           "aire_atmosferico_camara", "abrir_puerta_1", "cerrar_puerta_1", "buzer_alarma",
           "aire_comprimido_chaqueta"],
    "AI": ["temp_camara", "temp_drenaje", "pres_camara"],
}


@pytest.mark.req("CMP-08")
def test_necesidad_cuenta_por_grupo_sin_retiradas():
    n = cio.necesidad(IO_UNA_PUERTA)
    assert n == {"DI": 7, "DO": 8, "AI_TEMP": 2, "AI_PRES": 1}


@pytest.mark.req("CMP-09")
def test_faltantes_por_grupo():
    assert cm.faltantes({"DO": 24, "DI": 3}, cm.capacidad(UN_DO)) == {"DO": (24, 16)}
    assert cm.faltantes({"DO": 16}, cm.capacidad(UN_DO)) == {}


@pytest.mark.req("CMP-10")
def test_compactar_conserva_el_orden_y_deja_las_habilitadas_al_principio():
    fab = aio.fabrica_codigo()
    comp = cio.compactar(fab, IO_UNA_PUERTA, cm.capacidad(cm.base()))
    assert aio.validar(comp) == []
    do = comp["DO"]
    # SAF-02: dentro de cada bloque de común de 8 relés, habilitadas primero
    # en orden de fábrica, luego las no usadas
    for b in range(4):
        en_bloque = sorted((p, f) for f, p in fab["DO"].items() if (p - 1) // 8 == b)
        habil = [f for _, f in en_bloque if f in IO_UNA_PUERTA["DO"]
                 or aio.canonico(f) in IO_UNA_PUERTA["DO"]]
        resto = [f for _, f in en_bloque if f not in habil]
        assert [do[f] for f in habil + resto] == list(range(8 * b + 1, 8 * b + 1 + len(en_bloque)))
    assert comp["AI"]["temp_camara"] == 1 and comp["AI"]["temp_drenaje"] == 2
    assert comp["AI"]["pres_camara"] == 1
    assert comp["DI"]["paro_emergencia"] == 6


@pytest.mark.req("CMP-10")
def test_compactar_perfil_completo_no_mueve_nada_en_orden():
    fab = aio.fabrica_codigo()
    todo = {t: list(fab[t]) for t in aio.TIPOS}
    comp = cio.compactar(fab, todo, cm.capacidad(cm.base()))
    for f, p in fab["DO"].items():
        assert (comp["DO"][f] - 1) // 8 == (p - 1) // 8


@pytest.mark.req("CMP-10")
def test_ninguna_salida_cambia_de_comun_y_el_buzzer_sigue_en_do_25():
    """SAF-02 de la revisión: el buzzer de 24 VDC está solo en el común
    25-32 (decisión 4 de la tanda 19)."""
    fab = aio.fabrica_codigo()
    for io in (IO_UNA_PUERTA, {t: list(fab[t]) for t in aio.TIPOS},
               {"DI": ["paro_emergencia"], "DO": ["vapor_camara", "buzer_alarma"],
                "AI": ["temp_camara"]}):
        comp = cio.compactar(fab, io, cm.capacidad(cm.base()))
        assert comp["DO"]["buzer_alarma"] == 25
        assert all((comp["DO"][f] - 1) // 8 == (p - 1) // 8 for f, p in fab["DO"].items())


@pytest.mark.req("CMP-09")
def test_compactar_sin_capacidad_falla_con_el_faltante():
    fab = aio.fabrica_codigo()
    todo = {t: list(fab[t]) for t in aio.TIPOS}
    with pytest.raises(aio.ErrorAsignacion) as e:
        cio.compactar(fab, todo, {**cm.capacidad(cm.base()), "DO": 16})
    assert e.value.errores[0]["codigo"] == "capacidad_insuficiente"
    assert e.value.errores[0]["necesidad"] == 23


def test_compactar_sin_lugar_para_las_no_usadas_falla():
    fab = aio.fabrica_codigo()
    with pytest.raises(aio.ErrorAsignacion) as e:
        cio.compactar(fab, IO_UNA_PUERTA, {**cm.capacidad(cm.base()), "DO": 16})
    assert e.value.errores[0]["codigo"] == "sin_puerto"


def test_defecto_sin_una_funcion_nueva_la_agrega_en_su_puerto_de_fabrica(tmp_path):
    """SAF-10: una función que una actualización agregó va a su puerto de
    fábrica si está libre en su grupo."""
    fab = aio.fabrica_codigo()
    arch = cio.ArchivoDefectoEquipo(tmp_path / "d.json")
    arch.guardar(fab, "x")
    datos = json.loads(arch.ruta.read_text(encoding="utf-8"))
    del datos["asignacion"]["DO"]["buzer_alarma"]
    arch.ruta.write_text(json.dumps(datos), encoding="utf-8")
    assert arch.leer()["DO"]["buzer_alarma"] == 25
    datos["asignacion"]["DO"]["vapor_camara"] = 25
    arch.ruta.write_text(json.dumps(datos), encoding="utf-8")
    with pytest.raises(aio.ErrorAsignacion) as e:
        arch.leer()
    assert e.value.errores[0]["codigo"] == "defecto_incompleto"


@pytest.mark.req("CMP-14")
def test_pendientes_de_instalacion_todas_las_salidas_y_entradas_movidas():
    fab = aio.fabrica_codigo()
    comp = cio.compactar(fab, IO_UNA_PUERTA, cm.capacidad(cm.base()))
    pend = cio.pendientes_instalacion(fab, comp, IO_UNA_PUERTA)
    for f in IO_UNA_PUERTA["DO"][:-1]:
        assert aio.clave("DO", aio.canonico(f)) in pend
    assert "paro_emergencia" in pend           # DI 11 -> DI 06
    assert "aire_comprimido" not in pend       # DI 01 -> DI 01
    assert "temp_camara" not in pend


@pytest.mark.req("CMP-11")
def test_listado_de_cableado_solo_habilitadas_por_grupo():
    fab = aio.fabrica_codigo()
    comp = cio.compactar(fab, IO_UNA_PUERTA, cm.capacidad(cm.base()))
    filas = cio.listado(comp, IO_UNA_PUERTA, fab)
    assert [f["etiqueta"] for f in filas if f["grupo"] == "DO"] == [
        "DO 01", "DO 02", "DO 03", "DO 04", "DO 09", "DO 17", "DO 18", "DO 25"]
    assert [f["etiqueta"] for f in filas if f["grupo"] == "AI_TEMP"] == ["RTD 01", "RTD 02"]
    texto = cio.texto_listado(filas, encabezado="Equipo X")
    assert texto.startswith("Equipo X")
    assert "DO 25  buzer_alarma" in texto and "[RTD]" in texto


# ── por defecto del equipo (CMP-12) ───────────────────────────────────────
@pytest.mark.req("CMP-12")
def test_defecto_del_equipo_ida_y_vuelta(tmp_path):
    fab = aio.fabrica_codigo()
    comp = cio.compactar(fab, IO_UNA_PUERTA, cm.capacidad(cm.base()))
    arch = cio.ArchivoDefectoEquipo(tmp_path / "asignacion_defecto_equipo.json")
    assert arch.leer() is None
    arch.guardar(comp, "instalacion")
    assert arch.leer() == comp


@pytest.mark.parametrize("contenido", [
    "x", json.dumps({"formato": 1, "asignacion": {"DI": {"paro_emergencia": 99}, "DO": {}, "AI": {}}}),
    json.dumps({"formato": 2, "asignacion": {}}),
])
def test_defecto_danado_es_error(tmp_path, contenido):
    ruta = tmp_path / "asignacion_defecto_equipo.json"
    ruta.write_text(contenido, encoding="utf-8")
    with pytest.raises(aio.ErrorAsignacion):
        cio.ArchivoDefectoEquipo(ruta).leer()
