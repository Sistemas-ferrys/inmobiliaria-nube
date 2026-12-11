[CmdletBinding()]
param()
. "$PSScriptRoot\Local-Comun.ps1"
Assert-Docker
Assert-LocalConfiguration
Invoke-LocalCompose -Arguments @('ps')
Invoke-LocalCompose -Arguments @('exec','-T','db','sh','-c','pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"')
$probe = @'
import json,os,urllib.request
with urllib.request.urlopen('http://host.docker.internal:11434/api/tags',timeout=10) as r:d=json.load(r)
model=os.environ.get('OLLAMA_MODEL','qwen2.5:3b')
if model not in {m.get('name') for m in d.get('models',[])}:raise SystemExit('Falta el modelo configurado en Ollama Windows.')
print('Ollama Windows accesible desde Docker. Modelo configurado presente. No prueba calidad ni latencia de inferencia.')
'@
Invoke-LocalCompose -Arguments @('run','--rm','--no-deps','-T','private-worker','python','-c',$probe)
Invoke-LocalCompose -Arguments @('exec','-T','ingress','python','-c',"import json,urllib.request; r=json.load(urllib.request.urlopen('http://localhost:8080/health',timeout=5)); print(r)")
Write-Host 'Diagnostico local terminado. No se han llamado Meta/Odoo/Asana ni enviado mensajes.'
