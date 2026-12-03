<#
.SYNOPSIS
  Paso 10: sin reproduccion automatica (AutoPlay/AutoRun) al conectar una USB.
.DESCRIPTION
  COR (3-dic, pedido de Cristian Cubides): al conectar una memoria USB en el PC
  del autoclave no debe abrirse el Explorador ni ningun otro programa sobre la
  pantalla del equipo (la USB se usa para respaldos, liberaciones,
  actualizaciones y el catalogo de carga, y la lee el propio programa).
  Directivas de equipo (HKLM, todas las cuentas):
  - NoDriveTypeAutoRun = 0xFF: reproduccion automatica desactivada en todo tipo
    de unidad ("Desactivar reproduccion automatica: todas las unidades").
  - NoAutorun = 1: no se ejecuta ningun autorun.inf.
  - NoAutoplayfornonVolume = 1: tampoco para dispositivos que no son volumen
    (telefonos, camaras).
  Respaldo de los valores anteriores como los demas pasos (Set-RegValor);
  idempotente; inverso: 10_revertir_sin_reproduccion_automatica.ps1.
  Sin casilla: se aplica en todos los modos del Setup (tambien Reparar y la
  actualizacion), como el 09.
#>
[CmdletBinding(SupportsShouldProcess)]
param()
. "$PSScriptRoot\_comun.ps1"
Assert-Administrador
$Paso = '10_sin_reproduccion_automatica'
Write-Log "== Inicio $Paso (WhatIf=$WhatIfPreference) =="

$pol = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Explorer'
Set-RegValor -Paso $Paso -Ruta $pol -Nombre 'NoDriveTypeAutoRun' -Valor 255
Set-RegValor -Paso $Paso -Ruta $pol -Nombre 'NoAutorun' -Valor 1
Set-RegValor -Paso $Paso -Ruta 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\Explorer' -Nombre 'NoAutoplayfornonVolume' -Valor 1

Write-Log 'Rige para las USB que se conecten desde ahora (un reinicio no hace falta; se confirma en el banco).'
Write-Log "== Fin $Paso =="
