"""Authorized registration independent from human/automatic response mode."""
import hashlib,json,re
from .core import now
from .conversation_core import _known_intent
from .intake import crm_register

def run(runtime):
    store=runtime.s
    with store.db() as c:
        events=[dict(r) for r in c.execute("SELECT e.*,t.sender,t.destination,t.company FROM events e JOIN threads t ON t.id=e.thread WHERE e.kind='text' AND NOT EXISTS(SELECT 1 FROM crm_pending p WHERE p.id='query:'||e.id) ORDER BY e.created,e.id LIMIT 30")]
    for event in events:
        p=json.loads(event['payload']);body=p.get('text',{});text=body.get('body','') if isinstance(body,dict) else str(body)
        key='query:'+event['id']
        with store.db() as c:
            prior=c.execute('SELECT data FROM thread_context WHERE thread=?',(event['thread'],)).fetchone()
            binding=json.loads(prior['data']) if prior else {}
            account=c.execute('SELECT channel FROM senders WHERE id=?',(event['sender'],)).fetchone()
            assets=[dict(r) for r in c.execute('SELECT odoo_id,reference FROM assets WHERE company=?',(event['company'],))]
        matches=[a for a in assets if len(a['reference'])>=3 and re.search(r'(?<!\w)'+re.escape(a['reference'])+r'(?!\w)',text,re.I)]
        reference=matches[0]['reference'] if len(matches)==1 else binding.get('reference','')
        continuation=bool(binding.get('lead_id')) and reference==binding.get('reference','')
        relevant=not p.get('portal') and _known_intent(text)=='property' and not continuation
        with store.db() as c:
            if not c.execute('INSERT OR IGNORE INTO crm_pending VALUES(?,?,?,?,?)',(key,event['company'],json.dumps({'event':event['id'],'thread':event['thread']}),'creating' if relevant else 'not_commercial_or_continuation',now().isoformat())).rowcount:continue
        if not relevant:continue
        record={'conversation_id':event['thread'],'origin':account['channel'],'name':binding.get('name') or p.get('customer_name',''),'phone':event['destination'] if account['channel']=='whatsapp' else binding.get('phone',''),'email':event['destination'] if account['channel']=='email' else binding.get('email',''),'reference':reference,'text':text}
        try:
            result=crm_register(store,hashlib.sha256(key.encode()).hexdigest(),event['company'],record)
            next_binding={**binding,**result,'reference':reference,'name':record['name'],'email':record['email'],'phone':record['phone']}
            if len(matches)==1 and matches[0]['odoo_id']:next_binding['property_id']=matches[0]['odoo_id']
            elif reference!=binding.get('reference',''):next_binding.pop('property_id',None)
            with store.db() as c:
                current=c.execute('SELECT data FROM thread_context WHERE thread=?',(event['thread'],)).fetchone()
                if (current['data'] if current else None)!=(prior['data'] if prior else None):raise ValueError('El contexto cambió durante el registro; revisar vínculo')
                c.execute('INSERT OR REPLACE INTO thread_context VALUES(?,?)',(event['thread'],json.dumps(next_binding)))
                c.execute("UPDATE crm_pending SET state='done' WHERE id=?",(key,))
                store.audit(c,'query_crm_confirmed',{'thread':event['thread'],'lead_id':result['lead_id'],'company':event['company']})
        except Exception:
            with store.db() as c:
                c.execute("UPDATE crm_pending SET state='uncertain' WHERE id=?",(key,))
                c.execute("UPDATE events SET state='review' WHERE id=?",(event['id'],))
            runtime.issue('query-crm:'+event['id'],'commercial','Consulta pendiente de conciliar en Odoo; no se repetirá una creación sin verificar el resultado.')
