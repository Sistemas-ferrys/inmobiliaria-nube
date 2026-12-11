"""Service contact permissions and explicit promotional opt-in are independent.

No permission is inferred from a phone number, an enquiry, read receipt or AI.
"""
import hashlib,html,json,re,secrets,time,unicodedata,math
from datetime import datetime,timedelta
from .core import now,MADRID,phone

OFFER='¿Quieres que te envíe, en nombre de Patrimonio Plus, como máximo una vez al mes, propiedades que encajen con tus preferencias? Responde SÍ para aceptar. Puedes dejar de recibir ofertas en cualquier momento escribiendo BAJA.'
MANAGED_TAGS=('Nube | Busca alquiler','Nube | Busca compra','Nube | Presupuesto definido','Nube | Zonas definidas','Nube | Dormitorios definidos','Nube | Tipología definida')
EXTRAS={'ascensor','aire_acondicionado','calefaccion','garaje','garaje_incluido_en_el_precio','piscina','jardin','amueblado','cocina_equipada','trastero','trastero_incluido_en_el_precio','terraza','mascotas'}
def validated_preferences(value):
 if not isinstance(value,dict) or set(value)-{'operacion','precio_max','dormitorios_min','zonas','tipos','extras','rechazados','otros_requisitos'}:raise ValueError('Preferencias desconocidas')
 result={}
 for key,item in value.items():
  if item is None and key!='rechazados':result[key]=None;continue
  if key=='operacion':valid=item in ('venta','alquiler')
  elif key=='precio_max':valid=type(item) in (int,float) and math.isfinite(item) and item>0
  elif key=='dormitorios_min':valid=type(item) is int and 0<=item<=100
  elif key in ('zonas','tipos','otros_requisitos'):valid=isinstance(item,list) and len(item)<=20 and all(isinstance(x,str) and x.strip() and len(x)<=300 for x in item)
  elif key=='rechazados':valid=isinstance(item,list) and len(item)<=200 and all(type(x) is int and x>0 for x in item)
  else:valid=isinstance(item,dict) and not set(item)-EXTRAS and all(x is None or type(x) is bool or isinstance(x,str) and 0<len(x)<=200 for x in item.values())
  if not valid:raise ValueError('Preferencia inválida: '+key)
  result[key]=item
 return result
def merge_preferences(previous,new):
 previous=validated_preferences(previous);new=validated_preferences(new);result={**previous,**new}
 if 'extras' in new or 'extras' in previous:
  result['extras']={k:v for k,v in {**(previous.get('extras') or {}),**(new.get('extras') or {})}.items() if v is not None} if new.get('extras','unchanged') is not None else {}
 if previous.get('rechazados') or new.get('rechazados'):result['rechazados']=list(dict.fromkeys(previous.get('rechazados',[])+new.get('rechazados',[])))[-200:]
 return {k:v for k,v in result.items() if v is not None}
def managed_tags(preferences):
 p=validated_preferences(preferences);wanted=[]
 for condition,name in ((p.get('operacion')=='alquiler',MANAGED_TAGS[0]),(p.get('operacion')=='venta',MANAGED_TAGS[1]),(bool(p.get('precio_max')),MANAGED_TAGS[2]),(bool(p.get('zonas')),MANAGED_TAGS[3]),(p.get('dormitorios_min') is not None,MANAGED_TAGS[4]),(bool(p.get('tipos')),MANAGED_TAGS[5])):
  if condition:wanted.append(name)
 return wanted
def normal(text):return ''.join(c for c in unicodedata.normalize('NFKD',text.strip().lower()) if not unicodedata.combining(c)).strip(' .!¡¿?')
def reject(text):
    value=normal(text)
    return value in ('baja','stop','unsubscribe','no quiero recibir ofertas','no quiero mas ofertas','no me mandes ofertas','no me envies ofertas','no me contactes','no me escribas mas')

