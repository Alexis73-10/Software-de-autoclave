"""LAB (2-dic): cliente HTTP (urllib) contra un servidor falso en 127.0.0.1
y cola persistente de envíos."""

import json
import logging
import time

import pytest

from autoclave.core.runtime.laboratorio import configuracion as cfg
from autoclave.core.runtime.laboratorio.cliente import ClienteLaboratorio, SinConexion
from autoclave.core.runtime.laboratorio.cola import ColaLaboratorio
from tests.helpers.laboratorio_falso import ServidorLaboratorioFalso, puerto_cerrado

pytestmark = pytest.mark.req("REQ-132")

TOKEN = "lab_secreto_de_prueba_123"


def _config(url, **extra):
    return cfg.desde_dict({"habilitado": True, "url": url, "equipo": "AC-01", "token": TOKEN,
                           "prefijos": ["LV"], **extra})


@pytest.fixture
def servidor():
    s = ServidorLaboratorioFalso()
    yield s
    s.cerrar()


def test_estado_y_cabecera(servidor):
    servidor.respuestas[("GET", "/api/v1/autoclave/estado")] = (
        200, {"servicio": "ok", "version": "0.1.0", "hora_servidor": "x", "equipo": "AC-01"})
    r = ClienteLaboratorio(_config(servidor.url)).estado()
    assert r.status == 200 and r.datos["servicio"] == "ok"
    assert servidor.peticiones[0]["cabeceras"]["Authorization"] == "Bearer " + TOKEN


@pytest.mark.parametrize("resultado", ["ok", "desconocida", "baja", "en_otro_ciclo",
                                       "formato_invalido"])
def test_verificar_cada_resultado(servidor, resultado):
    servidor.respuestas[("POST", "/api/v1/autoclave/verificar")] = (
        200, {"identificador": "LV-00000018", "resultado": resultado, "mensaje": "m",
              "advertencias": []})
    r = ClienteLaboratorio(_config(servidor.url)).verificar("LV-00000018", "b-1")
    assert r.status == 200 and r.datos["resultado"] == resultado
    assert servidor.peticiones[0]["cuerpo"] == {"equipo": "AC-01", "ciclo_borrador_id": "b-1",
                                                "identificador": "LV-00000018"}


@pytest.mark.parametrize("status", [401, 403, 409, 422, 500])
def test_codigos_http_vuelven_como_respuesta(servidor, status):
    servidor.respuestas[("PUT", "/api/v1/autoclave/ciclos/AC-01/7")] = (status, {"detail": "d"})
    r = ClienteLaboratorio(_config(servidor.url)).enviar_ciclo(7, {"a": 1})
    assert r.status == status and r.datos == {"detail": "d"}
    assert servidor.peticiones[0]["cuerpo"] == {"a": 1}


def test_201_y_200_del_put(servidor):
    servidor.respuestas[("PUT", "/api/v1/autoclave/ciclos/AC-01/7")] = (201, {"estado": "creado"})
    assert ClienteLaboratorio(_config(servidor.url)).enviar_ciclo(7, {}).status == 201


def test_tiempo_agotado(servidor):
    servidor.demora_s = 1.0
    servidor.respuestas[("GET", "/api/v1/autoclave/estado")] = (200, {})
    c = ClienteLaboratorio(_config(servidor.url, tiempo_verificar_s=0.2))
    t0 = time.monotonic()
    with pytest.raises(SinConexion) as e:
        c.estado()
    assert e.value.motivo == "tiempo_agotado"
    assert time.monotonic() - t0 < 0.9


def test_sin_conexion_sin_token_en_el_error():
    c = ClienteLaboratorio(_config(puerto_cerrado()))
    with pytest.raises(SinConexion) as e:
        c.verificar("LV-00000018")
    assert e.value.motivo in ("sin_red", "tiempo_agotado")   # Windows reintenta el SYN
    assert TOKEN not in str(e.value) and TOKEN not in repr(e.value)


def test_respuesta_ilegible(servidor):
    servidor.respuestas[("GET", "/api/v1/autoclave/estado")] = (200, b"no json")
    with pytest.raises(SinConexion) as e:
        ClienteLaboratorio(_config(servidor.url)).estado()
    assert e.value.motivo == "respuesta_ilegible"


# ── cola ────────────────────────────────────────────────────────────────

def test_cola_persiste_tras_reinicio_y_reemplaza_por_ciclo(tmp_path):
    ruta = tmp_path / "laboratorio_envios.json"
    c = ColaLaboratorio(ruta)
    c.encolar(5, 50, {"resultado": "EN_CURSO"})
    c.encolar(6, 60, {"resultado": "EN_CURSO"})
    c.encolar(5, 50, {"resultado": "COMPLETADO"})
    c.abrir_ciclo(60, 6, [{"identificador": "LV-00000018"}])
    c2 = ColaLaboratorio(ruta)          # «reinicio»
    assert [(e["numero_ciclo"], e["cuerpo"]["resultado"]) for e in c2.entradas()] == [
        (5, "COMPLETADO"), (6, "EN_CURSO")]
    assert c2.abiertos()[0]["numero_ciclo"] == 6
    assert c2.ids_enlazados() == {50, 60}
    assert not ruta.with_name(ruta.name + ".tmp").exists()


def test_cola_enviado_rechazado_y_fallido(tmp_path):
    c = ColaLaboratorio(tmp_path / "e.json")
    c.encolar(1, 10, {"r": 1})
    c.encolar(2, 20, {"r": 2})
    assert c.fallido(1, {"r": 1}) == 1
    c.enviado(1, {"r": "otro"})          # otro cuerpo (reemplazado mientras se enviaba): queda
    assert c.pendientes() == 2
    c.enviado(1, {"r": 1})
    c.rechazado(2, {"r": 2}, 409, "cambio de resultado")
    assert c.pendientes() == 0
    rech = ColaLaboratorio(tmp_path / "e.json").rechazados()
    assert rech[0]["numero_ciclo"] == 2 and rech[0]["codigo"] == 409


def test_cola_ilegible_se_aparta(tmp_path, caplog):
    ruta = tmp_path / "e.json"
    ruta.write_text("{roto", encoding="utf-8")
    with caplog.at_level(logging.ERROR):
        c = ColaLaboratorio(ruta)
    assert c.pendientes() == 0
    assert (tmp_path / "e.json.ilegible").exists()


def test_cola_fallo_de_escritura_no_lanza(tmp_path, monkeypatch):
    from autoclave.core.runtime.laboratorio import cola as modulo

    def falla(*a, **k):
        raise OSError("disco lleno")
    monkeypatch.setattr(modulo, "escribir_texto_atomico", falla)
    c = ColaLaboratorio(tmp_path / "e.json")
    c.encolar(1, 10, {})
    assert c.pendientes() == 1               # sigue en memoria
