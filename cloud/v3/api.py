import csv,hashlib,io,json,re,secrets,unicodedata
from datetime import timedelta
from pathlib import Path
from flask import g,request,jsonify,send_file,Response
from ..core import now
from .schema import MODULES

def register(app,store,runtime,auth,protected):
 root=Path(__file__).resolve().parent
 def admin():
  if g.user['role']!='admin':raise PermissionError('Requiere administración técnica')
 def global_admin():
  admin()
  from ..connections import config
  if not set(config().get('companies',[])).issubset(set(json.loads(g.user['companies']))):raise PermissionError('La configuración de cuentas y credenciales compartidas requiere administración global')
 def company(body=None):
  value=(body or {}).get('company') or request.args.get('company')
  if isinstance(value,bool):raise ValueError('Empresa inválida')
  return auth.allow(int(value))
 def queue(action,co,data):
  identifier=secrets.token_hex(16)
  with store.db() as c:
   c.execute('INSERT INTO interface_jobs VALUES(?,?,?,?,?,?,?,?,?,?)',(identifier,co,g.user['id'],'v3',json.dumps({'action':action,'data':data}),'pending','{}','',now().isoformat(),(now()+timedelta(hours=24)).isoformat()))
   store.audit(c,'v3_private_job',{'id':identifier,'company':co,'actor':g.user['id'],'action':action})
  return identifier
 @app.get('/v3',endpoint='v3_dashboard')
 @protected
 def dashboard():return send_file(root/'dashboard.html')
 @app.get('/v3.js',endpoint='v3_code')
 @protected
 def code():return send_file(root/'dashboard.js')
 @app.get('/api/v3/state',endpoint='v3_state')
 @protected
 def state():
  co=company();result={}
  with store.db() as c:
   for table in ('v3_modules','v3_accounts','v3_cases','v3_capture_searches','v3_capture_candidates','v3_capture_reports','v3_investments','v3_geo'):
    if table in ('v3_investments','v3_accounts','v3_capture_searches') and g.user['role']!='admin':
     result[table]=[];continue
    result[table]=[dict(r) for r in c.execute('SELECT * FROM '+table+' WHERE company=? LIMIT 500',(co,))]
   result['jobs']=[{k:r[k] for k in ('id','kind','state','result','error','created')} for r in c.execute("SELECT * FROM interface_jobs WHERE company=? AND kind='v3' ORDER BY created DESC LIMIT 50",(co,))]
   result['companies']=[dict(r) for r in c.execute('SELECT * FROM v3_companies ORDER BY id')]
   result['secrets']=[{k:r[k] for k in ('id','name','state','error','created')} for r in c.execute('SELECT * FROM v3_secrets_requests WHERE company=? ORDER BY created DESC LIMIT 25',(co,))] if g.user['role']=='admin' else []
  result.update(version='3.0.0',modules=sorted(MODULES),can_admin=g.user['role']=='admin')
  return jsonify(result)
 @app.post('/api/v3/action',endpoint='v3_action')
 @protected
 def action():
  d=request.get_json();admin();co=company(d);kind=d.get('action');data=d.get('data') or {}
  if not isinstance(data,dict):raise ValueError('Datos no válidos')
  if kind=='module':
   if data.get('module') not in MODULES or type(data.get('enabled')) is not bool or data.get('confirmation') is not True:raise ValueError('Confirma el cambio del módulo')
   with store.db() as c:
    c.execute('INSERT INTO v3_modules VALUES(?,?,?,?,?) ON CONFLICT(company,module) DO UPDATE SET enabled=excluded.enabled,actor=excluded.actor,updated=excluded.updated',(co,data['module'],int(data['enabled']),g.user['id'],now().isoformat()))
    store.audit(c,'v3_module_changed',{'company':co,'module':data['module'],'enabled':data['enabled'],'actor':g.user['id']})
  elif kind=='account':
   global_admin()
   from .accounts import save
   save(store,co,data,g.user['id'])
  elif kind=='account_pause':
   with store.db() as c:
    c.execute('UPDATE v3_accounts SET enabled=0 WHERE id=? AND company=?',(data['id'],co));c.execute('UPDATE senders SET enabled=0 WHERE id=? AND company=?',(data['id'],co))
  elif kind=='secret':
   global_admin()
   from .credentials import submit
   identifier=submit(store,co,data['name'],data['value'],g.user['id']);return jsonify(id=identifier,state='pending')
  elif kind=='authorize_companies':
   if data.get('confirmation') is not True:raise ValueError('Confirma la incorporación de empresas verificadas')
   from ..connections import config
   if not set(config().get('companies',[])).issubset(set(json.loads(g.user['companies']))):raise PermissionError('Solo el administrador global puede incorporar empresas')
   with store.db() as c:
    ids=[r[0] for r in c.execute("SELECT id FROM v3_companies WHERE state IN ('verified','authorized')")]
    if not ids:raise ValueError('Ejecuta primero la comprobación de empresas de Odoo')
    c.execute("UPDATE v3_companies SET state='authorized' WHERE state='verified'")
    own=sorted(set(json.loads(g.user['companies']))|set(ids));c.execute('UPDATE auth_users SET companies=? WHERE id=?',(json.dumps(own),g.user['id']))
    store.audit(c,'v3_companies_authorized',{'ids':ids,'actor':g.user['id'],'other_users_unchanged':True})
   return jsonify(ok=True,relogin=True)
  elif kind=='capture_search':
   from .capture import canonical
   url=canonical(data['url'])
   from urllib.parse import parse_qsl,urlsplit
   if any(k.lower() in ('token','key','password','secret','api_key') for k,_ in parse_qsl(urlsplit(url).query)):raise ValueError('No guardes claves en la URL; configura una fuente pública autorizada')
   if data.get('permission_confirmed') is not True:raise ValueError('Confirma autorización de la fuente')
   identifier=data.get('id') or secrets.token_hex(16)
   with store.db() as c:
    old=c.execute('SELECT company FROM v3_capture_searches WHERE id=?',(identifier,)).fetchone()
    if old and old[0]!=co:raise PermissionError('Búsqueda de otra empresa')
    c.execute('INSERT INTO v3_capture_searches VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,data=excluded.data,enabled=excluded.enabled,updated=excluded.updated',(identifier,co,str(data['name'])[:150],json.dumps({'url':url,'permission_confirmed':True}),int(bool(data.get('enabled',False))),now().isoformat()))
  elif kind=='capture_import':
   from .capture import ingest
   rows=data.get('records')
   if not isinstance(rows,list):
    text=data.get('csv','')
    if not isinstance(text,str) or len(text)>3_000_000:raise ValueError('CSV demasiado grande')
    if not text.strip():raise ValueError('El CSV está vacío')
    delimiter=';' if text.splitlines()[0].count(';')>text.splitlines()[0].count(',') else ','
    rows=[]
    def norm(k):return ''.join(ch for ch in unicodedata.normalize('NFKD',k).lower() if ch.isalnum())
    aliases={'url':'url','enlace':'url','urldelanuncio':'url','precio':'price','price':'price','municipio':'municipality','ubicacion':'municipality','fuente':'source','referencia':'reference','superficie':'area','seguimiento':'followup','provincia':'province'}
    for record in csv.DictReader(io.StringIO(text.lstrip('\ufeff')),delimiter=delimiter):
     item={aliases.get(norm(k),norm(k)):v for k,v in record.items() if k}
     if item.get('price') not in (None,''):
      value=re.sub(r'[^0-9.,-]','',item['price']);value=value.replace('.','').replace(',','.') if ',' in value else value.replace('.','') if re.fullmatch(r'-?\d{1,3}(?:\.\d{3})+',value) else value;item['price']=float(value)
     else:item['price']=None
     rows.append(item)
   return jsonify(ingest(store,co,'manual-import',rows,complete=False))
  elif kind=='candidate_update':
   allowed={'id','state','priority','followup'}
   if set(data)-allowed or not data.get('id'):raise ValueError('Campos de seguimiento no válidos')
   if data.get('state') not in ('active','discarded','missing_unconfirmed','pending_validation','followup') or data.get('priority') not in ('high','medium','low','pending_validation'):raise ValueError('Estado o prioridad no válida')
   with store.db() as c:
    old=c.execute('SELECT data FROM v3_capture_candidates WHERE id=? AND company=?',(data['id'],co)).fetchone()
    if not old:raise PermissionError('Candidato de otra empresa o inexistente')
    record=json.loads(old[0]);record['followup']=str(data.get('followup',''))[:5000]
    c.execute('UPDATE v3_capture_candidates SET data=?,state=?,priority=? WHERE id=? AND company=?',(json.dumps(record,ensure_ascii=False),data['state'],data['priority'],data['id'],co))
    c.execute('INSERT INTO v3_capture_observations VALUES(?,?,?,?,?,?)',(secrets.token_hex(16),co,data['id'],'human_followup',json.dumps({**data,'actor':g.user['id']}),now().isoformat()))
    c.execute("UPDATE v3_capture_reports SET document_state='pending' WHERE company=?",(co,))
  elif kind=='investment':
   from .investments import analyse
   result=analyse(data);identifier=secrets.token_hex(16)
   with store.db() as c:c.execute('INSERT INTO v3_investments VALUES(?,?,?,?,?,?,?)',(identifier,co,data.get('candidate'),json.dumps(data),json.dumps(result),g.user['id'],now().isoformat()))
   return jsonify(result)
  elif kind=='case_complete':
   with store.db() as c:c.execute("UPDATE v3_cases SET state='closed' WHERE id=? AND company=?",(data['id'],co))
  elif kind in ('verify_account','discover_companies','check_connections','capture_run','capture_export','geo_lookup'):
   if kind in ('verify_account','discover_companies'):global_admin()
   if len(json.dumps(data))>10000:raise ValueError('Solicitud demasiado grande')
   return jsonify(job=queue(kind,co,data),state='pending')
  else:raise ValueError('Acción V3 desconocida')
  return jsonify(ok=True)
 @app.get('/api/v3/capture.xlsx',endpoint='v3_excel')
 @protected
 def excel():
  from .capture import workbook
  co=company();return Response(workbook(store,co),mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename="Captacion-'+str(co)+'.xlsx"'})
