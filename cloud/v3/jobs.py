"""Private closed action dispatcher. UI requests never call privileged services directly."""
import json,secrets,os,hashlib
from datetime import timedelta
from urllib.parse import urlsplit
from ..core import now,MADRID
from ..connections import config,odoo,secret
from ..safe_http import json_request,request_bytes
from .schema import enabled

def discover_companies(store):
 from ..deployment import external_allowed
 external_allowed('consulta autorizada de empresas Odoo')
 url=secret('ODOO_URL').rstrip('/');host=urlsplit(url).hostname;headers={'Authorization':'bearer '+secret('ODOO_API_KEY'),'X-Odoo-Database':secret('ODOO_DB')}
 context=json_request(url+'/json/2/res.users/context_get',{},headers,hosts={host});uid=context.get('uid')
 if type(uid) is not int:raise ValueError('La API no ha confirmado la identidad del usuario técnico')
 users=json_request(url+'/json/2/res.users/read',{'ids':[uid],'fields':['company_ids']},headers,hosts={host})
 allowed=users[0]['company_ids']
 from .schema import EXPECTED_COMPANIES
 ids=[i for i in EXPECTED_COMPANIES if i in allowed]
 rows=json_request(url+'/json/2/res.company/search_read',{'domain':[['id','in',ids]],'fields':['id','name'],'context':{'allowed_company_ids':allowed}},headers,hosts={host})
 with store.db() as c:
  for row in rows:
   if row.get('id') in ids:c.execute("UPDATE v3_companies SET state=CASE WHEN state='authorized' THEN state ELSE 'verified' END WHERE id=?",(row['id'],))
 return {'verified_ids':[r['id'] for r in rows if r.get('id') in ids],'missing_ids':[i for i in EXPECTED_COMPANIES if i not in ids]}

def capture_run(store,company,search_id):
 from ..deployment import external_allowed
 from .capture import ingest
 if not enabled(store,company,'capture'):raise PermissionError('Captación desactivada para esta empresa')
 with store.db() as c:r=c.execute('SELECT * FROM v3_capture_searches WHERE id=? AND company=?',(search_id,company)).fetchone()
 if not r or not r['enabled']:raise ValueError('Búsqueda no activa o de otra empresa')
 data=json.loads(r['data']);url=data['url'];host=urlsplit(url).hostname
 if data.get('permission_confirmed') is not True:raise PermissionError('Fuente sin autorización registrada')
 external_allowed('lectura de fuente de captación autorizada')
 answer=request_bytes(url,hosts={host},max_bytes=4_000_000)
 if answer.status!=200:raise ValueError('Fuente no disponible; no se marca ningún anuncio como desaparecido')
 feed=json.loads(answer.body)
 rows=feed if isinstance(feed,list) else feed.get('records',[])
 if not isinstance(rows,list):raise ValueError('Formato de fuente no compatible; importar CSV o usar un feed JSON autorizado')
 return ingest(store,company,search_id,rows,complete=bool(isinstance(feed,dict) and feed.get('complete') is True))

