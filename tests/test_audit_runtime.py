"""Adversarial operational regressions with synthetic data and zero providers."""
import hashlib,hmac,json,os,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.fernet import Fernet
from cloud.core import Store,now
from cloud.runtime import Runtime
from cloud.private_worker import one_cycle,validate_private

class AuditRuntime(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
  self.cfg={'public_url':'https://example.test','companies':[1],'senders':[{'id':'wa','company':1,'external_id':'123','channel':'whatsapp','label':'Ficticio','enabled':True,'chatbot_enabled':True,'business_name':'Empresa ficticia'}],'inboxes':[]}
  self.file=self.root/'connections.json';self.file.write_text(json.dumps(self.cfg))
  self.flags=patch.dict(os.environ,{'DATABASE_URL':'','APP_SCHEMA_MANAGED':'false','REQUIRE_POSTGRES':'false','SEND_ENABLED':'true','DEPLOYMENT_ROLE':'legacy','DEPLOYMENT_ENV':'test','SIMULATION_MODE':'false','CONNECTIONS_FILE':str(self.file),'DATA_DIR':self.tmp.name,'INTEGRATION_MASTER_KEY':Fernet.generate_key().decode(),'INGRESS_PROCESS_FROM':'2020-01-01T00:00:00+00:00','PORTAL_IMAP_PASSWORD':'ficticio'},clear=True);self.flags.start()
  self.s=Store(self.root/'db.sqlite');self.r=Runtime(self.s);self.s.add_sender(self.cfg['senders'][0])
 def tearDown(self):self.flags.stop();self.tmp.cleanup()
 def event(self,index=0,text='Precio?'):
  dest='+44770090010'+str(index);thread=self.s.thread('wa',dest);self.s.control(thread,'automatic')
  self.s.ingest('wa',dest,str(index),'text',{'text':{'body':text},'timestamp':str(time.time())})
  with self.s.db() as c:return dict(c.execute('SELECT * FROM events WHERE id=?',('wa:'+str(index),)).fetchone())
 def context(self):return {'allowed':True,'property':{'id':99,'ofertable':True,'values':{'referencia':'DEMO','operacion':'venta','precio_venta':185000}},'politica':{}}
 def ready(self):
  e=self.event();ctx=self.context();self.r.stage('out','reply',e['id'],'wa','+447700900100','Precio registrado: 185.000 €',{'incoming_timestamp':str(time.time()),'factual_guard':{'event':{'company_id':1,'referencia':'DEMO'},'digest':self.r.factual_digest(ctx)}},1,{})
  with self.s.db() as c:return dict(c.execute("SELECT * FROM outbound WHERE id='out'").fetchone())
 def test_backoff_before_limit_does_not_starve_other_contacts(self):
  events=[self.event(i) for i in range(6)]
  with self.s.db() as c:
   for e in events[:5]:c.execute('INSERT INTO attempts VALUES(?,0,?)',(e['id'],time.time()+1800))
  with patch('cloud.private_worker.Intake'),patch.object(self.r,'statuses'),patch.object(self.r,'process_event') as process,patch.object(self.r,'dispatch'):
   one_cycle(self.r,True)
  self.assertEqual([call.args[0]['id'] for call in process.call_args_list],['wa:5'])
 def test_changed_property_is_blocked_before_provider_request(self):
  row=self.ready();changed=self.context();changed['property']['values']['precio_venta']=999999
  with patch('cloud.runtime.gateway',return_value=changed),patch('cloud.runtime.send') as send:self.r.dispatch(row)
  send.assert_not_called()
  with self.s.db() as c:self.assertEqual(c.execute("SELECT state FROM outbound WHERE id='out'").fetchone()[0],'blocked_not_sent')
 def test_human_takeover_during_property_recheck_prevents_send(self):
  row=self.ready()
  def takeover(*a,**k):
   with self.s.db() as c:c.execute("UPDATE threads SET control='human'")
   return self.context()
  with patch('cloud.runtime.gateway',side_effect=takeover),patch('cloud.runtime.send') as send:self.r.dispatch(row)
  send.assert_not_called()
 def test_whole_signed_batch_is_validated_before_any_insert(self):
  value={'metadata':{'phone_number_id':'123'},'messages':[{'id':'good','from':'447700900100','type':'text','text':{'body':'Consulta'}},{'id':'bad','from':'447700900101','type':'text','text':{'body':['invalid']}}]}
  raw=json.dumps({'entry':[{'changes':[{'value':value}]}]}).encode();sig='sha256='+hmac.new(b'fake',raw,hashlib.sha256).hexdigest()
  with self.assertRaises(ValueError):self.s.webhook(raw,sig,'fake')
  with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM events').fetchone()[0],0)
 def test_public_ingress_defers_manual_baja_to_private_worker(self):
  with patch.dict(os.environ,{'DEPLOYMENT_ROLE':'cloud'}),patch('cloud.permissions.Permissions.consume') as consume:
   self.s.ingest('wa','+447700900100','baja','text',{'text':{'body':'BAJA'}})
  consume.assert_not_called()
  from cloud.private_worker import manual_optouts
  manual_optouts(self.r)
  with self.s.db() as c:self.assertEqual(c.execute('SELECT state FROM commercial_consents').fetchone()[0],'denied')
 def test_simulation_blocks_all_external_adapters_before_dns_or_credentials(self):
  from cloud.connections import gateway,odoo,send
  from cloud.safe_http import request_bytes
  with patch.dict(os.environ,{'SIMULATION_MODE':'true'}),patch('socket.getaddrinfo') as dns:
   for fn in (lambda:gateway('setup'),lambda:odoo('res.partner','create',1),lambda:send({},'fake','text',{}),lambda:request_bytes('https://example.test',hosts={'example.test'})):
    with self.assertRaises(PermissionError):fn()
  dns.assert_not_called()
 def test_windows_ollama_configuration_is_explicit_and_safe(self):
  env={'DEPLOYMENT_ROLE':'trusted-worker','DEPLOYMENT_ENV':'local','SIMULATION_MODE':'true','SEND_ENABLED':'false','DATABASE_URL':'postgresql://fake/db','REQUIRE_POSTGRES':'true','OLLAMA_ENABLED':'true','OLLAMA_URL':'http://host.docker.internal:11434','OLLAMA_MODEL':'qwen2.5:3b'}
  with patch.dict(os.environ,env,clear=True):
   validate_private();os.environ['OLLAMA_MODEL']='qwen:cloud'
   with self.assertRaises(RuntimeError):validate_private()
 def test_demo_runs_real_persistence_with_mocked_integrations_and_is_idempotent(self):
  from cloud.local_demo import run
  with self.s.db() as c:c.execute('DELETE FROM senders')
  with patch.dict(os.environ,{'DEPLOYMENT_ENV':'local','SIMULATION_MODE':'true','SEND_ENABLED':'false'}),patch('socket.create_connection',side_effect=AssertionError('no network')):
   result=run();again=run()
  self.assertTrue(all(x['state']=='simulated' for x in result['scenarios']))
  self.assertTrue(all(x['duplicate'] for x in again['scenarios']))
  demo=Store(self.root/'cloud.sqlite')
  with demo.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM outbound').fetchone()[0],3)
  with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM outbound').fetchone()[0],0)
 def test_local_model_probe_uses_only_synthetic_input_and_reports_contract_failure(self):
  from cloud.local_model_check import run
  with patch.dict(os.environ,{'DEPLOYMENT_ENV':'local','SIMULATION_MODE':'true'}),patch('cloud.local_model_check.AI.request',return_value=({'intent':'price'},{'prompt_tokens':12})) as request:
   result=run();self.assertTrue(result['expected_intent']);self.assertEqual(result['real_messages_sent'],0)
   self.assertIn('ficticia',request.call_args.args[2][1]['content'])
  with patch.dict(os.environ,{'DEPLOYMENT_ENV':'local','SIMULATION_MODE':'true'}),patch('cloud.local_model_check.AI.request',return_value=({'text':'free prose'},{})):
   with self.assertRaises(ValueError):run()

if __name__=='__main__':unittest.main()
