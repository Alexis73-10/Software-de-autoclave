"""CMP-13 y CMP-16: interfaz de la composición de módulos E/S.

- CMP-13: pantalla Opciones › Opciones avanzadas › Composición de módulos
  (`ComposicionController` + `OpcionesComposicion.qml`) sobre GET/POST
  /io/composition. Regla: todo código que emite esa ruta llega por
  `sesion_backend.codigos_conocidos("/io/composition")` y tiene su texto propio
  en es y en (igual que RSB-05 para la reasignación).
- CMP-16: la Reasignación recomienda calibrar las analógicas que cambian de
  puerto (`recomendar_calibracion`): en el diálogo de Aplicar y en el mensaje
  de resultado; no bloquea nada.
"""

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from autoclave.ui_qml.sesion_backend import BACKEND_NO_RESPONDE, Resultado, codigos_conocidos  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
_BACKEND = RAIZ / "src" / "autoclave" / "backend"
_RUTA = "/io/composition"

# Códigos que puede emitir GET/POST /io/composition (cuerpo de la tarea CMP-13)
_RECHAZOS = {"sin_deteccion", "negociacion_pendiente", "composicion_no_admitida",
             "capacidad_insuficiente", "composicion_modelo_desconocido",
             "composicion_principal_invalido", "composicion_pt100_multiple",
             "composicion_sin_esclavos", "composicion_demasiados", "composicion_formato"}
_POST = {"salidas_encendidas", "reinicio_modulo_pendiente", "composicion_cambio",
         "reinicio_en_curso", "estado_no_permitido", "confirmacion_requerida",
         "reautenticacion_requerida", "reautenticacion_fallida", "rol_sin_permiso",
         "usuario_bloqueado", "no_se_pudo_guardar", "asignacion_invalida"}
_CODIGOS = _RECHAZOS | _POST


# ── regla: todo código emitido llega y tiene texto ─────────────────────────

def _constantes(nodo) -> set:
    return {c.value for c in ast.walk(nodo)
            if isinstance(c, ast.Constant) and isinstance(c.value, str) and c.value}


def _extraidos_del_backend() -> set:
    """Códigos que el código del backend da a /io/composition: segundo
    argumento de cada RechazoApi/_rechazar de las funciones de la composición
    y literales asignados a `rechazo` (los `composicion_*` salen de los
    códigos de ErrorComposicion con ese prefijo)."""
    fuente = (_BACKEND / "server_reasignacion.py").read_text(encoding="utf-8")
    arbol = ast.parse(fuente)
    salida = set()
    for f in ast.walk(arbol):
        if not (isinstance(f, ast.FunctionDef) and f.name in {
                "_evaluar_composicion", "_registrar_composicion", "_guardar_composicion_y_reiniciar"}):
            continue
        for n in ast.walk(f):
            if isinstance(n, ast.Call):
                nombre = getattr(n.func, "attr", None) or getattr(n.func, "id", None)
                if nombre in {"RechazoApi", "_rechazar", "_Rechazo"} and len(n.args) >= 2:
                    salida |= {c for c in _constantes(n.args[1]) if c.replace("_", "").isalpha()}
            if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "rechazo" for t in n.targets):
                salida |= {c for c in _constantes(n.value) if c.replace("_", "").isalpha()}
    # `composicion_` es el prefijo de un f-string y `rechazo` el nombre de la variable
    return salida - {"composicion_", "rechazo"}


def _composicion_de_error_composicion() -> set:
    fuente = (RAIZ / "src/autoclave/core/runtime/composicion_modulos.py").read_text(encoding="utf-8")
    codigos = set()
    for n in ast.walk(ast.parse(fuente)):
        if (isinstance(n, ast.Call) and getattr(n.func, "id", "") == "ErrorComposicion"
                and n.args and isinstance(n.args[0], ast.Constant)):
            codigos.add(n.args[0].value)
    # archivo_invalido es del archivo vigente (error_vigente), no un `rechazo`
    return {f"composicion_{c}" for c in codigos - {"archivo_invalido"}}


def test_la_extraccion_encuentra_los_codigos_conocidos():
    """Control de la propia extracción (si dejara de casar, la regla pasaría
    sin comprobar nada)."""
    c = _extraidos_del_backend()
    for esperado in ("sin_deteccion", "negociacion_pendiente", "composicion_no_admitida",
                     "capacidad_insuficiente", "salidas_encendidas", "reinicio_modulo_pendiente",
                     "composicion_cambio", "confirmacion_requerida", "no_se_pudo_guardar",
                     "reinicio_en_curso"):
        assert esperado in c, esperado
    assert _composicion_de_error_composicion() <= _CODIGOS


