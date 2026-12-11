"""Discovery-first standard Odoo CRM operations; strict company domains."""
import json,hashlib,html
from .connections import odoo,http,secret,config
from .core import now

def discover(company):
    result={}
    for model in ('res.partner','crm.lead','account.analytic.account','res.users','crm.stage'):
        result[model]=odoo(model,'fields_get',int(company),attributes=['type','selection','relation','string'])
    return result

def companies():
    ctx=http(secret('ODOO_URL').rstrip('/')+'/json/2/res.users/context_get',{}, {'Authorization':'bearer '+secret('ODOO_API_KEY'),'X-Odoo-Database':secret('ODOO_DB')})
    ids=ctx.get('allowed_company_ids',[])
    if not ids:raise ValueError('Odoo no devolvió compañías autorizadas; revisar usuario técnico')
    return http(secret('ODOO_URL').rstrip('/')+'/json/2/res.company/search_read',{'domain':[['id','in',ids]],'fields':['id','name'],'context':{'allowed_company_ids':ids}}, {'Authorization':'bearer '+secret('ODOO_API_KEY'),'X-Odoo-Database':secret('ODOO_DB')})

def leads(company):
    fields=odoo('crm.lead','fields_get',company,attributes=['type'])
    selected=[x for x in ('id','name','partner_id','stage_id','user_id','email_from','phone','description','write_date','company_id') if x in fields]
    return odoo('crm.lead','search_read',company,domain=[['company_id','=',company]],fields=selected,limit=100,order='write_date desc,id desc')

def update_lead(company,identifier,stage=None,user=None):
    existing=odoo('crm.lead','search_read',company,domain=[['id','=',int(identifier)],['company_id','=',company]],fields=['id'],limit=1)
    if not existing:raise ValueError('Lead fuera de la compañía autorizada')
    changes={}
    if stage is not None:
        meta=odoo('crm.stage','fields_get',company,attributes=['type'])
        domain=[['id','=',int(stage)]]
        if 'company_id' in meta:domain+=['|',['company_id','=',False],['company_id','=',company]]
        if not odoo('crm.stage','search_read',company,domain=domain,fields=['id'],limit=1):raise ValueError('Etapa no autorizada para esta compañía')
        changes['stage_id']=int(stage)
    if user is not None:
        if user:
            users=odoo('res.users','search_read',company,domain=[['id','=',int(user)],['company_ids','in',[company]]],fields=['id'],limit=1)
            if not users:raise ValueError('Comercial no pertenece a la compañía')
        changes['user_id']=int(user) if user else False
    if not changes:raise ValueError('Falta cambio')
    return odoo('crm.lead','write',company,ids=[int(identifier)],vals=changes)

def community_lead(store,message_id):
    with store.db() as c:
        m=c.execute('SELECT * FROM community_messages WHERE id=?',(message_id,)).fetchone()
        if not m:raise ValueError('Mensaje no encontrado')
        if m['lead_id']:return {'lead_id':m['lead_id'],'existing':True}
        ch=c.execute('SELECT kind,name FROM channels WHERE id=?',(m['channel'],)).fetchone()
    company=m['company'];meta=discover(company)
    if 'ref' not in meta['res.partner'] or 'company_id' not in meta['res.partner']:raise ValueError('Falta campo estándar ref/company_id para deduplicar contacto; revisar configuración')
    marker='bot-community:'+hashlib.sha256(f"{company}:{ch['kind']}:{m['author']}".encode()).hexdigest()
    key='community:'+message_id
    with store.db() as c:
        prior=c.execute('SELECT state FROM crm_pending WHERE id=?',(key,)).fetchone()
        if prior and prior['state'] in ('creating','uncertain'):raise ValueError('Creación CRM incierta; revisar Odoo antes de repetir')
        c.execute("INSERT INTO crm_pending VALUES(?,?,?,'creating',?) ON CONFLICT(id) DO UPDATE SET state='creating'",(key,company,json.dumps({'message':message_id}),now().isoformat()))
    try:
        partner=odoo('res.partner','search_read',company,domain=[['company_id','=',company],['ref','=',marker]],fields=['id'],limit=2)
        if len(partner)>1:raise ValueError('Identidad duplicada en Odoo; revisar')
        if not partner:
            values={'name':ch['kind']+' · '+m['author'],'ref':marker,'company_id':company,'comment':html.escape('Procedencia: '+ch['name']+'\n'+m['text'])}
            values={k:v for k,v in values.items() if k in meta['res.partner']}
            result=odoo('res.partner','create',company,vals_list=[values]);pid=result[0] if isinstance(result,list) else result
        else:pid=partner[0]['id']
        leadmarker='[community:'+message_id+']'
        found=odoo('crm.lead','search_read',company,domain=[['company_id','=',company],['description','ilike',leadmarker]],fields=['id'],limit=2)
        if len(found)>1:raise ValueError('Oportunidad duplicada; revisar')
        if found:leadid=found[0]['id']
        else:
            values={'name':'Consulta · '+ch['name']+' · '+m['author'],'partner_id':pid,'company_id':company,'user_id':False,'description':html.escape(leadmarker+'\n'+m['text'])}
            values={k:v for k,v in values.items() if k in meta['crm.lead']}
            result=odoo('crm.lead','create',company,vals_list=[values]);leadid=result[0] if isinstance(result,list) else result
        with store.db() as c:
            c.execute("UPDATE crm_pending SET state='done' WHERE id=?",(key,));c.execute("UPDATE community_messages SET lead_id=?,state='lead_created' WHERE id=?",(str(leadid),message_id))
        return {'lead_id':leadid,'contact_id':pid}
    except Exception:
        with store.db() as c:c.execute("UPDATE crm_pending SET state='uncertain' WHERE id=?",(key,))
        raise
