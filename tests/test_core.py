import base64
from datetime import datetime,timedelta,timezone
import hashlib,hmac,json
import tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer
from cloud.core import Store,phone,parse_eml,MADRID
from cloud.server import handler

class CoreTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.s=Store(Path(self.tmp.name)/'db.sqlite')
  self.sender={'id':'wa','label':'Comercial','channel':'whatsapp','company':24,'external_id':'123','profile':'Comercial','enabled':True}
  self.s.add_sender(self.sender);self.clock=datetime(2026,10,30,8,tzinfo=timezone.utc)
 def tearDown(self):self.tmp.cleanup()
 def create(self,id='campaign',**kw):
  d={'id':id,'name':'Campaña','sender':'wa','company':24,'due':(self.clock+timedelta(days=2)).isoformat(),'destinations':['+34600111222','+34600111222'],'content':{'text':'Prueba'}};d.update(kw);self.s.campaign(d,self.clock)
 def test_foreign_phone(self):self.assertEqual(phone('+48 607 240 646'),'+48607240646')
 def test_invalid_phone(self):
  with self.assertRaises(ValueError):phone('123')
 def test_new_thread_manual(self):
  r=self.s.ingest('wa','+34600111222','1','text',{});self.assertEqual(r['state'],'manual')
 def test_mark_chatbot(self):
  t=self.s.thread('wa','+34600111222');self.s.control(t,'automatic');self.assertEqual(self.s.ingest('wa','+34600111222','2','text',{})['state'],'queued')
 def test_dedupe_webhook(self):
  self.assertTrue(self.s.ingest('wa','+34600111222','1','text',{})['inserted']);self.assertFalse(self.s.ingest('wa','+34600111222','1','text',{})['inserted'])
 def test_media_review_no_reply(self):
  self.s.ingest('wa','+34600111222','a','audio',{});self.assertEqual(len(self.s.snapshot()['incidents']),1)
 def test_optout_cannot_reactivate(self):
  t=self.s.thread('wa','+34600111222');self.s.stop(t)
  with self.assertRaises(ValueError):self.s.control(t,'automatic')
 def test_sender_identity_immutable(self):
  with self.assertRaises(ValueError):self.s.add_sender({**self.sender,'external_id':'456'})
 def test_company_isolation(self):
  with self.assertRaises(ValueError):self.create(company=31)
 def test_duplicate_recipients_once(self):
  self.create();self.assertEqual(len(self.s.snapshot()['jobs']),1)
 def test_expired_unapproved(self):
  self.create();self.s.tick(self.clock+timedelta(days=3));self.assertEqual(self.s.snapshot()['campaigns'][0]['state'],'expired');self.assertEqual(self.s.snapshot()['jobs'][0]['state'],'pending')
 def test_approve_past_rejected(self):
  self.create()
  with self.assertRaises(ValueError):self.s.approve('campaign',self.clock+timedelta(days=3))
 def test_approval_simulation_only(self):
  self.create();self.s.approve('campaign',self.clock);self.s.tick(self.clock+timedelta(days=3));self.s.tick(self.clock+timedelta(days=3));self.assertEqual(self.s.snapshot()['jobs'][0]['state'],'simulated')
 def test_pause(self):
  self.create();self.s.approve('campaign',self.clock);self.s.change_campaign('campaign','pause');self.s.tick(self.clock+timedelta(days=3));self.assertEqual(self.s.snapshot()['jobs'][0]['state'],'pending')
 def test_cancel(self):
  self.create();self.s.change_campaign('campaign','cancel');self.assertEqual(self.s.snapshot()['jobs'][0]['state'],'cancelled')
 def test_budget_limit(self):
  self.create();self.s.approve('campaign',self.clock);self.s.configure('budget',{'forecast_eur':101,'authorized_eur':100});self.s.tick(self.clock+timedelta(days=3));self.assertEqual(self.s.snapshot()['campaigns'][0]['state'],'budget_hold')
 def test_hard_ceiling(self):
  self.create();self.s.approve('campaign',self.clock);self.s.configure('budget',{'forecast_eur':201,'authorized_eur':300});self.s.tick(self.clock+timedelta(days=3));self.assertEqual(self.s.snapshot()['campaigns'][0]['state'],'budget_hold')
 def test_monthly_once(self):
  self.s.tick(self.clock);self.s.tick(self.clock);self.assertEqual(len(self.s.snapshot()['incidents']),1)
 def test_madrid_dst(self):
  self.assertEqual(datetime(2027,7,1,10,tzinfo=MADRID).astimezone(timezone.utc).hour,8);self.assertEqual(datetime(2027,1,1,10,tzinfo=MADRID).astimezone(timezone.utc).hour,9)
 def test_appointment_requires_team(self):
  with self.assertRaises(ValueError):self.s.appointment({'confirmed_by_team':False})
 def test_appointment_unassigned_pending(self):
  self.s.appointment({'id':'visit','confirmed_by_team':True,'property_id':42,'start':'2027-01-01T10:00:00+01:00','stop':'2027-01-01T10:30:00+01:00'});r=self.s.snapshot()['appointments'][0];self.assertEqual(r['state'],'pending_odoo');self.assertNotIn('user_id',json.loads(r['detail']))
 def test_persistence_restart(self):
  self.create();s2=Store(Path(self.tmp.name)/'db.sqlite');self.assertEqual(len(s2.snapshot()['campaigns']),1)
 def signed(self,value):
  raw=json.dumps({'entry':[{'changes':[{'value':{'metadata':{'phone_number_id':'123'},**value}}]}]}).encode();return raw,'sha256='+hmac.new(b'secret',raw,hashlib.sha256).hexdigest()
 def test_signed_meta(self):
  raw,sig=self.signed({'messages':[{'id':'wamid.1','from':'48607240646','type':'text','text':{'body':'Hola'}}]});self.s.webhook(raw,sig,'secret');self.assertEqual(self.s.snapshot()['threads'][0]['destination'],'+48607240646')
 def test_invalid_signature_no_side_effects(self):
  raw,sig=self.signed({})
  with self.assertRaises(PermissionError):self.s.webhook(raw,'sha256=bad','secret')
  self.assertEqual(len(self.s.snapshot()['events']),0)
 def test_manual_echo_handoff(self):
  t=self.s.thread('wa','+34600111222');self.s.control(t,'automatic');raw,sig=self.signed({'message_echoes':[{'to':'34600111222','id':'echo1'}]});self.s.webhook(raw,sig,'secret');self.assertEqual(self.s.snapshot()['threads'][0]['control'],'human')
 def test_eml_does_not_choose_footer_phone(self):
  raw=b'From: Fotocasa Pro <cliente@fotocasa.pro>\nReply-To: client@example.com\nSubject: Contacto De Milanuncios\nContent-Type: text/html; charset=utf-8\n\n<style>bad</style>Referencia: PTOPOETA <p>Nombre: Persona</p> Ayuda +34 900 823 825'
  d=parse_eml(raw);self.assertEqual(d['phone'],'');self.assertEqual(d['origin'],'milanuncios');self.assertEqual(d['email'],'client@example.com');self.assertNotIn('bad',d['text'])
 def test_same_phone_distinct_company_not_merged(self):
  self.s.add_sender({**self.sender,'id':'wa2','company':31,'external_id':'456'});self.assertNotEqual(self.s.thread('wa','+34600111222'),self.s.thread('wa2','+34600111222'))

 def test_optout_before_new_campaign(self):
  t=self.s.thread('wa','+34600111222');self.s.stop(t);self.create();self.s.approve('campaign',self.clock);self.s.tick(self.clock+timedelta(days=3));self.assertEqual(self.s.snapshot()['jobs'][0]['state'],'cancelled')
 def test_human_control_does_not_block_campaign(self):
  t=self.s.thread('wa','+34600111222');self.s.control(t,'human');self.create();self.s.approve('campaign',self.clock);self.s.tick(self.clock+timedelta(days=3));self.assertEqual(self.s.snapshot()['jobs'][0]['state'],'simulated')
 def test_monthly_next_year(self):
  self.s.tick(datetime(2026,12,25,12,tzinfo=timezone.utc));self.assertEqual(self.s.snapshot()['incidents'][0]['id'],'monthly:2027-01')
 def test_declared_status_stored_without_reply(self):
  raw,sig=self.signed({'statuses':[{'id':'outgoing','status':'read','timestamp':'123'}]});self.s.webhook(raw,sig,'secret');self.s.webhook(raw,sig,'secret');self.assertEqual(len(self.s.snapshot()['events']),1);self.assertEqual(len(self.s.snapshot()['threads']),0)

class HTTPTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name)/'db.sqlite');self.server=ThreadingHTTPServer(('127.0.0.1',0),handler(self.store,'correct-password-123','secret','verify'))
  self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start();self.url='http://127.0.0.1:'+str(self.server.server_port)
 def tearDown(self):self.server.shutdown();self.server.server_close();self.tmp.cleanup()
 def test_auth_required(self):
  with self.assertRaises(HTTPError) as e:urlopen(self.url+'/api/state')
  self.assertEqual(e.exception.code,401)
 def test_verify_challenge(self):self.assertEqual(urlopen(self.url+'/webhooks/meta?hub.mode=subscribe&hub.verify_token=verify&hub.challenge=abc').read(),b'abc')
 def test_csrf_rejected(self):
  req=Request(self.url+'/api/settings',data=b'{}',headers={'Authorization':'Basic '+base64.b64encode(b'equipo:correct-password-123').decode(),'Content-Type':'application/json'})
  with self.assertRaises(HTTPError) as e:urlopen(req)
  self.assertEqual(e.exception.code,403)
 def test_health_explicit_simulation(self):self.assertFalse(json.load(urlopen(self.url+'/health'))['external_sends'])

if __name__=='__main__':unittest.main()
