"""Synthetic contracts; no credentials, paid inference, Odoo writes or network."""
import json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from cloud.core import Store
from cloud.runtime import Runtime
from cloud.ai import AI,QuotaPending
from cloud import customer_memory as memory
from cloud.api_models import request
from cloud.memory_maintenance import run

class ChatbotUpdate(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.env=patch.dict(os.environ,{'DATABASE_URL':'','REQUIRE_POSTGRES':'false','AI_PROVIDER':'groq','SIMULATION_MODE':'true','DATA_DIR':self.tmp.name});self.env.start()
  self.s=Store(Path(self.tmp.name)/'db');Runtime(self.s)
  self.s.add_sender({'id':'wa','channel':'whatsapp','company':24,'external_id':'123','label':'Synthetic','enabled':True})
  self.s.add_sender({'id':'em','channel':'email','company':24,'external_id':'test@example.test','label':'Synthetic','enabled':True})
 def tearDown(self):self.env.stop();self.tmp.cleanup()
 def ai(self,**kw):
  a=AI(self.s);a.configure({'provider':'groq','model':'test-model','free_account_confirmed':True,'input_microusd_per_million':100000,'output_microusd_per_million':400000,**kw});return a
 def link(self,channel='whatsapp',dest='+34600000111',contact=5,company=24):memory.verified_link(self.s,company,channel,dest,contact,'odoo_exact_identity')
 def test_new_contact_has_no_invented_memory(self):self.assertEqual(memory.context(self.s,24,'whatsapp','+34600000111')['messages'],[])
 def test_recurrent_contact_persists_after_restart(self):
  self.link();memory.remember(self.s,24,5,'evt',{'precio_max':800});s=Store(self.s.path);Runtime(s);self.assertEqual(memory.context(s,24,'whatsapp','+34600000111')['summary']['precio_max'],800)
 def test_two_channels_join_only_verified_odoo_identity(self):
  self.link();self.link('email','a@example.test');self.s.ingest('em','a@example.test','m1','text',{'text':{'body':'Consulta'}});self.assertEqual(memory.context(self.s,24,'whatsapp','+34600000111')['messages'][0]['text'],'Consulta')
 def test_similar_names_are_never_identifiers(self):
  self.link(contact=5);self.link(dest='+34600000222',contact=6);memory.remember(self.s,24,5,'evt',{'precio_max':800});self.assertIsNone(memory.context(self.s,24,'whatsapp','+34600000222')['summary'])
 def test_cross_company_memory_is_not_returned(self):
  self.link();self.link(company=26);memory.remember(self.s,24,5,'evt',{'precio_max':800});self.assertIsNone(memory.context(self.s,26,'whatsapp','+34600000111')['summary'])
 def test_changed_identity_requires_review(self):
  self.link()
  with self.assertRaises(ValueError):self.link(contact=6)
 def test_budget_correction_and_many_properties_survive(self):
  self.link();memory.remember(self.s,24,5,'1',{'precio_max':800,'rechazados':[7]});memory.remember(self.s,24,5,'2',{'precio_max':900,'zonas':['Centro']});x=memory.context(self.s,24,'whatsapp','+34600000111')['summary'];self.assertEqual(x['precio_max'],900);self.assertEqual(x['rechazados'],[7])
 def test_long_history_is_bounded(self):
  self.link()
  for i in range(40):self.s.ingest('wa','+34600000111',str(i),'text',{'text':{'body':'Consulta '+str(i)}})
  self.assertEqual(len(memory.context(self.s,24,'whatsapp','+34600000111')['messages']),16)
 def test_duplicate_memory_does_not_create_second_pending(self):
  for _ in range(2):memory.remember(self.s,24,5,'evt',{'precio_max':800})
  with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM memory_pending').fetchone()[0],1)
 def test_odoo_outage_stays_pending_until_confirmed(self):
  memory.remember(self.s,24,5,'evt',{'precio_max':800})
  with self.s.db() as c:self.assertEqual(c.execute('SELECT state FROM memory_pending').fetchone()[0],'pending')
  memory.confirmed(self.s,24,5,'evt')
  with self.s.db() as c:self.assertEqual(c.execute('SELECT state FROM memory_pending').fetchone()[0],'confirmed')
 def test_company_budget_is_separate(self):
  a=self.ai(daily_calls=1)
  with patch.object(a,'request',return_value=({'a':1},{})):
   a.complete(24,'test','JSON',{})
   with self.assertRaises(QuotaPending):a.complete(24,'test','JSON',{'new':1})
   a.complete(26,'test','JSON',{'new':1})
 def test_monthly_tokens_prevent_request(self):
  a=self.ai(monthly_tokens=1)
  with patch.object(a,'request') as call:
   with self.assertRaises(QuotaPending):a.complete(24,'test','JSON',{})
   call.assert_not_called()
 def test_cost_limit_blocks_before_provider(self):
  a=self.ai(daily_cost_microusd=1)
  with patch.object(a,'request') as call:
   with self.assertRaises(QuotaPending):a.complete(24,'test','JSON',{})
   call.assert_not_called()
 def test_model_error_not_cached_as_answer(self):
  a=self.ai()
  with patch.object(a,'request',side_effect=TimeoutError):
   with self.assertRaises(TimeoutError):a.complete(24,'test','JSON',{})
  with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM ai_responses').fetchone()[0],0)
 def test_fallback_requires_privacy_permission(self):
  a=self.ai(fallback='openai',fallback_model='another')
  with patch.object(a,'request',side_effect=TimeoutError) as call:
   with self.assertRaises(TimeoutError):a.complete(24,'test','JSON',{})
   self.assertEqual(call.call_count,1)
 def test_explicit_fallback_covers_two_attempts(self):
  a=self.ai(fallback='openai',fallback_model='another',fallback_privacy_approved=True)
  with patch.object(a,'request',side_effect=[QuotaPending(),({'a':1},{'prompt_tokens':3})]) as call:a.complete(24,'test','JSON',{});self.assertEqual(call.call_count,2)
  with self.s.db() as c:self.assertGreater(c.execute('SELECT estimated_microusd FROM ai_costs').fetchone()[0],0);self.assertIsNone(c.execute('SELECT actual_microusd FROM ai_costs').fetchone()[0])
 def test_all_external_providers_block_in_simulation(self):
  for provider in ('gemini','groq','openai','claude'):
   with self.subTest(provider=provider),patch('cloud.safe_http.json_request') as call:
    with self.assertRaises(PermissionError):request(provider,'model',[{'role':'user','content':'JSON'}],10)
    call.assert_not_called()
 def test_four_official_provider_contracts(self):
  responses={'openai':{'choices':[{'finish_reason':'stop','message':{'content':'{"ok":true}'}}],'usage':{'prompt_tokens':3,'completion_tokens':4}},'groq':{'choices':[{'finish_reason':'stop','message':{'content':'{"ok":true}'}}]},'claude':{'stop_reason':'end_turn','content':[{'type':'text','text':'{"ok":true}'}],'usage':{'input_tokens':3,'output_tokens':4}},'gemini':{'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':'{"ok":true}'}]}}],'usageMetadata':{'promptTokenCount':3,'candidatesTokenCount':4}}}
  for provider,result in responses.items():
   with self.subTest(provider=provider),patch.dict(os.environ,{'SIMULATION_MODE':'false','ALLOW_PAID_AI':'true','EXTERNAL_ACTIONS_AUTHORIZED':'true'}),patch('cloud.connections.secret',return_value='synthetic-secret'),patch('cloud.safe_http.json_request',return_value=result) as call:
    value,_=request(provider,'test-model',[{'role':'system','content':'JSON'},{'role':'user','content':'Synthetic'}],10);self.assertTrue(value['ok']);self.assertTrue(call.call_args.args[0].startswith('https://'))
 def test_retention_is_report_only_until_confirmed(self):
  self.assertFalse(run(self.s,24)['applied'])
  with self.assertRaises(PermissionError):run(self.s,24,apply=True)
 def test_invalid_company_cannot_use_global_model_budget(self):
  with self.assertRaises(ValueError):self.ai().complete(0,'test','JSON',{})
 def test_company_configuration_does_not_replace_global(self):
  a=self.ai();a.configure({'daily_calls':1},24);self.assertEqual(a.settings(24)['daily_calls'],1);self.assertNotEqual(a.settings(26)['daily_calls'],1)

