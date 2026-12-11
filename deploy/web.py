import os
from .config import defaults,materialize_config
from .boundary import install

def create_app():
 defaults();kind=os.environ['SERVICE_KIND'];materialize_config()
 if kind=='admin':
  os.environ['DEPLOYMENT_ROLE']='cloud';os.environ['IS_ADMIN_PANEL']='true'
  from cloud.app import app,store,auth
  from security.web import commercial
  commercial(app,store,auth);app.config['SESSION_COOKIE_NAME']='__Host-inmo_commercial';app.config['SESSION_COOKIE_SAMESITE']='Strict';install(app,private=True)
 elif kind in ('personal','personal-admin'):
  from employee.app import create_app as personal
  os.environ['HR_PUBLIC_ACCESS_AUTHORIZED']='true'
  app=personal(profile='employee' if kind=='personal' else 'admin');install(app,private=kind=='personal-admin')
 elif kind=='ingress':
  os.environ['DEPLOYMENT_ROLE']='cloud'
  from cloud.ingress import create_app as ingress
  app=ingress();install(app)
  from .public_assets import install as assets
  assets(app)
 else:raise ValueError('Servicio web inválido')
 # A live HTTP process is not sufficient: check its actual database dependency.
 from flask import jsonify
 def health():
  try:
   storage=store if kind=='admin' else app.extensions['workforce'].s if kind in ('personal','personal-admin') else app.extensions['store']
   with storage.db() as c:c.execute('SELECT 1').fetchone()
   return jsonify(ok=True,service=kind,version='production-1.0',postgres='reachable',integrations_verified=False,simulation=os.getenv('SIMULATION_MODE')=='true')
  except Exception:return jsonify(ok=False,service=kind,postgres='unavailable'),503
 app.view_functions['health']=health
 return app
