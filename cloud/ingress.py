"""Minimal public F1 service: persist authenticated reception, no privileged tools."""
import hmac,json,os,secrets
from pathlib import Path
from flask import Flask,request,jsonify,Response,send_file
from werkzeug.middleware.proxy_fix import ProxyFix
from .core import Store,now
from .runtime import Runtime
from .connections import config
from .vault import get,read
from .deployment import validate_environment,validate_connections,forbidden

def create_app():
    validate_environment()
    if any(v and forbidden(k) for k,v in read().items()):raise ValueError('La bóveda de nube contiene credenciales privadas; no arrancar ni reutilizar volumen local')
    cfg=config();validate_connections(cfg)
    root=Path(os.getenv('DATA_DIR','/data'));root.mkdir(parents=True,exist_ok=True)
    store=Store(root/'cloud.sqlite');runtime=Runtime(store)
    if os.getenv('APP_SCHEMA_MANAGED')!='true':
        for sender in cfg.get('senders',[]):store.add_sender(sender)
    app=Flask(__name__,static_folder=None);app.config['MAX_CONTENT_LENGTH']=512*1024
    app.wsgi_app=ProxyFix(app.wsgi_app,x_for=1,x_proto=1,x_host=1)
    app.extensions['store']=store
    @app.after_request
    def headers(response):
        response.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'none'; frame-ancestors 'none'; base-uri 'none'"})
        if request.path.startswith(('/d/','/media/','/f/')) or request.path=='/dossier.css':response.headers['Content-Security-Policy']="default-src 'none'; style-src 'self'; img-src 'self' https:; frame-ancestors 'none'; base-uri 'none'"
        return response
    @app.errorhandler(Exception)
    def error(exception):
        from werkzeug.exceptions import HTTPException
        if isinstance(exception,HTTPException):return jsonify(error=exception.name),exception.code
        if isinstance(exception,PermissionError):return jsonify(error='Autenticación rechazada'),403
        if isinstance(exception,(ValueError,KeyError,TypeError,json.JSONDecodeError)):return jsonify(error='Evento no válido'),400
        # No ACK success if durable persistence failed. No raw bodies or keys logged.
        return jsonify(error='Recepción temporalmente no disponible'),503
    @app.get('/health')
    def health():
        with store.db() as c:c.execute('SELECT 1').fetchone()
        return jsonify(ok=True,version='0.5-f1',mode='reception_only',outbound_enabled=False)
    @app.route('/webhooks/meta',methods=['GET','POST'])
    def meta():
        if request.method=='GET':
            token=get('META_VERIFY_TOKEN')
            if request.args.get('hub.mode')=='subscribe' and token and hmac.compare_digest(request.args.get('hub.verify_token',''),token):return Response(request.args.get('hub.challenge',''),content_type='text/plain')
            raise PermissionError()
        import hashlib
        raw=request.get_data();secret=get('META_APP_SECRET');signature=request.headers.get('X-Hub-Signature-256','')
        expected='sha256='+hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest()
        if not secret or not hmac.compare_digest(signature,expected):raise PermissionError()
        from .meta_contract import validate
        envelope=validate(json.loads(raw))
        with store.db() as c:known={r['external_id'] for r in c.execute("SELECT external_id FROM senders WHERE channel='whatsapp' AND enabled=1")}
        for entry in envelope.get('entry',[]):
            for change in entry.get('changes',[]):
                if change.get('field','messages')!='messages':continue
                if change.get('value',{}).get('metadata',{}).get('phone_number_id') not in known:raise RuntimeError('Cuenta no configurada: solicitar reintento, nunca ACK de éxito')
        store.webhook(raw,signature,secret)
        return jsonify(ok=True)
    return app
