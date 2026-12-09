<#
.SYNOPSIS
  TAC-01 (9-dic): reaplica en cada inicio de sesion la asociacion tactil ->
  monitor que se toco en el paso 06.
.DESCRIPTION
  Lo ejecuta la tarea "Especifika Autoclave - Fijar tactiles" (SYSTEM, al
  iniciar sesion + 15 s, una sola instancia, tope 20 min), que instala
  06_asociar_tactiles.ps1. Diagnostico en el PC del autoclave (8-dic): con
  dos pantallas tactiles iguales, Windows reescribe la clave Digimon con una
  asignacion cruzada en los primeros segundos del arranque y usa la que cargo
  en memoria; corregir solo el registro no basta: hay que reiniciar los
  tactiles cuando Windows ya dejo de escribir la clave.

  Recorrido:
  0. Rescate: habilita los tactiles de la asociacion que hayan quedado
     deshabilitados (codigo 22) por una ejecucion anterior cortada.
  1. Mutex global: una sola ejecucion a la vez.
  2. Lee <datos>\estacion\asociacion_tactiles.json (la escriben el paso 06 y
     "Autoclave.exe --rol asociar-tactiles" al terminar una asociacion
     completa). Sin archivo o invalido: lo anota y termina sin tocar nada.
  3. Espera hasta 60 s a que esten presentes los tactiles de la asociacion.
  4. Espera de calma: lee Digimon cada 2 s y sigue cuando lleva 20 s sin
     cambios (tope 3 min).
  5. Hasta 3 ciclos: si Digimon difiere de la asociacion, escribe solo los
     valores de la asociacion (nunca borra ni toca otros), reinicia los
     tactiles (Disable/Enable; el Enable va en finally) y vigila 60 s; si
     Windows lo revierte, repite el ciclo completo.
  6. Anota "fin: correcto" o "fin: SIGUE CRUZADO".
  Log propio: <datos>\estacion\fijar_tactiles.log (se rota a .1 al pasar
  1 MB). Nunca falla con codigo distinto de 0: es una ayuda, no un paso.
#>
[CmdletBinding()]
param(
    [int]$SegundosCalma = 20,
    [int]$TopeCalmaS = 180,
    [int]$Ciclos = 3,
    [int]$VigilanciaS = 60,
    [int]$EsperaTactilesS = 60,
    [int]$PeriodoS = 2
)
. "$PSScriptRoot\_comun.ps1"
. "$PSScriptRoot\_fijar_tactiles_puras.ps1"
$RutaDigimon = 'SOFTWARE\Microsoft\Wisp\Pen\Digimon'
$NombreMutex = 'Global\EspecifikaAutoclaveFijarTactiles'

# log propio (no llena estacion.log en cada inicio de sesion)
$script:ArchivoLog = Join-Path $script:DirEstacion 'fijar_tactiles.log'
try {
    if ((Test-Path -LiteralPath $script:ArchivoLog) -and ((Get-Item -LiteralPath $script:ArchivoLog).Length -gt 1MB)) {
        Move-Item -LiteralPath $script:ArchivoLog -Destination ($script:ArchivoLog + '.1') -Force
    }
} catch { }

function Get-Digimon {
    <# Valores REG_SZ de HKLM\...\Digimon (vista de 64 bits): nombre -> dato. #>
    $tabla = @{}
    $base = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', 'Registry64')
    try {
        $clave = $base.OpenSubKey($RutaDigimon, $false)
        if ($null -ne $clave) {
            try {
                foreach ($n in $clave.GetValueNames()) { $tabla[$n] = [string]$clave.GetValue($n, '') }
            } finally { $clave.Close() }
        }
    } finally { $base.Close() }
    return $tabla
}

function Set-Asociacion($Esperada, $Nombres) {
    <# Escribe solo los valores indicados de la asociacion (REG_SZ). #>
    $base = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', 'Registry64')
    try {
        $clave = $base.CreateSubKey($RutaDigimon)
        try {
            foreach ($n in $Nombres) {
                $clave.SetValue($n, $Esperada[$n], [Microsoft.Win32.RegistryValueKind]::String)
                Write-Log "Escrito: $n = $($Esperada[$n])."
            }
        } finally { $clave.Close() }
    } finally { $base.Close() }
}

function Get-Tactil([string]$Instancia) {
    try { return (Get-PnpDevice -InstanceId $Instancia -ErrorAction Stop) } catch { return $null }
}

function Restart-Tactiles($Instancias) {
    <# Disable/Enable de cada tactil presente. El Enable va en finally: un
       error del Disable nunca deja el tactil deshabilitado. #>
    foreach ($i in $Instancias) {
        $d = Get-Tactil $i
        if ($null -eq $d -or "$($d.Status)" -eq 'Unknown') { Write-Log "Tactil ausente, no se reinicia: $i." 'WARN'; continue }
        try {
            Disable-PnpDevice -InstanceId $i -Confirm:$false -ErrorAction Stop
        } catch {
            Write-Log "Disable fallo en ${i}: $($_.Exception.Message)" 'WARN'
        } finally {
            try { Enable-PnpDevice -InstanceId $i -Confirm:$false -ErrorAction Stop }
            catch { Write-Log "Enable fallo en ${i}: $($_.Exception.Message)" 'ERROR' }
        }
    }
    Write-Log 'Tactiles reiniciados.'
}

