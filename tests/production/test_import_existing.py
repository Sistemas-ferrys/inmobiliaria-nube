"""Representative encrypted Windows-export format + actual PostgreSQL restore.
This does not claim that Windows Docker discovery or Railway SSH was executed.
"""
import os,sys,json,zipfile,subprocess,hashlib,tarfile
from pathlib import Path
from unittest.mock import patch
import pytest
from cryptography.fernet import Fernet

@pytest.mark.skipif(not os.getenv('TEST_POSTGRES_BIN'),reason='Real PostgreSQL binaries required')
def test_source_export_import_retains_original_rows_configs_and_private_seeds(tmp_path,monkeypatch):
 import psycopg
 monkeypatch.setenv('PATH',os.environ['TEST_POSTGRES_BIN']+os.pathsep+os.environ['PATH'])
 sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
 from test_postgres_security import PostgreSQLSecurity as PG
 from ops.backup import run
 from ops.import_existing import inspect_bundle,verify_records
 from ops.migration_seeds import prepare
 from cloud.backup_crypto import encrypt,decrypt
 from updater.engine import safe_extract
 PG.setUpClass()
 try:
  bundle=tmp_path/'bundle';bundle.mkdir();inventory={'groups':[]};before={};urls={}
  for group,service in [('commercial','db'),('personal','hr-db')]:
   source='original_'+group;target='target_'+group
   for name in (source,target):PG.command('createdb','-h','127.0.0.1','-p',PG.port,name)
   url=PG.owner_url.rsplit('/',1)[0]+'/'+source;urls[group]=PG.owner_url.rsplit('/',1)[0]+'/'+target
   with zipfile.ZipFile(Path(__file__).resolve().parents[1]/'fixtures/fase6_current_schema.zip') as a:raw=a.read('commercial.sql' if group=='commercial' else 'employee.sql')
   subprocess.run([str(Path(os.environ['TEST_POSTGRES_BIN'])/'psql'),'-h','127.0.0.1','-p',str(PG.port),'-U',PG.owner,'-d',source,'-v','ON_ERROR_STOP=1'],input=raw,check=True,capture_output=True,env={**os.environ,'PGPASSWORD':PG.owner_password})
   with psycopg.connect(url) as c:
    if group=='commercial':c.execute("INSERT INTO auth_users VALUES('kept','armando','SYNTHETIC_HASH','admin','[24,26,27,28,29,30,31,50]',1)")
    else:c.execute("INSERT INTO hr_users VALUES('kept',24,'kept','SYNTHETIC_HASH','Retained employee','employee',NULL,1,123,'epoch',0)")
    tables={}
    for (table,) in c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename").fetchall():
     cols=[r[0] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position",(table,))]
     from psycopg import sql
     hashes=[hashlib.sha256(r[0].encode()).hexdigest() for r in c.execute(sql.SQL('SELECT row_to_json(t)::text FROM {} t').format(sql.Identifier(table)))]
     tables[table]={'columns':cols,'rows':hashes}
   project='previous-'+group;before[project+'/'+service]=tables;inventory['groups'].append({'project':project,'services':{service:{'environment':[]}}})
   dump=bundle/(hashlib.sha256((project+service).encode()).hexdigest()[:12]+'.dump');run('pg_dump',url,'--format=custom','--no-owner','--no-acl','--file='+str(dump))
  (bundle/'inventory.private.json').write_text(json.dumps(inventory));(bundle/'rows.private.json').write_text(json.dumps(before))
  (bundle/'SHA256.json').write_text(json.dumps({p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in bundle.iterdir()}))
  tar=tmp_path/'payload.tar'
  with tarfile.open(tar,'w') as t:
   for p in bundle.iterdir():t.add(p,arcname=p.name)
  with patch.dict(os.environ,{'BACKUP_KEY':Fernet.generate_key().decode()}):
   encrypted=tmp_path/'windows.ppbackup';encrypt(tar,encrypted);restored=tmp_path/'roundtrip.tar';decrypt(encrypted,restored)
  copied=tmp_path/'copied';safe_extract(restored,copied);databases,envs=inspect_bundle(copied)
  for group,(dump,expected) in databases.items():
   run('pg_restore',urls[group],'--no-owner','--no-acl','--single-transaction','--exit-on-error','-d','target_'+group,dump);verify_records(urls[group],expected)
  with psycopg.connect(urls['commercial']) as c:assert c.execute("SELECT username,password_hash FROM auth_users WHERE id='kept'").fetchone()==('armando','SYNTHETIC_HASH')
  with psycopg.connect(urls['personal']) as c:assert c.execute("SELECT odoo_id,password_hash FROM hr_users WHERE id='kept'").fetchone()==(123,'SYNTHETIC_HASH')
 finally:PG.tearDownClass()
