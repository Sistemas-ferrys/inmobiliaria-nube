param([string]$Destination)
. "$PSScriptRoot\Local-Comun.ps1"
Assert-Docker
Push-Location $script:ProjectRoot
$temp = Join-Path $script:ProjectRoot ('.hr-backup-' + [Guid]::NewGuid().ToString('N'))
$running = $false
$syncRunning = $false
$reviewRunning = $false
try {
    if (-not $Destination) { $Destination = Join-Path $script:ProjectRoot ('backups-personal\personal-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.ppbackup') }
    $Destination = [IO.Path]::GetFullPath($Destination)
    if (Test-Path -LiteralPath $Destination) { throw 'No se sobrescribe una copia existente.' }
    $null = New-Item -ItemType Directory -Path (Split-Path $Destination -Parent) -Force
    Protect-PrivateDirectory -Path (Split-Path $Destination -Parent)
    $null = New-Item -ItemType Directory -Path $temp
    Protect-PrivateDirectory -Path $temp
    $compose = @('compose','--project-name','patrimonio-personal','--env-file','.env.employee','-f','compose.employee.yaml')
    $integration = Join-Path $script:ProjectRoot '.env.employee.integration'
    if (Test-Path -LiteralPath $integration) { $compose += @('-f','compose.employee.odoo.yaml','--profile','odoo') }
    $names = & docker.exe @compose ps --status running --services
    if ($LASTEXITCODE -ne 0) { throw 'No se puede consultar el entorno Personal.' }
    $running = $names -contains 'employee'
    $reviewRunning = $names -contains 'hr-review'
    if ($reviewRunning) { & docker.exe @compose stop hr-review; if ($LASTEXITCODE -ne 0) { throw 'No se pudo detener la revision de horas.' } }
    $syncRunning = $names -contains 'hr-sync'
    if ($syncRunning) { & docker.exe @compose stop hr-sync; if ($LASTEXITCODE -ne 0) { throw 'No se pudo detener la sincronizacion HR.' } }
    if ($running) { & docker.exe @compose stop employee; if ($LASTEXITCODE -ne 0) { throw 'No se pudo detener el escritor Personal.' } }
    Copy-Item -LiteralPath (Join-Path $script:ProjectRoot '.env.employee') -Destination (Join-Path $temp '.env.employee')
    if (Test-Path -LiteralPath $integration) { Copy-Item -LiteralPath $integration -Destination (Join-Path $temp '.env.employee.integration') }
    $start = New-Object Diagnostics.ProcessStartInfo
    $start.FileName = (Get-Command docker.exe).Source
    $start.WorkingDirectory = $script:ProjectRoot
    $start.UseShellExecute = $false; $start.RedirectStandardOutput = $true; $start.RedirectStandardError = $true
    $args = $compose + @('exec','-T','hr-db','pg_dump','-U','hr_maintenance','-d','jornada','-Fc')
    $start.Arguments = (($args | ForEach-Object { Convert-NativeArgument $_ }) -join ' ')
    $process = New-Object Diagnostics.Process; $process.StartInfo = $start
    $file = New-Object IO.FileStream((Join-Path $temp 'jornada.dump'),[IO.FileMode]::CreateNew)
    try { $null=$process.Start(); $err=$process.StandardError.ReadToEndAsync(); $process.StandardOutput.BaseStream.CopyTo($file);$process.WaitForExit();$null=$err.GetAwaiter().GetResult();if($process.ExitCode -ne 0){throw 'Fallo de pg_dump; no se publica la copia.'} } finally { $file.Dispose();$process.Dispose() }
    $keyPath = Join-Path $script:ProjectRoot '.personal-backup.key'
    if (-not (Test-Path -LiteralPath $keyPath)) { Write-NewPrivateFile -Path $keyPath -Content (Get-RandomBase64) }
    $oldKey = $env:BACKUP_KEY
    try {
        $env:BACKUP_KEY = [IO.File]::ReadAllText($keyPath).Trim()
        & docker.exe @compose run --rm --no-deps -e BACKUP_KEY -v "${temp}:/backup" hr-migrate python -m employee.backup pack /backup /backup/personal.ppbackup
        if ($LASTEXITCODE -ne 0) { throw 'No se pudo cifrar la copia.' }
    } finally { $env:BACKUP_KEY = $oldKey }
    Move-Item -LiteralPath (Join-Path $temp 'personal.ppbackup') -Destination $Destination
    Write-Host 'Copia Personal cifrada creada. Conserva .personal-backup.key fuera del equipo y separada de la copia.'
} finally {
    if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Recurse -Force }
    if ($running) { & docker.exe @compose start employee | Out-Null }
    if ($syncRunning) { & docker.exe @compose start hr-sync | Out-Null }
    if ($reviewRunning) { & docker.exe @compose start hr-review | Out-Null }
    Pop-Location
}
