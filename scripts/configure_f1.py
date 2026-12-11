"""Create separate cloud configuration, once, without printing generated secrets."""
import argparse,base64,json,re,secrets,os
from datetime import datetime
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent

def configure(root,domain,companies,process_from):
    if not re.fullmatch(r'(?=.{1,253}$)(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[A-Za-z]{2,63}',domain):raise ValueError('Dominio inválido, sin protocolo ni ruta')
    if not companies or any(type(x) is not int or x<=0 for x in companies):raise ValueError('IDs de empresa positivos obligatorios')
    stamp=datetime.fromisoformat(process_from.replace('Z','+00:00'))
    if stamp.tzinfo is None:raise ValueError('La fecha necesita zona horaria')
    env=root/'.env.cloud';cfg=root/'connections.cloud.json'
    if env.exists() or cfg.exists():raise ValueError('Ya existe configuración F1: se conserva, no se regeneran claves')
    values={'APP_DOMAIN':domain,'POSTGRES_PASSWORD':secrets.token_hex(24),'PANEL_PASSWORD':secrets.token_urlsafe(30),'SESSION_SECRET':secrets.token_urlsafe(40),'INTEGRATION_MASTER_KEY':base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),'BACKUP_KEY':base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),'META_VERIFY_TOKEN':secrets.token_urlsafe(32),'INGRESS_PROCESS_FROM':stamp.isoformat()}
    values.update({'PG_'+name+'_PASSWORD':secrets.token_hex(24) for name in ('INGRESS','RECEIVER','ADMIN','PRIVATE')})
    text=(root/'.env.cloud.example').read_text()
    for key,value in values.items():text=re.sub(r'^'+key+r'=.*$',lambda _:key+'='+value,text,flags=re.M)
    configuration={'public_url':'https://'+domain,'companies':companies,'senders':[],'portal_routes':{},'inboxes':[]}
    for path,content in [(env,text),(cfg,json.dumps(configuration,ensure_ascii=False,indent=2)+'\n')]:
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as f:f.write(content)
    return {'ok':True,'stage':'F1','outbound':False,'private_integrations':'local_F3_pending'}

def main():
    p=argparse.ArgumentParser();p.add_argument('--domain',required=True);p.add_argument('--companies',required=True);p.add_argument('--from-date',required=True);a=p.parse_args()
    print(json.dumps(configure(ROOT,a.domain,[int(x) for x in a.companies.split(',')],a.from_date)))
if __name__=='__main__':main()
