<#
.SYNOPSIS
  Paso 6: asociar cada pantalla tactil con su monitor (D11-5, tanda 11).
.DESCRIPTION
  Con dos paneles identicos Windows no puede deducir que tactil corresponde a
  que monitor: hace falta un toque en cada pantalla, una sola vez. Este paso
  abre la herramienta de Windows (%windir%\System32\MultiDigitizer.exe,
  "Configuracion de Tablet PC > Configurar > Entrada tactil"), que pide tocar
  la pantalla que muestra el mensaje y pasar a la siguiente (Enter salta una
  pantalla, Esc cancela).

  Windows guarda la asociacion por puerto USB en
  HKLM\SOFTWARE\Microsoft\Wisp\Pen\Digimon (un valor por tactil). Cambiar el
  cable de un tactil a otro puerto la deshace: marcar los puertos (LEEME.md).

  - Solo con 2 o mas monitores (con uno no hay nada que asociar: lo anota y
    sale sin abrir nada).
  - La primera vez guarda los valores que habia en Digimon (respaldo
    respaldo_06_asociar_tactiles.json), para que el inverso borre solo lo que
    creo o cambio este paso. Volver a correrlo no pisa ese respaldo.
  - Espera a la herramienta como maximo -MinutosEspera minutos (por defecto
    10); si no se cerro, la cierra y sigue (nunca deja el Setup colgado).
  - Al terminar escribe en estacion.log cuantas asociaciones quedaron. Menos
    de 2 NO es una falla del paso (sale con 0): el Setup lo cuenta en el
    registro y avisa "Repita la asociacion de pantallas tactiles".
  EST-06 (tanda 17): si Windows no trae MultiDigitizer.exe (ni en System32
  ni en Sysnative), se usa la herramienta propia del programa:
      "<carpeta del exe>\Autoclave.exe" --rol asociar-tactiles
  Criterio para hallar el exe: este script se instala en {app}\estacion, asi
  que Autoclave.exe esta en la carpeta padre de $PSScriptRoot ({app}). La
  herramienta muestra "Toque esta pantalla / Touch this screen" en cada
  monitor, identifica el tactil por Raw Input y escribe en Digimon con el
  mismo formato; recibe la ruta del respaldo de este paso (ya creado aqui
  antes de abrirla, no lo pisa) y escribe en el mismo estacion.log. Codigos
  de salida: 0 todas asociadas, 2 sin administrador, 3 incompleta o
  cancelada, 4 error, 5 sin monitores.
  Si tampoco hay herramienta propia, o falla, se anota en el log y el paso
  termina igual con 0 (EST-06.4: el 06 no interrumpe los demas pasos; el
  Setup cuenta las asociaciones y avisa TactilesRepetir).
  Inverso: 06_revertir_asociar_tactiles.ps1 (igual para las dos herramientas).
  TAC-01 (9-dic): con dos pantallas tactiles iguales Windows cruza la
  asociacion al arrancar. Al terminar, si quedaron 2 o mas asociaciones de
  tactiles presentes, se guardan en <datos>\estacion\asociacion_tactiles.json
  y se instala la tarea "Especifika Autoclave - Fijar tactiles" (SYSTEM, al
  iniciar sesion + 15 s, una sola instancia, tope 20 min), que ejecuta
  {app}\estacion\fijar_tactiles.ps1 y la reaplica en cada inicio de sesion.
  Quita la tarea manual anterior "Autoclave - Fijar tactil" si existe.
  -SoloTarea (Reparar/actualizar, sin interaccion): no abre ninguna
  herramienta ni guarda asociacion; solo instala o renueva la tarea si ya hay
  asociacion guardada.
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [int]$MinutosEspera = 10,
    [switch]$SoloTarea
)
. "$PSScriptRoot\_comun.ps1"
. "$PSScriptRoot\_fijar_tactiles_puras.ps1"
Assert-Administrador
$Paso = '06_asociar_tactiles'
$RutaDigimon = 'SOFTWARE\Microsoft\Wisp\Pen\Digimon'
Write-Log "== Inicio $Paso (WhatIf=$WhatIfPreference) =="

