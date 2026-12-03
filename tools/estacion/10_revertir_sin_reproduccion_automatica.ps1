<#
.SYNOPSIS
  Inverso del paso 10: restaura la reproduccion automatica como estaba antes.
#>
[CmdletBinding(SupportsShouldProcess)]
param()
. "$PSScriptRoot\_comun.ps1"
Assert-Administrador
$Paso = '10_sin_reproduccion_automatica'
Write-Log "== Inicio revertir $Paso (WhatIf=$WhatIfPreference) =="
Restore-RegValores -Paso $Paso
Write-Log "== Fin revertir $Paso =="
