import functools,json,os,secrets,time,hashlib,hmac
from datetime import timedelta
from flask import request,session,g,jsonify,redirect
from werkzeug.security import generate_password_hash,check_password_hash

ROLES={'admin','editor','approver','viewer'}

def session_version(user,epoch):
    return hashlib.sha256(json.dumps([user['password_hash'],user['role'],user['companies'],user['enabled'],epoch],separators=(',',':')).encode()).hexdigest()

class Auth:
    def __init__(self,app,store):
        self.store=store;self.app=app
        secret=os.getenv('SESSION_SECRET','')
        if len(secret)<32 and os.getenv('REQUIRE_POSTGRES','false')=='true':raise RuntimeError('SESSION_SECRET debe tener 32 caracteres o más')
        app.secret_key=secret or os.getenv('PANEL_PASSWORD','')
        app.config.update(SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SECURE=os.getenv('COOKIE_SECURE','true')=='true',SESSION_COOKIE_SAMESITE='Lax',PERMANENT_SESSION_LIFETIME=timedelta(hours=8))
        with store.db() as c:exists=c.execute('SELECT 1 FROM auth_users LIMIT 1').fetchone()
        if not exists:
            from .connections import config
            try:companies=config().get('companies',[])
            except (FileNotFoundError,ValueError):companies=[]
            if os.getenv('AUTHORIZED_COMPANY_IDS'):companies=[int(x) for x in os.environ['AUTHORIZED_COMPANY_IDS'].split(',')]
            self.save({'username':os.getenv('BOOTSTRAP_ADMIN_USER','admin'),'password':os.getenv('PANEL_PASSWORD',''),'role':'admin','companies':companies})
    def save(self,d):
        username=str(d.get('username','')).strip().lower();role=d.get('role','viewer')
        if not username or len(username)>80 or role not in ROLES:raise ValueError('Usuario o rol incorrecto')
        companies=[int(x) for x in d.get('companies',[])];password=d.get('password','')
        with self.store.db() as c:
            old=c.execute('SELECT * FROM auth_users WHERE username=?',(username,)).fetchone()
            if old and old['role']=='admin' and (role!='admin' or not d.get('enabled',True)):
                if c.execute("SELECT COUNT(*) FROM auth_users WHERE role='admin' AND enabled=1").fetchone()[0]<=1:raise ValueError('No desactivar el último administrador')
            if (not old or password) and len(password)<14:raise ValueError('Contraseña de al menos 14 caracteres')
            hashed=generate_password_hash(password) if password else old['password_hash']
            identifier=old['id'] if old else secrets.token_hex(16)
            c.execute('INSERT INTO auth_users VALUES(?,?,?,?,?,?) ON CONFLICT(username) DO UPDATE SET password_hash=excluded.password_hash,role=excluded.role,companies=excluded.companies,enabled=excluded.enabled',(identifier,username,hashed,role,json.dumps(companies),int(bool(d.get('enabled',True)))))
            if old:
                c.execute("UPDATE interface_jobs SET state='cancelled' WHERE actor=? AND state='pending'",(identifier,))
                c.execute("UPDATE v3_secrets_requests SET state='cancelled',ciphertext='' WHERE actor=? AND state='pending'",(identifier,))
            # Persist a revocation epoch so an old cookie cannot come back when
            # an account is re-enabled with the same password and company scope.
            c.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('auth-session-epoch:'+identifier,json.dumps(secrets.token_hex(24))))
    def epoch(self,identifier):
        with self.store.db() as c:row=c.execute('SELECT value FROM settings WHERE key=?',('auth-session-epoch:'+identifier,)).fetchone()
        return row['value'] if row else ''
    def current(self):
        uid=session.get('user_id')
        with self.store.db() as c:r=c.execute('SELECT * FROM auth_users WHERE id=? AND enabled=1',(uid,)).fetchone() if uid else None
        if r and hmac.compare_digest(str(session.get('auth_version','')),session_version(r,self.epoch(r['id']))):return dict(r)
        # Compatibility is opt-in only, never a production backdoor.
        if os.getenv('ALLOW_BASIC_AUTH','false')=='true' and request.authorization:
            if request.authorization.username=='equipo' and hmac.compare_digest(request.authorization.password or '',os.getenv('PANEL_PASSWORD','')):
                with self.store.db() as c:r=c.execute("SELECT * FROM auth_users WHERE role='admin' AND enabled=1 LIMIT 1").fetchone()
                return dict(r) if r else None
        return None
    def login(self,username,password):
        with self.store.db() as c:r=c.execute('SELECT * FROM auth_users WHERE username=? AND enabled=1',(str(username).lower(),)).fetchone()
        if not r or not check_password_hash(r['password_hash'],password):return False
        session.clear();session['user_id']=r['id'];session['auth_version']=session_version(r,self.epoch(r['id']));session.permanent=True;return True
    def require(self,fn):
        @functools.wraps(fn)
        def wrapped(*a,**kw):
            g.user=self.current()
            if not g.user:
                if request.path=='/' and request.accept_mimetypes.best=='text/html':return redirect('/login')
                return jsonify(error='Inicia sesión'),401
            if request.method not in ('GET','HEAD'):
                if request.headers.get('X-Panel-Request')!='1':return jsonify(error='Solicitud del panel requerida'),403
                from urllib.parse import urlsplit
                origin=request.headers.get('Origin')
                if origin and urlsplit(origin).netloc!=request.host:return jsonify(error='Origen incorrecto'),403
                role=g.user['role']
                if role=='viewer' and request.path!='/session/logout':return jsonify(error='Acceso de solo lectura'),403
                admin_paths=('/api/settings','/api/senders','/api/setup/','/api/admin/')
                if any(request.path.startswith(x) for x in admin_paths) and role!='admin':return jsonify(error='Requiere administrador'),403
                if ('approve' in request.path or request.path.endswith('/publish') or request.path in ('/api/manage/assets/validate','/api/manage/documents/validate')) and role not in ('admin','approver'):return jsonify(error='Requiere aprobador'),403
                if request.path.startswith(('/api/settings','/api/setup/')):
                    from .connections import config
                    if not set(config().get('companies',[])).issubset(set(json.loads(g.user['companies']))):return jsonify(error='Requiere administrador de todas las compañías configuradas'),403
                d=request.get_json(silent=True) or {}
                self.authorize_request(d)
            return fn(*a,**kw)
        return wrapped
    def allow(self,company):
        if int(company) not in json.loads(g.user['companies']):raise PermissionError('Compañía no autorizada')
        return int(company)
    def authorize_request(self,d):
        for field in ('company','company_id'):
            if field in d:self.allow(d[field])
        # Resolve object ownership from storage, never from client-provided company.
        for table,key,value in [('campaigns','id',d.get('campaign')),('campaigns','id',d.get('id') if '/campaigns/' in request.path else None),('threads','id',d.get('id') if '/threads/' in request.path else None)]:
            if value:
                with self.store.db() as c:r=c.execute(f'SELECT company FROM {table} WHERE {key}=?',(value,)).fetchone()
                if r:self.allow(r['company'])
    def users(self):
        with self.store.db() as c:return [dict(r) for r in c.execute('SELECT id,username,role,companies,enabled FROM auth_users ORDER BY username')]
