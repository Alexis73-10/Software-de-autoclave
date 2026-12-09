<#
.SYNOPSIS
  Paso 11 (ASI, 9-dic): tarea de sistema que aplica la actualizacion
  silenciosa al iniciar Windows.
.DESCRIPTION
  Registra la tarea "Especifika Autoclave - Actualizar" (SYSTEM, nivel mas
  alto, AL INICIO de Windows, sin ventana, tope 30 min) que ejecuta
  {app}\estacion\aplicar_actualizacion.ps1. Ese script no hace nada si no hay
  una actualizacion preparada por el software (pedido aplicar.json) ni una
  version nueva a la espera de confirmar su arranque.
  El script queda en {app}\estacion (solo Administradores y SYSTEM lo
  cambian; INS-02), nunca en la carpeta de datos, que Usuarios puede
  modificar. Idempotente: reemplaza la tarea si ya existe. Inverso:
  11_revertir_actualizacion.ps1. Sin casilla, en todos los modos del Setup.
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [string]$Script = (Join-Path $PSScriptRoot 'aplicar_actualizacion.ps1'),
    [string]$NombreTarea = 'Especifika Autoclave - Actualizar'
)
. "$PSScriptRoot\_comun.ps1"
Assert-Administrador
$Paso = '11_actualizacion'
Write-Log "== Inicio $Paso (script=$Script, WhatIf=$WhatIfPreference) =="
if (-not (Test-Path -LiteralPath $Script)) {
    Write-Log "No existe ${Script}: no se registra la tarea." 'ERROR'
    exit 1
}
# Un Setup (instalacion manual) reemplaza el programa: una actualizacion
# silenciosa a la espera de confirmar ya no debe revertirse sobre el.
$estado = Join-Path $script:DirEstacion 'asi_estado.json'
if ((Test-Path -LiteralPath $estado) -and $PSCmdlet.ShouldProcess($estado, 'Cerrar el estado de la actualizacion silenciosa')) {
    Move-Item -LiteralPath $estado -Destination ($estado + '.setup') -Force
    Write-Log 'Estado de la actualizacion silenciosa cerrado: el Setup reemplazo el programa.'
}
# SAF-B05: la marca de verificacion de <programa>\.asi tampoco aplica ya
$marcaVerif = Join-Path (Split-Path -Parent $PSScriptRoot) '.asi\verificando.json'
if ((Test-Path -LiteralPath $marcaVerif) -and $PSCmdlet.ShouldProcess($marcaVerif, 'Borrar la marca de verificacion')) {
    Remove-Item -LiteralPath $marcaVerif -Force
    Write-Log 'Marca de verificacion de la actualizacion silenciosa borrada.'
}
$powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
try {
    $accion = New-ScheduledTaskAction -Execute $powershell `
        -Argument ('-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}"' -f $Script) `
        -WorkingDirectory $PSScriptRoot
    $disparo = New-ScheduledTaskTrigger -AtStartup
    $ajustes = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 30) `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew `
        -StartWhenAvailable -Hidden
    $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    if ($PSCmdlet.ShouldProcess($NombreTarea, 'Registrar tarea programada (inicio de Windows)')) {
        Register-ScheduledTask -TaskName $NombreTarea -Action $accion -Trigger $disparo -Settings $ajustes `
            -Principal $principal -Force `
            -Description 'Aplica la actualizacion silenciosa de Autoclave preparada desde el software.' | Out-Null
        Write-Log "Tarea '$NombreTarea' registrada (SYSTEM, inicio de Windows, tope 30 min)."
    }
} catch {
    Write-Log "No se pudo registrar la tarea '$NombreTarea': $($_.Exception.Message)" 'ERROR'
    exit 1
}
Write-Log "== Fin $Paso =="
exit 0
