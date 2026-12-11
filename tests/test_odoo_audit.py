import json,os,tempfile,unittest
from pathlib import Path
from datetime import datetime,timezone
from unittest.mock import patch
from cloud.core import Store,now
from cloud.runtime import Runtime
from cloud.permissions import Permissions,MANAGED_TAGS,validated_preferences
from cloud.intake import crm_register

class OdooAuditTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory()
  self.env=patch.dict(os.environ,{'DATABASE_URL':'','REQUIRE_POSTGRES':'false','DATA_DIR':self.tmp.name,'DEPLOYMENT_ROLE':'legacy','ODOO_INFO_USER_ID':''});self.env.start()
  self.s=Store(Path(self.tmp.name)/'db');self.r=Runtime(self.s);self.p=Permissions(self.s)
 def tearDown(self):self.env.stop();self.tmp.cleanup()
 def test_preference_types_and_merge_preserve_rejections_and_extras(self):
  for value in ({'precio_max':True},{'precio_max':float('inf')},{'dormitorios_min':-1},{'zonas':'Sevilla'},{'rechazados':[True]},{'extras':{'bank_account':'private'}},{'tipos':['x'*301]}):
   with self.assertRaises(ValueError):validated_preferences(value)
  self.p.update_preferences(24,'persona@example.test',{'extras':{'ascensor':True,'piscina':False},'rechazados':[1]},42)
  self.p.update_preferences(24,'persona@example.test',{'extras':{'piscina':None},'rechazados':[2]},42)
  row=self.p.record(24,'persona@example.test');self.assertEqual(row['channel'],'email');self.assertEqual(json.loads(row['preferences']),{'extras':{'ascensor':True},'rechazados':[1,2]})
  with self.assertRaises(ValueError):self.p.update_preferences(24,'persona@example.test',{'precio_max':800},43)
 def sync_fixture(self,mutate=False):
  self.p.update_preferences(24,'persona@example.test',{'operacion':'alquiler','precio_max':800},42)
  manual='<p>Nota escrita por Elena</p>'
  partner={'id':42,'company_id':[24,'Empresa'],'comment':manual,'category_id':[999,2],'x_bot_profile':json.dumps({'notas':[{'texto':'Nota anterior'}]})}
  calls=[]
  def api(model,method,company,**data):
   calls.append((model,method,company,data));self.assertEqual(company,24)
   if method=='fields_get':return {'id':{'type':'integer'},'company_id':{'type':'many2one'},'comment':{'type':'html'},'x_bot_profile':{'type':'text'},'category_id':{'type':'many2many','relation':'res.partner.category'}}
   if model=='res.partner' and method=='search_read':return [dict(partner)]
   if model=='res.partner.category':return [{'id':i+1,'name':name} for i,name in enumerate(MANAGED_TAGS)]
   if model=='res.partner' and method=='write':
    if mutate:self.p.update_preferences(24,'persona@example.test',{'precio_max':900},42)
    return True
   raise AssertionError((model,method))
  return api,calls,manual
 def test_sync_adds_only_authorized_tags_and_preserves_manual_notes(self):
  api,calls,manual=self.sync_fixture()
  with patch('cloud.connections.odoo',side_effect=api):self.p.sync()
  write=next(data for model,method,co,data in calls if method=='write')['vals']
  self.assertIn(manual,write['comment']);self.assertEqual(write['category_id'],[[4,1],[3,2],[4,3]])
  self.assertEqual(json.loads(write['x_bot_profile'])['notas'],[{'texto':'Nota anterior'}]);self.assertEqual(self.p.record(24,'persona@example.test')['sync_state'],'done')
  self.assertFalse(any(method=='create' for _,method,_,_ in calls))
 def test_sync_new_same_state_preferences_stay_pending_after_network_call(self):
  api,calls,_=self.sync_fixture(mutate=True)
  with patch('cloud.connections.odoo',side_effect=api):self.p.sync()
  row=self.p.record(24,'persona@example.test');self.assertEqual(row['sync_state'],'pending');self.assertEqual(json.loads(row['preferences'])['precio_max'],900)
 def test_shared_contact_is_not_modified_by_sync(self):
  api,calls,_=self.sync_fixture()
  def shared(model,method,company,**data):
   if model=='res.partner' and method=='search_read':return [{'id':42,'company_id':False,'comment':'Compartido'}]
   return api(model,method,company,**data)
  with patch('cloud.connections.odoo',side_effect=shared):self.p.sync()
  self.assertFalse(any(method=='write' for _,method,_,_ in calls));self.assertEqual(self.p.record(24,'persona@example.test')['sync_state'],'pending')
 def test_contact_changed_since_read_is_not_overwritten(self):
  api,calls,_=self.sync_fixture();reads=[]
  def versioned(model,method,company,**data):
   result=api(model,method,company,**data)
   if model=='res.partner' and method=='fields_get':return {**result,'write_date':{'type':'datetime'}}
   if model=='res.partner' and method=='search_read':
    reads.append(data);return [{**r,'write_date':'2026-11-13 10:00:00' if len(reads)==1 else '2026-11-13 10:01:00'} for r in result]
   return result
  with patch('cloud.connections.odoo',side_effect=versioned):self.p.sync()
  self.assertFalse(any(method=='write' for _,method,_,_ in calls));self.assertEqual(self.p.record(24,'persona@example.test')['sync_state'],'pending')
 def test_formatted_mobile_is_reused_without_new_contact(self):
  calls=[]
  def api(model,method,company,**data):
   calls.append((model,method,data))
   if method=='fields_get':return {k:{'type':'char'} for k in ('id','name','phone','mobile','email','ref','company_id','description','partner_id')}
   if model=='res.partner' and method=='search_read':
    self.assertIn(['mobile','ilike','1%1%1%2%2%2%2'],data['domain'])
    return [{'id':42,'company_id':[24,'Empresa'],'phone':False,'mobile':'600 111 222','email':False}]
   if model=='crm.lead' and method=='search_read':return []
   if model=='crm.lead' and method=='create':return [80]
   raise AssertionError((model,method))
  # Last seven digits are 0111222; the flexible pattern handles formatting.
  def flexible_api(model,method,company,**data):
   if model=='res.partner' and method=='search_read':
    self.assertIn(['mobile','ilike','0%1%1%1%2%2%2'],data['domain'])
    calls.append((model,method,data));return [{'id':42,'company_id':[24,'Empresa'],'phone':False,'mobile':'600 111 222','email':False}]
   return api(model,method,company,**data)
  with patch('cloud.intake.odoo',side_effect=flexible_api):result=crm_register(self.s,'event',24,{'phone':'+34600111222','reference':'REF','origin':'idealista','text':'Consulta'})
  self.assertEqual(result,{'contact_id':42,'lead_id':80});self.assertFalse(any(m=='res.partner' and method=='create' for m,method,_ in calls))
 def add_recipient(self,identifier):
  destination=f'persona{identifier}@example.test';self.p.set_commercial(24,destination,'accepted','SÍ','event'+str(identifier),'Pregunta autorizada',identifier,channel='email')
  with self.s.db() as c:c.execute("UPDATE commercial_consents SET sync_state='done'")
  return destination
 def monthly_config(self):
  self.s.add_sender({'id':'email','channel':'email','company':24,'external_id':'info@example.test','label':'Correo','enabled':True})
  return {'companies':[24],'public_url':'https://bot.example.test','senders':[{'id':'email','channel':'email','company':24,'enabled':True}]}
 def test_monthly_failure_keeps_retry_and_does_not_skip_other_recipient(self):
  from cloud.monthly import prepare
  cfg=self.monthly_config();self.add_recipient(1);self.add_recipient(2);failed=[False]
  def candidates(action,**data):
   if data['contact_id']==1 and not failed[0]:failed[0]=True;raise TimeoutError()
   return {'canal':'correo','records':[{'id':7,'values':{'referencia':'REF'}}],'has_more':False}
  with patch('cloud.core.now',return_value=datetime(2026,11,25,12,tzinfo=timezone.utc)),patch('cloud.monthly.now',return_value=datetime(2026,11,25,12,tzinfo=timezone.utc)),patch('cloud.monthly.config',return_value=cfg),patch('cloud.monthly.gateway',side_effect=candidates),patch.object(self.r,'eligible',return_value=True):
   prepare(self.r)
   with self.s.db() as c:
    self.assertEqual(c.execute('SELECT COUNT(*) FROM campaigns').fetchone()[0],1);state=json.loads(c.execute("SELECT value FROM cursors WHERE key='monthly:2026-12:24'").fetchone()[0]);self.assertIn('1',state['retry']);self.assertFalse(state['done'])
   prepare(self.r)
  with self.s.db() as c:
   self.assertEqual(c.execute('SELECT COUNT(*) FROM campaigns').fetchone()[0],2);self.assertTrue(all(r['state']=='draft' for r in c.execute('SELECT state FROM campaigns')))
 def test_monthly_follows_empty_candidate_page(self):
  from cloud.monthly import prepare
  cfg=self.monthly_config();self.add_recipient(1);offsets=[]
  def candidates(action,**data):
   offsets.append(data['offset']);return {'canal':'correo','records':[],'has_more':True,'next_offset':10} if not data['offset'] else {'canal':'correo','records':[{'id':7,'values':{'referencia':'REF'}}],'has_more':False}
  with patch('cloud.core.now',return_value=datetime(2026,11,25,12,tzinfo=timezone.utc)),patch('cloud.monthly.now',return_value=datetime(2026,11,25,12,tzinfo=timezone.utc)),patch('cloud.monthly.config',return_value=cfg),patch('cloud.monthly.gateway',side_effect=candidates):prepare(self.r)
  self.assertEqual(offsets,[0,10])
 def test_unresolved_contact_preferences_do_not_starve_later_contacts(self):
  for i in range(21):self.p.update_preferences(24,f'persona{i:02}@example.test',{'precio_max':800})
  attempted=[]
  def api(model,method,company,**data):
   if method=='fields_get':return {'id':{'type':'integer'}}
   if method=='search_read':
    destination=data['domain'][-1][-1];attempted.append(destination);return []
   raise AssertionError(method)
  with patch('cloud.connections.odoo',side_effect=api):self.p.sync();self.p.sync()
  self.assertIn('persona20@example.test',attempted)
 def test_portal_backoff_is_filtered_before_batch_limit(self):
  from cloud.intake import Intake
  for i in range(11):
   with self.s.db() as c:
    c.execute("INSERT INTO portal_inquiries VALUES(?,?,?,'registered',1,1,?)",(f'p{i:02}',24,'{}',now().isoformat()))
    if i<10:c.execute('INSERT INTO attempts VALUES(?,?,?)',(f'intake:p{i:02}',1,now().timestamp()+1800))
  intake=Intake(self.r)
  with patch.object(intake,'route') as route:intake.run()
  self.assertEqual(route.call_count,1);self.assertEqual(route.call_args.args[0]['id'],'p10')

if __name__=='__main__':unittest.main()
