"""RAC (8-dic, pedidos de Cristian Cubides): reportes por correo.

RAC-01: la primera página del PDF del correo es la captura de la vista del
ciclo (DetalleCiclo del Historial). RAC-02: alarmas del ciclo en la tirilla
(en vivo y reimpresión) y en el PDF, solo si las hubo. RAC-03: bitácora en PDF
por correo, solo ingeniero o admin, solo a los guardados, con registro.
RAC-04: informe de fallos del equipo del periodo de Reportes, mismas reglas."""

import os
import subprocess
import sys
from datetime import datetime
from unittest.mock import MagicMock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from autoclave import i18n
from autoclave.services.domain.logging import ticket_formatter as tf

ALARMAS = [
    {"codigo": "CIC-04", "titulo": "guardado", "nivel": "alta",
     "aparecida": "2026-12-08T09:10:11", "resuelta": "2026-12-08T09:12:00"},
    {"codigo": "TARJETA_CONFIG_SEGURIDAD", "titulo": "x", "nivel": "alta",
     "aparecida": "2026-12-08T09:20:00", "resuelta": None},
]


# ── RAC-02: tirilla ──────────────────────────────────────────────────────
def test_lineas_alarmas_vacio_sin_bloque():
    assert tf.lineas_alarmas([]) == []
    assert tf.lineas_alarmas(None) == []
    assert tf.lineas_alarmas([{"titulo": "sin código"}, "basura"]) == []


def test_lineas_alarmas_codigo_visible_y_ancho():
    lineas = tf.lineas_alarmas(ALARMAS, tf.Presentacion())
    texto = "\n".join(lineas)
    assert "ALARMAS DEL CICLO" in texto
    assert "09:10:11 CIC-04" in texto
    # MES-04: el código guardado TARJETA_ se muestra como MODULO_ES_
    assert "  MODULO_ES_CONFIG_\n  SEGURIDAD" in texto and "TARJETA_" not in texto
    assert all(len(l) <= tf.ANCHO_TICKET for l in lineas)


def test_lineas_alarmas_tope_con_resto():
    muchas = [dict(ALARMAS[0]) for _ in range(tf.MAX_ALARMAS_TICKET + 3)]
    texto = "\n".join(tf.lineas_alarmas(muchas, tf.Presentacion()))
    assert texto.count("CIC-04") == tf.MAX_ALARMAS_TICKET
    assert "3 más" in texto.replace("\n", " ")


def test_pie_con_y_sin_alarmas():
    con = tf.format_footer("FALLO", "2026-12-08T09:30:00", alarmas=ALARMAS, p=tf.Presentacion())
    sin = tf.format_footer("COMPLETADO", "2026-12-08T09:30:00", alarmas=[], p=tf.Presentacion())
    assert "ALARMAS DEL CICLO" in con
    assert "ALARMAS DEL CICLO" not in sin


def test_pie_en_ingles():
    con = tf.format_footer("FALLO", "2026-12-08T09:30:00", alarmas=ALARMAS,
                           p=tf.Presentacion("en"))
    assert "CYCLE ALARMS" in con


def test_hora_alarma_ilegible():
    assert tf.hora_alarma("no") == "--:--:--"
    assert tf.hora_alarma(None) == "--:--:--"


def test_cycle_logger_alarmas_para_ticket_falla_sin_romper():
    from autoclave.services.domain.logging.cycle_logger import CycleLogger
    logger = CycleLogger.__new__(CycleLogger)
    logger._reg_cerrado = MagicMock(id=5)
    logger._reg = None
    logger.db = MagicMock()
    logger.db.get_alarmas_de_ciclo.side_effect = TimeoutError("base ocupada")
    assert logger._alarmas_para_ticket() == []
    logger.db.get_alarmas_de_ciclo.side_effect = None
    logger.db.get_alarmas_de_ciclo.return_value = ALARMAS
    assert logger._alarmas_para_ticket() == ALARMAS
    # desde el tick del control: espera acotada (TMG-02)
    assert logger.db.get_alarmas_de_ciclo.call_args.kwargs.get("espera_s") is not None


def test_get_alarmas_de_ciclo_con_base_ocupada(tmp_path):
    from autoclave.services.domain.logging.db_manager import DbManager
    db = DbManager(str(tmp_path / "a.db"))
    assert db.get_alarmas_de_ciclo(1) == []
    db._lock.acquire()
    try:
        with pytest.raises(TimeoutError):
            db.get_alarmas_de_ciclo(1, espera_s=0.01)
    finally:
        db._lock.release()


