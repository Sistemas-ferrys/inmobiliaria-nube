"""Runtime role readiness; does not initialize schema or call providers."""
import os
from .migrate import VERSION

def check():
 import psycopg
 hr=os.environ['SERVICE_KIND'] in ('personal','personal-admin','hr-sync','hr-review')
 url=os.environ['HR_DATABASE_URL' if hr else 'DATABASE_URL']
 with psycopg.connect(url,connect_timeout=10) as c:
  if c.execute('SELECT rolsuper FROM pg_roles WHERE rolname=current_user').fetchone()[0]:raise ValueError('Los servicios no deben usar el superusuario de mantenimiento')
  table='hr_version' if hr else 'schema_versions'
  if not c.execute('SELECT 1 FROM '+table+' WHERE version=%s',(VERSION,)).fetchone():raise ValueError('Migración production-1.0 pendiente')
 return True
if __name__=='__main__':check();print('Esquema compatible; sin escrituras ni consultas externas')
