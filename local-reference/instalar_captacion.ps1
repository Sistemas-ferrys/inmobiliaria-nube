$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
$scriptPath = Join-Path $projectRoot 'captacion\servicio.py'
$action = New-ScheduledTaskAction -Execute $pythonPath -Argument ('"' + $scriptPath + '"') -WorkingDirectory $projectRoot
$trigger = New-ScheduledTaskTrigger -Daily -At '09:00'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 8) -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 30) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName 'PatrimonioPlus-CaptacionDiaria' -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Inmobiliaria.lnk'))
$link.TargetPath = Join-Path $projectRoot 'ABRIR_PROYECTO.cmd'
$link.WorkingDirectory = $projectRoot
$link.Description = 'Campañas, seguimiento y captación'
$link.Save()
Write-Host 'Captación diaria a las 09:00 (hora de Windows), con sesión iniciada. Si el equipo está apagado, se recupera al estar disponible.'
