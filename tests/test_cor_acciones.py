"""COR (3-dic): envío de ciclos por Brevo desde la UI (AccionesCiclos).

CB-02: regresión del 20-oct (destinatario escrito a mano solo, y escrito a
mano + guardados): el cuerpo que va a Brevo lleva la dirección completa una
sola vez. CB-06 (D5/D6): asunto con el resultado real, sin «aprobado»,
«conforme» ni «apto»; aviso de envío automático al pie, en es y en. CB-07:
«Enviado» solo con 201 y messageId; cada código con su aviso."""

import os
import sys
from unittest.mock import MagicMock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtCore import QCoreApplication
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from autoclave import i18n
from autoclave.services.domain.correo import brevo
from autoclave.ui_qml.bridge import acciones_ciclos as ac
from autoclave.ui_qml.exportacion import correo
from autoclave.ui_qml.exportacion.config_correo import ConfigCorreo

GUARDADOS = [{"nombre": "Mantenimiento", "correo": "mant@x.com"},
             {"nombre": "Calidad", "correo": "cal@x.com"}]
PROHIBIDAS = ("aprobado", "conforme", "apto", "approved", "conforming", "compliant")


@pytest.fixture(scope="module", autouse=True)
def qt_app():
    return QCoreApplication.instance() or QApplication(sys.argv)


@pytest.fixture(autouse=True)
def _idioma():
    anterior = i18n.idioma()
    yield
    i18n.fijar_idioma(anterior)


def _ciclo(i, resultado="COMPLETADO", **extra):
    return {"id": i, "numero_ciclo": i, "serie": "SN260001", "modelo": "M",
            "version_sw": "1", "nombre_ciclo": "Instrumental 134", "tipo_ciclo": "instrumental_134",
            "temp_esterilizacion": 134, "tiempo_esterilizacion": 4,
            "fecha_inicio": "2026-12-03T08:00:00", "fecha_fin": "2026-12-03T08:40:00",
            "resultado": resultado, "motivo_fallo": None, **extra}


def _acciones(ciclos, posts, resultado=None, sesion=True):
    capturados = []
    resultado = resultado or brevo.Resultado(brevo.ENVIADO, message_id="<m1>", http=201)

    def get(ruta, **k):
        i = int(ruta.split("/")[3])
        if ruta.endswith("/ticket"):
            return {"ciclo": ciclos[i], "lecturas": []}
        return {"ciclo_db_id": i, "lecturas": []}

    def generar_pdf(ruta, *a):
        with open(ruta, "wb") as f:
            f.write(b"%PDF-x")

    def transporte(clave, cuerpo):
        capturados.append(cuerpo)
        return resultado

    backend = MagicMock()
    backend.get.side_effect = get
    backend.post.side_effect = lambda ruta, body, **k: (posts.append((ruta, body)), {"ok": True})[1]
    config = ConfigCorreo(destinos=[dict(d) for d in GUARDADOS], clave="xkeysib-SECRETA")
    a = ac.AccionesCiclos(backend, cargar_config=lambda: config, ejecutar=lambda t: t(),
                          generar_pdf=generar_pdf,
                          enviar=lambda c, m: correo.enviar(c, m, transporte=transporte),
                          sesion_activa=lambda: sesion)
    return a, QSignalSpy(a.accionTerminada), capturados


def _fin(espia):
    QCoreApplication.processEvents()
    assert espia.count() == 1
    return tuple(espia.at(0))


@pytest.mark.parametrize("destino,esperado", [
    ("juan.perez@gmail.com", ["juan.perez@gmail.com"]),
    ("juan.perez@gmail.com,mant@x.com,cal@x.com",
     ["juan.perez@gmail.com", "mant@x.com", "cal@x.com"]),
])
def test_cb02_destinatario_escrito_a_mano_llega_completo(destino, esperado):
    posts = []
    a, espia, cap = _acciones({7: _ciclo(7)}, posts)
    a.enviarCorreo([7], destino)
    exito, texto = _fin(espia)
    assert exito, texto
    assert len(cap) == 1
    assert [t["email"] for t in cap[0]["to"]] == esperado
    assert "juan.perez@gmail.com" in texto
    registro = [b for r, b in posts if r == "/email/sent"][0]
    assert registro["resultado"] == "enviado" and registro["message_id"] == "<m1>"
    assert registro["manuales"] == ["juan.perez@gmail.com"]


def test_cuerpo_brevo_completo():
    posts = []
    a, espia, cap = _acciones({7: _ciclo(7)}, posts)
    a.enviarCorreo([7], "mant@x.com")
    assert _fin(espia)[0]
    c = cap[0]
    assert c["sender"] == {"name": "Especifika", "email": "ciclos@notificaciones.especifika.com"}
    assert c["replyTo"] == {"email": "soporte@especifika.com"}
    assert "bcc" not in c
    assert c["attachment"][0]["name"] == "ciclo_000007.pdf"


