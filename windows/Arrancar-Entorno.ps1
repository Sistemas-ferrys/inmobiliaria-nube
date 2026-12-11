# Keeps both existing Compose projects and their named volumes.
[CmdletBinding()]
param([switch]$IntegracionOdoo)
$ErrorActionPreference = 'Stop'
& "$PSScriptRoot\Arrancar-Local.ps1"
if (-not $?) { throw 'No se ha completado el arranque comercial.' }
$root = Split-Path $PSScriptRoot -Parent
if (Test-Path -LiteralPath (Join-Path $root '.env.employee')) {
    & "$PSScriptRoot\Gestionar-Personal.ps1" -Accion Arrancar -IntegracionOdoo:$IntegracionOdoo
    if (-not $?) { throw 'Revisa el arranque de Personal.' }
    Write-Host 'Personal: https://localhost:8444 (o el HR_HTTPS_PORT ya configurado).'
} else {
    Write-Host 'Personal no esta configurado; no se han creado secretos ni volumenes de Personal.'
    Write-Host 'Para anadirlo, sigue LEEME_20261117.md.'
}
