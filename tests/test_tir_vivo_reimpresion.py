"""TIR-05, TIR-07 y TIR-08 de punta a punta con el CycleLogger.

- La tirilla en vivo (lo enviado a la impresora, concatenado y sin bytes de
  control) es igual a la reimpresión del mismo ciclo desde la base.
- Las columnas quedan fijas al iniciar el ciclo aunque el programa cambie sus
  entradas mostradas a mitad del ciclo; se guardan en `ciclos.columnas_ticket`
  y en el encabezado del respaldo, y los valores en `lecturas.valor_1..3` (base
  y respaldo). La reimportación del respaldo conserva las columnas.
- Un ciclo o respaldo anterior a TIR (sin columnas) se reimprime con la
  Principal y la presión de cámara.
- Migración v16 → v17 sobre una base existente.
- Ningún byte de control en la base, la reimpresión, el texto del PDF ni el
  paquete de liberación.
"""

import json
import sqlite3
from types import SimpleNamespace

import pytest

from autoclave.core.runtime import columnas_ticket as ct
from autoclave.core.runtime.respaldo_ciclos import RespaldoCiclos, reimportar
from autoclave.services.domain.logging import db_manager as dbm
from autoclave.services.domain.logging import ticket_formatter as tf
from autoclave.services.domain.logging.cycle_logger import CycleLogger
from autoclave.services.domain.logging.db_manager import DbManager
from autoclave.state_machine.machine.enum_global import GlobalState

CONTROL = ("\x1b", "\x1d", "\x10")
MOTIVO_INT = "Ciclo interrumpido: corte"


class _Reloj:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class _Estado:
    def __init__(self):
        self.maquina = GlobalState.CICLO
        self.fase_ciclo = "PRECALENTAMIENTO"
        self.sub_estado_ciclo = ""
        self.sensores_temp = {"temp_camara": 95.3, "temp_ref": 93.8, "temp_2_camara": 50.0}
        self.sensores_pres = {"pres_camara": 101.8, "pres_chaqueta": 220.0}
        self.motivo_fallo = ""
        self.codigo_fallo = ""
        self.valores_fallo = None
        self.f0_acumulado = 0.0
        self.avisos_ciclo = []

    def get_machine_state(self):
        return self.maquina


class _Programa:
    id, name, number = "instrumental_134", "Instrumental 134", 2

    def __init__(self, entradas):
        self.sensores = {"temp_camara": "principal", "temp_ref": "referencia",
                         "temp_2_camara": "no_en_uso"}
        self.entradas_mostradas = list(entradas)

    def get_param(self, seccion, nombre, default=None):
        # en float: con un entero el encabezado en vivo dice «134 C» y la
        # reimpresión «134.0 C» (diferencia anterior a TIR, fuera de la tabla;
        # anotada en R_informe.md)
        return {("esterilizacion", "temperatura_esterilizacion"): 134.0,
                ("esterilizacion", "tiempo_esterilizacion"): 4.0,
                ("globals", "F0"): False}.get((seccion, nombre), default)

    def instantanea(self):
        return {"id": self.id, "parameters": {}}


class _Impresora:
    """Como RealtimePrinter.enqueue: un salto al final salvo tras \\n o ESC 2."""

    def __init__(self):
        self.trabajos = []

    def enqueue(self, texto):
        if not texto.endswith(("\n", tf.ESC_INTERLINEA_FABRICA)):
            texto += "\n"
        self.trabajos.append(texto)

    def enviado(self):
        return "".join(self.trabajos)


@pytest.fixture
def habilitadas(monkeypatch):
    from autoclave.core.runtime import io_names
    monkeypatch.setattr(io_names, "leer_io_enabled", lambda profile=None: {
        "AI": ["temp_camara", "temp_2_camara", "temp_referencia", "pres_camara",
               "pres_chaqueta"]})


def _entorno(tmp_path, entradas, db=None):
    from autoclave.installation.equipment import EquipmentClass
    db = db if db is not None else DbManager(tmp_path / "a.db")
    estado, reloj, imp = _Estado(), _Reloj(), _Impresora()
    respaldo = RespaldoCiclos(tmp_path / "respaldo")
    perfil = SimpleNamespace(serial_number="S1", model_id="M1",
                             equipment_class=EquipmentClass.PISO_LAB)
    programa = _Programa(entradas)
    cl = CycleLogger(db, estado, {"intervalo_impresion": 60,
                                  "intervalo_impresion_esterilizacion": 60},
                     perfil, SimpleNamespace(get_selected_cycle=lambda: programa),
                     printer=imp, reloj_mono=reloj, respaldo=respaldo)
    return cl, db, estado, reloj, imp, respaldo, programa


def _avanzar(cl, reloj, segundos, paso=5.0):
    for _ in range(int(segundos / paso)):
        reloj.t += paso
        cl.update()