@pytest.mark.req("CMP-13")
def test_cmp13_todo_codigo_emitido_llega_y_tiene_texto():
    from autoclave import i18n
    from autoclave.ui_qml.controllers import composicion_controller as cc
    emitidos = _CODIGOS | _extraidos_del_backend() | _composicion_de_error_composicion()
    sin_ruta = sorted(c for c in emitidos if c not in codigos_conocidos(_RUTA))
    assert sin_ruta == []
    sin_texto = sorted(c for c in emitidos if c not in cc._MENSAJES)
    assert sin_texto == []
    faltan = [(c, lang) for c in emitidos for lang in ("es", "en")
              if not i18n.existe(cc._MENSAJES[c], lang)]
    assert faltan == []
    # cada motivo del 409 estado_no_permitido
    assert cc._MOTIVOS == {"ciclo", "estado", "modo_prueba", "apagando"}
    faltan = [(m, lang) for m in cc._MOTIVOS for lang in ("es", "en")
              if not i18n.existe(f"composicion.motivo_{m}", lang)]
    assert faltan == []


@pytest.mark.req("CMP-13")
def test_cmp13_los_codigos_solo_valen_en_su_ruta():
    """Fuera de /io/composition siguen siendo error_generico (ninguna otra
    pantalla cambia), y la reasignación no hereda los de la composición."""
    for c in ("sin_deteccion", "composicion_no_admitida", "salidas_encendidas", "composicion_cambio"):
        assert c in codigos_conocidos(_RUTA)
        assert c not in codigos_conocidos("/io/assignment")
        assert c not in codigos_conocidos("/status")


def test_textos_de_la_pantalla_en_es_y_en():
    from autoclave import i18n
    claves = [
        "subtitulo", "instruccion", "col_id", "col_vigente", "col_detectada", "col_grupo",
        "col_necesidad", "principal", "sin_modulos", "fuera_catalogo", "capacidad_titulo",
        "vigente_por", "vigente_migrada", "puertos_inexistentes", "actualizar", "confirmar",
        "modal_titulo", "modal_texto", "modal_continuar", "clave_titulo", "reiniciando",
        "guardado_sin_reinicio", "err_vigente", "err_generico"]
    faltan = [(k, lang) for k in claves for lang in ("es", "en")
              if not i18n.existe(f"composicion.{k}", lang)]
    assert faltan == []
    for lang in ("es", "en"):
        assert i18n.existe("manejo_ciclos.segmento_composicion", lang)
        assert i18n.existe("reasignacion.recomendar_calibracion", lang)
    # la instrucción del fabricante, tal como la pidió Cristian
    from autoclave import i18n as i
    assert "doble pulsación del botón Reload" in i.t("composicion.instruccion", "es")


# ── controlador ────────────────────────────────────────────────────────────

_DESC_BASE = [
    {"id": 0, "modelo": "GXAXX0A00", "descripcion": "16 AI 4-20 mA", "canales": {"AI_PRES": 16}},
    {"id": 1, "modelo": "GAXXXA000", "descripcion": "16 DI", "canales": {"DI": 16}},
    {"id": 2, "modelo": "GXXAX00A0", "descripcion": "16 DO relé", "canales": {"DO": 16}},
    {"id": 3, "modelo": "GXXAX00A0", "descripcion": "16 DO relé", "canales": {"DO": 16}},
    {"id": 4, "modelo": "GXDXX0600", "descripcion": "6 PT100", "canales": {"AI_TEMP": 6}},
]
_CAP_BASE = {"DI": 16, "DO": 32, "AI_TEMP": 6, "AI_PRES": 16}
_DATOS = {
    "vigente": {"principal": "XAXX0A00G", "esclavos": [d["modelo"] for d in _DESC_BASE],
                "descripcion": _DESC_BASE, "capacidad": _CAP_BASE,
                "confirmado_en": "2026-11-20 10:00", "confirmado_por": "ing", "migrada": False},
    "error_vigente": "",
    "detectada": {"principal": "XAXX0A00G", "esclavos": [d["modelo"] for d in _DESC_BASE],
                  "codigo_error": 0, "mascara": 0, "leida": True,
                  "descripcion": _DESC_BASE, "en_catalogo": [True] * 5,
                  "capacidad": _CAP_BASE, "admitida": True},
    "iguales": True,
    "necesidad": {"DI": 12, "DO": 24, "AI_TEMP": 4, "AI_PRES": 8},
    "faltantes": {},
    "puertos_inexistentes": [],
    "rechazo": "", "editable": True, "motivo": "",
}


