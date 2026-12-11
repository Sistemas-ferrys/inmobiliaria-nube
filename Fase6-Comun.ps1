# Compatible with Windows PowerShell 5.1 and PowerShell 7. Saved as UTF-8 BOM.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$script:RaizPaquete = $PSScriptRoot
function Comprobar-Paquete {
    $manifestPath = Join-Path $script:RaizPaquete 'V3_RELEASE.json'
    $manifest = ([IO.File]::ReadAllText($manifestPath) | ConvertFrom-Json)
    if ($manifest.version -ne '3.0.0' -or $manifest.phase -ne 6) { throw 'El paquete no corresponde a la fase 6.' }
    foreach ($entry in $manifest.files.PSObject.Properties) {
        $relative = $entry.Name
        if ([IO.Path]::IsPathRooted($relative) -or $relative -match '(^|/)\.\.(/|$)' -or $relative.Contains('\')) { throw 'Ruta insegura en el manifiesto.' }
        $file = Join-Path $script:RaizPaquete $relative
        if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Falta un archivo del paquete: $relative" }
        if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant() -ne $entry.Value) { throw "Archivo modificado o incompleto: $relative" }
    }
}
function Preparar-Ejecutor {
    Comprobar-Paquete
    & docker version --format '{{.Server.Os}}' 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Docker Desktop no responde. Inicie Docker con contenedores Linux y vuelva a intentarlo.' }
    $basePython = $null
    $baseArgs = @()
    foreach ($candidate in @(@('py','-3.12'), @('py','-3'), @('python'))) {
        if (-not (Get-Command $candidate[0] -ErrorAction SilentlyContinue)) { continue }
        $candidateArgs = @($candidate | Select-Object -Skip 1)
        $probeArgs = @($candidateArgs) + @('-c','import sys; sys.exit(0 if sys.version_info >= (3,12) else 1)')
        $program = $candidate[0]
        $ErrorActionPreference = 'Continue'
        & $program @probeArgs 2>$null | Out-Null
        $probeCode = $LASTEXITCODE
        $ErrorActionPreference = 'Stop'
        if ($probeCode -eq 0) { $basePython = $candidate[0]; $baseArgs = $candidateArgs; break }
    }
    if (-not $basePython) { throw 'Se requiere Python 3.12 o posterior en Windows (comando py o python). No se ha modificado la instalación.' }
    $venv = Join-Path $env:LOCALAPPDATA 'InmobiliariaNubeFase6python'
    $script:Ejecutor = Join-Path $venv 'Scriptspython.exe'
    if (-not (Test-Path -LiteralPath $script:Ejecutor)) {
        $createArgs = @($baseArgs) + @('-m','venv',$venv)
        & $basePython @createArgs
        if ($LASTEXITCODE -ne 0) { throw 'No se pudo preparar el ejecutor aislado.' }
    }
    $ErrorActionPreference = 'Continue'
    & $script:Ejecutor -c 'import cryptography; assert cryptography.__version__ == ''50.0.2''' 2>$null | Out-Null
    $dependencyCode = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($dependencyCode -ne 0) {
        Write-Host 'Preparando dependencia del actualizador (no modifica Python ni los contenedores existentes)...'
        & $script:Ejecutor -m pip --disable-pip-version-check install -r (Join-Path $script:RaizPaquete 'requirements.updater.lock')
        if ($LASTEXITCODE -ne 0) { throw 'No se pudo obtener cryptography. Se requiere acceso a PyPI o una instalación previa en el ejecutor aislado.' }
    }
}
function Invocar-Fase6 {
    param([string]$Modulo, [string[]]$Argumentos)
    Push-Location -LiteralPath $script:RaizPaquete
    $oldUtf8 = $env:PYTHONUTF8
    try {
        $env:PYTHONUTF8 = '1'
        if ($Modulo -eq 'updater.phase6_cli' -and -not ($Argumentos -contains '--report')) {
            $logDirectory = Join-Path $env:LOCALAPPDATA 'InmobiliariaNube\Fase6\registros'
            & $script:Ejecutor -c 'from updater.engine import private_dir; import sys; private_dir(sys.argv[1])' $logDirectory 2>$null | Out-Null
            if ($LASTEXITCODE -ne 0) { throw 'No se pudo proteger el directorio de registros; no se inicia la operación.' }
            $logPath = Join-Path $logDirectory ((Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [Guid]::NewGuid().ToString('N') + '.json')
            $Argumentos = @($Argumentos) + @('--report',$logPath)
            Write-Host "Registro de esta operación: $logPath"
        }
        $output = @(& $script:Ejecutor -m $Modulo @Argumentos 2>$null)
        $code = $LASTEXITCODE
        $text = [string]::Join("`n", [string[]]$output)
        try { $parsed = $text | ConvertFrom-Json } catch { throw 'El diagnóstico no ha devuelto JSON válido. No se afirma que la operación haya terminado.' }
        if ($code -ne 0) {
            Write-Host $text -ForegroundColor Red
            throw 'La operación no terminó correctamente. Consulte el informe indicado; no repita ni cambie la base de datos a ciegas.'
        }
        return $parsed
    } finally { $env:PYTHONUTF8 = $oldUtf8; Pop-Location }
}
function Argumentos-Instalacion {
    param([string]$Ruta,[string]$Proyecto)
    $selection = @('--project',$Proyecto)
    if ($Ruta) { $selection += @('--installation',[IO.Path]::GetFullPath($Ruta)) }
    return $selection
}