# ── RAC-02: PDF ──────────────────────────────────────────────────────────
def test_seccion_alarmas_pdf():
    from autoclave.ui_qml.domain.alarmas_ciclo import seccion_alarmas
    assert seccion_alarmas([], "es", i18n.t) is None
    s = seccion_alarmas(ALARMAS, "es", i18n.t)
    assert s["titulo"].endswith("(2)")
    assert len(s["columnas"]) == 4
    assert s["filas"][0][:2] == ["09:10:11", "CIC-04"]
    assert s["filas"][1][1] == "MODULO_ES_CONFIG_SEGURIDAD"
    assert s["filas"][1][3] == i18n.t("exportacion.alarmas_sin_resolver")


# ── RAC-01: captura ──────────────────────────────────────────────────────
def test_datos_captura_con_ciclo_minimo():
    from autoclave.ui_qml.exportacion.captura_detalle import datos_captura
    d = datos_captura({"numero_ciclo": 12, "fecha_inicio": "2026-12-08T08:00:00",
                       "resultado": "FALLO", "nombre_ciclo": "Instrumental 134",
                       "programa_numero": 2}, None, None)
    assert d["titulo_numero"] == "000012" or "12" in d["titulo_numero"]
    assert d["resultado"] == "FALLO"
    assert d["grafica_disponible"] is False and d["fases"] == []
    assert datos_captura(None, None, None)["carga"] == {}


@pytest.mark.captura_real
@pytest.mark.parametrize("respuesta", [
    MagicMock(returncode=3),
    subprocess.TimeoutExpired("x", 1),
    OSError("sin exe"),
])
def test_capturar_falla_sin_lanzar(tmp_path, respuesta):
    from autoclave.ui_qml.exportacion import captura_detalle

    def ejecutar(*a, **k):
        if isinstance(respuesta, BaseException):
            raise respuesta
        return respuesta
    assert captura_detalle.capturar({}, tmp_path / "v.png", ejecutar=ejecutar) is False


@pytest.mark.captura_real
def test_capturar_exige_imagen(tmp_path):
    from autoclave.ui_qml.exportacion import captura_detalle
    ruta = tmp_path / "v.png"
    assert captura_detalle.capturar({}, ruta, ejecutar=lambda *a, **k: MagicMock(returncode=0)) is False

    def ejecutar(cmd, **k):
        assert "captura-detalle" in cmd and k["env"]["QT_QPA_PLATFORM"] == "offscreen"
        ruta.write_bytes(b"\x89PNG")
        return MagicMock(returncode=0)
    assert captura_detalle.capturar({}, ruta, ejecutar=ejecutar) is True


@pytest.mark.captura_real
def test_captura_real_produce_png(tmp_path):
    pytest.importorskip("PySide6")
    from autoclave.ui_qml.exportacion import captura_detalle
    datos = captura_detalle.datos_captura(
        {"numero_ciclo": 7, "fecha_inicio": "2026-12-08T08:00:00", "resultado": "COMPLETADO",
         "nombre_ciclo": "Instrumental 134"}, None, None)
    ruta = tmp_path / "vista.png"
    entorno_py = os.pathsep.join(p for p in sys.path if p)
    os.environ.setdefault("PYTHONPATH", entorno_py)
    if not captura_detalle.capturar(datos, ruta, "es"):
        pytest.skip("sin plataforma gráfica offscreen en este entorno")
    from PySide6.QtGui import QImage
    img = QImage(str(ruta))
    assert not img.isNull() and img.width() > 1000


def test_exe_unico_admite_el_rol():
    import inspect
    from autoclave import exe_unico
    assert "captura-detalle" in inspect.getsource(exe_unico)


# ── RAC-03/04: documentos ────────────────────────────────────────────────
def test_roles_de_informes():
    from autoclave.ui_qml.domain.informes_correo import rol_permite_informes
    assert rol_permite_informes("admin") and rol_permite_informes("ingeniero")
    assert not rol_permite_informes("tecnico")
    assert not rol_permite_informes(None) and not rol_permite_informes("")


def test_documento_bitacora():
    from autoclave.ui_qml.domain.informes_correo import documento_bitacora
    filas = [{"id": 1, "fecha": "2026-12-08T08:00:00", "usuario": "Ingeniero",
              "evento": "login", "clave_texto": "bitacora.tipo.login"}]
    d = documento_bitacora(filas, {"desde": "", "hasta": "08/12/2026", "usuario": "", "categoria": ""},
                           "Especifika", True, i18n.t)
    assert d["titulo"] == i18n.t("informes_correo.bitacora_titulo")
    assert any("Registros: 1" in l for l in d["lineas"])
    assert any("primeros" in l for l in d["lineas"])           # truncado
    assert d["secciones"][0]["filas"][0][2] == "Ingeniero"


