import json,os,ipaddress
from pathlib import Path
KINDS={'admin','personal','personal-admin','ingress','worker','mail','hr-sync','hr-review','migrate','maintenance','backup'}
BLOCKED=('SEND_ENABLED','CHATBOT_SEND_ENABLED','EXTERNAL_WRITES_ENABLED','HR_WRITES_AUTHORIZED','HR_ATTENDANCE_WRITES','HR_LEAVE_WRITES','HR_APPROVAL_WRITES','ALLOW_WHATSAPP_TEMPLATES','ENABLE_APPROVED_CAMPAIGNS')
def defaults():
 os.environ['DEPLOYMENT_ENV']='railway';os.environ['REQUIRE_POSTGRES']='true';os.environ['HR_REQUIRE_POSTGRES']='true';os.environ['APP_SCHEMA_MANAGED']='true'
 os.environ['ALLOW_BASIC_AUTH']='false';os.environ['COOKIE_SECURE']='true';os.environ['HR_COOKIE_SECURE']='true';os.environ['INMO_PRODUCTION_ENTRY']='true'
 os.environ.setdefault('SIMULATION_MODE','true');os.environ.setdefault('HR_SIMULATION','true')
 for name in BLOCKED:os.environ.setdefault(name,'false')
 os.environ.setdefault('AI_PROVIDER','gemini');os.environ.setdefault('AI_MODEL','pending-configuration');os.environ.setdefault('ALLOW_PAID_AI','false')
 os.environ.setdefault('ALLOW_UNGUARDED_AI_TEXT','false');os.environ.setdefault('ALLOW_WHATSAPP_TEMPLATES','false')
 os.environ.setdefault('DATA_DIR','/data');os.environ.setdefault('HR_DATA_DIR','/hr-data')
 if os.getenv('SIMULATION_MODE')=='true' and any(os.environ[k]=='true' for k in BLOCKED):raise ValueError('Simulación exige operaciones externas desactivadas')
 if os.getenv('ALLOW_PAID_AI')=='true' and (not os.getenv('AI_MODEL') or os.getenv('AI_MODEL')=='pending-configuration' or os.getenv('AI_PROVIDER')!='gemini'):raise ValueError('Configura un modelo Gemini válido antes de autorizar IA')
 for key in ('DATABASE_URL','HR_DATABASE_URL'):
  if os.getenv(key) and not os.getenv(key).startswith(('postgresql://','postgres://')):raise ValueError('PostgreSQL obligatorio para '+key)

def materialize_config():
 key='CONNECTIONS_PRIVATE_JSON' if os.getenv('SERVICE_KIND') in ('worker','mail') else 'CONNECTIONS_PUBLIC_JSON'
 value=os.getenv(key)
 if value:
  cfg=json.loads(value)
  if not isinstance(cfg,dict) or not cfg.get('companies') or any(type(c) is not int or c<=0 for c in cfg['companies']):raise ValueError('Configuración de compañías inválida')
  if os.getenv('PUBLIC_ASSETS_ORIGIN'):
   from urllib.parse import urlsplit
   u=urlsplit(os.environ['PUBLIC_ASSETS_ORIGIN'])
   if u.scheme!='https' or not u.netloc or u.path not in ('','/'):raise ValueError('PUBLIC_ASSETS_ORIGIN inválido')
   cfg['public_url']=os.environ['PUBLIC_ASSETS_ORIGIN']
  # Inline provider credentials are prohibited; accounts contain variable references.
  def validate(v):
   if isinstance(v,dict):
    if any(k.lower() in ('password','token','api_key','client_secret','refresh_token') for k in v):raise ValueError('Usa referencias *_env para las credenciales')
    for child in v.values():validate(child)
   elif isinstance(v,list):
    for child in v:validate(child)
  validate(cfg);root=Path(os.environ['DATA_DIR']);root.mkdir(parents=True,exist_ok=True);p=root/'connections.runtime.json';p.write_text(json.dumps(cfg));p.chmod(0o600);os.environ['CONNECTIONS_FILE']=str(p)
 if os.getenv('MIGRATION_POLICY_JSON'):
  p=Path(os.environ['DATA_DIR'])/'migration-policy.runtime.json';p.write_text(os.environ['MIGRATION_POLICY_JSON']);p.chmod(0o600);os.environ['MIGRATION_POLICY_FILE']=str(p)

def office_cidrs():
 values=os.getenv('OFFICE_CIDRS','').replace(',',' ').split()
 if not values:raise ValueError('Falta OFFICE_CIDRS; el panel privado no se publica sin restricción')
 result=[ipaddress.ip_network(v,strict=False) for v in values]
 if any(n.prefixlen==0 for n in result):raise ValueError('No se permite autorizar Internet completo')
 return result
