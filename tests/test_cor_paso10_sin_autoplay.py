"""Paso 10 de la estación (COR, 3-dic): sin reproducción automática al conectar
una USB (no se abre el Explorador sobre la pantalla del equipo). Pruebas
estáticas del script, su inverso, el puente y el Setup."""
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1] / "tools"
ISS = (RAIZ / "instalador" / "autoclave.iss").read_text(encoding="utf-8-sig")
PUENTE = (RAIZ / "instalador" / "estacion_setup.ps1").read_text(encoding="ascii")
COMUN = (RAIZ / "estacion" / "_comun.ps1").read_text(encoding="utf-8-sig")
APLICAR = (RAIZ / "estacion" / "10_sin_reproduccion_automatica.ps1").read_text(encoding="ascii")
REVERTIR = (RAIZ / "estacion" / "10_revertir_sin_reproduccion_automatica.ps1").read_text(
    encoding="ascii")
POL = r"HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Explorer"


def test_valores_de_la_directiva():
    assert f"$pol = '{POL}'" in APLICAR
    assert "-Nombre 'NoDriveTypeAutoRun' -Valor 255" in APLICAR
    assert "-Nombre 'NoAutorun' -Valor 1" in APLICAR
    assert (r"-Ruta 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\Explorer' "
            r"-Nombre 'NoAutoplayfornonVolume' -Valor 1") in APLICAR
    assert "Assert-Administrador" in APLICAR and "Set-RegValor" in APLICAR


def test_valores_gestionados_y_reversion():
    for v in (f"{POL}|NoDriveTypeAutoRun", f"{POL}|NoAutorun",
              r"HKLM:\SOFTWARE\Policies\Microsoft\Windows\Explorer|NoAutoplayfornonVolume"):
        assert f"'{v}'" in COMUN
    assert "Restore-RegValores -Paso $Paso" in REVERTIR
    paso = "$Paso = '10_sin_reproduccion_automatica'"
    assert paso in APLICAR and paso in REVERTIR


def test_puente_conoce_el_10():
    assert ("'10' = @('10_sin_reproduccion_automatica.ps1', "
            "'10_revertir_sin_reproduccion_automatica.ps1')") in PUENTE


def test_iss_aplica_en_todo_modo_y_revierte_primero():
    assert r'Source: "..\estacion\10_sin_reproduccion_automatica.ps1"' in ISS
    assert r'Source: "..\estacion\10_revertir_sin_reproduccion_automatica.ps1"' in ISS
    assert "MarcarPaso('10')" in ISS and "EjecutarPaso('10', 'Aplicar', '')" in ISS
    # antes de la salida de Reparar/Mantenimiento: también en actualización y Reparar
    i = ISS.index("    AplicarSinAutoplay;")
    assert ISS.index("    AplicarImpresora;") < i < ISS.index("      RepararEstacion;", i)
    assert ISS.index("EjecutarReversion('10'") < ISS.index("EjecutarReversion('09'")
    assert re.search(r"^es\.Paso10=", ISS, re.M) and re.search(r"^en\.Paso10=", ISS, re.M)


def test_scripts_ascii_y_crlf():
    for nombre in ("10_sin_reproduccion_automatica.ps1",
                   "10_revertir_sin_reproduccion_automatica.ps1"):
        crudo = (RAIZ / "estacion" / nombre).read_bytes()
        crudo.decode("ascii")
        assert b"\r\n" in crudo and b"\n" not in crudo.replace(b"\r\n", b"")
