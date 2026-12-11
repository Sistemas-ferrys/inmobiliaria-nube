import json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from cloud.core import Store
from cloud.runtime import Runtime
from cloud.v3.telegram import ingest,drain
from cloud.v3.conversation import handoff

class Channels(unittest.TestCase):
 def setUp(self):
  self.t=tempfile.TemporaryDirectory();self.p=patch.dict(os.environ,{'DATABASE_URL':'','APP_SCHEMA_MANAGED':'false','REQUIRE_POSTGRES':'false','DEPLOYMENT_ROLE':'legacy','DATA_DIR':self.t.name,'SEND_ENABLED':'false','SIMULATION_MODE':'true'});self.p.start();self.s=Store(Path(self.t.name)/'db');self.r=Runtime(self.s)
  self.a={'id':'tg1','company':24,'channel':'telegram','label':'Bot1','external_id':'111','profile':'Comercial','enabled':True,'chatbot_enabled':True};self.s.add_sender(self.a)
  self.config={'companies':[24,26],'senders':[self.a],'inboxes':[]}
  self.c=patch.object(self.r,'cfg',return_value=self.config);self.c.start()
 def tearDown(self):self.c.stop();self.p.stop();self.t.cleanup()
 def update(self,uid=1,chat=100,text='Hola'):return {'update_id':uid,'message':{'message_id':uid,'chat':{'id':chat,'type':'private'},'from':{'id':chat,'first_name':'Prueba'},'date':1795860000,'text':text}}
 def enable(self,name,company=24):
  with self.s.db() as c:c.execute('INSERT OR REPLACE INTO v3_modules VALUES(?,?,1,?,?)',(company,name,'admin','2026-11-28'))
 def test_two_clients_and_replayed_updates_are_independent(self):
  ingest(self.r,self.a,[self.update(1,100),self.update(2,200),self.update(1,100)])
  with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM threads').fetchone()[0],2);self.assertEqual(c.execute('SELECT COUNT(*) FROM events').fetchone()[0],2)
 def test_bot_and_company_cannot_be_reassigned(self):
  with self.assertRaises(ValueError):self.s.add_sender({**self.a,'company':26})
  with self.assertRaises(ValueError):self.s.add_sender({**self.a,'id':'tg2','company':26})
 def test_human_handoff_is_not_reenabled_by_new_message(self):
  ingest(self.r,self.a,[self.update()]);thread=self.s.thread('tg1','100');self.s.control(thread,'human');ingest(self.r,self.a,[self.update(2,text='Otra pregunta')])
  with self.s.db() as c:self.assertEqual(c.execute('SELECT control FROM threads').fetchone()[0],'human')
 def test_optout_is_not_undone_by_transport(self):
  ingest(self.r,self.a,[self.update()]);thread=self.s.thread('tg1','100');self.s.stop(thread);ingest(self.r,self.a,[self.update(2)])
  with self.s.db() as c:self.assertEqual(c.execute('SELECT optout FROM threads').fetchone()[0],1)
 def test_private_chats_only_and_groups_ignored(self):
  update=self.update();update['message']['chat']['type']='group';ingest(self.r,self.a,[update])
  with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM events').fetchone()[0],0)
 def test_shared_runtime_generates_and_dispatches_once(self):
  self.enable('telegram_reply');ingest(self.r,self.a,[self.update()])
  with patch('cloud.runtime.send',return_value=('42','accepted')) as send:drain(self.r);drain(self.r);self.assertEqual(send.call_count,1)
  with self.s.db() as c:self.assertEqual(c.execute('SELECT state FROM outbound').fetchone()[0],'accepted')
 def test_uncertain_telegram_delivery_is_never_blindly_retried(self):
  self.enable('telegram_reply');ingest(self.r,self.a,[self.update()])
  with patch('cloud.runtime.send',side_effect=TimeoutError) as send:drain(self.r);drain(self.r);self.assertEqual(send.call_count,1)
  with self.s.db() as c:self.assertEqual(c.execute('SELECT state FROM outbound').fetchone()[0],'uncertain')
 def test_handoff_creates_one_case_and_one_receipt(self):
  self.enable('telegram_reply');ingest(self.r,self.a,[self.update(text='Quiero hablar con una persona')])
  with patch('cloud.runtime.send',return_value=('42','accepted')) as send:drain(self.r);self.assertEqual(send.call_count,1)
  with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM v3_cases').fetchone()[0],1);self.assertEqual(c.execute('SELECT control FROM threads').fetchone()[0],'human')
 def test_official_send_adapter_blocks_in_simulation(self):
  from cloud.connections import send
  with patch('cloud.connections.config',return_value=self.config),patch('cloud.community_api.telegram') as transport:
   with self.assertRaises(PermissionError):send(self.a,'100','Hola',{},reply=True)
   transport.assert_not_called()
 def test_public_property_uses_same_fact_guard_and_rechecks_before_send(self):
  self.enable('telegram_reply');ingest(self.r,self.a,[self.update(text='Cual es el precio del alquiler?')]);thread=self.s.thread('tg1','100');self.r.bind(thread,{'reference':'CASA-1'})
  ctx={'allowed':True,'company_id':24,'property':{'id':5,'ofertable':True,'values':{'referencia':'CASA-1','operacion':'alquiler','precio_alquiler':800}}}
  with patch('cloud.v3.conversation.gateway',return_value=ctx),patch('cloud.v3.conversation.generate',return_value=({'texto':'El alquiler cuesta 800 € al mes.','motivo':''},{})):
   with self.s.db() as c:event=dict(c.execute('SELECT * FROM events').fetchone())
   self.r.process_event(event)
  with self.s.db() as c:out=dict(c.execute('SELECT * FROM outbound').fetchone())
  self.assertIn('factual_guard',json.loads(out['content']))
  with patch('cloud.runtime.gateway',return_value={**ctx,'allowed':False}),patch('cloud.runtime.send') as send:self.r.dispatch(out);send.assert_not_called()
  with self.s.db() as c:self.assertEqual(c.execute('SELECT state FROM outbound').fetchone()[0],'blocked_not_sent')
 def test_disabled_module_cannot_be_processed_by_legacy_loop(self):
  ingest(self.r,self.a,[self.update()])
  with self.s.db() as c:event=dict(c.execute('SELECT * FROM events').fetchone())
  self.r.process_event(event)
  with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM outbound').fetchone()[0],0)
 def test_five_backed_off_clients_do_not_starve_the_next_client(self):
  import time
  self.enable('telegram_reply');ingest(self.r,self.a,[self.update(n,n+100) for n in range(1,7)])
  with self.s.db() as c:
   rows=list(c.execute('SELECT id FROM events ORDER BY created,id'))
   for row in rows[:5]:c.execute('INSERT OR REPLACE INTO attempts VALUES(?,1,?)',(row[0],time.time()+600))
  with patch('cloud.runtime.send',return_value=('42','accepted')) as send:drain(self.r);self.assertEqual(send.call_count,1)
