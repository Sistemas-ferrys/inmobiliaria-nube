"""Read configuration without connecting accounts; never print credential values."""
import json,sys,os,base64,binascii
from pathlib import Path
from datetime import datetime
from urllib.parse import urlsplit
ROOT=Path(__file__).resolve().parent.parent

def inspect(root):
    envfile=root/'.env.cloud';cfgfile=root/'connections.cloud.json'
    if not envfile.is_file() or not cfgfile.is_file():return {'ok':False,'errors':['Ejecuta primero scripts/configure_f1.py']}
    values=dict(line.split('=',1) for line in envfile.read_text().splitlines() if line and not line.startswith('#') and '=' in line)
    errors=[]
    forbidden=('ODOO_','ASANA_','ONEDRIVE_','MS_','GROQ_','GEMINI_','OPENAI_API_KEY','ANTHROPIC_API_KEY','SMTP_PASSWORD_')
    if any(v and k.startswith(forbidden) for k,v in values.items()):errors.append('Hay variables privadas: solo deben estar en .env.local')
    for key in ('POSTGRES_PASSWORD','PANEL_PASSWORD','SESSION_SECRET','INTEGRATION_MASTER_KEY','BACKUP_KEY','PG_INGRESS_PASSWORD','PG_RECEIVER_PASSWORD','PG_ADMIN_PASSWORD','PG_PRIVATE_PASSWORD'):
        if len(values.get(key,''))<24:errors.append('Falta valor fuerte: '+key)
    for key in ('INTEGRATION_MASTER_KEY','BACKUP_KEY'):
        try:
            if len(base64.b64decode(values.get(key,''),altchars=b'-_',validate=True))!=32:raise ValueError()
        except (ValueError,binascii.Error):errors.append('Clave de cifrado inválida: '+key)
    if values.get('SEND_ENABLED')!='false':errors.append('F1 no permite activar envíos')
    if values.get('DEPLOYMENT_ROLE')!='cloud':errors.append('DEPLOYMENT_ROLE debe ser cloud')
    try:
        date=datetime.fromisoformat(values.get('INGRESS_PROCESS_FROM','').replace('Z','+00:00'))
        if date.tzinfo is None:raise ValueError()
    except ValueError:errors.append('INGRESS_PROCESS_FROM necesita fecha ISO con zona')
    try:cfg=json.loads(cfgfile.read_text())
    except (ValueError,OSError):return {'ok':False,'errors':errors+['connections.cloud.json no es JSON legible']}
    if not isinstance(cfg,dict):return {'ok':False,'errors':errors+['connections.cloud.json necesita un objeto JSON']}
    url=urlsplit(cfg.get('public_url',''))
    if url.scheme!='https' or url.netloc!=values.get('APP_DOMAIN'):errors.append('Dominio y URL publica no coinciden')
    if not cfg.get('companies'):errors.append('Falta compañía')
    ids=[]
    for sender in cfg.get('senders',[]):
        if sender.get('enabled'):
            if sender.get('company') not in cfg['companies']:errors.append('Cuenta fuera de compañía')
            ids.append(sender.get('external_id'))
    if len(ids)!=len(set(ids)):errors.append('Phone Number ID activo repetido')
    return {'ok':not errors,'errors':errors,'active_whatsapp_accounts':len(ids),'mailboxes':len(cfg.get('inboxes',[])),'private_credentials_copied':False if not any(v and k.startswith(forbidden) for k,v in values.items()) else True,'real_connections_tested':False}
if __name__=='__main__':
    result=inspect(ROOT);print(json.dumps(result,ensure_ascii=False,indent=2));raise SystemExit(not result['ok'])