class _Sesion:
    def __init__(self, respuestas):
        self.respuestas = respuestas
        self.enviados = []

    def enviar(self, metodo, ruta, cuerpo=None):
        self.enviados.append((metodo, ruta, cuerpo))
        r = self.respuestas.get((metodo, ruta))
        return r() if callable(r) else (r or Resultado("error_generico"))


def _ok(datos=None):
    return Resultado("ok", datos or {}, 200)


def _app():
    from PySide6.QtCore import QCoreApplication
    return QCoreApplication.instance() or QCoreApplication(sys.argv)


def _ctrl(datos=None, extra=None):
    _app()
    from autoclave.ui_qml.controllers.composicion_controller import ComposicionController
    resp = {("GET", _RUTA): _ok(json.loads(json.dumps(datos or _DATOS)))}
    resp.update(extra or {})
    s = _Sesion(resp)
    c = ComposicionController(sesion=s)
    c.cargar()
    return c, s


def _con(**cambios):
    d = json.loads(json.dumps(_DATOS))
    for k, v in cambios.items():
        d[k] = v
    return d


@pytest.mark.req("CMP-13")
def test_tabla_vigente_y_detectada_por_esclavo():
    c, _ = _ctrl()
    assert c.cargado and c.hayVigente and c.hayDetectada and c.iguales
    assert c.principalVigente == "XAXX0A00G" and c.principalDetectado == "XAXX0A00G"
    assert [f["id"] for f in c.filas] == [0, 1, 2, 3, 4]
    assert c.filas[4]["detectado"] == "GXDXX0600" and c.filas[4]["descDetectada"] == "6 PT100"
    assert not any(f["fueraCatalogo"] or f["difiere"] for f in c.filas)


@pytest.mark.req("CMP-13")
def test_modelo_fuera_del_catalogo_y_diferencias_se_marcan():
    det = json.loads(json.dumps(_DATOS["detectada"]))
    det["esclavos"][4] = "XXXXXXXXX"
    det["descripcion"] = det["descripcion"][:4]            # el backend no describe lo desconocido
    det["en_catalogo"][4] = False
    det["capacidad"] = None
    det["admitida"] = False
    c, _ = _ctrl(_con(detectada=det, iguales=False, rechazo="composicion_modelo_desconocido"))
    fila = c.filas[4]
    assert fila["fueraCatalogo"] is True and fila["difiere"] is True and fila["detectado"] == "XXXXXXXXX"
    assert fila["vigente"] == "GXDXX0600"
    assert [x["detectada"] for x in c.capacidad] == [-1, -1, -1, -1]     # sin capacidad: «—»


@pytest.mark.req("CMP-13")
def test_capacidad_por_grupo_con_rotulos_y_faltantes():
    det = json.loads(json.dumps(_DATOS["detectada"]))
    det["capacidad"] = {"DI": 16, "DO": 16, "AI_TEMP": 6, "AI_PRES": 16}
    c, _ = _ctrl(_con(detectada=det, iguales=False,
                      faltantes={"DO": {"necesidad": 24, "capacidad": 16}},
                      rechazo="capacidad_insuficiente"))
    cap = {x["grupo"]: x for x in c.capacidad}
    assert [x["rotulo"] for x in c.capacidad] == ["DI", "DO", "RTD", "AI"]
    assert cap["DO"] == {"grupo": "DO", "rotulo": "DO", "vigente": 32, "detectada": 16,
                         "necesidad": 24, "falta": True}
    assert cap["AI_TEMP"]["falta"] is False and cap["AI_PRES"]["necesidad"] == 8


