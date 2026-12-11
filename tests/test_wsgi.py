import os,tempfile,base64,unittest,json
from datetime import datetime,timedelta,timezone
from unittest.mock import patch
import tests_support
from cloud.app import app
class WSGITests(unittest.TestCase):
 def setUp(self):
  self.c=app.test_client();self.h={'Authorization':'Basic '+base64.b64encode(b'equipo:clave-ficticia-larga-para-test').decode(),'X-Panel-Request':'1'}
 def test_public_health(self):self.assertEqual(self.c.get('/health').status_code,200)
 def test_panel_requires_password(self):self.assertEqual(self.c.get('/').status_code,401)
 def test_panel_utf8(self):
  r=self.c.get('/',headers=self.h);self.assertEqual(r.status_code,200);self.assertIn('Gestión'.encode(),r.data);r.close()
 def test_unauthorized_webhook(self):self.assertEqual(self.c.post('/webhooks/meta',data=b'{}').status_code,403)
 def test_csrf_origin(self):self.assertEqual(self.c.post('/api/settings',headers={**self.h,'Origin':'https://evil.example'},json={}).status_code,403)
 def test_private_states(self):self.assertEqual(self.c.get('/api/state').status_code,401)
 def test_end_to_end_dossier(self):
  self.c.post('/api/senders',headers=self.h,json={'id':'wa','label':'Comercial','channel':'whatsapp','external_id':'123','company':24,'enabled':True})
  cid='wsgi-test'
  r=self.c.post('/api/campaigns',headers=self.h,json={'id':cid,'name':'Proyecto','sender':'wa','company':24,'due':(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(),'destinations':['+34600111222'],'content':{}});self.assertEqual(r.status_code,200)
  r=self.c.post('/api/materials',headers=self.h,json={'campaign':cid,'title':'Proyecto con acentos','reference':'P01','public_data_confirmed':True});self.assertEqual(r.status_code,200);slug=r.json['slug']
  self.assertEqual(self.c.get('/d/'+slug).status_code,404)
  self.assertEqual(self.c.post('/api/materials/publish',headers=self.h,json={'campaign':cid,'enabled':True}).status_code,200)
  self.assertEqual(self.c.get('/d/'+slug).status_code,200)
 def test_html_upload_rejected(self):
  r=self.c.post('/api/media/upload',headers=self.h,json={'type':'png','base64':base64.b64encode(b'<html>bad</html>').decode()});self.assertEqual(r.status_code,400)
 def test_path_not_public(self):self.assertEqual(self.c.get('/.env').status_code,401)