def connection_check(company):
 from ..deployment import external_allowed
 external_allowed('diagnóstico de conexiones de solo lectura')
 import smtplib,imaplib,ssl
 result={}
 try:
  fields=odoo('account.analytic.account','fields_get',company,attributes=['type','selection'])
  result['odoo']={'state':'read_verified','x_is_property':fields.get('x_is_property',{}).get('type')=='boolean','commercial_state_field':bool(fields.get('x_studio_destino_comercial_1')),'chatbot_approval_fields':all(k in fields for k in ('x_bot_enabled','x_bot_review_hash','x_bot_reviewed_at'))}
 except Exception as e:result['odoo']={'state':'review','error':type(e).__name__}
 from ..asana_followup import Asana
 try:Asana().call('/users/me');result['asana']={'state':'read_verified'}
 except Exception as e:result['asana']={'state':'review','error':type(e).__name__}
 cfg=config()
 for sender in cfg.get('senders',[]):
  if sender.get('company')!=company or sender.get('channel')!='email':continue
  try:
   cls=smtplib.SMTP_SSL if sender.get('smtp_security','ssl')=='ssl' else smtplib.SMTP
   kwargs={'context':ssl.create_default_context()} if cls is smtplib.SMTP_SSL else {}
   with cls(sender['smtp_host'],int(sender.get('smtp_port',465)),timeout=15,**kwargs) as client:
    if cls is smtplib.SMTP:client.starttls(context=ssl.create_default_context())
    client.login(sender['smtp_user'],secret(sender['password_env']));client.noop()
   result['smtp:'+sender['id']]={'state':'authenticated_no_message_sent'}
  except Exception as e:result['smtp:'+sender['id']]={'state':'review','error':type(e).__name__}
 for account in cfg.get('inboxes',[]):
  if account.get('company')!=company:continue
  try:
   with imaplib.IMAP4_SSL(account['host'],int(account.get('port',993)),timeout=15) as mailbox:
    mailbox.login(account['user'],secret(account['password_env']));status,_=mailbox.select(account.get('folder','INBOX'),readonly=True)
    if status!='OK':raise ValueError('Buzón no disponible')
   result['imap:'+account['id']]={'state':'authenticated_readonly'}
  except Exception as e:result['imap:'+account['id']]={'state':'review','error':type(e).__name__}
 if os.getenv('OLLAMA_ENABLED')=='true':
  try:
   from ..ai import ollama_endpoint
   from urllib.request import Request,build_opener,ProxyHandler
   from ..safe_http import NoRedirect
   with build_opener(ProxyHandler({}),NoRedirect()).open(Request(ollama_endpoint()+'/api/tags'),timeout=8) as f:
    models=json.loads(f.read(200000))
   result['ollama']={'state':'reachable','configured_model_available':any(m.get('name')==os.getenv('OLLAMA_MODEL') for m in models.get('models',[]))}
  except Exception as e:result['ollama']={'state':'review','error':type(e).__name__}
 return result

def perform(store,row):
 data=json.loads(row['payload']);action=data['action'];body=data.get('data',{});company=row['company']
 if action=='discover_companies':return discover_companies(store)
 if company not in config().get('companies',[]):raise PermissionError('Empresa no autorizada')
 if action=='check_connections':return connection_check(company)
 if action=='console_read':
  from ..private_jobs import ACTIONS
  operation=body.get('operation');args=body.get('arguments') or {}
  if operation not in ACTIONS:raise PermissionError('Acción privada no permitida')
  if operation in ('catalog','public_property'):
   from ..connections import gateway
   fields={'query','limit'} if operation=='catalog' else {'referencia'}
   if set(args)-fields:raise ValueError('Parámetros de consulta no permitidos')
   return gateway(operation,company_id=company,**args)
  if args:raise ValueError('Consulta sin parámetros adicionales')
  if operation=='crm_leads':
   from ..crm import leads
   return leads(company)
  if operation=='crm_options':return {'users':odoo('res.users','search_read',company,domain=[['company_ids','in',[company]]],fields=['id','name'],limit=100),'stages':odoo('crm.stage','search_read',company,domain=[],fields=['id','name'],limit=100)}
  return connection_check(company)
 if action=='generate_copy':
  if set(body)!={'asset'}:raise ValueError('Solicitud de redacción inválida')
  with store.db() as c:asset=c.execute('SELECT * FROM assets WHERE id=? AND company=?',(body['asset'],company)).fetchone()
  if not asset:raise PermissionError('Activo inexistente o de otra empresa')
  from ..commercial_copy import generate
  return generate(store,asset)
 if action=='import_assets':
  from ..documents import import_assets
  return import_assets(store,company)
 if action=='verify_account':
  from .accounts import verify
  with store.db() as c:account=c.execute('SELECT * FROM v3_accounts WHERE id=? AND company=?',(body['id'],company)).fetchone()
  if not account:raise PermissionError('Cuenta no encontrada en la empresa')
  verify(store,dict(account));return {'state':'verified'}
 if action=='capture_run':return capture_run(store,company,body['id'])
 if action=='capture_export':
  from .capture_delivery import export
  return export(store,company)
 if action=='geo_lookup':
  from .cadastre import analyse_input
  if not enabled(store,company,'cadastre'):raise PermissionError('Catastro desactivado')
  value=analyse_input(body)
  with store.db() as c:c.execute('INSERT INTO v3_geo VALUES(?,?,?,?,?,?,?)',(secrets.token_hex(16),company,json.dumps(body),json.dumps(value),value.get('state','done'),row['actor'],now().isoformat()))
  return value
 raise ValueError('Acción privada no admitida')
