# Offline control-flow tests. Docker/ACL boundaries are mocked; no Windows or provider is changed.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
. "$root/windows/Local-Comun.ps1"
$testRoot = Join-Path ([IO.Path]::GetTempPath()) ('Patrimonio-ps-test-'+[Guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $testRoot
$script:ProjectRoot = $testRoot
$script:LocalEnv = Join-Path $testRoot '.env.localdocker'
$script:Calls = @()
function Assert-Docker { }
function Invoke-LocalCompose { param([string[]]$Arguments) $script:Calls += ,$Arguments }
function Write-NewPrivateFile {
    param([string]$Path,[string]$Content)
    $file = [IO.File]::Open($Path,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
    try { $bytes=(New-Object Text.UTF8Encoding($false)).GetBytes($Content);$file.Write($bytes,0,$bytes.Length) } finally { $file.Dispose() }
}
function Invoke-TestedScript {
    param([string]$Name)
    $source = [IO.File]::ReadAllText((Join-Path $root ('windows/'+$Name)))
    $source = [regex]::Replace($source,'(?m)^\. "\$PSScriptRoot\\Local-Comun\.ps1"\r?\n','')
    & ([scriptblock]::Create($source))
}
try {
    Copy-Item -LiteralPath (Join-Path $root '.env.localdocker.example') -Destination $testRoot
    Copy-Item -LiteralPath (Join-Path $root '.env.local.private.example') -Destination $testRoot
    Invoke-TestedScript 'Instalar-Local.ps1'
    $files=@('.env.localdocker','.env.local.private','connections.local.cloud.json','connections.local.private.json')
    $hashes=@{}
    foreach($name in $files){$hashes[$name]=(Get-FileHash -LiteralPath (Join-Path $testRoot $name)).Hash}
    Invoke-TestedScript 'Instalar-Local.ps1'
    foreach($name in $files){if((Get-FileHash -LiteralPath (Join-Path $testRoot $name)).Hash -ne $hashes[$name]){throw 'Se sobrescribio configuracion existente.'}}
    $envs=Read-LocalEnv
    foreach($key in @('POSTGRES_PASSWORD','PG_PRIVATE_PASSWORD','PG_ADMIN_PASSWORD','PANEL_PASSWORD','SESSION_SECRET')){if($envs[$key].Length -lt 32){throw 'Clave generada demasiado corta.'}}
    if([Convert]::FromBase64String($envs.INTEGRATION_MASTER_KEY.Replace('-','+').Replace('_','/')).Length -ne 32){throw 'Masterkey invalida.'}
    $private=[IO.File]::ReadAllText((Join-Path $testRoot '.env.local.private'))
    if($private.Contains($envs.INTEGRATION_MASTER_KEY)){throw 'Se reutilizo masterkey publica como privada.'}
    Invoke-TestedScript 'Detener-Local.ps1'
    if(($script:Calls[-1] -join ' ') -ne 'stop'){throw 'Detener debe conservar volumenes, sin down.'}
    $text=[IO.File]::ReadAllText($script:LocalEnv).Replace('SIMULATION_MODE=true','SIMULATION_MODE=false')
    [IO.File]::WriteAllText($script:LocalEnv,$text)
    $blocked=$false
    try{$null=Read-LocalEnv}catch{$blocked=$true}
    if(-not $blocked){throw 'No se bloqueo un modo local con simulacion desactivada.'}
    Write-Output '5 contratos PowerShell correctos: configuracion inicial, reejecucion sin sobrescribir, claves independientes, detener conservando volumenes, bloqueo de salida.'
    Write-Output 'Docker real y ACL NTFS deliberadamente simulados; falta ejecucion Windows real.'
} finally { Remove-Item -LiteralPath $testRoot -Recurse -Force }
