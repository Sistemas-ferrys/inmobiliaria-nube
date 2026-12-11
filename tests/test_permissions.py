import unittest,tempfile,json,time,os
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch
from cloud.core import Store,now
from cloud.runtime import Runtime
from cloud.permissions import Permissions,OFFER
from cloud.intake import Intake

class PermissionTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.s=Store(Path(self.tmp.name)/'db');self.r=Runtime(self.s);self.p=Permissions(self.s)
  self.s.add_sender({'id':'wa','channel':'whatsapp','company':24,'external_id':'123','label':'Equipo','enabled':True})
  self.tid=self.s.thread('wa','+34600111222');self.s.control(self.tid,'automatic')
  with self.s.db() as c:self.t=dict(c.execute('SELECT * FROM threads WHERE id=?',(self.tid,)).fetchone())
 def tearDown(self):self.tmp.cleanup()
 def offer(self):
  text,metadata=self.p.attach_offer(self.t,'Hasta luego')
  self.r.stage('offer','reply','prior','wa',self.t['destination'],text,{'commercial_offer':metadata},24,{})
  with self.s.db() as c:
   c.execute("UPDATE outbound SET state='accepted' WHERE id='offer'");row=dict(c.execute("SELECT * FROM outbound WHERE id='offer'").fetchone())
  self.p.on_sent(row);return text
 def test_number_and_inquiry_not_permission(self):
  self.assertFalse(self.p.channel_allowed(24,self.t['destination']));self.assertFalse(self.p.marketing_allowed(24,self.t['destination'],42))
 def test_yes_without_sent_question_not_consent(self):
  self.assertIsNone(self.p.consume({'id':'1'},self.t,'SÍ'));self.assertIsNone(self.p.record(24,self.t['destination']))
 def test_unsent_question_cannot_opt_in(self):
  self.p.attach_offer(self.t,'Gracias');self.assertIsNone(self.p.consume({'id':'1'},self.t,'SÍ'));self.assertEqual(self.p.record(24,self.t['destination'])['state'],'offer_queued')
 def test_yes_has_literal_evidence_and_pending_odoo(self):
  self.offer();answer=self.p.consume({'id':'1'},self.t,'SÍ');record=self.p.record(24,self.t['destination'])
  self.assertIn('registrado',answer);self.assertEqual(record['state'],'accepted');self.assertEqual(record['response'],'SÍ');self.assertEqual(record['question'],OFFER);self.assertEqual(record['channel'],'whatsapp');self.assertFalse(self.p.marketing_allowed(24,self.t['destination'],42))
 def test_intervening_question_makes_bare_yes_ambiguous(self):
  self.offer();self.s.ingest('wa',self.t['destination'],'other','text',{'text':{'body':'¿Tiene ascensor?'}});self.assertIsNone(self.p.consume({'id':'next'},self.t,'Sí'))
 def test_refusal_never_reasked(self):
  self.offer();self.p.consume({'id':'1'},self.t,'NO');answer,metadata=self.p.attach_offer(self.t,'Otra consulta');self.assertIsNone(metadata);self.assertEqual(answer,'Otra consulta')
 def test_marketing_optout_keeps_service_automatic(self):
  self.offer();self.p.consume({'id':'1'},self.t,'SÍ');self.p.consume({'id':'2'},self.t,'BAJA')
  with self.s.db() as c:thread=c.execute('SELECT * FROM threads').fetchone()
  self.assertEqual(thread['control'],'automatic');self.assertFalse(thread['optout']);self.assertEqual(self.p.record(24,self.t['destination'])['state'],'revoked')
 def test_same_contact_once_month_across_accounts_and_channels(self):
  self.assertTrue(self.p.claim_month(24,42,'one'));self.assertTrue(self.p.claim_month(24,42,'one'));self.assertFalse(self.p.claim_month(24,42,'two'));self.assertTrue(self.p.claim_month(24,43,'two'))
 def test_company_permissions_do_not_leak(self):
  self.p.set_commercial(24,self.t['destination'],'accepted','SÍ','event',OFFER,42)
  with self.s.db() as c:c.execute("UPDATE commercial_consents SET sync_state='done'")
  self.assertTrue(self.p.marketing_allowed(24,self.t['destination'],42));self.assertFalse(self.p.marketing_allowed(26,self.t['destination'],42));self.assertFalse(self.p.marketing_allowed(24,'otro@example.com',42))
 def test_channel_proof_validated_and_separate(self):
  data={'company':24,'destination':self.t['destination'],'purpose':'service','accepted_at':now().isoformat(),'authorization_text':'Solicito atención de Patrimonio Plus por WhatsApp','evidence':'Formulario 123, aceptación explícita','verified':True}
  self.p.grant_channel(data,'admin');self.assertTrue(self.p.channel_allowed(24,self.t['destination']));self.assertFalse(self.p.channel_allowed(26,self.t['destination']));self.assertFalse(self.p.marketing_allowed(24,self.t['destination'],42))
  with self.assertRaises(ValueError):self.p.grant_channel({**data,'verified':False},'admin')
 def test_manual_chat_baja_recorded_without_automatic_reply(self):
  self.s.control(self.tid,'human');self.s.ingest('wa',self.t['destination'],'baja','text',{'text':{'body':'BAJA'}})
  self.assertEqual(self.p.record(24,self.t['destination'])['state'],'denied')
  with self.s.db() as c:self.assertEqual(c.execute('SELECT count(*) FROM outbound').fetchone()[0],0)
 def test_sync_failure_cannot_enable_marketing(self):
  self.p.set_commercial(24,self.t['destination'],'accepted','SÍ','event',OFFER,42)
  with patch('cloud.connections.odoo',side_effect=TimeoutError()):self.p.sync()
  self.assertFalse(self.p.marketing_allowed(24,self.t['destination'],42))
 def test_preferences_preserve_prior_values(self):
  self.p.update_preferences(24,self.t['destination'],{'zonas':['Sevilla']},42);self.p.update_preferences(24,self.t['destination'],{'precio_max':200000},42)
  self.assertEqual(json.loads(self.p.record(24,self.t['destination'])['preferences']),{'zonas':['Sevilla'],'precio_max':200000})
 def test_monthly_check_still_runs_if_snapshot_flag_disabled(self):
  self.s.campaign({'id':'c','name':'C','sender':'wa','company':24,'due':(now()+timedelta(days=1)).isoformat(),'destinations':[self.t['destination']],'content':{}});self.s.approve('c')
  self.r.stage('c1','campaign','c','wa',self.t['destination'],'Oferta BAJA',{'template':{'name':'test'}},24,{'contact_id':42})
  with self.s.db() as c:row=dict(c.execute('SELECT * FROM outbound').fetchone())
  with patch.dict(os.environ,{'SEND_ENABLED':'true','REQUIRE_APPROVAL_SNAPSHOTS':'false'}),patch('cloud.runtime.send') as send:self.r.dispatch(row);send.assert_not_called()

