import json,os,time
from ..core import now,MADRID

def tick(runtime):
 from .credentials import consume
 try:consume(runtime.s)
 except Exception as exc:runtime.issue('v3:credentials','technical','Bóveda pendiente: '+type(exc).__name__)
 from .telegram import poll,drain
 try:poll(runtime);drain(runtime)
 except Exception as exc:runtime.issue('v3:telegram','technical','Telegram pendiente: '+type(exc).__name__)
 # All ancillary tasks isolated: one bad source cannot stop other customers.
 from .schema import enabled
 from .jobs import capture_run
 day=now().astimezone(MADRID).date().isoformat()
 with runtime.s.db() as c:searches=[dict(r) for r in c.execute('SELECT id,company FROM v3_capture_searches WHERE enabled=1 ORDER BY id LIMIT 100')]
 for search in searches:
  if not enabled(runtime.s,search['company'],'capture'):continue
  key='v3:daily:'+day+':'+search['id']
  with runtime.s.db() as c:r=c.execute('SELECT state FROM scheduled_runs WHERE key=?',(key,)).fetchone()
  if r or not runtime.eligible(key):continue
  try:
   stats=capture_run(runtime.s,search['company'],search['id'])
   with runtime.s.db() as c:c.execute('INSERT OR REPLACE INTO scheduled_runs VALUES(?,?,?,?)',(key,now().isoformat(),'done',json.dumps({'company':search['company'],**stats})))
  except Exception as exc:
   runtime.backoff(key);runtime.issue(key,'technical','Captación pendiente: '+type(exc).__name__)
 from .capture_delivery import tick as deliver
 try:deliver(runtime.s)
 except Exception as exc:runtime.issue('v3:exports','technical','Exportaciones pendientes: '+type(exc).__name__)
 from .cases import tick as cases
 try:cases(runtime)
 except Exception as exc:runtime.issue('v3:cases','technical','Revisiones pendientes: '+type(exc).__name__)
