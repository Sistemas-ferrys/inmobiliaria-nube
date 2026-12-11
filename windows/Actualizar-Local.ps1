[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$PackagePath,
    [Parameter(Mandatory=$true)][string]$BackupPath,
    [string]$PersonalBackupPath,
    [ValidatePattern('^[A-Fa-f0-9]{64}$')][string]$ExpectedSha256
)
. "$PSScriptRoot\Local-Comun.ps1"
Assert-Docker
Assert-LocalConfiguration
$package = (Resolve-Path -LiteralPath $PackagePath).Path
$backup = Get-Item -LiteralPath $BackupPath
if ($backup.PSIsContainer -or $backup.Length -lt 100 -or $backup.Extension -ne '.ppbackup') { throw 'Indica una copia cifrada .ppbackup completa creada antes de actualizar.' }
if ($backup.LastWriteTimeUtc -lt [DateTime]::UtcNow.AddDays(-1)) { throw 'La copia indicada tiene mas de 24 horas. Crea una copia nueva y verifica su restauracion antes de actualizar.' }
if (Test-Path -LiteralPath (Join-Path $script:ProjectRoot '.env.employee')) {
    if (-not $PersonalBackupPath) { throw 'Personal ya existe. Crea tambien su copia con Copia-Personal.ps1 e indica -PersonalBackupPath.' }
    $personalBackup = Get-Item -LiteralPath $PersonalBackupPath
    if ($personalBackup.PSIsContainer -or $personalBackup.Length -lt 100 -or $personalBackup.Extension -ne '.ppbackup' -or $personalBackup.LastWriteTimeUtc -lt [DateTime]::UtcNow.AddDays(-1)) { throw 'La copia de Personal no es reciente o no es valida.' }
}
$hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $package).Hash
if ($ExpectedSha256 -and $ExpectedSha256 -ne $hash) { throw 'El SHA-256 del ZIP no coincide. No se cambia nada.' }
Write-Host ('SHA-256 del paquete: '+$hash)
Write-Host 'La presencia de la copia no demuestra su restauracion; esa verificacion corresponde al tecnico.'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$temp = Join-Path ([IO.Path]::GetTempPath()) ('Patrimonio-update-'+[Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $temp | Out-Null
try {
    $zip = [IO.Compression.ZipFile]::OpenRead($package)
    try {
        foreach ($entry in $zip.Entries) {
            $target = [IO.Path]::GetFullPath((Join-Path $temp ($entry.FullName.Replace('/','\'))))
            if (-not $target.StartsWith(($temp+'\'),[StringComparison]::OrdinalIgnoreCase)) { throw 'El ZIP tiene una ruta insegura.' }
            $kind = (($entry.ExternalAttributes -shr 16) -band 61440)
            if ($kind -eq 40960) { throw 'El ZIP contiene enlaces no permitidos.' }
        }
    } finally { $zip.Dispose() }
    [IO.Compression.ZipFile]::ExtractToDirectory($package,$temp)
    $candidates = @()
    if (Test-Path -LiteralPath (Join-Path $temp 'compose.local.yaml')) { $candidates += $temp }
    foreach ($dir in Get-ChildItem -LiteralPath $temp -Directory) {
        if (Test-Path -LiteralPath (Join-Path $dir.FullName 'compose.local.yaml')) { $candidates += $dir.FullName }
    }
    if ($candidates.Count -ne 1) { throw 'El ZIP debe contener una unica raiz con compose.local.yaml.' }
    $source = $candidates[0]
    $incoming = @(Get-ChildItem -LiteralPath $source -Recurse -File)
    foreach ($item in $incoming) {
        $name = $item.Name
        if (($name.StartsWith('.env') -and -not $name.EndsWith('.example')) -or ($name -like 'connections*.json')) {
            throw 'El paquete incluye secretos/configuracion privada. No se aplica.'
        }
        $relative = $item.FullName.Substring($source.Length).TrimStart('\','/')
        if ($relative -match '^(?:var|data|backups[^\\/]*|node_modules|\.git|venv|\.venv)[\\/]' -or $item.Extension -in @('.enc','.ppbackup','.sqlite','.sqlite3','.key','.eml')) { throw 'El ZIP incluye datos o secretos locales. No se cambia nada.' }
    }
    # Save the current source tree, never copy private files into the code archive.
    $stamp = [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ')
    $codeBackup = Join-Path $script:ProjectRoot ('var\local\codigo-anterior-'+$stamp)
    New-Item -ItemType Directory -Path $codeBackup | Out-Null
    Invoke-LocalCompose -Arguments @('stop')
    if (Test-Path -LiteralPath (Join-Path $script:ProjectRoot '.env.employee')) {
        $personalCompose = @('compose','--project-name','patrimonio-personal','--env-file','.env.employee','-f','compose.employee.yaml')
        if (Test-Path -LiteralPath (Join-Path $script:ProjectRoot '.env.employee.integration')) { $personalCompose += @('-f','compose.employee.odoo.yaml','--profile','odoo') }
        Push-Location $script:ProjectRoot
        try { & docker.exe @personalCompose stop; if ($LASTEXITCODE -ne 0) { throw 'No se pudo detener Personal; no se sustituye su codigo.' } } finally { Pop-Location }
    }
    foreach ($item in $incoming) {
        $relative = $item.FullName.Substring($source.Length).TrimStart('\','/')
        $destination = Join-Path $script:ProjectRoot $relative
        if (Test-Path -LiteralPath $destination -PathType Leaf) {
            $previous = Join-Path $codeBackup $relative
            New-Item -ItemType Directory -Force -Path (Split-Path $previous -Parent) | Out-Null
            Copy-Item -LiteralPath $destination -Destination $previous
        }
        New-Item -ItemType Directory -Force -Path (Split-Path $destination -Parent) | Out-Null
        Copy-Item -LiteralPath $item.FullName -Destination $destination -Force
    }
    Assert-LocalConfiguration
    Write-Host 'Codigo actualizado y servicios detenidos; no se han borrado volumenes ni cambiado claves.'
    Write-Host 'Revisa CHANGELOG_AUDITORIA.md y las migraciones antes de ejecutar Arrancar-Local.ps1.'
    Write-Host ('Codigo anterior: '+$codeBackup)
} finally {
    if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Recurse -Force }
}