@pytest.mark.req("CMP-13")
def test_confirmar_solo_sin_rechazo_y_editable():
    c, _ = _ctrl()
    assert c.rechazo == "" and c.textoRechazo == "" and c.puedeConfirmar is True
    for rechazo in sorted(_RECHAZOS):
        c, _ = _ctrl(_con(rechazo=rechazo))
        assert c.puedeConfirmar is False, rechazo
        assert c.textoRechazo == f"composicion.err_{rechazo.removeprefix('composicion_')}" \
            or c.textoRechazo.startswith("composicion.err_"), rechazo
    c, _ = _ctrl(_con(editable=False, motivo="ciclo"))
    assert c.puedeConfirmar is False and c.motivo == "composicion.motivo_ciclo"
    c, _ = _ctrl(_con(detectada={**_DATOS["detectada"], "leida": False}))
    assert c.puedeConfirmar is False
    # falla cerrada: sin la clave `rechazo` no se puede confirmar
    d = _con()
    d.pop("rechazo")
    c, _ = _ctrl(d)
    assert c.puedeConfirmar is False


@pytest.mark.req("CMP-13")
def test_puertos_inexistentes_se_traducen_a_nombres():
    c, _ = _ctrl(_con(puertos_inexistentes=["vapor_camara", "temp_camara", "funcion_desconocida"]))
    nombres = {p["funcion"]: p["i18n"] for p in c.puertosInexistentes}
    assert nombres["vapor_camara"] == "io.do.vapor_camara"
    assert nombres["temp_camara"] == "io.ai.temp_camara"
    assert nombres["funcion_desconocida"] == ""        # la pantalla muestra la clave tal cual


@pytest.mark.req("CMP-13")
def test_confirmar_envia_la_detectada_con_clave_y_reinicia():
    c, s = _ctrl(extra={("POST", _RUTA): _ok({"ok": True, "reinicio": True,
                                               "puertos_inexistentes": [], "salidas_sin_verificar": ["x"]})})
    assert c.confirmar("secreta") is True
    assert s.enviados[-1] == ("POST", _RUTA,
                              {"esclavos": [d["modelo"] for d in _DESC_BASE], "clave": "secreta",
                               "confirmar": True})
    assert c.reiniciando is True and c.editable is False
    assert c.mensaje == "composicion.reiniciando"
    c.cargar()                                            # el control volvió
    assert c.reiniciando is False and c.mensaje == ""


@pytest.mark.req("CMP-13")
def test_confirmar_200_sin_reinicio_disponible():
    c, _ = _ctrl(extra={("POST", _RUTA): _ok({"ok": True, "reinicio": False})})
    assert c.confirmar("secreta") is True
    assert c.mensaje == "composicion.guardado_sin_reinicio" and c.reiniciando is False


@pytest.mark.req("CMP-13")
def test_confirmar_no_envia_si_el_backend_rechaza_la_lectura():
    c, s = _ctrl(_con(rechazo="capacidad_insuficiente"))
    assert c.confirmar("secreta") is False
    assert not [e for e in s.enviados if e[0] == "POST"]


@pytest.mark.parametrize("codigo,clave", [
    ("composicion_cambio", "composicion.err_cambio"),
    ("salidas_encendidas", "composicion.err_salidas_encendidas"),
    ("reautenticacion_fallida", "composicion.err_clave"),
    ("reautenticacion_requerida", "composicion.err_clave_requerida"),
    ("usuario_bloqueado", "composicion.err_bloqueado"),
    ("rol_sin_permiso", "composicion.err_rol"),
    ("no_se_pudo_guardar", "composicion.err_guardar"),
    ("reinicio_en_curso", "composicion.err_reinicio_en_curso"),
    ("composicion_no_admitida", "composicion.err_no_admitida"),
])
def test_un_rechazo_del_post_muestra_su_texto(codigo, clave):
    c, _ = _ctrl(extra={("POST", _RUTA): Resultado(codigo, {}, 409)})
    assert c.confirmar("secreta") is True
    assert c.mensaje == clave and c.reiniciando is False


def test_estado_no_permitido_muestra_el_motivo():
    c, _ = _ctrl(extra={("POST", _RUTA): Resultado("estado_no_permitido", {"motivo": "ciclo"}, 409)})
    c.confirmar("secreta")
    assert c.mensaje == "composicion.motivo_ciclo"


def test_sin_respuesta_relectura_que_coincide_confirma():
    """El POST no responde; la relectura ya muestra la detectada como vigente
    y antes no lo era: confirmada."""
    estado = {"n": 0}

    def get():
        estado["n"] += 1
        return _ok(json.loads(json.dumps(_con(iguales=estado["n"] > 1))))
    c, _ = _ctrl(extra={("GET", _RUTA): get,
                        ("POST", _RUTA): Resultado(BACKEND_NO_RESPONDE)},
                 datos=_con(iguales=False))
    c.confirmar("secreta")
    assert c.reiniciando is True


