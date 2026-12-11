[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Instalacion,[Parameter(Mandatory=$true)][string]$Destino)
$ErrorActionPreference='Stop'
$python=Join-Path $env:LOCALAPPDATA 'InmobiliariaNube\ActualizadorV3\Scripts\python.exe'
if(-not(Test-Path -LiteralPath $python)){throw 'Ejecuta primero ACTUALIZAR_V3.cmd para preparar el actualizador.'}
Push-Location $PSScriptRoot
try { & $python -m updater.transfer export --installation $Instalacion --output $Destino; if($LASTEXITCODE -ne 0){throw 'Exportación no completada; la fuente se conserva. Consulta el diagnóstico.'} } finally {Pop-Location}
