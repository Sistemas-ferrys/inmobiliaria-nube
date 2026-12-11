[CmdletBinding()]
param([ValidatePattern('^[a-z0-9][a-z0-9_-]{2,50}$')][string]$ProjectName='patrimonio-local', [ValidateRange(1024,65535)][int]$HttpsPort=8443)
. "$PSScriptRoot\Local-Comun.ps1"
Assert-Docker
$files = @('.env.localdocker','.env.local.private','connections.local.cloud.json','connections.local.private.json')
$existing = @($files | Where-Object { Test-Path -LiteralPath (Join-Path $script:ProjectRoot $_) })
if ($existing.Count -eq $files.Count) {
    Assert-LocalConfiguration
    Write-Host 'La configuracion local ya existe. Se conserva sin cambiar claves ni datos.'
    return
}
if ($existing.Count -gt 0) { throw 'Hay una configuracion local incompleta. Se conserva; no se regeneran claves. Revisa los archivos con el tecnico.' }
$template = [IO.File]::ReadAllText((Join-Path $script:ProjectRoot '.env.localdocker.example'))
$values = @{
    COMPOSE_PROJECT_NAME=$ProjectName; LOCAL_HTTPS_PORT=[string]$HttpsPort; APP_DOMAIN=('localhost:'+$HttpsPort)
    POSTGRES_PASSWORD=(Get-RandomHex 24); PG_INGRESS_PASSWORD=(Get-RandomHex 24)
    PG_RECEIVER_PASSWORD=(Get-RandomHex 24); PG_ADMIN_PASSWORD=(Get-RandomHex 24); PG_PRIVATE_PASSWORD=(Get-RandomHex 24)
    PANEL_PASSWORD=(Get-RandomHex 24); SESSION_SECRET=(Get-RandomHex 32)
    INTEGRATION_MASTER_KEY=(Get-RandomBase64); BACKUP_KEY=(Get-RandomBase64)
}
foreach ($key in $values.Keys) { $template = [regex]::Replace($template,('(?m)^'+[regex]::Escape($key)+'=.*$'),($key+'='+$values[$key])) }
$private = [IO.File]::ReadAllText((Join-Path $script:ProjectRoot '.env.local.private.example'))
$private = [regex]::Replace($private,'(?m)^INTEGRATION_MASTER_KEY=.*$',('INTEGRATION_MASTER_KEY='+(Get-RandomBase64)))
$private = [regex]::Replace($private,'(?m)^BOT_ADMIN_SECRET=.*$',('BOT_ADMIN_SECRET='+(Get-RandomHex 32)))
$cfg = [ordered]@{ public_url=('https://localhost:'+$HttpsPort); companies=@(1); senders=@(); inboxes=@(); portal_routes=@{} }
Write-NewPrivateFile (Join-Path $script:ProjectRoot '.env.localdocker') $template
Write-NewPrivateFile (Join-Path $script:ProjectRoot '.env.local.private') $private
Write-NewPrivateFile (Join-Path $script:ProjectRoot 'connections.local.cloud.json') ($cfg | ConvertTo-Json -Depth 8)
Write-NewPrivateFile (Join-Path $script:ProjectRoot 'connections.local.private.json') ($cfg | ConvertTo-Json -Depth 8)
New-Item -ItemType Directory -Force -Path (Join-Path $script:ProjectRoot 'var\local') | Out-Null
Assert-LocalConfiguration
Write-Host 'Preparado. No se han instalado otro Ollama, enviado mensajes ni cambiado Odoo.'
Write-Host 'Siguiente: windows\Arrancar-Local.ps1. Las claves estan solo en los archivos locales protegidos.'
