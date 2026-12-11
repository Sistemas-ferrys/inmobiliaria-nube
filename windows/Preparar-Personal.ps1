# Separate project: never alters commercial secrets, networks or volumes.
param([int]$Port=8444)
. "$PSScriptRoot\Local-Comun.ps1"
Assert-Docker
if ($Port -lt 1024 -or $Port -gt 65535) { throw 'Puerto no valido.' }
$path = Join-Path $script:ProjectRoot '.env.employee'
if (Test-Path -LiteralPath $path) { Write-Host 'Personal ya configurado. No se sobrescriben secretos.'; exit 0 }
$content = @"
HR_PLATFORM=linux/amd64
HR_HTTPS_PORT=$Port
HR_POSTGRES_PASSWORD=$(Get-RandomHex)
HR_APP_PASSWORD=$(Get-RandomHex)
HR_AUDIT_KEY=$(Get-RandomHex)
HR_SIMULATION=true
HR_COOKIE_SECURE=true
"@
Write-NewPrivateFile -Path $path -Content $content
Write-Host 'Configuracion de Personal creada. Ejecuta Gestionar-Personal.ps1 -Accion Arrancar.'
