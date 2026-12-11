"""Import verified Windows export ONLY into two empty new databases.
No tables, users, histories or volumes in the source installation are deleted.
"""
import argparse,hashlib,json,os,tempfile
from pathlib import Path
from urllib.parse import urlsplit
import psycopg
from cloud.backup_crypto import decrypt
from updater.engine import safe_extract
from .backup import run

def inspect_bundle(folder):
 manifest=json.loads((folder/'SHA256.json').read_text())
 for n,h in manifest.items():
  if Path(n).name!=n or hashlib.sha256((folder/n).read_bytes()).hexdigest()!=h:raise ValueError('Archivo de migración alterado')
 inventory=json.loads((folder/'inventory.private.json').read_text());before=json.loads((folder/'rows.private.json').read_text());databases={};envs={}
 for group in inventory['groups']:
  for name,service in group['services'].items():
   if name not in ('db','hr-db'):continue
   kind='commercial' if name=='db' else 'personal'
   if kind in databases:raise ValueError('Varias bases del mismo tipo: no adivinar')
   databases[kind]=(folder/(hashlib.sha256((group['project']+name).encode()).hexdigest()[:12]+'.dump'),before[group['project']+'/'+name])
  for name,spec in group['services'].items():
   if name in ('admin','private-worker','hr-sync','employee','receiver','hr-admin'):
    envs[name]={line.split('=',1)[0]:line.split('=',1)[1] for line in spec.get('environment',[]) if '=' in line}
 if set(databases)!={'commercial','personal'}:raise ValueError('Se necesitan ambas bases de origen verificadas')
 return databases,envs

def verify_records(url,expected):
 from psycopg import sql
 with psycopg.connect(url) as c:
  c.execute("SET timezone='UTC'")
  for table,spec in expected.items():
   cols=sql.SQL(',').join(sql.Identifier(v) for v in spec['columns'])
   rows=c.execute(sql.SQL('SELECT row_to_json(t)::text FROM (SELECT {} FROM {}) t').format(cols,sql.Identifier(table)))
   actual=sorted(hashlib.sha256(r[0].encode()).hexdigest() for r in rows)
   if actual!=sorted(spec['rows']):raise ValueError('No se han conservado los registros originales de '+table)

