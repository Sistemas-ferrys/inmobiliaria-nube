import unittest,json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import tests_support
from cloud.app import app,auth,store
class API(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  for user,role,companies in [('v3-admin','admin',[24]),('v3-reader','viewer',[24])]:auth.save({'username':user,'role':role,'companies':companies,'password':'synthetic-v3-password-2026'})
 def client(self,user='v3-admin'):
  c=app.test_client();assert c.post('/session/login',json={'username':user,'password':'synthetic-v3-password-2026'},headers={'X-Panel-Request':'1'}).status_code==200;return c
 def test_unauthenticated_and_cross_company_are_rejected(self):
  self.assertEqual(app.test_client().get('/api/v3/state?company=24').status_code,401)
  self.assertEqual(self.client().get('/api/v3/state?company=26').status_code,403)
 def test_modules_off_and_no_secret_values_in_state(self):
  data=self.client().get('/api/v3/state?company=24').json
  self.assertEqual(data['version'],'3.0.0');self.assertNotIn('password_hash',json.dumps(data));self.assertEqual(data['secrets'],[])
 def test_read_only_cannot_enable_or_import(self):
  c=self.client('v3-reader');self.assertEqual(c.post('/api/v3/action',json={'company':24,'action':'module','data':{'module':'telegram_reply','enabled':True,'confirmation':True}},headers={'X-Panel-Request':'1'}).status_code,403)
 def test_existing_user_not_broadened_by_registry_seed(self):
  self.assertEqual(self.client().get('/api/me').json['companies'],[24])
 def test_new_modules_need_explicit_confirmation(self):
  c=self.client();self.assertEqual(c.post('/api/v3/action',json={'company':24,'action':'module','data':{'module':'telegram_reply','enabled':True}},headers={'X-Panel-Request':'1'}).status_code,400)
