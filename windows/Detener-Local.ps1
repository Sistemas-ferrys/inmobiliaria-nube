[CmdletBinding()]
param()
. "$PSScriptRoot\Local-Comun.ps1"
Assert-Docker
Assert-LocalConfiguration
Invoke-LocalCompose -Arguments @('stop')
Write-Host 'Servicios locales detenidos. Los volumenes, bases de datos y claves se conservan.'
