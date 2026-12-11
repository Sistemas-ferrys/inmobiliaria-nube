"""Puente local: comparte .env, contactos y coordinación con el chatbot."""
import json,os,shutil,subprocess,sys,threading
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from mvp import settings
from node_runtime import find_node
_lock=threading.Lock()

def request(payload):
    config=settings()
    node=find_node(ROOT)
    if not node:raise RuntimeError('No encuentro Node.js. Copia Node 22 o superior en Preparar_PC/node-vVERSION-win-x64 o instálalo.')
    env=os.environ.copy()
    env['BOT_PYTHON']=sys.executable
    env['BOT_LOCAL_DATA']=str(ROOT/config.get('data_dir','data'))
    clean={k:v for k,v in payload.items() if k not in ('secret','backend')}
    with _lock:
        try:
            result=subprocess.run([node,str(ROOT/'engine/campaigns-direct.mjs')],input=json.dumps(clean,ensure_ascii=False),encoding='utf-8',stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,cwd=ROOT,timeout=600)
        except subprocess.TimeoutExpired:
            raise RuntimeError('Odoo agotó el tiempo. Revisar el registro antes de repetir el envío.') from None
    try:answer=json.loads(result.stdout)
    except ValueError:raise RuntimeError('El motor local no respondió. Revisa Python y Node; no repitas el envío.') from None
    if result.returncode or not answer.get('ok'):raise RuntimeError(answer.get('error','Odoo no confirmó la operación'))
    return answer

def service(event,**values):
    return request({'event':event,'id':'config-000001',**values})

if __name__=='__main__':
    print(json.dumps(service(sys.argv[1] if len(sys.argv)>1 else 'bootstrap'),ensure_ascii=False,indent=2))
