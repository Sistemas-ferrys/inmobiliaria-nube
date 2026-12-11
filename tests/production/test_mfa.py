import json,sqlite3
from contextlib import contextmanager
from unittest.mock import patch
from datetime import datetime
import pytest,pyotp
from cryptography.fernet import Fernet
from security.mfa import MFA,migrate

@pytest.fixture
def factor(tmp_path):
 p=tmp_path/'auth.sqlite'
 @contextmanager
 def db():
  c=sqlite3.connect(p);c.row_factory=sqlite3.Row
  try:
   with c:yield c
  finally:c.close()
 with db() as c:migrate(c);migrate(c)
 clock=[1800000000];return MFA(db,'employee',Fernet.generate_key().decode(),clock=lambda:clock[0]),clock,db

def enroll(m):
 token=m.begin('u','binding');s=m.status(token,lambda u:'binding',lambda u:'sintético');code=pyotp.TOTP(s['secret']).at(m.clock());result=m.confirm(token,code,lambda u:'binding');assert result['ok'];return token,s,result

def test_seed_encrypted_no_session_before_verification_and_recovery_one_use(factor):
 m,t,db=factor;token=m.begin('u','binding');s=m.status(token,lambda u:'binding',lambda u:'sintético')
 assert not m.valid_session('u','version-client')
 with db() as c:assert s['secret'] not in c.execute('SELECT secret_enc FROM security_mfa_factors').fetchone()[0]
 result=m.confirm(token,pyotp.TOTP(s['secret']).at(t[0]),lambda u:'binding');assert result['ok'] and len(result['recovery_codes'])==8
 assert m.valid_session('u',result['version']);assert not m.confirm(token,'000000',lambda u:'binding')['ok']
 ch=m.begin('u','binding');assert 'secret' not in m.status(ch,lambda u:'binding',lambda u:'sintético')
 code=result['recovery_codes'][0];assert m.confirm(ch,'',lambda u:'binding',code)['ok']
 assert not m.confirm(m.begin('u','binding'),'',lambda u:'binding',code)['ok']

def test_totp_replay_expiry_binding_and_audience(factor):
 m,t,db=factor;token,s,result=enroll(m);ch=m.begin('u','binding');code=pyotp.TOTP(s['secret']).at(t[0])
 assert not m.confirm(ch,code,lambda u:'binding')['ok']
 t[0]+=30;assert m.confirm(ch,pyotp.TOTP(s['secret']).at(t[0]),lambda u:'binding')['ok']
 ch=m.begin('u','binding');assert not m.confirm(ch,code,lambda u:'changed-password')['ok']
 other=MFA(db,'admin',Fernet.generate_key().decode(),clock=lambda:t[0]);assert not other.confirm(ch,code,lambda u:'binding')['ok']
 t[0]+=301;assert not m.confirm(ch,code,lambda u:'binding')['ok']

def test_persistent_rate_limit_across_new_challenges(factor):
 m,t,db=factor
 for _ in range(3):
  ch=m.begin('u','binding')
  for __ in range(5):assert not m.confirm(ch,'bad',lambda u:'binding')['ok']
 with pytest.raises(PermissionError):m.begin('u','binding')
 t[0]+=901;assert m.begin('u','binding')

def test_totp_rfc6238_reference():
 # RFC 6238 Appendix B, SHA-1, standard test secret and timestamp.
 t=pyotp.TOTP('GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ',digits=8)
 assert t.at(59)=='94287082' and t.at(1111111109)=='07081804'


def test_hr_password_cannot_access_api_until_mfa(tmp_path):
 from employee.storage import Storage
 from employee.service import Workforce
 from employee.app import create_app
 from security.mfa import migrate
 s=Storage(tmp_path/'hr.sqlite',url='');s.migrate()
 with s.db(write=True) as c:migrate(c)
 w=Workforce(s,'Synthetic-audit-key-long-enough-1234567');w.provision(24,'employee','Synthetic-password-1234567','Empleado sintético',odoo_id=123)
 with patch.dict('os.environ',{'HR_AUDIT_KEY':'Synthetic-audit-key-long-enough-1234567','HR_SIMULATION':'true','HR_COOKIE_SECURE':'true','INMO_PRODUCTION_ENTRY':'true','MFA_ENCRYPTION_KEY':Fernet.generate_key().decode()}):a=create_app(s,profile='employee')
 c=a.test_client();r=c.post('/session/login',json={'username':'employee','password':'Synthetic-password-1234567'},base_url='https://localhost')
 assert r.status_code==200 and r.json['mfa_required']
 assert c.get('/employee/me/summary',base_url='https://localhost').status_code==401
 status=c.get('/session/mfa/status',base_url='https://localhost').json
 r=c.post('/session/mfa/verify',json={'code':pyotp.TOTP(status['secret']).now()},headers={'X-MFA-Request':'1'},base_url='https://localhost')
 assert r.status_code==200 and len(r.json['recovery_codes'])==8
 assert c.get('/employee/me/summary',base_url='https://localhost').status_code==200
 assert c.get('/manager/corrections',base_url='https://localhost').status_code==404