class IntakeTests(unittest.TestCase):
 setUp=PermissionTests.setUp
 tearDown=PermissionTests.tearDown
 def config(self):return {'companies':[24],'public_url':'https://bot.example','senders':[{'id':'wa','company':24,'channel':'whatsapp','display_phone_number':'+34600123456'},{'id':'email','company':24,'channel':'email'}]}
 def test_portal_phone_without_permission_prepares_manual_reply(self):
  row={'id':'x','company':24,'created':now().isoformat()};data={'route':{'whatsapp':'wa'},'phone':self.t['destination'],'origin':'idealista','reference':'REF','text':'Información'}
  with self.s.db() as c:c.execute("INSERT INTO portal_inquiries VALUES('x',24,?,'registered',42,80,?)",(json.dumps(data),now().isoformat()))
  with patch('cloud.intake.config',return_value=self.config()):Intake(self.r).route(row,data,{'contact_id':42,'lead_id':80})
  with self.s.db() as c:
   r=c.execute("SELECT * FROM portal_inquiries WHERE id='x'").fetchone();self.assertEqual(r['state'],'awaiting_portal_reply');self.assertIn('https://wa.me/34600123456',r['data']);self.assertEqual(c.execute('SELECT count(*) FROM outbound').fetchone()[0],0)
 def test_portal_email_is_preferred_over_unauthorized_whatsapp(self):
  self.s.add_sender({'id':'email','company':24,'channel':'email','external_id':'info@example.com','label':'Correo','enabled':True})
  row={'id':'x','company':24,'created':now().isoformat()};data={'id':'mid','route':{'whatsapp':'wa','email':'email'},'phone':self.t['destination'],'email':'client@example.com','origin':'fotocasa','reference':'REF','text':'Información'}
  with self.s.db() as c:c.execute("INSERT INTO portal_inquiries VALUES('x',24,?,'registered',42,80,?)",(json.dumps(data),now().isoformat()))
  with patch('cloud.intake.config',return_value=self.config()):Intake(self.r).route(row,data,{'contact_id':42,'lead_id':80})
  with self.s.db() as c:
   event=c.execute('SELECT * FROM events').fetchone();thread=c.execute('SELECT * FROM threads WHERE id=?',(event['thread'],)).fetchone();self.assertEqual(thread['sender'],'email');self.assertEqual(thread['destination'],'client@example.com')
 def test_failed_crm_contact_does_not_block_next_inquiry(self):
  for key in ('a','b'):
   with self.s.db() as c:c.execute("INSERT INTO portal_inquiries VALUES(?,24,?,'queued',NULL,NULL,?)",(key,json.dumps({'route':{},'origin':'idealista'}),now().isoformat()))
  with patch('cloud.intake.crm_register',side_effect=[ValueError('duplicate'),{'contact_id':42,'lead_id':80}]),patch.object(Intake,'route') as route:Intake(self.r).run();self.assertEqual(route.call_count,1)
  with self.s.db() as c:self.assertEqual(c.execute("SELECT state FROM portal_inquiries WHERE id='a'").fetchone()[0],'review')

