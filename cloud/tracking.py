"""Signed optional Mailgun observations. Never equate an open to a reply."""
import hashlib,hmac,json,time
from .core import now
from .vault import get

def mailgun(store,payload):
    sig=payload.get('signature',{});stamp=str(sig.get('timestamp',''));token=str(sig.get('token',''));key=get('MAILGUN_WEBHOOK_SIGNING_KEY')
    if not key or not stamp.isdigit() or abs(time.time()-int(stamp))>900:raise PermissionError('Webhook caducado o sin configuración')
    expected=hmac.new(key.encode(),(stamp+token).encode(),hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected,str(sig.get('signature',''))):raise PermissionError('Firma incorrecta')
    event=payload.get('event-data',{});kind=event.get('event');mid=str(event.get('message',{}).get('headers',{}).get('message-id','')).strip('<>')
    if kind not in ('opened','clicked','delivered','failed','complained','unsubscribed') or not mid:raise ValueError('Evento de proveedor no admitido')
    with store.db() as c:
        row=c.execute('SELECT * FROM outbound WHERE provider_id IN (?,?)',(mid,'<'+mid+'>')).fetchone()
        if not row:return {'state':'unmatched'}
        identifier=hashlib.sha256((str(event.get('id') or token)+':'+kind).encode()).hexdigest()
        c.execute('INSERT OR IGNORE INTO provider_observations VALUES(?,?,?,?,?,0)',(identifier,row['company'],row['id'],kind,now().isoformat()))
        if kind in ('complained','unsubscribed'):
            c.execute('INSERT OR IGNORE INTO exclusions VALUES(?,?,?,?,?)',(row['company'],'email',row['destination'],kind,now().isoformat()))
        # Permanent failures are recorded for human review, not silently deleted.
        if kind=='failed' and event.get('severity')=='permanent':c.execute("UPDATE outbound SET state='rejected' WHERE id=?",(row['id'],))
    return {'state':'recorded','human_read_verified':False}

def confirm(store,identifier,actor):
    with store.db() as c:
        r=c.execute('SELECT * FROM provider_observations WHERE id=?',(identifier,)).fetchone()
        if not r or r['kind'] not in ('opened','clicked'):raise ValueError('Observación no confirmable')
        status='Visto' if r['kind']=='opened' else 'Abierto'
        c.execute('UPDATE provider_observations SET verified=1 WHERE id=?',(identifier,))
        previous=c.execute('SELECT status FROM campaign_tracking WHERE job=?',(r['job'],)).fetchone()
        if not previous or previous['status'] not in ('Respondido','Revisar'):
            c.execute('INSERT OR REPLACE INTO campaign_tracking VALUES(?,?,?,?,?)',(r['job'],r['company'],status,now().isoformat(),'Verificado por '+actor))
        store.audit(c,'tracking_verified',{'id':identifier,'actor':actor})
