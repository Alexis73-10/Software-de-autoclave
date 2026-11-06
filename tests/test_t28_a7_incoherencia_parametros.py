# tests/test_t28_a7_incoherencia_parametros.py
#
# A7 (tanda 28): el rechazo de coherencia de Parámetros del equipo dice la
# regla rota. Antes un solo código "incoherente" se mostraba siempre con el
# texto de empaque, también al subir `presion_suministro_vapor`.
#   - ConfigManager: `incoherente_empaque` / `incoherente_limites` (con `regla`);
#   - 422 con el detalle de la regla y los valores propuestos;
#   - texto es/en propio por regla y valores del 422 para rellenarlo;
#   - rango efectivo (min_efectivo/max_efectivo) = lo que valida la misma función;
#   - cobertura por AST de las causas de PATCH/POST /global_params.

import ast
import json
import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from autoclave import i18n
from autoclave.core.managers.config_manager import ConfigManager, ErrorParametro

pytestmark = pytest.mark.req("T28-A7")

_RAIZ = Path(__file__).resolve().parents[1]
_SISTEMA = _RAIZ / "src/autoclave/backend/rutas/sistema.py"
_QML = _RAIZ / "src/autoclave/ui_qml/qml/Pantallas/OpcionesParametrosEquipo.qml"


@pytest.fixture
def cm(tmp_path):
    from autoclave.services.domain.logging.db_manager import DbManager
    c = ConfigManager()
    c.load_config()
    d = DbManager(db_path=tmp_path / "t.db")
    c.vincular_bd(d)
    yield c
    d.close()


def _rechazo(cm, clave, valor):
    with pytest.raises(ErrorParametro) as e:
        cm.fijar(clave, valor, "ing")
    return e.value


# ── backend: un código por regla ──────────────────────────────────────────

@pytest.mark.parametrize("clave,valor,regla", [
    ("presion_suministro_vapor", 385, "suministro_bajo_alivio"),    # suministro == alivio
    ("presion_suministro_vapor", 390, "suministro_bajo_alivio"),    # suministro > alivio
    ("presion_alivio_camara", 340, "suministro_bajo_alivio"),       # alivio bajo el suministro
    ("presion_alivio_camara", 401, "alivio_bajo_fondo"),
    ("presion_fondo_escala", 380, "alivio_bajo_fondo"),
    ("presion_alivio_chaqueta", 380, "corte_bajo_alivio_chaqueta"),
    ("presion_max_chaqueta_control", 376, "corte_bajo_alivio_chaqueta"),
])
def test_cada_regla_de_limites_devuelve_su_codigo(cm, clave, valor, regla):
    e = _rechazo(cm, clave, valor)
    assert e.codigo == "incoherente_limites"
    assert e.detalle["regla"] == regla and e.detalle["clave"] == clave
    assert e.detalle["vigentes"] == {"fondo": 400, "suministro": 350, "alivio_camara": 385,
                                     "alivio_chaqueta": 385, "corte": 375}
    propuestos = dict(e.detalle["vigentes"])
    propuestos[{"presion_fondo_escala": "fondo", "presion_suministro_vapor": "suministro",
                "presion_alivio_camara": "alivio_camara",
                "presion_alivio_chaqueta": "alivio_chaqueta",
                "presion_max_chaqueta_control": "corte"}[clave]] = valor
    assert e.detalle["propuestos"] == propuestos
    assert e.detalle["margen_corte_bajo_alivio"] == 10.0


@pytest.mark.parametrize("clave,valor", [("presion_empaque", 100), ("presion_empaque", 120),
                                         ("vacio_empaque", 70), ("vacio_empaque", 100)])
def test_empaque_devuelve_su_codigo_con_valores_y_margenes(cm, clave, valor):
    e = _rechazo(cm, clave, valor)
    assert e.codigo == "incoherente_empaque"
    d = e.detalle
    esperado = {"presion_empaque": 300, "vacio_empaque": 30, "presion_atmosferica": 75}
    esperado[clave] = valor
    assert {k: d[k] for k in esperado} == esperado
    assert d["margen_empaque_sobre_atm"] == 20.0 and d["margen_vacio_bajo_atm"] == 10.0


