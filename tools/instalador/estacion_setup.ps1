<#
.SYNOPSIS
  Puente del Setup (autoclave.iss, E9 tanda 9 / D9-11) hacia los scripts de
  tools\estacion: aplica o revierte UN paso, sin interaccion, y devuelve 0 si
  termino bien y 1 si fallo (el detalle queda en <RutaDatos>\estacion\estacion.log,
  p. ej. D:\Especifika\Autoclave\datos\estacion\estacion.log; ver _comun.ps1).
.DESCRIPTION
  El Setup lo instala junto a los scripts, en {app}\estacion\
  (X:\Especifika\Autoclave\programa\estacion, INS-02 tanda 17: solo
  administradores pueden cambiarlos), porque el desinstalador necesita los
  inversos. Corre elevado (el Setup y el desinstalador piden administrador).
  El Setup escribe RutaDatos en HKLM\SOFTWARE\Especifika\Autoclave antes de
  llamarlo ([Registry] corre antes de ssPostInstall).
  - $ErrorActionPreference = 'Stop': un error no terminante de un paso (que
    por si solo dejaria la salida en 0) cuenta como falla.
  - Paso 01: la cuenta es la que instala (decision de Cristian Cubides, 23-oct); la
    contrasena llega por la variable de entorno AUTOCLAVE_CLAVE_AUTOLOGON del
    proceso, nunca por la linea de comandos; con -NoCrearCuenta no se crea
    ninguna cuenta.
  - Los inversos no se ejecutan con -EliminarCuenta (01 nunca crea cuenta
    desde el Setup).
  - Paso 07 (EST-09, tanda 18): con -Usuario/-Dominio (la cuenta que
    instala) escribe en el perfil de esa cuenta; sin ellos (Reparar sin
    paso 01) el script usa Winlogon DefaultUserName o la cuenta que ejecuta.
  - Paso 08 (T20-05, tanda 20): red del modulo E/S. Aplicar exige
    -Adaptador (la MAC del adaptador Ethernet dedicado; no es secreta, va en
    la linea de comandos y en el log); el inverso no la necesita (la toma de
    respaldo_08_red_modulos.json).
  - Paso 09 (impresora termica, 27-nov): sin parametros; el script nunca
    falla por el codigo del rol reparar-impresora (lo deja en
    resultado_09_impresora.txt para la pagina final del Setup).
  - Paso 06 con -SoloTarea (TAC-01, 9-dic): Reparar/actualizar renueva la
    tarea de tactiles sin abrir la herramienta de asociacion.
  - Paso 10 (COR, 3-dic): sin reproduccion automatica al conectar una USB;
    sin parametros.
  - Paso 11 (ASI, 9-dic): tarea de sistema de la actualizacion silenciosa;
    sin parametros.
#>
param(
    [Parameter(Mandatory)][ValidateSet('01', '02', '04', '05', '06', '07', '08', '09', '10', '11')][string]$Paso,
    [Parameter(Mandatory)][ValidateSet('Aplicar', 'Revertir')][string]$Accion,
    [string]$Usuario,
    [string]$Dominio,
    [string]$Adaptador,
    [switch]$SoloTarea
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\_comun.ps1"

$scripts = @{
    '01' = @('01_cuenta_autologon.ps1', '01_revertir_cuenta_autologon.ps1')
    '02' = @('02_arranque_silencioso.ps1', '02_revertir_arranque_silencioso.ps1')
    '04' = @('04_notificaciones_actualizaciones_gestos.ps1', '04_revertir_notificaciones_actualizaciones_gestos.ps1')
    '05' = @('05_plan_energia.ps1', '05_revertir_plan_energia.ps1')
    '06' = @('06_asociar_tactiles.ps1', '06_revertir_asociar_tactiles.ps1')
    '07' = @('07_escritorio_estacion.ps1', '07_revertir_escritorio_estacion.ps1')
    '08' = @('08_red_modulos.ps1', '08_revertir_red_modulos.ps1')
    '09' = @('09_impresora.ps1', '09_revertir_impresora.ps1')
    '10' = @('10_sin_reproduccion_automatica.ps1', '10_revertir_sin_reproduccion_automatica.ps1')
    '11' = @('11_actualizacion.ps1', '11_revertir_actualizacion.ps1')
}
$indice = if ($Accion -eq 'Aplicar') { 0 } else { 1 }
$ruta = Join-Path $PSScriptRoot $scripts[$Paso][$indice]

try {
    Assert-Administrador
    Write-Log "Setup: $Accion paso $Paso ($ruta)."
    if ($Paso -eq '01' -and $Accion -eq 'Aplicar') {
        if (-not $Usuario) { throw 'Paso 01 sin -Usuario.' }
        if (-not $Dominio) { $Dominio = $env:COMPUTERNAME }
        & $ruta -Usuario $Usuario -Dominio $Dominio -NoCrearCuenta -ContrasenaDesdeEntorno
    } elseif ($Paso -eq '07' -and $Accion -eq 'Aplicar' -and $Usuario) {
        # EST-09: perfil de la cuenta del inicio automatico (sin -Usuario, el
        # script la toma de Winlogon DefaultUserName o, si no, de quien ejecuta)
        if (-not $Dominio) { $Dominio = $env:COMPUTERNAME }
        & $ruta -Usuario $Usuario -Dominio $Dominio
    } elseif ($Paso -eq '08' -and $Accion -eq 'Aplicar') {
        # T20-05: adaptador Ethernet dedicado al modulo E/S, por su MAC
        if (-not $Adaptador) { throw 'Paso 08 sin -Adaptador.' }
        Write-Log "Setup: paso 08 con el adaptador $Adaptador."
        & $ruta -Adaptador $Adaptador
    } elseif ($Paso -eq '06' -and $Accion -eq 'Aplicar' -and $SoloTarea) {
        # TAC-01: sin interaccion, solo la tarea de tactiles
        & $ruta -SoloTarea
    } else {
        & $ruta
    }
    Write-Log "Setup: paso $Paso ($Accion) terminado."
    exit 0
} catch {
    # la contrasena nunca queda en el entorno, aunque el paso falle antes de leerla
    Remove-Item Env:AUTOCLAVE_CLAVE_AUTOLOGON -ErrorAction SilentlyContinue
    # 9-dic: el log lleva el tipo de excepcion, el HRESULT, el archivo y la
    # linea donde fallo y la pila, para diagnosticar sin reproducir en sitio.
    try {
        Write-Log "Setup: paso $Paso ($Accion) FALLO: $(Format-ErrorDetalle $_)" 'ERROR'
        if ($_.ScriptStackTrace) { Write-Log "Setup: pila del fallo del paso ${Paso}: $($_.ScriptStackTrace -replace '\r?\n', ' | ')" 'ERROR' }
    } catch { }
    exit 1
}
