# Solo prepara carpetas y copia una plantilla. No instala software ni toca Odoo.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$target = Join-Path $root '.env.local'
if (Test-Path $target) { throw '.env.local ya existe; se conserva.' }
Copy-Item (Join-Path $root '.env.local.example') $target
New-Item -ItemType Directory -Force -Path (Join-Path $root 'var\local') | Out-Null
Write-Host 'Plantilla local creada. Guardala en el SSD y protegela con los permisos de tu usuario.'
Write-Host 'F1 no requiere rellenar claves reales todavia. No copies .env.local al VPS.'