@pytest.mark.parametrize("idioma,resultado,texto", [
    ("es", "COMPLETADO", "Ciclo 000007 Completado - SN260001"),
    ("es", "FALLO", "Ciclo 000007 Fallo - SN260001"),
    ("es", "CANCELADO", "Ciclo 000007 Cancelado - SN260001"),
    ("en", "COMPLETADO", "Cycle 000007 Completed - SN260001"),
    ("en", "FALLO", "Cycle 000007 Failed - SN260001"),
])
def test_d6_asunto_con_el_resultado_real(idioma, resultado, texto):
    i18n.fijar_idioma(idioma)
    posts = []
    a, espia, cap = _acciones({7: _ciclo(7, resultado)}, posts)
    a.enviarCorreo([7], "mant@x.com")
    assert _fin(espia)[0]
    assert cap[0]["subject"] == texto


def test_d6_varios_ciclos_y_no_conforme_sin_palabras_prohibidas():
    posts = []
    ciclos = {i: _ciclo(i, "COMPLETADO") for i in range(1, 9)}
    ciclos[2] = _ciclo(2, "COMPLETADO", no_conforme=True)
    ciclos[3] = _ciclo(3, "FALLO")
    a, espia, cap = _acciones(ciclos, posts)
    a.enviarCorreo(list(range(1, 9)), "mant@x.com")
    assert _fin(espia)[0]
    asunto = cap[0]["subject"]
    assert asunto.startswith("Ciclos 000001 Completado, 000002 referencia sin verificar, "
                             "000003 Fallo")
    assert "y 3 más" in asunto and asunto.endswith(" - SN260001")
    assert not any(p in asunto.lower() for p in PROHIBIDAS)
    # el aviso de la carga NO CONFORME sigue en el cuerpo
    assert "000002" in cap[0]["textContent"]


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_textos_del_asunto_y_resultado_sin_palabras_prohibidas(idioma):
    for clave in ("exportacion.asunto_ciclo", "exportacion.asunto_ciclos", "exportacion.asunto_mas",
                  "exportacion.resultado_asunto_no_conforme", "exportacion.resultado_interrumpido",
                  "exportacion.resultado_sin_dato", "menu.resultado_completado",
                  "menu.resultado_fallo", "menu.resultado_cancelado"):
        texto = i18n.t(clave, idioma).lower()
        assert not any(p in texto for p in PROHIBIDAS), (clave, texto)


@pytest.mark.parametrize("idioma,frase", [
    ("es", "Si responde, su mensaje llegará a Especifika S.A.S., fabricante del equipo"),
    ("en", "If you reply, your message will reach Especifika S.A.S., the equipment manufacturer"),
])
def test_d5_aviso_al_pie(idioma, frase):
    i18n.fijar_idioma(idioma)
    posts = []
    a, espia, cap = _acciones({7: _ciclo(7)}, posts)
    a.enviarCorreo([7], "mant@x.com")
    assert _fin(espia)[0]
    texto = cap[0]["textContent"]
    assert texto.rstrip().endswith(i18n.t("exportacion.aviso_automatico", idioma,
                                          serie="SN260001"))
    assert frase in texto and "SN260001" in texto.split("--")[-1]
    assert frase.split(",")[0] in cap[0]["htmlContent"]
    # CB-06: programa, fecha y resultado en el cuerpo
    assert "Instrumental 134" in texto and "000007" in texto and "2026" in texto


@pytest.mark.parametrize("codigo", [brevo.SIN_RED, brevo.CLAVE_INVALIDA, brevo.RECHAZADO,
                                    brevo.LIMITE, brevo.PROVEEDOR])
def test_cb07_fallo_nunca_dice_enviado(codigo):
    posts = []
    a, espia, cap = _acciones({7: _ciclo(7)}, posts, brevo.Resultado(codigo))
    a.enviarCorreo([7], "mant@x.com")
    exito, texto = _fin(espia)
    assert not exito and texto == i18n.t("correo_brevo.error_" + codigo)
    registro = [b for r, b in posts if r == "/email/sent"][0]
    assert registro["resultado"] == codigo and registro["message_id"] is None


def test_cb07_textos_pedidos():
    i18n.fijar_idioma("es")
    assert i18n.t("correo_brevo.error_sin_red") == \
        "No se pudo enviar: el equipo no tiene conexión a internet"
    assert i18n.t("correo_brevo.error_clave_invalida") == \
        "La clave de correo del equipo está vencida o anulada. Contacte a soporte de Especifika"
    assert i18n.t("correo_brevo.error_limite") == \
        "Se alcanzó el límite diario de correos. Intente mañana"


def test_adjunto_grande_no_llega_a_brevo(monkeypatch):
    monkeypatch.setattr(brevo, "TOPE_ADJUNTO_BYTES", 3)
    posts = []
    a, espia, cap = _acciones({7: _ciclo(7)}, posts)
    a.enviarCorreo([7], "mant@x.com")
    exito, texto = _fin(espia)
    assert not exito and texto == i18n.t("correo_brevo.error_adjunto_grande")
    assert cap == []


def test_sin_clave_no_configurado():
    posts = []
    a, espia, cap = _acciones({7: _ciclo(7)}, posts)
    a._config.clave = None
    a.enviarCorreo([7], "mant@x.com")
    exito, texto = _fin(espia)
    assert not exito and texto == i18n.t("exportacion.correo_no_configurado") and cap == []
