# Common helpers for Windows PowerShell 5.1+ / PowerShell 7. No secret values printed.
$ErrorActionPreference = 'Stop'
$script:ProjectRoot = Split-Path $PSScriptRoot -Parent
$script:LocalEnv = Join-Path $script:ProjectRoot '.env.localdocker'

function Assert-Docker {
    if (-not (Get-Command docker.exe -ErrorAction SilentlyContinue)) { throw 'No se encuentra Docker Desktop. Abre Docker Desktop y vuelve a intentarlo.' }
    & docker.exe info --format '{{.OSType}}' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Docker Desktop no responde. Inicialo con el motor Linux/WSL2.' }
    $kind = (& docker.exe info --format '{{.OSType}}').Trim()
    if ($kind -ne 'linux') { throw 'Docker debe usar contenedores Linux.' }
    & docker.exe compose version | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Falta Docker Compose v2 en Docker Desktop.' }
}

function Read-LocalEnv {
    if (-not (Test-Path -LiteralPath $script:LocalEnv -PathType Leaf)) { throw 'Ejecuta primero windows\Instalar-Local.ps1.' }
    $values = @{}
    foreach ($line in [IO.File]::ReadAllLines($script:LocalEnv)) {
        if ($line -match '^\s*#' -or [string]::IsNullOrWhiteSpace($line)) { continue }
        $i = $line.IndexOf('=')
        if ($i -le 0) { throw 'El archivo local contiene una linea no valida.' }
        $name = $line.Substring(0,$i).Trim()
        if ($values.ContainsKey($name)) { throw ('Variable local repetida: ' + $name) }
        $values[$name] = $line.Substring($i+1)
    }
    if ($values.SIMULATION_MODE -ne 'true' -or $values.CHATBOT_SEND_ENABLED -ne 'false' -or $values.EXTERNAL_WRITES_ENABLED -ne 'false') {
        throw 'Este arranque local exige simulacion y todas las salidas externas bloqueadas. Usa un procedimiento de piloto aprobado para cambiarlo.'
    }
    if ($values.COMPOSE_PROJECT_NAME -notmatch '^[a-z0-9][a-z0-9_-]{2,50}$') { throw 'Nombre de proyecto Compose local no valido.' }
    if ($values.DOCKER_PLATFORM -ne 'linux/amd64') { throw 'Este PC necesita DOCKER_PLATFORM=linux/amd64.' }
    if ($values.OLLAMA_URL -ne 'http://host.docker.internal:11434') { throw 'El laboratorio usa unicamente Ollama de Windows mediante host.docker.internal.' }
    return $values
}

function Invoke-LocalCompose {
    param([Parameter(Mandatory=$true)][string[]]$Arguments)
    $values = Read-LocalEnv
    $previous = @{}
    foreach ($key in $values.Keys) {
        $previous[$key] = [Environment]::GetEnvironmentVariable($key,'Process')
        [Environment]::SetEnvironmentVariable($key,[string]$values[$key],'Process')
    }
    Push-Location $script:ProjectRoot
    try {
        $overlays=@('-f','compose.local.yaml')
        if ((Test-Path -LiteralPath 'compose.v3.yaml') -and (Test-Path -LiteralPath '.env.v3')) { $overlays+=@('-f','compose.v3.yaml') }
        & docker.exe compose --project-name $values.COMPOSE_PROJECT_NAME --env-file .env.localdocker @overlays @Arguments
        if ($LASTEXITCODE -ne 0) { throw 'Docker Compose no ha completado la accion. Consulta el error anterior sin compartir secretos.' }
    } finally {
        Pop-Location
        foreach ($key in $previous.Keys) { [Environment]::SetEnvironmentVariable($key,$previous[$key],'Process') }
    }
}

function Assert-LocalConfiguration {
    $null = Read-LocalEnv
    foreach ($name in @('.env.local.private','connections.local.cloud.json','connections.local.private.json')) {
        if (-not (Test-Path -LiteralPath (Join-Path $script:ProjectRoot $name) -PathType Leaf)) { throw ('Falta configuracion local: ' + $name) }
    }
    Invoke-LocalCompose -Arguments @('config','--quiet')
}

