"""COR (3-dic), CB-09: consulta mensual de la clave de Brevo."""

import json
from datetime import datetime, timedelta

from autoclave.services.domain.correo import brevo, uso_mensual

AHORA = datetime(2026, 12, 3, 12, 0, 0)


def _consultar(codigos):
    llamadas = []

    def consultar(clave):
        llamadas.append(clave)
        return codigos.pop(0)
    return consultar, llamadas


def test_sin_archivo_consulta_y_anota(tmp_path):
    ruta = tmp_path / "correo_uso.json"
    consultar, llamadas = _consultar([brevo.ENVIADO])
    assert uso_mensual.revisar(ruta, lambda: "k", consultar, lambda: AHORA) == brevo.ENVIADO
    assert llamadas == ["k"]
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    assert datos["ultimo_intento"] == "2026-12-03T12:00:00" and datos["resultado"] == "enviado"
    assert "k" not in ruta.read_text(encoding="utf-8")      # nunca la clave


def test_respeta_los_30_dias(tmp_path):
    ruta = tmp_path / "correo_uso.json"
    consultar, llamadas = _consultar([brevo.ENVIADO, brevo.ENVIADO])
    uso_mensual.revisar(ruta, lambda: "k", consultar, lambda: AHORA)
    for dias in (1, 15, 29):
        assert uso_mensual.revisar(ruta, lambda: "k", consultar,
                                   lambda: AHORA + timedelta(days=dias)) is None
    assert len(llamadas) == 1
    assert uso_mensual.revisar(ruta, lambda: "k", consultar,
                               lambda: AHORA + timedelta(days=30)) == brevo.ENVIADO
    assert len(llamadas) == 2


def test_un_fallo_tambien_cuenta_como_intento(tmp_path):
    ruta = tmp_path / "correo_uso.json"
    consultar, llamadas = _consultar([brevo.SIN_RED])
    assert uso_mensual.revisar(ruta, lambda: "k", consultar, lambda: AHORA) == brevo.SIN_RED
    assert uso_mensual.revisar(ruta, lambda: "k", consultar,
                               lambda: AHORA + timedelta(days=1)) is None


def test_sin_clave_no_consulta_ni_anota(tmp_path):
    ruta = tmp_path / "correo_uso.json"
    consultar, llamadas = _consultar([brevo.ENVIADO])
    assert uso_mensual.revisar(ruta, lambda: None, consultar, lambda: AHORA) is None
    assert llamadas == [] and not ruta.exists()

    def falla():
        raise RuntimeError("keyring")
    assert uso_mensual.revisar(ruta, falla, consultar, lambda: AHORA) is None
    assert llamadas == []


def test_archivo_danado_o_fecha_futura_consulta(tmp_path):
    ruta = tmp_path / "correo_uso.json"
    ruta.write_text("{no json", encoding="utf-8")
    assert uso_mensual.toca(ruta, AHORA)
    ruta.write_text(json.dumps({"ultimo_intento": "2027-06-01T00:00:00"}), encoding="utf-8")
    assert uso_mensual.toca(ruta, AHORA)


def test_nunca_lanza(tmp_path):
    def explota(clave):
        raise RuntimeError("x")
    assert uso_mensual.revisar(tmp_path / "u.json", lambda: "k", explota, lambda: AHORA) is None
