"""Ajuste 27-nov: «Imprimir prueba» (POST /printer/test) y su tira."""

import pytest

from tests.helpers.sesion_f6_controladores import SesionManual, app, conservar, r
from autoclave.ui_qml.controllers.parametros_equipo_controller import ParametrosEquipoController
from autoclave.devices.printer.ticket_prueba import ANCHO, texto_prueba

RUTA = "/printer/test"


@pytest.fixture(scope="module", autouse=True)
def _app():
    return app()


def _ctrl():
    s = SesionManual()
    return conservar(ParametrosEquipoController(sesion=s, perfil=lambda: None)), s


def test_envia_y_muestra_enviando_sin_duplicar():
    c, s = _ctrl()
    assert c.imprimirPrueba() is True and c.pruebaImpresora == "enviando"
    assert c.imprimirPrueba() is False
    assert s.cuenta("POST", RUTA) == 1


@pytest.mark.parametrize("datos, esperado", [
    ({"impreso": True, "estado": "lista"}, "impresa"),
    ({"impreso": False, "estado": "desconectada"}, "desconectada"),
    ({"impreso": False, "estado": "sin_papel"}, "sin_papel"),
    ({"impreso": False, "estado": "lista"}, "no_impresa"),
    ({}, "no_impresa"),
])
def test_resultado(datos, esperado):
    c, s = _ctrl()
    c.imprimirPrueba()
    s.responder_ultimo("POST", RUTA, r(datos=datos))
    assert c.pruebaImpresora == esperado


def test_sin_respuesta_es_error():
    c, s = _ctrl()
    c.imprimirPrueba()
    s.responder_ultimo("POST", RUTA, r(causa="backend_no_responde", estado=None))
    assert c.pruebaImpresora == "error"


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_tira_de_32_columnas_en_cp437(idioma):
    texto = texto_prueba(idioma=idioma)
    assert all(len(l) <= ANCHO for l in texto.splitlines())
    assert "12345678901234567890123456789012" in texto
    texto.encode("cp437")        # sin caracteres que la impresora no tenga


def test_ruta_no_imprime_con_la_impresora_desconectada(monkeypatch):
    from unittest.mock import MagicMock
    import autoclave.backend.server  # noqa: F401  (las rutas se cargan desde el servidor)
    from autoclave.backend.rutas import reportes
    from autoclave.devices.printer import win32_printer
    ctx = MagicMock()
    ctx.realtime_printer.estado.return_value = "desconectada"
    monkeypatch.setattr(reportes, "context", ctx)
    monkeypatch.setattr(win32_printer, "print_startup",
                        lambda *a: pytest.fail("no debe imprimir"))
    assert reportes.post_printer_test(sesion=MagicMock()) == {"impreso": False,
                                                              "estado": "desconectada"}


def test_ruta_imprime_con_la_impresora_lista(monkeypatch):
    from unittest.mock import MagicMock
    import autoclave.backend.server  # noqa: F401  (las rutas se cargan desde el servidor)
    from autoclave.backend.rutas import reportes
    from autoclave.devices.printer import win32_printer
    ctx = MagicMock()
    ctx.realtime_printer.estado.return_value = "lista"
    monkeypatch.setattr(reportes, "context", ctx)
    enviados = []
    monkeypatch.setattr(win32_printer, "print_startup", lambda t: enviados.append(t) or True)
    assert reportes.post_printer_test(sesion=MagicMock()) == {"impreso": True, "estado": "lista"}
    assert len(enviados) == 1
