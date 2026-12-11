"""Register service enquiries before outreach; fail closed on absent channel permission."""
import hashlib,html,json,re,time
from .core import now,phone
from .connections import config,odoo
from .permissions import Permissions

def marker(identifier):return '[inquiry:'+identifier+']'
def created_id(result):
    value=result[0] if isinstance(result,list) and len(result)==1 else result
    if type(value) is not int or value<=0:raise RuntimeError('Odoo no confirmó un identificador válido; revisar antes de repetir')
    return value
def crm_register(store,identifier,company,data):
    partner_meta=odoo('res.partner','fields_get',company,attributes=['type'])
    lead_meta=odoo('crm.lead','fields_get',company,attributes=['type'])
    number=phone(data['phone']) if data.get('phone') else '';mail=data.get('email','').strip().lower();name=data.get('name','').strip()
    pid=None
    if number or mail:
        terms=[]
        if number:
            for field in ('phone','mobile'):
                if field in partner_meta:terms.append([field,'ilike','%'.join(number[-7:])])
        if mail:terms.append(['email','=ilike',mail])
        domain=['|',['company_id','=',False],['company_id','=',company]]+(['|']*(len(terms)-1))+terms
        selected=[k for k in ('id','name','phone','mobile','email','ref','company_id') if k in partner_meta]
        candidates=odoo('res.partner','search_read',company,domain=domain,fields=selected,limit=101)
        if len(candidates)>100:raise ValueError('Demasiados candidatos de contacto: revisar sin crear duplicados')
        exact=[]
        for p in candidates:
            samephone=False
            for field in ('phone','mobile'):
                try:samephone=samephone or bool(number) and phone(p.get(field))==number
                except ValueError:pass
            if samephone or (mail and (p.get('email') or '').strip().lower()==mail):exact.append(p)
        if len(exact)>1:raise ValueError('Contacto duplicado o teléfono/email de personas distintas; revisar')
        if exact:
            partner=exact[0];pid=partner['id']
            if not isinstance(partner.get('company_id'),list) or partner['company_id'][0]!=company:raise ValueError('Contacto compartido: asignar compañía y revisar antes de modificar')
            if number and (partner.get('phone') or partner.get('mobile')):
                same=False
                for field in ('phone','mobile'):
                    try:same=same or phone(partner.get(field))==number
                    except ValueError:pass
                if not same:raise ValueError('El contacto tiene otro teléfono; revisar identidad')
            if mail and partner.get('email') and partner['email'].strip().lower()!=mail:raise ValueError('El contacto tiene otro correo; revisar identidad')
            updates={}
            if number and not (partner.get('phone') or partner.get('mobile')):updates['phone']=number
            if mail and not partner.get('email'):updates['email']=mail
            if updates:odoo('res.partner','write',company,ids=[pid],vals=updates)
        else:
            ref='service:'+hashlib.sha256((str(company)+'|'+(number or mail)).encode()).hexdigest()
            if 'ref' in partner_meta:
                previous=odoo('res.partner','search_read',company,domain=[['company_id','=',company],['ref','=',ref]],fields=['id'],limit=2)
                if len(previous)>1:raise ValueError('Identidad de servicio ambigua')
                if previous:pid=previous[0]['id']
            if not pid:
                values={'name':name or mail or number,'phone':number or False,'email':mail or False,'company_id':company,'ref':ref}
                result=odoo('res.partner','create',company,vals_list=[{k:v for k,v in values.items() if k in partner_meta}]);pid=created_id(result)
    elif data.get('external_identity'):
        identity=data['external_identity']
        if not re.fullmatch(r'telegram:[0-9]{1,32}:[1-9][0-9]{0,18}',identity):raise ValueError('Identidad externa no verificada')
        if 'ref' not in partner_meta:raise ValueError('Odoo no expone el campo de identidad estable')
        ref='v3:'+hashlib.sha256((str(company)+'|'+identity).encode()).hexdigest()
        partners=odoo('res.partner','search_read',company,domain=[['company_id','=',company],['ref','=',ref]],fields=['id','company_id'],limit=2)
        if len(partners)>1:raise ValueError('Identidad externa duplicada; revisar sin crear')
        if partners:pid=partners[0]['id']
        else:pid=created_id(odoo('res.partner','create',company,vals_list=[{'name':name or 'Contacto Telegram','company_id':company,'ref':ref}]))
    token=marker(identifier);ref=data.get('reference','') or 'Sin referencia';title='Consulta '+data.get('origin','portal')+' · '+ref
    # Group only with an explicit server-owned conversation identity. A matching
    # customer and a generic title do not establish that two enquiries are one.
    conversation=data.get('conversation_id')
    group='[conversation:'+hashlib.sha256((str(company)+'|'+str(conversation)+'|'+ref).encode()).hexdigest()+']' if conversation else ''
    prior=odoo('crm.lead','search_read',company,domain=[['company_id','=',company],['description','ilike',token]],fields=['id','description'],limit=2)
    if not prior and pid and group:prior=odoo('crm.lead','search_read',company,domain=[['company_id','=',company],['partner_id','=',pid],['description','ilike',group]],fields=['id','description'],limit=2)
    if len(prior)>1:raise ValueError('Más de un lead para esta consulta; revisar')
    description=token+'\n'+group+'\nOrigen: '+data.get('origin','')+'\nInmueble: '+ref+'\nConsulta: '+data.get('text','')[:10000]
    values={'name':title,'company_id':company,'partner_id':pid or False,'user_id':False,'email_from':mail or False,'phone':number or False,'description':'<pre>'+html.escape(description)+'</pre>'}
    if prior:
        lead=prior[0]
        if token not in (lead.get('description') or ''):odoo('crm.lead','write',company,ids=[lead['id']],vals={'description':(lead.get('description') or '')+values['description']})
        lid=lead['id']
    else:
        result=odoo('crm.lead','create',company,vals_list=[{k:v for k,v in values.items() if k in lead_meta}]);lid=created_id(result)
    return {'contact_id':pid,'lead_id':lid}

