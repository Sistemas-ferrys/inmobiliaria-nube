"""Local AI/origin, privacy and recovered FAQ regressions; no real providers."""
import io,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from cloud.ai import AI,ollama_endpoint,generate
from cloud.response_guard import guarded_answer,sanitized_facts,verified_preferences
from cloud.core import Store,now
from cloud.runtime import Runtime

def context():
 return {'allowed':True,'company_id':24,'property':{'id':7,'ofertable':True,'values':{'referencia':'REF-7','operacion':'alquiler','zona':'Jerez','precio_alquiler':800}}}

class LocalIAContract(unittest.TestCase):
 def test_windows_host_is_allowed_only_in_explicit_local_environment(self):
  with patch.dict(os.environ,{'DEPLOYMENT_ENV':'local','OLLAMA_URL':'http://host.docker.internal:11434'}):self.assertEqual(ollama_endpoint(),'http://host.docker.internal:11434')
  for deployment in ('oracle','production',''):
   with self.subTest(deployment=deployment),patch.dict(os.environ,{'DEPLOYMENT_ENV':deployment,'OLLAMA_URL':'http://host.docker.internal:11434'}):
    with self.assertRaises(ValueError):ollama_endpoint()
 def test_local_origin_cannot_be_replaced_with_metadata_or_other_host(self):
  for origin in ('http://127.0.0.1:11434','http://169.254.169.254','http://host.docker.internal:11434.evil.test','https://evil.test','http://host.docker.internal:11434/'):
   with self.subTest(origin=origin),patch.dict(os.environ,{'DEPLOYMENT_ENV':'local','OLLAMA_URL':origin}):
    with self.assertRaises(ValueError):ollama_endpoint()
 def test_qwen_model_request_uses_windows_origin_without_download_or_paid_fallback(self):
  body={'message':{'content':'{"preferencias":{}}'},'prompt_eval_count':2,'eval_count':3}
  stream=io.BytesIO(json.dumps(body).encode());opener=Mock();opener.open.return_value=stream
  with patch.dict(os.environ,{'DEPLOYMENT_ENV':'local','OLLAMA_ENABLED':'true','OLLAMA_URL':'http://host.docker.internal:11434'}),patch('cloud.ai.build_opener',return_value=opener):
   answer,usage=AI(None).request('ollama','qwen2.5:3b',[],100)
  request=opener.open.call_args.args[0];data=json.loads(request.data)
  self.assertEqual(request.full_url,'http://host.docker.internal:11434/api/chat');self.assertEqual(data['model'],'qwen2.5:3b');self.assertFalse(data['stream']);self.assertEqual(answer,{'preferencias':{}})
 def test_oracle_keeps_internal_ollama_origin(self):
  with patch.dict(os.environ,{'DEPLOYMENT_ENV':'oracle','OLLAMA_URL':'http://ollama:11434'}):self.assertEqual(ollama_endpoint(),'http://ollama:11434')
 def test_external_models_need_separate_authorization_and_are_never_used_in_simulation(self):
  for settings in ({'SIMULATION_MODE':'true','ALLOW_PAID_AI':'true','EXTERNAL_ACTIONS_AUTHORIZED':'true'},{'SIMULATION_MODE':'false','ALLOW_PAID_AI':'false','EXTERNAL_ACTIONS_AUTHORIZED':'true'},{'SIMULATION_MODE':'false','ALLOW_PAID_AI':'true','EXTERNAL_ACTIONS_AUTHORIZED':'false'}):
   for provider in ('groq','gemini'):
    with self.subTest(settings=settings,provider=provider),patch.dict(os.environ,settings),patch('cloud.safe_http.json_request') as network:
     with self.assertRaises(ValueError):AI(None).request(provider,'fake-model',[],100)
     network.assert_not_called()
 def test_no_cloud_model_variants_can_trigger_a_remote_model(self):
  with patch.dict(os.environ,{'DEPLOYMENT_ENV':'local','OLLAMA_ENABLED':'true','OLLAMA_URL':'http://host.docker.internal:11434'}),patch('cloud.ai.build_opener') as opener:
   for model in ('qwen3:cloud','qwen3-cloud','x:latest-cloud'):
    with self.assertRaises(ValueError):AI(None).request('ollama',model,[],100)
   opener.assert_not_called()
 def test_typed_context_rejects_secret_prose_disguised_as_public_fact(self):
  values={'referencia':'REF-7','precio_venta':'GB82WEST12345698765432','zona':'persona@example.test','dormitorios':{'private':'secret'},'operacion':'propietario secreto','ascensor':'token privado','password':'never allowed'}
  safe=sanitized_facts(values)
  self.assertEqual(safe,{'referencia':'REF-7','precio_venta':None,'zona':None,'dormitorios':None,'operacion':None,'ascensor':None})
 def test_typed_context_is_sanitized_before_any_model_call(self):
  ctx=context();ctx['property']['values']['dormitorios']={'secret':'hidden'}
  store=Mock();store.setting.return_value={}
  with patch('cloud.ai.AI.complete',return_value=({'texto':'ignored','resumen':'','motivo':'','baja':False},{'cached':True})) as complete:
   generate(store,ctx,'Busco alquiler en Jerez hasta 800 euros','Private arbitrary profile')
  data=complete.call_args.args[3]
  self.assertNotIn('hidden',json.dumps(data));self.assertNotIn('Private arbitrary profile',json.dumps(data));self.assertIsNone(data['datos']['dormitorios'])
 def test_ambiguous_positive_operations_and_budgets_are_not_saved(self):
  query='Busco alquiler en Madrid. Quiero comprar en Sevilla. Presupuesto 800 euros. Presupuesto 900 euros.'
  self.assertEqual(verified_preferences({'operacion':'alquiler','precio_max':800},query),{})
 def test_property_approval_must_be_boolean(self):
  for value in (1,'true',None,False):
   ctx=context();ctx['property']['ofertable']=value
   with self.assertRaises(ValueError):guarded_answer(ctx,'Precio',{})

