import imaplib,json,re,hashlib,os
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr,parsedate_to_datetime
from datetime import datetime,timezone
from .core import parse_eml,now
from .connections import secret

def process_message(runtime,account,raw,message,date):
    """Interpret only a receipt already stored by mail_inbox.persist."""
    d=parse_eml(raw);mid=str(message.get('Message-ID') or hashlib.sha256(raw).hexdigest())
    if account.get('kind')=='portal':
        authserv=account.get('authserv_id','mx.google.com')
        headers=[str(x) for x in message.get_all('Authentication-Results',[]) if str(x).strip().startswith(authserv+';')]
        from_domain=parseaddr(str(message['From']))[1].split('@')[-1].lower()
        # The dedicated, trusted MTA must strip forged Authentication-Results
        # bearing its own authserv-id. Ambiguous duplicates are never trusted.
        verified=len(headers)==1 and bool(re.search(r'\bdkim=pass\b',headers[0],re.I)) and bool(re.search(r'header\.(?:i|d)=@?'+re.escape(from_domain)+r'(?:\s|;|$)',headers[0],re.I))
        if d['portal']=='desconocido' or not verified:
            runtime.issue('mail:'+account['id']+':'+mid,'technical','Notificación no autenticada o formato desconocido; copia conservada sin responder')
            return 'review'
        from .intake import Intake
        d['date_iso']=date.isoformat();Intake(runtime).enqueue(account,d)
    else:
        # Exact From-address alone does not authenticate a person's identity.
        # The trusted receiving MTA must remove forged Authentication-Results.
        authserv=account.get('authserv_id','mx.google.com')
        headers=[str(x) for x in message.get_all('Authentication-Results',[]) if str(x).strip().startswith(authserv+';')]
        domain=parseaddr(str(message['From']))[1].split('@')[-1].lower()
        verified=len(headers)==1 and bool(re.search(r'\bdkim=pass\b',headers[0],re.I)) and bool(re.search(r'header\.(?:i|d)=@?'+re.escape(domain)+r'(?:\s|;|$)',headers[0],re.I))
        if not verified:
            runtime.issue('mail-auth:'+account['id']+':'+mid,'commercial','Identidad del correo no autenticada; revisar sin responder automáticamente')
            return 'review'
        address=parseaddr(str(message['From']))[1].lower()
        if address and address!=account['user'].lower():
            from .mail_followup import receive
            receive(runtime,account['sender_id'],address,message,d['text'][-16000:],date.isoformat())
            with runtime.s.db() as c:existing=c.execute('SELECT id FROM threads WHERE sender=? AND destination=?',(account['sender_id'],address)).fetchone()
            result=runtime.s.ingest(account['sender_id'],address,mid,'text' if not any(message.iter_attachments()) else 'attachment',{'text':{'body':d['text'][-6000:]},'timestamp':str(date.timestamp()),'message_id':mid})
            if result.get('inserted') and not existing and account.get('chatbot_enabled'):runtime.s.control(result['thread'],'automatic')
    return 'processed'

def poll(runtime,account):
    from .deployment import external_allowed
    external_allowed('lectura IMAP')
    from .mail_inbox import persist,process
    s=runtime.s;key='imap:'+account['id'];start=datetime.fromisoformat((os.getenv('INGRESS_PROCESS_FROM') or secret('ODOO_BOT_PROCESS_FROM')).replace('Z','+00:00'))
    if start.tzinfo is None:raise ValueError('Fecha de inicio con zona horaria obligatoria')
    with imaplib.IMAP4_SSL(account['host'],int(account.get('port',993)),timeout=20) as mailbox:
        mailbox.login(account['user'],secret(account['password_env']))
        if mailbox.select(account.get('folder','INBOX'),readonly=True)[0]!='OK':raise ValueError('No se pudo seleccionar el buzón IMAP')
        validity=(mailbox.response('UIDVALIDITY')[1] or [b''])[0].decode()
        with s.db() as c:r=c.execute('SELECT value FROM cursors WHERE key=?',(key,)).fetchone()
        cursor=json.loads(r[0]) if r else {'validity':validity,'uid':0}
        if cursor['validity']!=validity:cursor={'validity':validity,'uid':0}
        status,ids=mailbox.uid('search',None,'SINCE',start.strftime('%d-%b-%Y'))
        if status!='OK':raise ValueError('IMAP no pudo listar mensajes')
        for uid in [x for x in ids[0].split() if int(x)>cursor['uid']][:50]:
            status,metadata=mailbox.uid('fetch',uid,'(RFC822.SIZE INTERNALDATE)')
            if status!='OK':raise ValueError('No se pudo leer metadatos IMAP')
            meta=b' '.join(x if isinstance(x,bytes) else x[0] for x in metadata if isinstance(x,(bytes,tuple)))
            size=re.search(rb'RFC822.SIZE (\d+)',meta,re.I);length=int(size.group(1)) if size else None
            received=re.search(rb'INTERNALDATE "([^"]+)"',meta,re.I)
            try:date=datetime.strptime(received.group(1).decode(),'%d-%b-%Y %H:%M:%S %z').astimezone(timezone.utc) if received else now()
            except ValueError:date=now()
            if os.getenv('DEPLOYMENT_ROLE')=='cloud' and (length is None or not received):raise ValueError('El servidor IMAP no dio tamaño/fecha de recepción fiables')
            from .mail_inbox import MAX_RAW
            if length is not None and length>MAX_RAW:
                persist(runtime,account,validity,uid.decode(),b'',date.isoformat(),raw_size=length)
                cursor={'validity':validity,'uid':int(uid)}
                with s.db() as c:c.execute('INSERT OR REPLACE INTO cursors VALUES(?,?)',(key,json.dumps(cursor)))
                continue
            status,data=mailbox.uid('fetch',uid,'(BODY.PEEK[])')
            if status!='OK':raise ValueError('No se pudo leer el mensaje IMAP')
            raw=next(v[1] for v in data if isinstance(v,tuple))
            # INTERNALDATE is the receiver timestamp. A forged Date header must
            # not make a newly delivered enquiry disappear before persistence.
            if date>=start:
                # Deliberately outside processing exception handling. If persistence
                # fails, the cursor is NOT advanced; the IMAP original is untouched.
                receipt=persist(runtime,account,validity,uid.decode(),raw,date.isoformat())
                process(runtime,account,receipt)
            cursor={'validity':validity,'uid':int(uid)}
            with s.db() as c:c.execute('INSERT OR REPLACE INTO cursors VALUES(?,?)',(key,json.dumps(cursor)))
