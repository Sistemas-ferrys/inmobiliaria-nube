import json,tempfile,unittest,sys
from pathlib import Path
from contextlib import closing
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mvp import State,Operator,key_for
from correo import parse_message
class Fake:
 def __init__(self):self.calls=[];self.fail=False
 def call(self,action,**values):
  self.calls.append((action,values))
  if self.fail:raise RuntimeError('Sin conexión')
  if action=='context':return {'ok':True,'allowed':True,'property':{'values':{'precio':700}}}
  if action=='status':return {'ok':True,'exists':True}
  return {'ok':True,'enviar':action=='reserve','id':key_for(values['event']) if 'event' in values else values.get('id')}
class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.state=State(Path(self.tmp.name)/'state.sqlite');self.fake=Fake();self.config={'dry_run':False,'company_id':24};self.operator=Operator(self.config,self.fake,self.state)
  self.event={'id_evento':'real-msg','canal':'idealista','company_id':24,'telefono':'+34600000000','referencia':'REF','mensaje_enviado':'Hola'}
 def test_review_survives_restart_and_does_not_repeat_send(self):
  self.fake.fail=True
  result=self.operator.review({k:v for k,v in self.event.items() if k!='telefono'}, 'Sin teléfono')
  self.assertTrue(result['continuar']);self.assertTrue(result['revision_local_pendiente']);self.assertFalse(result['revision_guardada'])
  with self.state.connect() as db:self.assertEqual(db.execute('SELECT count(*) FROM reviews').fetchone()[0],1)
  self.fake.fail=False
  # Mimic the explicit CRM acknowledgement, never treat a network retry as send.
  original=self.fake.call
  def ack(action,**values):
   result=original(action,**values)
   if action=='incident':result['revision_guardada']=True
   return result
  self.fake.call=ack
  restarted=Operator(self.config,self.fake,State(self.state.path));result=restarted.sync_reviews()
  self.assertEqual(result['guardadas'],1)
  self.assertTrue(all(action=='incident' for action,_ in self.fake.calls))
  with self.state.connect() as db:self.assertEqual(db.execute('SELECT count(*) FROM reviews').fetchone()[0],0)
 def test_simulation_never_reserves(self):
  self.config['dry_run']=True;result=self.operator.reserve(self.event)
  self.assertFalse(result['enviar']);self.assertEqual(self.fake.calls[0][0],'context');self.assertEqual(self.state.pending(),[])
 def test_duplicate_after_restart(self):
  self.assertTrue(self.operator.reserve(self.event)['enviar'])
  restarted=Operator(self.config,self.fake,State(self.state.path));self.assertFalse(restarted.reserve(self.event)['enviar']);self.assertEqual(len(self.fake.calls),1)
 def test_network_failure_blocks_resend(self):
  self.fake.fail=True
  with self.assertRaises(RuntimeError):self.operator.reserve(self.event)
  self.fake.fail=False;self.assertFalse(self.operator.reserve(self.event)['enviar']);self.assertEqual(self.state.get(key_for(self.event))['state'],'Incierto')
 def test_confirmation_retry_does_not_send(self):
  result=self.operator.reserve(self.event);self.fake.fail=True
  with self.assertRaises(RuntimeError):self.operator.confirm(result['id'])
  self.fake.fail=False;self.operator.sync(result['id']);self.assertEqual(self.fake.calls[-1][0],'sync');self.assertEqual(self.state.get(result['id'])['state'],'Confirmado')
 def test_separate_company(self):
  a=self.operator.reserve(self.event);b=self.operator.reserve({**self.event,'company_id':25});self.assertNotEqual(a['id'],b['id']);self.assertTrue(b['enviar'])
 def test_inbound_without_send(self):
  result=self.operator.reserve({**self.event,'mensaje_enviado':''},False);self.assertFalse(result['enviar']);self.assertEqual(self.fake.calls[0][0],'record')
 def test_bad_channel(self):
  with self.assertRaises(ValueError):self.operator.reserve({**self.event,'canal':'invalid'})
 def test_eml_keeps_real_message_id(self):
  raw=b'From: Test <test@example.com>\nMessage-ID: <unique@example.com>\nSubject: Consulta\nContent-Type: text/plain; charset=utf-8\n\nHola'
  data=parse_message(raw,24);self.assertEqual(data['id_evento'],'<unique@example.com>');self.assertEqual(data['correo'],'test@example.com');self.assertTrue(data['requiere_identificar_inmueble'])
 def test_inbound_network_failure_can_be_recovered(self):
  e={**self.event,'mensaje_enviado':''};self.fake.fail=True
  with self.assertRaises(RuntimeError):self.operator.reserve(e,False)
  self.assertEqual(self.state.get(key_for(e))['state'],'Registro pendiente')
  self.fake.fail=False;self.operator.sync(key_for(e))
  self.assertEqual(self.state.get(key_for(e))['state'],'Registrado')
 def test_asana_pending_stays_visible(self):
  original=self.fake.call
  def call(action,**values):
   result=original(action,**values)
   if action=='confirm':result.update(asana_pending=True,incidencia='Recuperar tarea')
   return result
  self.fake.call=call;result=self.operator.reserve(self.event);self.operator.confirm(result['id'])
  self.assertEqual(self.state.pending()[0]['estado'],'Asana pendiente')
 def test_blocked_event_can_retry_after_fix(self):
  original=self.fake.call
  self.fake.call=lambda action,**values:{'ok':True,'enviar':False,'state':'Bloqueado'}
  self.operator.reserve(self.event);self.fake.call=original
  self.assertTrue(self.operator.reserve(self.event)['enviar'])
 def test_record_rejects_unconfirmed_sent_text(self):
  with self.assertRaises(ValueError):self.operator.reserve(self.event,False)
  self.assertEqual(self.fake.calls,[])
 def test_legacy_database_migrates_without_losing_event(self):
  import sqlite3
  path=Path(self.tmp.name)/'legacy.sqlite'
  with closing(sqlite3.connect(path)) as db, db:
   db.execute('CREATE TABLE events(id TEXT PRIMARY KEY,state TEXT,event TEXT,error TEXT)')
   db.execute('INSERT INTO events VALUES(?,?,?,?)',('old','Incierto',json.dumps(self.event),'error'))
  state=State(path);self.assertEqual(state.get('old')['state'],'Incierto');self.assertEqual(state.get('old')['event'],self.event)
 def test_legacy_inbound_uncertain_is_recoverable(self):
  e={**self.event,'mensaje_enviado':''};key=key_for(e)
  self.state.claim(key,e);self.state.set(key,'Incierto')
  self.operator.sync(key);self.assertEqual(self.state.get(key)['state'],'Registrado')
 def test_successful_status_comes_from_server(self):
  original=self.fake.call
  def call(action,**values):
   r=original(action,**values)
   if action=='confirm':r['state']='Confirmado'
   return r
  self.fake.call=call
  result=self.operator.reserve(self.event);self.operator.confirm(result['id'])
  self.assertEqual(self.state.get(result['id'])['state'],'Confirmado')
if __name__=='__main__':unittest.main()
