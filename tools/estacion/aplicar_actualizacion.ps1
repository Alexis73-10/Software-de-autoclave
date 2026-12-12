<#
.SYNOPSIS
  ASI (9-dic): aplica la actualizacion silenciosa de Autoclave al iniciar
  Windows. Lo ejecuta la tarea "Especifika Autoclave - Actualizar" (SYSTEM)
  que registra el paso 11.
.DESCRIPTION
  El software (sesion del usuario, sin privilegios) ya copio el paquete
  firmado de la USB, lo verifico y lo extrajo a <datos>\data\actualizacion\nuevo,
  dejo el pedido aplicar.json y reinicio Windows. Este script, como SYSTEM:

    1. Sin pedido ni version a la espera de confirmar: no hace nada.
    2. Copia "nuevo" a <programa>\.asi\nuevo (carpeta que Usuarios no puede
       escribir) sin seguir uniones (robocopy /XJ) y ejecuta el programa
       VIGENTE con "--rol verificar-actualizacion" sobre esa copia: segunda
       verificacion de la firma de Especifika y de la suma de cada archivo.
       Rechazada: no cambia nada y vuelve a abrir Autoclave.
    3. Respalda la base (autoclave.db, -wal, -shm) en <datos>\estacion\asi_respaldo_bd.
    4. Mueve Autoclave.exe y _internal a <programa>\.asi\anterior y pone los
       nuevos. Solo esos dos: los scripts de la estacion, el desinstalador,
       el disco, la red, la zona y lo demas no se tocan (si una version
       necesita cambiarlos, su paquete pide el Setup y no se aplica).
    5. DisplayVersion de la entrada de desinstalacion de Inno = version nueva.
    6. Vuelve a abrir Autoclave (tarea de arranque) y espera hasta 10 min la
       marca arranque_ok.json de la version nueva (la escribe el software
       cuando la interfaz quedo lista). Sin ella, o si Windows arranca otra
       vez antes de verla (segundo arranque), VUELTA ATRAS: programa
       anterior, base restaurada y DisplayVersion anterior.

  Estado en <datos>\estacion\asi_estado.json (fase aplicando, verificando,
  confirmada, revirtiendo, revertida, rechazada); un corte de energia a
  mitad se resuelve en el arranque siguiente. Resultado para la bitacora en
  <datos>\data\actualizacion\resultado_asi.json (lo registra el software).
  Log: <datos>\estacion\actualizacion.log.

  Seguridad: la carpeta de datos la puede modificar Usuarios. Por eso todo
  lo que se lee de ahi se verifica en la copia protegida, ninguna ruta de
  datos puede ser un punto de reanalisis (union, enlace simbolico) y los
  archivos que se escriben ahi se borran antes y se crean nuevos (un enlace
  duro no redirige la escritura). Nunca se borra un arbol de la carpeta de
  datos desde aqui (lo hace el software, sin privilegios).
#>
[CmdletBinding()]
param(
    [int]$EsperaArranqueS = 600,
    [int]$TopePedidoS = 900,
    [int]$TopeVerificacionS = 300,
    [string]$TareaArranque = 'Especifika Autoclave - Arranque'
)
. "$PSScriptRoot\_comun.ps1"
Assert-Administrador
$ErrorActionPreference = 'Stop'
$script:ArchivoLog = Join-Path $script:DirEstacion 'actualizacion.log'

$AppGuid = '{81C9DAB1-5CF8-4AD2-A7BE-15053E6ED43F}'
$Elementos = @('Autoclave.exe', '_internal')
$ArchivosBd = @('autoclave.db', 'autoclave.db-wal', 'autoclave.db-shm')

