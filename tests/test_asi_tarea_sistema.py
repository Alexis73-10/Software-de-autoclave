"""ASI (9-dic): paso 11 de la estación y script de la tarea de sistema que
aplica la actualización silenciosa. Pruebas estáticas (el script real se
prueba en la estación: banco ASI)."""
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1] / "tools"
ISS = (RAIZ / "instalador" / "autoclave.iss").read_text(encoding="utf-8-sig")
PUENTE = (RAIZ / "instalador" / "estacion_setup.ps1").read_text(encoding="ascii")
PASO = (RAIZ / "estacion" / "11_actualizacion.ps1").read_text(encoding="ascii")
REVERTIR = (RAIZ / "estacion" / "11_revertir_actualizacion.ps1").read_text(encoding="ascii")
APLICAR = (RAIZ / "estacion" / "aplicar_actualizacion.ps1").read_text(encoding="ascii")


def test_tarea_de_system_al_inicio_con_el_script_de_programa():
    assert "-UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest" in PASO
    assert "New-ScheduledTaskTrigger -AtStartup" in PASO
    assert "Join-Path $PSScriptRoot 'aplicar_actualizacion.ps1'" in PASO
    assert "'Especifika Autoclave - Actualizar'" in PASO and "'Especifika Autoclave - Actualizar'" in REVERTIR
    # un Setup cierra el estado: nunca revierte sobre una instalación manual
    assert "asi_estado.json" in PASO and ".setup" in PASO


def test_puente_y_setup_conocen_el_11():
    assert "'11' = @('11_actualizacion.ps1', '11_revertir_actualizacion.ps1')" in PUENTE
    for nombre in ("11_actualizacion.ps1", "11_revertir_actualizacion.ps1",
                   "aplicar_actualizacion.ps1"):
        assert rf'Source: "..\estacion\{nombre}"; DestDir: "{{app}}\estacion"' in ISS
    assert "MarcarPaso('11')" in ISS and "EjecutarPaso('11', 'Aplicar', '')" in ISS
    i = ISS.index("    AplicarActualizacionSilenciosa;")
    assert ISS.index("    AplicarSinAutoplay;") < i < ISS.index("      RepararEstacion;", i)
    assert ISS.index("EjecutarReversion('11'") < ISS.index("EjecutarReversion('10'")
    assert re.search(r"^es\.Paso11=", ISS, re.M) and re.search(r"^en\.Paso11=", ISS, re.M)
    assert 'Type: filesandordirs; Name: "{app}\\.asi"' in ISS


def test_solo_cambia_el_exe_y_internal():
    assert "$Elementos = @('Autoclave.exe', '_internal')" in APLICAR
    for prohibido in ("Set-NetIPAddress", "tzutil", "New-NetIPAddress", "Set-ItemProperty"):
        assert prohibido not in APLICAR


def test_segunda_verificacion_con_el_programa_vigente_sobre_la_copia_protegida():
    assert "'--rol', 'verificar-actualizacion'" in APLICAR
    assert "$script:Asi = Join-Path $script:Programa '.asi'" in APLICAR
    assert "/XJ" in APLICAR      # robocopy no sigue uniones
    # la verificación va antes del respaldo y del cambio
    assert APLICAR.index("verificar-actualizacion") < APLICAR.index("asi_respaldo_bd'\n") \
        or APLICAR.index("verificar-actualizacion") < APLICAR.index("# 3. respaldo de la base")
    assert APLICAR.index("# 3. respaldo de la base") < APLICAR.index("# 4. cambio")


def test_vuelta_atras_por_tiempo_y_por_segundo_arranque_restaura_la_base():
    assert "[int]$EsperaArranqueS = 600" in APLICAR
    assert "'arranque_ok.json'" in APLICAR
    assert "Invoke-VueltaAtras $estado 'segundo_arranque'" in APLICAR
    assert "Invoke-VueltaAtras $Estado 'sin_arranque'" in APLICAR
    vuelta = APLICAR[APLICAR.index("function Invoke-VueltaAtras"):]
    vuelta = vuelta[:vuelta.index("\nfunction ")]
    assert "Restore-Bd" in vuelta and "Set-DisplayVersion" in vuelta and "Start-Arranque" in vuelta
    # corte de energía a mitad
    assert "@('aplicando', 'revirtiendo')" in APLICAR


def test_carpeta_de_datos_sin_reanalisis_ni_enlaces():
    assert "function Assert-RutaDatosSegura" in APLICAR
    escribir = APLICAR[APLICAR.index("function Write-ArchivoDatos"):]
    escribir = escribir[:escribir.index("\nfunction ")]
    assert "[IO.FileMode]::CreateNew" in escribir and "Remove-Item" in escribir
    assert "[IO.File]::Copy($origen, $destino, $false)" in APLICAR
    # nunca borra árboles de la carpeta de datos (rmdir solo bajo .asi o estacion)
    for m in re.finditer(r"rmdir /s /q \"`\"\$(\w+)`\"\"", APLICAR):
        assert m.group(1) in ("Ruta", "respaldo")
    assert "StartsWith($script:Asi" in APLICAR


def test_pedido_vencido_se_rechaza():
    assert "'pedido_vencido'" in APLICAR and "[int]$TopePedidoS = 900" in APLICAR


def test_scripts_ascii():
    for nombre in ("11_actualizacion.ps1", "11_revertir_actualizacion.ps1",
                   "aplicar_actualizacion.ps1"):
        (RAIZ / "estacion" / nombre).read_bytes().decode("ascii")


def test_ps1_sin_variable_seguida_de_dos_puntos_en_cadenas():
    """"$Script: ..." en una cadena se lee como variable con ambito y el script
    entero no carga (paso 11, 9-dic). Debe escribirse ${Script}:."""
    import re
    from pathlib import Path
    raiz = Path(__file__).resolve().parents[1] / "tools"
    malas = []
    for ps1 in raiz.rglob("*.ps1"):
        for n, linea in enumerate(ps1.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for cadena in re.findall(r'"([^"]*)"', linea):
                # $env:X o $script:X siguen con un nombre; "$Script: " no
                if re.search(r"(?<![`{])\$[A-Za-z_]\w*:(?![\w:{])", cadena):
                    malas.append(f"{ps1.relative_to(raiz)}:{n}")
    assert not malas, malas


def test_saf_b05_marca_de_verificacion_en_programa():
    """Cierre de la beta (SAF-B05, revisión SAF-03/SAF-04)."""
    assert "Join-Path $script:Asi 'verificando.json'" in APLICAR
    aplicar = APLICAR[APLICAR.index("function Invoke-Aplicar"):]
    # la marca va antes de pasar a verificando; sin ella, vuelta atrás
    assert aplicar.index("Set-MarcaVerificacion") < aplicar.index("$estado['fase'] = 'verificando'")
    assert "Invoke-VueltaAtras $estado 'sin_marca_verificacion'" in aplicar
    vuelta = APLICAR[APLICAR.index("function Invoke-VueltaAtras"):]
    vuelta = vuelta[:vuelta.index("\nfunction ")]
    # última lectura de la marca de arranque antes de detener Autoclave
    assert vuelta.index("Test-ArranqueOk") < vuelta.index("Stop-Autoclave")
    assert "Remove-MarcaVerificacion" in vuelta
    assert APLICAR.count("Remove-MarcaVerificacion") >= 4
    assert "'.asi\\verificando.json'" in PASO
