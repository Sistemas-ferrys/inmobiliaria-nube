"""Optional REAL PostgreSQL roles/ingress/receiver/restore integration.

Run with TEST_POSTGRES_BIN pointing to a PostgreSQL server bin directory.
No cloud/provider credentials or production data are used. All server sockets
are loopback; the temporary cluster is stopped and removed in tearDownClass.
Omission without the binary is explicitly reported by unittest as skipped.
"""
import hashlib,hmac,json,os,socket,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.fernet import Fernet

BIN=os.environ.get('TEST_POSTGRES_BIN','')

@unittest.skipUnless(BIN and (Path(BIN)/'postgres').is_file(),'PostgreSQL server binaries not configured: real DB/roles/restore NOT tested')
class PostgreSQLSecurity(unittest.TestCase):
 @classmethod
 def command(cls,name,*args):
  return subprocess.run([str(Path(BIN)/name),*map(str,args)],env={**os.environ,'PGPASSWORD':cls.owner_password},check=True,capture_output=True,text=True,timeout=60)
 @classmethod
 def setUpClass(cls):
  import psycopg
  cls.tmp=tempfile.TemporaryDirectory(prefix='patrimonio-pg-test-');cls.root=Path(cls.tmp.name);cls.cluster=cls.root/'cluster';cls.started=False
  cls.owner_password='testOnlyOwnerPassword23456789012345678'
  password_file=cls.root/'pw';password_file.write_text(cls.owner_password);password_file.chmod(0o600)
  with socket.socket() as sock:sock.bind(('127.0.0.1',0));cls.port=sock.getsockname()[1]
  try:
   cls.command('initdb','-D',cls.cluster,'--auth-local=trust','--auth-host=scram-sha-256','--pwfile',password_file,'--no-locale','-E','UTF8')
   cls.command('pg_ctl','-D',cls.cluster,'-l',cls.root/'postgres.log','-o',f"-h 127.0.0.1 -p {cls.port} -c unix_socket_directories=''",'-w','start');cls.started=True
   cls.owner=cls.command('psql','-h','127.0.0.1','-p',cls.port,'-d','postgres','-Atc','SELECT current_user').stdout.strip()
   cls.command('createdb','-h','127.0.0.1','-p',cls.port,'patrimonio_test')
   cls.owner_url=f'postgresql://{cls.owner}:{cls.owner_password}@127.0.0.1:{cls.port}/patrimonio_test'
   cls.passwords={key:('T'+key+'0'*48)[:48] for key in ('ingress','receiver','admin','private')}
   cls.cfg=cls.root/'connections.json';cls.cfg.write_text(json.dumps({'public_url':'https://test.example','companies':[24,26],'senders':[],'inboxes':[]}))
   cls.environment={'DATABASE_URL':cls.owner_url,'REQUIRE_POSTGRES':'true','APP_SCHEMA_MANAGED':'false','DEPLOYMENT_ROLE':'migration','DATA_DIR':str(cls.root/'data'),'CONNECTIONS_FILE':str(cls.cfg),'INTEGRATION_MASTER_KEY':Fernet.generate_key().decode(),'SEND_ENABLED':'false'}
   with patch.dict(os.environ,cls.environment):
    from cloud.core import Store
    from cloud.runtime import Runtime
    cls.store=Store(cls.root/'unused.sqlite');Runtime(cls.store)
    cls.store.add_sender({'id':'test-wa','channel':'whatsapp','external_id':'12345','company':24,'label':'Synthetic','enabled':True})
    with cls.store.db() as c:
     c.execute("INSERT INTO settings VALUES('private_connections','{\"secret\":\"synthetic\"}')")
     c.execute("INSERT INTO settings VALUES('portal_routes','{}')")
    from cloud.db_bootstrap import provision
    with psycopg.connect(cls.owner_url) as raw:provision(raw,cls.passwords)
  except Exception:
   if cls.started:cls.command('pg_ctl','-D',cls.cluster,'-m','immediate','-w','stop')
   cls.tmp.cleanup();raise
 @classmethod
 def tearDownClass(cls):
  try:
   if cls.started:cls.command('pg_ctl','-D',cls.cluster,'-m','immediate','-w','stop')
  finally:cls.tmp.cleanup()
 def url(self,role):
  return f'postgresql://patrimonio_{role}:{self.passwords[role]}@127.0.0.1:{self.port}/patrimonio_test'
 def denied(self,role,sql):
  import psycopg
  with psycopg.connect(self.url(role)) as c:
   with self.assertRaises(psycopg.errors.InsufficientPrivilege):c.execute(sql)
 def test_01_ingress_and_receiver_cannot_read_auth_or_modify_private_state(self):
  for role in ('ingress','receiver'):
   for sql in ('SELECT * FROM auth_users','SELECT * FROM outbound',"UPDATE settings SET value='{}' WHERE key='private_connections'",'CREATE TABLE unauthorised(id int)'):
    self.denied(role,sql)
  import psycopg
  with psycopg.connect(self.url('receiver')) as c:
   self.assertEqual(c.execute('SELECT key FROM settings').fetchall(),[('portal_routes',)])
  for role in ('admin','private'):
   self.denied(role,'CREATE TABLE unauthorised(id int)')
   with psycopg.connect(self.url(role)) as c:
    self.assertFalse(any(c.execute('SELECT rolsuper,rolcreaterole,rolcreatedb,rolbypassrls FROM pg_roles WHERE rolname=current_user').fetchone()))
  self.denied('private','SELECT * FROM auth_users')
  self.denied('private','DELETE FROM audit')
  self.denied('admin','DELETE FROM audit')
  self.denied('admin',"INSERT INTO v3_public_keys VALUES('forged','synthetic')")
  self.denied('admin',"UPDATE v3_public_keys SET pem='forged'")
  with psycopg.connect(self.url('private')) as c:
   self.assertEqual(c.execute("SELECT key FROM settings WHERE key='private_connections'").fetchall(),[])
 def test_02_ingress_persists_replayed_signed_event_with_minimum_role(self):
  from cloud.core import Store
  from cloud.runtime import Runtime
  values={**self.environment,'DATABASE_URL':self.url('ingress'),'APP_SCHEMA_MANAGED':'true','DEPLOYMENT_ROLE':'cloud'}
  raw=json.dumps({'entry':[{'changes':[{'value':{'metadata':{'phone_number_id':'12345'},'messages':[{'id':'synthetic-unique','from':'34600111222','type':'text','text':{'body':'Synthetic enquiry'}}]}}]}]}).encode()
  sig='sha256='+hmac.new(b'synthetic-test-secret',raw,hashlib.sha256).hexdigest()
  with patch.dict(os.environ,values):
   s=Store(self.root/'unused.sqlite');Runtime(s)
   self.assertTrue(s.webhook(raw,sig,'synthetic-test-secret')[0]['inserted'])
   self.assertFalse(s.webhook(raw,sig,'synthetic-test-secret')[0]['inserted'])
  import psycopg
  with psycopg.connect(self.url('private')) as c:
   self.assertEqual(c.execute("SELECT COUNT(*) FROM events WHERE id='test-wa:synthetic-unique'").fetchone()[0],1)
   self.assertEqual(c.execute('SELECT company FROM threads').fetchone()[0],24)
 def test_03_receiver_can_store_encrypted_message_and_is_not_schema_owner(self):
  from cloud.core import Store,now
  from cloud.runtime import Runtime
  from cloud.mail_inbox import persist
  values={**self.environment,'DATABASE_URL':self.url('receiver'),'APP_SCHEMA_MANAGED':'true','DEPLOYMENT_ROLE':'cloud'}
  with patch.dict(os.environ,values):
   runtime=Runtime(Store(self.root/'unused.sqlite'))
   with patch.object(runtime,'cfg',return_value={'companies':[24]}):
    row=persist(runtime,{'id':'synthetic-mail','company':24},'1','1',b'From: synthetic@example.test\n\nSynthetic body',now().isoformat())
   self.assertNotIn('Synthetic body',row['raw_enc']);self.assertEqual(row['state'],'queued')
 def test_04_dump_restore_and_reapply_current_role_permissions(self):
  import psycopg
  dump=self.root/'db.dump';self.command('pg_dump','-h','127.0.0.1','-p',self.port,'-d','patrimonio_test','-Fc','--no-owner','--no-privileges','-f',dump)
  self.command('createdb','-h','127.0.0.1','-p',self.port,'patrimonio_restored')
  self.command('pg_restore','-h','127.0.0.1','-p',self.port,'-d','patrimonio_restored','--no-owner','--no-privileges','--exit-on-error','--single-transaction',dump)
  from cloud.db_bootstrap import provision
  restored=self.owner_url.replace('/patrimonio_test','/patrimonio_restored')
  with psycopg.connect(restored) as c:
   provision(c,self.passwords)
   self.assertEqual(c.execute("SELECT COUNT(*) FROM events WHERE id='test-wa:synthetic-unique'").fetchone()[0],1)
   self.assertEqual(c.execute('SELECT COUNT(*) FROM mail_ingress').fetchone()[0],1)
  with psycopg.connect(self.url('ingress').replace('/patrimonio_test','/patrimonio_restored')) as c:
   with self.assertRaises(psycopg.errors.InsufficientPrivilege):c.execute('SELECT * FROM auth_users')
 def test_05_foreign_tables_are_rejected_instead_of_granted_to_applications(self):
  import psycopg
  from cloud.db_bootstrap import provision
  with psycopg.connect(self.owner_url) as c:
   c.execute('CREATE TABLE foreign_business_data(id int)')
   try:
    with self.assertRaises(ValueError):provision(c,self.passwords)
   finally:c.execute('DROP TABLE foreign_business_data')
 def test_06_reprovision_revokes_old_set_role_memberships(self):
  import psycopg
  from cloud.db_bootstrap import provision
  with psycopg.connect(self.owner_url) as c:
   c.execute('GRANT patrimonio_admin TO patrimonio_ingress')
   provision(c,self.passwords)
  with psycopg.connect(self.url('ingress')) as c:
   self.assertFalse(c.execute("SELECT pg_has_role(current_user,'patrimonio_admin','MEMBER')").fetchone()[0])
   with self.assertRaises(psycopg.errors.InsufficientPrivilege):c.execute('SET ROLE patrimonio_admin')
 def test_07_concurrent_replay_persists_each_event_once(self):
  import concurrent.futures,time,platform,psycopg
  from cloud.core import Store
  values={**self.environment,'DATABASE_URL':self.url('ingress'),'APP_SCHEMA_MANAGED':'true','DEPLOYMENT_ROLE':'cloud'}
  def deliver(number):
   raw=json.dumps({'entry':[{'changes':[{'value':{'metadata':{'phone_number_id':'12345'},'messages':[{'id':'load-'+str(number),'from':'447700900100','type':'text','timestamp':str(time.time()),'text':{'body':'Synthetic concurrent enquiry'}}]}}]}]}).encode()
   sig='sha256='+hmac.new(b'load-test',raw,hashlib.sha256).hexdigest();started=time.perf_counter()
   Store(self.root/'unused.sqlite').webhook(raw,sig,'load-test')
   return time.perf_counter()-started
  with patch.dict(os.environ,values):
   started=time.perf_counter()
   with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:durations=list(pool.map(deliver,[i%32 for i in range(96)]))
   elapsed=time.perf_counter()-started
  with psycopg.connect(self.url('private')) as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM events WHERE id LIKE 'test-wa:load-%'").fetchone()[0],32)
  durations.sort()
  print(json.dumps({'test':'concurrent_pg_replay','events':32,'deliveries':96,'workers':8,'elapsed_s':round(elapsed,3),'p50_s':round(durations[48],3),'p95_s':round(durations[91],3),'machine':platform.machine(),'oracle_benchmark':False}))
 def test_08_private_role_ai_budget_and_memory_survive_reopen(self):
  from cloud.core import Store
  from cloud.ai import AI
  from cloud import customer_memory as memory
  from unittest.mock import patch as mock_patch
  values={**self.environment,'DATABASE_URL':self.url('private'),'APP_SCHEMA_MANAGED':'true','DEPLOYMENT_ROLE':'trusted-worker','SIMULATION_MODE':'true'}
  with mock_patch.dict(os.environ,values):
   s=Store(self.root/'unused.sqlite');a=AI(s)
   a.configure({'provider':'groq','model':'synthetic-model','free_account_confirmed':True,'input_microusd_per_million':100000,'output_microusd_per_million':400000})
   a.configure({'daily_calls':5},24)
   self.assertEqual(a.settings(24)['daily_calls'],5)
   with mock_patch.object(a,'request',return_value=({'ok':True},{'prompt_tokens':10,'completion_tokens':2})) as provider:
    a.complete(24,'synthetic','Return JSON',{'q':'synthetic'});a.complete(24,'synthetic','Return JSON',{'q':'synthetic'});self.assertEqual(provider.call_count,1)
   memory.verified_link(s,24,'email','synthetic@example.test',987,'odoo_exact_identity');memory.remember(s,24,987,'synthetic-event',{'precio_max':900});memory.confirmed(s,24,987,'synthetic-event')
   reopened=Store(self.root/'unused.sqlite');self.assertEqual(memory.context(reopened,24,'email','synthetic@example.test')['summary']['precio_max'],900)
   with s.db() as c:self.assertEqual(c.execute("SELECT state FROM memory_pending WHERE event='synthetic-event'").fetchone()[0],'confirmed')