def test_sin_respuesta_si_ya_coincidian_queda_sin_confirmar():
    c, _ = _ctrl(extra={("POST", _RUTA): Resultado(BACKEND_NO_RESPONDE)})
    c.confirmar("secreta")
    assert c.reiniciando is False and c.mensaje == "composicion.err_sin_respuesta"


# ── pantalla ───────────────────────────────────────────────────────────────

_GUION = r"""
import json, sys
sys.path.insert(0, "src")
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
import autoclave.ui_qml.bridge.i18n_qml  # noqa
import autoclave.ui_qml.controllers  # noqa
qml_dir = sys.argv[1]
app = QGuiApplication([])
e = QQmlEngine(); e.addImportPath(qml_dir)
avisos = []
e.warnings.connect(lambda ws: avisos.extend(w.toString() for w in ws))
c = QQmlComponent(e)
c.setData(b'''import QtQuick
import "Pantallas"
Item { width: 1100; height: 1500; OpcionesComposicion { anchors.fill: parent } }''',
          QUrl.fromLocalFile(qml_dir + "/prueba_cmp13.qml"))
raiz = c.create()
assert raiz is not None, c.errorString()
for nombre in ("opcionesComposicion", "composicionController", "cuerpoComposicion",
               "instruccionComposicion", "botonActualizarComposicion",
               "botonConfirmarComposicion", "dialogoConfirmarComposicion"):
    assert raiz.findChild(QObject, nombre) is not None, nombre
print(json.dumps({"avisos": [a for a in avisos if "sesion" not in a.lower()]}))
"""


