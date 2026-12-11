"""Actual previous schema + PostgreSQL; Docker transport deliberately substituted.
This is NOT a Windows/Docker Desktop end-to-end certification.
"""
import hashlib,json,os,shutil,socket,subprocess,tempfile,unittest,sys,zipfile
from pathlib import Path
from unittest.mock import patch
from updater.engine import run,digest,verify_preserved,UpdateError,decrypt_file,safe_extract
BIN=Path(os.getenv('TEST_POSTGRES_BIN','/missing'))
ROOT=Path(__file__).resolve().parents[2]
FIXTURE=ROOT/'tests/fixtures/v2_reference.zip'

class FilesBackend:
 def __init__(self):self.paused=False;self.resumed=False;self.rolled=False;self.fail=''
 def inspect(self,target):return {'project':'synthetic','safe_services':{'db':{'running':True}},'running':['worker']}
 def preflight(self,i):
  if self.fail=='preflight':raise UpdateError('Prueba de incompatibilidad')
 def check_space(self,*a):pass
 def pause(self,i):self.paused=True
 def snapshot(self,i,columns=None):return {'db':{'synthetic':{'columns':['id'],'rows':['hash-old-user']}}}
 def backup(self,i,folder):
  (folder/'db.dump').write_bytes(b'synthetic-dump')
  return {'restored_and_verified':self.fail!='backup'}
 def migrate(self,i,target):
  if self.fail=='migration':raise UpdateError('Migración de prueba rechazada')
 def validate(self,*a):
  if self.fail=='validate':raise UpdateError('Salud de prueba rechazada')
 def migrations(self,i):return ['synthetic']
 def connections(self,i):return {'live_checked':False,'synthetic':True}
 def resume(self,i,r):self.resumed=True;self.paused=False
 def rollback(self,i,r):self.rolled=True;self.paused=False

def package(root):
 source=root/'release';target=root/'installed';source.mkdir();target.mkdir()
 (target/'compose.local.yaml').write_text('original overlay')
 (target/'compose.acceso.yaml').write_text('original network')
 (target/'.env.local.private').write_text('SECRET=synthetic-never-print\n')
 (target/'connections.local.private.json').write_text('{"companies":[24,26,27,28,29,30,31,50],"secret":"synthetic","mail":"retained@example.test","telegram":"retained-bot","whatsapp":"disabled-retained"}')
 (target/'main.py').write_text('old version')
 (source/'main.py').write_text('new version')
 (source/'new.py').write_text('new module')
 (source/'compose.v3.yaml').write_text('new overlay')
 (source/'.env.v3.example').write_text('V3_ENABLED=true\n')
 names=['main.py','new.py','compose.v3.yaml','.env.v3.example']
 (source/'V3_RELEASE.json').write_text(json.dumps({'version':'3.0.0','files':{n:digest(source/n) for n in names},'compatible_baselines':{'main.py':[digest(target/'main.py')]}}))
 return source,target