def _ciclo_completo(cl, estado, reloj, programa, sin_dato_en="H"):
    cl.update()                                     # inicio + primera fila PH
    _avanzar(cl, reloj, 60)
    for fase, t, r, p in (("PRE_VACIO", 88.1, 86.0, 15.2), ("CALENTAMIENTO", 128.7, 120.0, 253.9),
                          ("ESTERILIZACION", 134.3, 134.1, 306.8)):
        # a mitad del ciclo el programa cambia sus entradas: no debe afectar
        programa.entradas_mostradas = ["pres_chaqueta"]
        estado.fase_ciclo = fase
        estado.sensores_temp.update(temp_camara=t, temp_ref=r)
        estado.sensores_pres.update(pres_camara=p)
        if fase == "CALENTAMIENTO" and sin_dato_en == "H":
            estado.sensores_temp["temp_ref"] = None
        cl.update()
        _avanzar(cl, reloj, 120)
    estado.fase_ciclo = "COMPLETADO"
    estado.entrega_camara = {"entregada": True}
    cl.update()


def test_vivo_igual_a_reimpresion_y_columnas_fijas(tmp_path, habilitadas):
    # TIR-11: temp_2_camara (No en uso) queda cuarta: fuera por el tope de 3
    entradas = ["temp_camara", "temp_referencia", "pres_camara", "temp_2_camara"]
    cl, db, estado, reloj, imp, respaldo, prog = _entorno(tmp_path, entradas)
    _ciclo_completo(cl, estado, reloj, prog)
    cid = db._conn.execute("SELECT id FROM ciclos").fetchone()[0]

    enviado = imp.enviado()
    # TIR-02: cada trabajo con tabla termina en ESC 2 y el trabajo es autocontenido
    for trabajo in imp.trabajos:
        if any(tf.es_linea_tabla(l) for l in tf.sin_control(trabajo).split("\n")):
            assert trabajo.startswith(tf.ESC_INTERLINEA_TABLA) or \
                tf.ESC_INTERLINEA_TABLA in trabajo
            assert trabajo.endswith(tf.ESC_INTERLINEA_FABRICA)
    vivo = tf.sin_control(enviado)

    fila = dict(db.get_ciclo(cid))
    lecturas = [dict(r) for r in db.get_lecturas_para_imprimir(cid)]
    reimpreso = tf.format_ticket(fila, lecturas)
    assert vivo.rstrip("\n") == reimpreso.rstrip("\n")

    # columnas fijas al inicio (temp_2_camara cuarta: fuera por el tope)
    cols = json.loads(fila["columnas_ticket"])
    assert [c["clave"] for c in cols] == ["temp_camara", "temp_referencia", "pres_camara"]
    assert cols[0]["principal"] and cols[0]["nombre"]["es"] == "Temperatura cámara"
    assert "T1: Temperatura cámara (control)" in vivo
    assert "P2" not in vivo and "Presión chaqueta" not in vivo
    # separadores: uno por cambio de fase (PH→PV→H→S→E), ninguno antes de la primera
    assert vivo.count(tf.linea_separador_fase(cols)) == 4
    # valores guardados por lectura; la Referencia sin dato en H
    h = [r for r in lecturas if r["fase_codigo"] == "H"]
    assert h and all(r["valor_2"] is None for r in h) and h[0]["valor_1"] == pytest.approx(128.7)
    assert "│   ---│" in vivo
    s = [r for r in lecturas if r["fase_codigo"] == "S"][0]
    assert (s["valor_1"], s["valor_2"], s["valor_3"]) == pytest.approx((134.3, 134.1, 306.8))

    # respaldo: columnas en el encabezado y valores en cada lectura
    datos = respaldo.leer(respaldo.pendientes()[0])
    assert datos["encabezado"]["columnas_ticket"] == cols
    assert all("valor_1" in l for l in datos["lecturas"])

    # sin bytes de control en la base
    for k, v in fila.items():
        assert not (isinstance(v, str) and any(c in v for c in CONTROL)), k
    assert not any(c in reimpreso for c in CONTROL)
    db.close()


def test_reimportar_respaldo_conserva_columnas(tmp_path, habilitadas):
    from autoclave.backend.arranque.sin_bd import BdNoDisponible
    from unittest.mock import MagicMock
    entradas = ["pres_camara", "temp_camara"]
    cl, _, estado, reloj, imp, respaldo, prog = _entorno(tmp_path, entradas, db=BdNoDisponible())
    cl.sin_base_de_datos = True
    cl.contador = MagicMock()
    cl.contador.siguiente.return_value = 12
    _ciclo_completo(cl, estado, reloj, prog, sin_dato_en=None)
    db = DbManager(tmp_path / "b.db")
    r = reimportar(respaldo, db, MOTIVO_INT)
    assert len(r["importados"]) == 1
    fila = dict(db._conn.execute("SELECT * FROM ciclos").fetchone())
    assert [c["clave"] for c in json.loads(fila["columnas_ticket"])] == \
        ["pres_camara", "temp_camara"]
    lecturas = [dict(x) for x in db.get_lecturas_para_imprimir(fila["id"])]
    texto = tf.format_ticket(fila, lecturas)
    assert "           │  P1  │  T1  " in texto
    # la tabla reimportada es la misma que salió en vivo (el encabezado de un
    # ciclo sin base ya difería antes de TIR: «SIN OPERADOR / SIN BD»)
    def tabla(t):
        return [l for l in t.split("\n") if tf.es_linea_tabla(l)]
    assert tabla(tf.sin_control(imp.enviado())) == tabla(texto)
    db.close()