function Get-ValoresDigimon {
    <# Valores actuales de HKLM\...\Digimon (vista de 64 bits): nombre -> @{Valor; Tipo}. #>
    $tabla = @{}
    $base = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', 'Registry64')
    try {
        $clave = $base.OpenSubKey($RutaDigimon, $false)
        if ($null -ne $clave) {
            try {
                foreach ($nombre in $clave.GetValueNames()) {
                    $tabla[$nombre] = @{
                        Valor = $clave.GetValue($nombre, $null, 'DoNotExpandEnvironmentNames')
                        Tipo  = $clave.GetValueKind($nombre).ToString()
                    }
                }
            } finally { $clave.Close() }
        }
    } finally { $base.Close() }
    return $tabla
}

function Test-ExisteDigimon {
    $base = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', 'Registry64')
    try {
        $clave = $base.OpenSubKey($RutaDigimon, $false)
        if ($null -eq $clave) { return $false }
        $clave.Close()
        return $true
    } finally { $base.Close() }
}

# TAC-01: tarea que reaplica la asociacion en cada inicio de sesion
$NombreTareaTactiles = 'Especifika Autoclave - Fijar tactiles'
$NombreTareaManual = 'Autoclave - Fijar tactil'
$RutaAsociacion = Join-Path $script:DirEstacion 'asociacion_tactiles.json'

function Save-AsociacionTactiles {
    <# Guarda las asociaciones de Digimon de tactiles presentes (2 o mas). #>
    $valores = @{}
    foreach ($e in (Get-ValoresDigimon).GetEnumerator()) { $valores[$e.Key] = $e.Value.Valor }
    $validas = Select-AsociacionValida $valores
    $presentes = @{}
    foreach ($n in @($validas.Keys)) {
        $inst = ConvertTo-InstanciaPnp $n
        $d = $null
        try { $d = Get-PnpDevice -InstanceId $inst -PresentOnly -ErrorAction Stop } catch { }
        if ($null -ne $d) { $presentes[$n] = $validas[$n] }
    }
    if ($presentes.Count -lt 2) {
        Write-Log "Asociacion de tactiles presentes: $($presentes.Count); no se guarda (se necesitan 2)." 'WARN'
        return $false
    }
    if ($PSCmdlet.ShouldProcess($RutaAsociacion, "Guardar $($presentes.Count) asociaciones tactiles")) {
        $json = ConvertTo-AsociacionJson $presentes '06_asociar_tactiles' (Get-Date -Format 's')
        $tmp = $RutaAsociacion + '.tmp'
        Set-Content -LiteralPath $tmp -Value $json -Encoding UTF8
        Move-Item -LiteralPath $tmp -Destination $RutaAsociacion -Force
        Write-Log "Asociacion guardada en $RutaAsociacion ($($presentes.Count) tactiles)."
    }
    return $true
}