function Get-ValorAutoclave([string]$Nombre) {
    $base = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', 'Registry64')
    try {
        $clave = $base.OpenSubKey('SOFTWARE\Especifika\Autoclave')
        if ($null -eq $clave) { return $null }
        try { $v = $clave.GetValue($Nombre) } finally { $clave.Close() }
        if (($v -is [string]) -and ($v -match '^[A-Za-z]:\\') -and ($v -notmatch '\.\.')) { return $v.TrimEnd('\') }
        return $null
    } finally { $base.Close() }
}

function Get-Ahora { [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() }

function Test-Reanalisis([string]$Ruta) {
    $i = Get-Item -LiteralPath $Ruta -Force -ErrorAction SilentlyContinue
    if ($null -eq $i) { return $false }
    return [bool]($i.Attributes -band [IO.FileAttributes]::ReparsePoint)
}

# Cada componente existente desde RutaDatos hasta $Ruta, sin puntos de reanalisis
function Assert-RutaDatosSegura([string]$Ruta) {
    $raiz = $script:RutaDatos.TrimEnd('\')
    $completa = [IO.Path]::GetFullPath($Ruta)
    if (-not $completa.StartsWith($raiz + '\', [StringComparison]::OrdinalIgnoreCase) -and ($completa -ne $raiz)) {
        throw "Ruta fuera de la carpeta de datos: $completa"
    }
    $actual = $raiz
    if (Test-Reanalisis $actual) { throw "La carpeta de datos es un punto de reanalisis: $actual" }
    foreach ($parte in $completa.Substring($raiz.Length).Trim('\').Split('\')) {
        if (-not $parte) { continue }
        $actual = Join-Path $actual $parte
        if (Test-Reanalisis $actual) { throw "Punto de reanalisis en la carpeta de datos: $actual" }
    }
}

function Read-Json([string]$Ruta) {
    try {
        if (-not (Test-Path -LiteralPath $Ruta -PathType Leaf)) { return $null }
        return (Get-Content -LiteralPath $Ruta -Raw -Encoding UTF8 | ConvertFrom-Json)
    } catch { return $null }
}

# Archivo nuevo en la carpeta de datos: se borra el anterior (o el enlace) y se crea
function Write-ArchivoDatos([string]$Ruta, [string]$Texto) {
    Assert-RutaDatosSegura (Split-Path -Parent $Ruta)
    if (Test-Path -LiteralPath $Ruta) { Remove-Item -LiteralPath $Ruta -Force }
    $fs = New-Object IO.FileStream($Ruta, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
    try {
        $b = [Text.Encoding]::ASCII.GetBytes($Texto)
        $fs.Write($b, 0, $b.Length)
    } finally { $fs.Close() }
}

function Remove-ArchivoDatos([string]$Ruta) {
    try {
        Assert-RutaDatosSegura (Split-Path -Parent $Ruta)
        if (Test-Path -LiteralPath $Ruta) { Remove-Item -LiteralPath $Ruta -Force }
    } catch { Write-Log "No se pudo borrar ${Ruta}: $($_.Exception.Message)" 'WARN' }
}

function Save-Estado([hashtable]$Estado) {
    $Estado['fecha'] = Get-Ahora
    $ruta = Join-Path $script:DirEstacion 'asi_estado.json'
    ($Estado | ConvertTo-Json -Compress) | Set-Content -LiteralPath $ruta -Encoding ASCII
}

function Read-Estado {
    $o = Read-Json (Join-Path $script:DirEstacion 'asi_estado.json')
    if ($null -eq $o) { return $null }
    $h = @{}
    foreach ($p in $o.PSObject.Properties) { $h[$p.Name] = $p.Value }
    return $h
}

function Write-Resultado([string]$Resultado, [hashtable]$Estado, [string]$Motivo) {
    try {
        $obj = [ordered]@{ resultado = $Resultado; version_nueva = [string]$Estado['version_nueva'];
                           version_anterior = [string]$Estado['version_anterior'];
                           usuario = [string]$Estado['usuario']; motivo = $Motivo; fecha = (Get-Ahora) }
        Write-ArchivoDatos (Join-Path $script:DirAct 'resultado_asi.json') ($obj | ConvertTo-Json -Compress)
    } catch { Write-Log "No se pudo escribir resultado_asi.json: $($_.Exception.Message)" 'WARN' }
}

function Get-ClaveDesinstalacion {
    foreach ($vista in @('Registry64', 'Registry32')) {
        $base = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', $vista)
        $c = $base.OpenSubKey("SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\${AppGuid}_is1", $true)
        if ($null -ne $c) { return $c }
        $base.Close()
    }
    return $null
}

function Get-DisplayVersion {
    $c = Get-ClaveDesinstalacion
    if ($null -eq $c) { return $null }
    try { return [string]$c.GetValue('DisplayVersion') } finally { $c.Close() }
}

function Set-DisplayVersion([string]$Version) {
    if (-not $Version) { return }
    try {
        $c = Get-ClaveDesinstalacion
        if ($null -eq $c) { Write-Log 'Sin entrada de desinstalacion de Inno: DisplayVersion no se cambia.' 'WARN'; return }
        try { $c.SetValue('DisplayVersion', $Version, [Microsoft.Win32.RegistryValueKind]::String) } finally { $c.Close() }
        Write-Log "DisplayVersion = $Version"
    } catch { Write-Log "No se pudo fijar DisplayVersion: $($_.Exception.Message)" 'WARN' }
}

# Procesos Autoclave.exe de la carpeta programa: espera a que terminen solos y luego los detiene
function Stop-Autoclave([int]$EsperaS = 20) {
    $prefijo = $script:Programa.TrimEnd('\') + '\'
    $limite = (Get-Date).AddSeconds($EsperaS)
    while ($true) {
        $procs = @(Get-Process -Name 'Autoclave' -ErrorAction SilentlyContinue | Where-Object {
            try { $_.Path -and $_.Path.StartsWith($prefijo, [StringComparison]::OrdinalIgnoreCase) } catch { $true } })
        if ($procs.Count -eq 0) { return }
        if ((Get-Date) -ge $limite) {
            Write-Log "Se detienen $($procs.Count) procesos de Autoclave que seguian abiertos." 'WARN'
            $procs | ForEach-Object { try { Stop-Process -Id $_.Id -Force } catch { } }
            Start-Sleep -Seconds 2
            return
        }
        Start-Sleep -Seconds 1
    }
}

function Start-Arranque {
    & "$env:SystemRoot\System32\schtasks.exe" /Run /TN $TareaArranque 2>&1 | Out-Null
    if ($LASTEXITCODE -eq 0) { Write-Log "Tarea '$TareaArranque' lanzada." }
    else { Write-Log "La tarea '$TareaArranque' no se lanzo (codigo $LASTEXITCODE; se abre al iniciar sesion)." 'WARN' }
}

function Test-ArranqueOk([string]$Version) {
    try { Assert-RutaDatosSegura $script:DirAct } catch { return $false }
    $o = Read-Json (Join-Path $script:DirAct 'arranque_ok.json')
    return ($null -ne $o) -and ([string]$o.version -eq $Version)
}

# SAF-B05 (cierre de la beta): marca de "version en verificacion" en
# <programa>\.asi, que Usuarios lee pero no escribe. El software la lee para
# detener su arranque si no consigue escribir arranque_ok.json (sin ella, la
# vuelta atras mataria Autoclave con un ciclo posible en curso).
function Set-MarcaVerificacion([string]$Version) {
    New-Item -ItemType Directory -Path $script:Asi -Force | Out-Null
    $ruta = Join-Path $script:Asi 'verificando.json'
    (@{ version = $Version; fecha = (Get-Ahora) } | ConvertTo-Json -Compress) |
        Set-Content -LiteralPath $ruta -Encoding ASCII
}

function Remove-MarcaVerificacion {
    $ruta = Join-Path $script:Asi 'verificando.json'
    try { if (Test-Path -LiteralPath $ruta) { Remove-Item -LiteralPath $ruta -Force } }
    catch { Write-Log "No se pudo borrar ${ruta}: $($_.Exception.Message)" 'WARN' }
}

function Remove-ArbolPrograma([string]$Ruta) {
    # solo bajo <programa>\.asi (Usuarios no escribe ahi)
    if ((Test-Path -LiteralPath $Ruta) -and $Ruta.StartsWith($script:Asi, [StringComparison]::OrdinalIgnoreCase)) {
        & cmd.exe /c rmdir /s /q "`"$Ruta`"" | Out-Null
        if (Test-Path -LiteralPath $Ruta) { throw "No se pudo borrar $Ruta" }
    }
}

function Restore-Bd {
    $respaldo = Join-Path $script:DirEstacion 'asi_respaldo_bd'
    if (-not (Test-Path -LiteralPath (Join-Path $respaldo 'autoclave.db'))) {
        Write-Log 'Sin respaldo de la base: no se restaura.' 'WARN'; return
    }
    Assert-RutaDatosSegura $script:DatosApp
    foreach ($n in $ArchivosBd) {
        $destino = Join-Path $script:DatosApp $n
        if (Test-Path -LiteralPath $destino) { Remove-Item -LiteralPath $destino -Force }
        $origen = Join-Path $respaldo $n
        # sin sobrescribir: si alguien recreo el archivo (enlace) entre medio, falla
        if (Test-Path -LiteralPath $origen) { [IO.File]::Copy($origen, $destino, $false) }
    }
    Write-Log 'Base de datos restaurada desde el respaldo de la actualizacion.'
}

function Invoke-VueltaAtras([hashtable]$Estado, [string]$Motivo) {
    # SAF-B05 (revision, SAF-04): la marca pudo llegar justo antes; con ella
    # se confirma en lugar de revertir (solo desde la fase verificando)
    if (([string]$Estado['fase'] -eq 'verificando') -and (Test-ArranqueOk ([string]$Estado['version_nueva']))) {
        $Estado['fase'] = 'confirmada'; Save-Estado $Estado
        Remove-MarcaVerificacion
        Write-Log "Version $($Estado['version_nueva']) confirmada en la ultima lectura (no se revierte)."
        return
    }
    Write-Log "VUELTA ATRAS a $($Estado['version_anterior']) (motivo: $Motivo)" 'WARN'
    $Estado['fase'] = 'revirtiendo'; $Estado['motivo'] = $Motivo
    Save-Estado $Estado
    Stop-Autoclave 5
    $anterior = Join-Path $script:Asi 'anterior'
    $fallida = Join-Path $script:Asi 'fallida'
    $completo = $true
    foreach ($e in $Elementos) {
        $prev = Join-Path $anterior $e
        if (-not (Test-Path -LiteralPath $prev)) { continue }   # nunca se movio
        try {
            $actual = Join-Path $script:Programa $e
            if (Test-Path -LiteralPath $actual) {
                New-Item -ItemType Directory -Path $fallida -Force | Out-Null
                $dest = Join-Path $fallida $e
                Remove-ArbolPrograma $dest
                Move-Item -LiteralPath $actual -Destination $dest
            }
            Move-Item -LiteralPath $prev -Destination $actual
        } catch {
            $completo = $false
            Write-Log "Vuelta atras: no se pudo devolver ${e}: $($_.Exception.Message)" 'ERROR'
        }
    }
    try { Restore-Bd } catch { $completo = $false; Write-Log "No se pudo restaurar la base: $($_.Exception.Message)" 'ERROR' }
    Set-DisplayVersion ([string]$Estado['display_anterior'])
    Remove-ArchivoDatos (Join-Path $script:DirAct 'arranque_ok.json')
    Remove-MarcaVerificacion
    $Estado['fase'] = if ($completo) { 'revertida' } else { 'revertida_incompleta' }
    Save-Estado $Estado
    Write-Resultado 'revertida' $Estado $Motivo
    Write-Log "Vuelta atras terminada ($($Estado['fase']))."
    Start-Arranque
}

function Invoke-Rechazo([hashtable]$Estado, [string]$Motivo) {
    Write-Log "Actualizacion RECHAZADA sin cambiar el programa: $Motivo" 'ERROR'
    try { Remove-ArbolPrograma (Join-Path $script:Asi 'nuevo') } catch { }
    $Estado['fase'] = 'rechazada'; $Estado['motivo'] = $Motivo
    Save-Estado $Estado
    Write-Resultado 'rechazada' $Estado $Motivo
    Remove-ArchivoDatos (Join-Path $script:DirAct 'aplicar.json')
    Start-Arranque
}

function Wait-Confirmacion([hashtable]$Estado) {
    $limite = (Get-Date).AddSeconds($EsperaArranqueS)
    while ((Get-Date) -lt $limite) {
        if (Test-ArranqueOk ([string]$Estado['version_nueva'])) {
            $Estado['fase'] = 'confirmada'
            Save-Estado $Estado
            Remove-MarcaVerificacion
            Write-Log "Version $($Estado['version_nueva']) confirmada: arranco bien."
            return
        }
        Start-Sleep -Seconds 5
    }
    Invoke-VueltaAtras $Estado 'sin_arranque'
}

function Invoke-Aplicar($Pedido) {
    $estado = @{ fase = 'preparando'; version_nueva = [string]$Pedido.version_nueva;
                 version_anterior = [string]$Pedido.version_anterior; usuario = [string]$Pedido.usuario }
    $creado = 0.0
    try { $creado = [double]$Pedido.creado } catch { }
    $edad = (Get-Ahora) - $creado
    if (($creado -le 0) -or ($edad -gt $TopePedidoS) -or ($edad -lt -60)) {
        Invoke-Rechazo $estado 'pedido_vencido'; return
    }
    Write-Log "== Aplicando $($estado['version_nueva']) sobre $($estado['version_anterior']) (pedido de $($estado['usuario'])) =="
    Remove-ArchivoDatos (Join-Path $script:DirAct 'arranque_ok.json')
    Stop-Autoclave 20

    # 2. copia protegida y segunda verificacion con el programa vigente
    $nuevoDatos = Join-Path $script:DirAct 'nuevo'
    $nuevo = Join-Path $script:Asi 'nuevo'
    try {
        Assert-RutaDatosSegura $nuevoDatos
        New-Item -ItemType Directory -Path $script:Asi -Force | Out-Null
        Remove-ArbolPrograma $nuevo
        & "$env:SystemRoot\System32\robocopy.exe" $nuevoDatos $nuevo /E /XJ /COPY:D /DCOPY:D /R:1 /W:1 /NP /NFL /NDL /NJH /NJS | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy codigo $LASTEXITCODE" }
    } catch { Invoke-Rechazo $estado "copia: $($_.Exception.Message)"; return }
    $resultado = Join-Path $script:Asi 'verificacion.json'
    Remove-Item -LiteralPath $resultado -Force -ErrorAction SilentlyContinue
    $exe = Join-Path $script:Programa 'Autoclave.exe'
    try {
        $p = Start-Process -FilePath $exe -WindowStyle Hidden -PassThru -ArgumentList @(
            '--rol', 'verificar-actualizacion', '--carpeta', "`"$nuevo`"", '--resultado', "`"$resultado`"")
        if (-not $p.WaitForExit($TopeVerificacionS * 1000)) {
            try { $p.Kill() } catch { }
            throw "la verificacion supero $TopeVerificacionS s"
        }
        $v = Read-Json $resultado
        if (($p.ExitCode -ne 0) -or ($null -eq $v) -or ($v.ok -ne $true)) {
            $codigo = if ($null -ne $v) { [string]$v.codigo } else { "salida $($p.ExitCode)" }
            throw "verificacion: $codigo"
        }
        if ([string]$v.version -ne $estado['version_nueva']) {
            throw "version distinta: pedido $($estado['version_nueva']), paquete $($v.version)"
        }
    } catch { Invoke-Rechazo $estado $_.Exception.Message; return }
    Write-Log "Segunda verificacion correcta ($($estado['version_nueva']))."

    # 3. respaldo de la base
    $respaldo = Join-Path $script:DirEstacion 'asi_respaldo_bd'
    try {
        Assert-RutaDatosSegura $script:DatosApp
        if (Test-Path -LiteralPath $respaldo) { & cmd.exe /c rmdir /s /q "`"$respaldo`"" | Out-Null }
        New-Item -ItemType Directory -Path $respaldo -Force | Out-Null
        foreach ($n in $ArchivosBd) {
            $f = Join-Path $script:DatosApp $n
            if (Test-Path -LiteralPath $f -PathType Leaf) {
                if (Test-Reanalisis $f) { throw "$n es un punto de reanalisis" }
                Copy-Item -LiteralPath $f -Destination (Join-Path $respaldo $n) -Force
            }
        }
    } catch { Invoke-Rechazo $estado "respaldo de la base: $($_.Exception.Message)"; return }

    # 4. cambio (renombres en el mismo disco)
    $estado['display_anterior'] = Get-DisplayVersion
    $estado['fase'] = 'aplicando'
    Save-Estado $estado
    $anterior = Join-Path $script:Asi 'anterior'
    try {
        Remove-ArbolPrograma $anterior
        Remove-ArbolPrograma (Join-Path $script:Asi 'fallida')
        New-Item -ItemType Directory -Path $anterior -Force | Out-Null
        foreach ($e in $Elementos) {
            if (-not (Test-Path -LiteralPath (Join-Path $nuevo $e))) { throw "el paquete no trae $e" }
        }
        foreach ($e in $Elementos) {
            $actual = Join-Path $script:Programa $e
            if (Test-Path -LiteralPath $actual) { Move-Item -LiteralPath $actual -Destination (Join-Path $anterior $e) }
            Move-Item -LiteralPath (Join-Path $nuevo $e) -Destination $actual
        }
    } catch {
        Write-Log "Fallo el cambio de archivos: $($_.Exception.Message)" 'ERROR'
        Invoke-VueltaAtras $estado 'cambio_fallido'
        return
    }
    try { Remove-ArbolPrograma $nuevo } catch { }
    Set-DisplayVersion $estado['version_nueva']
    # SAF-B05: sin la marca de verificacion no se abre la version nueva
    try { Set-MarcaVerificacion $estado['version_nueva'] } catch {
        Write-Log "No se pudo escribir la marca de verificacion: $($_.Exception.Message)" 'ERROR'
        Invoke-VueltaAtras $estado 'sin_marca_verificacion'
        return
    }
    $estado['fase'] = 'verificando'
    $estado['inicio'] = Get-Ahora
    Save-Estado $estado
    Write-Resultado 'aplicada' $estado $null
    Remove-ArchivoDatos (Join-Path $script:DirAct 'aplicar.json')
    Write-Log "Programa cambiado a $($estado['version_nueva']); se abre y se espera su arranque ($EsperaArranqueS s)."
    Start-Arranque
    Wait-Confirmacion $estado
}

# --- principal ---
try {
    if (-not $script:RutaDatos) { Write-Log 'Sin RutaDatos en el registro: nada que hacer.' 'WARN'; exit 0 }
    $script:Programa = Get-ValorAutoclave 'RutaPrograma'
    if (-not $script:Programa) { Write-Log 'Sin RutaPrograma en el registro: nada que hacer.' 'WARN'; exit 0 }
    $script:Asi = Join-Path $script:Programa '.asi'
    $script:DatosApp = Join-Path $script:RutaDatos 'data'
    $script:DirAct = Join-Path $script:DatosApp 'actualizacion'

    $estado = Read-Estado
    if ($null -ne $estado) {
        switch ([string]$estado['fase']) {
            'verificando' {
                if (Test-ArranqueOk ([string]$estado['version_nueva'])) {
                    $estado['fase'] = 'confirmada'; Save-Estado $estado
                    Remove-MarcaVerificacion
                    Write-Log "Version $($estado['version_nueva']) confirmada (marca del arranque anterior)."
                } else {
                    Invoke-VueltaAtras $estado 'segundo_arranque'; exit 0
                }
            }
            { $_ -in @('aplicando', 'revirtiendo') } {
                # corte de energia a mitad: se deja el programa anterior
                Invoke-VueltaAtras $estado ("interrumpida_" + [string]$estado['fase']); exit 0
            }
        }
    }

    Assert-RutaDatosSegura $script:DirAct
    $pedido = Read-Json (Join-Path $script:DirAct 'aplicar.json')
    if ($null -eq $pedido) { exit 0 }
    Invoke-Aplicar $pedido
    exit 0
} catch {
    try { Write-Log "Error inesperado: $($_.Exception.Message)" 'ERROR' } catch { }
    try { Start-Arranque } catch { }
    exit 1
}
