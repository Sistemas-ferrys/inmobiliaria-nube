"""Business-oriented views over the existing store. No public Odoo credentials."""
import hashlib,json,secrets
from datetime import timedelta
from urllib.parse import urlsplit
from flask import request,jsonify,g
from .core import now

def data(value):
    try:return json.loads(value or '{}')
    except (ValueError,TypeError):return {}

def register(app,store,runtime,auth,protected):
    def companies():return sorted(json.loads(g.user['companies']))
    def owned_thread(identifier):
        with store.db() as c:row=c.execute('SELECT * FROM threads WHERE id=?',(identifier,)).fetchone()
        if not row:raise ValueError('Conversación no encontrada')
        auth.allow(row['company']);return dict(row)
    def odoo_url(model,identifier):
        if not identifier:return None
        # Server-owned origin only. No client URL is ever accepted.
        from .connections import config
        origin=config().get('odoo_public_url') or 'https://patrimonice.odoo.com'
        u=urlsplit(origin)
        if u.scheme!='https' or not u.hostname or u.username or u.password or u.path not in ('','/') or u.query or u.fragment:return None
        return origin.rstrip('/')+'/web#id='+str(int(identifier))+'&model='+model+'&view_type=form'
    def queue(kind,company,payload):
        encoded=json.dumps(payload,sort_keys=True,separators=(',',':'))
        key=hashlib.sha256((g.user['id']+'|'+kind+'|'+str(company)+'|'+encoded).encode()).hexdigest()
        with store.db() as c:
            old=c.execute('SELECT * FROM interface_jobs WHERE id=?',(key,)).fetchone()
            if old and old['expires']>now().isoformat():return dict(old)
            c.execute('INSERT INTO interface_jobs VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,state=excluded.state,result=excluded.result,error=excluded.error,created=excluded.created,expires=excluded.expires',(key,company,g.user['id'],kind,encoded,'pending','{}','',now().isoformat(),(now()+timedelta(minutes=5)).isoformat()))
        return {'id':key,'state':'pending','result':'{}','error':''}
    def inbox_rows():
        allowed=companies();marks=','.join('?' for _ in allowed) or 'NULL';rows=[]
        with store.db() as c:
            threads=c.execute("""SELECT t.*,s.channel,s.label AS account,
                e.id AS incoming_id,e.payload AS incoming_payload,e.created AS incoming_created,e.state AS incoming_state,
                o.text AS outgoing_text,o.created AS outgoing_created,o.state AS outgoing_state,tc.data AS binding_data
                FROM threads t JOIN senders s ON s.id=t.sender
                LEFT JOIN events e ON e.id=(SELECT x.id FROM events x WHERE x.thread=t.id AND x.kind!='status' ORDER BY x.created DESC,x.id DESC LIMIT 1)
                LEFT JOIN outbound o ON o.id=(SELECT x.id FROM outbound x WHERE x.kind='reply' AND x.source IN (SELECT id FROM events WHERE thread=t.id) ORDER BY x.created DESC,x.id DESC LIMIT 1)
                LEFT JOIN thread_context tc ON tc.thread=t.id
                WHERE t.company IN ("""+marks+") ORDER BY t.id",allowed).fetchall()
            linked=set()
            for t in threads:
                b=data(t['binding_data']);p=data(t['incoming_payload']);text=p.get('text',{})
                text=text.get('body','') if isinstance(text,dict) else str(text)
                last_outgoing=bool(t['outgoing_created'] and (not t['incoming_created'] or t['outgoing_created']>t['incoming_created']))
                pending=bool(t['incoming_id'] and (not last_outgoing or t['outgoing_state'] not in ('accepted','smtp_accepted','sent','delivered','read')))
                if b.get('lead_id'):linked.add(b['lead_id'])
                rows.append({'id':'thread:'+t['id'],'thread':t['id'],'kind':'thread','company':t['company'],'name':b.get('name') or p.get('customer_name') or t['destination'],'destination':t['destination'],'channel':t['channel'],'account':t['account'],'origin':p.get('portal') or t['channel'],'reference':b.get('reference',''),'property_id':b.get('property_id'),'lead_id':b.get('lead_id'),'contact_id':b.get('contact_id'),'control':t['control'],'preview':(t['outgoing_text'] if last_outgoing else text)[:220],'updated':t['outgoing_created'] if last_outgoing else t['incoming_created'] or '', 'pending':pending,'review':bool(t['incoming_id'] and t['incoming_state']=='review'),'sync':'confirmed' if b.get('lead_id') else 'pending','odoo_url':odoo_url('crm.lead',b.get('lead_id'))})
            # Portal receipts routed into an existing thread are represented there once.
            for r in c.execute('SELECT * FROM portal_inquiries WHERE company IN ('+marks+') ORDER BY created DESC,id DESC',allowed):
                p=data(r['data'])
                if r['state']=='routed' and r['lead_id'] in linked:continue
                rows.append({'id':'portal:'+r['id'],'kind':'portal','company':r['company'],'name':p.get('name') or p.get('email') or p.get('phone') or 'Consulta de portal','destination':p.get('email') or p.get('phone') or '', 'channel':'portal','origin':p.get('origin') or p.get('portal') or 'Portal','reference':p.get('reference',''),'preview':p.get('text','')[:220],'updated':r['created'],'pending':r['state'] not in ('manual_replied','routed'),'review':r['state'] in ('review','awaiting_portal_reply'),'control':'human','state':r['state'],'sync':'confirmed' if r['lead_id'] else 'pending','lead_id':r['lead_id'],'odoo_url':odoo_url('crm.lead',r['lead_id'])})
            for r in c.execute("SELECT id,company,received,state,error FROM mail_ingress WHERE company IN ("+marks+") AND state='review' ORDER BY created DESC",allowed):
                rows.append({'id':'mail:'+r['id'],'kind':'mail','company':r['company'],'name':'Correo pendiente de revisión','channel':'email','origin':'Correo','preview':'No se ha procesado con seguridad. Requiere revisión técnica.','updated':r['received'],'pending':True,'review':True,'control':'human','state':r['state'],'sync':'pending'})
            # Requests from the independent, opt-in Telegram pilot also belong
            # in the single inbox. Its journal is not exposed to this process.
            for company in allowed:
                for r in c.execute("SELECT id,detail,state FROM incidents WHERE id LIKE ? AND state='pending'",('telegram-handoff:'+str(company)+':%',)):
                    rows.append({'id':'handoff:'+r['id'],'incident_id':r['id'],'kind':'handoff','company':company,'name':'Solicitud de atención humana','channel':'telegram','origin':'Telegram','preview':r['detail'][:220],'updated':'','pending':True,'review':True,'control':'human','state':r['state'],'sync':'pending'})
        rows.sort(key=lambda r:(r['updated'],r['id']),reverse=True)
        return rows
    @app.get('/api/workspace/inbox')
    @protected
    def inbox():
        rows=inbox_rows();q=request.args.get('q','').casefold().strip()[:120];kind=request.args.get('filter','all')
        counts={'all':len(rows),'pending':sum(r['pending'] for r in rows),'human':sum(r['control'] in ('human','manual') for r in rows),'portal':sum(r['channel']=='portal' or r.get('origin','').casefold() in ('idealista','fotocasa') for r in rows),'review':sum(r['review'] for r in rows)}
        if kind=='pending':rows=[r for r in rows if r['pending']]
        elif kind=='human':rows=[r for r in rows if r['control'] in ('human','manual')]
        elif kind=='portal':rows=[r for r in rows if r['channel']=='portal' or r.get('origin','').casefold() in ('idealista','fotocasa')]
        elif kind=='review':rows=[r for r in rows if r['review']]
        elif kind!='all':raise ValueError('Filtro no válido')
        if q:rows=[r for r in rows if q in ' '.join(str(r.get(x,'')) for x in ('name','destination','reference','preview','origin')).casefold()]
        limit=100;offset=max(0,int(request.args.get('offset',0)))
        return jsonify(items=rows[offset:offset+limit],counts=counts,next_offset=offset+limit if len(rows)>offset+limit else None,coverage='complete')
    @app.get('/api/workspace/conversation')
    @protected
    def conversation():
        identifier=request.args['id'];row=next((r for r in inbox_rows() if r['id']==identifier),None)
        if not row:raise PermissionError('Consulta fuera de tus empresas o no encontrada')
        messages=[]
        with store.db() as c:
            if row.get('thread'):
                for e in c.execute("SELECT * FROM events WHERE thread=? AND kind!='status' ORDER BY created DESC,id DESC LIMIT 500",(row['thread'],)):
                    p=data(e['payload']);body=p.get('text',{});text=body.get('body','') if isinstance(body,dict) else str(body)
                    messages.append({'id':e['id'],'role':'customer','text':text,'at':e['created'],'state':e['state']})
                for o in c.execute("SELECT * FROM outbound WHERE kind='reply' AND source IN (SELECT id FROM events WHERE thread=?) ORDER BY created DESC,id DESC LIMIT 500",(row['thread'],)):
                    p=data(o['content']);messages.append({'id':o['id'],'role':'employee' if p.get('manual_reply') else 'assistant','text':o['text'],'at':o['created'],'state':o['state']})
            elif row['kind']=='portal':
                record=c.execute('SELECT data FROM portal_inquiries WHERE id=?',(identifier.split(':',1)[1],)).fetchone();p=data(record['data'])
                messages.append({'id':identifier,'role':'customer','text':p.get('text') or 'La notificación no incluye el contenido de la consulta. No se ha inventado un mensaje.','at':row['updated'],'state':row.get('state')})
            elif row['kind']=='handoff':
                r=c.execute('SELECT detail FROM incidents WHERE id=?',(row['incident_id'],)).fetchone()
                messages.append({'id':identifier,'role':'system','text':r['detail'],'at':'','state':'review'})
        messages.sort(key=lambda m:(m['at'],m['id']))
        return jsonify(item=row,messages=messages,can_reply=bool(row.get('thread')) and row['control'] in ('human','manual') and g.user['role']!='viewer')
    @app.get('/api/workspace/properties')
    @protected
    def properties():
        company=auth.allow(request.args['company']);q=request.args.get('q','').strip()
        if not 2<=len(q)<=120:raise ValueError('Escribe al menos dos caracteres')
        job=queue('property_search',company,{'query':q})
        return jsonify(id=job['id'],state=job['state'],records=data(job['result']).get('records',[]),error=job['error'])
    @app.post('/api/workspace/bind')
    @protected
    def bind():
        d=request.get_json();thread=owned_thread(d['thread'])
        with store.db() as c:job=c.execute("SELECT * FROM interface_jobs WHERE id=? AND company=? AND actor=? AND state='done' AND expires>?",(d['search'],thread['company'],g.user['id'],now().isoformat())).fetchone()
        if not job:raise ValueError('La búsqueda ha caducado; busca de nuevo')
        candidate=next((r for r in data(job['result']).get('records',[]) if r['id']==d['property_id']),None)
        if not candidate:raise PermissionError('Inmueble no incluido en la búsqueda autorizada')
        with store.db() as c:
            old=c.execute('SELECT data FROM thread_context WHERE thread=?',(thread['id'],)).fetchone();binding=data(old['data']) if old else {}
        if binding.get('reference')!=candidate['reference']:
            binding.pop('lead_id',None)
        # Context is revalidated by the worker before any factual answer/send.
        runtime.bind(thread['id'],{**binding,'reference':candidate['reference'],'property_id':candidate['id']})
        with store.db() as c:store.audit(c,'property_bound',{'actor':g.user['id'],'thread':thread['id'],'property_id':candidate['id']})
        return jsonify(ok=True,reference=candidate['reference'])
    @app.get('/api/workspace/campaign-metrics')
    @protected
    def metrics():
        limit=int(request.args.get('limit',3))
        if limit not in (3,5):raise ValueError('Elige tres o cinco campañas')
        allowed=companies();marks=','.join('?' for _ in allowed) or 'NULL';result=[]
        with store.db() as c:
            campaigns=c.execute('SELECT * FROM campaigns WHERE company IN ('+marks+') ORDER BY due DESC,id DESC LIMIT ?',allowed+[limit]).fetchall()
            for campaign in campaigns:
                rows=c.execute('SELECT state,destination FROM jobs WHERE campaign=?',(campaign['id'],)).fetchall()
                deliveries=c.execute("SELECT o.state,o.destination,s.channel FROM outbound o JOIN senders s ON s.id=o.sender WHERE o.kind='campaign' AND o.source=?",(campaign['id'],)).fetchall()
                def count(states):return len({r['destination'] for r in deliveries if r['state'] in states})
                accepted=count(('accepted','smtp_accepted','sent','delivered','read'));delivered=count(('delivered','read'));read=count(('read',))
                replies=c.execute('SELECT COUNT(*) AS n FROM email_replies WHERE company=? AND campaign=?',(campaign['company'],campaign['id'])).fetchone()['n']
                result.append({'id':campaign['id'],'name':campaign['name'],'state':campaign['state'],'due':campaign['due'],'recipients':len({r['destination'] for r in rows}),'accepted':accepted,'delivered':delivered or None,'read':read or None,'responses':replies or None,'interested':None,'leads':None,'conversions':None,'cost':None,'cost_per_result':None,'simulated':sum(r['state']=='simulated' for r in deliveries)})
        return jsonify(items=result,notes={'accepted':'Aceptado por el proveedor; no demuestra entrega.','delivered':'Solo confirmaciones explícitas del proveedor.','read':'Lecturas notificadas; no demuestra lectura humana.','responses':'Respuestas de correo vinculadas; WhatsApp no atribuible figura sin dato.','missing':'Sin dato significa que no hay evidencia disponible; no equivale a cero.','cost':'La previsión manual no es gasto confirmado.'})
    @app.get('/api/workspace/preferences')
    @protected
    def preferences():
        allowed=companies()
        with store.db() as c:accounts=[dict(r) for r in c.execute('SELECT id,label,channel,company,enabled FROM senders WHERE company IN ('+(','.join('?' for _ in allowed) or 'NULL')+')',allowed)]
        account_ids={a['id'] for a in accounts}
        routes={portal:{channel:account for channel,account in channels.items() if account in account_ids} for portal,channels in store.setting('portal_routes',{}).items()}
        from .connections import config
        configuration=config();full_scope=set(configuration.get('companies',[])).issubset(set(allowed))
        labels=configuration.get('company_labels',{})
        # No config files, tokens, provider IDs, JSON routing or diagnostic logs.
        return jsonify(companies=[{'id':x,'name':str(labels.get(str(x)) or 'Empresa '+str(x))[:120]} for x in allowed],accounts=accounts,routes=routes,budget=store.setting('budget',{'forecast_eur':0,'authorized_eur':100}) if full_scope else {},can_edit=full_scope and g.user['role'] in ('admin','approver'))
    @app.post('/api/workspace/preferences')
    @protected
    def preferences_save():
        if g.user['role'] not in ('admin','approver'):raise PermissionError('Solo un responsable puede cambiar preferencias comerciales')
        d=request.get_json();routes=d.get('routes',{});allowed=companies();permitted={'idealista','fotocasa'}
        from .connections import config
        if not set(config().get('companies',[])).issubset(set(allowed)):raise PermissionError('Las preferencias globales requieren acceso a todas las empresas configuradas')
        if set(routes)-permitted:raise ValueError('Portal no admitido')
        with store.db() as c:accounts={r['id']:dict(r) for r in c.execute('SELECT id,company,channel FROM senders')}
        for portal,channels in routes.items():
            if set(channels)-{'whatsapp','email'}:raise ValueError('Canal de atención no admitido')
            selected=[]
            for channel,account in channels.items():
                if not account:continue
                row=accounts.get(account)
                if not row or row['company'] not in allowed or row['channel']!=channel:raise PermissionError('Cuenta fuera de tu empresa o canal')
                selected.append(row['company'])
            if len(set(selected))>1:raise ValueError('No mezcles empresas en las cuentas de un portal')
        current=store.setting('portal_routes',{})
        # An approver cannot overwrite another company's existing route.
        for channels in current.values():
            if any(accounts.get(a,{}).get('company') not in allowed for a in channels.values() if a):raise PermissionError('Las rutas incluyen otra empresa; requiere técnico con alcance completo')
        budget=d.get('budget',{});maximum=store.setting('budget',{}).get('authorized_eur',100)
        forecast=float(budget.get('forecast_eur',0))
        if not 0<=forecast<=200:raise ValueError('Previsión fuera de rango')
        if float(budget.get('authorized_eur',maximum))!=float(maximum) and g.user['role']!='admin':raise PermissionError('Cambiar el máximo requiere técnico')
        maximum=float(budget.get('authorized_eur',maximum))
        if not 0<=maximum<=200:raise ValueError('Máximo no autorizado')
        with store.db() as c:
            c.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('portal_routes',json.dumps(routes)))
            c.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('budget',json.dumps({'forecast_eur':forecast,'authorized_eur':maximum})))
            store.audit(c,'business_preferences',{'actor':g.user['id']})
        return jsonify(ok=True)
