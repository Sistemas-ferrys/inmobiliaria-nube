"""MFA applied to existing sessions. No application session before both factors."""
import hashlib,hmac,os,secrets,time
from datetime import timedelta
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlsplit
from flask import request,session,g,jsonify,make_response,send_file
from .mfa import MFA,digest
COOKIE='__Host-inmo_mfa'

def endpoints(app,mfa,binding,label,finish):
 @app.get('/mfa')
 def mfa_page():return send_file(Path(__file__).with_name('mfa.html'))
 @app.get('/mfa.js')
 def mfa_js():return send_file(Path(__file__).with_name('mfa.js'))
 @app.get('/mfa.css')
 def mfa_css():return send_file(Path(__file__).with_name('mfa.css'))
 @app.get('/session/mfa/status')
 def mfa_status():return jsonify(mfa.status(request.cookies.get(COOKIE,''),binding,label))
 @app.post('/session/mfa/verify')
 def mfa_verify():
  if request.headers.get('X-MFA-Request')!='1' or not request.is_json:raise PermissionError('Formulario MFA inválido')
  origin=request.headers.get('Origin')
  if origin and urlsplit(origin).netloc!=request.host:raise PermissionError('Origen incorrecto')
  d=request.get_json()
  if not isinstance(d,dict) or set(d)-{'code','recovery'}:raise ValueError('Solicitud MFA inválida')
  result=mfa.confirm(request.cookies.get(COOKIE,''),d.get('code',''),binding,d.get('recovery'))
  if not result['ok']:return jsonify(error=result['error']),401
  if not hmac.compare_digest(result['binding'],binding(result['user_id']) or ''):raise PermissionError('Credenciales modificadas; inicia sesión de nuevo')
  response=make_response(jsonify(ok=True,recovery_codes=result['recovery_codes']))
  finish(result,response);response.delete_cookie(COOKIE,secure=True,httponly=True,samesite='Strict')
  return response
 def pending(token):
  response=make_response(jsonify(ok=True,mfa_required=True))
  response.set_cookie(COOKIE,token,max_age=300,secure=True,httponly=True,samesite='Strict',path='/')
  return response
 return pending

def commercial(app,store,auth):
 from cloud.auth import session_version
 mfa=MFA(store.db,'commercial',os.environ['MFA_ENCRYPTION_KEY'],bool(os.getenv('DATABASE_URL')))
 def user(uid):
  with store.db() as c:r=c.execute('SELECT * FROM auth_users WHERE id=? AND enabled=1',(uid,)).fetchone()
  return dict(r) if r else None
 def binding(uid):
  r=user(uid);return session_version(r,auth.epoch(uid)) if r else None
 def finish(result,response):
  with store.db() as c:store.audit(c,'mfa_success',{'actor':result['user_id'],'audience':'commercial'})
  session.clear();session.update(user_id=result['user_id'],auth_version=result['binding'],mfa_version=result['version']);session.permanent=True
 pending=endpoints(app,mfa,binding,lambda uid:user(uid)['username'],finish)
 old_current=auth.current;old_login=auth.login
 def current():
  r=old_current()
  return r if r and mfa.valid_session(r['id'],session.get('mfa_version')) else None
 def login(name,password):
  key='password:'+digest(str(name).strip().lower());t=int(time.time())
  with mfa.tx() as c:limit=c.execute('SELECT * FROM security_mfa_limits WHERE user_id=? AND audience=?',(key,'commercial')).fetchone()
  if limit and limit['until_at']>t and limit['count']>=8:
   from werkzeug.exceptions import TooManyRequests
   raise TooManyRequests('Espera 15 minutos antes de volver a intentar')
  valid=old_login(name,password)
  if not valid:
   with mfa.tx() as c:
    r=c.execute('SELECT * FROM security_mfa_limits WHERE user_id=? AND audience=?',(key,'commercial')).fetchone();count=r['count']+1 if r and r['until_at']>t else 1
    c.execute('INSERT INTO security_mfa_limits VALUES(?,?,?,?) ON CONFLICT(user_id,audience) DO UPDATE SET count=excluded.count,until_at=excluded.until_at',(key,'commercial',count,r['until_at'] if r and r['until_at']>t else t+900))
   return False
  uid=session['user_id'];bound=session['auth_version'];session.clear();g.mfa_pending=mfa.begin(uid,bound)
  with mfa.tx() as c:c.execute('DELETE FROM security_mfa_limits WHERE user_id=? AND audience=?',(key,'commercial'))
  return True
 auth.current=current;auth.login=login
 @app.after_request
 def challenge(response):
  return pending(g.mfa_pending) if getattr(g,'mfa_pending',None) and response.status_code==200 else response
 app.extensions['mfa']=mfa