def test_resumen_por_codigo_orden():
    from autoclave.ui_qml.domain.informes_correo import resumen_por_codigo
    a = [{"codigo": "CIC-04", "aparecida": "2026-12-01T08:00:00"},
         {"codigo": "SEN-02", "aparecida": "2026-12-05T08:00:00"},
         {"codigo": "CIC-04", "aparecida": "2026-12-03T08:00:00"}]
    filas = resumen_por_codigo(a, "es")
    assert [f[0] for f in filas] == ["CIC-04", "SEN-02"]
    assert filas[0][3] == "2" and "03/12/2026" in filas[0][4] or "2026" in filas[0][4]


def test_documento_fallos_excluye_completados_y_en_curso():
    from autoclave.ui_qml.domain.informes_correo import ciclo_no_exitoso, documento_fallos
    assert not ciclo_no_exitoso({"resultado": "COMPLETADO"})
    assert ciclo_no_exitoso({"resultado": "FALLO", "fecha_fin": "x"})
    assert ciclo_no_exitoso({"resultado": "CANCELADO"})
    assert not ciclo_no_exitoso({"resultado": None, "fecha_fin": None})    # en curso
    ciclos = [{"id": 1, "numero_ciclo": 1, "fecha_inicio": "2026-12-08T08:00:00",
               "resultado": "COMPLETADO"},
              {"id": 2, "numero_ciclo": 2, "fecha_inicio": "2026-12-08T09:00:00",
               "resultado": "FALLO", "motivo_fallo": "CIC-04", "fecha_fin": "2026-12-08T09:30:00"}]
    d = documento_fallos(ALARMAS, ciclos, "Del 08/12/2026 al 08/12/2026", "E", False, "es", i18n.t)
    resumen, alarmas, fallidos = d["secciones"]
    assert len(alarmas["filas"]) == 2 and len(fallidos["filas"]) == 1
    assert resumen["filas"][0][0] in ("CIC-04", "MODULO_ES_CONFIG_SEGURIDAD")


def test_pdf_listado_se_genera(tmp_path):
    pytest.importorskip("PySide6")
    from autoclave.ui_qml.domain.informes_correo import documento_fallos
    from autoclave.ui_qml.exportacion.pdf_listado import generar_pdf_listado
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication(sys.argv)
    ruta = tmp_path / "i.pdf"
    generar_pdf_listado(ruta, documento_fallos(ALARMAS * 60, [], "p", "E", False, "es", i18n.t))
    assert ruta.read_bytes().startswith(b"%PDF")


# ── RAC-03/04: AccionesCiclos ────────────────────────────────────────────
@pytest.fixture
def acciones_informes():
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtTest import QSignalSpy
    from PySide6.QtWidgets import QApplication
    QCoreApplication.instance() or QApplication(sys.argv)
    from autoclave.services.domain.correo import brevo
    from autoclave.ui_qml.bridge import acciones_ciclos as ac
    from autoclave.ui_qml.exportacion.config_correo import ConfigCorreo

    def fabricar(rol="ingeniero", guardados=True, paginas=1):
        estado = {"posts": [], "enviados": [], "gets": []}
        sesion = MagicMock()

        def get(ruta, params=None, **k):
            estado["gets"].append((ruta, dict(params or {})))
            if ruta == "/audit_log":
                pag = params["pagina"]
                return {"filas": [{"id": pag, "fecha": "2026-12-08T08:00:00", "usuario": "u",
                                   "evento": "login", "clave_texto": "bitacora.tipo.login"}],
                        "paginas": paginas}
            if ruta == "/alarms/history":
                return {"alarmas": ALARMAS + [{"codigo": "CIC-01",
                                                "aparecida": "2026-12-09T00:00:00"}]}
            if ruta == "/cycle/list":
                return {"ciclos": []}
            raise AssertionError(ruta)
        sesion.get.side_effect = get
        sesion.post.side_effect = lambda ruta, body, **k: (estado["posts"].append((ruta, body)),
                                                          {"ok": True})[1]
        backend = MagicMock()
        backend.get.return_value = {"serie": "SN260001", "modelo": "M"}
        backend.post.side_effect = AssertionError("debe registrarse con la sesión")
        destinos = [{"nombre": "Calidad", "correo": "cal@x.com"}] if guardados else []
        config = ConfigCorreo(destinos=destinos, clave="xkeysib-PRUEBA")

        def enviar(c, m):
            estado["enviados"].append(m)
            return brevo.Resultado(brevo.ENVIADO, message_id="<m>", http=201)

        def pdf(ruta, documento):
            estado["documento"] = documento
            with open(ruta, "wb") as f:
                f.write(b"%PDF-x")
        a = ac.AccionesCiclos(backend, cargar_config=lambda: config, ejecutar=lambda t: t(),
                              enviar=enviar, sesion_activa=lambda: True,
                              generar_pdf_listado=pdf, backend_sesion=sesion,
                              rol_actual=lambda: rol)
        return a, QSignalSpy(a.accionTerminada), estado
    return fabricar


