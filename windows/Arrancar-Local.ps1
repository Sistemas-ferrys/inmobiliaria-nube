[CmdletBinding()]
param()
. "$PSScriptRoot\Local-Comun.ps1"
Assert-Docker
Assert-LocalConfiguration
Invoke-LocalCompose -Arguments @('up','-d','--build','db','migrator','ingress','admin','caddy')
$values = Read-LocalEnv
$probe = @'
import json,os,urllib.request
url='http://host.docker.internal:11434/api/tags'
with urllib.request.urlopen(url,timeout=10) as r: data=json.load(r)
names={x.get('name') for x in data.get('models',[])}
expected=os.environ.get('OLLAMA_MODEL','qwen2.5:3b')
if expected not in names:raise SystemExit('El modelo configurado no esta disponible en Ollama Windows; no se descargara automaticamente.')
print('Conexion desde contenedor a Ollama Windows y modelo: correctos.')
'@
Invoke-LocalCompose -Arguments @('run','--rm','--no-deps','-T','private-worker','python','-c',$probe)
Invoke-LocalCompose -Arguments @('up','-d','--build','private-worker')
Invoke-LocalCompose -Arguments @('ps')
Write-Host ('Panel local: https://localhost:'+$values.LOCAL_HTTPS_PORT)
Write-Host 'Modo SIMULACION: sin envios ni escrituras externas. Revisa INSTALACION_LOCAL.md para confiar la CA local.'
