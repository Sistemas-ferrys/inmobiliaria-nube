"""Bounded extension jobs, isolated from the original chatbot queue."""
import json,os,time,hashlib
from .core import now
from .diffusion import Diffusion
from .mail_followup import run as mail_run
from .connections import config,odoo,gateway

def run(runtime):
    s=runtime.s;cfg=config();diffusion=Diffusion(s)
    tasks=[('daily',lambda:diffusion.run(cfg.get('companies',[]))),('mail-rules',lambda:mail_run(runtime)),('communities',diffusion.poll)]
    for name,fn in tasks:
        try:fn()
        except Exception as e:runtime.issue('extension:'+name,'technical','Revisar '+name+': '+type(e).__name__)
    # Incremental property import is read-only in Odoo; at most 100 records per hour.
    if runtime.eligible('asset-import'):
        from .documents import import_assets
        for company in cfg.get('companies',[]):
            try:import_assets(s,company)
            except Exception as e:runtime.issue('asset-import:'+str(company),'technical','Importación de activos pendiente: '+type(e).__name__)
        with s.db() as c:c.execute("INSERT OR REPLACE INTO attempts VALUES('asset-import',0,?)",(time.time()+3600,))
    from .intake import Intake
    from .permissions import Permissions
    for name,fn in [('intake',lambda:Intake(runtime).run()),('permissions',lambda:Permissions(s).sync())]:
        try:fn()
        except Exception as e:runtime.issue('extension:'+name,'technical',type(e).__name__)
    if runtime.eligible('meta-templates'):
        from .meta_templates import refresh
        for account in cfg.get('senders',[]):
            if account.get('channel')=='whatsapp' and account.get('enabled') and account.get('waba_id'):
                try:refresh(s,account)
                except Exception as e:runtime.issue('meta-templates:'+account['id'],'technical','Verificación de plantillas pendiente: '+type(e).__name__)
        with s.db() as c:c.execute("INSERT OR REPLACE INTO attempts VALUES('meta-templates',0,?)",(time.time()+3600,))
    # Mirror only configured and discovered CRM status fields. Never create fields here.
    with s.db() as c:
        rows=[dict(r) for r in c.execute("SELECT t.*,o.source,o.person,o.destination,o.sender FROM campaign_tracking t JOIN outbound o ON o.id=t.job LIMIT 50")]
    for row in rows:
        digest=hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest();key='tracking-crm:'+row['job']
        with s.db() as c:prior=c.execute('SELECT value FROM cursors WHERE key=?',(key,)).fetchone()
        if prior and prior['value']==digest:continue
        try:
            person=json.loads(row['person']);meta=odoo('crm.lead','fields_get',row['company'],attributes=['type'])
            if 'x_campaign_name' not in meta or 'x_campaign_status' not in meta:continue
            domain=[['company_id','=',row['company']],['x_campaign_name','=',row['source']]]
            if person.get('contact_id'):domain.append(['partner_id','=',int(person['contact_id'])])
            else:continue
            leads=odoo('crm.lead','search_read',row['company'],domain=domain,fields=['id'],limit=2)
            if len(leads)!=1:continue
            values={'x_campaign_status':row['status']};stage=cfg.get('crm_stage_map',{}).get(str(row['company']),{}).get(row['status'])
            if stage:values['stage_id']=int(stage)
            odoo('crm.lead','write',row['company'],ids=[leads[0]['id']],vals=values)
            with s.db() as c:c.execute('INSERT OR REPLACE INTO cursors VALUES(?,?)',(key,digest))
        except Exception as e:runtime.issue(key,'technical','Registro CRM de seguimiento pendiente: '+type(e).__name__)

def recover(store):
    with store.db() as c:
        c.execute("UPDATE publications SET state='uncertain' WHERE state='sending'")
        c.execute("UPDATE email_replies SET state='uncertain' WHERE state='creating'")
        c.execute("UPDATE crm_pending SET state='uncertain' WHERE state='creating'")
        c.execute("UPDATE portal_inquiries SET state='review' WHERE state='registering'")
        c.execute("UPDATE incidents SET state='uncertain' WHERE state='creating'")