function Install-TareaFijarTactiles {
    <# Tarea SYSTEM al iniciar sesion: un solo disparador, IgnoreNew, tope 20 min. #>
    $script = Join-Path $PSScriptRoot 'fijar_tactiles.ps1'
    $ps = Join-Path $env:windir 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $accion = New-ScheduledTaskAction -Execute $ps `
        -Argument ('-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}"' -f $script)
    $disparo = New-ScheduledTaskTrigger -AtLogOn
    $disparo.Delay = 'PT15S'
    $ajustes = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 20) `
        -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    if ($PSCmdlet.ShouldProcess($NombreTareaTactiles, 'Registrar tarea al iniciar sesion')) {
        Register-ScheduledTask -TaskName $NombreTareaTactiles -Action $accion -Trigger $disparo -Settings $ajustes `
            -Principal $principal -Description 'Reaplica la asociacion de pantallas tactiles del paso 06 (TAC-01).' -Force | Out-Null
        Write-Log "Tarea '$NombreTareaTactiles' registrada (SYSTEM, al iniciar sesion + 15 s, IgnoreNew, tope 20 min)."
        $resp = Read-Respaldo $Paso
        $resp['TareaTactiles'] = $NombreTareaTactiles
        Save-Respaldo $Paso $resp
    }
    if (Get-ScheduledTask -TaskName $NombreTareaManual -ErrorAction SilentlyContinue) {
        if ($PSCmdlet.ShouldProcess($NombreTareaManual, 'Eliminar la tarea manual anterior')) {
            Unregister-ScheduledTask -TaskName $NombreTareaManual -Confirm:$false
            Write-Log "Tarea manual anterior '$NombreTareaManual' eliminada (la reemplaza '$NombreTareaTactiles')."
        }
    }
}

function Update-TareaFijarTactiles {
    <# Instala la tarea si hay asociacion guardada; un fallo no detiene el paso. #>
    try {
        if (Test-Path -LiteralPath $RutaAsociacion) { Install-TareaFijarTactiles }
        else { Write-Log "Sin $RutaAsociacion`: no se instala la tarea de tactiles." 'WARN' }
    } catch {
        Write-Log "No se pudo instalar la tarea de tactiles: $($_.Exception.Message)" 'WARN'
    }
}

if ($SoloTarea) {
    Update-TareaFijarTactiles
    Write-Log "== Fin $Paso (solo tarea) =="
    return
}

# Monitores conectados
Add-Type -AssemblyName System.Windows.Forms
$monitores = @([System.Windows.Forms.Screen]::AllScreens).Count
Write-Log "Monitores detectados: $monitores."
if ($monitores -lt 2) {
    Write-Log 'Menos de 2 monitores: no hay pantallas tactiles que asociar; no se abre la herramienta.' 'WARN'
    Write-Log "== Fin $Paso =="
    return
}

# Herramienta de Windows (64 bits; Sysnative si este PowerShell fuera de 32 bits)
$herramienta = $null
$argumentos = $null
$propia = $false
$codigoPropio = $null
$cuentaAntes = $null
foreach ($candidata in @((Join-Path $env:windir 'System32\MultiDigitizer.exe'),
                         (Join-Path $env:windir 'Sysnative\MultiDigitizer.exe'))) {
    if (Test-Path -LiteralPath $candidata) { $herramienta = $candidata; break }
}
if ($null -eq $herramienta) {
    # EST-06: herramienta propia; el exe esta en {app}, carpeta padre de {app}\estacion
    Write-Log 'No se encuentra MultiDigitizer.exe (Configuracion de Tablet PC) en System32 ni Sysnative.' 'WARN'
    $exePropio = Join-Path (Split-Path -Parent $PSScriptRoot) 'Autoclave.exe'
    if (Test-Path -LiteralPath $exePropio) {
        $herramienta = $exePropio
        $propia = $true
        $logEstacion = Join-Path (Split-Path -Parent (Get-RutaRespaldo $Paso)) 'estacion.log'
        $argumentos = '--rol asociar-tactiles --respaldo "{0}" --log "{1}"' -f (Get-RutaRespaldo $Paso), $logEstacion
        Write-Log "Se usa la herramienta propia: $exePropio --rol asociar-tactiles."
    } else {
        Write-Log "Tampoco se encuentra la herramienta propia ($exePropio): no se asocian las pantallas tactiles. Repita la asociacion despues de instalar." 'WARN'
    }
}

