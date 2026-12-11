[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Proyecto,[Parameter(Mandatory=$true)][string]$Configuracion)
$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
 & python -m ops.release .
 if($LASTEXITCODE -ne 0){throw 'Paquete alterado o incompleto. No se aplica nada.'}
 & railway --version
 if($LASTEXITCODE -ne 0){throw 'Instala Railway CLI y ejecuta railway login y railway link según el manual.'}
 Write-Host 'Se reutilizarán las variables del archivo privado. No se publicarán dominios ni se activarán envíos.'
 $answer=Read-Host 'Comprueba el ID de proyecto. Escribe APLICAR para guardar variables sin desplegar'
 if($answer -cne 'APLICAR'){Write-Host 'Cancelado. Sin cambios.';exit 0}
 & python -m ops.apply_variables $Configuracion --confirm-project $Proyecto
 if($LASTEXITCODE -ne 0){throw 'No se completó la configuración. No desplegar hasta revisar.'}
 Write-Host 'Variables guardadas. Sigue el orden mantenimiento -> migración -> aplicaciones del manual.'
} finally {Pop-Location}