def personal(app,store,profile):
 from employee.service import now,stamp,iso
 cookie='inmo_hr_'+profile
 mfa=MFA(store.db,profile,os.environ['MFA_ENCRYPTION_KEY'],bool(store.url))
 def user(uid):
  with store.db() as c:r=c.execute('SELECT * FROM hr_users WHERE id=? AND enabled=1',(uid,)).fetchone()
  if not r or profile=='employee' and (not r['odoo_id'] or r['odoo_id']<=0) or profile=='admin' and r['role'] not in ('hr','accountant'):return None
  return dict(r)
 def binding(uid):
  r=user(uid)
  return digest('|'.join(str(r[k]) for k in ('id','password_hash','epoch','company','role','odoo_id'))) if r else None
 def finish(result,response):
  r=user(result['user_id']);token=secrets.token_hex(32);csrf=secrets.token_hex(32)
  with store.db(write=True) as c:
   c.execute('INSERT INTO hr_sessions VALUES(?,?,?,?,?)',(digest(token),r['id'],r['epoch'],(now()+timedelta(hours=8)).isoformat(),csrf))
   c.execute('INSERT INTO hr_session_audiences VALUES(?,?,?,?)',(digest(token),r['id'],profile,stamp()))
   c.execute('INSERT INTO security_mfa_sessions VALUES(?,?,?,?)',(digest(token),r['id'],profile,result['version']))
   app.extensions['workforce'].audit(c,r,'mfa_success',detail={'audience':profile})
  response.set_cookie(cookie,token,max_age=8*3600,secure=True,httponly=True,samesite='Strict')
 pending=endpoints(app,mfa,binding,lambda uid:user(uid)['username'],finish)
 public={'/','/health','/portal.js','/portal.css','/management.js','/management.css','/cloud_ui.js','/session/login','/mfa','/mfa.js','/mfa.css','/session/mfa/status','/session/mfa/verify'}
 @app.before_request
 def require_second_factor():
  if request.path in public:return
  token=request.cookies.get(cookie,'')
  with store.db() as c:r=c.execute('SELECT user_id,version FROM security_mfa_sessions WHERE token=? AND audience=?',(digest(token),profile)).fetchone()
  if not r or not mfa.valid_session(r['user_id'],r['version']):return jsonify(error='Completa la verificación en dos pasos'),401
 @app.after_request
 def challenge(response):
  if request.path!='/session/login' or response.status_code!=200:return response
  cookies=SimpleCookie()
  for header in response.headers.getlist('Set-Cookie'):cookies.load(header)
  token=cookies[cookie].value;hashed=digest(token)
  with store.db(write=True) as c:
   row=c.execute('SELECT user_id FROM hr_sessions WHERE token=?',(hashed,)).fetchone()
   if not row:raise PermissionError('Sesión de primer factor no verificable')
   uid=row['user_id'];c.execute('DELETE FROM hr_sessions WHERE token=?',(hashed,));c.execute('DELETE FROM hr_session_audiences WHERE token=?',(hashed,))
  result=pending(mfa.begin(uid,binding(uid)));result.delete_cookie(cookie,secure=True,httponly=True,samesite='Strict');return result
 app.extensions['mfa']=mfa
