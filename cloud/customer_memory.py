"""Verified contact identities only. No linking by name, no external memory service."""
import json,hashlib
from datetime import timedelta
from .core import now

def install(store):
    with store.db() as c:c.executescript(SCHEMA)
SCHEMA='''CREATE TABLE IF NOT EXISTS ai_attempts(id TEXT PRIMARY KEY,request_id TEXT NOT NULL,company INTEGER NOT NULL,provider TEXT NOT NULL,model TEXT NOT NULL,created TEXT NOT NULL,state TEXT NOT NULL,usage TEXT NOT NULL,error TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ai_costs(id TEXT PRIMARY KEY,company INTEGER NOT NULL,created TEXT NOT NULL,estimated_microusd INTEGER NOT NULL,actual_microusd INTEGER,source TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS contact_links(company INTEGER NOT NULL,channel TEXT NOT NULL,destination TEXT NOT NULL,contact_id INTEGER NOT NULL,evidence TEXT NOT NULL,verified TEXT NOT NULL,PRIMARY KEY(company,channel,destination));
CREATE TABLE IF NOT EXISTS conversation_summaries(company INTEGER NOT NULL,contact_id INTEGER NOT NULL,content TEXT NOT NULL,updated TEXT NOT NULL,PRIMARY KEY(company,contact_id));
CREATE TABLE IF NOT EXISTS memory_pending(id TEXT PRIMARY KEY,company INTEGER NOT NULL,contact_id INTEGER NOT NULL,event TEXT NOT NULL,content TEXT NOT NULL,state TEXT NOT NULL,error TEXT NOT NULL,created TEXT NOT NULL);'''

def verified_link(store,company,channel,destination,contact_id,evidence):
    if type(company) is not int or type(contact_id) is not int or company<=0 or contact_id<=0 or channel not in ('whatsapp','email','telegram') or not isinstance(destination,str) or not 1<=len(destination)<=254 or evidence!='odoo_exact_identity':raise ValueError('Identidad no verificada')
    with store.db() as c:
        c.execute('BEGIN IMMEDIATE')
        old=c.execute('SELECT contact_id FROM contact_links WHERE company=? AND channel=? AND destination=?',(company,channel,destination)).fetchone()
        if old and old['contact_id']!=contact_id:raise ValueError('Identidad cambiada: requiere revisión humana')
        c.execute('INSERT OR IGNORE INTO contact_links VALUES(?,?,?,?,?,?)',(company,channel,destination,contact_id,evidence,now().isoformat()))

def context(store,company,channel,destination,limit=16):
    with store.db() as c:
        link=c.execute('SELECT contact_id FROM contact_links WHERE company=? AND channel=? AND destination=?',(company,channel,destination)).fetchone()
        if not link:return {'messages':[],'summary':None}
        aliases=c.execute('SELECT channel,destination FROM contact_links WHERE company=? AND contact_id=?',(company,link['contact_id'])).fetchall();messages=[]
        for alias in aliases:
            rows=c.execute("SELECT e.id,e.payload,e.created FROM events e JOIN threads t ON t.id=e.thread JOIN senders s ON s.id=t.sender WHERE t.company=? AND t.destination=? AND s.channel=? AND e.kind='text' AND e.created>=? ORDER BY e.created DESC,e.id DESC LIMIT ?",(company,alias['destination'],alias['channel'],(now()-timedelta(days=90)).isoformat(),limit)).fetchall()
            for row in rows:
                p=json.loads(row['payload']);body=p.get('text',{});body=body.get('body','') if isinstance(body,dict) else str(body)
                messages.append({'id':row['id'],'role':'customer','text':body[:1000],'date':row['created'],'channel':alias['channel']})
        messages.sort(key=lambda m:(m['date'],m['id']));summary=c.execute('SELECT content FROM conversation_summaries WHERE company=? AND contact_id=?',(company,link['contact_id'])).fetchone()
        return {'contact_id':link['contact_id'],'messages':messages[-limit:],'summary':json.loads(summary['content']) if summary else None}

def remember(store,company,contact_id,event,preferences):
    # The caller passes only preferences checked against literal customer evidence.
    from .response_guard import preference_note
    if not preferences:return
    text=preference_note(preferences);key=hashlib.sha256((str(company)+'|'+str(contact_id)+'|'+event+'|'+text).encode()).hexdigest()
    with store.db() as c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('INSERT OR IGNORE INTO memory_pending VALUES(?,?,?,?,?,?,?,?)',(key,company,contact_id,event,json.dumps({'preferences':preferences,'note':text},ensure_ascii=False),'pending','',now().isoformat()))
        previous=c.execute('SELECT content FROM conversation_summaries WHERE company=? AND contact_id=?',(company,contact_id)).fetchone();value=json.loads(previous['content']) if previous else {}
        # Compact factual state, not an LLM-authored narrative presented as fact.
        rejected=list(dict.fromkeys(value.get('rechazados',[])+preferences.get('rechazados',[])))
        value.update(preferences)
        if rejected:value['rechazados']=rejected
        c.execute('INSERT INTO conversation_summaries VALUES(?,?,?,?) ON CONFLICT(company,contact_id) DO UPDATE SET content=excluded.content,updated=excluded.updated',(company,contact_id,json.dumps(value,ensure_ascii=False),now().isoformat()))


def confirmed(store,company,contact_id,event):
    """Only after the privileged Odoo reserve confirms the transaction."""
    with store.db() as c:c.execute("UPDATE memory_pending SET state='confirmed',error='' WHERE company=? AND contact_id=? AND event=?",(company,contact_id,event))


def safe_preferences(value):
    """Minimal customer-declared commercial facts. Never raw internal HTML/Chatter."""
    from .response_guard import safe_label,INJECTION
    import math
    if not isinstance(value,dict):return {}
    result={}
    if value.get('operacion') in ('venta','alquiler'):result['operacion']=value['operacion']
    for key in ('precio_max','dormitorios_min'):
        n=value.get(key)
        if type(n) in (int,float) and math.isfinite(n) and 0<=n<=1000000000:result[key]=n
    for key in ('zonas','tipos'):
        values=value.get(key)
        if isinstance(values,list):
            safe=[s for v in values[:10] if isinstance(v,str) and not INJECTION.search(v) and (s:=safe_label(v))]
            if safe:result[key]=safe
    return result
