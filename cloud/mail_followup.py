"""Campaign replies + no-response timer. Opens are observations, not replies."""
import hashlib,json,os
from datetime import datetime,timedelta
from .core import now,MADRID
from .asana_followup import Asana
from .vault import get

def receive(runtime,sender,address,message,body,received):
    s=runtime.s;mid=str(message.get('Message-ID') or hashlib.sha256(body.encode()).hexdigest())
    with s.db() as c:
        rows=[dict(r) for r in c.execute("SELECT * FROM outbound WHERE kind='campaign' AND sender=? AND destination=? AND state IN ('smtp_accepted','sent','delivered','read') ORDER BY created DESC LIMIT 20",(sender,address))]
    refs=str(message.get('In-Reply-To',''))+' '+str(message.get('References',''))
    candidates=[r for r in rows if r.get('provider_id') and r['provider_id'] in refs]
    # Exact references preferred; no ambiguous attribution across campaigns.
    if not candidates and len(rows)==1:candidates=rows
    if not candidates:return None
    row=candidates[0];key=sender+':'+mid
    with s.db() as c:
        c.execute('INSERT OR IGNORE INTO email_replies(id,company,campaign,sender,destination,body,received) VALUES(?,?,?,?,?,?,?)',(key,row['company'],row['source'],sender,address,body[:16000],received))
        c.execute('INSERT OR REPLACE INTO campaign_tracking VALUES(?,?,?,?,?)',(row['id'],row['company'],'Respondido',now().isoformat(),key))
    return row

def run(runtime):
    s=runtime.s;cutoff=(now()-timedelta(days=15)).isoformat()
    with s.db() as c:
        rows=[dict(r) for r in c.execute("SELECT o.* FROM outbound o JOIN delivery_times dt ON dt.job=o.id LEFT JOIN campaign_tracking t ON t.job=o.id WHERE o.kind='campaign' AND dt.sent_at<? AND o.state IN ('accepted','smtp_accepted','sent','delivered','read') AND (t.job IS NULL OR t.status NOT IN ('Respondido','No responde')) LIMIT 100",(cutoff,))]
    for row in rows:
        with s.db() as c:c.execute('INSERT OR REPLACE INTO campaign_tracking VALUES(?,?,?,?,?)',(row['id'],row['company'],'No responde',now().isoformat(),'Sin respuesta durante 15 días; no se reenvía en esta campaña'))
    if not runtime.enabled():return
    with s.db() as c:replies=[dict(r) for r in c.execute("SELECT * FROM email_replies WHERE state='pending' ORDER BY received LIMIT 10")]
    for r in replies:
        assignee=get('ASANA_ELENA_ID');project=get('ASANA_CAMPAIGN_PROJECT_ID')
        if not assignee or not project:continue
        try:
            api=Asana(get('ASANA_TOKEN'));user=api.call('/users/'+assignee)
            if user.get('email','').lower()!='comercial@ferrys.info':raise ValueError('El ID Asana no corresponde a Elena')
            with s.db() as c:
                if not c.execute("UPDATE email_replies SET state='creating' WHERE id=? AND state='pending'",(r['id'],)).rowcount:continue
                campaign=c.execute('SELECT name FROM campaigns WHERE id=?',(r['campaign'],)).fetchone()
            due=(datetime.fromisoformat(r['received']).astimezone(MADRID).date()+timedelta(days=3)).isoformat()
            task=api.call('/tasks',{'name':(campaign['name'] if campaign else r['campaign'])+' – '+r['destination'],'projects':[project],'assignee':assignee,'due_on':due,'notes':'Respuesta recibida de '+r['destination']+'\nFecha: '+r['received']+'\n\n'+r['body']})
            with s.db() as c:c.execute("UPDATE email_replies SET state='done',remote_id=? WHERE id=?",(task['gid'],r['id']))
        except Exception as e:
            with s.db() as c:c.execute("UPDATE email_replies SET state='uncertain' WHERE id=? AND state='creating'",(r['id'],))
            runtime.issue('reply-task:'+r['id'],'technical','Tarea por respuesta no confirmada; revisar Asana antes de repetir. '+type(e).__name__)
