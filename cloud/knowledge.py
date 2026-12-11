"""Send newly approved factual answers, without another model call."""
import hashlib,json,time,os
from .core import now
from .connections import gateway

def resume(runtime):
 s=runtime.s
 with s.db() as c:
  if os.getenv('APP_SCHEMA_MANAGED')!='true':c.execute('CREATE TABLE IF NOT EXISTS waiting_answers(id TEXT PRIMARY KEY,thread TEXT NOT NULL,event TEXT NOT NULL,state TEXT NOT NULL)')
  # Rotate the scan so unanswered old questions do not starve later approvals.
  stored=c.execute("SELECT value FROM cursors WHERE key='knowledge:cursor'").fetchone()
  cursor=json.loads(stored['value']) if stored else ''
  rows=[dict(r) for r in c.execute("SELECT w.* FROM waiting_answers w JOIN threads t ON t.id=w.thread WHERE w.state='waiting' AND t.control='automatic' AND t.optout=0 AND w.id>? ORDER BY w.id LIMIT 5",(cursor,))]
  if not rows:rows=[dict(r) for r in c.execute("SELECT w.* FROM waiting_answers w JOIN threads t ON t.id=w.thread WHERE w.state='waiting' AND t.control='automatic' AND t.optout=0 ORDER BY w.id LIMIT 5")]
 if rows:
  with s.db() as c:c.execute('INSERT OR REPLACE INTO cursors VALUES(?,?)',('knowledge:cursor',json.dumps(rows[-1]['id'])))
 for row in rows:
  try:
   with s.db() as c:t=c.execute('SELECT * FROM threads WHERE id=?',(row['thread'],)).fetchone()
   if not t or t['control']!='automatic' or t['optout']:continue
   e=json.loads(row['event']);ctx=gateway('context',event=e)
   if ctx.get('allowed') is not True or ctx.get('property',{}).get('ofertable') is not True:continue
   ctx['_policy']=s.setting('policy',{})
   answer=next((x['respuesta'] for x in ctx.get('conocimiento_autorizado',[]) if x.get('pregunta','').strip()==e['consulta'].strip()),None)
   if not answer:continue
   from .response_guard import validate_approved_text
   try:answer=validate_approved_text(answer,ctx)
   except ValueError:
    with s.db() as c:c.execute("UPDATE waiting_answers SET state='review' WHERE id=?",(row['id'],))
    runtime.issue('knowledge:'+row['id'],'commercial','Respuesta aprobada retenida por privacidad o política; revisar antes de reenviar')
    continue
   eid='approved:'+hashlib.sha256((row['id']+answer).encode()).hexdigest()
   approved_answer=answer
   answer,introduced=runtime.introduce(t['id'],t['sender'],answer)
   event={**e,'id_evento':eid,'canal':e['canal_respuesta'],'primer_contacto':False,'fecha':now().isoformat(),'mensaje_enviado':answer,'resultado':'A la espera de respuesta','resumen':str((ctx.get('lead') or {}).get('resumen',''))+'\nRespuesta autorizada entregada sobre la consulta pendiente.'}
   event.pop('motivo_tarea',None);event.pop('contacto',None)
   reserved=gateway('reserve',event=event)
   if reserved.get('enviar'):
    with s.db() as c:last=c.execute("SELECT payload FROM events WHERE thread=? AND kind='text' ORDER BY created DESC LIMIT 1",(t['id'],)).fetchone()
    stamp=json.loads(last[0]).get('timestamp') if last else None
    # Store as reply using original source so dispatch rechecks contact control.
    guard={'event':{k:v for k,v in e.items() if k in ('id_evento','company_id','canal','canal_respuesta','telefono','correo','referencia','nombre','consulta','fecha','primer_contacto','finalidad','lead_id','property_id')},'digest':runtime.factual_digest(ctx),'faq':{'question':e['consulta'],'answer':approved_answer}}
    runtime.stage(eid,'reply',row['id'],t['sender'],t['destination'],answer,{'incoming_timestamp':stamp,'virtual_intro':introduced,'factual_guard':guard},t['company'],{},reserved['id'])
   with s.db() as c:c.execute("UPDATE waiting_answers SET state='prepared' WHERE id=?",(row['id'],))
  except Exception as ex:runtime.issue('knowledge:'+row['id'],'technical','Respuesta aprobada pendiente: '+str(ex)[:250])
