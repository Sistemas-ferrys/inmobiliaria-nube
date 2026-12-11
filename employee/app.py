"""Isolated HR HTTP API. This process has no CRM/marketing database or secrets."""
from datetime import timedelta
from pathlib import Path
from functools import wraps
import csv
import hashlib
import hmac
import io
import json
import os
import secrets
import time
from urllib.parse import urlsplit
from flask import Flask, jsonify, request, g, make_response, send_file
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.exceptions import HTTPException
from .storage import Storage
from .service import iso, now, stamp, clean
from .odoo_service import OdooWorkforce as Workforce

DUMMY_HASH=generate_password_hash('synthetic-timing-only-password')

def create_app(storage=None,profile=None):
    app=Flask(__name__,static_folder=None)
    app.config['MAX_CONTENT_LENGTH']=32768
    from .profiles import selected,Routes
    profile=selected(profile);routes=Routes(app,profile)
    store=storage or Storage(); workforce=Workforce(store,os.environ.get('HR_AUDIT_KEY',''))
    app.extensions['workforce']=workforce
    simulation=os.getenv('HR_SIMULATION','true')=='true'
    # Public access needs a separate identity deployment; no bypass flag.
    public=os.getenv('HR_PUBLIC_ACCESS_AUTHORIZED','false')=='true'
    if profile!='legacy' and (public or os.getenv('DEPLOYMENT_ENV')=='railway') and os.getenv('INMO_PRODUCTION_ENTRY')!='true':raise RuntimeError('Publicación de Personal requiere el punto de entrada con MFA validado')
    if not simulation and not public:raise RuntimeError('Autoriza y valida el acceso público antes de habilitarlo')
    if public and os.getenv('HR_COOKIE_SECURE','true')!='true':raise RuntimeError('El portal público requiere cookies seguras')
    if public and os.getenv('INMO_PRODUCTION_ENTRY')!='true':
        import ipaddress
        proxies=[ipaddress.ip_network(x.strip()) for x in os.getenv('HR_TRUSTED_PROXY_CIDRS','').split(',') if x.strip()]
        if not proxies:raise RuntimeError('Configura la red exacta del proxy de confianza')
        @app.before_request
        def require_https():
            if request.path=='/health':return
            try:peer=ipaddress.ip_address(request.remote_addr or '')
            except ValueError:return jsonify(error='Proxy no verificado'),403
            trusted=any(peer in network for network in proxies)
            if not request.is_secure and not(trusted and request.headers.get('X-Forwarded-Proto')=='https'):return jsonify(error='HTTPS obligatorio'),403
    cookie='jarvis_hr_session' if profile=='legacy' else 'inmo_hr_'+profile
    def token_hash(value): return hashlib.sha256(value.encode()).hexdigest()
    def user():
        token=request.cookies.get(cookie,'')
        if len(token)!=64: return None
        with store.db() as c:
            row=c.execute('SELECT u.*,s.csrf,s.expires FROM hr_sessions s JOIN hr_users u ON s.user_id=u.id AND s.epoch=u.epoch WHERE s.token=? AND u.enabled=1',(token_hash(token),)).fetchone()
        if not row or iso(row['expires'])<=now():return None
        if profile!='legacy':
            with store.db() as c:aud=c.execute('SELECT audience FROM hr_session_audiences WHERE token=? AND user_id=?',(token_hash(token),row['id'])).fetchone()
            if not aud or aud['audience']!=profile:return None
            if profile=='employee' and (not row['odoo_id'] or row['odoo_id']<=0):return None
            if profile=='admin' and row['role'] not in ('hr','accountant'):return None
        result=dict(row)
        if profile=='employee':result['role']='employee'
        return result
    def protected(fn):
        @wraps(fn)
        def wrap(*args,**kwargs):
            g.user=user()
            if not g.user: return jsonify(error='Inicia sesión en Personal'),401
            if request.method!='GET':
                if not hmac.compare_digest(request.headers.get('X-HR-CSRF',''),g.user['csrf']): return jsonify(error='Sesión o formulario caducado'),403
                origin=request.headers.get('Origin')
                if origin and urlsplit(origin).netloc!=request.host: return jsonify(error='Origen incorrecto'),403
                if not request.is_json: return jsonify(error='Utiliza JSON'),415
                body=request.get_json()
                if not isinstance(body,dict): raise ValueError('Solicitud inválida')
                if {'company','company_id','employee','employee_id','actor','timestamp'} & body.keys(): raise PermissionError('La identidad y la hora se derivan del servidor')
            return fn(*args,**kwargs)
        return wrap
    @app.after_request
    def secure(response):
        response.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
        return response
    @app.errorhandler(Exception)
    def error(exc):
        if isinstance(exc,HTTPException): return jsonify(error=exc.description),exc.code
        if isinstance(exc,PermissionError): return jsonify(error=str(exc)),403
        if isinstance(exc,(ValueError,KeyError,TypeError)): return jsonify(error=str(exc)[:250]),400
        # No traceback, payload, reason or credentials sent to browser/log.
        return jsonify(error='No se ha confirmado la operación. Actualiza y usa la misma operación para reintentar.'),500
    @routes.get('/health')
    def health():
        with store.db() as c:
            c.execute('SELECT version FROM hr_version').fetchone()
            verified=c.execute("SELECT COUNT(*) AS n FROM hr_odoo_profiles WHERE state='confirmed'").fetchone()['n']
        return jsonify(ok=True,simulation=simulation,odoo_sync='profiles_verified' if verified else 'pending_configuration')
    @routes.get('/')
    def index():
        if profile=='legacy':return send_file(Path(__file__).with_name('portal.html'))
        return Path(__file__).with_name('portal.html').read_text(encoding='utf-8').replace('</body>','<script src="/cloud_ui.js"></script></body>')
    @routes.get('/<name>')
    def static(name):
        if name not in ('portal.js','portal.css') and not (profile!='legacy' and name=='cloud_ui.js'):return '',404
        return send_file(Path(__file__).with_name(name))
    @routes.post('/session/login')
    def login():
        origin=request.headers.get('Origin')
        if origin and urlsplit(origin).netloc!=request.host: raise PermissionError('Origen incorrecto')
        if not request.is_json: return jsonify(error='Utiliza JSON'),415
        data=request.get_json(); username=str(data.get('username',''))[:80].lower()
        password=str(data.get('password',''))[:512]
        # Persistent global per account limits survive app restarts, not per-process.
        key=token_hash(username); moment=time.time()
        with store.db(write=True) as c:
            limit=c.execute('SELECT * FROM hr_limits WHERE key=?',(key,)).fetchone()
            if limit and limit['until_at']>moment and limit['count']>=8: return jsonify(error='Demasiados intentos; espera 15 minutos'),429
            row=c.execute('SELECT * FROM hr_users WHERE username=?',(username,)).fetchone()
            from .access_upgrade import activation_valid
            pending=bool(row and row['password_hash'].startswith('activation:'))
            activation=data.get('activation_code','')
            if pending:
                valid=activation_valid(row['password_hash'],activation) and 16<=len(password)<=512 and password==data.get('password_repeat')
            else:
                valid=check_password_hash(row['password_hash'] if row else DUMMY_HASH,password) and not activation
            permitted=profile=='legacy' or row and (profile=='employee' and row['odoo_id'] and row['odoo_id']>0 or profile=='admin' and row['role'] in ('hr','accountant'))
            if not row or not row['enabled'] or not valid or not permitted:
                count=limit['count']+1 if limit and limit['until_at']>moment else 1
                c.execute('INSERT INTO hr_limits VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET count=excluded.count,until_at=excluded.until_at',(key,count,moment+900))
                return jsonify(error='Credenciales no válidas'),401
            c.execute('DELETE FROM hr_limits WHERE key=?',(key,))
            if pending:
                from .service import uid
                epoch=uid()
                if not c.execute('UPDATE hr_users SET password_hash=?,epoch=? WHERE id=? AND password_hash=?',(generate_password_hash(password),epoch,row['id'],row['password_hash'])).rowcount:raise PermissionError('Código ya utilizado')
                c.execute('DELETE FROM hr_sessions WHERE user_id=?',(row['id'],))
                row={**dict(row),'epoch':epoch}
                workforce.audit(c,row,'account_activated')
            token=secrets.token_hex(32); csrf=secrets.token_hex(32); expires=(now()+timedelta(hours=8)).isoformat()
            if profile!='legacy':c.execute('DELETE FROM hr_session_audiences WHERE token NOT IN (SELECT token FROM hr_sessions WHERE expires>=?)',(stamp(),))
            c.execute('DELETE FROM hr_sessions WHERE expires<?',(stamp(),))
            c.execute('INSERT INTO hr_sessions VALUES(?,?,?,?,?)',(token_hash(token),row['id'],row['epoch'],expires,csrf))
            if profile!='legacy':c.execute('INSERT INTO hr_session_audiences VALUES(?,?,?,?)',(token_hash(token),row['id'],profile,stamp()))
            workforce.audit(c,row,'login')
        response=make_response(jsonify(ok=True))
        response.set_cookie(cookie,token,max_age=8*3600,secure=os.getenv('HR_COOKIE_SECURE','true')=='true',httponly=True,samesite='Strict')
        return response
    @routes.post('/session/logout')
    @protected
    def logout():
        with store.db(write=True) as c:
            digest=token_hash(request.cookies[cookie])
            if profile!='legacy':c.execute('DELETE FROM hr_session_audiences WHERE token=?',(digest,))
            c.execute('DELETE FROM hr_sessions WHERE token=?',(digest,))
        response=make_response(jsonify(ok=True));response.delete_cookie(cookie);return response
    @routes.get('/employee/me/summary')
    @protected
    def summary():
        data=workforce.summary(g.user)
        if profile!='legacy':
            from .cloud_management import cutoff
            from zoneinfo import ZoneInfo
            start=cutoff(now().astimezone(ZoneInfo(data.get('timezone') or 'Europe/Madrid')).date()).isoformat()
            rows=data.get('intervals',[])
            data['intervals']=[r for r in rows if not r['end_at'] or iso(r['end_at']).astimezone(ZoneInfo(data.get('timezone') or 'Europe/Madrid')).date().isoformat()>=start]
            data.update(archive_count=len(rows)-len(data['intervals']),archive_before=start,cloud_profile=profile)
        return jsonify(**data,id=g.user['id'],csrf=g.user['csrf'],simulation=simulation)
    @routes.post('/employee/attendance')
    @protected
    def clock():
        d=request.get_json();return jsonify(workforce.clock(g.user,d['kind'],d['key']))
    @routes.route('/employee/schedule',methods=['GET','POST'])
    @routes.route('/hr/policy',methods=['POST'])
    @routes.route('/hr/close-period',methods=['POST'])
    @protected
    def odoo_configuration_only():
        return jsonify(error='Los horarios y políticas se gestionan en Odoo. No hay configuración laboral paralela en Personal.'),410
    @routes.route('/employee/leaves',methods=['GET','POST'])
    @protected
    def leaves():
        if request.method=='GET':return jsonify(workforce.summary(g.user).get('requests',[]))
        d=request.get_json();return jsonify(workforce.submit_leave(g.user,d['type_id'],d['start'],d['end'],d['key'],d.get('unit','day'),d.get('period','am')))
    @routes.post('/employee/corrections')
    @protected
    def correction():
        d=request.get_json();from .management import Management
        return jsonify(Management(workforce).request(g.user,g.user['id'],d['start'],d.get('end'),d['key'],d.get('reason',''),d.get('id'),d.get('version')))
    @routes.post('/employee/attendance/batch')
    @protected
    def batch():
        # Validation and one idempotency key per day. Each confirmed row is
        # reported individually; a failed row never repeats previous successes.
        d=request.get_json();rows=d.get('rows')
        if not isinstance(rows,list) or not 1<=len(rows)<=62:raise ValueError('Indica entre una y 62 jornadas')
        if any(not isinstance(r,dict) or set(r)-{'start','end','key'} for r in rows):raise ValueError('Jornadas no válidas')
        results=[]
        for index,row in enumerate(rows):
            try:results.append({'index':index,'ok':True,**__import__('employee.management',fromlist=['Management']).Management(workforce).request(g.user,g.user['id'],row['start'],row['end'],row['key'])})
            except (ValueError,PermissionError,KeyError) as exc:results.append({'index':index,'ok':False,'error':str(exc)[:200]})
        return jsonify(results=results)
    @routes.route('/manager/approvals',methods=['GET','POST'])
    @protected
    def approvals():
        if g.user['role'] not in ('manager','hr'):raise PermissionError('Sin acceso a aprobaciones')
        # Display authoritative cached Odoo requests only, never local approvals.
        with store.db() as c:
            rows=[dict(r) for r in c.execute("SELECT p.employee,p.data,p.checked,p.state,u.manager,u.odoo_id FROM hr_odoo_profiles p JOIN hr_users u ON u.id=p.employee WHERE p.company=? AND p.employee!=? AND u.enabled=1",(g.user['company'],g.user['id']))]
        with store.db() as c:own_profile,own_checked,own_status=workforce.profile(c,g.user)
        actor_uid=own_profile.get('user_id') if own_status=='confirmed' and own_checked and now()-iso(own_checked)<timedelta(hours=24) else None
        visible=[]
        for row in rows:
            if row['state']!='confirmed' or not row['checked'] or now()-iso(row['checked'])>timedelta(hours=24):continue
            profile=json.loads(row['data'])
            for item in profile.get('pending_leaves',[]):
                if not actor_uid or actor_uid not in item.get('approver_user_ids',[]):continue
                visible.append({**item,'type_name':item.get('name'),'employee':row['employee'],'name':profile.get('name'),'target_odoo_employee':row['odoo_id']})
        if request.method=='GET':return jsonify(visible)
        d=request.get_json();item=next((r for r in visible if r['id']==d['id']),None)
        if not item:raise PermissionError('Solicitud fuera de tu equipo o sin confirmar en Odoo')
        if d.get('decision') not in ('approve','refuse'):raise ValueError('Decisión no válida')
        if item['write_date']!=d.get('write_date'):raise ValueError('Actualiza la solicitud antes de decidir')
        from .service import uid
        payload={'remote_id':item['id'],'target_odoo_employee':item['target_odoo_employee'],'decision':d['decision'],'write_date':item['write_date']}
        key='approval:'+str(item['id'])+':'+item['write_date']+':'+d['decision']
        with store.db(write=True) as c:
            c.execute('INSERT INTO hr_outbox(id,company,employee,target,source_id,payload,state) VALUES(?,?,?,?,?,?,?) ON CONFLICT(source_id) DO NOTHING',(uid(),g.user['company'],g.user['id'],'leave.approval',key,json.dumps(payload),'pending_configuration'))
            workforce.audit(c,g.user,'approval_requested',str(item['id']),{'decision':d['decision']})
        return jsonify(state='pending_sync',message='Decisión pendiente de confirmación en Odoo')
    @routes.get('/employee/export')
    @protected
    def own_export():
        if g.user['role']=='technician':raise PermissionError('Sin acceso a fichajes')
        start,end=workforce._interval(request.args['start'],request.args['end'])
        with store.db(write=True) as c:
            workforce._legacy_seed(c,g.user)
            rows=c.execute('SELECT start_at,end_at,version,sync_state FROM hr_intervals WHERE company=? AND employee=? AND start_at>=? AND start_at<=? ORDER BY start_at',(g.user['company'],g.user['id'],start.isoformat(),end.isoformat())).fetchall()
        output=io.StringIO();writer=csv.writer(output);writer.writerow(['Entrada UTC','Salida UTC','Horas','Versión','Sincronización'])
        for r in rows:writer.writerow([r['start_at'],r['end_at'] or '',round((iso(r['end_at'])-iso(r['start_at'])).total_seconds()/3600,2) if r['end_at'] else '',r['version'],r['sync_state']])
        response=make_response(output.getvalue());response.headers['Content-Type']='text/csv; charset=utf-8';response.headers['Content-Disposition']='attachment; filename=mis-fichajes.csv';return response
    @routes.get('/admin/audit-export')
    @protected
    def audit_export():
        if g.user['role']!='hr': raise PermissionError('Solo RR. HH. puede exportar el histórico de su empresa')
        clean(request.args.get('reason',''));start,end=workforce._interval(request.args['start'],request.args['end'])
        with store.db(write=True) as c:
            data={}
            for table in ('hr_events','hr_decisions','hr_audit','hr_interval_history'):
                field='timestamp' if table=='hr_events' else 'created'
                data[table]=[dict(r) for r in c.execute('SELECT * FROM '+table+' WHERE company=? AND '+field+'>=? AND '+field+'<=? ORDER BY '+field+' LIMIT 50000',(g.user['company'],start.isoformat(),end.isoformat()))]
            workforce.audit(c,g.user,'company_export',detail={'start':start.isoformat(),'end':end.isoformat()})
        return jsonify(data)
    from .management_api import register
    register(routes,store,workforce,protected,cloud=profile!='legacy')
    if os.getenv('INMO_PRODUCTION_ENTRY')=='true':
        from security.web import personal
        personal(app,store,profile)
    return app
