import os,tempfile,json,unittest,secrets,hashlib,hmac,time
from pathlib import Path
from datetime import datetime,timedelta,timezone
from unittest.mock import patch
from cloud.core import Store,now
from cloud.runtime import Runtime
from cloud.diffusion import Diffusion
from cloud.ai import AI,QuotaPending
from cloud.documents import Documents
from cloud.campaign_guard import approve,allowed,invalidate_prepared

class ExtendedTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.env=patch.dict(os.environ,{'DATA_DIR':self.tmp.name,'DATABASE_URL':'','REQUIRE_POSTGRES':'false','SEND_ENABLED':'false','INTEGRATION_MASTER_KEY':basekey()});self.env.start()
  self.s=Store(Path(self.tmp.name)/'db');self.r=Runtime(self.s);self.d=Diffusion(self.s)
  self.s.configure('ai',{'provider':'groq','input_microusd_per_million':100000,'output_microusd_per_million':400000})
  with self.s.db() as c:c.execute("INSERT INTO assets VALUES('a',24,12,'P01','{}',1,?,'approved')",(now().isoformat(),))
  self.cid=self.d.channel({'company':24,'name':'Grupo permitido','kind':'whatsapp','mode':'manual','config':{'permission_confirmed':True}})['id']
 def tearDown(self):self.env.stop();self.tmp.cleanup()
 def post(self,**overrides):
  d={'company':24,'asset':'a','channel':self.cid,'text':'Oferta autorizada','due':now().isoformat(),'config':{'rules_confirmed':True,'geography_confirmed':True},**overrides};return self.d.save(d,'editor')['id']
 def authorize(self,id):self.s.configure('diffusion_approver_id','armando');self.d.approve(id,'armando','approver')
 def test_manual_not_reported_as_api(self):
  key=self.post();self.authorize(key);result=self.d.execute(key);self.assertEqual(result['state'],'manual_pending')
  result=self.d.execute(key,manual=True,evidence='Publicado manualmente en el grupo');self.assertEqual(result['state'],'manual_done')
 def test_wrong_approver_rejected(self):
  key=self.post();self.s.configure('diffusion_approver_id','armando')
  with self.assertRaises(PermissionError):self.d.approve(key,'otro','admin')
 def test_material_changed_after_approval_rejected(self):
  key=self.post();self.authorize(key)
  with self.s.db() as c:c.execute("UPDATE publications SET text='Cambiado' WHERE id=?",(key,))
  with self.assertRaises(ValueError):self.d.execute(key,True,'Confirmado')
 def test_company_cannot_be_changed(self):
  with self.assertRaises(ValueError):self.d.channel({'id':self.cid,'company':26,'name':'Cambio','kind':'whatsapp','mode':'manual','config':{}})
 def test_excluded_channel_never_posts(self):
  ch=self.d.channel({'company':24,'name':'Prohibido','kind':'whatsapp','mode':'excluded','config':{'permission_confirmed':True}})['id']
  with self.assertRaises(ValueError):self.post(channel=ch)
 def test_one_post_per_group_and_day(self):
  first=self.post();self.authorize(first);self.d.execute(first,True,'Confirmado')
  with self.s.db() as c:c.execute("INSERT INTO assets VALUES('b',24,13,'P02','{}',1,?,'approved')",(now().isoformat(),))
  second=self.post(asset='b')
  with self.assertRaises(ValueError):self.authorize(second)
 def test_fourteen_day_cooldown(self):
  first=self.post();self.authorize(first);self.d.execute(first,True,'Confirmado')
  future=now()+timedelta(days=13);second=self.post(due=future.isoformat())
  with self.assertRaises(ValueError):self.authorize(second)
 def test_zona3_only_campus_url(self):
  cid=self.d.channel({'company':24,'name':'Zona3','kind':'whatsapp','mode':'campus_link','config':{'permission_confirmed':True,'campus_host':'campus.example'}})['id']
  key=self.post(channel=cid,text='Oferta y enlace',config={'rules_confirmed':True,'geography_confirmed':True,'campus_url':'https://campus.example/oferta'})
  with self.assertRaises(ValueError):self.authorize(key)
 def test_schedules_are_once_daily_madrid(self):
  clock=datetime(2026,11,5,14,0,tzinfo=timezone.utc)
  with patch('cloud.diffusion.now',return_value=clock):self.d.daily([24]);self.d.daily([24])
  with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM scheduled_runs').fetchone()[0],2)
 def test_ai_uses_cache_and_no_second_charge(self):
  ai=AI(self.s);ai.configure({'model':'configured-model','free_account_confirmed':True})
  with patch.object(ai,'request',return_value=({'answer':'ok'},{'prompt_tokens':12,'completion_tokens':4})) as provider:
   ai.complete(24,'test','JSON',{'q':'hola'});answer,usage=ai.complete(24,'test','JSON',{'q':'hola'});self.assertTrue(usage['cached']);self.assertEqual(provider.call_count,1)
 def test_ai_quota_never_calls_provider(self):
  ai=AI(self.s);ai.configure({'model':'configured-model','free_account_confirmed':True,'daily_tokens':1})
  with patch.object(ai,'request') as provider:
   with self.assertRaises(QuotaPending):ai.complete(24,'test','JSON',{'q':'hola'})
   provider.assert_not_called()
 def test_groq_paid_not_silently_enabled(self):
  ai=AI(self.s);ai.configure({'model':'configured-model'})
  with self.assertRaises(ValueError):ai.complete(24,'test','JSON',{})
 def test_ollama_fallback_only_when_configured(self):
  ai=AI(self.s);ai.configure({'model':'configured-model','free_account_confirmed':True,'fallback':'ollama','fallback_model':'local-model','fallback_privacy_approved':True})
  with patch.dict(os.environ,{'OLLAMA_ENABLED':'false'}),patch.object(ai,'request',side_effect=QuotaPending('cuota')) as provider:
   with self.assertRaises(QuotaPending):ai.complete(24,'test','JSON',{})
   self.assertEqual(provider.call_count,1)
 def test_explicit_ollama_fallback(self):
  ai=AI(self.s);ai.configure({'model':'configured-model','free_account_confirmed':True,'fallback':'ollama','fallback_model':'local-model','fallback_privacy_approved':True})
  with patch.dict(os.environ,{'OLLAMA_ENABLED':'true'}),patch.object(ai,'request',side_effect=[QuotaPending('cuota'),({'answer':'local'},{})]) as provider:
   answer,usage=ai.complete(24,'test','JSON',{});self.assertEqual(answer['answer'],'local');self.assertEqual(provider.call_count,2)
 def test_schema_response_invalid_is_not_sent(self):
  ai=AI(self.s);ai.configure({'model':'configured-model','free_account_confirmed':True})
  with patch.object(ai,'request',return_value=({'secret':'invalid'},{})):
   with self.assertRaises(Exception):ai.complete(24,'test','JSON',{}, {'type':'object','required':['texto']})
  with self.s.db() as c:self.assertEqual(c.execute('SELECT state FROM ai_requests').fetchone()[0],'pending')
 def test_vault_encrypted_at_rest(self):
  from cloud.vault import put,get,location
  put('TEST_PROVIDER_TOKEN','token-ficticio');self.assertEqual(get('TEST_PROVIDER_TOKEN'),'token-ficticio');self.assertNotIn(b'token-ficticio',location().read_bytes())
 def test_documents_deduplication_and_private_storage(self):
  from pypdf import PdfWriter
  import io
  output=io.BytesIO();writer=PdfWriter();writer.add_blank_page(200,200);writer.write(output)
  docs=Documents(self.s);result=docs.upload(24,'dossier.pdf',output.getvalue(),'a');again=docs.upload(24,'otro.pdf',output.getvalue(),'a')
  self.assertTrue(again['duplicate']);self.assertEqual(again['id'],result['id']);self.assertEqual(result['state'],'needs_ocr')
 def test_pdf_validation_requires_all_checks(self):
  with self.assertRaises(ValueError):Documents(self.s).validate('unknown',{'precio':'100'}, {},'test')
 def test_malformed_pdf_does_not_become_public(self):
  with self.assertRaises(ValueError):Documents(self.s).upload(24,'d.pdf',b'<html>not PDF</html>')
 def test_restart_does_not_repeat_community_send(self):
  from cloud.extensions import recover
  key=self.post()
  with self.s.db() as c:c.execute("UPDATE publications SET state='sending' WHERE id=?",(key,))
  recover(self.s)
  with self.s.db() as c:self.assertEqual(c.execute('SELECT state FROM publications WHERE id=?',(key,)).fetchone()[0],'uncertain')
 def test_campaign_edit_clears_only_unsent_payload(self):
  self.s.add_sender({'id':'mail','label':'Correo','channel':'email','company':24,'external_id':'commercial@example.test','enabled':True})
  self.s.campaign({'id':'campaign','name':'C','sender':'mail','company':24,'due':(now()+timedelta(days=1)).isoformat(),'destinations':['a@example.test'],'content':{}})
  with self.s.db() as c:jid=c.execute('SELECT id FROM jobs').fetchone()[0]
  self.r.stage(jid,'campaign','campaign','mail','a@example.test','Texto antiguo',{},24,{})
  self.r.stage('accepted','campaign','campaign','mail','b@example.test','Enviado',{},24,{})
  with self.s.db() as c:
   c.execute("UPDATE outbound SET state='accepted' WHERE id='accepted'");invalidate_prepared(c,'campaign')
   self.assertIsNone(c.execute('SELECT id FROM outbound WHERE id=?',(jid,)).fetchone());self.assertIsNotNone(c.execute("SELECT id FROM outbound WHERE id='accepted'").fetchone())
 def test_signed_mailgun_observation_is_not_response(self):
  from cloud.tracking import mailgun
  self.r.stage('mail','campaign','c','sender','person@example.test','hola',{},24,{})
  with self.s.db() as c:c.execute("UPDATE outbound SET provider_id='<message@test>' WHERE id='mail'")
  stamp=str(int(time.time()));signature=hmac.new(b'fake-key',(stamp+'token').encode(),hashlib.sha256).hexdigest();payload={'signature':{'timestamp':stamp,'token':'token','signature':signature},'event-data':{'id':'event','event':'opened','message':{'headers':{'message-id':'message@test'}}}}
  with patch.dict(os.environ,{'MAILGUN_WEBHOOK_SIGNING_KEY':'fake-key'}):mailgun(self.s,payload);mailgun(self.s,payload)
  with self.s.db() as c:
   self.assertEqual(c.execute('SELECT COUNT(*) FROM provider_observations').fetchone()[0],1);self.assertEqual(c.execute('SELECT COUNT(*) FROM email_replies').fetchone()[0],0)
 def test_forged_mailgun_rejected(self):
  from cloud.tracking import mailgun
  with self.assertRaises(PermissionError):mailgun(self.s,{})

def basekey():
 from cryptography.fernet import Fernet
 return Fernet.generate_key().decode()