class ConversationFlowTests(unittest.TestCase):
 setUp=PermissionTests.setUp
 tearDown=PermissionTests.tearDown
 def test_end_to_end_closing_yes_optout_without_ai_for_permissions(self):
  stamp=str(time.time());event=self.s.ingest('wa',self.t['destination'],'closing','text',{'text':{'body':'Gracias, eso es todo'},'timestamp':stamp})
  self.r.bind(self.tid,{'reference':'REF','name':'Persona','lead_id':80,'contact_id':42})
  with self.s.db() as c:e=dict(c.execute('SELECT * FROM events WHERE id=?',('wa:closing',)).fetchone())
  def engine(action,**kwargs):
   if action=='context':return {'allowed':True,'property':{'id':1,'values':{},'ofertable':True},'contact':{'id':42},'history':[]}
   if action=='reserve':return {'enviar':True,'id':'engine-id','texto':kwargs['event']['mensaje_enviado']}
   return {'ok':True}
  answer={'texto':'De acuerdo, gracias.','resumen':'Consulta terminada','motivo':'','baja':False,'finalizada':True}
  with patch('cloud.runtime.gateway',side_effect=engine),patch('cloud.ai.generate',return_value=(answer,{'cached':True})) as ai,patch.object(self.r,'cfg',return_value={'senders':[{'id':'wa','channel':'whatsapp','company':24}]}):
   self.r.process_event(e)
   with self.s.db() as c:row=dict(c.execute('SELECT * FROM outbound').fetchone())
   self.assertIn(OFFER,row['text']);self.assertEqual(self.p.record(24,self.t['destination'])['state'],'offer_queued')
   with patch.dict(os.environ,{'SEND_ENABLED':'true'}),patch('cloud.runtime.send',return_value=('wamid.1','accepted')):self.r.dispatch(row)
   self.assertEqual(self.p.record(24,self.t['destination'])['state'],'asked')
   self.s.ingest('wa',self.t['destination'],'yes','text',{'text':{'body':'SÍ'},'timestamp':str(time.time())})
   with self.s.db() as c:yes=dict(c.execute("SELECT * FROM events WHERE id='wa:yes'").fetchone())
   self.r.process_event(yes);self.assertEqual(ai.call_count,1)
   self.assertEqual(self.p.record(24,self.t['destination'])['state'],'accepted')
   self.s.ingest('wa',self.t['destination'],'stop','text',{'text':{'body':'BAJA'},'timestamp':str(time.time())})
   with self.s.db() as c:stop=dict(c.execute("SELECT * FROM events WHERE id='wa:stop'").fetchone())
   self.r.process_event(stop);self.assertEqual(ai.call_count,1);self.assertEqual(self.p.record(24,self.t['destination'])['state'],'revoked')

class ParserTests(unittest.TestCase):
 def test_fotocasa_labeled_phone_and_name_not_helpdesk(self):
  from cloud.core import parse_eml
  raw='From: Avisos <contacto@fotocasa.pro>\nSubject: Consulta Ref: REF\nContent-Type: text/plain; charset=utf-8\n\nNombre: Persona Apellido\nTeléfono: 600 111 222\nQuiero información\nAyuda +34 900 000 000'.encode()
  result=parse_eml(raw);self.assertEqual(result['phone'],'+34600111222');self.assertEqual(result['name'],'Persona Apellido')
 def test_portal_relay_email_not_treated_as_client(self):
  from cloud.core import parse_eml
  result=parse_eml(b'From: aviso@idealista.com\nReply-To: info@fotocasa.es\nSubject: Mensaje\n\nAyuda +34 900 000 000');self.assertEqual(result['email'],'');self.assertEqual(result['phone'],'')