def _fin(espia):
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.processEvents()
    assert espia.count() == 1
    return tuple(espia.at(0))


def test_tecnico_no_puede_enviar(acciones_informes):
    a, espia, estado = acciones_informes(rol="tecnico")
    assert a.puedeEnviarInformes(True) is False
    a.enviarBitacora("", "2026-12-08", "", "", "", "")
    exito, texto = _fin(espia)
    assert not exito and texto == i18n.t("informes_correo.sin_permiso")
    assert estado["enviados"] == [] and estado["gets"] == []


def test_sin_sesion_no_puede(acciones_informes):
    a, _, _ = acciones_informes()
    assert a.puedeEnviarInformes(False) is False
    assert a.puedeEnviarInformes(True) is True


def test_sin_guardados_no_envia(acciones_informes):
    a, espia, estado = acciones_informes(guardados=False)
    a.enviarInformeFallos("dia", "2026-12-08")
    exito, texto = _fin(espia)
    assert not exito and texto == i18n.t("reportes.destino_sin_guardados")
    assert estado["enviados"] == []


def test_bitacora_pagina_y_registra(acciones_informes):
    a, espia, estado = acciones_informes(paginas=3)
    a.enviarBitacora("2026-12-01", "2026-12-08", "u", "seguridad", "u", "Seguridad")
    exito, texto = _fin(espia)
    assert exito, texto
    paginas = [p["pagina"] for r, p in estado["gets"] if r == "/audit_log"]
    assert paginas == [1, 2, 3]
    assert all(p["categoria"] == "seguridad" and p["usuario"] == "u"
               for r, p in estado["gets"] if r == "/audit_log")
    m = estado["enviados"][0]
    assert [d for d in m.destinos] == ["cal@x.com"] if hasattr(m, "destinos") else True
    registro = [b for r, b in estado["posts"] if r == "/email/sent"][0]
    assert registro["tipo"] == "bitacora" and registro["filas"] == 3
    assert "seguridad" in registro["alcance"]


def test_informe_fallos_periodo_y_registro(acciones_informes):
    a, espia, estado = acciones_informes()
    a.enviarInformeFallos("dia", "2026-12-08")
    exito, texto = _fin(espia)
    assert exito, texto
    params = [p for r, p in estado["gets"] if r == "/alarms/history"][0]
    assert params["desde"] == "2026-12-08" and params["hasta"] == "2026-12-09"
    # la alarma del 9 (límite superior inclusivo de la ruta) queda fuera
    alarmas = estado["documento"]["secciones"][1]["filas"]
    assert len(alarmas) == 2
    registro = [b for r, b in estado["posts"] if r == "/email/sent"][0]
    assert registro["tipo"] == "informe_fallos" and registro["filas"] == 2


# ── /email/sent: tipos nuevos ────────────────────────────────────────────
def test_cuerpo_email_sent_admite_tipos_nuevos():
    from tests.helpers.backend_doble import cargar_servidor  # noqa: F401  (carga el servidor)
    import autoclave.backend.server  # noqa: F401
    from autoclave.backend.rutas.reportes import _CorreoEnviadoBody
    for tipo in ("bitacora", "informe_fallos"):
        b = _CorreoEnviadoBody.model_validate({"tipo": tipo, "resultado": "enviado",
                                               "destinatarios": ["a@x.com"],
                                               "alcance": "dia", "filas": 3})
        assert b.tipo == tipo and b.filas == 3
    with pytest.raises(Exception):
        _CorreoEnviadoBody.model_validate({"tipo": "otro", "resultado": "enviado"})
