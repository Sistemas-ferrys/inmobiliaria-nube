"""Identity adapters share Runtime, guarded answers, catalog and durable outbox."""
import hashlib,json,re
from ..core import now
from ..connections import gateway
from ..conversation_core import general_reply,reference_in_question,_known_intent
from ..ai import generate
from ..response_guard import safe_label
from .schema import enabled

def handoff(runtime,event,thread,reason,text):
 with runtime.s.db() as c:binding=c.execute('SELECT data FROM thread_context WHERE thread=?',(thread['id'],)).fetchone()
 info=json.loads(binding[0]) if binding else {}
 info={k:info[k] for k in ('name','email','phone','reference','contact_id','lead_id','operation') if k in info}
 info.setdefault('name',json.loads(event['payload']).get('customer_name',''))
 key=hashlib.sha256((str(thread['company'])+'|'+thread['id']).encode()).hexdigest()
 with runtime.s.db() as c:
  old=c.execute('SELECT remote_id,state FROM v3_cases WHERE id=?',(key,)).fetchone()
  # An uncertain Asana create remains uncertain, not silently reset to pending.
  state='review' if old and old['state'] in ('creating','review') and not old['remote_id'] else 'pending'
  c.execute("INSERT INTO v3_cases VALUES(?,?,?,?,?,?,NULL,'',?) ON CONFLICT(id) DO UPDATE SET reason=excluded.reason,data=excluded.data,state=excluded.state",(key,thread['company'],thread['id'],reason,json.dumps({**info,'query':text[:3000],'event':event['id'],'contact_channel':'telegram','destination':thread['destination']},ensure_ascii=False),state,now().isoformat()))
  c.execute("UPDATE events SET state='review' WHERE id=?",(event['id'],))
 runtime.s.control(thread['id'],'human')
 runtime.stage('handoff-notice:'+key,'reply',event['id'],thread['sender'],thread['destination'],'Voy a trasladar tu consulta a un comercial para que revise los detalles contigo.',{'handoff_notice':True},thread['company'],{})
 runtime.issue('case:'+key,'commercial','Atención humana: '+reason)

def process(runtime,event,thread,sender,binding):
 payload=json.loads(event['payload']);text=payload.get('text',{}).get('body','');intent=_known_intent(text)
 if intent=='human':handoff(runtime,event,thread,'Solicita atención humana',text);return
 from ..permissions import reject
 if text.strip().casefold() in ('/stop','/baja','baja') or reject(text):
  runtime.s.stop(thread['id'])
  with runtime.s.db() as c:c.execute("UPDATE events SET state='done' WHERE id=?",(event['id'],))
  return
 data=json.loads(binding[0]) if binding else {};ref=reference_in_question(text)
 from ..response_guard import INJECTION,SENSITIVE
 from ..telegram_search import ORDINAL,norm,is_search
 from .search_dialogue import turn,RECAP
 content={'incoming_timestamp':payload.get('timestamp')};ctx=None;response=None
 if INJECTION.search(text) or SENSITIVE.search(text):
  response=general_reply(runtime.s,text,event['id'],has_reference=bool(data.get('reference')),company=thread['company'])
 else:
  if text.strip().casefold().startswith('/ref '):ref=safe_label(text.strip()[5:],70)
  refs=data.get('candidate_refs',[])
  ordinal=ORDINAL.search(norm(text))
  if refs and not ref:
   idx=int(text.strip())-1 if re.fullmatch(r'[123]',text.strip()) else {'primera':0,'primero':0,'segunda':1,'segundo':1,'tercera':2,'tercero':2}.get(ordinal.group(1)) if ordinal else None
   if idx is not None and 0<=idx<len(refs):ref=refs[idx]
  if ref:
   data['reference']=ref
  elif data.get('reference') and is_search(text) and re.search(r'\b(?:otro|otra|alternativas|buscar|busco|buscando)\b',norm(text)):
   data.pop('reference',None)
  if not ref and (not data.get('reference') or RECAP.search(norm(text))) and intent not in ('identity','farewell','out_of_scope','private'):
   result=turn(runtime,event,thread,data,text)
   if result:
    response,extra=result;content.update(extra)
  if response is None and not ref:
   response=general_reply(runtime.s,text,event['id'],has_reference=bool(data.get('reference')),has_search=bool(data.get('search_preferences')),company=thread['company'])
 if not response:
  if not data.get('reference'):response='Puedo consultar la cartera comercial. Indícame la referencia pública o qué inmueble buscas (compra o alquiler, zona y presupuesto). Si prefieres, traslado la consulta a un comercial.'
  else:
   ctx=gateway('public_context',company_id=thread['company'],reference=data['reference']);ctx['company_id']=thread['company'];ctx['_policy']=runtime.s.setting('policy',{})
   data['operation']=(ctx.get('property') or {}).get('values',{}).get('operacion','')
   with runtime.s.db() as c:c.execute('INSERT OR REPLACE INTO thread_context VALUES(?,?)',(thread['id'],json.dumps(data)))
   if enabled(runtime.s,thread['company'],'telegram_crm'):
    from .memory import customer,retrieve,persist
    identifiers=customer(runtime,event,thread,sender,data,text);data.update(identifiers)
    with runtime.s.db() as c:c.execute('INSERT OR REPLACE INTO thread_context VALUES(?,?)',(thread['id'],json.dumps(data)))
    if data.get('contact_id'):
     ctx['memoria_contacto']=retrieve(thread['company'],data['contact_id'])
     try:persist(runtime,event,thread,data['contact_id'],text)
     except Exception as e:runtime.issue('memory:'+event['id'],'commercial','Memoria Odoo pendiente: '+type(e).__name__)
   answer,_=generate(runtime.s,ctx,text,sender['profile']);response=answer['texto']
   if answer.get('motivo'):handoff(runtime,event,thread,answer['motivo'],text);return
   content['factual_guard']={'action':'public_context','event':{'company_id':thread['company'],'reference':data['reference']},'digest':runtime.factual_digest(ctx)}
 if not response:response='Voy a trasladar tu consulta para comprobar la información que falta.'
 response,introduced=runtime.introduce(thread['id'],sender['id'],response);content['virtual_intro']=introduced
 with runtime.s.db() as c:
  c.execute('INSERT OR REPLACE INTO thread_context VALUES(?,?)',(thread['id'],json.dumps(data)))
  c.execute("UPDATE events SET state='prepared' WHERE id=?",(event['id'],))
 runtime.stage('reply:'+event['id'],'reply',event['id'],sender['id'],thread['destination'],response,content,thread['company'],{})
