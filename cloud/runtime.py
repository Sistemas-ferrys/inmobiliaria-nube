import json,os,hashlib,imaplib,email,threading,time
from pathlib import Path
from datetime import datetime,timezone,timedelta
from email.utils import parsedate_to_datetime
from .core import Store,now,MADRID,parse_eml
from .materials import Materials
from .connections import config,gateway,odoo,generate,send,ProviderError
from .asana_followup import enqueue,sync_one,Asana
from .vault import get as credential

class Runtime:
 def __init__(self,store,recover=False):
  self.s=store;self.m=Materials(store)
  if os.getenv('APP_SCHEMA_MANAGED')=='true':
   self.s.service_mode=True
   if recover:
    with store.db() as c:c.execute("UPDATE outbound SET state='uncertain' WHERE state='sending'")
   return
  with store.db() as c:c.executescript('''
   CREATE TABLE IF NOT EXISTS thread_context(thread TEXT PRIMARY KEY,data TEXT NOT NULL);
   CREATE TABLE IF NOT EXISTS attempts(key TEXT PRIMARY KEY,count INTEGER NOT NULL,next_at REAL NOT NULL);
   CREATE TABLE IF NOT EXISTS outbound(id TEXT PRIMARY KEY,kind TEXT NOT NULL,source TEXT NOT NULL,sender TEXT NOT NULL,destination TEXT NOT NULL,text TEXT NOT NULL,content TEXT NOT NULL,state TEXT NOT NULL,provider_id TEXT,engine_id TEXT,company INTEGER NOT NULL,person TEXT NOT NULL,created TEXT NOT NULL);
   CREATE TABLE IF NOT EXISTS waiting_answers(id TEXT PRIMARY KEY,thread TEXT NOT NULL,event TEXT NOT NULL,state TEXT NOT NULL);
   CREATE TABLE IF NOT EXISTS ai_cache(key TEXT PRIMARY KEY,answer TEXT NOT NULL);
   CREATE TABLE IF NOT EXISTS cursors(key TEXT PRIMARY KEY,value TEXT NOT NULL);
   CREATE TABLE IF NOT EXISTS task_links(key TEXT PRIMARY KEY,state TEXT NOT NULL,remote_id TEXT);
  ''')
  from .schema import install
  install(store)
  store.service_mode=True
  # A single worker is required. A crash after send is uncertain, never retry.
  if recover:
   with store.db() as c:c.execute("UPDATE outbound SET state='uncertain' WHERE state='sending'")
 def cfg(self):return config()
 def enabled(self):return os.getenv('SEND_ENABLED','false').lower()=='true'
 def bind(self,thread,data,activate=False):
  if not data.get('reference') and not data.get('property_id'):raise ValueError('Referencia o ID de inmueble obligatorio')
  with self.s.db() as c:
   if not c.execute('SELECT 1 FROM threads WHERE id=?',(thread,)).fetchone():raise ValueError('Conversación desconocida')
   c.execute('INSERT OR REPLACE INTO thread_context VALUES(?,?)',(thread,json.dumps(data,ensure_ascii=False)))
  if activate:self.s.control(thread,'automatic')
 def eligible(self,key):
  with self.s.db() as c:r=c.execute('SELECT * FROM attempts WHERE key=?',(key,)).fetchone()
  return not r or ((r['count']<5 or key.startswith('imap:')) and r['next_at']<time.time())
 def backoff(self,key):
  with self.s.db() as c:
   r=c.execute('SELECT count FROM attempts WHERE key=?',(key,)).fetchone();n=(r[0] if r else 0)+1;c.execute('INSERT OR REPLACE INTO attempts VALUES(?,?,?)',(key,n,time.time()+min(1800,30*2**n)))
 def issue(self,key,kind,detail,title=None):self.s.incident(key,kind,(json.dumps({'title':title,'detail':detail[:6000]},ensure_ascii=False) if title else detail[:6000]))
 def event_data(self,event,t,sender,binding):
  p=json.loads(event['payload']);body=p.get('text',{});text=body.get('body','') if isinstance(body,dict) else str(body)
  stamp=p.get('timestamp');date=datetime.fromtimestamp(float(stamp),timezone.utc).isoformat() if stamp else p.get('date',event['created'])
  d={'id_evento':event['id'],'company_id':t['company'],'canal':p.get('portal','whatsapp' if sender['channel']=='whatsapp' else 'correo'),'canal_respuesta':'whatsapp' if sender['channel']=='whatsapp' else 'correo','telefono':t['destination'] if sender['channel']=='whatsapp' else binding.get('phone',''),'correo':t['destination'] if sender['channel']=='email' else binding.get('email',''),'referencia':binding.get('reference',''),'nombre':binding.get('name',''),'consulta':text[:5000],'fecha':date,'primer_contacto':bool(p.get('portal')),'finalidad':'atencion'}
  if binding.get('lead_id'):d['lead_id']=int(binding['lead_id'])
  if binding.get('property_id'):d['property_id']=int(binding['property_id'])
  return d,text,p
 def stage(self,key,kind,source,sender,destination,text,content,company,person,engine_id=None):
  with self.s.db() as c:
   c.execute('INSERT OR IGNORE INTO outbound VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(key,kind,source,sender,destination,text,json.dumps(content), 'ready',None,engine_id,company,json.dumps(person),now().isoformat()))
 def introduce(self,thread,sender,text):
  """Disclose automation before the first queued service reply, outside the LLM."""
  with self.s.db() as c:
   rows=c.execute("SELECT o.content FROM outbound o JOIN events e ON e.id=o.source WHERE e.thread=? AND o.kind='reply' AND o.state IN ('ready','sending','uncertain','accepted','smtp_accepted','sent','delivered','read')",(thread,)).fetchall()
  if any(json.loads(r['content']).get('virtual_intro') for r in rows):return text,False
  from .response_guard import safe_label
  account=next((a for a in self.cfg().get('senders',[]) if a['id']==sender),{})
  business=safe_label(account.get('business_name')) or 'la inmobiliaria'
  return 'Soy el asistente virtual de '+business+'. '+text,True
 @staticmethod
 def factual_digest(context):
  from .response_guard import PUBLIC_FIELDS
  prop=context.get('property') or {};values=prop.get('values') or {}
  payload={'id':prop.get('id'),'ofertable':prop.get('ofertable'),'values':{k:v for k,v in values.items() if k in PUBLIC_FIELDS},'politica':context.get('politica',{})}
  return hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
 def dispatch(self,row):
  with self.s.db() as c:transport=c.execute('SELECT channel FROM senders WHERE id=?',(row['sender'],)).fetchone()
  from .v3.schema import enabled as module_enabled
  authorized=module_enabled(self.s,row['company'],'telegram_reply') if transport and transport['channel']=='telegram' else self.enabled()
  if not authorized or not self.eligible('send:'+row['id']):return
  with self.s.db() as c:
   sender=c.execute('SELECT * FROM senders WHERE id=? AND enabled=1',(row['sender'],)).fetchone()
   if not sender:raise ValueError('Remitente deshabilitado')
   blocked=c.execute('SELECT 1 FROM threads t JOIN senders s ON s.id=t.sender WHERE t.company=? AND t.destination=? AND t.optout=1 AND s.channel=?',(row['company'],row['destination'],sender['channel'])).fetchone()
   if blocked:
    c.execute("UPDATE outbound SET state='cancelled' WHERE id=?",(row['id'],));return
   if row['kind']=='campaign':
    campaign=c.execute('SELECT state FROM campaigns WHERE id=?',(row['source'],)).fetchone()
    if not campaign or campaign['state']=='cancelled':c.execute("UPDATE outbound SET state='cancelled' WHERE id=?",(row['id'],));return
    if campaign['state'] not in ('approved','running'):return
    budget=self.s.setting('budget',{'forecast_eur':0,'authorized_eur':100})
    if float(budget.get('forecast_eur',0))>min(200,float(budget.get('authorized_eur',100))):return
   if row['kind']=='campaign' and os.getenv('REQUIRE_APPROVAL_SNAPSHOTS','true')=='true':
    from .campaign_guard import allowed
    try:reason=allowed(self,row,sender)
    except ValueError:reason='approval_required'
    if reason:
     c.execute('UPDATE jobs SET detail=? WHERE id=?',(reason,row['id']))
     if reason=='approval_required':c.execute("UPDATE campaigns SET state='draft',approved_at=NULL WHERE id=?",(row['source'],))
     if reason=='excluded':c.execute("UPDATE outbound SET state='cancelled' WHERE id=?",(row['id'],))
     return
   if row['kind']=='campaign':
    from .permissions import Permissions
    permission=Permissions(self.s);person=json.loads(row['person'])
    reason=''
    if not permission.marketing_allowed(row['company'],row['destination'],person.get('contact_id')):reason='marketing_permission_required'
    content=json.loads(row['content'])
    from .meta_templates import approved
    if sender['channel']=='whatsapp' and not approved(self.s,sender['id'],content.get('template',{}),marketing=True):reason='approved_marketing_template_required'
    if reason:
     c.execute("UPDATE outbound SET state='blocked_not_sent' WHERE id=?",(row['id'],));c.execute('UPDATE jobs SET detail=? WHERE id=?',(reason,row['id']));return
   if row['kind']=='reply':
    event=c.execute('SELECT thread FROM events WHERE id=?',(row['source'],)).fetchone();t=c.execute('SELECT control FROM threads WHERE id=?',(event['thread'],)).fetchone()
    if content_manual:=(json.loads(row['content']).get('manual_reply') or json.loads(row['content']).get('handoff_notice')):
     if t['control'] not in ('human','manual'):return
    elif t['control']!='automatic':
     c.execute("UPDATE outbound SET state='cancelled' WHERE id=?",(row['id'],));return
   content=json.loads(row['content'])
   if sender['channel']=='whatsapp' and content.get('portal_service'):
    from .permissions import Permissions
    if not Permissions(self.s).channel_allowed(row['company'],row['destination'],'service'):
     c.execute("UPDATE outbound SET state='blocked_not_sent' WHERE id=?",(row['id'],));return
   if sender['channel']=='whatsapp' and content.get('template'):
    from .meta_templates import approved
    if not approved(self.s,sender['id'],content['template']):
     c.execute("UPDATE outbound SET state='blocked_not_sent' WHERE id=?",(row['id'],));c.execute("INSERT OR IGNORE INTO incidents(id,kind,detail) VALUES(?,'technical',?)",('template:'+row['id'],'Plantilla no verificada como aprobada en Meta; comprobar plantillas y reactivar los no enviados'));return
   if sender['channel']=='whatsapp' and content.get('template'):
    from .meta_templates import render
    try:
     actual=render(self.s,sender['id'],content['template'])
     if actual!=row['text'] or (row['kind']=='campaign' and 'BAJA' not in actual.upper()):raise ValueError('El texto no coincide exactamente con el BODY aprobado o falta BAJA en marketing')
    except ValueError as ex:
     c.execute("UPDATE outbound SET state='blocked_not_sent' WHERE id=?",(row['id'],));c.execute("INSERT OR IGNORE INTO incidents(id,kind,detail) VALUES(?,'technical',?)",('template-text:'+row['id'],str(ex)));return
   if sender['channel']=='whatsapp' and content.get('template') and os.getenv('ALLOW_WHATSAPP_TEMPLATES','false')!='true':
    c.execute("UPDATE outbound SET state='blocked_not_sent' WHERE id=?",(row['id'],));c.execute("INSERT OR IGNORE INTO incidents(id,kind,detail) VALUES(?,'technical',?)",('template-cost:'+row['id'],'No enviado: el técnico debe autorizar expresamente las plantillas Meta y su posible coste'));return
   if sender['channel']=='whatsapp' and not content.get('template') and (row['kind']!='reply' or not content.get('incoming_timestamp') or not -300<=now().timestamp()-float(content['incoming_timestamp'])<=86400):
    c.execute("UPDATE outbound SET state='blocked_not_sent' WHERE id=?",(row['id'],));c.execute("INSERT OR IGNORE INTO incidents(id,kind,detail) VALUES(?,'technical',?)",('window:'+row['id'],'No enviado: falta plantilla aprobada fuera de la ventana de WhatsApp'));return
   if row['kind']=='campaign' and not permission.claim_month(row['company'],person['contact_id'],row['id']):
    c.execute("UPDATE outbound SET state='blocked_not_sent' WHERE id=?",(row['id'],));c.execute("UPDATE jobs SET detail='monthly_contact_limit' WHERE id=?",(row['id'],));return
  # A queued factual answer may outlive an Odoo edit or human handoff. Recheck
  # the authoritative approval and exact public facts immediately before claim.
  guard=json.loads(row['content']).get('factual_guard')
  if guard:
   try:
    action=guard.get('action','context')
    if action not in ('context','public_context'):raise ValueError('Acción de verificación no autorizada')
    checked=gateway(action,**guard['event']) if action=='public_context' else gateway(action,event=guard['event'])
    if checked.get('allowed') is not True or checked.get('property',{}).get('ofertable') is not True or self.factual_digest(checked)!=guard['digest']:raise ValueError('Ficha modificada o aprobación no vigente')
    if guard.get('faq'):
     faq=guard['faq']
     if not any(x.get('pregunta')==faq['question'] and x.get('respuesta')==faq['answer'] for x in checked.get('conocimiento_autorizado',[])):raise ValueError('Respuesta aprobada retirada o modificada')
    for alternative in guard.get('alternatives',[]):
     candidate=gateway('public_context',**alternative['event']) if alternative.get('action')=='public_context' else gateway('context',event=alternative['event'])
     if candidate.get('allowed') is not True or candidate.get('property',{}).get('ofertable') is not True or self.factual_digest(candidate)!=alternative['digest']:raise ValueError('Alternativa modificada o retirada')
   except Exception:
    with self.s.db() as c:c.execute("UPDATE outbound SET state='blocked_not_sent' WHERE id=? AND state='ready'",(row['id'],))
    self.issue('stale:'+row['id'],'commercial','Respuesta no enviada: revisar ficha, aprobación o conexión Odoo.');return
  with self.s.db() as c:
   # The state claim is committed before crossing the provider boundary.
   if row['kind']=='reply':
    check=c.execute('SELECT t.control,t.optout FROM events e JOIN threads t ON t.id=e.thread WHERE e.id=?',(row['source'],)).fetchone()
    required='human' if json.loads(row['content']).get('manual_reply') or json.loads(row['content']).get('handoff_notice') else 'automatic'
    if not check or check['control']!=required or check['optout']:
     c.execute("UPDATE outbound SET state='cancelled' WHERE id=? AND state='ready'",(row['id'],));return
   if not c.execute("UPDATE outbound SET state='sending' WHERE id=? AND state='ready'",(row['id'],)).rowcount:return
  try:
   content=json.loads(row['content']);pid,status=send(dict(sender),row['destination'],row['text'],content,reply=row['kind']=='reply',last_incoming=content.get('incoming_timestamp'))
  except ProviderError as e:
   # Definite provider rejection; no success recorded. Still manual retry only.
   state='ready' if e.status==429 else 'uncertain' if e.status>=500 else 'rejected'
   with self.s.db() as c:c.execute('UPDATE outbound SET state=? WHERE id=?',(state,row['id']))
   if e.status==429:
    self.backoff('send:'+row['id'])
    with self.s.db() as c:
     count=c.execute('SELECT count FROM attempts WHERE key=?',('send:'+row['id'],)).fetchone()[0]
     if count>=5:c.execute("UPDATE outbound SET state='blocked_not_sent' WHERE id=?",(row['id'],))
   self.issue(row['id'],'technical',str(e));return
  except Exception:
   with self.s.db() as c:c.execute("UPDATE outbound SET state='uncertain' WHERE id=?",(row['id'],))
   self.issue(row['id'],'technical','Envío incierto o configuración inválida. Comprobar proveedor antes de repetir.');return
  with self.s.db() as c:
   c.execute('UPDATE outbound SET state=?,provider_id=? WHERE id=?',(status,pid,row['id']))
   c.execute('INSERT OR IGNORE INTO delivery_times VALUES(?,?)',(row['id'],now().isoformat()))
  from .permissions import Permissions
  Permissions(self.s).on_sent(row)
  content=json.loads(row['content'])
  if content.get('handover'):self.s.control(content['handover'],'human')
  if row['engine_id']:
   try:gateway('confirm',id=row['engine_id'],company_id=row['company'])
   except Exception:self.issue('crm:'+row['id'],'technical','Envío aceptado, registro CRM pendiente; no reenviar')
  if row['kind']=='campaign':
   person=json.loads(row['person']);event={'id_evento':row['id'],'company_id':row['company'],'canal':'whatsapp' if sender['channel']=='whatsapp' else 'correo','telefono':person.get('phone',''),'correo':person.get('email',''),'nombre':person.get('name','')}
   try:gateway('campaign_record',event=event,campaign_id=row['source'],title='Campaña · '+row['source'],status='Enviado',detail='Aceptado por proveedor '+pid)
   except Exception:self.issue('crm:'+row['id'],'technical','Envío aceptado; seguimiento de campaña Odoo pendiente. No reenviar.')
  if row['kind']=='campaign' and status=='smtp_accepted':enqueue(self.m,row['source'],row['id'],json.loads(row['person']),status,pid,now().isoformat())
 def process_event(self,e):
  with self.s.db() as c:
   t=c.execute('SELECT * FROM threads WHERE id=?',(e['thread'],)).fetchone();s=c.execute('SELECT * FROM senders WHERE id=?',(t['sender'],)).fetchone();binding=c.execute('SELECT data FROM thread_context WHERE thread=?',(t['id'],)).fetchone()
  if t['control']!='automatic' or t['optout']:return
  p=json.loads(e['payload']);body=p.get('text',{});text=body.get('body','') if isinstance(body,dict) else str(body)
  if s['channel']=='telegram':
   from .v3.schema import enabled
   if not enabled(self.s,t['company'],'telegram_reply'):return
   from .v3.conversation import process
   return process(self,e,dict(t),dict(s),binding)
  from .permissions import Permissions
  permissions=Permissions(self.s)
  response=permissions.consume(e,t,text)
  if response:
   response,introduced=self.introduce(t['id'],s['id'],response)
   self.stage('permission:'+e['id'],'reply',e['id'],s['id'],t['destination'],response,{'incoming_timestamp':p.get('timestamp'),'virtual_intro':introduced},t['company'],{})
   with self.s.db() as c:c.execute("UPDATE events SET state='prepared' WHERE id=?",(e['id'],))
   return
  from .conversation_core import _known_intent,general_reply
  intent=_known_intent(text)
  if intent=='human':
   self.issue('handoff:'+e['id'],'commercial','El cliente solicita atención humana. Revisar conversación y responder desde el canal autorizado.')
   self.s.control(t['id'],'human')
   with self.s.db() as c:c.execute("UPDATE events SET state='review' WHERE id=?",(e['id'],))
   return
  # The same deterministic conversational policy is used by Telegram and the
  # WhatsApp/email adapters. Greetings and unrelated requests do not create CRM
  # leads or ask the model to invent commercial facts.
  if intent in ('identity','greeting','farewell','small_talk','private','out_of_scope','general_real_estate') and not p.get('portal'):
   response=general_reply(self.s,text,e['id'],has_reference=bool(binding),company=t['company'])
   if response:
    response,introduced=self.introduce(t['id'],s['id'],response)
    self.stage('general:'+e['id'],'reply',e['id'],s['id'],t['destination'],response,{'incoming_timestamp':p.get('timestamp'),'in_reply_to':p.get('message_id'),'virtual_intro':introduced},t['company'],{})
    with self.s.db() as c:c.execute("UPDATE events SET state='prepared' WHERE id=?",(e['id'],))
    return
  from .conversation_core import reference_in_question
  explicit=reference_in_question(text)
  if explicit and binding and json.loads(binding[0]).get('reference') and explicit.casefold()!=str(json.loads(binding[0])['reference']).casefold():
   self.issue('reference-change:'+e['id'],'commercial','La consulta indica otro inmueble. Vincular la propiedad y confirmar su lead antes de responder.')
   with self.s.db() as c:c.execute("UPDATE events SET state='review' WHERE id=?",(e['id'],))
   return
  if s['channel'] in ('whatsapp','email') and (not binding or not json.loads(binding[0]).get('reference')) and not p.get('portal'):
   from .intake import welcome
   human=any(term in text.casefold() for term in ('hablar con una persona','hablar con un comercial','quiero un humano','hablar con elena','atención humana','atencion humana'))
   if not welcome(self,e,t,s,handover=human):return
   with self.s.db() as c:binding=c.execute('SELECT data FROM thread_context WHERE thread=?',(t['id'],)).fetchone()
  if not binding:
   self.issue(e['id'],'commercial','Consulta sin referencia; vincular inmueble desde Conversaciones')
   with self.s.db() as c:c.execute("UPDATE events SET state='review' WHERE id=?",(e['id'],))
   return
  d,text,p=self.event_data(e,t,s,json.loads(binding[0]))
  ctx=gateway('context',event=d)
  ctx['company_id']=t['company']
  ctx['_policy']=self.s.setting('policy',{})
  from .customer_memory import verified_link,context as memory_context,remember
  if ctx.get('allowed') is True and (ctx.get('contact') or {}).get('id'):
   verified_link(self.s,t['company'],s['channel'],t['destination'],ctx['contact']['id'],'odoo_exact_identity')
   ctx['conversation_memory']=memory_context(self.s,t['company'],s['channel'],t['destination'])
  prefs=(ctx.get('memoria_contacto') or {}).get('preferencias',{})
  if any(term in text.casefold() for term in ('no me interesa','no me gusta','otro inmueble','otra vivienda')) and prefs.get('operacion') and prefs.get('precio_max'):
   criteria={'operacion':prefs['operacion'],'precio_max':prefs['precio_max'],'excluir_ids':prefs.get('rechazados',[])+[ctx['property']['id']]}
   if prefs.get('dormitorios_min') is not None:criteria['dormitorios_min']=prefs['dormitorios_min']
   if len(prefs.get('zonas',[]))==1:criteria['zona']=prefs['zonas'][0]
   ctx['alternativas_verificadas']=[];ctx['_alternative_guards']=[]
   # Never silently drop a free-text condition that this renderer cannot prove.
   if not prefs.get('otros_requisitos') and not prefs.get('extras') and len(prefs.get('zonas',[]))<=1 and len(prefs.get('tipos',[]))<=1:
    if prefs.get('tipos'):criteria['tipo']=prefs['tipos'][0]
    try:
     candidates=gateway('alternatives',company_id=t['company'],criteria=criteria).get('records',[])[:10]
     for candidate in candidates:
      candidate_event={**{k:v for k,v in d.items() if k!='lead_id'},'property_id':int(candidate['id']),'referencia':''}
      candidate_ctx=gateway('context',event=candidate_event)
      cp=candidate_ctx.get('property',{});v=cp.get('values',{})
      if candidate_ctx.get('allowed') is not True or cp.get('ofertable') is not True:continue
      if not v.get('precio_'+prefs['operacion']) or float(v['precio_'+prefs['operacion']])>float(prefs['precio_max']):continue
      if prefs.get('dormitorios_min') is not None and (not v.get('dormitorios') or float(v['dormitorios'])<prefs['dormitorios_min']):continue
      if prefs.get('zonas') and str(v.get('zona','')).casefold()!=prefs['zonas'][0].casefold():continue
      if prefs.get('tipos') and str(v.get('tipo','')).casefold()!=prefs['tipos'][0].casefold():continue
      ctx['alternativas_verificadas'].append({'id':cp['id'],'company_id':t['company'],'approved':True,'ofertable':True,'values':v,'preferences_verified':True})
      ctx['_alternative_guards'].append({'event':candidate_event,'digest':self.factual_digest(candidate_ctx)})
      if len(ctx['alternativas_verificadas'])==3:break
    except Exception:ctx['alternativas_verificadas']=[]
  if not ctx.get('allowed'):
   self.issue(e['id'],'commercial',ctx.get('reason','Bloqueado por CRM'))
   with self.s.db() as c:c.execute("UPDATE events SET state='review' WHERE id=?",(e['id'],))
   return
  # Portal templates may only interpolate the canonical, short public reference
  # returned by Odoo, never untrusted values from an incoming email.
  if p.get('portal'):
   from .response_guard import safe_label
   canonical=safe_label((ctx.get('property') or {}).get('values',{}).get('referencia'))
   if not canonical or canonical!=str(d.get('referencia','')):
    raise ValueError('Referencia de portal no verificada; requiere revisión')
  account=next((a for a in self.cfg()['senders'] if a['id']==s['id']),{}) if p.get('portal') and s['channel']=='whatsapp' else {}
  if p.get('portal') and s['channel']=='whatsapp':
   if not account.get('portal_template') or not account.get('portal_template_text'):raise ValueError('Configura la plantilla Meta de saludo de portal y su texto exacto')
   answer={'texto':account['portal_template_text'].replace('{referencia}',d.get('referencia','')),'resumen':'Consulta recibida desde portal: '+text[:1500],'motivo':'Solicita visita' if 'visita' in text.casefold() else '', 'baja':False};usage={'cached':True,'template':True}
  else:
   with self.s.db() as c:cached=c.execute('SELECT answer FROM ai_cache WHERE key=?',(e['id'],)).fetchone()
   if cached:
    from .response_guard import guarded_answer
    answer=guarded_answer(ctx,text,json.loads(cached[0]));usage={'cached':True}
   else:
    month=now().isoformat()[:7]
    with self.s.db() as c:count=c.execute("SELECT COUNT(*) FROM audit WHERE action='model_usage' AND created LIKE ?",(month+'%',)).fetchone()[0]
    if count>=int(os.getenv('AI_MAX_CALLS_MONTH','6000')):raise ValueError('Límite mensual de consultas IA alcanzado; revisar consumo')
    from .ai import generate as generate_ai
    ctx['company_id']=t['company']
    answer,usage=generate_ai(self.s,ctx,text,s['profile'])
    with self.s.db() as c:c.execute('INSERT OR IGNORE INTO ai_cache VALUES(?,?)',(e['id'],json.dumps(answer,ensure_ascii=False)))
  d.update(mensaje_enviado=answer['texto'],resumen=str(answer.get('resumen',''))[:3000],resultado='Exitoso' if answer.get('motivo') else 'A la espera de respuesta')
  if answer.get('motivo'):d['motivo_tarea']=answer['motivo']
  # Only verified, minimal preferences go into the contact's notes/tags.
  # Do not copy full untrusted customer messages into contact comments.
  from .response_guard import verified_preferences,preference_note,evidence_for
  extracted=verified_preferences(answer.get('preferencias'),text) if not p.get('portal') else {}
  if extracted:
   d['contacto']={'evidencia':evidence_for(text,extracted),
                 'notas':[preference_note(extracted)],'respondio':True,
                 'preferencias':extracted}
   if not p.get('portal'):d['contacto']['canal_preferido']=d['canal_respuesta']
  else:
   d['contacto']={'evidencia':text[:min(24,len(text))],'notas':[],'respondio':True}
   if not p.get('portal'):d['contacto']['canal_preferido']=d['canal_respuesta']
  # The model cannot grant consent or suppress future service. Literal opt-outs
  # were handled before generation; ambiguous requests go to a human.
  if answer.get('baja'):
   answer['motivo']='Solicita atención humana';d['motivo_tarea']=answer['motivo'];d['resultado']='Exitoso'
  if extracted and (ctx.get('contact') or {}).get('id'):remember(self.s,t['company'],ctx['contact']['id'],e['id'],extracted)
  if extracted:permissions.update_preferences(t['company'],t['destination'],extracted,(ctx.get('contact') or {}).get('id'))
  if os.getenv('ENABLE_APPROVED_DOCUMENT_LINKS','false')=='true' and not p.get('portal') and any(term in text.casefold() for term in ('documentación','documentacion','folleto','dossier','plano')):
   from .documents import share_links
   links=share_links(self.s,t['company'],d.get('referencia',''))
   if links:
    d['mensaje_enviado']+='\n\nDocumentación disponible (enlaces válidos 24 horas):\n'+'\n'.join(links)
  offer=None
  from .permissions import normal
  closing=normal(text) in ('gracias','muchas gracias','gracias por todo','eso es todo','de acuerdo gracias','perfecto gracias','no necesito nada mas','hasta luego') or answer.get('finalizada') is True
  if s['channel']=='whatsapp' and not p.get('portal') and not answer.get('motivo') and closing:
   answer['texto'],offer=permissions.attach_offer(t,answer['texto']);d['mensaje_enviado']=answer['texto']
  if p.get('wa_link') and s['channel']=='email':
   d['mensaje_enviado']+='\n\nSi prefieres continuar por WhatsApp, puedes escribirme aquí: '+p['wa_link']

  account=next((a for a in self.cfg()['senders'] if a['id']==s['id']),{})
  if p.get('portal') and s['channel']=='whatsapp':
   if not account.get('portal_template') or not account.get('portal_template_text'):raise ValueError('Configura plantilla inicial y su texto exacto antes de responder a leads de portal')
   d['mensaje_enviado']=account['portal_template_text'].replace('{referencia}',d.get('referencia',''))
  if len(d['mensaje_enviado'])>5800:raise ValueError('Respuesta demasiado extensa; requiere revisión')
  d['mensaje_enviado'],introduced=self.introduce(t['id'],s['id'],d['mensaje_enviado'])
  reserved=gateway('reserve',event=d)
  if (reserved.get('enviar') is True or reserved.get('duplicate') is True and reserved.get('state') in ('Reservado','Confirmado')) and extracted and (ctx.get('contact') or {}).get('id'):
   from .customer_memory import confirmed
   confirmed(self.s,t['company'],ctx['contact']['id'],e['id'])
  with self.s.db() as c:
   if not usage.get('cached'):self.s.audit(c,'model_usage',usage)
   c.execute("UPDATE events SET state='prepared' WHERE id=?",(e['id'],))
  if reserved.get('enviar'):
   if answer.get('motivo')=='Información no disponible':
    with self.s.db() as c:c.execute("INSERT OR IGNORE INTO waiting_answers VALUES(?,?,?,'waiting')",(e['id'],t['id'],json.dumps(d)))
   stamp=p.get('timestamp') or datetime.fromisoformat(d['fecha']).timestamp()
   content={'incoming_timestamp':stamp,'in_reply_to':p.get('message_id'),'virtual_intro':introduced,'factual_guard':{'event':{k:v for k,v in d.items() if k in ('id_evento','company_id','canal','canal_respuesta','telefono','correo','referencia','nombre','consulta','fecha','primer_contacto','finalidad','lead_id','property_id')},'digest':self.factual_digest(ctx),'alternatives':ctx.get('_alternative_guards',[])}}
   if offer:content['commercial_offer']=offer
   if answer.get('motivo')=='Solicita atención humana':content['handover']=t['id']
   account=next((a for a in self.cfg()['senders'] if a['id']==s['id']),{})
   if p.get('portal') and s['channel']=='whatsapp' and account.get('portal_template'):
    content['portal_service']=True
    content['template']=json.loads(json.dumps(account['portal_template']).replace('{referencia}',d.get('referencia','')))
   self.stage('reply:'+e['id'],'reply',e['id'],s['id'],t['destination'],reserved['texto'],content,t['company'],{},reserved['id'])
 def campaigns(self):
  clock=now();budget=self.s.setting('budget',{'forecast_eur':0,'authorized_eur':100})
  with self.s.db() as c:campaigns=[dict(r) for r in c.execute("SELECT * FROM campaigns WHERE state IN ('draft','approved')")]
  for campaign in campaigns:
   if datetime.fromisoformat(campaign['due'])>clock:continue
   with self.s.db() as c:
    if campaign['state']=='draft':c.execute("UPDATE campaigns SET state='expired' WHERE id=?",(campaign['id'],));continue
    if float(budget.get('forecast_eur',0))>min(200,float(budget.get('authorized_eur',100))):c.execute("UPDATE campaigns SET state='budget_hold' WHERE id=?",(campaign['id'],));continue
    jobs=[dict(r) for r in c.execute("SELECT * FROM jobs WHERE campaign=? AND state='pending'",(campaign['id'],))];sender=c.execute('SELECT * FROM senders WHERE id=?',(campaign['sender'],)).fetchone()
   content=json.loads(campaign['content'])
   if not content.get('consent_confirmed'):self.issue('consent:'+campaign['id'],'technical','Campaña sin confirmación de destinatarios autorizados');continue
   for job in jobs:
    try:
     account_id=content.get('channel_senders',{}).get(job['channel'],campaign['sender'])
     with self.s.db() as c:sender=c.execute('SELECT * FROM senders WHERE id=? AND enabled=1',(account_id,)).fetchone()
     if not sender or sender['company']!=campaign['company'] or sender['channel']!=job['channel']:raise ValueError('Cuenta de canal incorrecta')
     text=content.get(sender['channel'],content.get('text',''))
     if sender['channel']=='whatsapp' and content.get('template'):
      if not content.get('template_text'):self.issue('template-text:'+campaign['id'],'technical','Falta el texto exacto de la plantilla Meta para el registro de la campaña');continue
      text=content['template_text']
     url=None
     try:
      material=self.m.get(campaign['id']);url=self.cfg()['public_url'].rstrip('/')+'/d/'+material['slug']
      if not material['published']:raise ValueError('Dossier no publicado')
      text=text.replace('{enlace}',url)
     except ValueError:
      if '{enlace}' in text:self.issue('dossier:'+campaign['id'],'technical','Publica el dossier antes de enviar');continue
     person={'name':job['destination'],'phone':job['destination'] if job['channel']=='whatsapp' else '', 'email':job['destination'] if job['channel']=='email' else '', 'channel':job['channel'],'property':content.get('reference','')}
     known=content.get('contacts',{}).get(job['destination'],{})
     person.update({k:v for k,v in known.items() if k in ('name','email','phone')})
     identity_event={'id_evento':job['id'],'company_id':campaign['company'],'canal':'whatsapp' if job['channel']=='whatsapp' else 'correo','telefono':person['phone'],'correo':person['email'],'nombre':person['name']}
     identity=gateway('campaign_identity',event=identity_event)
     person['contact_id']=identity['contact']['id'];person['name']=identity['contact'].get('name') or person['name']
     replacements={'{nombre}':person['name'],'{referencia}':str(content.get('reference',''))}
     if url:replacements['{enlace}']=url
     def expand(value):
      if isinstance(value,str):
       for key,replacement in replacements.items():value=value.replace(key,replacement)
       return value
      if isinstance(value,list):return [expand(v) for v in value]
      if isinstance(value,dict):return {k:expand(v) for k,v in value.items()}
      return value
     delivery=expand({k:v for k,v in content.items() if k in ('subject','template','asset','reference')})
     rendered=expand(text)
     if job['channel']=='email' and 'BAJA' not in rendered.upper():rendered+='\n\nPara dejar de recibir ofertas, responde BAJA.'
     if job['channel']=='whatsapp' and 'BAJA' not in rendered.upper():raise ValueError('La plantilla de marketing debe incluir una opción de baja (BAJA) en su texto aprobado')
     if any(marker in rendered or marker in json.dumps(delivery) for marker in ('{nombre}','{referencia}','{enlace}')):raise ValueError('Quedan marcadores sin resolver; revisa el dossier y la plantilla')
     self.stage(job['id'],'campaign',campaign['id'],sender['id'],job['destination'],rendered,delivery,campaign['company'],person)
     with self.s.db() as c:c.execute("UPDATE jobs SET state='queued' WHERE id=?",(job['id'],))
    except Exception as ex:
     self.issue('campaign-job:'+job['id'],'technical','Destinatario en revisión, sin envío preparado: '+str(ex)[:250])
     with self.s.db() as c:c.execute("UPDATE jobs SET state='review',detail='Revisar identidad o configuración; no reenviado' WHERE id=?",(job['id'],))
   with self.s.db() as c:
    if not c.execute("SELECT 1 FROM jobs WHERE campaign=? AND state='pending'",(campaign['id'],)).fetchone():c.execute("UPDATE campaigns SET state='running' WHERE id=?",(campaign['id'],))
 def statuses(self):
  with self.s.db() as c:events=[dict(r) for r in c.execute("SELECT * FROM events WHERE kind='status' AND state='recorded' LIMIT 50")]
  for e in events:
   try:
    p=json.loads(e['payload'])
    with self.s.db() as c:out=c.execute('SELECT * FROM outbound WHERE provider_id=? AND sender=?',(p['id'],p.get('_sender',''))).fetchone()
    if not out:
     if now()-datetime.fromisoformat(e['created'])>timedelta(minutes=5):
      with self.s.db() as c:c.execute("UPDATE events SET state='ignored' WHERE id=?",(e['id'],))
     continue
    if p['status'] in ('sent','delivered','read') and out['kind']=='campaign':enqueue(self.m,out['source'],out['id'],json.loads(out['person']),p['status'],p['id'],datetime.fromtimestamp(float(p['timestamp']),timezone.utc).isoformat())
    rank={'accepted':0,'sent':1,'delivered':2,'read':3}
    with self.s.db() as c:
     if p['status']=='failed' or rank.get(p['status'],-1)>rank.get(out['state'],-1):c.execute('UPDATE outbound SET state=? WHERE id=?',(p['status'],out['id']))
     c.execute("UPDATE events SET state='done' WHERE id=?",(e['id'],))

   except Exception as ex:
    self.issue('status:'+e['id'],'technical','Estado del proveedor en revisión: '+type(ex).__name__)
    with self.s.db() as c:c.execute("UPDATE events SET state='review' WHERE id=?",(e['id'],))
 def complete_campaigns(self):
  with self.s.db() as c:
   rows=c.execute("SELECT id,state FROM outbound WHERE kind='campaign'").fetchall()
   for row in rows:
    if row['state']!='ready':c.execute('UPDATE jobs SET state=? WHERE id=?',(row['state'],row['id']))
   campaigns=c.execute("SELECT id FROM campaigns WHERE state='running'").fetchall()
   for row in campaigns:
    if not c.execute("SELECT 1 FROM jobs WHERE campaign=? AND state IN ('pending','queued','ready','sending')",(row['id'],)).fetchone():c.execute("UPDATE campaigns SET state='processed' WHERE id=?",(row['id'],))
 def appointments(self):
  with self.s.db() as c:rows=[dict(r) for r in c.execute("SELECT * FROM appointments WHERE state='pending_odoo'")]
  for r in rows:
   d=json.loads(r['detail']);company=int(d['company_id'])
   with self.s.db() as c:
    if not c.execute("UPDATE appointments SET state='creating' WHERE id=? AND state='pending_odoo'",(r['id'],)).rowcount:continue
   try:
    ids=odoo('calendar.event','create',company,vals_list=[{'name':'Visita · '+str(r['property_id']),'start':datetime.fromisoformat(r['start']).astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'),'stop':datetime.fromisoformat(r['stop']).astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'),'user_id':False,'partner_ids':[],'description':'Inmueble account.analytic.account ID '+str(r['property_id'])+' · Confirmada por el equipo · '+r['id']}])
    with self.s.db() as c:c.execute("UPDATE appointments SET state='registered' WHERE id=?",(r['id'],))
   except Exception:
    with self.s.db() as c:c.execute("UPDATE appointments SET state='uncertain' WHERE id=?",(r['id'],))
    self.issue('appointment:'+r['id'],'technical','Cita no confirmada en Odoo. Revisar antes de volver a crear.')
 def issues(self):
  with self.s.db() as c:rows=[dict(r) for r in c.execute("SELECT * FROM incidents WHERE state='pending' LIMIT 10")]
  for r in rows:
   if not self.eligible('issue:'+r['id']):continue
   try:
    assignee=credential('ASANA_TECH_ID') if r['kind']=='technical' else credential('ASANA_ELENA_ID');project=credential('ASANA_FOLLOWUP_PROJECT_ID')
    if not assignee or not project:continue
    with self.s.db() as c:
     c.execute("UPDATE incidents SET state='creating' WHERE id=? AND state='pending'",(r['id'],))
    import html
    api=Asana();expected='sistemas@ferrys.info' if r['kind']=='technical' else 'comercial@ferrys.info'
    user=api.call('/users/'+assignee)
    if user.get('email','').lower()!=expected:raise ValueError('Responsable Asana no corresponde al correo configurado')
    try:details=json.loads(r['detail'])
    except (ValueError,TypeError):details={}
    name=details.get('title') or ('Incidencia técnica' if r['kind']=='technical' else 'Revisar consulta')+' · '+r['id'][:80]
    notes=details.get('detail') or r['detail'];armando=credential('ASANA_ARMANDO_ID')
    mention='<p><a data-asana-gid="'+armando+'"/> Revisar seguimiento.</p>' if armando and armando.isdigit() else ''
    api.call('/tasks',{'name':name,'assignee':assignee,'projects':[project],'html_notes':'<body>'+mention+'<pre>'+html.escape(notes)+'</pre></body>','due_on':now().astimezone(MADRID).date().isoformat()})
    with self.s.db() as c:c.execute("UPDATE incidents SET state='registered' WHERE id=?",(r['id'],))
   except Exception:
    with self.s.db() as c:c.execute("UPDATE incidents SET state='uncertain' WHERE id=?",(r['id'],))
 def review_event(self,event,reason):
  with self.s.db() as c:
   t=c.execute('SELECT * FROM threads WHERE id=?',(event['thread'],)).fetchone();sender=c.execute('SELECT * FROM senders WHERE id=?',(t['sender'],)).fetchone();binding=c.execute('SELECT data FROM thread_context WHERE thread=?',(t['id'],)).fetchone()
   c.execute("UPDATE events SET state='review' WHERE id=?",(event['id'],))
  self.issue(event['id'],'commercial','Revisar consulta de '+t['destination']+' · '+reason[:1000])
  if binding:
   data,_,_=self.event_data(event,t,sender,json.loads(binding['data']))
   try:gateway('incident',event=data,reason=reason[:1000])
   except Exception:self.issue('crm-review:'+event['id'],'technical','No se pudo marcar Revisar en Odoo; consulta y detalle conservados en el panel')
 def run_once(self):
  try:self.statuses()
  except Exception as ex:self.issue('statuses','technical','Estados de proveedor pendientes: '+type(ex).__name__)
  if self.eligible('mailbox-poll'):
   from .mailbox import poll
   for account in self.cfg().get('inboxes',[]):
    if self.eligible('imap:'+account['id']):
     try:poll(self,account)
     except Exception as ex:self.backoff('imap:'+account['id']);self.issue('imap:'+account['id'],'technical',str(ex)[:300])
   with self.s.db() as c:c.execute("INSERT OR REPLACE INTO attempts VALUES('mailbox-poll',0,?)",(time.time()+60,))
  from .mail_inbox import drain
  drain(self)
  if not self.enabled():return
  self.issues()
  try:self.campaigns()
  except Exception as ex:self.issue('campaign-processing','technical',str(ex)[:300])
  if self.eligible('monthly'):
   from .monthly import prepare
   try:prepare(self)
   except Exception as ex:self.issue('monthly','technical',str(ex)[:300]);self.backoff('monthly')
   else:
    with self.s.db() as c:c.execute("INSERT OR REPLACE INTO attempts VALUES('monthly',0,?)",(time.time()+3600,))
  with self.s.db() as c:events=[dict(r) for r in c.execute("SELECT e.* FROM events e LEFT JOIN attempts a ON a.key=e.id WHERE e.state='queued' AND e.kind='text' AND (a.key IS NULL OR (a.count<5 AND a.next_at<?)) ORDER BY e.created LIMIT 10",(time.time(),))]
  for e in events:
   if self.eligible(e['id']):
    try:self.process_event(e)
    except Exception as ex:
     from .ai import QuotaPending
     if isinstance(ex,QuotaPending):
      with self.s.db() as c:c.execute('INSERT OR REPLACE INTO attempts VALUES(?,0,?)',(e['id'],time.time()+1800))
     else:
      self.backoff(e['id'])
      with self.s.db() as c:attempt=c.execute('SELECT count FROM attempts WHERE key=?',(e['id'],)).fetchone()[0]
      if isinstance(ex,ValueError) or attempt>=5:self.review_event(e,str(ex))
     self.issue(e['id'],'technical','Procesamiento pendiente para este contacto: '+str(ex)[:300])
  with self.s.db() as c:out=[dict(r) for r in c.execute("SELECT o.* FROM outbound o LEFT JOIN attempts a ON a.key='send:'||o.id WHERE o.state='ready' AND (a.key IS NULL OR (a.count<5 AND a.next_at<?)) ORDER BY o.created LIMIT 10",(time.time(),))]
  for row in out:
   try:self.dispatch(row)
   except Exception as ex:self.issue(row['id'],'technical',str(ex))
  self.complete_campaigns()
  with self.s.db() as c:follow=[r['key'] for r in c.execute("SELECT key FROM followups WHERE state='pending' LIMIT 10")]
  for key in follow:
   try:sync_one(self.m,key)
   except Exception:self.issue('asana:'+key,'technical','Seguimiento Asana pendiente; revisar configuración o estado incierto')
  if self.eligible('extension-poll'):
   from .extensions import run
   try:run(self)
   except Exception as ex:self.issue('extensions','technical',type(ex).__name__)
   with self.s.db() as c:c.execute("INSERT OR REPLACE INTO attempts VALUES('extension-poll',0,?)",(time.time()+60,))
  self.appointments()
  if self.eligible('knowledge'):
   from .knowledge import resume
   resume(self)
   with self.s.db() as c:c.execute("INSERT OR REPLACE INTO attempts VALUES('knowledge',0,?)",(time.time()+300,))
