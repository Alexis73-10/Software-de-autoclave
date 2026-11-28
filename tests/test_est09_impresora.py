"""Paso 09 de la estación (impresora térmica, 27-nov): pruebas estáticas."""
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1] / "tools"
ISS = (RAIZ / "instalador" / "autoclave.iss").read_text(encoding="utf-8-sig")
PUENTE = (RAIZ / "instalador" / "estacion_setup.ps1").read_text(encoding="ascii")
APLICAR = (RAIZ / "estacion" / "09_impresora.ps1").read_text(encoding="ascii")
REVERTIR = (RAIZ / "estacion" / "09_revertir_impresora.ps1").read_text(encoding="ascii")


def test_puente_conoce_el_09():
    assert "'09' = @('09_impresora.ps1', '09_revertir_impresora.ps1')" in PUENTE


def test_tarea_system_inicio_y_sesion():
    assert "-AtStartup" in APLICAR and "-AtLogOn" in APLICAR
    assert "-UserId 'SYSTEM'" in APLICAR and "-RunLevel Highest" in APLICAR
    assert "--rol reparar-impresora" in APLICAR
    assert "New-TimeSpan -Minutes 2" in APLICAR


def test_revertir_no_borra_la_cola():
    assert "(A;;LCSWRC;;;BU)" in REVERTIR
    assert "Remove-Printer" not in REVERTIR


def test_iss_aplica_siempre_y_revierte_antes_del_08():
    assert r'Source: "..\estacion\09_impresora.ps1"' in ISS
    assert r'Source: "..\estacion\09_revertir_impresora.ps1"' in ISS
    assert "EjecutarPaso('09', 'Aplicar', '')" in ISS and "MarcarPaso('09')" in ISS
    assert ISS.index("EjecutarReversion('09'") < ISS.index("EjecutarReversion('08'")
    assert ISS.index("    AplicarImpresora;") > ISS.index("    ProbarModulo;")
    for cod in "02345":
        assert f"es.ImpresoraRes_{cod}=" in ISS and f"en.ImpresoraRes_{cod}=" in ISS
    assert re.search(r"^es\.Paso09=", ISS, re.M) and re.search(r"^en\.Paso09=", ISS, re.M)
