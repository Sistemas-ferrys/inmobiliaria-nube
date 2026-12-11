"""Actual production Flask factory + real PostgreSQL, no container/edge claim."""
import os,sys,subprocess
from pathlib import Path
import pytest
from cryptography.fernet import Fernet

@pytest.mark.skipif(not os.getenv('TEST_POSTGRES_BIN'),reason='Real PostgreSQL binaries required')
def test_railway_commercial_factory_real_database_login_mfa_and_private_boundary(tmp_path):
 import psycopg
 sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
 from test_postgres_security import PostgreSQLSecurity as PG
 PG.setUpClass()
 try:
  with psycopg.connect(PG.owner_url) as c:c.execute("INSERT INTO schema_versions(version,installed) VALUES('production-1.0','2026-12-09')")
  url=f"postgresql://patrimonio_admin:{PG.passwords['admin']}@127.0.0.1:{PG.port}/patrimonio_test"
  env={**os.environ,'DATABASE_URL':url,'REQUIRE_POSTGRES':'true','APP_SCHEMA_MANAGED':'true','SERVICE_KIND':'admin','DEPLOYMENT_ROLE':'cloud','SIMULATION_MODE':'true','SEND_ENABLED':'false','CHATBOT_SEND_ENABLED':'false','EXTERNAL_WRITES_ENABLED':'false','PUBLIC_ORIGIN':'https://crm.example.test','OFFICE_CIDRS':'203.0.113.1/32','EDGE_IP_RULES_CONFIRMED':'true','DATA_DIR':str(tmp_path),'CONNECTIONS_PUBLIC_JSON':'{"companies":[24,26,27,28,29,30,31,50],"public_url":"https://hooks.example.test","senders":[],"inboxes":[]}','SESSION_SECRET':'Synthetic-session-secret-123456789012345','PANEL_PASSWORD':'Synthetic-password-123456789012345','BOOTSTRAP_ADMIN_USER':'armando','AUTHORIZED_COMPANY_IDS':'24,26,27,28,29,30,31,50','MFA_ENCRYPTION_KEY':Fernet.generate_key().decode(),'INTEGRATION_MASTER_KEY':Fernet.generate_key().decode()}
  # The test runner's old local fake config must not become a production source.
  for key in ('APP_DOMAIN','CONNECTIONS_FILE'):env.pop(key,None)
  code='''
import pyotp
from deploy.web import create_app
app=create_app();c=app.test_client();base='https://crm.example.test';h={'X-Real-IP':'203.0.113.1','X-Panel-Request':'1'}
assert c.get('/health',base_url=base).json['postgres']=='reachable'
assert c.get('/login',base_url=base,headers={'X-Real-IP':'198.51.100.1','X-Forwarded-For':'203.0.113.1'}).status_code==403
r=c.post('/session/login',base_url=base,headers=h,json={'username':'armando','password':'Synthetic-password-123456789012345'});assert r.json['mfa_required'],r.json
assert c.get('/api/me',base_url=base,headers=h).status_code==401
s=c.get('/session/mfa/status',base_url=base,headers=h).json
r=c.post('/session/mfa/verify',base_url=base,headers={**h,'X-MFA-Request':'1'},json={'code':pyotp.TOTP(s['secret']).now()});assert r.status_code==200,r.json
assert c.get('/api/me',base_url=base,headers=h).json['username']=='armando'
assert c.get('/v3',base_url=base,headers=h).status_code==200
print('Production Flask factory, PostgreSQL and MFA verified; no external calls')
'''
  r=subprocess.run([sys.executable,'-c',code],env=env,capture_output=True,text=True,timeout=60)
  assert r.returncode==0,r.stderr+'\n'+r.stdout
 finally:PG.tearDownClass()
