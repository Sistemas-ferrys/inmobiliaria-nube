import json,re,secrets
from ..core import now
CHANNELS={'telegram','whatsapp','email'}
def save(store,company,data,actor):
 if data.get('channel') not in CHANNELS or not re.fullmatch(r'[a-zA-Z0-9_-]{1,60}',data.get('id','')):raise ValueError('Cuenta/canal no válido')
 allowed={'id','channel','label','external_id','token_env','business_name','profile','smtp_host','smtp_port','smtp_user','smtp_security','password_env','signature_html','chatbot_enabled','company','address','imap_host','imap_port','imap_user','imap_password_env','imap_folder','authserv_id'}
 if set(data)-allowed:raise ValueError('Campo de cuenta no admitido; las claves se guardan en la bóveda')
 if type(company) is not int or company<=0:raise ValueError('Empresa inválida')
 clean={**data,'company':company,'enabled':False};channel=data['channel']
 if channel in ('telegram','whatsapp') and not re.fullmatch(r'[0-9]{1,32}',str(data.get('external_id',''))):raise ValueError('ID oficial numérico requerido')
 if channel=='telegram' and not re.fullmatch(r'TELEGRAM_(?:BOT_)?TOKEN(?:_[A-Z0-9_]+)?',data.get('token_env','')):raise ValueError('Variable privada de Telegram requerida')
 if channel=='whatsapp' and not re.fullmatch(r'META_TOKEN_[A-Z0-9_]+',data.get('token_env','')):raise ValueError('Variable privada Meta requerida')
 if channel=='email':
  address=str(data.get('address') or data.get('external_id','')).strip().lower()
  if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',address) or any(ch in address for ch in '\r\n'):raise ValueError('Dirección de correo no válida')
  clean.update(address=address,external_id=address)
  if not re.fullmatch(r'SMTP_PASSWORD_[A-Z0-9_]+',data.get('password_env','')):raise ValueError('Variable SMTP_PASSWORD_* requerida')
  if not data.get('smtp_host') or not data.get('smtp_user') or data.get('smtp_security','ssl') not in ('ssl','starttls'):raise ValueError('SMTP con TLS obligatorio')
  clean['smtp_port']=int(data.get('smtp_port') or 465)
  if clean['smtp_port'] not in (465,587):raise ValueError('Puerto SMTP TLS no permitido')
  if data.get('imap_host'):
   if not data.get('imap_user') or not re.fullmatch(r'IMAP_PASSWORD_[A-Z0-9_]+',data.get('imap_password_env','')):raise ValueError('Usuario y variable IMAP_PASSWORD_* requeridos')
   clean['imap_port']=int(data.get('imap_port') or 993)
   if clean['imap_port']!=993:raise ValueError('IMAP requiere TLS en el puerto 993')
   if not re.fullmatch(r'[a-zA-Z0-9_.-]{1,200}',data.get('authserv_id','')):raise ValueError('Identifica el servidor Authentication-Results de confianza del buzón')
  if len(data.get('signature_html',''))>50000:raise ValueError('Pie de firma demasiado grande')
  # The signature is administrator-authored email HTML, never rendered by this UI.
 with store.db() as c:
  old=c.execute('SELECT * FROM v3_accounts WHERE id=?',(data['id'],)).fetchone()
  if old:
   before=json.loads(old['data'])
   if old['company']!=company or old['channel']!=channel or before.get('external_id')!=clean.get('external_id'):raise ValueError('La identidad de una cuenta no se cambia; crea otra')
   if old['enabled']:raise ValueError('Pausa la cuenta antes de cambiar configuración')
  c.execute("INSERT INTO v3_accounts VALUES(?,?,?,?,0,'pending') ON CONFLICT(id) DO UPDATE SET data=excluded.data,state='pending'",(data['id'],company,channel,json.dumps(clean,ensure_ascii=False)))
  store.audit(c,'v3_account_configured',{'id':data['id'],'company':company,'actor':actor})
 return data['id']

