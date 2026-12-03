"""LAB (2-dic): servicio del backend (verificación con caché, enlace del
inicio con la fila del ciclo, envío EN_CURSO, final e INTERRUMPIDO, cola con
reintento, rechazados, autenticación) contra un servidor falso y una base
real en tmp_path."""

import logging
from datetime import datetime

import pytest

from autoclave.core.runtime.laboratorio import configuracion as cfg
from autoclave.core.runtime.laboratorio import servicio as modulo
from autoclave.core.runtime.laboratorio.cola import ColaLaboratorio
from autoclave.core.runtime.laboratorio.servicio import ServicioLaboratorio
from autoclave.services.domain.logging.db_manager import DbManager
from tests.helpers.laboratorio_falso import ServidorLaboratorioFalso, puerto_cerrado

pytestmark = pytest.mark.req("REQ-133")

TOKEN = "lab_secreto_de_prueba_123"
U1, U2, U3 = "LV-00000018", "LV-00000026", "LV-00000034"
PUT = "/api/v1/autoclave/ciclos/AC-01/"


class Reloj:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _config(url):
    return cfg.desde_dict({"habilitado": True, "url": url, "equipo": "AC-01", "token": TOKEN,
                           "prefijos": ["LV"], "tiempo_verificar_s": 1.0, "tiempo_envio_s": 1.0})


def _verificacion(_m, _r, cuerpo):
    resultado = {U1: "ok", U2: "baja"}.get(cuerpo["identificador"], "desconocida")
    return 200, {"identificador": cuerpo["identificador"], "resultado": resultado,
                 "mensaje": "m", "advertencias": ["vencida", "otra"] if resultado == "ok" else []}


@pytest.fixture
def entorno(tmp_path):
    srv = ServidorLaboratorioFalso()
    srv.respuestas[("POST", "/api/v1/autoclave/verificar")] = _verificacion
    srv.respuestas[("GET", "/api/v1/autoclave/estado")] = (200, {"servicio": "ok"})
    srv.respuestas[("PUT", "*")] = (201, {"estado": "creado"})
    db = DbManager(tmp_path / "t.db")
    reloj = Reloj()
    s = ServicioLaboratorio(_config(srv.url), ColaLaboratorio(tmp_path / "envios.json"),
                            obtener_db=lambda: db, reloj=reloj)
    yield s, srv, db, reloj, tmp_path
    srv.cerrar()
    db.close()


def _crear_ciclo(db, numero=7):
    return db.crear_ciclo(numero=numero, tipo="solido", nombre="Instrumental 134", temp_ester=134,
                          tiempo_ester=4, modelo="M", serie="S", version_sw="1",
                          operador="Ana")


def _puts(srv):
    return [p for p in srv.peticiones if p["metodo"] == "PUT"]


def test_verificar_resultados_y_cache(entorno):
    s, srv, *_ = entorno
    v = s.verificar(" lv-00000018 ", "b-1")
    assert v["identificador"] == U1 and v["resultado"] == "ok"
    assert v["advertencias"] == ["vencida"]               # solo las del contrato
    assert s.verificacion_de(U1)["resultado"] == "ok"
    assert s.verificar(U2)["resultado"] == "baja"
    assert s.estado_publico()["conectado"] is True


@pytest.mark.parametrize("texto,motivo", [("LV-00000017", "control"), ("LVL-00000018", "lote"),
                                          ("LV-1", "formato")])
def test_rechazo_local_sin_red(entorno, texto, motivo):
    s, srv, *_ = entorno
    v = s.verificar(texto)
    assert v["resultado"] == "formato_invalido" and v["motivo"] == motivo
    assert srv.peticiones == []


def test_verificar_sin_conexion(tmp_path):
    s = ServicioLaboratorio(_config(puerto_cerrado()), ColaLaboratorio(tmp_path / "e.json"),
                            obtener_db=lambda: None)
    v = s.verificar(U1)
    assert v["resultado"] == "sin_conexion"
    assert s.estado_publico()["conectado"] is False