function Get-RandomHex {
    param([int]$Bytes=32)
    $buffer = New-Object byte[] $Bytes
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($buffer) } finally { $rng.Dispose() }
    return -join ($buffer | ForEach-Object { $_.ToString('x2') })
}

function Get-RandomBase64 {
    $buffer = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($buffer) } finally { $rng.Dispose() }
    return [Convert]::ToBase64String($buffer).Replace('+','-').Replace('/','_')
}

function Write-NewPrivateFile {
    param([string]$Path,[string]$Content)
    if (Test-Path -LiteralPath $Path) { throw 'El archivo ya existe; no se sobrescribe.' }
    $bytes = (New-Object Text.UTF8Encoding($false)).GetBytes($Content)
    $stream = New-Object IO.FileStream($Path,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
    try { $stream.Write($bytes,0,$bytes.Length) } finally { $stream.Dispose() }
    # Windows ACLs: current user, local Administrators and SYSTEM only. No keys in output.
    $acl = New-Object Security.AccessControl.FileSecurity
    $acl.SetAccessRuleProtection($true,$false)
    $owner = [Security.Principal.WindowsIdentity]::GetCurrent().User
    $acl.SetOwner($owner)
    foreach ($sid in @($owner, (New-Object Security.Principal.SecurityIdentifier('S-1-5-18')), (New-Object Security.Principal.SecurityIdentifier('S-1-5-32-544')))) {
        $rule = New-Object Security.AccessControl.FileSystemAccessRule($sid,'FullControl','Allow')
        $acl.AddAccessRule($rule)
    }
    Set-Acl -LiteralPath $Path -AclObject $acl
}

function Protect-PrivateDirectory {
    param([string]$Path)
    $acl = New-Object Security.AccessControl.DirectorySecurity
    $acl.SetAccessRuleProtection($true,$false)
    $owner = [Security.Principal.WindowsIdentity]::GetCurrent().User
    $acl.SetOwner($owner)
    foreach ($sid in @($owner, (New-Object Security.Principal.SecurityIdentifier('S-1-5-18')), (New-Object Security.Principal.SecurityIdentifier('S-1-5-32-544')))) {
        $rule = New-Object Security.AccessControl.FileSystemAccessRule($sid,'FullControl','ContainerInherit,ObjectInherit','None','Allow')
        $acl.AddAccessRule($rule)
    }
    Set-Acl -LiteralPath $Path -AclObject $acl
}

function Convert-NativeArgument {
    param([string]$Value)
    # Microsoft CRT quoting: preserve embedded quotes and trailing backslashes.
    $escaped = [regex]::Replace($Value,'(\\*)"','$1$1\"')
    $escaped = [regex]::Replace($escaped,'(\\+)$','$1$1')
    return '"'+$escaped+'"'
}

function Save-LocalComposeBinary {
    param([string[]]$Arguments,[string]$Path)
    $values = Read-LocalEnv
    $nativeArgs = @('compose','--project-name',$values.COMPOSE_PROJECT_NAME,'--env-file','.env.localdocker','-f','compose.local.yaml') + $Arguments
    $start = New-Object Diagnostics.ProcessStartInfo
    $start.FileName = (Get-Command docker.exe).Source
    $start.WorkingDirectory = $script:ProjectRoot
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $start.Arguments = (($nativeArgs | ForEach-Object { Convert-NativeArgument $_ }) -join ' ')
    foreach ($key in $values.Keys) { $start.EnvironmentVariables[$key] = [string]$values[$key] }
    $process = New-Object Diagnostics.Process
    $process.StartInfo = $start
    $output = New-Object IO.FileStream($Path,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
    try {
        $null = $process.Start()
        $errorRead = $process.StandardError.ReadToEndAsync()
        $process.StandardOutput.BaseStream.CopyTo($output)
        $process.WaitForExit()
        $null = $errorRead.GetAwaiter().GetResult()
        if ($process.ExitCode -ne 0) { throw 'No se pudo completar la copia binaria. No se publica una copia parcial.' }
    } finally { $output.Dispose(); $process.Dispose() }
}