class Intake:
 def __init__(self,runtime):self.r=runtime;self.s=runtime.s
 def enqueue(self,account,data):
  cfg=config();routes=self.s.setting('portal_routes',cfg.get('portal_routes',{}));route=routes.get(data['origin'],routes.get(data['portal'],{}))
  accounts={a['id']:a for a in cfg.get('senders',[])};routed=[accounts[x] for x in route.values() if isinstance(x,str) and x in accounts]
  companies={a['company'] for a in routed}
  company=account.get('company') or (next(iter(companies)) if len(companies)==1 else None)
  if not company or int(company) not in cfg['companies'] or any(a['company']!=int(company) for a in routed):raise ValueError('Configura compañía y rutas de portal sin mezclar empresas')
  key=hashlib.sha256((account['id']+'|'+data['id']).encode()).hexdigest();data={**data,'route':route,'inbox':account['id']}
  with self.s.db() as c:c.execute("INSERT OR IGNORE INTO portal_inquiries VALUES(?,?,?,'queued',NULL,NULL,?)",(key,int(company),json.dumps(data,ensure_ascii=False),now().isoformat()))
  return key
 def run(self):
  with self.s.db() as c:rows=[dict(r) for r in c.execute("SELECT p.* FROM portal_inquiries p LEFT JOIN attempts a ON a.key='intake:'||p.id WHERE p.state IN ('queued','registered') AND (a.key IS NULL OR (a.count<5 AND a.next_at<?)) ORDER BY p.created,p.id LIMIT 10",(time.time(),))]
  for row in rows:
   if not self.r.eligible('intake:'+row['id']):continue
   data=json.loads(row['data'])
   if row['state']=='registered':
    try:self.route(row,data,{'contact_id':row['contact_id'],'lead_id':row['lead_id']})
    except Exception as error:
     self.r.backoff('intake:'+row['id'])
     with self.s.db() as c:
      attempt=c.execute('SELECT count FROM attempts WHERE key=?',('intake:'+row['id'],)).fetchone()
      if attempt and attempt[0]>=5:c.execute("UPDATE portal_inquiries SET state='review' WHERE id=?",(row['id'],))
     self.r.issue('intake-route:'+row['id'],'commercial','Canal pendiente de revisión: '+type(error).__name__)
    continue
   with self.s.db() as c:
    if not c.execute("UPDATE portal_inquiries SET state='registering' WHERE id=? AND state='queued'",(row['id'],)).rowcount:continue
   try:
    result=crm_register(self.s,row['id'],row['company'],data)
    with self.s.db() as c:c.execute("UPDATE portal_inquiries SET state='registered',contact_id=?,lead_id=? WHERE id=?",(result['contact_id'],result['lead_id'],row['id']))
   except Exception as error:
    with self.s.db() as c:c.execute("UPDATE portal_inquiries SET state='review' WHERE id=?",(row['id'],))
    self.r.issue('intake:'+row['id'],'commercial','Consulta en revisión CRM: '+type(error).__name__+' · '+data.get('reference','')+' · '+data.get('phone','')+' '+data.get('email',''));continue
   try:self.route(row,data,result)
   except Exception as error:
    with self.s.db() as c:c.execute("UPDATE portal_inquiries SET state='review' WHERE id=?",(row['id'],))
    self.r.issue('intake-route:'+row['id'],'commercial','Lead registrado, canal pendiente: '+str(error)[:1000])
 def route(self,row,data,result):
  cfg=config();routes=data['route'];accounts={a['id']:a for a in cfg['senders']};company=row['company'];permissions=Permissions(self.s)
  wa=accounts.get(routes.get('whatsapp',''),{});email=accounts.get(routes.get('email',''),{})
  link=''
  if wa.get('display_phone_number'):
   public=phone(wa['display_phone_number']);link='https://wa.me/'+public.lstrip('+')
  allowed=bool(data.get('phone')) and permissions.channel_allowed(company,data['phone'],'service')
  if allowed and wa:
   sender=wa;destination=data['phone']
  elif data.get('email') and email:
   sender=email;destination=data['email']
  else:
   draft='Gracias por tu consulta. Puedes escribirme por WhatsApp aquí: '+link if link else 'Gracias por tu consulta. Indícame un correo o inicia una conversación en nuestro WhatsApp comercial.'
   data['manual_draft']=draft;data['wa_link']=link
   with self.s.db() as c:c.execute("UPDATE portal_inquiries SET state='awaiting_portal_reply',data=? WHERE id=?",(json.dumps(data,ensure_ascii=False),row['id']))
   with self.s.db() as c:asset=c.execute('SELECT data FROM assets WHERE company=? AND reference=?',(company,data.get('reference',''))).fetchone()
   operation=str(json.loads(asset['data']).get('operacion','')).lower() if asset else ''
   prefix='V' if operation=='venta' else 'A' if operation=='alquiler' else 'V/A'
   title=prefix+' - '+(data.get('name') or 'Contacto pendiente de identificar')+' - '+data['origin']+' - '+(data.get('phone') or data.get('email') or 'Sin canal directo')
   self.r.issue('portal-reply:'+row['id'],'commercial','Responder en el inbox de '+data['origin']+' · '+data.get('reference','')+' · Consulta: '+data.get('text','')[-2000:]+'\nBorrador: '+draft+'\nNo se ha enviado WhatsApp sin permiso.',title=title);return
  thread=self.s.thread(sender['id'],destination)
  binding={'reference':data.get('reference',''),'name':data.get('name',''),'email':data.get('email',''),'phone':data.get('phone',''),**result}
  with self.s.db() as c:
   prior=c.execute('SELECT control FROM threads WHERE id=?',(thread,)).fetchone()
   c.execute('INSERT OR REPLACE INTO thread_context VALUES(?,?)',(thread,json.dumps(binding)))
  if prior['control']=='manual':self.s.control(thread,'automatic')
  stamp=data.get('date_iso') or row['created']
  self.s.ingest(sender['id'],destination,'portal:'+row['id'],'text',{'text':{'body':data.get('text','')[-6000:]},'portal':data['origin'],'timestamp':str(__import__('datetime').datetime.fromisoformat(stamp).timestamp()),'message_id':data['id'],'service_authorized':allowed,'wa_link':link if sender['channel']=='email' else ''})
  with self.s.db() as c:c.execute("UPDATE portal_inquiries SET state='routed' WHERE id=?",(row['id'],))

