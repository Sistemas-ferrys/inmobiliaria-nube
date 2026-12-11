"""One-time local configuration assistant. Reuses imported values and generates
only missing infrastructure secrets. Writes outside the repository by default.
No network calls, account creation, provider writes, or deployment.
"""
import argparse,base64,json,secrets,string
from pathlib import Path
from urllib.parse import urlsplit

def main():
 p=argparse.ArgumentParser();p.add_argument('--output',default='../InmobiliariaRailwayPrivado/variables.private.json');p.add_argument('--reuse');p.add_argument('--office-cidrs',required=True);p.add_argument('--commercial-origin',required=True);p.add_argument('--personal-origin',required=True);p.add_argument('--hr-admin-origin',required=True);p.add_argument('--webhook-origin',required=True);a=p.parse_args()
 from updater.engine import private_dir
 from deploy.config import office_cidrs
 import os
 previous=os.environ.get('OFFICE_CIDRS');os.environ['OFFICE_CIDRS']=a.office_cidrs;office_cidrs()
 if previous is None:os.environ.pop('OFFICE_CIDRS',None)
 else:os.environ['OFFICE_CIDRS']=previous
 origins=[a.commercial_origin,a.personal_origin,a.hr_admin_origin,a.webhook_origin]
 if len(set(origins))!=4:raise ValueError('Usa cuatro orígenes diferentes')
 for value in origins:
  u=urlsplit(value)
  if u.scheme!='https' or not u.netloc or u.path not in ('','/'):raise ValueError('Origen HTTPS inválido')
 out=Path(a.output).resolve();private_dir(out.parent)
 existing=json.loads(out.read_text()) if out.exists() else {}
 imported=json.loads(Path(a.reuse).read_text(encoding='utf-8-sig')) if a.reuse else {}
 values={k:{**existing.get(k,{}),**v} for k,v in imported.items()};values.update({k:v for k,v in existing.items() if k not in values})
 def random():return ''.join(secrets.choice(string.ascii_letters+string.digits) for _ in range(48))
 def fernet():return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
 old=values.get('mantenimiento',{});pg={k:old.get(k) or random() for k in ('PG_ADMIN_PASSWORD','PG_PRIVATE_PASSWORD','PG_INGRESS_PASSWORD','PG_RECEIVER_PASSWORD','HR_APP_PASSWORD')}
 comm_mfa=values.get('comercial',{}).get('MFA_ENCRYPTION_KEY') or fernet();hr_mfa=values.get('personal',{}).get('MFA_ENCRYPTION_KEY') or fernet();master=values.get('procesos',{}).get('INTEGRATION_MASTER_KEY') or fernet();public_master=values.get('comercial',{}).get('INTEGRATION_MASTER_KEY') or fernet()
 roles={k:f"postgresql://{role}:{pg[pw]}@${{{{{db}.PGHOST}}}}:${{{{{db}.PGPORT}}}}/${{{{{db}.PGDATABASE}}}}" for k,role,pw,db in [('admin','patrimonio_admin','PG_ADMIN_PASSWORD','comercial-db'),('private','patrimonio_private','PG_PRIVATE_PASSWORD','comercial-db'),('ingress','patrimonio_ingress','PG_INGRESS_PASSWORD','comercial-db'),('hr','hr_app','HR_APP_PASSWORD','personal-db')]}
 cfg=json.dumps({'companies':[24,26,27,28,29,30,31,50],'public_url':a.webhook_origin,'senders':[],'inboxes':[]});asset=values.get('comercial',{}).get('PUBLIC_ASSET_SECRET') or random()
 specs=json.loads((Path(__file__).resolve().parents[1]/'railway/services.json').read_text())['services']
 for service,spec in specs.items():
  if 'kind' not in spec:continue
  kind=spec['kind'];defaults={'SERVICE_KIND':kind,'PORT':'8080','SIMULATION_MODE':'true','SEND_ENABLED':'false','CHATBOT_SEND_ENABLED':'false','EXTERNAL_WRITES_ENABLED':'false','EXTERNAL_ACTIONS_AUTHORIZED':'false','ALLOW_PAID_AI':'false','AI_PROVIDER':'gemini','AI_MODEL':'pending-configuration','HR_SIMULATION':'true','HR_READ_AUTHORIZED':'false','HR_WRITES_AUTHORIZED':'false','HR_ATTENDANCE_WRITES':'false','HR_LEAVE_WRITES':'false','HR_APPROVAL_WRITES':'false','ALLOW_WHATSAPP_TEMPLATES':'false','MAIL_READ_AUTHORIZED':'false','HR_IMPORT_COMPANY_IDS':'24,26,27,28,29,30,31,50','HR_ADMIN_COMPANY_IDS':'24,26,27,28,29,30,31,50','RAILWAY_DOCKERFILE_PATH':'Dockerfile.railway','PUBLIC_ASSETS_ORIGIN':a.webhook_origin}
  if kind=='maintenance':defaults.update(pg,AUTOMATIC_BACKUP_AUTHORIZED='false',COMMERCIAL_OWNER_URL='${{comercial-db.DATABASE_URL}}',PERSONAL_OWNER_URL='${{personal-db.DATABASE_URL}}',BACKUP_KEY=old.get('BACKUP_KEY') or fernet(),MIGRATION_AUTHORIZED='false',HR_AUDIT_KEY=values.get('personal',{}).get('HR_AUDIT_KEY') or random(),HR_BOOTSTRAP_PASSWORD=old.get('HR_BOOTSTRAP_PASSWORD') or random())
  elif kind in ('personal','personal-admin','hr-sync','hr-review'):defaults.update(HR_DATABASE_URL=roles['hr'],MFA_ENCRYPTION_KEY=hr_mfa,HR_AUDIT_KEY=values.get('personal',{}).get('HR_AUDIT_KEY') or random(),HR_TYPED_BALANCES='true',HR_IMPORT_EMPLOYEES='true')
  else:defaults.update(DATABASE_URL=roles['admin' if kind=='admin' else 'ingress' if kind=='ingress' else 'private'],INTEGRATION_MASTER_KEY=public_master if kind in ('admin','ingress') else master,CONNECTIONS_PUBLIC_JSON=cfg,DATA_DIR='/private' if kind=='worker' else '/data')
  if kind in ('worker','mail'):defaults['CONNECTIONS_PRIVATE_JSON']=cfg
  if kind=='worker':defaults.update(V3_ENABLED='true',ENABLE_INTERFACE_READS='true')
  if kind=='admin':defaults.update(MFA_ENCRYPTION_KEY=comm_mfa,PANEL_PASSWORD=random(),SESSION_SECRET=random(),BOOTSTRAP_ADMIN_USER='armando',AUTHORIZED_COMPANY_IDS='24,26,27,28,29,30,31,50',IS_ADMIN_PANEL='true',HR_PORTAL_URL=a.personal_origin)
  if kind in ('admin','ingress'):defaults['PUBLIC_ASSET_SECRET']=asset
  if kind=='ingress':defaults.update(ASSET_BACKEND_HOST='comercial.railway.internal',ASSET_BACKEND_PORT='8080')
  if kind in ('admin','personal-admin'):defaults.update(OFFICE_CIDRS=a.office_cidrs,EDGE_IP_RULES_CONFIRMED='false')
  defaults['PUBLIC_ORIGIN']={'admin':a.commercial_origin,'personal':a.personal_origin,'personal-admin':a.hr_admin_origin}.get(kind,a.webhook_origin)
  values[service]={**defaults,**values.get(service,{})}
 # Audit key must be shared between the two HR web services and the sync/review worker.
 audit=values['personal']['HR_AUDIT_KEY']
 for service in ('personal','personal-admin','odoo-personal','revision-horas'):values[service]['HR_AUDIT_KEY']=audit
 values['mantenimiento']['HR_AUDIT_KEY']=audit
 out.write_text(json.dumps(values,indent=2,ensure_ascii=False)+'\n');out.chmod(0o600)
 print('Configuración privada generada conservando valores existentes: '+str(out));print('No se han creado servicios ni aplicado variables en Railway')
if __name__=='__main__':main()