function Wait-Vigilancia($Esperada) {
    <# Vigila $VigilanciaS s. Devuelve $true si Digimon sigue igual a la asociacion. #>
    $fin = [DateTime]::UtcNow.AddSeconds($VigilanciaS)
    while ([DateTime]::UtcNow -lt $fin) {
        Start-Sleep -Seconds $PeriodoS
        $dif = Get-DiferenciasAsociacion $Esperada (Get-Digimon)
        if ($dif.Count -gt 0) {
            Write-Log "Windows revirtio la asociacion: $($dif -join ', ')." 'WARN'
            return $false
        }
    }
    return $true
}

$mutex = $null
$tengoMutex = $false
try {
    Write-Log '== Inicio fijar_tactiles (TAC-01) =='
    $rutaAsoc = Join-Path $script:DirEstacion 'asociacion_tactiles.json'
    if (-not (Test-Path -LiteralPath $rutaAsoc)) {
        Write-Log "Sin $rutaAsoc (no se hizo la asociacion del paso 06): no se toca nada." 'WARN'
        return
    }
    $esperada = ConvertFrom-AsociacionJson (Get-Content -LiteralPath $rutaAsoc -Raw -Encoding UTF8)
    $instancias = @($esperada.Keys | ForEach-Object { ConvertTo-InstanciaPnp $_ } | Where-Object { $_ })
    Write-Log "Asociacion guardada: $($esperada.Count) tactiles."

    # 0. rescate de tactiles deshabilitados por una ejecucion anterior cortada
    foreach ($i in $instancias) {
        if (Test-TactilDeshabilitado (Get-Tactil $i)) {
            try { Enable-PnpDevice -InstanceId $i -Confirm:$false -ErrorAction Stop; Write-Log "Rescate: tactil deshabilitado habilitado: $i." 'WARN' }
            catch { Write-Log "Rescate: no se pudo habilitar ${i}: $($_.Exception.Message)" 'ERROR' }
        }
    }

    # 1. una sola ejecucion a la vez
    $mutex = New-Object System.Threading.Mutex($false, $NombreMutex)
    try { $tengoMutex = $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $tengoMutex = $true }
    if (-not $tengoMutex) { Write-Log 'Otra ejecucion esta en curso: termina.'; return }

    # 3. tactiles presentes
    $finEspera = [DateTime]::UtcNow.AddSeconds($EsperaTactilesS)
    do {
        $presentes = @($instancias | Where-Object { $d = Get-Tactil $_; $null -ne $d -and "$($d.Status)" -eq 'OK' })
        if ($presentes.Count -eq $instancias.Count) { break }
        Start-Sleep -Seconds $PeriodoS
    } while ([DateTime]::UtcNow -lt $finEspera)
    Write-Log "Tactiles presentes: $($presentes.Count) de $($instancias.Count)."

    # 4. espera de calma
    $previo = Get-Digimon
    $estableDesde = [DateTime]::UtcNow
    $topeCalma = [DateTime]::UtcNow.AddSeconds($TopeCalmaS)
    while ([DateTime]::UtcNow -lt $topeCalma -and ([DateTime]::UtcNow - $estableDesde).TotalSeconds -lt $SegundosCalma) {
        Start-Sleep -Seconds $PeriodoS
        $actual = Get-Digimon
        if (-not (Test-MismoDigimon $previo $actual)) {
            Write-Log 'Windows cambio Digimon durante la espera de calma.'
            $estableDesde = [DateTime]::UtcNow
            $previo = $actual
        }
    }
    Write-Log ('Calma: {0:N0} s sin cambios.' -f ([DateTime]::UtcNow - $estableDesde).TotalSeconds)

    # 5. ciclos escribir + reiniciar + vigilar
    $correcto = $false
    for ($c = 1; $c -le $Ciclos; $c++) {
        $dif = Get-DiferenciasAsociacion $esperada (Get-Digimon)
        if ($dif.Count -gt 0) {
            Write-Log "Ciclo ${c}: Digimon difiere de la asociacion ($($dif.Count) valores)." 'WARN'
            Set-Asociacion $esperada $dif
            Restart-Tactiles $instancias
            Start-Sleep -Seconds 10
        } else {
            Write-Log "Ciclo ${c}: Digimon coincide con la asociacion."
        }
        if (Wait-Vigilancia $esperada) { $correcto = $true; break }
    }
    if ($correcto) { Write-Log "== fin: correcto (ciclos: $c) ==" }
    else { Write-Log "== fin: SIGUE CRUZADO tras $Ciclos ciclos: repita la asociacion (Autoclave.exe --rol asociar-tactiles) ==" 'ERROR' }
} catch {
    try { Write-Log "fijar_tactiles: error: $($_.Exception.Message)" 'ERROR' } catch { }
} finally {
    if ($tengoMutex) { try { $mutex.ReleaseMutex() } catch { } }
    if ($null -ne $mutex) { $mutex.Dispose() }
}
exit 0
