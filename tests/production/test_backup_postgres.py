import os,sys,json,shutil
from pathlib import Path
from unittest.mock import patch
import pytest
from cryptography.fernet import Fernet

@pytest.mark.skipif(not os.getenv('TEST_POSTGRES_BIN'),reason='Real PostgreSQL binaries required')
def test_backup_encrypted_verified_restore_refuses_existing_data(tmp_path):
 import psycopg
 sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
 from test_postgres_security import PostgreSQLSecurity as PG
 from ops.backup import create,restore
 PG.setUpClass()
 try:
  urls={}
  for name in ('commercial_backup_test','hr_backup_test','empty_restore'):
   PG.command('createdb','-h','127.0.0.1','-p',PG.port,name);urls[name]=PG.owner_url.rsplit('/',1)[0]+'/'+name
  for name in ('commercial_backup_test','hr_backup_test'):
   with psycopg.connect(urls[name]) as c:c.execute('CREATE TABLE kept(id TEXT PRIMARY KEY,detail TEXT)');c.execute("INSERT INTO kept VALUES('retained','synthetic-original')")
  env={'COMMERCIAL_OWNER_URL':urls['commercial_backup_test'],'PERSONAL_OWNER_URL':urls['hr_backup_test'],'BACKUP_KEY':Fernet.generate_key().decode(),'PATH':os.environ['TEST_POSTGRES_BIN']+os.pathsep+os.environ['PATH']}
  with patch.dict(os.environ,env):
   backup=create(tmp_path/'backups');assert backup['databases_verified_by_restore']
   assert restore(backup['archive'],'commercial',urls['empty_restore'],True)['ok']
   with pytest.raises(ValueError,match='no vacío'):restore(backup['archive'],'commercial',urls['empty_restore'],True)
   data=Path(backup['archive']).read_bytes();assert b'synthetic-original' not in data
   damaged=tmp_path/'damaged.ppbackup';damaged.write_bytes(data[:-30]+b'bad')
   PG.command('createdb','-h','127.0.0.1','-p',PG.port,'other_empty')
   with pytest.raises(Exception):restore(damaged,'personal',PG.owner_url.rsplit('/',1)[0]+'/other_empty',True)
 finally:PG.tearDownClass()
