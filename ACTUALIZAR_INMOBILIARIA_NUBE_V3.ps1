[CmdletBinding()]
param([string]$Instalacion='', [string]$Proyecto='patrimonio-local', [switch]$SoloDiagnostico)
$ErrorActionPreference='Stop'
$raiz=$PSScriptRoot
try {
    if (-not $Instalacion) {
        $propuesta=Join-Path $env:USERPROFILE 'Documents\Ferrys\Inmobiliaria_Nube'
        $entrada=Read-Host "Carpeta instalada (Enter para $propuesta)"
        $Instalacion=if($entrada){$entrada}else{$propuesta}
    }
    $Instalacion=(Resolve-Path -LiteralPath $Instalacion).Path
    if ($Instalacion -eq $raiz) { throw 'Extrae la V3 en una carpeta temporal separada de la instalación.' }
    if (-not (Test-Path -LiteralPath (Join-Path $Instalacion 'compose.local.yaml'))) { throw 'No se reconoce la instalación seleccionada.' }
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw 'No se encuentra Docker Desktop. Inícialo con el motor Linux/WSL2.' }
    $tipo=& docker info --format '{{.OSType}}' 2>$null
    if ($LASTEXITCODE -ne 0 -or $tipo -ne 'linux') { throw 'Docker Desktop no responde con motor Linux/WSL2.' }
    $comando=Get-Command py -ErrorAction SilentlyContinue
    $argumentos=@('-3')
    if (-not $comando) { $comando=Get-Command python -ErrorAction SilentlyContinue; $argumentos=@() }
    if (-not $comando) { throw 'Se necesita Python 3.12 o posterior para el actualizador. La aplicación seguirá utilizando Docker.' }
    & $comando.Source @argumentos -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,12) else 1)'
    if ($LASTEXITCODE -ne 0) { throw 'El actualizador necesita Python 3.12 o posterior. No se ha modificado la aplicación.' }
    $cache=Join-Path $env:LOCALAPPDATA 'InmobiliariaNube\ActualizadorV3'
    $python=Join-Path $cache 'Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        & $comando.Source @argumentos -m venv $cache
        if ($LASTEXITCODE -ne 0) { throw 'No se pudo preparar el entorno aislado del actualizador.' }
    }
    & $python -c 'import cryptography' 2>$null
    if ($LASTEXITCODE -ne 0) {
        & $python -m pip install --disable-pip-version-check -r (Join-Path $raiz 'requirements.updater.lock')
        if ($LASTEXITCODE -ne 0) { throw 'No se pudieron instalar las dependencias del actualizador. No se ha modificado la aplicación.' }
    }
    Push-Location -LiteralPath $raiz
    try {
        Write-Host 'Comprobando instalación sin modificarla...'
        & $python -m updater.cli --installation $Instalacion --project $Proyecto
        if ($LASTEXITCODE -ne 0) { throw 'Diagnóstico crítico fallido. No se aplicará la actualización.' }
        if (-not $SoloDiagnostico) {
            $confirmacion=Read-Host 'Se respaldarán y actualizarán los servicios conservando datos. Escribe ACTUALIZAR para continuar'
            if ($confirmacion -ne 'ACTUALIZAR') { Write-Host 'Cancelado sin modificar la instalación.'; exit 0 }
            & $python -m updater.cli --installation $Instalacion --project $Proyecto --apply
            if ($LASTEXITCODE -ne 0) { throw 'La actualización no ha finalizado. Consulta INFORME.json en Respaldos_Inmobiliaria_Nube; no borres volúmenes ni respaldos.' }
            Write-Host 'Actualización verificada. Revisa las conexiones pendientes en el informe antes de activar módulos nuevos.'
        }
    } finally { Pop-Location }
} catch { Write-Error $_.Exception.Message; exit 1 }
