[CmdletBinding()]
param([string]$Python='python',[string]$PostgresBin)
# Run from a COPY of the complete compatible source, with synthetic fixtures only.
$ErrorActionPreference='Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    if (-not (Test-Path -LiteralPath 'cloud/core.py')) { throw 'El parche no es una instalación independiente. Ejecute esta batería en una copia completa actualizada del proyecto.' }
    if ($env:DATABASE_URL -or $env:HR_DATABASE_URL) { throw 'No ejecute pruebas con DATABASE_URL o HR_DATABASE_URL heredadas. Use una consola aislada sin conexiones de producción.' }
    $env:SIMULATION_MODE='true'
    $env:SEND_ENABLED='false'
    $env:EXTERNAL_WRITES_ENABLED='false'
    $env:EXTERNAL_ACTIONS_AUTHORIZED='false'
    if ($PostgresBin) { $env:TEST_POSTGRES_BIN=$PostgresBin }
    & $Python -m pytest -q -rs tests
    if ($LASTEXITCODE -ne 0) { throw 'Han fallado las pruebas de Python.' }
    & node --test tests/phase6/campaign_no_leads.test.mjs
    if ($LASTEXITCODE -ne 0) { throw 'Han fallado las pruebas de campañas de fase 6.' }
    & npm run test:engine
    if ($LASTEXITCODE -ne 0) { throw 'Han fallado las pruebas del motor.' }
    & npm run test:ui
    if ($LASTEXITCODE -ne 0) { throw 'Han fallado las pruebas de interfaz.' }
    Write-Host 'Baterías terminadas. Revise las omisiones; no equivalen a pruebas reales de proveedores o Docker.'
    exit 0
} catch { Write-Host $_.Exception.Message -ForegroundColor Red; exit 1 }
finally { Pop-Location }
