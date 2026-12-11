[CmdletBinding()]
param([switch]$ConIA)
. "$PSScriptRoot\Local-Comun.ps1"
Assert-Docker
Assert-LocalConfiguration
Invoke-LocalCompose -Arguments @('run','--rm','--no-deps','-T','private-worker','python','-m','cloud.local_demo','--run')
if ($ConIA) { Invoke-LocalCompose -Arguments @('run','--rm','--no-deps','-T','private-worker','python','-m','cloud.local_model_check','--run') }
Write-Host 'Prueba con datos ficticios completada. Consulta los estados simulados del panel.'
