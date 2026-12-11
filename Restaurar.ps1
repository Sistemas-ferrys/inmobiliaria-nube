[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Respaldo,[string]$Ruta,[string]$Proyecto='patrimonio-local',[ValidateSet('Codigo','Aislada')][string]$Modo='Codigo',[switch]$ConfiguracionAnterior)
. (Join-Path $PSScriptRoot 'Fase6-Comun.ps1')
try {
    Preparar-Ejecutor
    if (-not $Ruta) {
        $located = Invocar-Fase6 -Modulo 'updater.phase6_cli' -Argumentos @('locate','--project',$Proyecto)
        $Ruta = $located.installation
    }
    Write-Host 'Codigo: recupera código e imágenes anteriores y conserva la base de datos ACTUAL y su configuración.'
    Write-Host 'Aislada: restaura las bases antiguas en contenedores nuevos sin red ni puertos; nunca reemplaza producción.'
    Write-Host 'Si hay configuración diferente, no se sobrescribe: requiere conciliación. Tampoco se importan bases antiguas sobre datos nuevos.' -ForegroundColor Yellow
    $answer = Read-Host 'Con autorización para esta recuperación escriba RESTAURAR'
    if ($answer -cne 'RESTAURAR') { Write-Host 'Cancelado.'; exit 0 }
    $modeValue = if ($Modo -eq 'Aislada') { 'isolated' } else { 'code' }
    $arguments = @('--backup',[IO.Path]::GetFullPath($Respaldo),'--installation',[IO.Path]::GetFullPath($Ruta),'--mode',$modeValue,'--confirm')
    if ($ConfiguracionAnterior) { $arguments += '--configuration' }
    $result = Invocar-Fase6 -Modulo 'updater.phase6_recovery' -Argumentos $arguments
    $result | ConvertTo-Json -Depth 14 | Write-Host
    Write-Host 'Recuperación verificada según el modo indicado. La base de datos de producción no se ha sustituido.'
    exit 0
} catch { Write-Host $_.Exception.Message -ForegroundColor Red; exit 1 }
