# tests/test_c2_acciones_correo_manual.py
#
# C2 (tanda 7), adaptado a COR (3-dic, API de Brevo): AccionesCiclos con el
# `correo.enviar` real y un transporte de Brevo simulado que guarda el cuerpo
# JSON. Guardadas, manual, mixtas, dirección inválida, envío no aceptado y sin
# red. «Enviado» solo con 201 y messageId; la dirección escrita a mano no se
# agrega a los guardados; cada intento queda en la bitácora (POST /email/sent)
# sin la clave. Brevo acepta o rechaza el envío entero (ya no hay resultado
# por destinatario).

import json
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
from autoclave.ui_qml.bridge.acciones_ciclos import AccionesCiclos
from autoclave.ui_qml.exportacion import correo
from autoclave.ui_qml.exportacion.config_correo import ConfigCorreo

_GUARDADOS = [{"nombre": "Mantenimiento", "correo": "mant@x.com"},
              {"nombre": "Calidad", "correo": "cal@x.com"}]
_CLAVE = "clave-secreta-123"


@pytest.fixture(scope="module", autouse=True)
def qt_app():
    return QCoreApplication.instance() or QApplication(sys.argv)


def _get(ruta, **k):
    i = int(ruta.split("/")[3])
    if ruta.endswith("/ticket"):
        return {"ciclo": {"id": i, "numero_ciclo": i, "serie": "S1", "modelo": "M",
                          "version_sw": "1", "nombre_ciclo": "Instrumental 134",
                          "tipo_ciclo": "instrumental_134", "temp_esterilizacion": 134,
                          "tiempo_esterilizacion": 4, "fecha_inicio": "2026-09-15T08:00:00",
                          "fecha_fin": "2026-09-15T08:40:00", "resultado": "COMPLETADO",
                          "motivo_fallo": None}, "lecturas": []}
    return {"ciclo_db_id": i, "lecturas": []}


class _Entorno:
    def __init__(self, resultado=None):
        self.backend = MagicMock()
        self.posts = []
        self.backend.post.side_effect = lambda ruta, body, **k: (self.posts.append((ruta, body)),
                                                                 {"ok": True})[1]
        self.backend.get.side_effect = _get
        self.config = ConfigCorreo(remitente="equipo@x.com",
                                   destinos=[dict(d) for d in _GUARDADOS], clave=_CLAVE)
        self.guardados_antes = json.dumps(self.config.destinos)
        self.cuerpos = []          # cuerpos JSON que habrían ido a Brevo
        self._resultado = resultado or brevo.Resultado(brevo.ENVIADO, message_id="<m-1>",
                                                       http=201)

        def transporte(clave, cuerpo):
            assert clave == _CLAVE
            self.cuerpos.append(cuerpo)
            return self._resultado

        def generar_pdf(ruta, *a):
            with open(ruta, "wb") as f:
                f.write(b"%PDF-x")

        self.a = AccionesCiclos(self.backend, cargar_config=lambda: self.config,
                                ejecutar=lambda t: t(), generar_pdf=generar_pdf,
                                enviar=lambda c, m: correo.enviar(c, m, transporte=transporte),
                                sesion_activa=lambda: True)   # REP-13: con sesión
        self.terminadas = QSignalSpy(self.a.accionTerminada)

    def para(self):
        assert len(self.cuerpos) == 1
        return [t["email"] for t in self.cuerpos[0]["to"]]

    def resultado(self):
        QCoreApplication.processEvents()
        assert self.terminadas.count() == 1
        return tuple(self.terminadas.at(0))

    def bitacora(self):
        filas = [b for r, b in self.posts if r == "/email/sent"]
        assert len(filas) == 1, self.posts
        assert _CLAVE not in json.dumps(filas[0])
        return filas[0]


def test_guardada():
    e = _Entorno()
    e.a.enviarCorreo([12], "mant@x.com")
    exito, mensaje = e.resultado()
    assert exito and "mant@x.com" in mensaje
    assert e.para() == ["mant@x.com"]
    assert e.cuerpos[0]["sender"]["email"] == "equipo@x.com"
    b = e.bitacora()
    assert b == {"tipo": "ciclos", "destinatarios": ["mant@x.com"], "manuales": [],
                 "ciclos": [12], "resultado": "enviado", "message_id": "<m-1>"}


