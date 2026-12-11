import os
from unittest.mock import patch
import pytest
from employee.app import create_app
from test_workforce import team

def test_public_requires_tls_and_exact_trusted_proxy(team):
 w=team[0]
 env={'HR_AUDIT_KEY':'synthetic-audit-key-'*3,'HR_SIMULATION':'false','HR_PUBLIC_ACCESS_AUTHORIZED':'true','HR_COOKIE_SECURE':'true','HR_TRUSTED_PROXY_CIDRS':'172.30.5.0/24'}
 with patch.dict(os.environ,env):app=create_app(w.s)
 c=app.test_client()
 assert c.get('/employee/me/summary',headers={'X-Forwarded-Proto':'https','X-Forwarded-For':'172.30.5.1'}).status_code==403
 assert c.get('/employee/me/summary',headers={'X-Forwarded-Proto':'https'},environ_overrides={'REMOTE_ADDR':'172.30.5.3'}).status_code==401
 assert c.get('/employee/me/summary',base_url='https://employees.example.test').status_code==401
 assert c.get('/api/state',base_url='https://employees.example.test').status_code==404
 with patch.dict(os.environ,{**env,'HR_TRUSTED_PROXY_CIDRS':''}):
  with pytest.raises(RuntimeError):create_app(w.s)
 with patch.dict(os.environ,{**env,'HR_COOKIE_SECURE':'false'}):
  with pytest.raises(RuntimeError):create_app(w.s)
