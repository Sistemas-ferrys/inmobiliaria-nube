"""Railway edge must independently enforce office CIDRs for all service domains.
The header check below is additional defense, never a substitute for edge rules.
Public TCP proxies are prohibited. No X-Forwarded-For is used for authorization.
"""
import ipaddress,os
from urllib.parse import urlsplit
from flask import request,jsonify
from werkzeug.middleware.proxy_fix import ProxyFix
from .config import office_cidrs

def install(app,private=False):
 origin=urlsplit(os.environ['PUBLIC_ORIGIN'])
 if origin.scheme!='https' or not origin.netloc or origin.path not in ('','/'):raise ValueError('PUBLIC_ORIGIN necesita un origen HTTPS')
 networks=office_cidrs() if private else []
 # The old Docker/Caddy ProxyFix must not add another trusted proxy hop.
 if isinstance(app.wsgi_app,ProxyFix):app.wsgi_app=app.wsgi_app.app
 app.wsgi_app=ProxyFix(app.wsgi_app,x_for=0,x_proto=1,x_host=0)
 @app.before_request
 def perimeter():
  if request.path=='/health':return
  if private:
   from .public_assets import internal_request
   if internal_request():return
  if request.host!=origin.netloc or not request.is_secure:return jsonify(error='Origen HTTPS no autorizado'),403
  if private:
   if os.getenv('EDGE_IP_RULES_CONFIRMED','false')!='true':return jsonify(error='Acceso cerrado hasta verificar las reglas IP del perímetro Railway'),503
   try:ip=ipaddress.ip_address(request.headers.get('X-Real-IP',''))
   except ValueError:return jsonify(error='Origen no verificable'),403
   if not any(ip in n for n in networks):return jsonify(error='Acceso exclusivo de la oficina'),403
 @app.after_request
 def headers(r):
  r.headers['Strict-Transport-Security']='max-age=31536000';r.headers['X-Content-Type-Options']='nosniff';r.headers['Cache-Control']='no-store';return r
