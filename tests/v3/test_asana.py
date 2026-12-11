import unittest,tempfile,os,json
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import patch
from cloud.core import Store
from cloud.runtime import Runtime
from cloud.v3.capture import ingest
from cloud.v3.capture_delivery import asana_report
from cloud.v3.cases import tick
from cloud.v3.conversation import handoff
class AsanaTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.p=patch.dict(os.environ,{'DATA_DIR':self.tmp.name,'DATABASE_URL':'','APP_SCHEMA_MANAGED':'false','DEPLOYMENT_ROLE':'legacy','REQUIRE_POSTGRES':'false','SIMULATION_MODE':'true'});self.p.start();self.s=Store(Path(self.tmp.name)/'data');self.r=Runtime(self.s)
 def tearDown(self):self.p.stop();self.tmp.cleanup()
 def enable(self,module):
  with self.s.db() as c:c.execute('INSERT OR REPLACE INTO v3_modules VALUES(24,?,1,?,?)',(module,'admin','now'))
 def test_accumulative_daily_task_uses_exact_format_madrid_noon_and_company_scope(self):
  self.enable('capture_asana')
  with patch('cloud.v3.capture.now',return_value=datetime(2026,11,30,tzinfo=timezone.utc)):
   ingest(self.s,24,'test',[{'url':'https://source.example.test/one','price':100000,'municipality':'Jerez'}])
   ingest(self.s,26,'test',[{'url':'https://source.example.test/foreign','price':9,'municipality':'OTHER COMPANY'}])
  with self.s.db() as c:day=c.execute('SELECT day FROM v3_capture_reports WHERE company=24').fetchone()[0]
  class Fake:
   def __init__(self):self.writes=[]
   def call(self,path):return {'name':'Dv - Informes automáticos de captación inmobiliaria'}
   def put(self,path,data):self.writes.append(data)
  fake=Fake()
  with patch('cloud.v3.capture_delivery.get',return_value='123'):result=asana_report(self.s,24,day,fake)
  self.assertIn('Propiedad en Jerez por 100000 € -> https://source.example.test/one',fake.writes[0]['notes']);self.assertNotIn('OTHER COMPANY',fake.writes[0]['notes']);self.assertEqual(result['due_at'],'2026-11-30T11:00:00+00:00')
  with patch('cloud.v3.capture_delivery.get',return_value='123'):self.assertIn('10:00:00',asana_report(self.s,24,'2026-06-15',fake)['due_at'])
 def test_ambiguous_case_creation_is_not_repeated(self):
  self.enable('asana_cases');self.s.add_sender({'id':'tg','company':24,'channel':'telegram','external_id':'11','label':'Test','enabled':True});received=self.s.ingest('tg','100','1','text',{'text':{'body':'Persona, por favor'},'customer_name':'Synthetic'});thread=self.s.thread('tg','100')
  with self.s.db() as c:event=dict(c.execute('SELECT * FROM events').fetchone());t=dict(c.execute('SELECT * FROM threads').fetchone())
  handoff(self.r,event,t,'Solicita una persona','Consulta de prueba')
  class Fake:
   def __init__(self):self.calls=0
   def call(self,path,data=None):self.calls+=1;raise TimeoutError('Synthetic lost ack')
  fake=Fake()
  with patch('cloud.v3.cases.get',side_effect=lambda key:'123' if key=='ASANA_PROJECT_ID' else ''):tick(self.r,fake);tick(self.r,fake)
  self.assertEqual(fake.calls,1)
  with self.s.db() as c:self.assertEqual(c.execute('SELECT state FROM v3_cases').fetchone()[0],'review')