class UpgradeOrchestrator(unittest.TestCase):
 def test_preflight_failure_has_no_filesystem_mutation(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);s,t=package(root);b=FilesBackend();b.fail='preflight'
   with self.assertRaises(UpdateError):run(s,t,b,apply=True)
   self.assertEqual((t/'main.py').read_text(),'old version');self.assertFalse(b.paused)
   self.assertFalse((root/'Respaldos_Inmobiliaria_Nube').exists())
 def test_backup_not_restoreable_blocks_copy_and_resumes(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);s,t=package(root);b=FilesBackend();b.fail='backup';r=run(s,t,b,apply=True)
   self.assertFalse(r['success']);self.assertTrue(b.resumed);self.assertFalse((t/'new.py').exists())
   self.assertEqual((t/'main.py').read_text(),'old version')
 def test_success_preserves_private_config_and_network_with_encrypted_backup(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);s,t=package(root);before={n:digest(t/n) for n in ['.env.local.private','connections.local.private.json','compose.local.yaml','compose.acceso.yaml']}
   b=FilesBackend();r=run(s,t,b,apply=True);self.assertTrue(r['success'],r)
   self.assertEqual((t/'main.py').read_text(),'new version')
   self.assertEqual(before,{n:digest(t/n) for n in before})
   backup=Path(r['backup']);self.assertFalse(any(backup.glob('*.tar.gz')))
   self.assertNotIn(b'synthetic-never-print',(backup/'respaldo.ppbackup').read_bytes())
   self.assertNotIn('synthetic-never-print',(backup/'INFORME.json').read_text())
   decrypt_file(backup/'respaldo.ppbackup',root/'decoded.tar', (backup/'recovery.key').read_text())
   safe_extract(root/'decoded.tar',root/'decoded');self.assertTrue((root/'decoded'/'db.dump').is_file())
   # Re-running is non-destructive and new defaults are not reset.
   (t/'.env.v3').write_text('V3_ENABLED=false\n')
   again=run(s,t,FilesBackend(),apply=True);self.assertTrue(again['success']);self.assertEqual((t/'.env.v3').read_text(),'V3_ENABLED=false\n')
 def test_failures_restore_old_code_without_dropping_database(self):
  for failure in ('migration','validate'):
   with self.subTest(failure=failure),tempfile.TemporaryDirectory() as d:
    s,t=package(Path(d));b=FilesBackend();b.fail=failure;r=run(s,t,b,apply=True)
    self.assertFalse(r['success']);self.assertTrue(r['code_rollback_verified']);self.assertTrue(b.rolled)
    self.assertEqual((t/'main.py').read_text(),'old version');self.assertFalse((t/'new.py').exists())
 def test_manifest_corruption_or_link_rejected(self):
  with tempfile.TemporaryDirectory() as d:
   s,t=package(Path(d));(s/'main.py').write_text('tampered')
   with self.assertRaises(UpdateError):run(s,t,FilesBackend(),apply=True)
  with tempfile.TemporaryDirectory() as d:
   s,t=package(Path(d));(t/'main.py').unlink();(t/'main.py').symlink_to(s/'main.py')
   with self.assertRaises(UpdateError):run(s,t,FilesBackend(),apply=True)
 def test_unknown_installed_patch_is_not_overwritten(self):
  with tempfile.TemporaryDirectory() as d:
   s,t=package(Path(d));(t/'main.py').write_text('unknown custom patch')
   with self.assertRaises(UpdateError):run(s,t,FilesBackend(),apply=True)
   self.assertEqual((t/'main.py').read_text(),'unknown custom patch')
 def test_row_loss_rejected(self):
  with self.assertRaises(UpdateError):verify_preserved({'x':{'users':{'rows':['a','b']}}},{'x':{'users':{'rows':['a']}}})