def test_suministro_sobre_alivio_nunca_es_empaque(cm):
    """El caso de Cristian (5-nov)."""
    for valor in (385, 386, 399):
        e = _rechazo(cm, "presion_suministro_vapor", valor)
        assert e.codigo == "incoherente_limites" and e.codigo != "incoherente_empaque"


def test_ya_no_se_emite_incoherente(cm):
    casos = [("presion_suministro_vapor", 385), ("presion_alivio_camara", 401),
             ("presion_alivio_chaqueta", 380), ("presion_empaque", 100), ("vacio_empaque", 100)]
    assert {_rechazo(cm, c, v).codigo for c, v in casos} == {"incoherente_limites",
                                                              "incoherente_empaque"}


def test_sin_valor_de_referencia_falla_cerrada(cm):
    cm.config["presion_alivio_camara"]["value"] = None
    e = _rechazo(cm, "presion_suministro_vapor", 340)
    assert (e.codigo, e.detalle["regla"]) == ("incoherente_limites", "sin_referencia")


def test_los_margenes_y_reglas_no_cambian(cm):
    # SAF-01 / D-DEU-1 / D-CHQ: lo coherente sigue aceptándose en el borde
    assert cm.fijar("presion_suministro_vapor", 384, "ing")[1] == 384
    assert cm.fijar("presion_max_chaqueta_control", 375, "ing")[1] == 375
    assert cm.fijar("presion_empaque", 126, "ing")[1] == 126      # 126 * 0,6 > 75
    with pytest.raises(ErrorParametro):
        cm.fijar("presion_empaque", 125, "ing")                 # 125 * 0,6 = 75


# ── 422 de la API ─────────────────────────────────────────────────────────

@pytest.fixture
def api(tmp_path):
    from fastapi.testclient import TestClient
    from autoclave.core.runtime.config_idioma import ConfigIdioma
    from autoclave.core.runtime.unidades import ConfigUnidades
    from autoclave.services.domain.logging.db_manager import DbManager
    from autoclave.state_machine.machine.enum_global import GlobalState
    from tests.helpers.backend_doble import cabecera, cargar_servidor
    ctx = MagicMock()
    ctx.db = DbManager(db_path=tmp_path / "t.db")
    c = ConfigManager(); c.load_config(); c.vincular_bd(ctx.db)
    ctx.config_manager = c
    ctx.config_idioma = ConfigIdioma(tmp_path / "idioma.json")
    ctx.config_unidades = ConfigUnidades(tmp_path / "unidades.json")
    ctx.sin_base_de_datos = False
    srv, _ = cargar_servidor(ctx)
    ctx.estado.get_machine_state.return_value = GlobalState.PREPARADO
    yield TestClient(srv.app), srv, ctx, cabecera
    ctx.db.close()


def test_422_de_limites_lleva_regla_y_valores(api):
    client, srv, ctx, cab = api
    r = client.patch("/global_params/presion_suministro_vapor", json={"valor": 385},
                     headers=cab(srv, "tecnico"))
    assert r.status_code == 422
    cuerpo = r.json()
    assert cuerpo["codigo"] == "incoherente_limites"
    assert "empaque" not in cuerpo["detail"].lower()
    assert cuerpo["regla"] == "suministro_bajo_alivio"
    assert cuerpo["propuestos"]["suministro"] == 385 and cuerpo["vigentes"]["suministro"] == 350
    assert cuerpo["propuestos"]["alivio_camara"] == 385 and cuerpo["propuestos"]["fondo"] == 400
    assert ctx.config_manager.get("presion_suministro_vapor") == 350      # nada se guardó


def test_422_de_empaque_lleva_valores_y_margenes(api):
    client, srv, ctx, cab = api
    r = client.patch("/global_params/presion_empaque", json={"valor": 100},
                     headers=cab(srv, "ingeniero"))
    assert r.status_code == 422
    c = r.json()
    assert c["codigo"] == "incoherente_empaque"
    assert (c["presion_empaque"], c["vacio_empaque"], c["presion_atmosferica"]) == (100, 30, 75)
    assert (c["margen_empaque_sobre_atm"], c["margen_vacio_bajo_atm"]) == (20.0, 10.0)


