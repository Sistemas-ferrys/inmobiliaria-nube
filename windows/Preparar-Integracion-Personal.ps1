# Private configuration only. No Odoo request and no change to existing secrets.
[CmdletBinding()]
param()
. "$PSScriptRoot\Local-Comun.ps1"
$destination = Join-Path $script:ProjectRoot '.env.employee.integration'
if (Test-Path -LiteralPath $destination) { Write-Host 'La integracion ya tiene configuracion; no se sobrescribe.'; exit 0 }
$template = Join-Path $script:ProjectRoot '.env.employee.integration.example'
Write-NewPrivateFile -Path $destination -Content ([IO.File]::ReadAllText($template))
Write-Host 'Archivo privado creado. Las lecturas, escrituras y acciones externas siguen bloqueadas.'
Write-Host 'Consulta GUIA_TECNICA_20261117.md antes de autorizar una conexion real.'
