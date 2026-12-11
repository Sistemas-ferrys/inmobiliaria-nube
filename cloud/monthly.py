"""Monthly drafts only: durable pagination/retries, no automatic approval."""
import json,hashlib,os,html
from datetime import datetime
from .core import now,MADRID
from .connections import gateway,odoo,config

def prepare(runtime):
 s=runtime.s;today=now().astimezone(MADRID)
 if today.day<25:return
 year=today.year+(today.month==12);month=today.month%12+1;period=f'{year}-{month:02}'
 cfg=config()
 for company in cfg['companies']:
  marker=f'monthly:{period}:{company}'
  with s.db() as c:r=c.execute('SELECT value FROM cursors WHERE key=?',(marker,)).fetchone()
  state=json.loads(r[0]) if r else {'after':0,'done':False,'retry':{}}
  state.setdefault('retry',{})
  if state['done']:continue
  from .permissions import Permissions
  permissions=Permissions(s)
  with s.db() as c:
   fresh=[dict(r) for r in c.execute("SELECT * FROM commercial_consents WHERE company=? AND state='accepted' AND sync_state='done' AND contact_id>? ORDER BY contact_id,destination LIMIT 50",(company,state['after']))]
   retry=[]
   for identifier in list(state['retry'])[:10]:
    rows=c.execute("SELECT * FROM commercial_consents WHERE company=? AND contact_id=? AND state='accepted' AND sync_state='done' ORDER BY destination",(company,int(identifier))).fetchall()
    if rows:retry.append(dict(rows[0]))
    else:state['retry'].pop(identifier,None)
  processed=set()
  for contact in retry+fresh:
   contact_id=contact['contact_id'];identifier=str(contact_id)
   if contact_id in processed:continue
   processed.add(contact_id)
   state['after']=max(state['after'],contact_id)
   key=marker+':'+identifier;cid=hashlib.sha256(key.encode()).hexdigest()
   if not runtime.eligible(key):
    state['retry'].setdefault(identifier,{'offset':0});continue
   with s.db() as c:exists=c.execute('SELECT 1 FROM campaigns WHERE id=?',(cid,)).fetchone()
   if exists:state['retry'].pop(identifier,None);continue
   if not permissions.marketing_allowed(company,contact['destination'],contact_id):
    state['retry'].pop(identifier,None);continue
   try:
    offset=int(state['retry'].get(identifier,{}).get('offset',0));properties=[];has_more=False
    # Bounded Odoo work per contact/cycle. Persist offset if more pages remain.
    for _ in range(3):
     match=gateway('monthly_candidates',company_id=company,contact_id=contact_id,offset=offset)
     properties.extend(match.get('records',[]));has_more=bool(match.get('has_more'))
     next_offset=match.get('next_offset',offset)
     if properties or not has_more:break
     if type(next_offset) is not int or next_offset<=offset:raise ValueError('Cursor de candidatos no progresa')
     offset=next_offset
    if not properties and has_more:
     state['retry'][identifier]={'offset':offset};continue
    if not properties:state['retry'].pop(identifier,None);continue
    channel={'correo':'email','whatsapp':'whatsapp'}.get(match.get('canal'),contact['channel'])
    with s.db() as c:destinations=[dict(x) for x in c.execute("SELECT * FROM commercial_consents WHERE company=? AND contact_id=? AND channel=? AND state='accepted' AND sync_state='done' ORDER BY destination",(company,contact_id,channel))]
    allowed=[x for x in destinations if permissions.marketing_allowed(company,x['destination'],contact_id)]
    if len(allowed)!=1:raise ValueError('Canal preferido sin autorización inequívoca')
    destination=allowed[0]['destination']
    candidates=[x for x in cfg['senders'] if x['channel']==channel and x['company']==company and x.get('enabled')]
    if not candidates:raise ValueError('Falta remitente autorizado del canal preferido')
    sender=candidates[0];references=[str(p['values'].get('referencia',p['id'])) for p in properties[:3]]
    text='He encontrado estas propiedades que podrían encajar con tus preferencias: '+', '.join(references)+'. ¿Quieres más información? Para dejar de recibir ofertas, responde BAJA.'
    due=datetime(year,month,1,10,tzinfo=MADRID)
    content={'text':text,'references':references,'reference':references[0],'consent_confirmed':True,'contacts':{destination:{'contact_id':contact_id}}}
    if channel=='whatsapp':content['text']='Selecciona una plantilla de marketing aprobada y revisa las propuestas '+', '.join(references)+'. BAJA para dejar de recibir ofertas.'
    s.campaign({'id':cid,'name':f'Mensual {period} · contacto '+identifier,'company':company,'sender':sender['id'],'due':due.isoformat(),'destinations':[destination],'content':content})
    state['retry'].pop(identifier,None)
   except Exception:
    state['retry'].setdefault(identifier,{'offset':0})
    runtime.backoff(key)
    runtime.issue(key,'commercial','Propuesta mensual en revisión; se conserva para recuperación del contacto '+identifier)
  state['done']=len(fresh)<50 and not state['retry']
  with s.db() as c:c.execute('INSERT OR REPLACE INTO cursors VALUES(?,?)',(marker,json.dumps(state)))
  if not state['done']:continue
  runtime.issue(marker,'monthly','Propuestas mensuales preparadas como borradores. Revisar y confirmar: '+cfg['public_url']+'/')
  info=os.getenv('ODOO_INFO_USER_ID','')
  if info.isdigit():
   key=marker+':notify'
   with s.db() as c:claimed=c.execute("INSERT OR IGNORE INTO task_links VALUES(?,'creating',NULL)",(key,)).rowcount
   if claimed:
    try:
     users=odoo('res.users','search_read',company,domain=[['id','=',int(info)],['company_ids','in',[company]]],fields=['partner_id'],limit=1)
     models=odoo('ir.model','search_read',company,domain=[['model','=','res.partner']],fields=['id'],limit=1)
     types=odoo('mail.activity.type','search_read',company,domain=[],fields=['id'],limit=1)
     if len(users)!=1 or len(models)!=1 or len(types)!=1:raise ValueError('Destino de aviso Odoo no verificado')
     result=odoo('mail.activity','create',company,vals_list=[{'res_model_id':models[0]['id'],'res_id':users[0]['partner_id'][0],'activity_type_id':types[0]['id'],'user_id':int(info),'summary':'Revisar campaña mensual '+period,'note':'<p>Abre el panel para revisar y aprobar la propuesta mensual.</p><p>'+html.escape(cfg['public_url'])+'</p>','date_deadline':today.date().isoformat()}])
     with s.db() as c:c.execute("UPDATE task_links SET state='done',remote_id=? WHERE key=?",(str(result),key))
    except Exception:
     with s.db() as c:c.execute("UPDATE task_links SET state='uncertain' WHERE key=?",(key,))
     runtime.issue(key,'technical','Aviso mensual Odoo no confirmado; revisar antes de repetir')