def test_verificar_401_marca_autenticacion(entorno):
    s, srv, *_ = entorno
    srv.respuestas[("POST", "/api/v1/autoclave/verificar")] = (401, {"detail": "x"})
    assert s.verificar(U1)["resultado"] == "sin_conexion"
    assert s.estado_publico()["error_autenticacion"] is True


def test_inicio_enlaza_y_envia_en_curso(entorno):
    s, srv, db, reloj, _ = entorno
    s.verificar(U1)
    s.verificar(U2)
    assert s.registrar_inicio([U1, U2, U3, U1, "basura", "LVL-00000018"]) == 3
    s.paso()                                    # sin fila todavía: espera
    assert _puts(srv) == []
    id_ciclo = _crear_ciclo(db)
    s.paso()
    put = _puts(srv)[-1]
    assert put["ruta"] == PUT + "7"
    c = put["cuerpo"]
    assert c["resultado"] == "EN_CURSO" and c["fin"] is None
    assert c["programa"] == "Instrumental 134" and c["operador"] == "Ana"
    assert datetime.fromisoformat(c["inicio"]).tzinfo is not None
    assert c["unidades"] == [
        {"identificador": U1, "orden": 1, "resultado_local": "ok", "sin_verificar": False},
        {"identificador": U2, "orden": 2, "resultado_local": "baja", "sin_verificar": False},
        {"identificador": U3, "orden": 3, "resultado_local": "", "sin_verificar": True}]
    assert c["sin_verificar"] is True
    assert s.estado_publico()["pendientes"] == 0
    # cierre normal: envío final con el resultado y la fecha de fin
    db.cerrar_ciclo(id_ciclo, "COMPLETADO")
    reloj.t += 10
    s.paso()
    final = _puts(srv)[-1]["cuerpo"]
    assert final["resultado"] == "COMPLETADO" and final["fin"] is not None
    assert final["unidades"] == c["unidades"]
    assert s._cola.abiertos() == []


def test_inicio_sin_unidades_no_envia(entorno):
    s, srv, db, *_ = entorno
    assert s.registrar_inicio([]) == 0
    assert s.registrar_inicio(["LV-00000017"]) == 0
    _crear_ciclo(db)
    s.paso()
    assert _puts(srv) == []


def test_un_ciclo_anterior_no_se_enlaza(entorno):
    s, srv, db, *_ = entorno
    _crear_ciclo(db, numero=6)
    db._conn.execute("UPDATE ciclos SET fecha_inicio='2020-01-01T00:00:00'")
    db._conn.commit()
    s.registrar_inicio([U1])
    s.paso()
    assert _puts(srv) == []
    _crear_ciclo(db, numero=7)
    s.paso()
    assert _puts(srv)[-1]["ruta"] == PUT + "7"


def test_inicio_que_no_llega_a_ciclo_se_descarta(entorno, caplog):
    s, srv, db, reloj, _ = entorno
    s.registrar_inicio([U1])
    reloj.t += modulo.PLAZO_ENLACE_S + 1
    with caplog.at_level(logging.WARNING):
        s.paso()
    _crear_ciclo(db)
    s.paso()
    assert _puts(srv) == []
    assert "no llegó a un ciclo" in caplog.text


@pytest.mark.parametrize("resultado,esperado", [("FALLO", "FALLO"), ("CANCELADO", "CANCELADO"),
                                                ("EMERGENCIA", "FALLO")])
def test_resultados_mapeados(entorno, resultado, esperado):
    s, srv, db, reloj, _ = entorno
    s.registrar_inicio([U1])
    id_ciclo = _crear_ciclo(db)
    s.paso()
    db.cerrar_ciclo(id_ciclo, resultado)
    reloj.t += 10
    s.paso()
    assert _puts(srv)[-1]["cuerpo"]["resultado"] == esperado


