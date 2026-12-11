[CmdletBinding()]
param([string]$Ruta,[string]$Proyecto='patrimonio-local',[switch]$Integraciones,[string]$Informe)
. (Join-Path $PSScriptRoot 'Fase6-Comun.ps1')
try {
    Preparar-Ejecutor
    $arguments = @('verify') + @(Argumentos-Instalacion -Ruta $Ruta -Proyecto $Proyecto)
    if ($Integraciones) { $arguments += '--integrations' }
    if ($Informe) { $arguments += @('--report',[IO.Path]::GetFullPath($Informe)) }
    $result = Invocar-Fase6 -Modulo 'updater.phase6_cli' -Argumentos $arguments
    $result | ConvertTo-Json -Depth 14 | Write-Host
    if ($result.ready) { Write-Host 'Diagnóstico interno correcto. Complete las pruebas reales del manual antes de autorizar producción.' }
    else { Write-Host 'Diagnóstico completado con puntos que requieren revisión. No se ha afirmado que esté listo para producción.' -ForegroundColor Yellow }
    Write-Host 'Sin envíos ni cambios de registros externos. No se han migrado ni modificado las bases de datos.'
    if (-not $result.ready) { exit 2 }
    exit 0
} catch { Write-Host $_.Exception.Message -ForegroundColor Red; exit 1 }