def test_todas_las_guardadas():
    e = _Entorno()
    e.a.enviarCorreo([12], "mant@x.com,cal@x.com")
    exito, mensaje = e.resultado()
    assert exito and "mant@x.com" in mensaje and "cal@x.com" in mensaje
    assert e.para() == ["mant@x.com", "cal@x.com"]


def test_manual_sola_llega_y_no_se_guarda():
    e = _Entorno()
    e.a.enviarCorreo([12], " Juan@Gmail.com ")
    exito, mensaje = e.resultado()
    assert exito and "Juan@Gmail.com" in mensaje
    assert e.para() == ["Juan@Gmail.com"]
    assert json.dumps(e.config.destinos) == e.guardados_antes
    assert e.a.destinos == _GUARDADOS
    b = e.bitacora()
    assert b["manuales"] == ["Juan@Gmail.com"] and b["resultado"] == "enviado"


def test_mixta_manual_y_guardadas():
    e = _Entorno()
    e.a.enviarCorreo([12, 13], "juan@gmail.com,mant@x.com,cal@x.com")
    exito, _ = e.resultado()
    assert exito
    assert e.para() == ["juan@gmail.com", "mant@x.com", "cal@x.com"]
    assert json.dumps(e.config.destinos) == e.guardados_antes
    b = e.bitacora()
    assert b["manuales"] == ["juan@gmail.com"] and b["ciclos"] == [12, 13]


def test_direccion_invalida_no_envia_y_dice_cual():
    e = _Entorno()
    e.a.enviarCorreo([12], "mant@x.com,juan@gmail")
    exito, mensaje = e.resultado()
    assert not exito and "juan@gmail" in mensaje
    assert e.cuerpos == []
    assert [r for r, _ in e.posts] == []          # sin intento: nada en la bitácora


def test_rechazo_nunca_dice_enviado():
    e = _Entorno(brevo.Resultado(brevo.RECHAZADO, http=400))
    e.a.enviarCorreo([12], "malo@x.com")
    exito, mensaje = e.resultado()
    assert not exito and mensaje == i18n.t("correo_brevo.error_rechazado")
    assert "Se envi" not in mensaje
    b = e.bitacora()
    assert b["resultado"] == "rechazado" and b["message_id"] is None


def test_201_sin_message_id_nunca_dice_enviado():
    # CB-07: el transporte real devuelve «proveedor» si falta el messageId
    e = _Entorno(brevo.Resultado(brevo.PROVEEDOR, http=201))
    e.a.enviarCorreo([12], "mant@x.com")
    exito, mensaje = e.resultado()
    assert not exito and "Se envi" not in mensaje
    assert e.bitacora()["resultado"] == "proveedor"


def test_sin_red():
    e = _Entorno(brevo.Resultado(brevo.SIN_RED))
    e.a.enviarCorreo([12], "juan@gmail.com")
    exito, mensaje = e.resultado()
    assert not exito and "internet" in mensaje
    b = e.bitacora()
    assert b["resultado"] == "sin_red" and b["destinatarios"] == ["juan@gmail.com"]


def test_resumen_tambien_registra_el_resultado():
    e = _Entorno(brevo.Resultado(brevo.LIMITE, http=429))
    e.backend.get.side_effect = lambda ruta, **k: {
        "desde": "2026-09-01", "hasta": "2026-09-30", "serie": "S", "modelo": "M",
        "totales": {"total": 1, "completados": 1, "fallos": 0, "cancelados": 0,
                    "sin_cierre": 0}, "por_programa": [], "causas_fallo": []}
    e.a._generar_pdf_resumen = lambda ruta, *a: open(ruta, "wb").write(b"%PDF")
    e.a.enviarResumen("mes", "2026-09-15", "juan@gmail.com,cal@x.com")
    exito, mensaje = e.resultado()
    assert not exito and mensaje == i18n.t("correo_brevo.error_limite")
    b = e.bitacora()
    assert b["tipo"] == "resumen" and b["resultado"] == "limite"
    assert b["destinatarios"] == ["juan@gmail.com", "cal@x.com"]
    assert b["manuales"] == ["juan@gmail.com"]


def test_la_bitacora_caida_no_cambia_el_resultado():
    e = _Entorno()
    e.backend.post.side_effect = ConnectionError("sin backend")
    e.a.enviarCorreo([12], "juan@gmail.com")
    exito, mensaje = e.resultado()
    assert exito and "juan@gmail.com" in mensaje