def test_lectura_publica_el_rango_efectivo(api):
    client, srv, ctx, cab = api
    ps = {p["clave"]: p for p in client.get("/system_params").json()["parametros"]}
    # suministro: [100, 1000] acotado por el menor alivio (385) -> máx 384
    assert (ps["presion_suministro_vapor"]["min_efectivo"],
            ps["presion_suministro_vapor"]["max_efectivo"]) == (100, 384)
    # parámetros sin acople: el rango del archivo
    assert (ps["timeout_puerta"]["min_efectivo"], ps["timeout_puerta"]["max_efectivo"]) == (
        ps["timeout_puerta"]["min"], ps["timeout_puerta"]["max"])


# ── rango efectivo = lo que valida la misma función ───────────────────────

def _acoplados(cm):
    return [c for c in cm.config if c in ("presion_fondo_escala", "presion_suministro_vapor",
                                          "presion_alivio_camara", "presion_alivio_chaqueta",
                                          "presion_max_chaqueta_control", "presion_empaque",
                                          "vacio_empaque")]


def _comprobar_rango_efectivo(cm):
    """Para cada parámetro acoplado y cada entero de [min, max]: es válido
    si y solo si cae en [min_efectivo, max_efectivo]."""
    descritos = {p["clave"]: p for p in cm.describir()}
    for clave in _acoplados(cm):
        p = descritos[clave]
        lo, hi = p["min_efectivo"], p["max_efectivo"]
        assert p["min"] <= lo <= p["valor"] <= hi <= p["max"], clave
        for v in range(int(p["min"]), int(p["max"]) + 1):
            coherente = cm._incoherencia(clave, v) == ""
            assert coherente == (lo <= v <= hi), (clave, v, lo, hi)


def test_rango_efectivo_coincide_con_la_validacion_de_fabrica(cm):
    _comprobar_rango_efectivo(cm)


def test_rango_efectivo_sigue_los_valores_vigentes(cm):
    cm.fijar("presion_max_chaqueta_control", 360, "ing")
    cm.fijar("presion_alivio_chaqueta", 380, "ing")
    cm.fijar("presion_suministro_vapor", 300, "ing")
    _comprobar_rango_efectivo(cm)
    d = {p["clave"]: p for p in cm.describir()}
    assert d["presion_max_chaqueta_control"]["max_efectivo"] == 370       # alivio 380 - 10
    assert d["presion_suministro_vapor"]["max_efectivo"] == 379           # bajo el alivio menor
    assert d["presion_fondo_escala"]["min_efectivo"] == 385               # sobre el mayor alivio
    assert d["presion_alivio_chaqueta"]["min_efectivo"] == 370            # corte 360 + 10


def test_rango_efectivo_de_empaque_y_atmosferica(cm):
    d = {p["clave"]: p for p in cm.describir()}
    # atm 75: presion >= 95; presion*0.6 > 75 -> presion > 125; vacío <= 65 y < presión
    assert d["presion_empaque"]["min_efectivo"] == 126
    assert d["vacio_empaque"]["max_efectivo"] == 65
    # con el empaque de fábrica (300 / 30) la atmosférica cabe en todo su rango
    atm = d["presion_atmosferica"]
    assert (atm["min_efectivo"], atm["max_efectivo"]) == (50, 110)
    # con empaque 150 / 30: atm < 150 * 0,6 = 90 y atm >= vacío + 10 = 40
    cm.fijar("presion_empaque", 150, "ing")
    atm = cm.describir("presion_atmosferica")
    assert atm["min_efectivo"] == 50 and 89.9 <= atm["max_efectivo"] < 90
    assert cm._incoherencia("presion_atmosferica", atm["max_efectivo"]) == ""
    assert cm._incoherencia("presion_atmosferica", 90.0) != ""
    cm.fijar("vacio_empaque", 55, "ing")                     # atm >= 65
    atm = cm.describir("presion_atmosferica")
    assert 64.9 <= atm["min_efectivo"] <= 65.0
    assert cm._incoherencia("presion_atmosferica", atm["min_efectivo"]) == ""
    assert cm._incoherencia("presion_atmosferica", round(atm["min_efectivo"] - 0.1, 2)) != ""


