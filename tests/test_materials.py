from datetime import datetime,timedelta,timezone
import json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from cloud.core import Store
from cloud.materials import Materials
from cloud.asana_followup import enqueue,sync_one

class MaterialsTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name)/'db');self.m=Materials(self.store)
  self.store.add_sender({'id':'w','label':'Comercial','channel':'whatsapp','company':24,'external_id':'123','enabled':True})
  self.store.campaign({'id':'c','name':'Proyecto','sender':'w','company':24,'due':(datetime.now(timezone.utc)+timedelta(days=2)).isoformat(),'destinations':['+34600111222'],'content':{}})
  self.d={'campaign':'c','title':'Proyecto con carácter','reference':'P01','summary':'Resumen confirmado','description':'Descripción pública','price':'690.000 €','photos':['https://example.com/photo.jpg'],'features':['289 m²'],'public_data_confirmed':True}
 def tearDown(self):self.tmp.cleanup()
 def test_requires_public_confirmation(self):
  with self.assertRaises(ValueError):self.m.save({**self.d,'public_data_confirmed':False})
 def test_rejects_unsafe_photo(self):
  with self.assertRaises(ValueError):self.m.save({**self.d,'photos':['javascript:alert(1)']})
 def test_hidden_until_publish(self):
  r=self.m.save(self.d);self.assertIsNone(self.m.public(r['slug']));self.m.publish('c',True);self.assertIn('690.000',self.m.public(r['slug']))
 def test_unpublish(self):
  r=self.m.save(self.d);self.m.publish('c',True);self.m.publish('c',False);self.assertIsNone(self.m.public(r['slug']))
 def test_html_escaped(self):
  r=self.m.save({**self.d,'title':'<script>alert(1)</script>'});self.m.publish('c',True);self.assertNotIn('<script>',self.m.public(r['slug']))
 def test_stable_link_and_unpublish_on_edit(self):
  first=self.m.save(self.d);self.m.publish('c',True);second=self.m.save({**self.d,'price':'700.000 €'});self.assertEqual(first['slug'],second['slug']);self.assertIsNone(self.m.public(first['slug']))
 def test_edit_revokes_approval(self):
  self.store.approve('c');self.store.change_campaign('c','pause');self.m.save(self.d);self.assertEqual(self.store.snapshot()['campaigns'][0]['state'],'draft')
 def test_approved_material_cannot_change_silently(self):
  self.store.approve('c')
  with self.assertRaises(ValueError):self.m.save(self.d)
 def test_template_no_model_call(self):
  r=self.m.save(self.d);self.assertIn('{nombre}',r['content']['email']);self.assertIn('{enlace}',r['content']['whatsapp']);self.assertIn('imagen final',r['brochure_prompt'])
 def test_simulated_receipt_rejected(self):
  with self.assertRaises(ValueError):enqueue(self.m,'c','j',{'name':'Persona','phone':'+34600111222'},'simulated','id',datetime.now(timezone.utc).isoformat())
 def test_contact_dedup_by_odoo_id(self):
  t=datetime.now(timezone.utc).isoformat()
  a=enqueue(self.m,'c','j1',{'name':'Persona','contact_id':42,'phone':'+34600111222'},'sent','wamid.1',t)
  b=enqueue(self.m,'c','j2',{'name':'Persona','contact_id':42,'email':'p@example.com'},'smtp_accepted','mail1',t)
  self.assertEqual(a,b)
 def test_due_next_calendar_day(self):
  key=enqueue(self.m,'c','j',{'phone':'+34600111222'},'sent','id','2026-10-30T23:30:00+00:00')
  with self.store.db() as c:r=c.execute('SELECT payload FROM followups WHERE key=?',(key,)).fetchone()
  self.assertEqual(json.loads(r['payload'])['due_on'],'2026-11-01')
 def fake(self,fail=False):
  class Fake:
   calls=[]
   def call(s,path,data=None):
    s.calls.append((path,data))
    if path.startswith('/users/'):return {'email':'comercial@ferrys.info'}
    if fail:raise TimeoutError()
    return {'gid':'888' if path=='/tasks' else '999'}
  return Fake()
 @patch.dict(os.environ,{'ASANA_ELENA_ID':'123','ASANA_FOLLOWUP_PROJECT_ID':'456'})
 def test_asana_assigns_parent_and_child(self):
  key=enqueue(self.m,'c','j',{'phone':'+34600111222','contact_id':42,'name':'Persona'},'sent','id',datetime.now(timezone.utc).isoformat());api=self.fake();sync_one(self.m,key,api);sync_one(self.m,key,api)
  posts=[d for p,d in api.calls if d];self.assertEqual(len(posts),2);self.assertTrue(all(d['assignee']=='123' for d in posts))
 @patch.dict(os.environ,{'ASANA_ELENA_ID':'123','ASANA_FOLLOWUP_PROJECT_ID':'456'})
 def test_asana_uncertain_does_not_retry_parent(self):
  key=enqueue(self.m,'c','j',{'phone':'+34600111222'},'sent','id',datetime.now(timezone.utc).isoformat());api=self.fake(True)
  with self.assertRaises(RuntimeError):sync_one(self.m,key,api)
  with self.assertRaises(ValueError):sync_one(self.m,key,api)
  self.assertEqual(len([p for p,d in api.calls if d]),1)

if __name__=='__main__':unittest.main()
