# _fijar_tactiles_puras.ps1 - Funciones PURAS de la tarea que reaplica la
# asociacion tactil -> monitor en cada inicio de sesion (TAC-01, 9-dic).
# Las cargan fijar_tactiles.ps1 y 06_asociar_tactiles.ps1 con dot-sourcing.
# No tocan el registro, los dispositivos ni archivos: solo transforman y
# comparan datos (las pruebas las llaman con datos ficticios).
#
# Formato (ver src/autoclave/estacion/digimon.py):
#   nombre del valor de Digimon: "<n>-" + ruta de interfaz HID
#     20-\\?\HID#VID_27C0&PID_0859&MI_00&Col01#8&2eb0752&0&0000#{4d1e55b2-f16f-11cf-88cb-001111000030}
#   dato: ruta de interfaz del monitor
#     \\?\DISPLAY#RTK1920#5&2462d1b3&0&UID261#{e6f07b5f-ee97-4a90-b076-33f57bf4eaa7}
#   asociacion_tactiles.json: {"formato": 1, "origen", "fecha", "asociaciones": {nombre: dato}}

Set-StrictMode -Version 2.0

$script:ReNombreTactil = '^(\d+-)\\\\\?\\(HID)#([^\\/#\s]+)#([^\\/#\s]+)#\{4d1e55b2-f16f-11cf-88cb-001111000030\}$'
$script:ReMonitorTactil = '^\\\\\?\\DISPLAY#[^\\/#\s]+#[^\\/#\s]+#\{e6f07b5f-ee97-4a90-b076-33f57bf4eaa7\}$'

function Test-NombreTactil([string]$Nombre) { return ($Nombre -match $script:ReNombreTactil) }
function Test-MonitorTactil([string]$Dato) { return ($Dato -match $script:ReMonitorTactil) }

function ConvertTo-InstanciaPnp([string]$Nombre) {
    <# Nombre de un valor de Digimon -> InstanceId de PnP del tactil
       (HID\VID_...&COL01\8&2EB0752&0&0000), o $null si no es un nombre valido.
       Windows compara los InstanceId sin distinguir mayusculas. #>
    $m = [regex]::Match($Nombre, $script:ReNombreTactil)
    if (-not $m.Success) { return $null }
    return ('{0}\{1}\{2}' -f $m.Groups[2].Value, $m.Groups[3].Value, $m.Groups[4].Value).ToUpperInvariant()
}

function Select-AsociacionValida($Tabla) {
    <# Solo los pares bien formados (nombre de tactil -> ruta de monitor). La
       hashtable de salida no distingue mayusculas en las claves. #>
    $salida = @{}
    if ($null -eq $Tabla) { return $salida }
    foreach ($nombre in @($Tabla.Keys)) {
        $dato = $Tabla[$nombre]
        if ((Test-NombreTactil ([string]$nombre)) -and ($dato -is [string]) -and (Test-MonitorTactil $dato)) {
            $salida[[string]$nombre] = $dato
        }
    }
    return $salida
}

function Get-DiferenciasAsociacion($Esperada, $Actual) {
    <# Nombres de la asociacion esperada cuyo dato en Digimon falta o es otro
       (sin distinguir mayusculas). Las entradas de Digimon que no estan en la
       esperada no cuentan (no se tocan). #>
    $dif = @()
    foreach ($nombre in @($Esperada.Keys)) {
        # ojo: en PowerShell $dato y $Dato son la misma variable; no reutilizar
        # el nombre de un parametro para una variable local
        $leido = $null
        if ($Actual.ContainsKey($nombre)) { $leido = $Actual[$nombre] }
        if (-not ("$leido" -ieq "$($Esperada[$nombre])")) { $dif += [string]$nombre }
    }
    return , $dif
}

function Test-MismoDigimon($A, $B) {
    <# True si las dos lecturas de Digimon tienen los mismos nombres y datos
       (sin distinguir mayusculas). Sirve para esperar a que Windows deje de
       reescribir la clave despues del arranque. #>
    if ($A.Count -ne $B.Count) { return $false }
    foreach ($nombre in @($A.Keys)) {
        if (-not $B.ContainsKey($nombre)) { return $false }
        if (-not ("$($A[$nombre])" -ieq "$($B[$nombre])")) { return $false }
    }
    return $true
}

function ConvertFrom-AsociacionJson([string]$Texto) {
    <# asociacion_tactiles.json -> hashtable nombre -> monitor (solo pares
       validos). Lanza si el formato no es 1 o si no queda ningun par. #>
    $obj = $Texto | ConvertFrom-Json
    if ($null -eq $obj -or -not ($obj.PSObject.Properties.Name -contains 'formato') -or [int]$obj.formato -ne 1) {
        throw 'asociacion_tactiles.json sin formato 1'
    }
    $tabla = @{}
    if ($null -ne $obj.asociaciones) {
        foreach ($p in $obj.asociaciones.PSObject.Properties) { $tabla[$p.Name] = $p.Value }
    }
    $validas = Select-AsociacionValida $tabla
    if ($validas.Count -eq 0) { throw 'asociacion_tactiles.json sin asociaciones validas' }
    return $validas
}

function ConvertTo-AsociacionJson($Asociacion, [string]$Origen, [string]$Fecha) {
    <# Contenido de asociacion_tactiles.json (mismo formato que digimon.py). #>
    $pares = [ordered]@{}
    foreach ($nombre in @($Asociacion.Keys | Sort-Object)) { $pares[$nombre] = $Asociacion[$nombre] }
    return ([ordered]@{ formato = 1; origen = $Origen; fecha = $Fecha; asociaciones = $pares } |
        ConvertTo-Json -Depth 4)
}

function Test-TactilDeshabilitado($Dispositivo) {
    <# True si el dispositivo PnP esta deshabilitado (codigo de problema 22,
       CM_PROB_DISABLED). Un dispositivo ausente ($null) no cuenta. #>
    if ($null -eq $Dispositivo) { return $false }
    foreach ($prop in 'ConfigManagerErrorCode', 'Problem') {
        if ($Dispositivo.PSObject.Properties.Name -contains $prop) {
            $v = "$($Dispositivo.$prop)"
            if ($v -eq '22' -or $v -match 'DISABLED') { return $true }
        }
    }
    return $false
}