@unittest.skipUnless((BIN/'postgres').is_file() and FIXTURE.is_file(),'Requires PostgreSQL and recovered V2 fixture')
class RepresentativePostgreSQLUpgrade(unittest.TestCase):
 @classmethod
 def command(cls,name,*args):
  return subprocess.run([str(BIN/name),*map(str,args)],check=True,capture_output=True,text=True,timeout=120)
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory(prefix='v3-upgrade-pg-');cls.root=Path(cls.tmp.name);cls.cluster=cls.root/'pg'
  with socket.socket() as sock:sock.bind(('127.0.0.1',0));cls.port=sock.getsockname()[1]
  cls.command('initdb','-D',cls.cluster,'--auth=trust','--no-locale','-E','UTF8')
  cls.command('pg_ctl','-D',cls.cluster,'-l',cls.root/'pg.log','-o',f"-h 127.0.0.1 -p {cls.port} -c unix_socket_directories=''",'-w','start')
 @classmethod
 def tearDownClass(cls):
  try:cls.command('pg_ctl','-D',cls.cluster,'-m','immediate','-w','stop')
  finally:cls.tmp.cleanup()
 def test_real_v2_schema_data_dump_restore_update_and_rollback(self):
  import psycopg
  from cloud.core import Store
  from cloud.runtime import Runtime
  cls=type(self);db='previous_v2';cls.command('createdb','-h','127.0.0.1','-p',cls.port,db)
  url=f'postgresql://127.0.0.1:{cls.port}/{db}'
  from werkzeug.security import generate_password_hash
  previous_hash=generate_password_hash('synthetic-existing-password-2026')
  with psycopg.connect(url) as c:
   with zipfile.ZipFile(FIXTURE) as archive:c.execute(archive.read('migrations/001_schema.sql').decode())
   c.execute("INSERT INTO auth_users VALUES('existing-user','existing-admin',%s,'admin','[24,26,27,28,29,30,31,50]',1)",(previous_hash,))
   c.execute("INSERT INTO campaigns VALUES('old-campaign','Campaign history','old-sender',24,'2026-01-01','draft','{}',NULL)")
   c.execute("INSERT INTO threads VALUES('old-thread','old-sender','34600111222',24,'human',0)")
   c.execute("INSERT INTO settings VALUES('private_connections',%s)",(json.dumps({'companies':[24,26,27,28,29,30,31,50],'public_url':'https://synthetic.example.test','senders':[],'inboxes':[]}),))
   c.execute("INSERT INTO events VALUES('old-event','old-thread','message','{}','done','2026-01-01')")
  def snap(columns=None,database=db):
   with psycopg.connect(url.replace('/'+db,'/'+database)) as c:
    c.execute("SET timezone='UTC'")
    if columns:specs={t:e['columns'] for t,e in columns['db'].items()}
    else:
     specs={}
     for table,column in c.execute("SELECT table_name,column_name FROM information_schema.columns WHERE table_schema='public' ORDER BY table_name,ordinal_position"):specs.setdefault(table,[]).append(column)
    result={}
    for table,names in specs.items():
     rows=c.execute('SELECT row_to_json(x)::text FROM (SELECT '+','.join('"'+n+'"' for n in names)+' FROM "'+table+'") x').fetchall()
     result[table]={'columns':names,'rows':[hashlib.sha256(r[0].encode()).hexdigest() for r in rows]}
    return {'db':result}
  original=snap()
  class PgBackend(FilesBackend):
   def snapshot(self,i,columns=None):return snap(columns)
   def backup(self,i,folder):
    dump=folder/'real.dump';cls.command('pg_dump','-h','127.0.0.1','-p',cls.port,'-d',db,'-Fc','--no-owner','--no-privileges','-f',dump)
    check='verified_restore';cls.command('createdb','-h','127.0.0.1','-p',cls.port,check)
    try:
     cls.command('pg_restore','-h','127.0.0.1','-p',cls.port,'-d',check,'--exit-on-error','--no-owner','--no-privileges',dump)
     verify_preserved(original,snap(original,check));verify_preserved(snap(original,check),original)
    finally:cls.command('dropdb','-h','127.0.0.1','-p',cls.port,check)
    return {'restored_and_verified':True}
   def migrate(self,i,target):
    environment={**os.environ,'PYTHONPATH':str(target),'DATABASE_URL':url,'APP_SCHEMA_MANAGED':'false','DATA_DIR':str(cls.root/'data'),'DEPLOYMENT_ROLE':'migration','V3_ENABLED':'true','REQUIRE_POSTGRES':'true','SIMULATION_MODE':'true'}
    result=subprocess.run([sys.executable,'-c','from cloud.core import Store; from cloud.runtime import Runtime; from pathlib import Path; Runtime(Store(Path("unused.sqlite")))'],env=environment,cwd=target,capture_output=True,timeout=30)
    
    if result.returncode:print('SYNTHETIC_MIGRATION_ERROR',result.stderr)
    assert result.returncode==0, 'Actual updated application migration failed'
   def validate(self,inventory,target,running):
    environment={**os.environ,'PYTHONPATH':str(target),'DATABASE_URL':url,'APP_SCHEMA_MANAGED':'true','DATA_DIR':str(cls.root/'data'),'DEPLOYMENT_ROLE':'legacy','REQUIRE_POSTGRES':'true','SIMULATION_MODE':'true','PANEL_PASSWORD':'synthetic-upgrade-password','ALLOW_BASIC_AUTH':'false','AUTHORIZED_COMPANY_IDS':'24,26,27,28,29,30,31,50','SESSION_SECRET':'synthetic-preserved-session-secret-1234567890'}
    result=subprocess.run([sys.executable,'-c','from cloud.app import app; client=app.test_client(); assert client.get("/health").status_code==200; result=client.post("/session/login",json={"username":"existing-admin","password":"synthetic-existing-password-2026"},headers={"X-Panel-Request":"1"},base_url="https://localhost"); assert result.status_code==200; assert client.get("/api/me",base_url="https://localhost").json["companies"]==[24,26,27,28,29,30,31,50]'],env=environment,cwd=target,capture_output=True,timeout=30)
    
    if result.returncode:print('SYNTHETIC_HEALTH_ERROR',result.stderr)
    assert result.returncode==0, 'Actual updated Flask application health failed'
    with psycopg.connect(url) as c:
     assert c.execute('SELECT count(*) FROM v3_companies').fetchone()[0]==8
     assert c.execute("SELECT password_hash FROM auth_users WHERE id='existing-user'").fetchone()[0]==previous_hash
     assert c.execute("SELECT control FROM threads WHERE id='old-thread'").fetchone()[0]=='human'
  s,t=package(cls.root)
  with zipfile.ZipFile(FIXTURE) as archive:archive.extractall(t)
  # Upgrade actual recovered application modules, not a fresh V3 installation.
  for name in ('cloud','employee','security','deploy'):
   shutil.copytree(ROOT/name,s/name,ignore=shutil.ignore_patterns('__pycache__'),dirs_exist_ok=True)
  release=json.loads((s/'V3_RELEASE.json').read_text())
  for p in s.rglob('*'):
   if p.is_file() and p.name!='V3_RELEASE.json':
    rel=p.relative_to(s).as_posix();release['files'][rel]=digest(p)
    if (t/rel).is_file():release.setdefault('compatible_baselines',{})[rel]=[digest(t/rel)]
  (s/'V3_RELEASE.json').write_text(json.dumps(release))
  b=PgBackend();r=run(s,t,b,apply=True);self.assertTrue(r['success'],r);verify_preserved(original,snap(original))
  # Second run applies idempotent schema, then deliberately fails health and recovers code.
  original=snap();b.fail='validate'
  def fail(*a):raise UpdateError('Representative forced post-upgrade failure')
  b.validate=fail;r=run(s,t,b,apply=True)
  self.assertFalse(r['success']);self.assertTrue(r['code_rollback_verified'],r);verify_preserved(original,snap(original))
 def test_independent_hr_v2_retains_clock_events_requests_and_login(self):
  import psycopg
  from werkzeug.security import generate_password_hash
  cls=type(self);name='previous_hr';cls.command('createdb','-h','127.0.0.1','-p',cls.port,name);url=f'postgresql://127.0.0.1:{cls.port}/{name}'
  previous_hash=generate_password_hash('synthetic-existing-password-2026')
  with psycopg.connect(url) as c:
   with zipfile.ZipFile(FIXTURE) as z:c.execute(z.read('employee/schema.sql').decode())
   c.execute("INSERT INTO hr_users VALUES('employee-old',24,'employee-old',%s,'Synthetic employee','employee',NULL,1,42,'epoch-preserved',0)",(previous_hash,))
   for key,kind,hour in [('entry-old','entry','08'),('exit-old','exit','16')]:c.execute("INSERT INTO hr_events VALUES(%s,24,'employee-old','employee-old',%s,%s,'Europe/Madrid',1,%s)",(key,kind,'2026-11-23T'+hour+':00:00+00:00',key))
   c.execute("INSERT INTO hr_requests VALUES('old-leave',24,'employee-old','vacation','2026-12-01T00:00:00Z','2026-12-02T00:00:00Z',1,'Synthetic absence','approved',1,'employee-old','2026-11-23T00:00:00Z','old-leave-key')")
  def snap(columns=None,database=name):
   with psycopg.connect(url.replace('/'+name,'/'+database)) as c:
    specs={}
    if columns:specs={t:e['columns'] for t,e in columns['hr'].items()}
    else:
     for t,k in c.execute("SELECT table_name,column_name FROM information_schema.columns WHERE table_schema='public' ORDER BY table_name,ordinal_position"):specs.setdefault(t,[]).append(k)
    return {'hr':{t:{'columns':cols,'rows':[hashlib.sha256(r[0].encode()).hexdigest() for r in c.execute('SELECT row_to_json(x)::text FROM (SELECT '+','.join('"'+n+'"' for n in cols)+' FROM "'+t+'") x')]} for t,cols in specs.items()}}
  before=snap();folder=cls.root/'hr-case';folder.mkdir();source,target=package(folder)
  with zipfile.ZipFile(FIXTURE) as z:z.extractall(target)
  shutil.copytree(ROOT/'employee',source/'employee',ignore=shutil.ignore_patterns('__pycache__'))
  release=json.loads((source/'V3_RELEASE.json').read_text())
  for p in (source/'employee').rglob('*'):
   if p.is_file():
    rel=p.relative_to(source).as_posix();release['files'][rel]=digest(p)
    if (target/rel).exists():release['compatible_baselines'][rel]=[digest(target/rel)]
  (source/'V3_RELEASE.json').write_text(json.dumps(release))
  class HRBackend(FilesBackend):
   def snapshot(self,i,columns=None):return snap(columns)
   def backup(self,i,work):
    dump=work/'hr.dump';cls.command('pg_dump','-h','127.0.0.1','-p',cls.port,'-d',name,'-Fc','--no-owner','--no-privileges','-f',dump)
    verify='hr_verify';cls.command('createdb','-h','127.0.0.1','-p',cls.port,verify)
    try:
     cls.command('pg_restore','-h','127.0.0.1','-p',cls.port,'-d',verify,'--no-owner','--no-privileges','--exit-on-error',dump);verify_preserved(before,snap(before,verify))
    finally:cls.command('dropdb','-h','127.0.0.1','-p',cls.port,verify)
    return {'restored_and_verified':True}
   def env(self,target):return {**os.environ,'PYTHONPATH':str(target),'HR_DATABASE_URL':url,'HR_SIMULATION':'true','HR_AUDIT_KEY':'synthetic-preserved-audit-key-1234567890','HR_COOKIE_SECURE':'true','HR_REQUIRE_POSTGRES':'true'}
   def migrate(self,i,target):
    result=subprocess.run([sys.executable,'-c','from employee.storage import Storage; s=Storage(); s.migrate(); s.migrate()'],env=self.env(target),cwd=target,capture_output=True,timeout=30)
    assert result.returncode==0,result.stderr
   def validate(self,i,target,running):
    script='from employee.app import create_app; a=create_app(); c=a.test_client(); assert c.get("/health").status_code==200; r=c.post("/session/login",json={"username":"employee-old","password":"synthetic-existing-password-2026"},base_url="https://localhost"); assert r.status_code==200; assert c.get("/employee/me/summary",base_url="https://localhost").status_code==200'
    result=subprocess.run([sys.executable,'-c',script],env=self.env(target),cwd=target,capture_output=True,timeout=30)
    if result.returncode:print('SYNTHETIC_HR_ERROR',result.stderr)
    assert result.returncode==0
    with psycopg.connect(url) as c:
     assert c.execute('SELECT count(*) FROM hr_events').fetchone()[0]==2
     assert c.execute('SELECT count(*) FROM hr_requests').fetchone()[0]==1
     assert c.execute("SELECT password_hash FROM hr_users WHERE id='employee-old'").fetchone()[0]==previous_hash
  result=run(source,target,HRBackend(),apply=True);self.assertTrue(result['success'],result);verify_preserved(before,snap(before))
