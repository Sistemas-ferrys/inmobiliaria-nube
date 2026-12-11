"""Durable encrypted mail receipt before cursor advancement or interpretation."""
import hashlib,json
from .core import now
from .vault import cipher
MAX_RAW=2_000_000

def company_for(runtime,account):
    cfg=runtime.cfg();company=account.get('company')
    if not company and account.get('sender_id'):
        sender=next((x for x in cfg.get('senders',[]) if x['id']==account['sender_id']),{})
        company=sender.get('company')
    if not company or int(company) not in cfg.get('companies',[]):raise ValueError('El buzón necesita una compañía autorizada explícita')
    return int(company)

def persist(runtime,account,validity,uid,raw,received,raw_size=None):
    company=company_for(runtime,account);key=hashlib.sha256((account['id']+'|'+validity+'|'+str(uid)).encode()).hexdigest()
    oversize=max(len(raw),raw_size or 0)>MAX_RAW;encrypted='' if oversize else cipher().encrypt(raw).decode()
    state='review' if oversize else 'queued';error='oversize_original_retained_in_imap' if oversize else ''
    with runtime.s.db() as c:
        digest='body_not_downloaded' if oversize and not raw else hashlib.sha256(raw).hexdigest()
        c.execute('INSERT OR IGNORE INTO mail_ingress VALUES(?,?,?,?,?,?,?,?,?,?,?)',(key,company,account['id'],validity,str(uid),encrypted,received,state,error,digest,now().isoformat()))
        row=c.execute('SELECT * FROM mail_ingress WHERE id=?',(key,)).fetchone()
        if row['company']!=company:raise ValueError('El buzón cambió de compañía: revisar sin reasignar consultas antiguas')
    return dict(row)

def process(runtime,account,row):
    from .mailbox import process_message
    from email.parser import BytesParser
    from email import policy
    from datetime import datetime
    if row['state'] not in ('queued','processing'):return
    if row['company']!=company_for(runtime,account):raise ValueError('Compañía de buzón modificada')
    try:
        if not row['raw_enc']:raise ValueError('Mensaje grande: revisar el original en IMAP')
        raw=cipher().decrypt(row['raw_enc'].encode());message=BytesParser(policy=policy.default).parsebytes(raw)
        state=process_message(runtime,account,raw,message,datetime.fromisoformat(row['received']))
        reason='portal_authentication_or_format_not_verified' if state=='review' else ''
        with runtime.s.db() as c:c.execute('UPDATE mail_ingress SET state=?,error=? WHERE id=?',(state,reason,row['id']))
    except Exception as error:
        with runtime.s.db() as c:c.execute("UPDATE mail_ingress SET state='review',error=? WHERE id=?",(type(error).__name__,row['id']))
        runtime.issue('mail-inbox:'+row['id'],'commercial','Correo conservado en cola de revisión; buzón '+account['id']+' · UID '+row['uid']+' · '+type(error).__name__)

def retry(store,identifier):
    with store.db() as c:
        row=c.execute('SELECT raw_enc FROM mail_ingress WHERE id=?',(identifier,)).fetchone()
        if not row or not row['raw_enc']:raise ValueError('No hay copia para reprocesar: revisa el correo original')
        c.execute("UPDATE mail_ingress SET state='queued',error='' WHERE id=?",(identifier,))

def drain(runtime):
    accounts={a['id']:a for a in runtime.cfg().get('inboxes',[])}
    if not accounts:return
    marks=','.join('?' for _ in accounts)
    with runtime.s.db() as c:rows=[dict(r) for r in c.execute("SELECT * FROM mail_ingress WHERE state='queued' AND account IN ("+marks+") ORDER BY created,id LIMIT 25",list(accounts))]
    for row in rows:
        account=accounts.get(row['account'])
        if not account:
            with runtime.s.db() as c:c.execute("UPDATE mail_ingress SET state='review',error='mailbox_no_longer_configured' WHERE id=?",(row['id'],))
            continue
        try:process(runtime,account,row)
        except Exception as error:
            with runtime.s.db() as c:c.execute("UPDATE mail_ingress SET state='review',error=? WHERE id=?",(type(error).__name__,row['id']))
