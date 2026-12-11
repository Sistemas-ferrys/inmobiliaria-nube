import tempfile,os,json,unittest
from pathlib import Path
from unittest.mock import patch
from cloud.core import Store
from cloud.runtime import Runtime
from cloud.v3.capture import ingest
from cloud.v3.capture_delivery import export

class Export(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.env=patch.dict(os.environ,{'DATA_DIR':self.tmp.name,'DATABASE_URL':'','APP_SCHEMA_MANAGED':'false','DEPLOYMENT_ROLE':'legacy'});self.env.start();self.s=Store(Path(self.tmp.name)/'db.sqlite');Runtime(self.s)
  with self.s.db() as c:c.execute("INSERT INTO v3_modules VALUES(24,'capture_export',1,'admin','synthetic')")
  ingest(self.s,24,'test',[{'url':'https://source.example.test/1','price':100}]);self.attach=[];self.docs=[];self.creates=[];self.lose=''
 def tearDown(self):self.env.stop();self.tmp.cleanup()
 def api(self,model,method,company,**kw):
  assert company==24
  if method=='fields_get':return {k:{} for k in ('name','company_id','attachment_id')}
  if method=='search_read':return self.docs if model=='documents.document' else self.attach
  if method=='write':return True
  if method=='create':
   self.creates.append(model);identifier=1 if model=='ir.attachment' else 2
   if model=='ir.attachment':self.attach.append({'id':identifier})
   else:self.docs.append({'id':identifier,'attachment_id':[1,'Excel']})
   if self.lose==model:raise TimeoutError('ACK perdido')
   return [identifier]
 def test_existing_accumulative_document_updated_not_recreated(self):
  export(self.s,24,self.api);export(self.s,24,self.api);self.assertEqual(self.creates,['ir.attachment','documents.document'])
 def test_lost_document_ack_reconciled_with_lookup_no_second_create(self):
  self.lose='documents.document'
  with self.assertRaises(TimeoutError):export(self.s,24,self.api)
  self.lose='';export(self.s,24,self.api);self.assertEqual(self.creates.count('documents.document'),1)
 def test_remote_not_visible_after_uncertain_create_blocks_duplicate(self):
  self.lose='documents.document'
  with self.assertRaises(TimeoutError):export(self.s,24,self.api)
  self.docs=[];self.lose=''
  with self.assertRaises(ValueError):export(self.s,24,self.api)
  self.assertEqual(self.creates.count('documents.document'),1)
 def test_external_id_stable_when_url_changes(self):
  ingest(self.s,24,'test',[{'url':'https://source.example.test/a','source':'x','external_id':'42','price':100}])
  ingest(self.s,24,'test',[{'url':'https://source.example.test/b','source':'x','external_id':'42','price':90}])
  with self.s.db() as c:rows=list(c.execute("SELECT data FROM v3_capture_candidates WHERE source='x'"))
  self.assertEqual(len(rows),1);self.assertEqual(json.loads(rows[0][0])['price'],90)