class KnowledgeRecovery(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.env=patch.dict(os.environ,{'DATABASE_URL':'','REQUIRE_POSTGRES':'false','APP_SCHEMA_MANAGED':'false','DEPLOYMENT_ROLE':'legacy','DATA_DIR':self.tmp.name});self.env.start()
  self.s=Store(Path(self.tmp.name)/'db');self.r=Runtime(self.s)
  self.s.add_sender({'id':'wa','channel':'whatsapp','company':24,'label':'TEST','external_id':'123456','enabled':True})
  self.thread=self.s.thread('wa','+34600111222');self.s.control(self.thread,'automatic')
 def tearDown(self):self.env.stop();self.tmp.cleanup()
 def pending(self,identifier,query):
  self.s.ingest('wa','+34600111222',identifier,'text',{'text':{'body':query},'timestamp':str(now().timestamp())})
  event={'id_evento':'wa:'+identifier,'company_id':24,'canal':'whatsapp','canal_respuesta':'whatsapp','telefono':'+34600111222','referencia':'REF-7','consulta':query,'fecha':now().isoformat()}
  with self.s.db() as c:c.execute("INSERT INTO waiting_answers VALUES(?,?,?,'waiting')",('wa:'+identifier,self.thread,json.dumps(event)))
 def test_unanswered_old_questions_do_not_starve_later_approved_answer(self):
  from cloud.knowledge import resume
  for i in range(6):self.pending(str(i),'Consulta '+str(i))
  ctx=context();ctx['conocimiento_autorizado']=[{'pregunta':'Consulta 5','respuesta':'El documento comercial está pendiente de actualización.'}]
  calls=[]
  def gateway(action,**data):
   calls.append(action)
   return {'enviar':True,'id':'engine'} if action=='reserve' else ctx
  with patch('cloud.knowledge.gateway',side_effect=gateway),patch.object(self.r,'introduce',side_effect=lambda th,se,text:(text,False)):
   resume(self.r);resume(self.r)
  self.assertEqual(calls.count('reserve'),1)
  with self.s.db() as c:
   row=c.execute("SELECT content FROM outbound WHERE id LIKE 'approved:%'").fetchone();content=json.loads(row['content'])
   self.assertEqual(content['factual_guard']['faq']['question'],'Consulta 5');self.assertIn('digest',content['factual_guard'])
 def test_unsafe_preapproved_faq_stays_in_review(self):
  from cloud.knowledge import resume
  self.pending('unsafe','Consulta')
  ctx=context();ctx['conocimiento_autorizado']=[{'pregunta':'Consulta','respuesta':'Contacta a persona@example.test'}]
  with patch('cloud.knowledge.gateway',return_value=ctx) as gateway:resume(self.r)
  self.assertEqual(gateway.call_count,1)
  with self.s.db() as c:self.assertEqual(c.execute('SELECT state FROM waiting_answers').fetchone()[0],'review');self.assertEqual(c.execute('SELECT COUNT(*) FROM outbound').fetchone()[0],0)
 def test_model_outage_opens_backoff_without_blocking_other_service_logic(self):
  from cloud.ai import QuotaPending
  ai=AI(self.s);ai.configure({'provider':'ollama','model':'qwen2.5:3b','fallback':'none'})
  with patch.object(ai,'request',side_effect=TimeoutError('offline')) as request:
   with self.assertRaises(TimeoutError):ai.complete(24,'chat','JSON',{'q':'primera'})
   with self.assertRaises(QuotaPending):ai.complete(24,'chat','JSON',{'q':'segunda'})
   self.assertEqual(request.call_count,1)
  with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM ai_requests').fetchone()[0],1)

if __name__=='__main__':unittest.main()
