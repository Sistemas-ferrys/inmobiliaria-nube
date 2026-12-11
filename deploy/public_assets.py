"""Minimal public facade for existing published dossiers and token documents.
No administrative route, cookie or redirect is forwarded. Only a fixed private
Railway hostname is accepted; the upstream independently checks the secret/path.
"""
import hmac,os,re,http.client
from urllib.parse import urlsplit
from flask import request,Response,jsonify
PATH=re.compile(r'^/(?:d|f|media)/[A-Za-z0-9_.-]{1,140}$|^/dossier\.css$')
def permitted(path):return bool(PATH.fullmatch(path)) and '..' not in path

def internal_request():
 secret=os.getenv('PUBLIC_ASSET_SECRET','')
 return bool(len(secret)>=32 and request.method=='GET' and permitted(request.path) and hmac.compare_digest(request.headers.get('X-Inmo-Asset-Secret',''),secret))
def install(app):
 @app.get('/d/<slug>')
 @app.get('/f/<slug>')
 @app.get('/media/<slug>')
 @app.get('/dossier.css')
 def asset(slug=None):
  if not permitted(request.path):return '',404
  host=os.getenv('ASSET_BACKEND_HOST','');secret=os.getenv('PUBLIC_ASSET_SECRET','')
  if not re.fullmatch(r'[A-Za-z0-9-]+\.railway\.internal',host) or len(secret)<32:return jsonify(error='Contenido público pendiente de configuración'),503
  c=http.client.HTTPConnection(host,int(os.getenv('ASSET_BACKEND_PORT','8080')),timeout=15)
  try:
   c.request('GET',request.path,headers={'X-Inmo-Asset-Secret':secret});r=c.getresponse();data=r.read(22_000_001)
   if len(data)>22_000_000:return '',413
   if r.status not in (200,404,410):return '',503
   return Response(data,status=r.status,content_type=r.getheader('Content-Type','application/octet-stream'))
  except (OSError,http.client.HTTPException):return jsonify(error='Contenido temporalmente no disponible'),503
  finally:c.close()
