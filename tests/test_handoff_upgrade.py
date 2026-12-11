import unittest,json
import tests_support
from cloud.app import app,auth,store

class HandoffScope(unittest.TestCase):
 def setUp(self):
  for user,company,role in [('handoff24',24,'editor'),('handoff26',26,'editor'),('handoffview',24,'viewer')]:
   auth.save({'username':user,'password':'synthetic-only-password-2026','role':role,'companies':[company]})
  store.incident('telegram-handoff:24:syntheticopaque','commercial','Solicitud sintética')
 def client(self,name):
  c=app.test_client();assert c.post('/session/login',json={'username':name,'password':'synthetic-only-password-2026'},headers={'X-Panel-Request':'1'}).status_code==200
  return c
 def test_scoped_read_and_resolution(self):
  a=self.client('handoff24');b=self.client('handoff26');viewer=self.client('handoffview')
  assert any(r['id']=='telegram-handoff:24:syntheticopaque' for r in a.get('/api/intake/overview').json['handoffs'])
  assert all(r['id']!='telegram-handoff:24:syntheticopaque' for r in b.get('/api/intake/overview').json['handoffs'])
  data={'id':'telegram-handoff:24:syntheticopaque'};headers={'X-Panel-Request':'1'}
  assert b.post('/api/intake/resolve',json=data,headers=headers).status_code==403
  assert viewer.post('/api/intake/resolve',json=data,headers=headers).status_code==403
  assert a.post('/api/intake/resolve',json=data,headers=headers).status_code==200
