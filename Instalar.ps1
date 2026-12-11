[CmdletBinding()]
param([string]$Ruta, [string]$Proyecto='patrimonio-local', [string]$Respaldos, [switch]$SoloDiagnostico, [switch]$Integraciones)
. (Join-Path $PSScriptRoot 'Fase6-Comun.ps1')
try {
    Preparar-Ejecutor
    $selection = @(Argumentos-Instalacion -Ruta $Ruta -Proyecto $Proyecto)
    $plan = Invocar-Fase6 -Modulo 'updater.phase6_cli' -Argumentos (@('plan') + $selection)
    Write-Host "Instalación detectada: $($plan.installation)"
    Write-Host "Proyecto: $($plan.project). Versión registrada: $($plan.previous_release.version). Destino: V3 / fase 6."
    Write-Host 'Servicios afectados:'
    $plan.affected_services | ConvertTo-Json -Depth 6 | Write-Host
    Write-Host 'Compose y entorno detectados, en su orden efectivo:'
    $plan.compose_effective | ConvertTo-Json -Depth 6 | Write-Host
    Write-Host 'Se conservarán los archivos de entorno, credenciales, Compose, redes, puertos y volúmenes.'
    Write-Host 'Se respaldarán código, configuración, PostgreSQL, volúmenes auxiliares e imágenes antes de copiar archivos.'
    Write-Host 'Se conservarán las activaciones existentes; no se habilitan módulos nuevos.'
    if ($SoloDiagnostico) { Write-Host 'Diagnóstico previo terminado. No se ha instalado el parche.'; exit 0 }
    Write-Host 'La conservación de los permisos de envío existentes puede reanudar emisores que YA estaban activos.' -ForegroundColor Yellow
    $answer = Read-Host 'Con autorización para actualizar esta instalación, escriba INSTALAR; cualquier otra respuesta cancela'
    if ($answer -cne 'INSTALAR') { Write-Host 'Cancelado. Instalación conservada.'; exit 0 }
    $arguments = @('install') + $selection
    if ($Respaldos) { $arguments += @('--backup-directory',[IO.Path]::GetFullPath($Respaldos)) }
    if ($Integraciones) { $arguments += '--integrations' }
    $result = Invocar-Fase6 -Modulo 'updater.phase6_cli' -Argumentos $arguments
    $result | ConvertTo-Json -Depth 14 | Write-Host
    Write-Host "Actualización aplicada. Informe y respaldo protegido: $($result.backup)"
    if (-not $result.operational_validation_complete) {
        Write-Host 'QUEDAN VALIDACIONES PENDIENTES: revise puertos, certificados y servicios indicados en el informe. No equivale a validación de producción.' -ForegroundColor Yellow
    }
    if (-not $result.real_connections_tested) { Write-Host 'No se han comprobado las conexiones externas. Use Verificar.ps1 -Integraciones para consultas de lectura.' }
    exit 0
} catch { Write-Host $_.Exception.Message -ForegroundColor Red; exit 1 }
