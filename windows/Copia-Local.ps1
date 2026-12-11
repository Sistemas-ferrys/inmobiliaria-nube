[CmdletBinding()]
param()
. "$PSScriptRoot\Local-Comun.ps1"
Assert-Docker
Assert-LocalConfiguration
$values = Read-LocalEnv
Push-Location $script:ProjectRoot
try {
    $running = @(& docker.exe compose --project-name $values.COMPOSE_PROJECT_NAME --env-file .env.localdocker -f compose.local.yaml ps --status running --services)
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo comprobar el estado de los servicios.' }
} finally { Pop-Location }
if ($running -contains 'migrator') { throw 'El migrador sigue activo. Espera a que termine antes de hacer la copia.' }
if ($running -notcontains 'db') { throw 'La base de datos debe estar en marcha para crear pg_dump.' }
$writers = @($running | Where-Object { $_ -in @('ingress','admin','private-worker') })
$folder = Join-Path $script:ProjectRoot 'backups-local'
New-Item -ItemType Directory -Force -Path $folder | Out-Null
Protect-PrivateDirectory $folder
$work = Join-Path $folder ('.work-'+[Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $work | Out-Null
Protect-PrivateDirectory $work
$previousKey = $env:BACKUP_KEY
try {
    if ($writers.Count -gt 0) { Invoke-LocalCompose -Arguments (@('stop')+$writers) }
    Save-LocalComposeBinary -Arguments @('exec','-T','db','sh','-c','pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc --no-owner --no-privileges') -Path (Join-Path $work 'db.dump')
    Save-LocalComposeBinary -Arguments @('run','--rm','--no-deps','-T','--user','10001:10001','ingress','tar','-cf','-','-C','/data','.') -Path (Join-Path $work 'app-data.tar')
    Save-LocalComposeBinary -Arguments @('run','--rm','--no-deps','-T','--user','10001:10001','private-worker','tar','-cf','-','-C','/private','.') -Path (Join-Path $work 'private-data.tar')
    $mapping = @{'.env.localdocker'='.env.cloud'; '.env.local.private'='.env.private'; 'connections.local.cloud.json'='connections.cloud.json'; 'connections.local.private.json'='connections.private.json'}
    foreach ($name in $mapping.Keys) { Copy-Item -LiteralPath (Join-Path $script:ProjectRoot $name) -Destination (Join-Path $work $mapping[$name]) }
    $manifest = '{"scope":"V2_FULL","environment":"local","version":"auditada-v2","tls":"renew_and_verify_private_CA_on_restore"}'
    Write-NewPrivateFile (Join-Path $work 'backup-manifest.json') $manifest
    $bind = $work+':/backup-work'
    Invoke-LocalCompose -Arguments @('run','--rm','--no-deps','-T','--user','0:0','-v',$bind,'ingress','tar','-cf','/backup-work/plain.tar','-C','/backup-work','db.dump','app-data.tar','private-data.tar','.env.cloud','.env.private','connections.cloud.json','connections.private.json','backup-manifest.json')
    $env:BACKUP_KEY = $values.BACKUP_KEY
    $stamp = [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ')
    $filename = $stamp+'.ppbackup'
    Invoke-LocalCompose -Arguments @('run','--rm','--no-deps','-T','--user','0:0','-e','BACKUP_KEY','-v',$bind,'ingress','python','-m','cloud.backup_crypto','encrypt','/backup-work/plain.tar',('/backup-work/'+$filename))
    Move-Item -LiteralPath (Join-Path $work $filename) -Destination (Join-Path $folder $filename)
    Write-Host ('Copia cifrada creada: '+(Join-Path $folder $filename))
    Write-Host 'Copia el archivo fuera del PC y conserva BACKUP_KEY por separado. La restauracion real debe ensayarse.'
} finally {
    $env:BACKUP_KEY = $previousKey
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
    if ($writers.Count -gt 0) { Invoke-LocalCompose -Arguments (@('start')+$writers) }
}