def test_commercial_password_session_requires_mfa(tmp_path):
 from flask import Flask,request,jsonify
 from cloud.core import Store
 from cloud.runtime import Runtime
 from cloud.auth import Auth
 from security.web import commercial
 from security.mfa import migrate
 with patch.dict('os.environ',{'SESSION_SECRET':'Synthetic-session-secret-1234567890','PANEL_PASSWORD':'Synthetic-password-1234567','AUTHORIZED_COMPANY_IDS':'24,26,27,28,29,30,31,50','BOOTSTRAP_ADMIN_USER':'admin','COOKIE_SECURE':'true','MFA_ENCRYPTION_KEY':Fernet.generate_key().decode()}):
  s=Store(tmp_path/'crm.sqlite');Runtime(s)
  with s.db() as c:migrate(c)
  a=Flask(__name__);auth=Auth(a,s)
  @a.post('/session/login')
  def login():return (jsonify(ok=True),200) if auth.login(request.json['username'],request.json['password']) else (jsonify(ok=False),401)
  @a.get('/api/me')
  @auth.require
  def me():return jsonify(ok=True)
  commercial(a,s,auth)
  c=a.test_client();r=c.post('/session/login',json={'username':'admin','password':'Synthetic-password-1234567'},base_url='https://localhost')
  assert r.json['mfa_required'] and c.get('/api/me',base_url='https://localhost').status_code==401
  status=c.get('/session/mfa/status',base_url='https://localhost').json
  r=c.post('/session/mfa/verify',json={'code':pyotp.TOTP(status['secret']).now()},headers={'X-MFA-Request':'1'},base_url='https://localhost');assert r.status_code==200
  assert c.get('/api/me',base_url='https://localhost').status_code==200
  auth.save({'username':'admin','password':'Synthetic-new-password-1234567','role':'admin','companies':[24]})
  assert c.get('/api/me',base_url='https://localhost').status_code==401


def test_technical_hr_admin_has_private_access_without_becoming_employee(tmp_path):
 from employee.storage import Storage
 from employee.service import Workforce
 from employee.app import create_app
 from security.mfa import migrate
 s=Storage(tmp_path/'technical.sqlite',url='');s.migrate()
 with s.db(write=True) as c:migrate(c)
 w=Workforce(s,'Synthetic-audit-key-long-enough-1234567');identifier=w.provision(24,'armando','Synthetic-password-1234567','Administración técnica','hr')
 env={'HR_AUDIT_KEY':'Synthetic-audit-key-long-enough-1234567','HR_SIMULATION':'true','HR_COOKIE_SECURE':'true','INMO_PRODUCTION_ENTRY':'true','MFA_ENCRYPTION_KEY':Fernet.generate_key().decode(),'HR_GLOBAL_ADMIN_ID':identifier,'HR_ADMIN_COMPANY_IDS':'24,26,27,28,29,30,31,50'}
 with patch.dict('os.environ',env):
  a=create_app(s,profile='admin');c=a.test_client()
  r=c.post('/session/login',json={'username':'armando','password':'Synthetic-password-1234567'},base_url='https://localhost');assert r.json['mfa_required']
  status=c.get('/session/mfa/status',base_url='https://localhost').json
  assert c.post('/session/mfa/verify',json={'code':pyotp.TOTP(status['secret']).now()},headers={'X-MFA-Request':'1'},base_url='https://localhost').status_code==200
  assert c.get('/manager/corrections',base_url='https://localhost').status_code==200
  assert all(rule.rule!='/employee/attendance' for rule in a.url_map.iter_rules())
  from employee.management import Management
  with s.db() as db:actor=dict(db.execute('SELECT * FROM hr_users WHERE id=?',(identifier,)).fetchone())
  assert Management(w).subjects(actor)==[]
  public=create_app(s,profile='employee').test_client()
  assert public.post('/session/login',json={'username':'armando','password':'Synthetic-password-1234567'},base_url='https://localhost').status_code==401