def append_config(base):
 import os
 role=os.getenv('DEPLOYMENT_ROLE','legacy')
 if role=='cloud' and os.getenv('IS_ADMIN_PANEL')!='true':return base
 from ..database import connect
 from pathlib import Path
 try:
  with connect(Path(os.getenv('DATA_DIR','/data'))/'cloud.sqlite') as c:
   companies=[r[0] for r in c.execute("SELECT id FROM v3_companies WHERE state='authorized'")]
   rows=[dict(r) for r in c.execute("SELECT * FROM v3_accounts WHERE enabled=1 AND state='verified'")]
 except Exception as exc:
  if type(exc).__name__ in ('OperationalError','UndefinedTable','InsufficientPrivilege'):return base
  raise
 base={**base,'companies':list(dict.fromkeys(base.get('companies',[])+companies))}
 if role=='cloud':return base
 inboxes=list(base.get('inboxes',[]))
 accounts=list(base.get('senders',[]));known={a['id'] for a in accounts}
 for row in rows:
  if row['company'] not in base['companies']:continue
  if row['id'] in known:continue # Immutable files remain authoritative for old accounts.
  data=json.loads(row['data']);accounts.append({**data,'enabled':True})
  if row['channel']=='email' and data.get('imap_host'):
   inboxes.append({'id':'v3-mail-'+row['id'],'company':row['company'],'kind':'reply','host':data['imap_host'],'port':int(data.get('imap_port',993)),'user':data['imap_user'],'password_env':data['imap_password_env'],'folder':data.get('imap_folder') or 'INBOX','sender_id':row['id'],'authserv_id':data['authserv_id'],'chatbot_enabled':data.get('chatbot_enabled',False)})
 return {**base,'senders':accounts,'inboxes':inboxes}

def verify(store,row):
 from ..community_api import telegram
 from ..vault import get
 data=json.loads(row['data'])
 if row['channel']=='telegram':
  me=telegram('getMe',data['token_env']);hook=telegram('getWebhookInfo',data['token_env'])
  if str(me.get('id'))!=str(data.get('external_id')) or me.get('is_bot') is not True:raise ValueError('El token no corresponde al bot configurado')
  if hook.get('url'):raise ValueError('El bot tiene webhook activo; no se añade otro lector')
 elif row['channel']=='email':
  import smtplib,imaplib,ssl
  from ..deployment import external_allowed
  external_allowed('verificación SMTP/IMAP sin enviar mensajes')
  smtp=smtplib.SMTP_SSL if data.get('smtp_security','ssl')=='ssl' else smtplib.SMTP
  with smtp(data['smtp_host'],data['smtp_port'],timeout=15,**({'context':ssl.create_default_context()} if smtp is smtplib.SMTP_SSL else {})) as client:
   if smtp is smtplib.SMTP:client.starttls(context=ssl.create_default_context())
   client.login(data['smtp_user'],get(data['password_env']));client.noop()
  if data.get('imap_host'):
   with imaplib.IMAP4_SSL(data['imap_host'],data['imap_port'],timeout=15) as client:
    client.login(data['imap_user'],get(data['imap_password_env']));status,_=client.select(data.get('imap_folder') or 'INBOX',readonly=True)
    if status!='OK':raise ValueError('Carpeta IMAP no verificable')
 else:raise ValueError('Meta pendiente: conservar desactivado hasta comprobar cuenta y webhook oficial')
 with store.db() as c:
  # One active owner per bot, even across companies/aliases of the same token.
  for other in c.execute("SELECT id,data FROM v3_accounts WHERE channel=? AND state='verified' AND enabled=1 AND id<>?",(row['channel'],row['id'])):
   if str(json.loads(other['data']).get('external_id'))==str(data['external_id']):raise ValueError('Bot ya asignado a otra cuenta activa')
 data['enabled']=True;data['label']=data.get('label') or row['id'];store.add_sender(data)
 with store.db() as c:c.execute("UPDATE v3_accounts SET state='verified',enabled=1 WHERE id=?",(row['id'],))
