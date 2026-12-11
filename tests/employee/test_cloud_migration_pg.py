import os,sys,zipfile,subprocess
from pathlib import Path
from unittest.mock import patch
import pytest
from werkzeug.security import generate_password_hash

@pytest.mark.skipif(not os.getenv('TEST_POSTGRES_BIN'),reason='Real PostgreSQL binaries required')
def test_previous_schema_repeated_cloud_migration_preserves_passwords_events_and_grants(tmp_path):
 import psycopg
 sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
 from test_postgres_security import PostgreSQLSecurity as PG
 from employee.bootstrap import main
 from employee.app import create_app
 from employee.storage import Storage
 PG.setUpClass()
 try:
  PG.command('createdb','-h','127.0.0.1','-p',PG.port,'cloud_previous_hr');owner=PG.owner_url.rsplit('/',1)[0]+'/cloud_previous_hr'
  with zipfile.ZipFile(Path(__file__).resolve().parents[1]/'fixtures/fase6_current_schema.zip') as archive:raw=archive.read('employee.sql')
  subprocess.run([str(Path(os.environ['TEST_POSTGRES_BIN'])/'psql'),'-h','127.0.0.1','-p',str(PG.port),'-U',PG.owner,'-d','cloud_previous_hr','-v','ON_ERROR_STOP=1'],env={**os.environ,'PGPASSWORD':PG.owner_password},input=raw,check=True,capture_output=True)
  hashed=generate_password_hash('Synthetic-preserved-password!')
  with psycopg.connect(owner) as c:
   c.execute("INSERT INTO hr_users VALUES('kept',24,'kept',%s,'Synthetic retained employee','employee',NULL,1,123,'epoch-retained',0)",(hashed,))
   c.execute("INSERT INTO hr_events VALUES('original',24,'kept','kept','entry','2026-11-23T08:00:00Z','Europe/Madrid',1,'key-kept')")
  password='SyntheticOnlyHRDatabasePassword0123456789'
  with patch.dict(os.environ,{'HR_DATABASE_URL':owner,'HR_APP_PASSWORD':password}):main();main()
  url=f'postgresql://hr_app:{password}@127.0.0.1:{PG.port}/cloud_previous_hr'
  with psycopg.connect(url) as c:
   assert c.execute("SELECT password_hash FROM hr_users WHERE id='kept'").fetchone()[0]==hashed
   assert c.execute('SELECT count(*) FROM hr_events').fetchone()[0]==1
   assert c.execute("SELECT count(*) FROM hr_version WHERE version='8-personal-cloud'").fetchone()[0]==1
   c.execute("INSERT INTO hr_session_audiences VALUES('token-test','kept','employee','2026-12-09T00:00:00Z')")
   with pytest.raises(psycopg.errors.InsufficientPrivilege):
    with c.transaction():c.execute('DELETE FROM hr_events')
  with patch.dict(os.environ,{'HR_AUDIT_KEY':'Synthetic-preserved-audit-key-1234567','HR_COOKIE_SECURE':'false','HR_SIMULATION':'true'}):app=create_app(Storage(url=url),profile='employee')
  client=app.test_client();assert client.post('/session/login',json={'username':'kept','password':'Synthetic-preserved-password!'}).status_code==200
  assert client.get('/employee/me/summary').status_code==200
 finally:PG.tearDownClass()
