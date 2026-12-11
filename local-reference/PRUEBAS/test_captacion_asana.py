import sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from captacion.aviso_asana import notify, deadline, description, TASK_NAME

class AsanaCaptureTests(unittest.TestCase):
 def state(self): return {'day':'2026-10-21','count':10,'errors':0,'searches':{},'new_properties':[],'document_url':'https://example.test/odoo/documents/5'}
 def test_retry_does_not_duplicate_comment(self):
  calls=[]
  def req(method,path,data=None):
   calls.append((method,path));return {'data':{'name':TASK_NAME}} if 'opt_fields=name' in path else {'data':[]}
  with tempfile.TemporaryDirectory() as d,patch('captacion.aviso_asana.request',side_effect=req):
   state=self.state();file=Path(d)/'state.json';notify(state,file);notify(state,file)
  self.assertEqual(sum(m=='POST' and p.endswith('/stories') for m,p in calls),1)
  self.assertFalse(any(m=='DELETE' for m,p in calls))
 def test_uncertain_comment_blocks_resend(self):
  state=self.state();state['asana_pending']='unknown'
  calls=[]
  def req(method,path,data=None): calls.append(method);return {'data':{'name':TASK_NAME}} if 'opt_fields=name' in path else {'data':[]}
  with tempfile.TemporaryDirectory() as d,patch('captacion.aviso_asana.request',side_effect=req):
   with self.assertRaises(RuntimeError): notify(state,Path(d)/'state.json')
  self.assertNotIn('POST',calls)
 def test_missing_token_is_not_success(self):
  with patch.dict('os.environ',{'ASANA_TOKEN':''}):
   from captacion.aviso_asana import request
   with self.assertRaises(RuntimeError): request('GET','tasks/1')

 def test_noon_dst(self):
  self.assertEqual(deadline('2026-07-01'),'2026-07-01T10:00:00Z')
  self.assertEqual(deadline('2026-12-01'),'2026-12-01T11:00:00Z')
 def test_exact_format_and_deduplication(self):
  row={'id_unico':'a','ubicacion':'Jerez','precio':185000,'url':'https://example.test/1'}
  self.assertEqual(description([row,row]),'Propiedad en Jerez por 185.000 € -> https://example.test/1')
  self.assertEqual(description([]),'No se han detectado nuevos inmuebles.')
 def test_wrong_task_never_modified(self):
  calls=[]
  def req(method,path,data=None):
   calls.append(method);return {'data':{'name':'Otra tarea'}}
  with tempfile.TemporaryDirectory() as d,patch('captacion.aviso_asana.request',side_effect=req):
   with self.assertRaises(RuntimeError): notify(self.state(),Path(d)/'state.json')
  self.assertNotIn('PUT',calls);self.assertNotIn('POST',calls)
 def test_update_only_new_properties_and_due_time(self):
  changes=[]
  def req(method,path,data=None):
   if method=='PUT': changes.append(data)
   return {'data':{'name':TASK_NAME}} if 'opt_fields=name' in path else {'data':[]}
  state=self.state();state['new_properties']=[{'id_unico':'x','ubicacion':'Cádiz','precio':700,'url':'https://example.test/piso'}]
  with tempfile.TemporaryDirectory() as d,patch('captacion.aviso_asana.request',side_effect=req):
   notify(state,Path(d)/'state.json')
  self.assertEqual(changes,[{'notes':'Propiedad en Cádiz por 700 € -> https://example.test/piso','due_at':'2026-10-21T10:00:00Z'}])
