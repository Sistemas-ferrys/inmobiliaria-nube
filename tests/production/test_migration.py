import json,os,sys,zipfile,subprocess
from pathlib import Path
from unittest.mock import patch
import pytest
from cryptography.fernet import Fernet
from werkzeug.security import generate_password_hash

@pytest.mark.skipif(not os.getenv('TEST_POSTGRES_BIN'),reason='Real PostgreSQL binaries required')
def test_production_migration_twice_retains_users_passwords_eight_companies_and_events(tmp_path):
 import psycopg
 sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
 from test_postgres_security import PostgreSQLSecurity as PG
 from deploy.migrate import main
 PG.setUpClass()
 try:
  urls={}
  for group in ('commercial','personal'):
   name='prod_'+group;PG.command('createdb','-h','127.0.0.1','-p',PG.port,name);urls[group]=PG.owner_url.rsplit('/',1)[0]+'/'+name
   with zipfile.ZipFile(Path(__file__).resolve().parents[1]/'fixtures/fase6_current_schema.zip') as archive:raw=archive.read('commercial.sql' if group=='commercial' else 'employee.sql')
   subprocess.run([str(Path(os.environ['TEST_POSTGRES_BIN'])/'psql'),'-h','127.0.0.1','-p',str(PG.port),'-U',PG.owner,'-d',name,'-v','ON_ERROR_STOP=1'],env={**os.environ,'PGPASSWORD':PG.owner_password},input=raw,check=True,capture_output=True)
  hashed=generate_password_hash('Synthetic-preserved-password!')
  with psycopg.connect(urls['commercial']) as c:
   c.execute("INSERT INTO auth_users VALUES('kept','admin',%s,'admin','[24,26,27,28,29,30,31,50]',1)",(hashed,))
   for company in (24,26,27,28,29,30,31,50):c.execute("INSERT INTO v3_companies VALUES(%s,'Retained','verified')",(company,))
   c.execute("INSERT INTO campaigns VALUES('history','History','sender',24,'2026-01-01','draft','{}',NULL)")
  with psycopg.connect(urls['personal']) as c:
   c.execute("INSERT INTO hr_users VALUES('kept-hr',24,'armando',%s,'Technical retained admin','hr',NULL,1,NULL,'retained-epoch',0)",(hashed,))
   c.execute("INSERT INTO hr_events VALUES('kept-event',24,'kept-hr','kept-hr','entry','2026-11-23T08:00:00Z','Europe/Madrid',1,'key-kept')")
  env={'COMMERCIAL_OWNER_URL':urls['commercial'],'PERSONAL_OWNER_URL':urls['personal'],'PG_INGRESS_PASSWORD':'SyntheticIngressPassword000000000000','PG_RECEIVER_PASSWORD':'SyntheticReceiverPassword00000000000','PG_ADMIN_PASSWORD':'SyntheticAdminPassword00000000000000','PG_PRIVATE_PASSWORD':'SyntheticPrivatePassword000000000000','HR_APP_PASSWORD':'SyntheticHRPassword00000000000000000','MIGRATION_AUTHORIZED':'true','BACKUP_DIR':str(tmp_path/'backups'),'BACKUP_KEY':Fernet.generate_key().decode(),'PATH':os.environ['TEST_POSTGRES_BIN']+os.pathsep+os.environ['PATH']}
  with patch.dict(os.environ,env):main();main()
  with psycopg.connect(urls['commercial']) as c:
   assert c.execute("SELECT password_hash FROM auth_users WHERE id='kept'").fetchone()[0]==hashed
   assert c.execute('SELECT count(*) FROM v3_companies').fetchone()[0]==8
   assert c.execute('SELECT count(*) FROM campaigns').fetchone()[0]==1
   assert c.execute("SELECT count(*) FROM schema_versions WHERE version='production-1.0'").fetchone()[0]==1
  with psycopg.connect(urls['personal']) as c:
   assert c.execute("SELECT password_hash FROM hr_users WHERE id='kept-hr'").fetchone()[0]==hashed
   assert c.execute('SELECT count(*) FROM hr_events').fetchone()[0]==1
  # Runtime role cannot use superuser powers or obtain MFA secrets from the worker.
  for kind,role,pw in [('commercial','patrimonio_private',env['PG_PRIVATE_PASSWORD']),('personal','hr_app',env['HR_APP_PASSWORD'])]:
   url=f'postgresql://{role}:{pw}@127.0.0.1:{PG.port}/prod_{kind}'
   with psycopg.connect(url) as c:
    assert not c.execute('SELECT rolsuper FROM pg_roles WHERE rolname=current_user').fetchone()[0]
    if kind=='personal':
     import pyotp
     from employee.storage import Storage
     from security.mfa import MFA
     m=MFA(Storage(url=url).db,'admin',Fernet.generate_key().decode(),True)
     token=m.begin('kept-hr','binding');status=m.status(token,lambda u:'binding',lambda u:'Retained admin')
     assert m.confirm(token,pyotp.TOTP(status['secret']).now(),lambda u:'binding')['ok']
    if kind=='commercial':
     with pytest.raises(psycopg.errors.InsufficientPrivilege):
      with c.transaction():c.execute('SELECT * FROM security_mfa_factors')
 finally:PG.tearDownClass()
