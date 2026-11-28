<#
.SYNOPSIS
  Paso 9: impresora termica (ajuste 27-nov). Tarea programada que deja lista la
  cola de Windows de la impresora y una ejecucion inmediata.
.DESCRIPTION
  Registra la tarea "Especifika Autoclave - Impresora" (SYSTEM, nivel mas alto)
  que, al INICIO de Windows y al iniciar sesion cualquier usuario, ejecuta
  "{app}\Autoclave.exe --rol reparar-impresora" sin ventana y con tope de 2
  minutos. El rol crea la cola Impresora_Termica si falta, la reasocia al puerto
  USB de la impresora conectada, quita "sin conexion" y da a Usuarios permiso de
  administrar SOLO esa cola. Despues ejecuta el rol una vez ahora y anota su
  codigo (0 OK, 2 sin administrador, 3 sin impresora, 4 error, 5 varias).
  NUNCA falla por el codigo del rol: sin impresora conectada al instalar es
  normal (la tarea la prepara en el proximo arranque). El codigo queda en
  <carpeta de la estacion>\resultado_09_impresora.txt para la pagina final del
  Setup. Idempotente: reemplaza la tarea si ya existe. Inverso:
  09_revertir_impresora.ps1.
  -Ejecutable por defecto: RutaPrograma de HKLM\SOFTWARE\Especifika\Autoclave +
  Autoclave.exe (como el paso 03).
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [string]$Ejecutable,
    [string]$NombreTarea = 'Especifika Autoclave - Impresora',
    [int]$TopeSegundos = 120
)
. "$PSScriptRoot\_comun.ps1"
Assert-Administrador
$Paso = '09_impresora'

function Get-EjecutablePorDefecto {
    $porDefecto = Join-Path $env:ProgramFiles 'Especifika\Autoclave\Autoclave.exe'
    try {
        $base = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', 'Registry64')
        try {
            $clave = $base.OpenSubKey('SOFTWARE\Especifika\Autoclave', $false)
            if ($null -ne $clave) {
                try { $ruta = $clave.GetValue('RutaPrograma', $null) } finally { $clave.Close() }
                if ($ruta) { return (Join-Path ([string]$ruta) 'Autoclave.exe') }
            }
        } finally { $base.Close() }
    } catch {
        Write-Log "No se pudo leer RutaPrograma del registro: $($_.Exception.Message)" 'WARN'
    }
    return $porDefecto
}
function Get-SignificadoCodigo([int]$Codigo) {
    switch ($Codigo) {
        0 { 'OK: cola lista en el puerto de la impresora conectada' }
        2 { 'SIN_ADMIN: el rol no corrio como administrador' }
        3 { 'SIN_IMPRESORA: no hay impresora USB conectada (la tarea reintenta en el proximo arranque)' }
        4 { 'ERROR: el rol fallo (ver el log del programa)' }
        5 { 'VARIAS: hay dos o mas impresoras USB conectadas, no se elige' }
        default { 'codigo desconocido' }
    }
}

if (-not $Ejecutable) { $Ejecutable = Get-EjecutablePorDefecto }
Write-Log "== Inicio $Paso (exe=$Ejecutable, WhatIf=$WhatIfPreference) =="
$archivoResultado = Join-Path $script:DirEstacion 'resultado_09_impresora.txt'
if (-not $WhatIfPreference) { Remove-Item -LiteralPath $archivoResultado -Force -ErrorAction SilentlyContinue }

if (-not (Test-Path -LiteralPath $Ejecutable)) {
    Write-Log "ATENCION: no existe $Ejecutable. La tarea se crea igual; instalar el exe antes de reiniciar." 'WARN'
}

# (a) tarea programada: reemplaza la existente
try {
    $accion  = New-ScheduledTaskAction -Execute $Ejecutable -Argument '--rol reparar-impresora' `
                 -WorkingDirectory (Split-Path -Parent $Ejecutable)
    $disparos = @((New-ScheduledTaskTrigger -AtStartup), (New-ScheduledTaskTrigger -AtLogOn))
    $ajustes = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 2) `
                 -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew `
                 -StartWhenAvailable -Hidden
    $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    if ($PSCmdlet.ShouldProcess($NombreTarea, 'Registrar tarea programada (inicio de Windows e inicio de sesion)')) {
        if (Get-ScheduledTask -TaskName $NombreTarea -ErrorAction SilentlyContinue) {
            Write-Log "La tarea '$NombreTarea' ya existe: se reemplaza."
        }
        Register-ScheduledTask -TaskName $NombreTarea -Action $accion -Trigger $disparos -Settings $ajustes `
            -Principal $principal -Description 'Deja lista la cola de la impresora termica (Autoclave.exe --rol reparar-impresora).' `
            -Force | Out-Null
        Write-Log "Tarea '$NombreTarea' registrada (SYSTEM, inicio de Windows e inicio de sesion, tope 2 min)."
    }
} catch {
    Write-Log "No se pudo registrar la tarea '$NombreTarea': $($_.Exception.Message)" 'ERROR'
}

# (b) ejecucion inmediata del rol; el codigo nunca aborta el Setup
$codigo = 4
if ($PSCmdlet.ShouldProcess($Ejecutable, 'Ejecutar --rol reparar-impresora ahora')) {
    try {
        if (-not (Test-Path -LiteralPath $Ejecutable)) { throw "no existe $Ejecutable" }
        $p = Start-Process -FilePath $Ejecutable -ArgumentList '--rol reparar-impresora' -WindowStyle Hidden -PassThru
        if ($p.WaitForExit($TopeSegundos * 1000)) {
            $codigo = [int]$p.ExitCode
        } else {
            try { $p.Kill() } catch { }
            Write-Log "El rol reparar-impresora supero $TopeSegundos s y se detuvo." 'WARN'
        }
    } catch {
        Write-Log "No se pudo ejecutar el rol reparar-impresora: $($_.Exception.Message)" 'WARN'
    }
    $nivel = if ($codigo -eq 0) { 'INFO' } else { 'WARN' }
    Write-Log "Rol reparar-impresora: codigo $codigo - $(Get-SignificadoCodigo $codigo)" $nivel
    try { Set-Content -LiteralPath $archivoResultado -Value "$codigo" -Encoding ASCII } catch { }
}
Write-Log "== Fin $Paso =="
