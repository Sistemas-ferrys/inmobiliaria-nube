import subprocess
from pathlib import Path
root=Path(__file__).resolve().parent
raise SystemExit(subprocess.run(['powershell','-NoProfile','-ExecutionPolicy','Bypass','-File',str(root/'instalar_captacion.ps1')],cwd=root).returncode)
