"""Current uploaded schema, synthetic history and real PostgreSQL.
Docker/PowerShell are substituted; these tests do NOT certify Docker Desktop.
"""
import hashlib,json,os,socket,subprocess,sys,tempfile,zipfile,shutil
from pathlib import Path
from unittest.mock import patch
import pytest
from updater.engine import run,digest,verify_preserved,UpdateError
from updater.phase6_recovery import restore_isolated
ROOT=Path(__file__).resolve().parents[2]
BIN=Path(os.environ.get('TEST_POSTGRES_BIN','/missing'))

@pytest.mark.skipif(not (BIN/'postgres').is_file(),reason='Real PostgreSQL binaries required')
def test_current_schema_upgrade_repeated_backup_failure_rollback_and_isolated_recovery(tmp_path):
 import psycopg
 from werkzeug.security import generate_password_hash
 cluster=tmp_path/'pg'
 def cmd(name,*args):return subprocess.run([str(BIN/name),*map(str,args)],check=True,capture_output=True,timeout=90)
 with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
 cmd('initdb','-D',cluster,'--auth=trust','--no-locale','-E','UTF8');cmd('pg_ctl','-D',cluster,'-l',tmp_path/'log','-o',f"-h 127.0.0.1 -p {port} -c unix_socket_directories=''",'-w','start')
 urls={};names={'commercial':'current_commercial','employee':'current_employee'};previous_hash=generate_password_hash('Synthetic-preserved-password!')
 try:
  for group,name in names.items():
   cmd('createdb','-h','127.0.0.1','-p',port,name);urls[group]=f'postgresql://127.0.0.1:{port}/{name}'
   with zipfile.ZipFile(ROOT/'tests/fixtures/fase6_current_schema.zip') as z:sql=z.read(group+'.sql').decode()
   # psql honours pg_dump metacommands; HR SQL is equally supported.
   subprocess.run([str(BIN/'psql'),'-h','127.0.0.1','-p',str(port),'-d',name,'-v','ON_ERROR_STOP=1'],input=sql.encode(),check=True,capture_output=True)
  with psycopg.connect(urls['commercial']) as c:
   c.execute("INSERT INTO auth_users VALUES('preserved-admin','armando-synthetic',%s,'admin','[24,26,27,28,29,30,31,50]',1)",(previous_hash,))
   c.execute("INSERT INTO campaigns VALUES('preserved-campaign','History','sender',24,'2026-01-01','draft','{}',NULL)")
   c.execute("INSERT INTO threads VALUES('preserved-thread','sender','34600000000',24,'human',0)")
   c.execute("INSERT INTO thread_context VALUES('preserved-thread','{\"reference\":\"SYNTHETIC\"}')")
   c.execute("INSERT INTO settings VALUES('private_connections','{\"companies\":[24,26,27,28,29,30,31,50],\"senders\":[],\"inboxes\":[]}')")
   for company in (24,26,27,28,29,30,31,50):c.execute("INSERT INTO v3_companies VALUES(%s,'Synthetic retained company','verified')",(company,))
  with psycopg.connect(urls['employee']) as c:
   c.execute("INSERT INTO hr_users VALUES('real-imported',24,'employee-synthetic',%s,'Synthetic Odoo employee','employee',NULL,1,123,'epoch-retained',0)",(previous_hash,))
   c.execute("INSERT INTO hr_events VALUES('event-kept',24,'real-imported','real-imported','entry','2026-11-23T08:00:00Z','Europe/Madrid',1,'key-kept')")
   c.execute("INSERT INTO hr_requests VALUES('request-kept',24,'real-imported','vacation','2026-12-01T00:00:00Z','2026-12-02T00:00:00Z',1,'Synthetic authorised test','requested',1,'real-imported','2026-11-23T00:00:00Z','key-request')")
  def snapshot(columns=None,overrides=None):
   result={}
   for group,url in (overrides or urls).items():
    with psycopg.connect(url) as c:
     c.execute("SET timezone='UTC'")
     if columns:specs={t:v['columns'] for t,v in columns[group+'/db'].items()}
     else:
      specs={}
      for t,k in c.execute("SELECT table_name,column_name FROM information_schema.columns WHERE table_schema='public' ORDER BY table_name,ordinal_position"):specs.setdefault(t,[]).append(k)
     result[group+'/db']={t:{'columns':cols,'rows':[hashlib.sha256(r[0].encode()).hexdigest() for r in c.execute('SELECT row_to_json(x)::text FROM (SELECT '+','.join('"'+n+'"' for n in cols)+' FROM "'+t+'") x')]} for t,cols in specs.items()}
   return result
  original=snapshot();source=tmp_path/'patch';target=tmp_path/'installed';source.mkdir();target.mkdir()
  (target/'compose.local.yaml').write_text('retained compose');(target/'compose.acceso.yaml').write_text('retained port mapping')
  for name in ('.env.localdocker','.env.local.private','.env.employee','.env.employee.integration','connections.local.private.json','Caddyfile.employee'):(target/name).write_text('synthetic-preserved '+name)
  (target/'unrelated-code.py').write_text('also backed up')
  for folder in ('cloud','employee'):shutil.copytree(ROOT/folder,target/folder,ignore=shutil.ignore_patterns('__pycache__'),dirs_exist_ok=True)
  with zipfile.ZipFile(ROOT/'tests/fixtures/fase6_current_code.zip') as archive:
   for name in ('employee/management.py','cloud/v3/conversation.py'):(target/name).write_bytes(archive.read(name))
  for extra in ('cloud/v3/search_dialogue.py','migrations/006_integracion_final.sql','employee/migrations/006_integracion_final.sql'):(target/extra).unlink(missing_ok=True)
  (target/'connections.local.private.json').write_text(json.dumps({'public_url':'https://synthetic.example.test','companies':[24,26,27,28,29,30,31,50],'senders':[],'inboxes':[]}))
  # Only actual changed modules are packaged; baseline hashes accepted exactly.
  files=['employee/management.py','cloud/v3/conversation.py','cloud/v3/search_dialogue.py','migrations/006_integracion_final.sql','employee/migrations/006_integracion_final.sql']
  for name in files:
   (source/name).parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/name,source/name)
  release={'version':'3.0.0','phase':6,'files':{n:digest(source/n) for n in files},'compatible_baselines':{n:[digest(target/n)] for n in files if (target/n).is_file()}}
  (source/'V3_RELEASE.json').write_text(json.dumps(release))
  preserved={n:digest(target/n) for n in ('.env.localdocker','.env.local.private','.env.employee','.env.employee.integration','connections.local.private.json','compose.local.yaml','compose.acceso.yaml','Caddyfile.employee')}
  class Backend:
   fail='';rolled=False
   def inspect(self,t):return {'project':'synthetic','safe_services':{},'running':[]}
   def preflight(self,i):pass
   def check_space(self,*a):pass
   def pause(self,i):pass
   def snapshot(self,i,columns=None):return snapshot(columns)
   def backup(self,i,folder):
    if self.fail=='backup':return {'restored_and_verified':False}
    saved=snapshot()
    for group,name in names.items():
     dump=folder/(group+'.dump');cmd('pg_dump','-h','127.0.0.1','-p',port,'-d',name,'-Fc','--no-owner','--no-privileges','-f',dump)
     check='check_'+group;cmd('createdb','-h','127.0.0.1','-p',port,check)
     try:
      cmd('pg_restore','-h','127.0.0.1','-p',port,'-d',check,'--exit-on-error','--no-owner','--no-privileges',dump)
      old={group+'/db':saved[group+'/db']};restored=snapshot(old,{group:f'postgresql://127.0.0.1:{port}/{check}'});verify_preserved(old,restored);verify_preserved(restored,old)
     finally:cmd('dropdb','-h','127.0.0.1','-p',port,check)
    return {'restored_and_verified':True}
   def migrate(self,i,t):
    for group,url in urls.items():
     sql=(t/('employee/migrations/006_integracion_final.sql' if group=='employee' else 'migrations/006_integracion_final.sql')).read_text()
     with psycopg.connect(url) as c:c.execute(sql);c.execute(sql)
   def validate(self,*a):
    if self.fail=='health':raise UpdateError('Synthetic post-update health failure')
    environment={**os.environ,'PYTHONPATH':str(target),'DATABASE_URL':urls['commercial'],'HR_DATABASE_URL':urls['employee'],'APP_SCHEMA_MANAGED':'true','DEPLOYMENT_ROLE':'legacy','SIMULATION_MODE':'true','SEND_ENABLED':'false','EXTERNAL_WRITES_ENABLED':'false','CONNECTIONS_FILE':str(target/'connections.local.private.json'),'DATA_DIR':str(tmp_path/'data'),'PANEL_PASSWORD':'Synthetic-long-panel-password-1234','SESSION_SECRET':'Synthetic-preserved-session-secret-1234567','ALLOW_BASIC_AUTH':'false','HR_SIMULATION':'true','HR_COOKIE_SECURE':'false','HR_PUBLIC_ACCESS_AUTHORIZED':'false','HR_AUDIT_KEY':'Synthetic-preserved-hr-audit-key-1234567','REQUIRE_POSTGRES':'true','HR_REQUIRE_POSTGRES':'true'}
    script='from cloud.app import app; c=app.test_client(); assert c.get("/health").status_code==200; r=c.post("/session/login",json={"username":"armando-synthetic","password":"Synthetic-preserved-password!"},headers={"X-Panel-Request":"1"},base_url="https://localhost"); assert r.status_code==200; assert c.get("/api/me",base_url="https://localhost").json["companies"]==[24,26,27,28,29,30,31,50]; from employee.app import create_app; hr=create_app().test_client(); assert hr.get("/health").status_code==200; assert hr.post("/session/login",json={"username":"employee-synthetic","password":"Synthetic-preserved-password!"}).status_code==200; assert hr.get("/employee/me/summary").status_code==200'
    boot=subprocess.run([sys.executable,'-c',script],env=environment,cwd=target,capture_output=True,timeout=30)
    assert boot.returncode==0,boot.stderr.decode()

    with psycopg.connect(urls['commercial']) as c:assert c.execute('SELECT count(*) FROM v3_companies').fetchone()[0]==8;assert c.execute('SELECT password_hash FROM auth_users').fetchone()[0]==previous_hash
    with psycopg.connect(urls['employee']) as c:assert c.execute('SELECT password_hash FROM hr_users').fetchone()[0]==previous_hash;assert c.execute('SELECT count(*) FROM hr_events').fetchone()[0]==1
   def migrations(self,i):return ['006 commercial','006 employee']
   def connections(self,i):return {'live_checked':False,'synthetic':True}
   def resume(self,*a):pass
   def rollback(self,*a):self.rolled=True
  b=Backend();r=run(source,target,b,apply=True);assert r['success'],r
  assert preserved=={n:digest(target/n) for n in preserved};verify_preserved(original,snapshot(original))
  second=run(source,target,b,apply=True);assert second['success'],second
  b.fail='health';bad=run(source,target,b,apply=True);assert not bad['success'] and bad['code_rollback_verified'] and b.rolled
  b.fail='backup';bad=run(source,target,b,apply=True);assert not bad['success'] and bad['failed_phase']=='respaldo'
  # Real old dump is recovered into a new isolated DB through a Docker transport double.
  stage=tmp_path/'isolated-payload';stage.mkdir();old_rows=snapshot();inventory={'project':'synthetic','groups':[]};container_db={};commands=[]
  for group,name in names.items():
   tag=hashlib.sha256((group+'db').encode()).hexdigest()[:12]
   cmd('pg_dump','-h','127.0.0.1','-p',port,'-d',name,'-Fc','--no-owner','--no-privileges','-f',stage/(tag+'.dump'))
   inventory['groups'].append({'project':group,'services':{'db':{'image':'sha256:synthetic-pg','environment':['POSTGRES_USER=test','POSTGRES_PASSWORD=synthetic-password','POSTGRES_DB=original'],'mounts':[{'Type':'volume','Name':'original-'+group,'Destination':'/var/lib/postgresql/data'}]}}})
  def docker(args,**kw):
   commands.append(args)
   if args[:2]==['docker','run']:
    container=args[args.index('--name')+1];new='recover_'+str(len(container_db));container_db[container]=new;cmd('createdb','-h','127.0.0.1','-p',port,new)
   if args[:3]==['docker','exec','-i']:
    cmd('pg_restore','-h','127.0.0.1','-p',port,'-d',container_db[args[3]],'--exit-on-error','--no-owner','--no-privileges',kw['input_file'])
   return b''
  def recovered_snap(self,i,columns=None):
   result={}
   for g in self.groups:
    container=g['services']['db']['id'];part=snapshot({g['project']+'/db':columns[g['project']+'/db']},{g['project']:f'postgresql://127.0.0.1:{port}/{container_db[container]}'});result.update(part)
   return result
  with patch('updater.phase6_recovery.run',side_effect=docker),patch('updater.phase6_recovery.FinalBackend.snapshot',recovered_snap):result=restore_isolated(stage,inventory,old_rows,tmp_path)
  assert result['restored_and_verified'] and not result['production_database_replaced']
  assert all('--network' in a and a[a.index('--network')+1]=='none' and '-p' not in a for a in commands if a[:2]==['docker','run'])
  verify_preserved(old_rows,snapshot(old_rows))
 finally:cmd('pg_ctl','-D',cluster,'-m','immediate','-w','stop')
