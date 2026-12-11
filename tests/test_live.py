import tempfile,unittest,os,json,time
from pathlib import Path
from unittest.mock import patch
from datetime import datetime,timedelta,timezone
from cloud.core import Store
from cloud.runtime import Runtime

class RuntimeTests(unittest.TestCase):
 def setUp(self):
  self.flags=patch.dict(os.environ,{'ALLOW_WHATSAPP_TEMPLATES':'true'});self.flags.start()
  self.tmp=tempfile.TemporaryDirectory();self.s=Store(Path(self.tmp.name)/'db');self.r=Runtime(self.s)
  self.s.add_sender({'id':'wa','label':'Equipo','channel':'whatsapp','company':24,'external_id':'123','enabled':True})
 def tearDown(self):self.flags.stop();self.tmp.cleanup()
 def row(self):
  self.s.campaign({'id':'c','name':'C','sender':'wa','company':24,'due':(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(),'destinations':['+34600111222'],'content':{}})
  from cloud.permissions import Permissions
  Permissions(self.s).set_commercial(24,'+34600111222','accepted','SÍ','test-consent','Ofertas mensuales de Patrimonio Plus, BAJA para dejar de recibirlas',42)
  with self.s.db() as c:c.execute("UPDATE commercial_consents SET sync_state='done'")
  self.s.configure('meta_templates',{'wa':{'checked':datetime.now(timezone.utc).isoformat(),'templates':[{'name':'test','language':'es','category':'MARKETING','status':'APPROVED','components':[{'type':'BODY','text':'Hola. BAJA'}]}]}})
  from cloud.campaign_guard import approve
  approve(self.s,'c','test-actor');self.r.stage('j','campaign','c','wa','+34600111222','Hola. BAJA',{'template':{'name':'test','language':{'code':'es'}}},24,{'phone':'+34600111222','contact_id':42})
  with self.s.db() as c:return dict(c.execute('SELECT * FROM outbound WHERE id="j"').fetchone())
 @patch.dict(os.environ,{'SEND_ENABLED':'true'})
 @patch('cloud.runtime.gateway',return_value={'ok':True})
 @patch('cloud.runtime.send',return_value=('wamid.test','accepted'))
 def test_real_adapter_dispatch_once(self,send,gateway):
  row=self.row();self.r.dispatch(row);self.r.dispatch(row);self.assertEqual(send.call_count,1)
  with self.s.db() as c:self.assertEqual(c.execute('SELECT state FROM outbound').fetchone()[0],'accepted')
 @patch.dict(os.environ,{'SEND_ENABLED':'false'})
 @patch('cloud.runtime.send')
 def test_disabled_never_sends(self,send):self.r.dispatch(self.row());send.assert_not_called()
 @patch.dict(os.environ,{'SEND_ENABLED':'true'})
 @patch('cloud.runtime.send')
 def test_cancelled_campaign_never_sends(self,send):
  row=self.row();self.s.change_campaign('c','cancel');self.r.dispatch(row);send.assert_not_called()
 @patch.dict(os.environ,{'SEND_ENABLED':'true'})
 @patch('cloud.runtime.send',side_effect=TimeoutError())
 def test_timeout_not_retried(self,send):
  row=self.row();self.r.dispatch(row);self.r.dispatch(row);self.assertEqual(send.call_count,1)
  with self.s.db() as c:self.assertEqual(c.execute('SELECT state FROM outbound').fetchone()[0],'uncertain')
 @patch.dict(os.environ,{'SEND_ENABLED':'true'})
 @patch('cloud.runtime.send')
 def test_window_reject_before_transport(self,send):
  row=self.row()
  with self.s.db() as c:c.execute("UPDATE outbound SET content='{}'")
  row['content']='{}';self.r.dispatch(row);send.assert_not_called()
  with self.s.db() as c:self.assertEqual(c.execute('SELECT state FROM outbound').fetchone()[0],'blocked_not_sent')
 def test_recovery_only_startup_not_web(self):
  self.row()
  with self.s.db() as c:c.execute("UPDATE outbound SET state='sending'")
  Runtime(self.s)
  with self.s.db() as c:self.assertEqual(c.execute('SELECT state FROM outbound').fetchone()[0],'sending')
  Runtime(self.s,recover=True)
  with self.s.db() as c:self.assertEqual(c.execute('SELECT state FROM outbound').fetchone()[0],'uncertain')
 def test_optout_works_in_manual_chat_without_property(self):
  self.s.ingest('wa','+34600111222','stop-1','text',{'text':{'body':'BAJA'}})
  with self.s.db() as c:
   t=c.execute('SELECT * FROM threads').fetchone();self.assertEqual(t['optout'],0);self.assertEqual(t['control'],'manual')
   consent=c.execute('SELECT state FROM commercial_consents').fetchone();self.assertEqual(consent['state'],'denied')
 def test_retrying_reads_resume_after_extended_outage(self):
  with self.s.db() as c:
   c.execute('INSERT INTO attempts VALUES(?,?,?)',('imap:mail',8,time.time()-1))
   c.execute('INSERT INTO attempts VALUES(?,?,?)',('event-failed',8,time.time()-1))
  self.assertTrue(self.r.eligible('imap:mail'));self.assertFalse(self.r.eligible('event-failed'))
 @patch.dict(os.environ,{'SEND_ENABLED':'true'})
 def test_failed_backlog_does_not_starve_new_queries(self):
  thread=self.s.thread('wa','+34600111222');self.s.control(thread,'automatic')
  with self.s.db() as c:
   for key in ('monthly','knowledge'):c.execute('INSERT INTO attempts VALUES(?,?,?)',(key,0,time.time()+3600))
  for i in range(11):
   e=self.s.ingest('wa','+34600111222',str(i),'text',{'text':{'body':'Consulta'}})
   if i<10:
    with self.s.db() as c:c.execute('INSERT INTO attempts VALUES(?,?,?)',('wa:'+str(i),5,time.time()+3600))
  with patch.object(self.r,'cfg',return_value={'inboxes':[]}),patch.object(self.r,'issues'),patch.object(self.r,'campaigns'),patch.object(self.r,'appointments'),patch.object(self.r,'process_event') as process:
   self.r.run_once();self.assertEqual(process.call_count,1);self.assertEqual(process.call_args.args[0]['id'],'wa:10')
 def test_campaign_identity_error_does_not_block_other_contacts(self):
  due=datetime.now(timezone.utc)+timedelta(seconds=10)
  self.s.campaign({'id':'batch','name':'Batch','sender':'wa','company':24,'due':due.isoformat(),'destinations':['+34600111222','+34600111223'],'content':{'whatsapp':'Hola','template':{'name':'test'},'template_text':'Hola {nombre}. BAJA para dejar de recibir ofertas','consent_confirmed':True,'contacts':{'+34600111223':{'name':'Cliente'}}}})
  self.s.approve('batch')
  with patch('cloud.runtime.now',return_value=due+timedelta(seconds=10)),patch('cloud.runtime.gateway',side_effect=[ValueError('Identidad ambigua'),{'contact':{'id':42,'name':'Cliente'}}]),patch.object(self.r,'cfg',return_value={'public_url':'https://test.example'}):self.r.campaigns()
  with self.s.db() as c:
   self.assertEqual(c.execute("SELECT COUNT(*) FROM outbound").fetchone()[0],1)
   outbound=c.execute('SELECT text,content FROM outbound').fetchone();self.assertEqual(outbound['text'],'Hola Cliente. BAJA para dejar de recibir ofertas');self.assertNotIn('contacts',json.loads(outbound['content']))
   self.assertEqual(c.execute("SELECT COUNT(*) FROM jobs WHERE state='review'").fetchone()[0],1)
