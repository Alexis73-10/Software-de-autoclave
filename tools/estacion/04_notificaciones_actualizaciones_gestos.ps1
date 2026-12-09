<#
.SYNOPSIS
  Paso 4: sin notificaciones, Windows Update sin reinicio automatico, sin gestos de borde.
.DESCRIPTION
  Planeacion seccion 5. Todo por registro (HKLM, aplica a todas las cuentas):
  - Notificaciones: sin toasts ni centro de notificaciones.
  - Windows Update: horas activas amplias (por defecto 6 a 23, maximo de 18 h que
    admite Windows), no reiniciar con usuarios conectados, descarga sin instalar
    automatica (AUOptions=2: avisa, no instala) y, en Pro o superior, diferir
    calidad 30 dias y caracteristicas 365 dias. En Home las directivas de
    WindowsUpdate pueden ignorarse: verificarlo en la checklist.
  - Gestos de borde de la pantalla tactil: deshabilitados (AllowEdgeSwipe=0).
  - Widgets (panel de noticias e intereses de Windows 11, el que sale al deslizar
    desde el borde izquierdo o desde el boton de la barra): deshabilitados con la
    directiva "Allow widgets" (Dsh\AllowNewsAndInterests=0). Cubre el panel
    aunque AllowEdgeSwipe no lo bloquee en alguna version de Windows 11.
    Los gestos de 3 y 4 dedos son por usuario: paso 07.
  Robustez (9-dic): todos estos valores son ajustes de comodidad de Windows,
  no de seguridad del autoclave. Uno que Windows no deje escribir (clave
  protegida, directiva de la organizacion, edicion) ya no detiene el paso: queda
  como WARN con el detalle en estacion.log y el paso sigue con los demas
  (Set-RegValorOpcional). Al final se resume cuantos quedaron sin aplicar.
  Idempotente; inverso: 04_revertir_notificaciones_actualizaciones_gestos.ps1.
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [ValidateRange(0,23)][int]$HoraActivaInicio = 6,
    [ValidateRange(0,23)][int]$HoraActivaFin = 23
)
. "$PSScriptRoot\_comun.ps1"
Assert-Administrador
$Paso = '04_notificaciones_actualizaciones_gestos'
Write-Log "== Inicio $Paso (horas activas $HoraActivaInicio-$HoraActivaFin, WhatIf=$WhatIfPreference) =="
$sinAplicar = 0

# Notificaciones
if (-not (Set-RegValorOpcional -Paso $Paso -Ruta 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\Explorer' -Nombre 'DisableNotificationCenter' -Valor 1)) { $sinAplicar++ }
if (-not (Set-RegValorOpcional -Paso $Paso -Ruta 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\CurrentVersion\PushNotifications' -Nombre 'NoToastApplicationNotification' -Valor 1)) { $sinAplicar++ }
if (-not (Set-RegValorOpcional -Paso $Paso -Ruta 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\CloudContent' -Nombre 'DisableWindowsConsumerFeatures' -Valor 1)) { $sinAplicar++ }
if (-not (Set-RegValorOpcional -Paso $Paso -Ruta 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\CloudContent' -Nombre 'DisableSoftLanding' -Valor 1)) { $sinAplicar++ }

# Windows Update
$wu = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate'
$au = "$wu\AU"
if (-not (Set-RegValorOpcional -Paso $Paso -Ruta $au -Nombre 'NoAutoRebootWithLoggedOnUsers' -Valor 1)) { $sinAplicar++ }
if (-not (Set-RegValorOpcional -Paso $Paso -Ruta $au -Nombre 'AUOptions' -Valor 2)) { $sinAplicar++ }
if (-not (Set-RegValorOpcional -Paso $Paso -Ruta $wu -Nombre 'SetActiveHours' -Valor 1)) { $sinAplicar++ }
if (-not (Set-RegValorOpcional -Paso $Paso -Ruta $wu -Nombre 'ActiveHoursStart' -Valor $HoraActivaInicio)) { $sinAplicar++ }
if (-not (Set-RegValorOpcional -Paso $Paso -Ruta $wu -Nombre 'ActiveHoursEnd' -Valor $HoraActivaFin)) { $sinAplicar++ }
if (-not (Set-RegValorOpcional -Paso $Paso -Ruta $wu -Nombre 'DeferQualityUpdates' -Valor 1)) { $sinAplicar++ }
if (-not (Set-RegValorOpcional -Paso $Paso -Ruta $wu -Nombre 'DeferQualityUpdatesPeriodInDays' -Valor 30)) { $sinAplicar++ }
if (-not (Set-RegValorOpcional -Paso $Paso -Ruta $wu -Nombre 'DeferFeatureUpdates' -Valor 1)) { $sinAplicar++ }
if (-not (Set-RegValorOpcional -Paso $Paso -Ruta $wu -Nombre 'DeferFeatureUpdatesPeriodInDays' -Valor 365)) { $sinAplicar++ }
if (-not (Set-RegValorOpcional -Paso $Paso -Ruta 'HKLM:\SOFTWARE\Microsoft\WindowsUpdate\UX\Settings' -Nombre 'ActiveHoursStart' -Valor $HoraActivaInicio)) { $sinAplicar++ }
if (-not (Set-RegValorOpcional -Paso $Paso -Ruta 'HKLM:\SOFTWARE\Microsoft\WindowsUpdate\UX\Settings' -Nombre 'ActiveHoursEnd' -Valor $HoraActivaFin)) { $sinAplicar++ }

# Gestos de borde
if (-not (Set-RegValorOpcional -Paso $Paso -Ruta 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\EdgeUI' -Nombre 'AllowEdgeSwipe' -Valor 0)) { $sinAplicar++ }

# Widgets (panel de noticias)
if (-not (Set-RegValorOpcional -Paso $Paso -Ruta 'HKLM:\SOFTWARE\Policies\Microsoft\Dsh' -Nombre 'AllowNewsAndInterests' -Valor 0)) { $sinAplicar++ }

if ($sinAplicar -gt 0) {
    Write-Log "$sinAplicar ajuste(s) de este paso quedaron sin aplicar (ver los WARN anteriores); el resto si quedo." 'WARN'
}
Write-Log 'Para que las directivas se apliquen ya: gpupdate /force o reiniciar.'
Write-Log "== Fin $Paso =="
