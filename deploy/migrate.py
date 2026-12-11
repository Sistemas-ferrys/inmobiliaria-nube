"""Maintenance service only. Back up existing installations before this command."""
import json,os,tempfile
from pathlib import Path
from contextlib import contextmanager
from .config import materialize_config
VERSION='production-1.0'
@contextmanager
def environment(values):
 old=dict(os.environ)
 try:os.environ.update(values);yield
 finally:os.environ.clear();os.environ.update(old)

def main():
 import psycopg
 from cloud.db_bootstrap import main as commercial
 from employee.bootstrap import main as employee
 if os.getenv('MIGRATION_AUTHORIZED','false')!='true':raise PermissionError('Autoriza la migración de este destino y realiza respaldo primero')
 from ops.backup import create
 result=create()
 if not result.get('databases_verified_by_restore'):raise ValueError('Respaldo imprescindible sin verificar')
 with tempfile.TemporaryDirectory() as d:
  cfg=Path(d)/'connections.json';cfg.write_text(json.dumps({'companies':[24,26,27,28,29,30,31,50],'public_url':os.getenv('PUBLIC_ORIGIN','https://pending.invalid'),'senders':[],'inboxes':[]}))
  with environment({'DATABASE_URL':os.environ['COMMERCIAL_OWNER_URL'],'DEPLOYMENT_ROLE':'migration','APP_SCHEMA_MANAGED':'false','CONNECTIONS_FILE':str(cfg),'DATA_DIR':d}):commercial()
  with environment({'HR_DATABASE_URL':os.environ['PERSONAL_OWNER_URL']}):employee()
 with psycopg.connect(os.environ['COMMERCIAL_OWNER_URL']) as c:
  rows=c.execute("SELECT key,value FROM settings WHERE key='ai' OR key LIKE 'ai_company:%%'").fetchall()
  for setting,value in rows:
   data=json.loads(value)
   if data.get('provider') and data.get('provider')!='gemini' or data.get('fallback') not in (None,'none'):
    previous='migration:previous_'+setting
    c.execute("INSERT INTO settings(key,value) VALUES(%s,%s) ON CONFLICT DO NOTHING",(previous,value))
    cfg={**data,'provider':'gemini','model':os.getenv('AI_MODEL','pending-configuration'),'fallback':'none','fallback_model':''}
    c.execute("UPDATE settings SET value=%s WHERE key=%s",(json.dumps(cfg),setting))
 for name,query in [('COMMERCIAL_OWNER_URL',"INSERT INTO schema_versions(version,installed) VALUES(%s,CURRENT_TIMESTAMP::text) ON CONFLICT DO NOTHING"),('PERSONAL_OWNER_URL',"INSERT INTO hr_version(version) VALUES(%s) ON CONFLICT DO NOTHING")]:
  with psycopg.connect(os.environ[name]) as c:c.execute(query,(VERSION,))
 print(json.dumps({'ok':True,'version':VERSION,'external_writes':False,'messages_sent':False}))
if __name__=='__main__':main()