def welcome(runtime,event,thread,sender,handover=False):
 """Property-less direct WhatsApp conversations: register and ask a useful question."""
 data=json.loads(event['payload']);text=data.get('text',{}).get('body','');reference=''
 with runtime.s.db() as c:assets=[dict(r) for r in c.execute('SELECT id,reference,data FROM assets WHERE company=?',(thread['company'],))]
 matches=[a for a in assets if len(a['reference'])>=3 and re.search(r'(?<!\w)'+re.escape(a['reference'])+r'(?!\w)',text,re.I)]
 if not matches:
  from urllib.parse import urlsplit
  urls={urlsplit(u.rstrip('.,)'))._replace(query='',fragment='').geturl().rstrip('/') for u in re.findall(r'https://[^\s<>]+',text)}
  for asset in assets:
   values=json.loads(asset['data'])
   for key in ('enlace_idealista','enlace_fotocasa','enlace_web'):
    value=values.get(key)
    if isinstance(value,str) and value.startswith('https://') and urlsplit(value)._replace(query='',fragment='').geturl().rstrip('/') in urls:matches.append(asset);break
 if len(matches)==1:reference=matches[0]['reference']
 if not reference:
  found=re.search(r'(?:ref(?:erencia)?[.: ]+)\s*([\w-]{3,80})',text,re.I)
  if found:reference=found.group(1)
 record={'phone':thread['destination'] if sender['channel']=='whatsapp' else '', 'email':thread['destination'] if sender['channel']=='email' else '', 'name':data.get('customer_name',''),'origin':'WhatsApp' if sender['channel']=='whatsapp' else 'Correo','reference':reference,'text':text,'conversation_id':thread['id']}
 key=hashlib.sha256(('direct:'+event['id']).encode()).hexdigest()
 with runtime.s.db() as c:
  prior=c.execute('SELECT * FROM portal_inquiries WHERE id=?',(key,)).fetchone()
  if not prior:c.execute("INSERT INTO portal_inquiries VALUES(?,?,?,'registering',NULL,NULL,?)",(key,thread['company'],json.dumps(record),now().isoformat()))
 if prior and prior['state']=='review':return False
 if prior and prior['lead_id']:result={'contact_id':prior['contact_id'],'lead_id':prior['lead_id']}
 else:
  try:result=crm_register(runtime.s,key,thread['company'],record)
  except Exception:
   with runtime.s.db() as c:c.execute("UPDATE portal_inquiries SET state='review' WHERE id=?",(key,))
   raise
  with runtime.s.db() as c:c.execute("UPDATE portal_inquiries SET state='registered',contact_id=?,lead_id=? WHERE id=?",(result['contact_id'],result['lead_id'],key))
 binding={'reference':reference,'name':record['name'],'phone':record['phone'],'email':record['email'],**result}
 with runtime.s.db() as c:c.execute('INSERT OR REPLACE INTO thread_context VALUES(?,?)',(thread['id'],json.dumps(binding)))
 if handover:
  runtime.issue('human:'+event['id'],'commercial','Solicita una persona · '+record['phone']+' · '+record['reference']+' · '+text[:2500])
  response,introduced=runtime.introduce(thread['id'],sender['id'],'Voy a trasladar tu consulta a una persona del equipo para que pueda ayudarte.')
  runtime.stage('human:'+event['id'],'reply',event['id'],sender['id'],thread['destination'],response,{'incoming_timestamp':data.get('timestamp'),'handover':thread['id'],'virtual_intro':introduced},thread['company'],{'contact_id':result['contact_id']})
  with runtime.s.db() as c:c.execute("UPDATE events SET state='prepared' WHERE id=?",(event['id'],))
  return False
 if reference:return True
 response='Hola, gracias por escribirme. ¿Sobre qué inmueble quieres información? Puedes enviarme su referencia o el enlace del anuncio. Si todavía no tienes uno elegido, dime si buscas compra o alquiler, la zona y tu presupuesto.'
 response,introduced=runtime.introduce(thread['id'],sender['id'],response)
 runtime.stage('welcome:'+event['id'],'reply',event['id'],sender['id'],thread['destination'],response,{'incoming_timestamp':data.get('timestamp'),'virtual_intro':introduced},thread['company'],{'contact_id':result['contact_id']})
 with runtime.s.db() as c:c.execute("UPDATE events SET state='prepared' WHERE id=?",(event['id'],))
 return False