if ($null -ne $herramienta) {
    # Respaldo del estado previo (solo la primera vez), antes de abrir cualquiera de las dos herramientas
    $resp = Read-Respaldo $Paso
    if (-not $resp.ContainsKey('DigimonAntes')) {
        $antes = Get-ValoresDigimon
        if ($PSCmdlet.ShouldProcess($RutaDigimon, "Respaldar $($antes.Count) asociaciones previas")) {
            $resp['DigimonAntes'] = $antes
            $resp['DigimonExistia'] = (Test-ExisteDigimon)
            Save-Respaldo $Paso $resp
            Write-Log "Respaldo de Digimon: $($antes.Count) asociaciones previas (clave existia=$($resp['DigimonExistia']))."
        }
    } else {
        Write-Log 'Respaldo de Digimon ya existe: no se sobrescribe.'
    }

    if ($PSCmdlet.ShouldProcess($herramienta, 'Abrir la asociacion de pantallas tactiles')) {
        Write-Log "Abriendo $herramienta (espera maxima $MinutosEspera min)."
        $cuentaAntes = (Get-ValoresDigimon).Count
        try {
            if ($propia) {
                $proceso = Start-Process -FilePath $herramienta -ArgumentList $argumentos `
                    -WorkingDirectory (Split-Path -Parent $herramienta) -PassThru -WindowStyle Normal
            } else {
                $proceso = Start-Process -FilePath $herramienta -PassThru -WindowStyle Normal
            }
            # al frente, si Windows lo permite (el asistente del Setup puede taparla)
            try {
                [void]$proceso.WaitForInputIdle(5000)
                Add-Type -AssemblyName Microsoft.VisualBasic
                [Microsoft.VisualBasic.Interaction]::AppActivate($proceso.Id)
            } catch {
                Write-Log "No se pudo traer la herramienta al frente: $($_.Exception.Message)" 'WARN'
            }
            if (-not $proceso.WaitForExit($MinutosEspera * 60 * 1000)) {
                Write-Log "La herramienta no se cerro en $MinutosEspera min: se cierra." 'WARN'
                try { $proceso.Kill() } catch { Write-Log "No se pudo cerrar la herramienta: $($_.Exception.Message)" 'WARN' }
            } elseif ($propia) {
                $codigo = $proceso.ExitCode
                $codigoPropio = $codigo
                $significado = switch ($codigo) {
                    0 { 'todas las pantallas asociadas' }
                    2 { 'sin permisos de administrador: no se cambio nada' }
                    3 { 'asociacion incompleta o cancelada' }
                    5 { 'no se encontro ningun monitor' }
                    default { 'error de la herramienta (detalle arriba en el log)' }
                }
                $nivelCodigo = if ($codigo -eq 0) { 'INFO' } else { 'WARN' }
                Write-Log "Herramienta propia cerrada (codigo $codigo, $significado)." $nivelCodigo
            } else {
                Write-Log "Herramienta cerrada (codigo $($proceso.ExitCode))."
            }
        } catch {
            # EST-06.4: el fallo de la herramienta no interrumpe los demas pasos
            Write-Log "No se pudo ejecutar la herramienta de asociacion: $($_.Exception.Message)" 'WARN'
        }
    }
}

$despues = Get-ValoresDigimon
$nivel = if ($despues.Count -ge 2) { 'INFO' } else { 'WARN' }
Write-Log "Asociaciones tactiles en HKLM\$($RutaDigimon): $($despues.Count)." $nivel
if ($despues.Count -lt 2) {
    Write-Log 'Quedaron menos de 2 asociaciones: repita la asociacion de pantallas tactiles.' 'WARN'
}
# V17-s2-06: reinicio solo si la herramienta propia escribio algo: codigo 0
# (todas asociadas) o 3 (incompleta) con mas valores que antes
$masValores = ($null -ne $cuentaAntes) -and ($despues.Count -gt $cuentaAntes)
$escribio = ($codigoPropio -eq 0) -or (($codigoPropio -eq 3) -and $masValores)
if ($propia -and $escribio) {
    Write-Log 'Reinicie el equipo: Windows aplica la asociacion de pantallas tactiles al iniciar sesion.' 'WARN'
}
# TAC-01: guardar la asociacion y la tarea que la reaplica en cada inicio de sesion
if ($despues.Count -ge 2) {
    try { [void](Save-AsociacionTactiles) } catch { Write-Log "No se pudo guardar la asociacion: $($_.Exception.Message)" 'WARN' }
}
Update-TareaFijarTactiles
Write-Log "== Fin $Paso =="
