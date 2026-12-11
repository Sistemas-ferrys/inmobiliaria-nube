"""Flask clients, real authentication hashes and adversarial company checks."""
import os,json,secrets,unittest
from unittest.mock import patch
import tests_support
from cloud.app import app,auth,store

class RBACTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  for username,role,companies in [('reader','viewer',[24]),('sales','editor',[24]),('approver','approver',[24]),('other-company','editor',[26])]:auth.save({'username':username,'role':role,'companies':companies,'password':'test-only-password-2026'})
  store.add_sender({'id':'tenant-24','channel':'email','company':24,'external_id':'t24@example.test','label':'Empresa 24','enabled':True})
  store.add_sender({'id':'tenant-26','channel':'email','company':26,'external_id':'t26@example.test','label':'Empresa 26','enabled':True})
  cls.thread24=store.thread('tenant-24','p@example.test');cls.thread26=store.thread('tenant-26','other@example.test')
 def client(self,user):
  c=app.test_client();r=c.post('/session/login',json={'username':user,'password':'test-only-password-2026'},headers={'X-Panel-Request':'1'});self.assertEqual(r.status_code,200);return c
 def post(self,c,path,data):return c.post(path,json=data,headers={'X-Panel-Request':'1'})
 def test_session_login_and_logout(self):
  c=self.client('reader');self.assertEqual(c.get('/api/me').json['role'],'viewer');self.assertEqual(self.post(c,'/session/logout',{}).status_code,200);self.assertEqual(c.get('/api/state').status_code,401)
 def test_readonly_cannot_send_or_modify(self):
  c=self.client('reader');self.assertEqual(self.post(c,'/api/threads/control',{'id':self.thread24,'control':'automatic'}).status_code,403)
 def test_company_data_is_filtered(self):
  c=self.client('sales');d=c.get('/api/state').json;self.assertNotIn(self.thread26,[r['id'] for r in d['threads']]);self.assertIn(self.thread24,[r['id'] for r in d['threads']])
 def test_other_company_thread_not_mutable(self):
  c=self.client('sales');self.assertEqual(self.post(c,'/api/threads/control',{'id':self.thread26,'control':'automatic'}).status_code,403)
 def test_cross_company_asset_insertion_rejected(self):
  c=self.client('sales');r=self.post(c,'/api/manage/assets/import',{'company':26});self.assertEqual(r.status_code,403)
 def test_sales_cannot_approve_campaigns(self):
  c=self.client('sales');self.assertEqual(self.post(c,'/api/campaigns/approve',{'id':'anything'}).status_code,403)
 def test_sales_cannot_access_secrets(self):
  c=self.client('sales');self.assertEqual(c.get('/api/admin/connections').status_code,403);self.assertEqual(self.post(c,'/api/manage/admin/secret',{'name':'TEST_TOKEN','value':'hidden'}).status_code,403)
 def test_user_response_does_not_contain_password_hash(self):
  c=self.client('reader');self.assertNotIn('password_hash',c.get('/api/operations').get_data(as_text=True));self.assertEqual(c.get('/api/operations').json['users'],[])
 def test_pdf_cross_company_download_rejected(self):
  with store.db() as con:con.execute("INSERT OR IGNORE INTO documents VALUES('foreign',26,NULL,'private.pdf','hash','secret','{}','draft','2026-11-05T00:00:00+00:00')")
  c=self.client('sales');self.assertEqual(c.get('/api/documents/foreign').status_code,403)
 def test_oidc_callback_without_state_rejected(self):
  c=app.test_client();self.assertEqual(c.get('/oauth/microsoft/callback?code=fake').status_code,401)
 def test_login_csrf_rejected(self):
  c=app.test_client();self.assertEqual(c.post('/session/login',json={},headers={'X-Panel-Request':'1','Origin':'https://evil.example'}).status_code,403)
