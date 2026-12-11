"""Production WSGI entry point. Run behind HTTPS reverse proxy only."""
import base64,functools,hmac,json,os,secrets,time,threading
from pathlib import Path
from datetime import datetime,timezone
from flask import Flask,request,jsonify,Response,send_file,g
from werkzeug.middleware.proxy_fix import ProxyFix
from .server import load_env
from .core import Store,MADRID,now
from .materials import Materials
from .runtime import Runtime
from .connections import config,gateway,odoo
from .vault import get as credential
from .asana_followup import sync_one

load_env()
from .deployment import validate_environment,validate_connections
validate_environment()
ROOT=Path(__file__).resolve().parent.parent
app=Flask(__name__,static_folder=None);app.config['MAX_CONTENT_LENGTH']=22*1024*1024
# Only Caddy is exposed publicly; proxy ports are on a private Docker network.
app.wsgi_app=ProxyFix(app.wsgi_app,x_for=1,x_proto=1,x_host=1)
data=Path(os.getenv('DATA_DIR','/data'));data.mkdir(parents=True,exist_ok=True)
store=Store(data/'cloud.sqlite');materials=Materials(store);runtime=Runtime(store)
password=os.getenv('PANEL_PASSWORD','')
if len(password)<24:raise RuntimeError('PANEL_PASSWORD necesita al menos 24 caracteres')
failures={};lock=threading.Lock()

from .auth import Auth
auth=Auth(app,store)
def protected(fn):return auth.require(fn)

@app.after_request
def headers(r):
 if request.method=='POST' and getattr(g,'user',None):
  with store.db() as c:store.audit(c,'http_action',{'actor':g.user['id'],'path':request.path,'status':r.status_code})
 r.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'self'; img-src 'self' https:; style-src 'self'; script-src 'self'; frame-ancestors 'none'; base-uri 'none'"});return r
@app.errorhandler(Exception)
def errors(e):
 from werkzeug.exceptions import HTTPException
 if isinstance(e,HTTPException):return jsonify(error=e.description),e.code
 if isinstance(e,PermissionError):return jsonify(error=str(e)[:200]),403
 if isinstance(e,(ValueError,KeyError,TypeError)):return jsonify(error=str(e)[:300]),400
 store.incident('http-error','technical','Error HTTP interno; revisar configuración y logs privados')
 return jsonify(error='Incidencia registrada'),500
@app.get('/health')
def health():return jsonify(ok=True,version='3.0.0',external_sends=runtime.enabled())
@app.route('/webhooks/meta',methods=['GET','POST'])
def meta():
 if request.method=='GET':
  if request.args.get('hub.mode')=='subscribe' and credential('META_VERIFY_TOKEN') and hmac.compare_digest(request.args.get('hub.verify_token',''),credential('META_VERIFY_TOKEN')):return Response(request.args.get('hub.challenge',''),content_type='text/plain')
  return jsonify(error='Verificación rechazada'),403
 try:store.webhook(request.get_data(),request.headers.get('X-Hub-Signature-256',''),credential('META_APP_SECRET'))
 except PermissionError:return jsonify(error='Firma incorrecta'),403
 return jsonify(ok=True)
@app.get('/d/<slug>')
def dossier(slug):
 page=materials.public(slug)
 return Response(page or 'Dossier no disponible',status=200 if page else 404,content_type='text/html; charset=utf-8')
@app.get('/f/<token>')
def shared_document(token):
 from .documents import Documents
 with store.db() as c:r=c.execute("SELECT d.id,d.filename,t.expires FROM document_tokens t JOIN documents d ON d.id=t.document JOIN document_sharing s ON s.document=d.id WHERE t.token=? AND t.company=d.company AND s.enabled=1 AND d.state='approved'",(token,)).fetchone()
 if not r or datetime.fromisoformat(r['expires'])<=now():return 'Enlace caducado o documento retirado',404
 return send_file(Documents(store).folder/(r['id']+'.pdf'),as_attachment=True,download_name=r['filename'])
