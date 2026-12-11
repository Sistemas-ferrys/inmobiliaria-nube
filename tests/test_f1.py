import os,json,tempfile,unittest,hashlib,hmac,time,shutil
from pathlib import Path
from unittest.mock import patch
from datetime import datetime,timezone
from cryptography.fernet import Fernet
from cloud.core import Store,now
from cloud.runtime import Runtime
from cloud.pagination import page

class F1Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.cfg={'public_url':'https://f1.example.test','companies':[24,26],'senders':[],'inboxes':[],'portal_routes':{}}
  self.path=self.root/'config.json';self.path.write_text(json.dumps(self.cfg))
  self.env=patch.dict(os.environ,{'DATA_DIR':self.tmp.name,'DATABASE_URL':'','REQUIRE_POSTGRES':'false','SEND_ENABLED':'false','DEPLOYMENT_ROLE':'legacy','CONNECTIONS_FILE':str(self.path),'INTEGRATION_MASTER_KEY':Fernet.generate_key().decode(),'INGRESS_PROCESS_FROM':'2020-01-01T00:00:00+00:00','PORTAL_IMAP_PASSWORD':'ficticio'});self.env.start()
  self.s=Store(self.root/'test.sqlite');self.r=Runtime(self.s)
 def tearDown(self):self.env.stop();self.tmp.cleanup()
 def sender(self,id,company=24):return {'id':id,'label':'Ficticio','company':company,'channel':'whatsapp','external_id':'123456','enabled':True}
 def test_duplicate_active_account_rejected_across_companies(self):
  self.s.add_sender(self.sender('a'))
  with self.assertRaises(ValueError):self.s.add_sender(self.sender('b',26))
  with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM senders').fetchone()[0],1)
 def test_sql_constraint_also_prevents_a_race(self):
  self.s.add_sender(self.sender('a'))
  with self.assertRaises(Exception):
   with self.s.db() as c:c.execute("INSERT INTO senders VALUES('b','whatsapp','B',26,'123456','',1)")
 def test_disabled_history_can_remain(self):
  self.s.add_sender(self.sender('a'));self.s.add_sender({**self.sender('old',26),'enabled':False})
  with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM senders').fetchone()[0],2)
 def test_company_filter_before_limit_and_page_without_duplicates(self):
  with self.s.db() as c:
   for i in range(600):c.execute("INSERT INTO assets VALUES(?,26,?,'FOREIGN','{}',1,?,'draft')",('f'+str(i),i,now().isoformat()))
   for i in range(550):c.execute("INSERT INTO assets VALUES(?,24,?,'OWN','{}',1,?,'draft')",('o'+str(i),i,now().isoformat()))
  first=page(self.s,'assets',[24],500);second=page(self.s,'assets',[24],500,first['next_cursor'])
  self.assertEqual(len(first['items']),500);self.assertEqual(len(second['items']),50);self.assertIsNone(second['next_cursor']);self.assertEqual(len({r['id'] for r in first['items']+second['items']}),550);self.assertTrue(all(r['company']==24 for r in first['items']+second['items']))
 def test_cursor_cannot_select_an_arbitrary_table(self):
  with self.assertRaises(ValueError):page(self.s,'auth_users',[24])
  with self.assertRaises(ValueError):page(self.s,'assets',[24],100,'not-a-cursor')
 def message(self):
  stamp=datetime.now(timezone.utc).strftime('%a, %d %b %Y %H:%M:%S +0000')
  return ('From: aviso@idealista.com\nDate: '+stamp+'\nMessage-ID: <f1@example.test>\nAuthentication-Results: mx.google.com; dkim=pass header.d=idealista.com;\nSubject: Ref: DEMO\nContent-Type: text/plain; charset=utf-8\n\nNombre: Persona ficticia\nTeléfono: 600 111 222\nConsulta ficticia').encode()
 def mailbox(self):
  raw=self.message()
  class Fake:
   def __init__(self,*a,**k):pass
   def __enter__(self):return self
   def __exit__(self,*a):pass
   def login(self,*a):pass
   def select(self,*a,**k):return ('OK',[b'1'])
   def response(self,*a):return ('UIDVALIDITY',[b'1'])
   def uid(self,cmd,*a):return ('OK',[b'1']) if cmd=='search' else ('OK',[(b'1',raw)])
  return Fake
 def account(self):return {'id':'portal','kind':'portal','company':24,'host':'ficticio.test','user':'ficticio@example.test','password_env':'PORTAL_IMAP_PASSWORD','authserv_id':'mx.google.com'}
 def test_mail_survives_processing_failure_and_reprocesses_without_imap(self):
  from cloud.mailbox import poll
  from cloud.mail_inbox import retry,drain
  account=self.account();self.cfg['inboxes']=[account];self.path.write_text(json.dumps(self.cfg))
  with patch('cloud.mailbox.imaplib.IMAP4_SSL',self.mailbox()),patch('cloud.intake.Intake.enqueue',side_effect=ValueError('config failure')):poll(self.r,account)
  with self.s.db() as c:
   row=dict(c.execute('SELECT * FROM mail_ingress').fetchone());cursor=json.loads(c.execute("SELECT value FROM cursors WHERE key='imap:portal'").fetchone()[0])
  self.assertEqual(row['state'],'review');self.assertEqual(cursor['uid'],1);self.assertNotIn('Persona ficticia',row['raw_enc'])
  retry(self.s,row['id']);drain(self.r)
  with self.s.db() as c:
   self.assertEqual(c.execute('SELECT state FROM mail_ingress').fetchone()[0],'processed');self.assertEqual(c.execute('SELECT COUNT(*) FROM portal_inquiries').fetchone()[0],1)
 def test_failed_durable_write_does_not_advance_cursor(self):
  from cloud.mailbox import poll
  with patch('cloud.mailbox.imaplib.IMAP4_SSL',self.mailbox()),patch('cloud.mail_inbox.persist',side_effect=OSError('disk failure')):
   with self.assertRaises(OSError):poll(self.r,self.account())
  with self.s.db() as c:self.assertIsNone(c.execute("SELECT value FROM cursors WHERE key='imap:portal'").fetchone())
 def test_unconfigured_mailbox_is_not_claimed_by_another_receiver(self):
  from cloud.mail_inbox import persist,drain
  row=persist(self.r,self.account(),'1','1',self.message(),now().isoformat())
  drain(self.r)
  with self.s.db() as c:
   record=c.execute('SELECT state,error FROM mail_ingress WHERE id=?',(row['id'],)).fetchone()
   self.assertEqual(record['state'],'queued');self.assertEqual(record['error'],'')
 def test_cloud_rejects_privileged_env_and_vault_credentials(self):
  from cloud.deployment import validate_environment
  from cloud.vault import put
  with patch.dict(os.environ,{'OPENAI_CLUSTER':'','DEPLOYMENT_ROLE':'cloud','F1_TEST_MODE':'true','ALLOW_BASIC_AUTH':'false','ODOO_API_KEY':'not-real'}):
   with self.assertRaises(ValueError):validate_environment()
   with self.assertRaises(ValueError):put('ASANA_TOKEN','not-real')
 def cloud_context(self):
  cfg={**self.cfg,'senders':[self.sender('wa')]};self.path.write_text(json.dumps(cfg))
  values={k:v for k,v in os.environ.items() if not k.startswith(('ODOO_','ASANA_','ONEDRIVE_','MS_','BOT_ADMIN_','SMTP_PASSWORD_','GEMINI_','GROQ_'))}
  values.update(DEPLOYMENT_ROLE='cloud',F1_TEST_MODE='true',ALLOW_BASIC_AUTH='false',SEND_ENABLED='false',META_APP_SECRET='f1-test-secret',META_VERIFY_TOKEN='f1-verify')
  return patch.dict(os.environ,values,clear=True)
 def test_public_service_has_no_admin_routes_and_never_acks_failed_storage(self):
  from cloud.ingress import create_app
  with self.cloud_context():
   app=create_app();client=app.test_client()
   self.assertEqual(client.get('/health').status_code,200)
   for path in ('/','/login','/api/state','/api/admin/connections'):self.assertEqual(client.get(path).status_code,404)
   self.assertEqual(client.post('/webhooks/meta',data=b'{}').status_code,403)
   signature='sha256='+hmac.new(b'f1-test-secret',b'{}',hashlib.sha256).hexdigest()
   with patch.object(app.extensions['store'],'webhook',side_effect=OSError('unavailable')):self.assertEqual(client.post('/webhooks/meta',data=b'{}',headers={'X-Hub-Signature-256':signature}).status_code,503)
 def test_company_cannot_be_chosen_by_message_payload(self):
  from cloud.ingress import create_app
  with self.cloud_context():
   app=create_app();payload={'entry':[{'changes':[{'value':{'metadata':{'phone_number_id':'123456'},'messages':[{'id':'f1-1','from':'34600111222','type':'text','company_id':26,'text':{'body':'Consulta ficticia'}}]}}]}]};raw=json.dumps(payload).encode();sig='sha256='+hmac.new(b'f1-test-secret',raw,hashlib.sha256).hexdigest()
   self.assertEqual(app.test_client().post('/webhooks/meta',data=raw,headers={'X-Hub-Signature-256':sig}).status_code,200)
   with app.extensions['store'].db() as c:self.assertEqual(c.execute('SELECT company FROM threads').fetchone()[0],24)
 def test_cloud_configuration_is_once_only_and_contains_no_private_keys(self):
  from scripts.configure_f1 import configure
  folder=self.root/'setup';folder.mkdir();shutil.copy2(Path(__file__).resolve().parents[1]/'.env.cloud.example',folder/'.env.cloud.example')
  configure(folder,'f1.example.test',[24],'2026-11-12T12:00:00+01:00');text=(folder/'.env.cloud').read_text();self.assertIn('SEND_ENABLED=false',text);self.assertNotIn('ODOO_API_KEY=',text)
  original=text
  with self.assertRaises(ValueError):configure(folder,'another.example.test',[26],'2026-11-12T12:00:00+01:00')
  self.assertEqual((folder/'.env.cloud').read_text(),original)
 def test_preflight_detects_invalid_encryption_key_without_printing_it(self):
  from scripts.configure_f1 import configure
  from scripts.preflight_f1 import inspect
  folder=self.root/'preflight';folder.mkdir();shutil.copy2(Path(__file__).resolve().parents[1]/'.env.cloud.example',folder/'.env.cloud.example')
  configure(folder,'f1.example.test',[24],'2026-11-12T12:00:00+01:00');self.assertTrue(inspect(folder)['ok'])
  env=folder/'.env.cloud';text=env.read_text();text='\n'.join('INTEGRATION_MASTER_KEY='+('!'*44) if line.startswith('INTEGRATION_MASTER_KEY=') else line for line in text.splitlines());env.write_text(text)
  result=inspect(folder);self.assertFalse(result['ok']);self.assertNotIn('!'*44,json.dumps(result))
 def test_unknown_signed_number_is_not_acknowledged_as_stored(self):
  from cloud.ingress import create_app
  with self.cloud_context():
   app=create_app();payload={'entry':[{'changes':[{'value':{'metadata':{'phone_number_id':'99999'},'messages':[]}}]}]};raw=json.dumps(payload).encode();sig='sha256='+hmac.new(b'f1-test-secret',raw,hashlib.sha256).hexdigest()
   self.assertEqual(app.test_client().post('/webhooks/meta',data=raw,headers={'X-Hub-Signature-256':sig}).status_code,503)
 def test_restore_scope_is_checked_before_any_database_restore(self):
  from cloud.f1_restore_validate import validate
  with self.cloud_context():
   folder=self.root/'backup';folder.mkdir()
   (folder/'backup-manifest.json').write_text('{"scope":"F1_CLOUD_ONLY"}')
   (folder/'db.dump').write_bytes(b'fake');(folder/'app-data.tar').write_bytes(b'fake')
   (folder/'connections.cloud.json').write_text(json.dumps(self.cfg));(folder/'.env.cloud').write_text('ODOO_API_KEY=not-real\n')
   with self.assertRaises(ValueError):validate(folder)
 def test_image_lock_updates_only_after_all_pulls_succeed(self):
  from scripts.pin_images import pin
  folder=self.root/'images';folder.mkdir();file=folder/'.env.cloud';file.write_text('DOCKER_PLATFORM=linux/arm64\nPRIVATE_TEST_VALUE=preserved\n')
  with self.assertRaises(RuntimeError):pin(folder,run=lambda *a,**k:(_ for _ in ()).throw(RuntimeError('fake pull error')))
  self.assertEqual(file.read_text(),'DOCKER_PLATFORM=linux/arm64\nPRIVATE_TEST_VALUE=preserved\n')
  class Result:stdout='["python@sha256:'+'a'*64+'"]'
  result=pin(folder,run=lambda *a,**k:Result())
  self.assertEqual(set(result['images_pinned']),{'PYTHON_IMAGE','POSTGRES_IMAGE','CADDY_IMAGE','NODE_IMAGE','OLLAMA_IMAGE'});self.assertIn('PRIVATE_TEST_VALUE=preserved',file.read_text());self.assertIn('@sha256:',file.read_text())
 def test_local_image_lock_does_not_pull_a_second_ollama_or_touch_oracle_config(self):
  from scripts.pin_images import pin
  folder=self.root/'local-images';folder.mkdir()
  (folder/'.env.localdocker').write_text('DOCKER_PLATFORM=linux/amd64\n')
  (folder/'.env.cloud').write_text('ORACLE_CONFIGURATION=unchanged\n')
  calls=[]
  class Result:stdout='["synthetic@sha256:'+'b'*64+'"]'
  def run(args,**kwargs):calls.append(args);return Result()
  result=pin(folder,run=run,environment='local')
  self.assertEqual(set(result['images_pinned']),{'PYTHON_IMAGE','POSTGRES_IMAGE','CADDY_IMAGE','NODE_IMAGE'})
  self.assertFalse(any('ollama' in str(args) for args in calls))
  self.assertEqual((folder/'.env.cloud').read_text(),'ORACLE_CONFIGURATION=unchanged\n')
