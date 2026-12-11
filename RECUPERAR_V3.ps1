[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Instalacion,[Parameter(Mandatory=$true)][string]$Respaldo)
$ErrorActionPreference='Stop'
$python=Join-Path $env:LOCALAPPDATA 'InmobiliariaNube\ActualizadorV3\Scripts\python.exe'
if(-not(Test-Path -LiteralPath $python)){throw 'No se encuentra el entorno del actualizador.'}
$confirmacion=Read-Host 'Se recuperarán código e imágenes anteriores conservando los datos actuales. Escribe RECUPERAR'
if($confirmacion -ne 'RECUPERAR'){Write-Host 'Cancelado.';exit 0}
Push-Location $PSScriptRoot
try{& $python -m updater.recover --installation $Instalacion --backup $Respaldo --confirm-code-rollback;if($LASTEXITCODE -ne 0){throw 'Recuperación no verificada; conserva todos los respaldos.'}}finally{Pop-Location}
