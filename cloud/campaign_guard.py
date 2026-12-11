"""Exact approval snapshots and frequency gates, independent of model output."""
import hashlib,json
from datetime import timedelta
from .core import now

def fingerprint(store,campaign):
    with store.db() as c:
        row=c.execute('SELECT * FROM campaigns WHERE id=?',(campaign,)).fetchone()
        if not row:raise ValueError('Campaña no encontrada')
        recipients=[r['destination'] for r in c.execute('SELECT destination FROM jobs WHERE campaign=? ORDER BY destination',(campaign,))]
        material=c.execute('SELECT data,published FROM materials WHERE campaign=?',(campaign,)).fetchone()
    content=json.loads(row['content']);asset=None
    if content.get('asset_id'):
        with store.db() as c:asset=c.execute('SELECT id,company,version,state FROM assets WHERE id=?',(content['asset_id'],)).fetchone()
        if not asset or asset['company']!=row['company'] or asset['state']!='approved' or asset['version']!=content.get('asset_version'):raise ValueError('El activo ha cambiado o no está validado: actualiza los materiales antes de aprobar')
    return hashlib.sha256(json.dumps([dict(asset) if asset else None,row['sender'],row['company'],row['content'],row['due'],recipients,dict(material) if material else None],sort_keys=True).encode()).hexdigest()

def approve(store,campaign,actor):
    digest=fingerprint(store,campaign)
    store.approve(campaign)
    with store.db() as c:
        c.execute('INSERT OR REPLACE INTO approval_snapshots VALUES(?,?,?,?)',(campaign,digest,actor,now().isoformat()))
        row=c.execute('SELECT * FROM campaigns WHERE id=?',(campaign,)).fetchone();destinations=[dict(r) for r in c.execute('SELECT channel,destination FROM jobs WHERE campaign=?',(campaign,))]
        c.execute('INSERT INTO approval_history VALUES(?,?,?,?,?,?,?)',(campaign+':'+now().isoformat(),row['company'],'campaign',campaign,actor,now().isoformat(),json.dumps({'campaign':dict(row),'recipients':destinations,'hash':digest},ensure_ascii=False)))
        store.audit(c,'campaign_approval_snapshot',{'campaign':campaign,'hash':digest,'actor':actor})

def allowed(runtime,row,sender):
    s=runtime.s;campaign=row['source']
    with s.db() as c:
        approval=c.execute('SELECT digest FROM approval_snapshots WHERE campaign=?',(campaign,)).fetchone()
        excluded=c.execute('SELECT 1 FROM exclusions WHERE company=? AND channel=? AND destination=?',(row['company'],sender['channel'],row['destination'])).fetchone()
    if excluded:return 'excluded'
    if not approval or approval['digest']!=fingerprint(s,campaign):return 'approval_required'
    cfg=s.setting('send_limits',{'hourly':60,'daily':300,'contact_hours':24});cutoff=(now()-timedelta(hours=max(1,int(cfg.get('contact_hours',24))))).isoformat()
    with s.db() as c:
        prior=c.execute("SELECT 1 FROM outbound o JOIN senders snd ON snd.id=o.sender WHERE o.company=? AND o.destination=? AND snd.channel=? AND o.kind='campaign' AND o.id<>? AND o.created>=? AND o.state IN ('accepted','smtp_accepted','sent','delivered','read','sending','uncertain') LIMIT 1",(row['company'],row['destination'],sender['channel'],row['id'],cutoff)).fetchone()
        counts=[]
        for hours in (1,24):counts.append(c.execute("SELECT COUNT(*) FROM outbound WHERE sender=? AND created>=? AND state IN ('accepted','smtp_accepted','sent','delivered','read','sending','uncertain')",(row['sender'],(now()-timedelta(hours=hours)).isoformat())).fetchone()[0])
    if prior or counts[0]>=int(cfg.get('hourly',60)) or counts[1]>=int(cfg.get('daily',300)):return 'frequency_hold'
    return None


def invalidate_prepared(c,campaign):
    # Never reset a send accepted by a provider or marked uncertain.
    c.execute("UPDATE jobs SET state='pending' WHERE campaign=? AND id IN (SELECT id FROM outbound WHERE source=? AND kind='campaign' AND state IN ('ready','blocked_not_sent','rejected'))",(campaign,campaign))
    c.execute("DELETE FROM outbound WHERE source=? AND kind='campaign' AND state IN ('ready','blocked_not_sent','rejected')",(campaign,))


def invalidate_asset(c,identifier):
    rows=c.execute("SELECT id,content FROM campaigns WHERE state IN ('draft','approved','running','paused','budget_hold')").fetchall()
    for row in rows:
        if json.loads(row['content']).get('asset_id')==identifier:
            c.execute("UPDATE campaigns SET state='draft',approved_at=NULL WHERE id=?",(row['id'],))
            c.execute("UPDATE materials SET published=0 WHERE campaign=?",(row['id'],))
            invalidate_prepared(c,row['id'])
