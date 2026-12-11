"""Telegram is a transport for the existing Runtime/Store, not another chatbot."""
import hashlib,json,os,time
from pathlib import Path
from ..core import now
from ..community_api import telegram
from .schema import enabled
_LOCKS={}
_LEGACY=[]
def acquire(account):
 import fcntl
 root=Path(os.getenv('DATA_DIR','/private'));identifier=str(account['external_id'])
 if identifier in _LOCKS:return
 handles=[]
 try:
  # Also exclude the legacy one-bot readers while transitioning their journal.
  for name in (([] if _LEGACY else ['telegram-public.lock','telegram-pilot.lock'])+['telegram-bot-'+identifier+'.lock']):
   handle=open(root/name,'a');fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB);handles.append(handle)
 except Exception:
  for h in handles:h.close()
  raise ValueError('Existe un lector Telegram previo; no se inicia otro') from None
 # Legacy locks are a migration barrier; holding them for the process is safe.
 if not _LEGACY:_LEGACY.extend(handles[:-1])
 _LOCKS[identifier]=handles

def admit(store,account,chat):
 company=account['company'];stamp=int(time.time());period=str(stamp//3600);key='v3:tg:rate:'+str(company)+':'+account['id']+':'+str(chat)+':'+period
 with store.db() as c:
  c.execute('BEGIN IMMEDIATE');row=c.execute('SELECT count FROM attempts WHERE key=?',(key,)).fetchone();count=row[0] if row else 0
  if count>=12:return False
  c.execute('INSERT OR REPLACE INTO attempts VALUES(?,?,?)',(key,count+1,(stamp//3600+1)*3600))
 return True

def ingest(runtime,account,updates):
 if not isinstance(updates,list) or len(updates)>100:raise ValueError('Lote Telegram inválido')
 cursor_key='v3:tg:cursor:'+str(account['external_id'])
 for update in updates:
  uid=update.get('update_id');message=update.get('message') or {};chat=message.get('chat') or {};author=message.get('from') or {};cid=chat.get('id');text=message.get('text')
  if type(uid) is not int or uid<0:raise ValueError('Update ID inválido')
  valid=(chat.get('type')=='private' and type(cid) is int and cid>0 and author.get('id')==cid and not author.get('is_bot') and type(message.get('message_id')) is int)
  if valid:
   with runtime.s.db() as c:prior=c.execute('SELECT 1 FROM events WHERE id=?',(account['id']+':'+str(uid),)).fetchone()
   if not prior and admit(runtime.s,account,cid):
    kind='text' if isinstance(text,str) and len(text)<=6000 else 'attachment'
    payload={'text':{'body':text[:6000] if isinstance(text,str) else ''},'timestamp':str(message.get('date',int(time.time()))),'customer_name':str(author.get('first_name',''))[:100],'telegram_message_id':message['message_id']}
    # Store.ingest commits before getUpdates can acknowledge the next cursor.
    with runtime.s.db() as c:existing=c.execute('SELECT 1 FROM threads WHERE sender=? AND destination=?',(account['id'],str(cid))).fetchone()
    result=runtime.s.ingest(account['id'],str(cid),str(uid),kind,payload)
    if result.get('inserted') and not existing and account.get('chatbot_enabled'):runtime.s.control(result['thread'],'automatic')
  with runtime.s.db() as c:
   previous=c.execute('SELECT value FROM cursors WHERE key=?',(cursor_key,)).fetchone();old=int(previous[0]) if previous else 0
   c.execute('INSERT OR REPLACE INTO cursors VALUES(?,?)',(cursor_key,str(max(old,uid+1))))

def migrate_cursor(store,account):
 """Never assume a legacy journal belongs to an arbitrary new bot."""
 import sqlite3
 if account.get('token_env')!='TELEGRAM_BOT_TOKEN':return
 key='v3:tg:cursor:'+str(account['external_id'])
 with store.db() as c:
  if c.execute('SELECT 1 FROM cursors WHERE key=?',(key,)).fetchone():return
 paths=[Path(os.getenv('DATA_DIR','/private'))/name for name in ('telegram-public.sqlite','telegram-pilot.sqlite')]
 values=[]
 for path in paths:
  if not path.exists():continue
  with sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True) as db:
   row=db.execute("SELECT value FROM state WHERE key='cursor'").fetchone()
   if row:values.append(int(row[0]))
 if values:
  if len(set(values))>1:raise ValueError('Cursores de lectores previos diferentes; conciliar antes de activar')
  with store.db() as c:c.execute('INSERT OR IGNORE INTO cursors VALUES(?,?)',(key,str(values[0])))

def poll(runtime):
 from ..deployment import external_allowed
 for account in runtime.cfg().get('senders',[]):
  if account.get('channel')!='telegram' or not account.get('enabled') or not enabled(runtime.s,account['company'],'telegram_receive'):continue
  key='v3:tg:poll:'+account['id']
  if not runtime.eligible(key):continue
  try:
   external_allowed('recepción Telegram');acquire(account);migrate_cursor(runtime.s,account)
   with runtime.s.db() as c:r=c.execute('SELECT value FROM cursors WHERE key=?',('v3:tg:cursor:'+str(account['external_id']),)).fetchone()
   updates=telegram('getUpdates',account['token_env'],{'offset':int(r[0]) if r else 0,'timeout':0,'limit':25,'allowed_updates':['message']})
   ingest(runtime,account,updates)
  except Exception as exc:runtime.backoff(key);runtime.issue(key,'technical','Telegram pendiente: '+type(exc).__name__)

def drain(runtime):
 # Same durable processor, response guard, supervisor and outbox as other channels.
 with runtime.s.db() as c:rows=[dict(r) for r in c.execute("SELECT e.*,t.company FROM events e JOIN threads t ON t.id=e.thread JOIN senders s ON s.id=t.sender JOIN v3_modules m ON m.company=t.company AND m.module='telegram_reply' AND m.enabled=1 LEFT JOIN attempts a ON a.key=e.id WHERE s.channel='telegram' AND e.state='queued' AND e.kind='text' AND t.control='automatic' AND t.optout=0 AND (a.key IS NULL OR (a.count<3 AND a.next_at<?)) AND NOT EXISTS (SELECT 1 FROM events p WHERE p.thread=e.thread AND p.state='queued' AND (p.created<e.created OR (p.created=e.created AND p.id<e.id))) ORDER BY e.created,e.id LIMIT 5",(time.time(),))]
 for event in rows:
  if not enabled(runtime.s,event['company'],'telegram_reply') or not runtime.eligible(event['id']):continue
  try:runtime.process_event(event)
  except Exception as exc:
   runtime.backoff(event['id'])
   with runtime.s.db() as c:attempt=c.execute('SELECT count FROM attempts WHERE key=?',(event['id'],)).fetchone()
   if attempt and attempt[0]>=3:
    from .conversation import handoff
    with runtime.s.db() as c:thread=dict(c.execute('SELECT * FROM threads WHERE id=?',(event['thread'],)).fetchone())
    handoff(runtime,event,thread,'Consulta pendiente tras tres intentos técnicos',json.loads(event['payload']).get('text',{}).get('body',''))
   runtime.issue('tg:'+event['id'],'commercial','Consulta Telegram pendiente: '+type(exc).__name__)
 with runtime.s.db() as c:jobs=[dict(r) for r in c.execute("SELECT o.* FROM outbound o JOIN senders s ON s.id=o.sender JOIN v3_modules m ON m.company=o.company AND m.module='telegram_reply' AND m.enabled=1 LEFT JOIN attempts a ON a.key='send:'||o.id WHERE s.channel='telegram' AND o.kind='reply' AND o.state='ready' AND (a.key IS NULL OR (a.count<5 AND a.next_at<?)) ORDER BY o.created LIMIT 5",(time.time(),))]
 for row in jobs:
  try:runtime.dispatch(row)
  except Exception as exc:runtime.backoff('send:'+row['id']);runtime.issue('tg-send:'+row['id'],'technical','Envío pendiente: '+type(exc).__name__)