def test_interrumpido_tras_reinicio(entorno):
    s, srv, db, reloj, tmp_path = entorno
    srv.respuestas[("PUT", "*")] = (500, {})            # el EN_CURSO no llega
    s.registrar_inicio([U1])
    _crear_ciclo(db)
    s.paso()
    # «reinicio»: servicio nuevo con el mismo archivo; la base cierra el ciclo
    srv.respuestas[("PUT", "*")] = (201, {})
    db.cerrar_ciclos_interrumpidos("corte")
    s2 = ServicioLaboratorio(s.config, ColaLaboratorio(tmp_path / "envios.json"),
                             obtener_db=lambda: db, reloj=reloj)
    s2.paso()
    cuerpo = _puts(srv)[-1]["cuerpo"]
    assert cuerpo["resultado"] == "INTERRUMPIDO" and cuerpo["fin"] is not None
    assert s2.estado_publico()["pendientes"] == 0


def test_sin_conexion_reintenta_con_espera_creciente(entorno):
    s, srv, db, reloj, _ = entorno
    url_buena = s.config.url
    s.registrar_inicio([U1])
    _crear_ciclo(db)
    srv.respuestas[("PUT", "*")] = (503, {})
    s.paso()
    assert s.estado_publico()["pendientes"] == 1
    n = len(_puts(srv))
    s.paso()                                    # dentro de la espera: no reintenta
    assert len(_puts(srv)) == n
    reloj.t += modulo.ESPERA_MIN_S + 0.1
    srv.respuestas[("PUT", "*")] = (200, {})
    s.paso()
    assert s.estado_publico()["pendientes"] == 0
    assert url_buena == s.config.url


def test_409_va_a_rechazados_sin_reintentar(entorno):
    s, srv, db, reloj, _ = entorno
    srv.respuestas[("PUT", "*")] = (409, {"detail": "resultado final distinto"})
    s.registrar_inicio([U1])
    _crear_ciclo(db)
    s.paso()
    reloj.t += 100
    s.paso()
    assert len(_puts(srv)) == 1
    est = s.estado_publico()
    assert est["pendientes"] == 0 and est["rechazados"] == 1


def test_403_se_reintenta_y_marca_autenticacion(entorno):
    s, srv, db, reloj, _ = entorno
    srv.respuestas[("PUT", "*")] = (403, {"detail": "otro equipo"})
    s.registrar_inicio([U1])
    _crear_ciclo(db)
    s.paso()
    est = s.estado_publico()
    assert est["pendientes"] == 1 and est["error_autenticacion"] is True


def test_cola_que_falla_no_lanza(entorno, monkeypatch):
    s, srv, db, *_ = entorno

    def roto(*a, **k):
        raise RuntimeError("roto")
    monkeypatch.setattr(s, "unidades_del_inicio", roto)
    assert s.registrar_inicio([U1]) == 0


def test_deshabilitado_no_hace_nada(tmp_path):
    s = ServicioLaboratorio(cfg.DESHABILITADO, ColaLaboratorio(tmp_path / "e.json"),
                            obtener_db=lambda: None)
    assert s.registrar_inicio([U1]) == 0
    s.iniciar()
    assert s._hilo is None
    assert s.estado_publico() == {"habilitado": False, "equipo": "", "prefijos": [],
                                  "conectado": None, "ultimo_contacto": None,
                                  "error_autenticacion": False, "pendientes": 0,
                                  "rechazados": 0}
    assert not (tmp_path / "e.json").exists()


def test_token_fuera_de_logs_y_estado(entorno, caplog):
    s, srv, db, reloj, _ = entorno
    with caplog.at_level(logging.DEBUG):
        s.iniciar()
        s.verificar(U1)
        s.registrar_inicio([U1])
        _crear_ciclo(db)
        s.paso()
        s.detener()
    assert TOKEN not in caplog.text
    assert TOKEN not in str(s.estado_publico())
    assert TOKEN not in (s._cola._ruta.read_text(encoding="utf-8"))