def test_rango_efectivo_sin_acople_es_el_del_archivo(cm):
    for p in cm.describir():
        if p["clave"] not in _acoplados(cm) and p["clave"] != "presion_atmosferica":
            assert (p["min_efectivo"], p["max_efectivo"]) == (p["min"], p["max"]), p["clave"]


def test_rango_efectivo_con_vigente_incoherente_cae_al_del_archivo(cm):
    cm.config["presion_suministro_vapor"]["value"] = 399        # ya no es coherente
    p = cm.describir("presion_suministro_vapor")
    assert (p["min_efectivo"], p["max_efectivo"]) == (p["min"], p["max"])


# ── texto por regla (UI) ──────────────────────────────────────────────────

def _controlador():
    pytest.importorskip("PySide6")
    from autoclave.ui_qml.controllers import parametros_equipo_controller as c
    return c


def _placeholders(texto):
    return set(re.findall(r"\{(\w+)\}", texto))


@pytest.mark.parametrize("clave,valor", [
    ("presion_suministro_vapor", 385), ("presion_alivio_camara", 401),
    ("presion_alivio_chaqueta", 380), ("presion_empaque", 100)])
def test_cada_rechazo_real_tiene_su_texto_con_todos_sus_valores(cm, clave, valor):
    c = _controlador()
    e = _rechazo(cm, clave, valor)
    cuerpo = {"codigo": e.codigo, **e.detalle}
    llave = c.mensaje_de(e.codigo, cuerpo)
    valores = c.valores_de_rechazo(e.codigo, cuerpo)
    for idioma in ("es", "en"):
        texto = i18n.valor(llave, idioma)
        assert isinstance(texto, str) and texto, (idioma, llave)
        assert _placeholders(texto) <= set(valores), (idioma, llave, _placeholders(texto), valores)
        # sin llaves sobrantes tras sustituir
        assert "{" not in i18n.traducir(llave, idioma, {k: str(v) for k, v in valores.items()}, str)


def test_textos_distintos_por_regla_y_el_de_limites_no_habla_de_empaque():
    c = _controlador()
    reglas = ("suministro_bajo_alivio", "alivio_bajo_fondo", "corte_bajo_alivio_chaqueta",
              "sin_referencia")
    llaves = {r: c.mensaje_de("incoherente_limites", {"regla": r}) for r in reglas}
    assert len(set(llaves.values())) == 4
    assert c.mensaje_de("incoherente_empaque") not in llaves.values()
    # sin cuerpo (backend viejo) o con regla desconocida: el texto general de límites
    assert c.mensaje_de("incoherente_limites") == "opciones.equipo_err_limites"
    assert c.mensaje_de("incoherente_limites", {"regla": "x"}) == "opciones.equipo_err_limites"
    for idioma in ("es", "en"):
        for llave in [*llaves.values(), "opciones.equipo_err_limites"]:
            assert "empaque" not in i18n.valor(llave, idioma).lower(), (idioma, llave)
            assert "gasket" not in i18n.valor(llave, idioma).lower(), (idioma, llave)
        assert "{alivio_camara}" in i18n.valor("opciones.equipo_err_limites_suministro", idioma)
        assert "{alivio_chaqueta}" in i18n.valor("opciones.equipo_err_limites_suministro", idioma)


def test_el_controlador_publica_los_valores_del_rechazo():
    c = _controlador()
    cuerpo = {"codigo": "incoherente_limites", "regla": "suministro_bajo_alivio",
              "propuestos": {"fondo": 400, "suministro": 385, "alivio_camara": 385,
                             "alivio_chaqueta": 385, "corte": 375},
              "margen_corte_bajo_alivio": 10.0}
    v = c.valores_de_rechazo("incoherente_limites", cuerpo)
    assert v == {"fondo": 400, "suministro": 385, "alivio_camara": 385, "alivio_chaqueta": 385,
                 "corte": 375, "margen_corte": 10.0}
    assert c.valores_de_rechazo("fuera_de_rango", {"min": 1}) == {}
    assert c.valores_de_rechazo("incoherente_limites", None) == {}


