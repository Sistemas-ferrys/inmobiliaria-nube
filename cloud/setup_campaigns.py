import json,os,subprocess,sys
from .connections import ROOT,config
from .server import load_env
load_env();env=os.environ.copy();env['BOT_PYTHON']=sys.executable;env['BOT_LOCAL_DATA']=os.getenv('DATA_DIR','/data')+'/engine'
for company in config()['companies']:
 p=subprocess.run(['node',str(ROOT/'local-reference/engine/campaigns-direct.mjs')],input=json.dumps({'event':'setup','id':'setup-cloud-001','company_id':company}),text=True,capture_output=True,env=env,timeout=300)
 if p.returncode:raise SystemExit('No se completó preparación de campañas. Revisar credenciales y permisos sin enviar.')
 print(p.stdout)
