[CmdletBinding()]
param()
$ErrorActionPreference='Stop'
$root=$PSScriptRoot
if((Test-Path -LiteralPath (Join-Path $root '.env.localdocker')) -or (Test-Path -LiteralPath (Join-Path $root '.env.employee'))){throw 'Hay configuración existente. Utiliza ACTUALIZAR_V3.cmd; no prepares otra instalación.'}
& docker info --format '{{.OSType}}' | Out-Null
if($LASTEXITCODE -ne 0){throw 'Inicia Docker Desktop en modo Linux/WSL2.'}
foreach($project in @('patrimonio-local','patrimonio-personal')){
 $ids=& docker ps -aq --filter "label=com.docker.compose.project=$project"
 if($LASTEXITCODE -ne 0 -or $ids){throw "El proyecto $project ya existe; usa el actualizador sobre su carpeta real."}
}
& (Join-Path $root 'windows\Instalar-Local.ps1')
if($LASTEXITCODE -ne 0){throw 'No terminó la preparación local.'}
Copy-Item -LiteralPath (Join-Path $root '.env.v3.example') -Destination (Join-Path $root '.env.v3')
& (Join-Path $root 'windows\Preparar-Personal.ps1')
& (Join-Path $root 'windows\Arrancar-Local.ps1')
Write-Host 'Aplicación local preparada en simulación. Personal se arranca con Gestionar-Personal.ps1. Configura usuarios antes de dar acceso.'
