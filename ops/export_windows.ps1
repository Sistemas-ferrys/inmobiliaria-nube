[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Instalacion,[Parameter(Mandatory=$true)][string]$Destino)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    & python -m updater.transfer export --installation $Instalacion --output $Destino
    if($LASTEXITCODE -ne 0){throw 'Exportación no completada; conservar la instalación original y revisar el diagnóstico.'}
    Write-Host 'Exportación cifrada preparada. No subir recovery.key al repositorio ni al ZIP público.'
} finally {Pop-Location}