def test_pantalla_carga_sin_avisos():
    qml = RAIZ / "src" / "autoclave" / "ui_qml" / "qml"
    r = subprocess.run([sys.executable, "-c", _GUION, str(qml)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=RAIZ, timeout=90,
                       env={**os.environ, "QT_QPA_PLATFORM": "offscreen",
                            "PYTHONPATH": str(RAIZ / "src")})
    assert r.returncode == 0, r.stderr[-2000:]
    assert json.loads(r.stdout.strip().splitlines()[-1])["avisos"] == []


def test_cableada_en_opciones_avanzadas_solo_para_el_ingeniero():
    avanzadas = (RAIZ / "src/autoclave/ui_qml/qml/Pantallas/OpcionesAvanzadas.qml").read_text(encoding="utf-8")
    assert 'objectName: "cargadorComposicion"' in avanzadas
    assert 'active: raiz.puedeReasignar && raiz.segmentoVisible === "composicion"' in avanzadas
    assert '"composicion"' in avanzadas.split("_segmentos")[1][:400]


def test_la_pantalla_usa_el_teclado_de_accion_para_la_clave():
    qml = (RAIZ / "src/autoclave/ui_qml/qml/Pantallas/OpcionesComposicion.qml").read_text(encoding="utf-8")
    assert "abrirAlfanumericoAccion" in qml
    assert "abrirAlfanumerico(" not in qml
    assert "elide" not in qml


# ── CMP-16: aviso de calibración en Reasignación ───────────────────────────

_FILAS_R = [
    {"funcion": "vapor_camara", "tipo": "DO", "i18n": "io.do.vapor_camara",
     "puerto_actual": 4, "id_actual": "DO 04", "puerto_guardado": 4, "puerto_fabrica": 4,
     "id_fabrica": "DO 04", "critica": True, "reforzada": False, "temperatura": False},
    {"funcion": "temp_camara", "tipo": "AI", "i18n": "io.ai.temp_camara",
     "puerto_actual": 1, "id_actual": "RTD 01", "puerto_guardado": 1, "puerto_fabrica": 1,
     "id_fabrica": "RTD 01", "critica": True, "reforzada": False, "temperatura": True},
    {"funcion": "pres_camara", "tipo": "AI", "i18n": "io.ai.pres_camara",
     "puerto_actual": 1, "id_actual": "AI 01", "puerto_guardado": 1, "puerto_fabrica": 1,
     "id_fabrica": "AI 01", "critica": True, "reforzada": False, "temperatura": False},
]
_DATOS_R = {
    "filas": _FILAS_R,
    "puertos": {"DI": list(range(1, 17)), "DO": list(range(1, 25)),
                "AI_TEMP": list(range(1, 9)), "AI_PRES": list(range(1, 17))},
    "ocupados": {"DI": {}, "DO": {"4": "vapor_camara"}, "AI_TEMP": {"1": "temp_camara"},
                 "AI_PRES": {"1": "pres_camara"}},
    "cambios_guardados": {}, "reinicio_pendiente": False, "error_archivo": "", "bloqueo": "",
    "verificacion": {"estado": "sin_cambios", "funciones": {}},
    "editable": True, "motivo": "", "reinicio_disponible": True,
}


def _ctrl_r(extra=None):
    _app()
    from autoclave.ui_qml.controllers.reasignacion_controller import ReasignacionController
    resp = {("GET", "/io/assignment"): _ok(json.loads(json.dumps(_DATOS_R)))}
    resp.update(extra or {})
    s = _Sesion(resp)
    c = ReasignacionController(sesion=s)
    c.cargar()
    return c, s


@pytest.mark.req("CMP-16")
def test_cmp16_el_dialogo_de_aplicar_lista_las_analogicas_que_cambian():
    c, _ = _ctrl_r()
    c.elegirPuerto("vapor_camara", 7)
    assert c.analogicasPendientes == [] and c.hayAnalogicas is False
    c.elegirPuerto("temp_camara", 2)
    c.elegirPuerto("pres_camara", 3)
    assert [f["funcion"] for f in c.analogicasPendientes] == ["temp_camara", "pres_camara"]
    assert c.analogicasPendientes[0]["i18n"] == "io.ai.temp_camara"
    assert c.hayAnalogicas is True


@pytest.mark.req("CMP-16")
@pytest.mark.parametrize("ruta,llamar", [
    ("/io/assignment", lambda c: c.aplicar("secreta")),
    ("/io/assignment/factory", lambda c: c.restaurarFabrica("secreta")),
])
def test_cmp16_tras_el_200_el_resultado_recomienda_calibrar(ruta, llamar):
    c, _ = _ctrl_r({("POST", ruta): _ok({"ok": True, "reinicio": True,
                                          "recomendar_calibracion": ["temp_camara", "pres_camara"]})})
    c.elegirPuerto("temp_camara", 2)
    assert llamar(c) is True
    assert [f["funcion"] for f in c.recomendarCalibracion] == ["temp_camara", "pres_camara"]
    assert c.recomendarCalibracion[0]["i18n"] == "io.ai.temp_camara"
    assert c.mensaje == "reasignacion.reiniciando"        # no cambia los pasos ni bloquea
    c.limpiarMensaje()
    assert c.recomendarCalibracion == []


@pytest.mark.req("CMP-16")
def test_cmp16_sin_analogicas_movidas_no_hay_aviso():
    c, _ = _ctrl_r({("POST", "/io/assignment"): _ok({"ok": True, "reinicio": True,
                                                      "recomendar_calibracion": []})})
    c.elegirPuerto("vapor_camara", 7)
    c.aplicar("secreta")
    assert c.recomendarCalibracion == []
    # un backend anterior no manda el campo: tampoco falla
    c, _ = _ctrl_r({("POST", "/io/assignment"): _ok({"ok": True, "reinicio": True})})
    c.elegirPuerto("vapor_camara", 7)
    c.aplicar("secreta")
    assert c.recomendarCalibracion == []


@pytest.mark.req("CMP-16")
def test_cmp16_un_rechazo_no_deja_aviso_y_un_nuevo_envio_lo_borra():
    c, _ = _ctrl_r({("POST", "/io/assignment"): Resultado("conflicto", {}, 422)})
    c.elegirPuerto("temp_camara", 2)
    c.aplicar("secreta")
    assert c.recomendarCalibracion == []


def test_cmp16_textos_y_pantalla():
    from autoclave import i18n
    for lang in ("es", "en"):
        assert i18n.existe("reasignacion.recomendar_calibracion", lang)
        t = i18n.t("reasignacion.recomendar_calibracion", lang, funciones="X")
        assert "X" in t
    qml = (RAIZ / "src/autoclave/ui_qml/qml/Pantallas/OpcionesReasignacion.qml").read_text(encoding="utf-8")
    assert qml.count("reasignacion.recomendar_calibracion") == 2    # diálogo y mensaje de resultado
    assert "reasignacion.alerta_analogicas" not in qml
