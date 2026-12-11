# Instala únicamente el buscador conversacional del piloto, con copias de seguridad.
# Ejecutar desde la carpeta extraída del parche, con el proyecto como directorio actual.
param([string]$Proyecto = (Get-Location).Path)
$ErrorActionPreference = 'Stop'
if (-not (Test-Path (Join-Path $Proyecto 'compose.telegram-pilot.yaml'))) {
    throw 'No se ha encontrado compose.telegram-pilot.yaml. Abre PowerShell en Inmobiliaria_Nube antes de ejecutar este instalador.'
}
$files = @(
    'cloud\telegram_pilot.py',
    'cloud\telegram_search.py',
    'local-reference\engine\telegram-catalog.mjs',
    'tests\test_telegram_free_search.py'
)
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
foreach ($relative in $files) {
    $source = Join-Path $PSScriptRoot $relative
    $destination = Join-Path $Proyecto $relative
    if (-not (Test-Path $source)) { throw "Falta archivo del parche: $relative" }
    $parent = Split-Path -Parent $destination
    if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
    if (Test-Path $destination) {
        Copy-Item -LiteralPath $destination -Destination "$destination.bak-$stamp" -ErrorAction Stop
    }
    Copy-Item -LiteralPath $source -Destination $destination -Force -ErrorAction Stop
    Write-Host "Actualizado: $relative"
}
Write-Host 'Parche instalado. No se han cambiado bot.mjs, safe_http.py, Odoo, Asana ni los archivos .env.'
Write-Host 'Reconstruye solo el piloto: docker compose @dc up -d --build telegram-pilot'