def test_respaldo_viejo_sin_columnas_se_reimprime_con_principal_y_presion(tmp_path, habilitadas):
    from autoclave.backend.arranque.sin_bd import BdNoDisponible
    from unittest.mock import MagicMock
    cl, _, estado, reloj, imp, respaldo, prog = _entorno(
        tmp_path, ["temp_referencia", "pres_chaqueta"], db=BdNoDisponible())
    cl.sin_base_de_datos = True
    cl.contador = MagicMock()
    cl.contador.siguiente.return_value = 12
    _ciclo_completo(cl, estado, reloj, prog, sin_dato_en=None)
    # respaldo con el formato anterior a TIR: sin columnas ni valores
    ruta = respaldo.pendientes()[0]
    registros = [json.loads(l) for l in ruta.read_text(encoding="utf-8").splitlines() if l]
    for r in registros:
        r.pop("columnas_ticket", None)
        for k in ("valor_1", "valor_2", "valor_3"):
            r.pop(k, None)
    ruta.write_text("".join(json.dumps(r) + "\n" for r in registros), encoding="utf-8")
    db = DbManager(tmp_path / "c.db")
    assert reimportar(respaldo, db, MOTIVO_INT)["importados"]
    fila = dict(db._conn.execute("SELECT * FROM ciclos").fetchone())
    assert fila["columnas_ticket"] is None
    lecturas = [dict(x) for x in db.get_lecturas_para_imprimir(fila["id"])]
    assert all(x["valor_1"] is None for x in lecturas)
    texto = tf.format_ticket(fila, lecturas)
    assert "           │  T1  │  P1  " in texto
    assert "S  00:05:00│ 134.3│ 306.8" in texto
    db.close()


def test_migracion_v16_a_v17_y_ciclo_viejo(tmp_path, monkeypatch):
    ruta = tmp_path / "v.db"
    with monkeypatch.context() as m:
        m.setattr(dbm, "_MIGRACIONES", tuple(x for x in dbm._MIGRACIONES if x[0] <= 16))
        db = DbManager(db_path=ruta)
        assert db.get_version_esquema() == 16
        i = db.crear_ciclo(numero=1, tipo="t", nombre="N", temp_ester=134, tiempo_ester=4,
                           modelo="M", serie="S", version_sw="1",
                           asignacion_sensores=json.dumps({"temp_camara": "referencia", "temp_ref": "principal"}))
        db._conn.execute(
            "INSERT INTO lecturas (ciclo_id, timestamp_rel, timestamp_abs, fase_codigo,"
            " temp_camara, pres_camara, para_imprimir, temp_principal)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (i, "00:01:00", "2026-11-01T10:01:00", "S", 133.0, 305.0, 1, 134.2))
        db._conn.commit()
        db.cerrar_ciclo(i, "COMPLETADO")
        db.close()
    db = DbManager(db_path=ruta)
    assert db.get_version_esquema() == dbm.ESQUEMA_VERSION == 17
    nombres = {r[1] for r in db._conn.execute("PRAGMA table_info(lecturas)")}
    assert {"valor_1", "valor_2", "valor_3"} <= nombres
    assert "columnas_ticket" in {r[1] for r in db._conn.execute("PRAGMA table_info(ciclos)")}
    fila = dict(db.get_ciclo(i))
    lecturas = [dict(r) for r in db.get_lecturas_para_imprimir(i)]
    # ciclo viejo: la Principal guardada (temp_principal) como T1 y pres_camara como P1
    cols = tf.columnas_de_ciclo(fila)
    assert [c["clave"] for c in cols] == ["temp_referencia", "pres_camara"]
    assert "S  00:01:00│ 134.2│ 305.0" in tf.format_ticket(fila, lecturas)
    db.close()
    db = DbManager(db_path=ruta)                     # idempotente
    assert db.get_version_esquema() == 17
    db.close()


def test_sin_bytes_de_control_en_pdf_y_liberacion(tmp_path, habilitadas):
    from autoclave.core.runtime import paquete_liberacion
    from autoclave.services.domain.exportacion import pdf_liberacion
    cl, db, estado, reloj, imp, respaldo, prog = _entorno(
        tmp_path, ["temp_camara", "temp_referencia", "pres_camara"])
    _ciclo_completo(cl, estado, reloj, prog)
    conn = sqlite3.connect(str(tmp_path / "a.db"))
    conn.row_factory = sqlite3.Row
    ciclo = dict(conn.execute("SELECT * FROM ciclos").fetchone())
    texto = paquete_liberacion._ticket(conn, ciclo)
    conn.close()
    assert "│" in texto and not any(c in texto for c in CONTROL)
    pdf = pdf_liberacion.ciclo_pdf({"ciclo": ciclo, "grafica": [], "alarmas": [], "ticket": texto})
    assert pdf.startswith(b"%PDF") and b"\x1b3" not in pdf and b"\x1b2" not in pdf
    db.close()