def test_la_pantalla_usa_texto_con_valores_y_rango_efectivo_sin_elide():
    t = _QML.read_text(encoding="utf-8")
    assert "elide" not in t.lower()
    assert "raiz.textoMensaje(mensaje)" in t                 # la ventana de ajuste
    assert "raiz.textoMensaje(control.mensaje)" in t         # y la banda
    assert "control.valoresMensaje" in t
    assert "minEfectivo" in t and "maxEfectivo" in t and "rangoEfectivoEquipo" in t
    assert "Unidades.pres(" in t and "Unidades.dpres(" in t


# ── cobertura por AST de las causas de PATCH/POST /global_params ──────────

def _causas_de_global_params():
    """Códigos que pueden salir de PATCH /global_params/{clave} y POST
    .../reset: la tabla `_CODIGO_PARAMETRO` y todo código literal de
    RechazoApi/_rechazar en los manejadores de la ruta."""
    arbol = ast.parse(_SISTEMA.read_text(encoding="utf-8"))
    causas = set()
    for nodo in arbol.body:
        if isinstance(nodo, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "_CODIGO_PARAMETRO" for t in nodo.targets):
            causas |= {k.value for k in nodo.value.keys}
    manejadores = {"_parametro_o_404", "_cambiar_parametro_sistema", "_cambiar_serializado"}
    for nodo in arbol.body:
        if isinstance(nodo, ast.FunctionDef) and nodo.name in manejadores:
            for n in ast.walk(nodo):
                if isinstance(n, ast.Call) and getattr(n.func, "id", "") in ("RechazoApi", "_rechazar"):
                    for a in n.args[:2]:
                        if isinstance(a, ast.Constant) and isinstance(a.value, str) \
                                and re.fullmatch(r"[A-Za-z_]+", a.value):
                            causas.add(a.value)
    # de las dependencias de la ruta: rol (requiere_rol) y estado (guard_estado)
    return causas | {"sesion_invalida", "rol_sin_permiso", "estado_no_permitido"}


def test_causas_extraidas_incluyen_las_nuevas():
    causas = _causas_de_global_params()
    assert {"incoherente_empaque", "incoherente_limites", "calibracion_en_curso",
            "fuera_de_rango", "solo_lectura", "no_existe"} <= causas
    assert "incoherente" not in causas


def test_toda_causa_de_global_params_se_reconoce_y_tiene_texto_es_en():
    from autoclave.ui_qml import sesion_backend
    c = _controlador()
    conocidos = sesion_backend.codigos_conocidos("/global_params/presion_empaque")
    for causa in sorted(_causas_de_global_params()):
        assert causa in conocidos, f"{causa}: el cliente lo vuelve error_generico"
        llave = c.mensaje_de(causa)
        for idioma in ("es", "en"):
            texto = i18n.valor(llave, idioma)
            assert isinstance(texto, str) and texto, (causa, llave, idioma)
    # cada texto de regla de límites también existe en los dos idiomas
    for llave in c._MENSAJES_REGLA_LIMITES.values():
        for idioma in ("es", "en"):
            assert i18n.valor(llave, idioma), (llave, idioma)


def test_incoherente_ya_no_es_de_global_params_ni_de_la_calibracion_atm():
    from autoclave.ui_qml import sesion_backend
    assert "incoherente" not in sesion_backend.codigos_conocidos("/global_params/x")
    # la calibración atmosférica escribe presion_atmosferica por ConfigManager:
    # llega como incoherente_empaque; nadie emite ya `incoherente` (H2)
    assert sesion_backend.clave_mensaje(
        "incoherente_empaque", "/maintenance/atm-calibration") == "calibracion_atm.err_incoherente"
    assert "incoherente" not in sesion_backend._CLAVES_CALIBRACION_ATM


