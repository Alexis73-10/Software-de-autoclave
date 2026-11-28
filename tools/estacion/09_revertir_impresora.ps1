<#
.SYNOPSIS
  Inverso del paso 9: borra la tarea programada de la impresora y quita de la
  cola Impresora_Termica el permiso de Usuarios que dio el rol.
.DESCRIPTION
  Quita el ACE (A;;LCSWRC;;;BU) del PermissionSDDL de la cola. NO borra la cola
  ni el controlador: la impresora sigue funcionando si se desinstala y se
  reinstala. Sin tarea o sin cola o sin el ACE: "Sin cambio".
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [string]$NombreTarea = 'Especifika Autoclave - Impresora',
    [string]$NombreCola = 'Impresora_Termica'
)
. "$PSScriptRoot\_comun.ps1"
Assert-Administrador
$Paso = '09_impresora'
$Ace = '(A;;LCSWRC;;;BU)'
Write-Log "== Inicio revertir $Paso (WhatIf=$WhatIfPreference) =="

if (-not (Get-ScheduledTask -TaskName $NombreTarea -ErrorAction SilentlyContinue)) {
    Write-Log "Sin cambio: la tarea '$NombreTarea' no existe."
} elseif ($PSCmdlet.ShouldProcess($NombreTarea, 'Eliminar tarea programada')) {
    Unregister-ScheduledTask -TaskName $NombreTarea -Confirm:$false
    Write-Log "Tarea '$NombreTarea' eliminada."
}

$cola = Get-Printer -Name $NombreCola -Full -ErrorAction SilentlyContinue
if ($null -eq $cola) {
    Write-Log "Sin cambio: la cola '$NombreCola' no existe."
} elseif (([string]$cola.PermissionSDDL).IndexOf($Ace) -lt 0) {
    Write-Log "Sin cambio: la cola '$NombreCola' no tiene el permiso de Usuarios ($Ace)."
} elseif ($PSCmdlet.ShouldProcess($NombreCola, "Quitar $Ace del permiso de la cola")) {
    $nuevo = ([string]$cola.PermissionSDDL).Replace($Ace, '')
    Set-Printer -Name $NombreCola -PermissionSDDL $nuevo
    Write-Log "Permiso de Usuarios quitado de la cola '$NombreCola' (la cola y el controlador se conservan)."
}
Write-Log "== Fin revertir $Paso =="