class Permissions:
 def __init__(self,store):self.s=store
 def record(self,company,destination):
  with self.s.db() as c:r=c.execute('SELECT * FROM commercial_consents WHERE company=? AND destination=?',(company,destination)).fetchone()
  return dict(r) if r else None
 def channel_allowed(self,company,destination,purpose='service'):
  with self.s.db() as c:r=c.execute("SELECT 1 FROM channel_permissions WHERE company=? AND channel='whatsapp' AND destination=? AND purpose=? AND state='granted'",(company,destination,purpose)).fetchone()
  return bool(r)
 def grant_channel(self,d,actor):
  destination=phone(d['destination']);stamp=datetime.fromisoformat(d['accepted_at'])
  if stamp.tzinfo is None or stamp>now()+timedelta(minutes=5):raise ValueError('Fecha de autorización no válida')
  if d.get('purpose') not in ('service','marketing') or d.get('verified') is not True or len(d.get('authorization_text','').strip())<20 or len(d.get('evidence','').strip())<10:raise ValueError('Registra texto autorizado, evidencia y comprobación explícita; el teléfono por sí solo no autoriza')
  with self.s.db() as c:
   c.execute('INSERT OR REPLACE INTO channel_permissions VALUES(?,?,?,?,?,?,?,?,?)',(int(d['company']),'whatsapp',destination,d['purpose'],'granted',stamp.isoformat(),d['authorization_text'][:4000],d['evidence'][:6000],actor))
   c.execute("INSERT OR IGNORE INTO commercial_consents(company,destination,channel,state,question,response,preferences,sync_state) VALUES(?,?,'whatsapp','not_asked','','','{}','pending')",(int(d['company']),destination))
   c.execute("UPDATE commercial_consents SET sync_state='pending' WHERE company=? AND destination=?",(int(d['company']),destination))
   self.s.audit(c,'channel_authorization',{'company':d['company'],'destination':destination,'purpose':d['purpose'],'actor':actor,'date':stamp.isoformat()})
 def set_commercial(self,company,destination,state,reply,event_id,question,contact_id=None,channel='whatsapp'):
  if channel not in ('whatsapp','email'):raise ValueError('Canal inválido')
  if state not in ('accepted','denied','revoked'):raise ValueError('Estado de autorización inválido')
  if state=='accepted' and (not question or not reply.strip()):raise ValueError('Falta la aceptación expresa y el texto aceptado')
  with self.s.db() as c:
   prior=c.execute('SELECT * FROM commercial_consents WHERE company=? AND destination=?',(company,destination)).fetchone()
   pref=prior['preferences'] if prior else '{}'
   contact_id=contact_id or (prior['contact_id'] if prior else None)
   c.execute('INSERT INTO commercial_consents(company,destination,channel,state,question,response,accepted_at,event_id,contact_id,preferences,sync_state) VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(company,destination) DO UPDATE SET channel=excluded.channel,state=excluded.state,question=excluded.question,response=excluded.response,accepted_at=excluded.accepted_at,event_id=excluded.event_id,contact_id=excluded.contact_id,sync_state=excluded.sync_state', (company,destination,channel,state,question,reply,now().isoformat(),event_id,contact_id,pref,'pending'))
   c.execute('INSERT OR IGNORE INTO permission_events VALUES(?,?,?,?,?,?,?)',(hashlib.sha256((str(company)+event_id+state).encode()).hexdigest(),company,destination,state,now().isoformat(),reply,json.dumps({'question':question,'channel':channel,'event':event_id},ensure_ascii=False)))
   if channel=='whatsapp':
    if state=='accepted':c.execute('INSERT OR REPLACE INTO channel_permissions VALUES(?,?,?,?,?,?,?,?,?)',(company,'whatsapp',destination,'marketing','granted',now().isoformat(),question,reply+' · '+event_id,'customer'))
    else:c.execute("UPDATE channel_permissions SET state='revoked' WHERE company=? AND channel='whatsapp' AND destination=? AND purpose='marketing'",(company,destination))
   if state!='accepted':
    c.execute("UPDATE outbound SET state='cancelled' WHERE company=? AND destination=? AND kind='campaign' AND state='ready'",(company,destination))
   self.s.audit(c,'commercial_permission',{'company':company,'destination':destination,'state':state,'event_id':event_id})
 def consume(self,event,thread,text):
  if thread['sender'] is None:return None
  prior=self.record(thread['company'],thread['destination']);value=normal(text)
  with self.s.db() as c:channel=c.execute('SELECT channel FROM senders WHERE id=?',(thread['sender'],)).fetchone()['channel']
  if reject(text):
   self.set_commercial(thread['company'],thread['destination'],'revoked' if prior and prior['state']=='accepted' else 'denied',text,event['id'],prior['question'] if prior else OFFER,channel=channel)
   return 'No te enviaré ofertas comerciales. Si más adelante tienes una consulta concreta sobre un inmueble, puedes escribirme por aquí.'
  if channel!='whatsapp' or not prior or prior['state']!='asked':return None
  # A bare SÍ/NO is accepted only as the immediate answer to the actual prompt.
  with self.s.db() as c:
   last=c.execute("SELECT id FROM outbound WHERE company=? AND sender=? AND destination=? AND state IN ('accepted','smtp_accepted','sent','delivered','read') ORDER BY created DESC LIMIT 1",(thread['company'],thread['sender'],thread['destination'])).fetchone()
   intervening=c.execute("SELECT 1 FROM events WHERE thread=? AND kind='text' AND id<>? AND created>? LIMIT 1",(thread['id'],event['id'],prior['asked_at'] or now().isoformat())).fetchone()
  if not last or last['id']!=prior['offer_job'] or intervening or now()-datetime.fromisoformat(prior['asked_at'])>timedelta(days=7):return None
  if value in ('si','si acepto','acepto','si, acepto','si quiero recibir ofertas','quiero recibir ofertas'):
   self.set_commercial(thread['company'],thread['destination'],'accepted',text,event['id'],prior['question'],prior['contact_id'])
   return 'Gracias, queda registrado tu SÍ para recibir como máximo una comunicación al mes con propiedades ajustadas a tus preferencias. Para dejar de recibirlas, escribe BAJA. Si quieres, dime la zona, el presupuesto, el tipo de inmueble y las características que buscas.'
  if value in ('no','no gracias','no, gracias','no acepto','ahora no'):
   self.set_commercial(thread['company'],thread['destination'],'denied',text,event['id'],prior['question'],prior['contact_id'])
   return 'De acuerdo, no te enviaré ofertas ni volveré a pedirte esta autorización. Puedes seguir consultándome sobre inmuebles cuando lo necesites.'
  return None
 def attach_offer(self,thread,answer):
  prior=self.record(thread['company'],thread['destination'])
  if prior and prior['state']=='offer_queued':
   with self.s.db() as c:pending=c.execute("SELECT content FROM outbound WHERE company=? AND destination=? AND state IN ('ready','sending','uncertain','accepted','sent','delivered','read')",(thread['company'],thread['destination'])).fetchall()
   if any(json.loads(r['content']).get('commercial_offer') for r in pending):return answer,None
  elif prior and prior['state']!='not_asked':return answer,None
  question=OFFER
  with self.s.db() as c:
   c.execute("UPDATE commercial_consents SET state='offer_queued',question=? WHERE company=? AND destination=? AND state='not_asked'",(question,thread['company'],thread['destination']))
   c.execute("INSERT OR IGNORE INTO commercial_consents(company,destination,channel,state,question,response,preferences,sync_state) VALUES(?,?,'whatsapp','offer_queued',?,'','{}','pending')",(thread['company'],thread['destination'],question))
  return answer.rstrip()+'\n\n'+question,{'question':question,'destination':thread['destination'],'company':thread['company']}
 def on_sent(self,row):
  content=json.loads(row['content']);offer=content.get('commercial_offer')
  if offer:
   with self.s.db() as c:c.execute("UPDATE commercial_consents SET state='asked',asked_at=?,offer_job=?,sync_state='pending' WHERE company=? AND destination=? AND state='offer_queued'",(now().isoformat(),row['id'],row['company'],row['destination']))
 def update_preferences(self,company,destination,preferences,contact_id=None):
  preferences=validated_preferences(preferences)
  if not preferences:return
  if contact_id is not None and (type(contact_id) is not int or contact_id<=0):raise ValueError('ID de contacto inválido')
  with self.s.db() as c:
   r=c.execute('SELECT * FROM commercial_consents WHERE company=? AND destination=?',(company,destination)).fetchone()
   if not r:
    c.execute("INSERT INTO commercial_consents(company,destination,channel,state,question,response,preferences,sync_state) VALUES(?,?,?,'not_asked','','',?,'pending')",(company,destination,'email' if '@' in destination else 'whatsapp',json.dumps(merge_preferences({},preferences),ensure_ascii=False)))
    if contact_id:c.execute('UPDATE commercial_consents SET contact_id=? WHERE company=? AND destination=?',(contact_id,company,destination))
   else:
    if contact_id and r['contact_id'] and r['contact_id']!=contact_id:raise ValueError('Contacto vinculado distinto: revisar identidad')
    merged=merge_preferences(json.loads(r['preferences']),preferences);c.execute("UPDATE commercial_consents SET preferences=?,contact_id=COALESCE(?,contact_id),sync_state='pending' WHERE company=? AND destination=?",(json.dumps(merged,ensure_ascii=False),contact_id,company,destination))
 def marketing_allowed(self,company,destination,contact_id=None):
  with self.s.db() as c:
   rows=[dict(r) for r in c.execute('SELECT * FROM commercial_consents WHERE company=? AND (destination=? OR contact_id=?)',(company,destination,contact_id or -1))]
  if any(r['state'] in ('denied','revoked') for r in rows):return False
  return any(r['destination']==destination and r['state']=='accepted' and r['sync_state']=='done' and r['contact_id'] and (not contact_id or r['contact_id']==contact_id) for r in rows)
 def claim_month(self,company,contact_id,job):
  period=now().astimezone(MADRID).strftime('%Y-%m')
  with self.s.db() as c:
   c.execute('INSERT OR IGNORE INTO monthly_permissions VALUES(?,?,?,?)',(company,int(contact_id),period,job))
   row=c.execute('SELECT job FROM monthly_permissions WHERE company=? AND contact_id=? AND period=?',(company,int(contact_id),period)).fetchone()
  return row['job']==job
 def sync(self):
  from .connections import odoo
  with self.s.db() as c:
   cursor=c.execute("SELECT value FROM cursors WHERE key='permissions:sync-cursor'").fetchone()
   after=json.loads(cursor['value']) if cursor else [0,'']
   rows=[dict(r) for r in c.execute("SELECT * FROM commercial_consents WHERE sync_state='pending' AND (company>? OR (company=? AND destination>?)) ORDER BY company,destination LIMIT 20",(after[0],after[0],after[1]))]
   if not rows:rows=[dict(r) for r in c.execute("SELECT * FROM commercial_consents WHERE sync_state='pending' ORDER BY company,destination LIMIT 20")]
   if rows:c.execute('INSERT OR REPLACE INTO cursors VALUES(?,?)',('permissions:sync-cursor',json.dumps([rows[-1]['company'],rows[-1]['destination']])))
  for row in rows:
   try:
    snapshot={k:row.get(k) for k in ('state','preferences','question','response','accepted_at','event_id','asked_at','contact_id','channel')}
    metadata=odoo('res.partner','fields_get',row['company'],attributes=['type','relation'])
    if not row['contact_id']:
     with self.s.db() as c:
      bindings=[json.loads(r['data']) for r in c.execute('SELECT tc.data FROM thread_context tc JOIN threads t ON t.id=tc.thread WHERE t.company=? AND t.destination=?',(row['company'],row['destination']))]
     ids={b['contact_id'] for b in bindings if b.get('contact_id')}
     candidates=[{'id':next(iter(ids))}] if len(ids)==1 else odoo('res.partner','search_read',row['company'],domain=[['company_id','=',row['company']],'|',['phone','=',row['destination']],['email','=',row['destination']]],fields=['id'],limit=2)
     if len(candidates)!=1:continue
     row['contact_id']=candidates[0]['id']
    fields=[x for x in ('id','company_id','comment','x_bot_profile','category_id','write_date') if x in metadata]
    partners=odoo('res.partner','search_read',row['company'],domain=[['id','=',row['contact_id']],['company_id','=',row['company']]],fields=fields,limit=1)
    if not partners:continue
    partner=partners[0]
    if not isinstance(partner.get('company_id'),list) or partner['company_id'][0]!=row['company']:raise ValueError('Contacto compartido o fuera de compañía')
    profile=json.loads(partner.get('x_bot_profile') or '{}')
    if not isinstance(profile,dict):raise ValueError('Memoria de contacto no válida')
    evidence={k:row.get(k) for k in ('company','channel','state','question','response','accepted_at','event_id','asked_at')};evidence['preferences']=validated_preferences(json.loads(row['preferences']))
    with self.s.db() as c:evidence['channel_authorizations']=[dict(r) for r in c.execute('SELECT * FROM channel_permissions WHERE company=? AND destination=?',(row['company'],row['destination']))]
    marker='<div data-bot="permissions-'+str(row['company'])+'">';note=marker+'<pre>'+html.escape(json.dumps(evidence,ensure_ascii=False,indent=2))+'</pre></div>';old=partner.get('comment') or ''
    pattern=re.escape(marker)+r'[\s\S]*?</div>';comment=re.sub(pattern,lambda _:note,old) if marker in old else old+note
    values={'comment':comment}
    if 'x_bot_profile' in metadata:
     profile['preferencias']=merge_preferences(profile.get('preferencias',{}),evidence['preferences']);profile['consentimiento_evidencia']=evidence;values['x_bot_profile']=json.dumps(profile,ensure_ascii=False)
    preferences=profile.get('preferencias',evidence['preferences'])
    if preferences:
     if metadata.get('category_id',{}).get('type')!='many2many' or metadata['category_id'].get('relation')!='res.partner.category':raise ValueError('Falta campo autorizado de etiquetas de Odoo')
     tags=odoo('res.partner.category','search_read',row['company'],domain=[['name','in',list(MANAGED_TAGS)]],fields=['id','name'],limit=30)
     names={}
     for tag in tags:
      if tag['name'] in names:raise ValueError('Etiqueta Nube duplicada: revisar configuración')
      names[tag['name']]=tag['id']
     if set(names)!=set(MANAGED_TAGS):raise ValueError('Configura las seis etiquetas Nube autorizadas antes de sincronizar')
     existing=set(partner.get('category_id') or []);wanted=set(managed_tags(preferences));commands=[]
     for name,identifier in names.items():
      if name in wanted and identifier not in existing:commands.append([4,identifier])
      if name not in wanted and identifier in existing:commands.append([3,identifier])
     if commands:values['category_id']=commands
    if 'x_bot_consent' in metadata and row['state'] in ('accepted','denied','revoked'):values['x_bot_consent']='si' if row['state']=='accepted' else 'no'
    if row['state']=='accepted':
     for name,value in [('x_bot_preferred','whatsapp' if row['channel']=='whatsapp' else 'correo'),('x_bot_responded',True),('x_bot_optout',False)]:
      if name in metadata:values[name]=value
    if partner.get('write_date'):
     latest=odoo('res.partner','search_read',row['company'],domain=[['id','=',row['contact_id']],['company_id','=',row['company']]],fields=['id','write_date'],limit=1)
     if len(latest)!=1 or latest[0].get('write_date')!=partner['write_date']:raise ValueError('Contacto modificado durante sincronización; revisar antes de sobrescribir')
    odoo('res.partner','write',row['company'],ids=[row['contact_id']],vals=values)
    # Compare the full source snapshot after the network call. New preferences or
    # acceptance with the same state must remain pending for the next cycle.
    keys=list(snapshot)
    where=' AND '.join(k+' IS NOT DISTINCT FROM ?' for k in keys)
    with self.s.db() as c:c.execute("UPDATE commercial_consents SET contact_id=?,sync_state='done' WHERE company=? AND destination=? AND "+where,(row['contact_id'],row['company'],row['destination'],*(snapshot[k] for k in keys)))
   except Exception as e:self.s.incident('consent-sync:'+str(row['company'])+':'+row['destination'],'technical','Consentimiento/preferencias pendientes de registrar en Odoo: '+type(e).__name__)