def test_i18n_json_tiene_las_mismas_claves_nuevas_en_es_y_en():
    nuevas = ["equipo_err_empaque", "equipo_err_limites", "equipo_err_limites_suministro",
              "equipo_err_limites_fondo", "equipo_err_limites_corte",
              "equipo_err_limites_sin_referencia", "equipo_rango_acotado"]
    for idioma in ("es", "en"):
        datos = json.loads((_RAIZ / f"src/autoclave/i18n/{idioma}.json").read_text(encoding="utf-8"))
        for k in nuevas:
            assert datos["opciones"][k]
    es = json.loads((_RAIZ / "src/autoclave/i18n/es.json").read_text(encoding="utf-8"))["opciones"]
    en = json.loads((_RAIZ / "src/autoclave/i18n/en.json").read_text(encoding="utf-8"))["opciones"]
    for k in nuevas:
        assert _placeholders(es[k]) == _placeholders(en[k]), k


# --- H1 (revisión A7): todo motivo que la calibración atmosférica puede dejar en
# `motivo` (RECHAZADA/ABORTADA) tiene su texto `calibracion_atm.motivo_*` en es y en;
# la pantalla solo muestra la línea de resultado si la clave existe.

def _constantes_str(nodo):
    return {n.value for n in ast.walk(nodo)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and re.fullmatch(r"[a-z_]+", n.value)}


def _motivos_emitibles_por_calibracion_atm() -> set:
    motivos = set()
    ca = ast.parse((_RAIZ / "src/autoclave/core/runtime/calibracion_atm.py").read_text(encoding="utf-8"))
    for n in ast.walk(ca):
        if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "_terminar" and len(n.args) >= 2:
            motivos |= _constantes_str(n.args[1])
        elif isinstance(n, ast.Return) and isinstance(n.value, ast.Tuple) and len(n.value.elts) >= 2 \
                and getattr(n.value.elts[0], "id", "") == "RECHAZADA":
            motivos |= _constantes_str(n.value.elts[1])
        elif isinstance(n, ast.Assign) and any(getattr(t, "id", "") in ("falta", "codigo", "CONDICIONES")
                                               for t in n.targets):
            motivos |= _constantes_str(n.value)
    # los códigos de ErrorParametro que llegan por `_aplicar` -> ConfigManager.fijar
    cm = ast.parse((_RAIZ / "src/autoclave/core/managers/config_manager.py").read_text(encoding="utf-8"))
    for f in ast.walk(cm):
        if isinstance(f, ast.FunctionDef) and f.name in ("_validar", "_incoherencia_detalle", "fijar"):
            for n in ast.walk(f):
                if isinstance(n, ast.Return) and isinstance(n.value, ast.Tuple):
                    motivos |= {e.value for e in n.value.elts if isinstance(e, ast.Constant)
                                and isinstance(e.value, str) and re.fullmatch(r"[a-z_]+", e.value)}
                elif isinstance(n, ast.Call) and getattr(n.func, "id", "") == "ErrorParametro" and n.args:
                    motivos |= _constantes_str(n.args[0])
    mt = ast.parse((_RAIZ / "src/autoclave/backend/rutas/mantenimiento.py").read_text(encoding="utf-8"))
    for f in ast.walk(mt):
        if isinstance(f, ast.FunctionDef) and f.name == "_aplicar_presion_atmosferica":
            for n in ast.walk(f):
                if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "ErrorParametro" and n.args:
                    motivos |= _constantes_str(n.args[0])
    # `solo_lectura` no puede salir: la calibración llama con permitir_solo_lectura=True
    return motivos - {"solo_lectura", "codigo"}      # "codigo" = nombre del atributo en getattr


def test_todo_motivo_de_calibracion_atm_tiene_texto_es_en():
    motivos = _motivos_emitibles_por_calibracion_atm()
    assert {"incoherente_empaque", "fuera_de_rango", "puerta_abierta", "cancelada"} <= motivos
    for idioma in ("es", "en"):
        datos = json.loads((_RAIZ / f"src/autoclave/i18n/{idioma}.json").read_text(encoding="utf-8"))
        for m in sorted(motivos):
            assert datos["calibracion_atm"].get("motivo_" + m), (idioma, m)