@app.get('/dossier.css')
def css():return send_file(ROOT/'cloud/dossier.css')
@app.get('/media/<token>')
def media(token):
 if not all(c in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-.' for c in token):return '',404
 path=data/'media'/token
 if not path.is_file():return '',404
 return send_file(path)
@app.get('/')
@protected
def index():return send_file(ROOT/'cloud/panel.html')
@app.get('/<name>')
@protected
def static(name):
 if name not in ('panel.js','panel-extra.js','panel.css','workspace.css','workspace.js'):return '',404
 return send_file(ROOT/'cloud'/name)
@app.get('/api/state')
@protected
def state():
 allowed=set(json.loads(g.user['companies']))
 d=store.snapshot(sorted(allowed))
 marks=','.join('?' for _ in allowed) or 'NULL';params=sorted(allowed)
 with store.db() as c:
  d['materials']=[dict(r) for r in c.execute('SELECT m.campaign,m.slug,m.published FROM materials m JOIN campaigns ca ON ca.id=m.campaign WHERE ca.company IN ('+marks+')',params)]
  d['followups']=[dict(r) for r in c.execute('SELECT f.key,f.campaign,f.state,f.remote_id FROM followups f JOIN campaigns ca ON ca.id=f.campaign WHERE ca.company IN ('+marks+') ORDER BY f.key LIMIT 500',params)]
  d['outbound']=[dict(r) for r in c.execute('SELECT id,company,source,destination,state,provider_id FROM outbound WHERE company IN ('+marks+') ORDER BY created DESC LIMIT 100',params)]
 d['simulation']=os.getenv('SIMULATION_MODE','false')=='true'
 d['environment']=os.getenv('DEPLOYMENT_ENV','oracle')
 d['phase']='local-simulation' if d['simulation'] else 'separated-reception' if os.getenv('DEPLOYMENT_ROLE')=='cloud' else 'legacy-compatible'
 d['capabilities']={'campaign_delivery':runtime.enabled(),'autonomous_chatbot':runtime.enabled() and bool(store.setting('ai',{}).get('model') or os.getenv('GROQ_MODEL'))}
 from .pagination import page
 d['pagination']={'threads':page(store,'threads',sorted(allowed),500)['next_cursor']}
 for key in ('senders','threads','campaigns','outbound'):d[key]=[r for r in d[key] if r.get('company') in allowed]
 threadids={r['id'] for r in d['threads']};campaignids={r['id'] for r in d['campaigns']}
 d['events']=[r for r in d['events'] if r['thread'] in threadids]
 d['jobs']=[r for r in d['jobs'] if r['campaign'] in campaignids]
 d['materials']=[r for r in d['materials'] if r['campaign'] in campaignids]
 d['followups']=[r for r in d['followups'] if r['campaign'] in campaignids]
 d['appointments']=[r for r in d['appointments'] if json.loads(r['detail']).get('company_id') in allowed]
 if g.user['role']!='admin' or not set(config().get('companies',[])).issubset(allowed):d['incidents']=[]
 return jsonify(d)
@app.get('/api/intake/overview')
@protected
def intake_overview():
 allowed=sorted(json.loads(g.user['companies'])); marks=','.join('?' for _ in allowed) or 'NULL'
 with store.db() as c:
  entries=[]
  for row in c.execute('SELECT id,company,data,state FROM portal_inquiries WHERE company IN ('+marks+') ORDER BY created DESC LIMIT 100',allowed):
   payload=json.loads(row['data']);entries.append({'id':row['id'],'state':row['state'],'portal':payload.get('origin',''),'reference':payload.get('reference','')})
  handoffs=[dict(r) for r in c.execute("SELECT i.id,i.detail,i.state,t.id AS thread,t.destination FROM incidents i JOIN events e ON i.id='handoff:' || e.id JOIN threads t ON t.id=e.thread WHERE t.company IN ("+marks+") AND i.state='pending' LIMIT 100",allowed)]
  # Private Telegram pilot IDs contain only a company and an opaque chat hash.
  for company in allowed:
   handoffs.extend(dict(r) for r in c.execute("SELECT id,detail,state FROM incidents WHERE id LIKE ? AND state='pending' LIMIT 100",('telegram-handoff:'+str(company)+':%',)))
 return jsonify(entries=entries,handoffs=handoffs)

@app.post('/api/intake/resolve')
@protected
def intake_resolve():
 identifier=str((request.get_json() or {}).get('id',''));allowed=sorted(json.loads(g.user['companies']))
 with store.db() as c:
  row=c.execute("SELECT t.company FROM incidents i JOIN events e ON i.id='handoff:' || e.id JOIN threads t ON t.id=e.thread WHERE i.id=?",(identifier,)).fetchone()
  permitted=bool(row and row['company'] in allowed) or any(identifier.startswith('telegram-handoff:'+str(company)+':') for company in allowed)
  if not permitted:raise PermissionError('Solicitud fuera de tus compañías')
  changed=c.execute("UPDATE incidents SET state='resolved' WHERE id=? AND state='pending'",(identifier,)).rowcount
  if changed:store.audit(c,'handoff_resolved',{'actor':g.user['id'],'id':identifier})
 return jsonify(ok=True,changed=bool(changed))

@app.get('/api/materials')
@protected
def material_get():
 with store.db() as c:r=c.execute('SELECT company FROM campaigns WHERE id=?',(request.args['campaign'],)).fetchone()
 if not r:raise ValueError('Campaña no encontrada')
 auth.allow(r['company']);return jsonify(materials.get(request.args['campaign']))
@app.get('/api/catalog')
@protected
def catalog():
 company=auth.allow(request.args['company']);data={'query':request.args.get('q','')[:200],'limit':20}
 if os.getenv('DEPLOYMENT_ENV')=='railway':
  from .private_jobs import submit
  return jsonify(submit(store,g.user['id'],company,'catalog',data))
 return jsonify(gateway('catalog',company_id=company,**data))
@app.get('/api/property')
@protected
def property_get():
 company=auth.allow(request.args['company']);data={'referencia':request.args['reference'][:200]}
 if os.getenv('DEPLOYMENT_ENV')=='railway':
  from .private_jobs import submit
  return jsonify(submit(store,g.user['id'],company,'public_property',data))
 return jsonify(gateway('public_property',company_id=company,**data))
@app.post('/api/<path:action>')
@protected
def mutation(action):
 d=request.get_json()
 if action=='contacts/import':
  import csv,io,re
  from .core import phone
  sample=d['csv'].lstrip('\ufeff')
  try:dialect=csv.Sniffer().sniff(sample[:4096],delimiters=',;\t')
  except csv.Error:dialect=csv.excel
  records=list(csv.DictReader(io.StringIO(sample),dialect=dialect));destinations=[];contacts={};skipped=[];by_channel={'whatsapp':{},'email':{}}
  if len(records)>10000:raise ValueError('Máximo 10000 filas por importación')
  for index,row in enumerate(records,2):
   row={k.strip().lower():str(v or '').strip().lstrip("'") for k,v in row.items() if k}
   name=row.get('nombre') or row.get('fullname') or row.get('name','')
   mail=row.get('correo electrónico') or row.get('email') or row.get('correo','')
   rawphone=row.get('teléfono') or row.get('telefono') or row.get('phones') or row.get('phone','')
   try:number=phone(rawphone) if rawphone else ''
   except ValueError:number=''
   if mail and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',mail):mail=''
   person={'name':name,'email':mail.lower(),'phone':number}
   if number:by_channel['whatsapp'][number]=person
   if mail:by_channel['email'][mail.lower()]=person
   dest=number if d['channel']=='whatsapp' else mail.lower()
   if not dest:skipped.append(index);continue
   if dest not in contacts:destinations.append(dest)
   contacts[dest]={'name':name,'email':mail.lower(),'phone':number}
  return jsonify(destinations=destinations,contacts=contacts,skipped_rows=skipped,by_channel={k:list(v) for k,v in by_channel.items()},contacts_by_channel=by_channel)
 elif action=='senders':store.add_sender(d)
 elif action=='threads/control':store.control(d['id'],d['control'])
 elif action=='threads/optout':store.stop(d['id'])
 elif action=='threads/bind':runtime.bind(d['id'],d,activate=d.get('activate',False))
 elif action=='settings':
  if d['key'] not in ('portal_routes','budget','policy','send_limits'):raise ValueError('Usa el formulario específico para esa configuración')
  if d['key']=='send_limits' and (set(d['value'])!={'hourly','daily','contact_hours'} or any(type(v) is not int or not 1<=v<=100000 for v in d['value'].values())):raise ValueError('Límites positivos obligatorios')
  store.configure(d['key'],d['value'])
 elif action=='campaigns':
  if 'local_due' in d:
   naive=datetime.fromisoformat(d.pop('local_due'));dt=naive.replace(tzinfo=MADRID)
   if naive.tzinfo or dt.astimezone(timezone.utc).astimezone(MADRID).replace(tzinfo=None)!=naive or dt.utcoffset()!=naive.replace(tzinfo=MADRID,fold=1).utcoffset():raise ValueError('Hora ambigua o inexistente; selecciona otra')
   d['due']=dt.isoformat()
  store.campaign(d)
 elif action=='campaigns/sender':
  with store.db() as c:
   campaign=c.execute('SELECT * FROM campaigns WHERE id=?',(d['id'],)).fetchone();sender=c.execute('SELECT * FROM senders WHERE id=? AND enabled=1',(d['sender'],)).fetchone()
   if not campaign or campaign['state'] not in ('draft','paused','expired') or not sender or sender['company']!=campaign['company']:raise ValueError('Campaña o remitente no editable')
   old=c.execute('SELECT channel FROM senders WHERE id=?',(campaign['sender'],)).fetchone()
   if old['channel']!=sender['channel']:raise ValueError('Mantén el canal de los destinatarios; crea otra campaña para otro canal')
   c.execute("UPDATE campaigns SET sender=?,state='draft',approved_at=NULL WHERE id=?",(d['sender'],d['id']))
   from .campaign_guard import invalidate_prepared
   invalidate_prepared(c,d['id'])
 elif action=='campaigns/retry_unsent':
  with store.db() as c:
   r=c.execute('SELECT state FROM campaigns WHERE id=?',(d['id'],)).fetchone()
   if not r or r['state'] not in ('draft','paused','processed'):raise ValueError('Pausa la campaña antes de preparar reintentos')
   from .campaign_guard import invalidate_prepared
   invalidate_prepared(c,d['id'])
   c.execute("UPDATE campaigns SET state='draft',approved_at=NULL WHERE id=?",(d['id'],))
   store.audit(c,'retry_definite_unsent',{'campaign':d['id'],'actor':g.user['id']})
 elif action=='campaigns/approve':
  from .campaign_guard import approve
  approve(store,d['id'],g.user['id'])
 elif action=='campaigns/action':store.change_campaign(d['id'],d['action'],d.get('due'))
 elif action=='campaigns/content':
  with store.db() as c:
   r=c.execute('SELECT state FROM campaigns WHERE id=?',(d['id'],)).fetchone()
   if not r or r['state'] not in ('draft','paused','expired'):raise ValueError('Pausa antes de editar')
   c.execute("UPDATE campaigns SET content=?,state='draft',approved_at=NULL WHERE id=?",(json.dumps(d['content']),d['id']))
   from .campaign_guard import invalidate_prepared
   invalidate_prepared(c,d['id'])
 elif action=='materials':return jsonify(materials.save(d))
 elif action=='materials/publish':materials.publish(d['campaign'],d['enabled'])
 elif action=='followups/sync':
  with store.db() as c:r=c.execute('SELECT ca.company FROM followups f JOIN campaigns ca ON ca.id=f.campaign WHERE f.key=?',(d['key'],)).fetchone()
  if not r:raise ValueError('Seguimiento no encontrado')
  auth.allow(r['company']);return jsonify(sync_one(materials,d['key']))
 elif action=='appointments':
  if int(d['company_id']) not in config()['companies']:raise ValueError('Compañía no permitida')
  store.appointment(d)
 elif action=='media/upload':
  import binascii
  ext=d['type'];raw=base64.b64decode(d['base64'],validate=True)
  if len(raw)>7_000_000:raise ValueError('Archivo demasiado grande')
  valid={'png':raw.startswith(b'\x89PNG\r\n\x1a\n'),'jpg':raw.startswith(b'\xff\xd8\xff'),'pdf':raw.startswith(b'%PDF-')}
  if not valid.get(ext):raise ValueError('Formato incorrecto; admite PNG, JPG o PDF')
  token=secrets.token_urlsafe(24)+'.'+ext;folder=data/'media';folder.mkdir(exist_ok=True);(folder/token).write_bytes(raw)
  return jsonify(url=config()['public_url'].rstrip('/')+'/media/'+token,type='document' if ext=='pdf' else 'image',filename=d.get('filename','adjunto.'+ext))
 elif action=='setup/diagnostic':return jsonify(gateway('diagnostic',company_id=int(d['company_id'])))
 else:return jsonify(error='Acción desconocida'),404
 return jsonify(ok=True)

from .console_api import register
register(app,store,runtime,auth,protected)

@app.post('/webhooks/mailgun')
def mailgun_webhook():
 from .tracking import mailgun
 return jsonify(mailgun(store,request.get_json() or {}))

from .workspace_api import register as register_workspace
register_workspace(app,store,runtime,auth,protected)

from .v3.api import register as register_v3
register_v3(app,store,runtime,auth,protected)