class PrivateMailIsolation(unittest.TestCase):
 def test_public_mail_worker_does_not_claim_private_queue(self):
  from unittest.mock import Mock
  from cloud.mail_inbox import drain
  import tempfile
  with tempfile.TemporaryDirectory() as td,patch.dict(os.environ,{'DATABASE_URL':'','REQUIRE_POSTGRES':'false'}):
   s=Store(Path(td)/'db');r=Runtime(s)
   with s.db() as c:c.execute("INSERT INTO mail_ingress VALUES('private',24,'private-account','1','1','protected','2026-11-23T10:00:00+00:00','queued','','synthetic','2026-11-23T10:00:00+00:00')")
   with patch.object(r,'cfg',return_value={'inboxes':[{'id':'public-account'}]}),patch('cloud.mail_inbox.process') as process:drain(r);process.assert_not_called()
   with s.db() as c:self.assertEqual(c.execute('SELECT state FROM mail_ingress').fetchone()[0],'queued')
 def test_forged_email_from_never_creates_contact(self):
  from cloud.mailbox import process_message
  from email.parser import BytesParser
  from email import policy
  from cloud.core import now
  from unittest.mock import Mock
  raw=b'From: customer@example.test\nMessage-ID: <test>\n\nHello'
  r=Mock();msg=BytesParser(policy=policy.default).parsebytes(raw)
  self.assertEqual(process_message(r,{'id':'mail','user':'agent@example.test','sender_id':'em'},raw,msg,now()),'review');r.s.ingest.assert_not_called()

class ConcurrentMemoryTests(unittest.TestCase):
 def test_simultaneous_distinct_conversations_keep_every_event(self):
  with tempfile.TemporaryDirectory() as td,patch.dict(os.environ,{'DATABASE_URL':'','REQUIRE_POSTGRES':'false'}):
   s=Store(Path(td)/'db');Runtime(s);s.add_sender({'id':'wa','channel':'whatsapp','company':24,'external_id':'123','label':'Synthetic','enabled':True})
   def add(i):return s.ingest('wa','+34600000'+str(100+i%5),'parallel-'+str(i),'text',{'text':{'body':'Consulta sintética'}})
   with ThreadPoolExecutor(max_workers=5) as pool:rows=list(pool.map(add,range(20)))
   self.assertEqual(sum(bool(r['inserted']) for r in rows),20)
   with s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM events').fetchone()[0],20);self.assertEqual(c.execute('SELECT COUNT(*) FROM threads').fetchone()[0],5)
