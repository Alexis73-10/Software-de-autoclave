<#
.SYNOPSIS
  Inverso del paso 11: borra la tarea de sistema de la actualizacion
  silenciosa. No toca el programa, su carpeta .asi ni los respaldos.
#>
[CmdletBinding(SupportsShouldProcess)]
param([string]$NombreTarea = 'Especifika Autoclave - Actualizar')
. "$PSScriptRoot\_comun.ps1"
Assert-Administrador
$Paso = '11_actualizacion'
Write-Log "== Inicio revertir $Paso (WhatIf=$WhatIfPreference) =="
if (-not (Get-ScheduledTask -TaskName $NombreTarea -ErrorAction SilentlyContinue)) {
    Write-Log "Sin cambio: la tarea '$NombreTarea' no existe."
} elseif ($PSCmdlet.ShouldProcess($NombreTarea, 'Eliminar tarea programada')) {
    Unregister-ScheduledTask -TaskName $NombreTarea -Confirm:$false
    Write-Log "Tarea '$NombreTarea' eliminada."
}
Write-Log "== Fin revertir $Paso =="
exit 0
