# F1: comprobación local de solo lectura, sin secretos ni cambios del sistema.
$ErrorActionPreference = 'Stop'
try {
    if (-not [Environment]::Is64BitOperatingSystem) { throw 'Se necesita Windows de 64 bits.' }
    $os = Get-CimInstance Win32_OperatingSystem
    $cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
    $ram = [math]::Round(($os.TotalVisibleMemorySize / 1MB), 1)
    $root = Split-Path $PSScriptRoot -Parent
    $folder = Join-Path $root 'var\local'
    New-Item -ItemType Directory -Force -Path $folder | Out-Null
    $python = Get-Command py.exe, python.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    $node = Get-Command node.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    $report = [ordered]@{
        fase = 'F1_PREPARACION'; windows = $os.Caption; version = $os.Version
        arquitectura = 'x64'; procesador = $cpu.Name; ram_gb = $ram
        cumple_ram_worker = ($ram -ge 8); python_detectado = [bool]$python
        node_detectado = [bool]$node; instalar_en_ssd = $true
        soporte_de_seguridad_windows = 'Verificar actualizaciones/soporte del sistema antes de usar datos reales'
        agente_hibrido = 'PENDIENTE F3: esta comprobacion no instala ni inicia un bot'
        gpu_necesaria = $false; modelos_ia_grandes_locales = $false
    }
    $report | ConvertTo-Json -Depth 4 | Set-Content -Encoding UTF8 (Join-Path $folder 'comprobacion-pc.json')
    $report | Format-List
    Write-Host 'Informe guardado en var\local. No incluye numero de producto, identificador del dispositivo ni credenciales.'
} catch { Write-Host ('No se pudo completar: ' + $_.Exception.Message); exit 1 }
