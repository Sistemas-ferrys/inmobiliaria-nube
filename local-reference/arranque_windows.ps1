param([switch]$SoloPreparar)
$ErrorActionPreference='Stop'
$projectRoot=$PSScriptRoot
Set-Location -LiteralPath $projectRoot
$runtimeDir=Join-Path $projectRoot '.runtime'
New-Item -ItemType Directory -Force -Path $runtimeDir | Out-Null
$mutex=$null
try {
  try { $mutex=[IO.File]::Open((Join-Path $runtimeDir 'preparacion.lock'),[IO.FileMode]::OpenOrCreate,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None) }
  catch { throw 'Ya hay otra ventana preparando el equipo. Espera a que termine.' }
  [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
  $env:PYTHONIOENCODING='utf-8'
  $env:PLAYWRIGHT_BROWSERS_PATH=Join-Path $projectRoot 'Preparar_PC\navegadores'
  $pythonPathFile=Join-Path $runtimeDir 'python.txt'
  $fingerprintFile=Join-Path $runtimeDir 'preparado.json'
  $hasher=[Security.Cryptography.SHA256]::Create()
  $requirements=(Get-Content -Raw -LiteralPath (Join-Path $projectRoot 'requirements-campanas.txt'))+(Get-Content -Raw -LiteralPath (Join-Path $projectRoot 'requirements-captacion.txt'))
  $fingerprint=[BitConverter]::ToString($hasher.ComputeHash([Text.Encoding]::UTF8.GetBytes($projectRoot+'|'+$env:COMPUTERNAME+'|'+$env:USERNAME+'|'+$requirements))).Replace('-','')
  $hasher.Dispose()
  $pythonExe=Join-Path $projectRoot '.venv\Scripts\python.exe'
  $prepared=$false
  if ((Test-Path -LiteralPath $fingerprintFile) -and (Test-Path -LiteralPath $pythonExe)) {
    try {
      $saved=Get-Content -Raw -LiteralPath $fingerprintFile | ConvertFrom-Json
      if ($saved.fingerprint -eq $fingerprint) {
        & $pythonExe -c "import tkinter,sqlite3,selenium,PIL,httpx,dotenv,tzdata;from playwright.sync_api import sync_playwright;from pathlib import Path;from zoneinfo import ZoneInfo;ZoneInfo('Europe/Madrid');p=sync_playwright().start();ok=Path(p.chromium.executable_path).exists();p.stop();raise SystemExit(0 if ok else 1)" 2>$null
        $prepared=($LASTEXITCODE -eq 0)
      }
    } catch { $prepared=$false }
  }
  $nodes=@(Get-ChildItem -Path (Join-Path $projectRoot 'Preparar_PC\node-v*-win-x64\node.exe') -ErrorAction SilentlyContinue)
  if ($nodes.Count -eq 0) { throw 'Falta Node portable en Preparar_PC. Extrae el ZIP completo, no solo el acceso directo.' }
  $nodeExe=($nodes | Sort-Object FullName | Select-Object -Last 1).FullName
  $nodeVersion=& $nodeExe --version
  if ($LASTEXITCODE -ne 0 -or $nodeVersion -notmatch '^v(\d+)\.' -or [int]$Matches[1] -lt 22) { throw 'Node no es compatible. Necesitas Node 22 o superior para Windows x64.' }
  if (-not $prepared) {
    Write-Host 'Primera apertura: preparando el equipo. Necesitas Internet; puede tardar varios minutos.'
    $basePython=$null
    $localPython=Join-Path $projectRoot 'Preparar_PC\Python\python.exe'
    $candidates=@()
    if (Test-Path -LiteralPath $localPython) { $candidates+=$localPython }
    foreach ($name in @('py','python')) {
      $cmd=Get-Command $name -ErrorAction SilentlyContinue
      if ($cmd) {
        try {
          if ($name -eq 'py') { $path=& $cmd.Source -3 -c "import sys; print(sys._base_executable)" 2>$null }
          else { $path=& $cmd.Source -c "import sys; print(sys._base_executable)" 2>$null }
          if ($LASTEXITCODE -eq 0 -and $path -and (Test-Path -LiteralPath $path)) { $candidates+=[string]$path }
        } catch {}
      }
    }
    foreach ($candidate in ($candidates | Select-Object -Unique)) {
      try {
        & $candidate -c "import sys,tkinter,sqlite3,venv,struct;raise SystemExit(0 if sys.version_info>=(3,10) and struct.calcsize('P')==8 else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) { $basePython=$candidate; break }
      } catch {}
    }
    if (-not $basePython) {
      $installer=Join-Path $runtimeDir 'python-3.13.12-amd64.exe'
      if (-not (Test-Path -LiteralPath $installer)) {
        Write-Host 'Descargando el instalador oficial de Python...'
        Invoke-WebRequest -UseBasicParsing -Uri 'https://www.python.org/ftp/python/3.13.12/python-3.13.12-amd64.exe' -OutFile $installer
      }
      $signature=Get-AuthenticodeSignature -LiteralPath $installer
      if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'Python Software Foundation') { throw 'No se ha podido verificar la firma oficial de Python. No se ejecutara el instalador.' }
      $pythonTarget=Split-Path -Parent $localPython
      Write-Host 'Instalando Python para este usuario, sin modificar el PATH global...'
      $args=@('/quiet','InstallAllUsers=0',('TargetDir="'+$pythonTarget+'"'),'Include_launcher=0','Include_test=0','Include_doc=0','Include_tcltk=1','Include_pip=1','PrependPath=0','Shortcuts=0','AssociateFiles=0')
      $process=Start-Process -FilePath $installer -ArgumentList $args -Wait -PassThru
      if ($process.ExitCode -notin @(0,3010) -or -not (Test-Path -LiteralPath $localPython)) { throw 'No se completo la instalacion local de Python. Informatica debe revisar permisos o una instalacion previa de esa version.' }
      $basePython=$localPython
    }
    Write-Host 'Preparando dependencias en la carpeta de la aplicacion...'
    & $basePython -m venv --clear (Join-Path $projectRoot '.venv')
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear el entorno de Python.' }
    & $pythonExe -m pip install --disable-pip-version-check -r (Join-Path $projectRoot 'requirements-campanas.txt') -r (Join-Path $projectRoot 'requirements-captacion.txt')
    if ($LASTEXITCODE -ne 0) { throw 'No se pudieron descargar las dependencias. Revisa Internet o el proxy y vuelve a abrir el programa.' }
    Write-Host 'Preparando el navegador de captacion...'
    & $pythonExe -m playwright install chromium
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo preparar Chromium. Revisa Internet y vuelve a abrir.' }
    @{fingerprint=$fingerprint;python=$pythonExe} | ConvertTo-Json | Set-Content -LiteralPath $fingerprintFile -Encoding UTF8
  }
  [IO.File]::WriteAllText($pythonPathFile,$pythonExe,[Text.UTF8Encoding]::new($false))
  $env:BOT_PYTHON=$pythonExe
  if (-not $SoloPreparar) {
    # Desktop shortcut only; daily capture is enabled on the designated main PC.
    $shell=New-Object -ComObject WScript.Shell
    $link=$shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Inmobiliaria.lnk'))
    $link.TargetPath=Join-Path $projectRoot 'ABRIR_PROYECTO.cmd';$link.WorkingDirectory=$projectRoot;$link.Save()
  }
} catch {
  Write-Host ('No se pudo completar la apertura: '+$_.Exception.Message) -ForegroundColor Red
  exit 1
} finally { if ($mutex) { $mutex.Dispose() } }
if (-not $SoloPreparar) {
  & $pythonExe (Join-Path $projectRoot 'inicio.py')
  exit $LASTEXITCODE
}
