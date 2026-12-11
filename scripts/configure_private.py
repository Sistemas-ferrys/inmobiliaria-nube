"""Create private worker files from F1 public configuration without overwriting secrets."""
import json,os,secrets,base64
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent

def create(root=ROOT):
    src=root/'connections.cloud.json';dest=root/'connections.private.json';env=root/'.env.private'
    if not src.exists():raise ValueError('Primero ejecuta scripts/configure_f1.py')
    if dest.exists() or env.exists():raise ValueError('Ya existe configuración privada; no sobrescribir')
    data=json.loads(src.read_text())
    for s in data.get('senders',[]):
        if s.get('channel')=='whatsapp':
            s['token_env']='META_TOKEN_COMERCIAL_1' if len(data['senders'])==1 else 'META_TOKEN_'+str(s['id']).upper().replace('-','_')
            s['chatbot_enabled']=False
    for x in data.get('inboxes',[]):
        if x.get('kind')!='portal':raise ValueError('Solo buzones dedicados en F1')
    template=(root/'.env.private.example').read_text().replace('GENERAR_ALEATORIAMENTE',secrets.token_urlsafe(32))
    template=template.replace('INTEGRATION_MASTER_KEY=', 'INTEGRATION_MASTER_KEY='+base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),1)
    for path,content in [(dest,json.dumps(data,ensure_ascii=False,indent=2)+'\n'),(env,template)]:
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w',encoding='utf-8') as handle:handle.write(content)
    return [str(dest),str(env)]

if __name__=='__main__':print('Configuración creada:',*create())