def main():
 p=argparse.ArgumentParser();p.add_argument('archive');p.add_argument('--confirm-empty-destinations',action='store_true');a=p.parse_args()
 if not a.confirm_empty_destinations:raise PermissionError('Confirma los destinos nuevos vacíos')
 urls={'commercial':os.environ['COMMERCIAL_OWNER_URL'],'personal':os.environ['PERSONAL_OWNER_URL']}
 for url in urls.values():
  with psycopg.connect(url) as c:
   if c.execute("SELECT count(*) FROM pg_tables WHERE schemaname='public'").fetchone()[0]:raise ValueError('Destino no vacío: no reemplazar datos históricos ni registros nuevos')
 old=os.environ.get('BACKUP_KEY');os.environ['BACKUP_KEY']=os.environ['MIGRATION_BACKUP_KEY']
 try:
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);payload=root/'payload.tar';decrypt(a.archive,payload);safe_extract(payload,root/'bundle');bundle=root/'bundle';dbs,envs=inspect_bundle(bundle)
   # Preserve original configs as protected material; never load source code from the export.
   config_archive=bundle/'configuration-and-code.tar.gz';safe_extract(config_archive,root/'source')
   kept={}
   for name in ('connections.local.private.json','connections.local.cloud.json','migration-policy.json'):
    path=root/'source'/name
    if path.exists():kept[name]=json.loads(path.read_text(encoding='utf-8-sig'))
   folder=Path('/backups/reutilizar');folder.mkdir(mode=0o700,parents=True,exist_ok=True)
   target=folder/'configuracion-original.private.json';target.write_text(json.dumps({'service_environments':envs,'configuration':kept}));target.chmod(0o600)
   from .migration_seeds import prepare
   inventory=json.loads((bundle/'inventory.private.json').read_text())
   service_vars,vault_values=prepare(bundle,inventory,envs,folder)
   references=set()
   for cfg in kept.values():
    if isinstance(cfg,dict):
     for account in cfg.get('senders',[])+cfg.get('inboxes',[]):
      references.update(v for k,v in account.items() if k.endswith('_env') and isinstance(v,str))
   all_env={}
   for source in envs.values():all_env.update(source)
   skip={'DATABASE_URL','HR_DATABASE_URL','CONNECTIONS_FILE','DATA_DIR','DEPLOYMENT_ENV','DEPLOYMENT_ROLE','AI_PROVIDER','AI_MODEL','PUBLIC_ORIGIN','APP_DOMAIN','OLLAMA_URL','OLLAMA_MODEL','DOCKER_PLATFORM'}
   for service,target_service in {'admin':'comercial','private-worker':'procesos','hr-sync':'odoo-personal','employee':'personal','receiver':'correo','hr-admin':'personal-admin'}.items():
    v=service_vars.setdefault(target_service,{})
    for key,value in envs.get(service,{}).items():
     if key not in skip and key.startswith(('ODOO_','ASANA_','META_','TELEGRAM_','SMTP_','IMAP_','HR_','INTEGRATION_','MFA_','SESSION_SECRET','PORTAL_IMAP_','INGRESS_PROCESS_FROM')):v[key]=value
    for key in ('SEND_ENABLED','CHATBOT_SEND_ENABLED','EXTERNAL_WRITES_ENABLED','HR_WRITES_AUTHORIZED','HR_ATTENDANCE_WRITES','HR_LEAVE_WRITES','HR_APPROVAL_WRITES','ALLOW_PAID_AI','ALLOW_WHATSAPP_TEMPLATES'):v[key]='false'
    v.update(SIMULATION_MODE='true',HR_SIMULATION='true')
   if 'employee' in envs:
    service_vars.setdefault('personal-admin',{}).update({k:v for k,v in envs['employee'].items() if k.startswith('HR_') and k!='HR_DATABASE_URL'})
    for key in ('HR_WRITES_AUTHORIZED','HR_ATTENDANCE_WRITES','HR_LEAVE_WRITES','HR_APPROVAL_WRITES'):service_vars['personal-admin'][key]='false'
   if 'connections.local.private.json' in kept:
    for service in ('procesos','correo'):service_vars.setdefault(service,{})['CONNECTIONS_PRIVATE_JSON']=json.dumps(kept['connections.local.private.json'])
   if 'connections.local.cloud.json' in kept:
    for service in ('comercial','webhooks'):service_vars.setdefault(service,{})['CONNECTIONS_PUBLIC_JSON']=json.dumps(kept['connections.local.cloud.json'])
   if 'migration-policy.json' in kept:service_vars.setdefault('procesos',{})['MIGRATION_POLICY_JSON']=json.dumps(kept['migration-policy.json'])
   for service in ('procesos','correo'):
    dest=service_vars.setdefault(service,{})
    for key in references:
     if key in vault_values:dest[key]=vault_values[key]
     elif key in all_env:dest[key]=all_env[key]
   service_vars.setdefault('procesos',{}).update(vault_values)
   for key in list(service_vars.get('comercial',{})):
    if key.startswith(('ODOO_','ASANA_','GMAIL_','GEMINI_','TELEGRAM_','SMTP_PASSWORD_','IMAP_PASSWORD_','PORTAL_IMAP_')):service_vars.setdefault('procesos',{}).setdefault(key,service_vars['comercial'].pop(key))
   preserved=folder/'variables-railway.private.json';preserved.write_text(json.dumps(service_vars));preserved.chmod(0o600)
   for group,(dump,expected) in dbs.items():
    run('pg_restore',urls[group],'--no-owner','--no-acl','--single-transaction','--exit-on-error','-d',urlsplit(urls[group]).path[1:],dump);verify_records(urls[group],expected)
   print(json.dumps({'ok':True,'records_verified':True,'configuration_preserved':str(target),'messages_enabled':False,'source_modified':False,'next':'Reutilizar configuración privada y volúmenes auxiliares; después ejecutar deploy.migrate'}))
 finally:
  if old is None:os.environ.pop('BACKUP_KEY',None)
  else:os.environ['BACKUP_KEY']=old
if __name__=='__main__':main()
