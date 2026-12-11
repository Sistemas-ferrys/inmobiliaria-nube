"""Official Gmail REST/OAuth adapter. No browser sessions, no marking mail as read.
Requires an approved OAuth client and refresh token; remains inactive if absent.
"""
import base64,json,time
from urllib.parse import urlencode
from datetime import datetime,timezone
from .safe_http import json_request
from .vault import get
TOKENS={}
class Gmail:
 def __init__(self,account):self.a=account
 def token(self):
  key=self.a['id'];cached=TOKENS.get(key)
  if cached and cached[1]>time.time()+60:return cached[0]
  names={k:self.a.get(k+'_env','GMAIL_'+k.upper()) for k in ('client_id','client_secret','refresh_token')}
  values={k:get(v) for k,v in names.items()}
  if not all(values.values()):raise ValueError('Faltan credenciales OAuth de Gmail')
  body=urlencode({**values,'grant_type':'refresh_token'}).encode()
  from .safe_http import request_bytes,json_body
  response=request_bytes('https://oauth2.googleapis.com/token',body,{'Content-Type':'application/x-www-form-urlencoded'},hosts={'oauth2.googleapis.com'})
  if response.status!=200:raise ValueError('Gmail OAuth rechazado; revisar autorización')
  data=json_body(response);TOKENS[key]=(data['access_token'],time.time()+min(int(data.get('expires_in',3600)),3600));return data['access_token']
 def call(self,path,data=None):
  if not path.startswith('/') or '..' in path:raise ValueError('Ruta Gmail inválida')
  return json_request('https://gmail.googleapis.com/gmail/v1/users/me'+path,data,{'Authorization':'Bearer '+self.token()},hosts={'gmail.googleapis.com'},max_bytes=5_000_000)
 def verify(self):
  r=self.call('/profile')
  if r.get('emailAddress','').lower()!=(self.a.get('address') or self.a.get('user','')).lower():raise ValueError('La identidad OAuth no coincide con la cuenta configurada')
  return {'authenticated':True,'email_matches':True,'messages_sent':False}
 def send(self,message):
  self.verify();r=self.call('/messages/send',{'raw':base64.urlsafe_b64encode(message.as_bytes()).decode()})
  if not r.get('id'):raise ValueError('Envío Gmail sin confirmar; no repetir automáticamente')
  return r['id'],'accepted'
 def poll(self,runtime):
  from .mail_inbox import persist,process
  from .core import now
  # Bounded initial scan; page cursor is retained only after durable persistence.
  # The dedicated mailbox and initial range must be checked before activation.
  start=datetime.fromisoformat(self.a['process_from'].replace('Z','+00:00'))
  if start.tzinfo is None:raise ValueError('Gmail process_from requiere zona horaria')
  key='gmail-pages:'+self.a['id'];s=runtime.s
  with s.db() as c:r=c.execute('SELECT value FROM cursors WHERE key=?',(key,)).fetchone()
  page=json.loads(r['value']) if r else None
  query={'maxResults':25,'labelIds':'INBOX','q':'after:'+str(int(start.timestamp()))}
  if page:query['pageToken']=page
  result=self.call('/messages?'+urlencode(query));done=0
  for entry in result.get('messages',[]):
   mid=entry['id']
   if not isinstance(mid,str) or not mid.isalnum():raise ValueError('ID Gmail inválido')
   receipt=self.call('/messages/'+mid+'?format=raw')
   received=datetime.fromtimestamp(int(receipt['internalDate'])/1000,timezone.utc)
   raw=base64.urlsafe_b64decode(receipt['raw']+'===')
   if received>=start:row=persist(runtime,self.a,'gmail-api-v1',mid,raw,received.isoformat());process(runtime,self.a,row);done+=1
  with s.db() as c:c.execute('INSERT OR REPLACE INTO cursors VALUES(?,?)',(key,json.dumps(result.get('nextPageToken'))))
  return done
