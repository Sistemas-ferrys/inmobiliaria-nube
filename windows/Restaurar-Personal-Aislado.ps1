# Creates only a new recovery project. Never drops/restores the running database.
param([Parameter(Mandatory=$true)][string]$Backup,[string]$KeyFile,[int]$Port=8445)
. "$PSScriptRoot\Local-Comun.ps1"
Assert-Docker
$Backup = [IO.Path]::GetFullPath($Backup)
if (-not (Test-Path -LiteralPath $Backup -PathType Leaf)) { throw 'No se encuentra la copia.' }
if (-not $KeyFile) { $KeyFile = Join-Path $script:ProjectRoot '.personal-backup.key' }
if (-not (Test-Path -LiteralPath $KeyFile -PathType Leaf)) { throw 'Falta la clave separada de la copia.' }
if ($Port -lt 1024 -or $Port -gt 65535 -or $Port -eq 8444) { throw 'Usa un puerto distinto del entorno actual.' }
$identifier = [Guid]::NewGuid().ToString('N').Substring(0,12)
$project = 'personal-recuperacion-' + $identifier
$folder = Join-Path $script:ProjectRoot ('var\' + $project)
$null = New-Item -ItemType Directory -Path $folder
Protect-PrivateDirectory -Path $folder
$oldKey = $env:BACKUP_KEY
Push-Location $script:ProjectRoot
try {
    $env:BACKUP_KEY = [IO.File]::ReadAllText($KeyFile).Trim()
    Copy-Item -LiteralPath $Backup -Destination (Join-Path $folder 'source.ppbackup')
    $original = @('compose','--project-name','patrimonio-personal','--env-file','.env.employee','-f','compose.employee.yaml')
    & docker.exe @original run --rm --no-deps -e BACKUP_KEY -v "${folder}:/restore-work" hr-migrate python -m employee.backup unpack /restore-work/source.ppbackup /restore-work/plain
    if ($LASTEXITCODE -ne 0) { throw 'No se ha podido autenticar y validar la copia.' }
    $plain = Join-Path $folder 'plain'
    $recoveryEnv = Join-Path $plain '.env.employee'
    $lines = @([IO.File]::ReadAllLines($recoveryEnv) | Where-Object { $_ -notmatch '^(HR_HTTPS_PORT|HR_SIMULATION)=' })
    $lines += @("HR_HTTPS_PORT=$Port",'HR_SIMULATION=true')
    [IO.File]::WriteAllLines($recoveryEnv,$lines,(New-Object Text.UTF8Encoding($false)))
    $recovery = @('compose','--project-name',$project,'--env-file',$recoveryEnv,'-f','compose.employee.yaml')
    & docker.exe @recovery up -d hr-db
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo arrancar la base de recuperacion.' }
    $ready = $false
    for($i=0;$i -lt 30;$i++) {
        & docker.exe @recovery exec -T hr-db pg_isready -U hr_maintenance -d jornada *> $null
        if($LASTEXITCODE -eq 0){$ready=$true;break}
        Start-Sleep -Seconds 2
    }
    if (-not $ready) { throw 'Base de recuperacion no disponible.' }
    & docker.exe @recovery cp (Join-Path $plain 'jornada.dump') hr-db:/tmp/jornada.dump
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo copiar el dump a recuperacion.' }
    & docker.exe @recovery exec -T hr-db pg_restore -U hr_maintenance -d jornada --single-transaction --no-owner --no-acl /tmp/jornada.dump
    if ($LASTEXITCODE -ne 0) { throw 'Restauracion no completada. El entorno original no ha cambiado.' }
    & docker.exe @recovery run --rm hr-migrate
    if ($LASTEXITCODE -ne 0) { throw 'Revisar migracion de roles; el entorno original no ha cambiado.' }
    & docker.exe @recovery exec -T hr-db rm /tmp/jornada.dump
    Remove-Item -LiteralPath (Join-Path $plain 'jornada.dump')
    Remove-Item -LiteralPath (Join-Path $folder 'source.ppbackup')
    Write-Host ('Copia restaurada en proyecto aislado ' + $project + '. No se han iniciado escritores ni conexiones Odoo.')
    Write-Host ('Configuracion privada conservada para revision en ' + $recoveryEnv)
    Write-Host 'No borres volumenes ni sustituyas el entorno original. Verifica los datos y acuerda el cambio por separado.'
} finally { $env:BACKUP_KEY=$oldKey;Pop-Location }
