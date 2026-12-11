import os,json
from unittest.mock import patch
from flask import Flask
import pytest
from deploy.external import guard_http
from deploy.boundary import install
from deploy.config import defaults,office_cidrs

def test_railway_external_gates_even_when_read_integrations_authorized():
 with patch.dict(os.environ,{'DEPLOYMENT_ENV':'railway','EXTERNAL_ACTIONS_AUTHORIZED':'true','EXTERNAL_WRITES_ENABLED':'false','SEND_ENABLED':'false','ALLOW_PAID_AI':'false'}):
  guard_http('https://patrimonice.odoo.com/json/2/res.partner/search_read',b'{}')
  for url in ('https://patrimonice.odoo.com/json/2/res.partner/create','https://app.asana.com/api/1.0/tasks','https://api.telegram.org/bot123/sendMessage','https://graph.facebook.com/v30.0/123/messages','https://gmail.googleapis.com/gmail/v1/users/me/messages/send','https://generativelanguage.googleapis.com/v1beta/models/model:generateContent'):
   with pytest.raises(PermissionError):guard_http(url,b'{}')

def test_office_boundary_is_fail_closed_and_ignores_x_forwarded_for():
 a=Flask(__name__)
 @a.get('/private')
 def private():return 'ok'
 with patch.dict(os.environ,{'PUBLIC_ORIGIN':'https://office.example.test','OFFICE_CIDRS':'203.0.113.1/32','EDGE_IP_RULES_CONFIRMED':'false'}):
  install(a,True);c=a.test_client();assert c.get('/private',base_url='https://office.example.test',headers={'X-Real-IP':'203.0.113.1'}).status_code==503
 with patch.dict(os.environ,{'EDGE_IP_RULES_CONFIRMED':'true'}):
  assert c.get('/private',base_url='https://office.example.test',headers={'X-Real-IP':'198.51.100.1','X-Forwarded-For':'203.0.113.1'}).status_code==403
  assert c.get('/private',base_url='https://office.example.test',headers={'X-Real-IP':'203.0.113.1'}).status_code==200
  assert c.get('/private',base_url='https://forged.example.test',headers={'X-Real-IP':'203.0.113.1'}).status_code==403
 # Real edge IP spoof resistance is a mandatory Railway acceptance test, not mocked here.

def test_no_internet_wide_office_authorization():
 with patch.dict(os.environ,{'OFFICE_CIDRS':'0.0.0.0/0'}):
  with pytest.raises(ValueError):office_cidrs()

def test_simulation_refuses_external_actions():
 with patch.dict(os.environ,{'SIMULATION_MODE':'true','SEND_ENABLED':'true'}):
  with pytest.raises(ValueError):defaults()
