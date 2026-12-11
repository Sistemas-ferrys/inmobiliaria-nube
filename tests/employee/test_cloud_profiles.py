import json
from datetime import date
from unittest.mock import patch
import pytest
from test_workforce import team
from employee.app import create_app
from employee.cloud_management import CloudManagement,cutoff
from employee.odoo_service import OdooWorkforce
from employee.service import stamp

def app_for(team,profile):
 with patch.dict('os.environ',{'HR_AUDIT_KEY':'test-only-audit-key-'*3,'HR_SIMULATION':'true','HR_COOKIE_SECURE':'false'}):return create_app(team[0].s,profile=profile)
def login(app,name):
 c=app.test_client();assert c.post('/session/login',json={'username':name,'password':'synthetic-password-12345'}).status_code==200
 return c
def cloud(team):
 w=OdooWorkforce(team[0].s,'test-only-audit-key-'*3);e=team[3]
 data={'name':'Trabajador','timezone':'Europe/Madrid','work_schedule':{'verified':True,'source':'Odoo','rules':[{'weekday':d,'start':9,'end':13} for d in range(5)]+[{'weekday':d,'start':15,'end':18} for d in range(5)],'holidays':[]}}
 with w.s.db(write=True) as c:c.execute('INSERT INTO hr_odoo_profiles VALUES(?,?,?,?,?,?)',(e['id'],e['company'],e['odoo_id'],json.dumps(data),stamp(),'confirmed'))
 return CloudManagement(w),data

def test_employee_profile_no_admin_routes_and_hr_role_reduced_to_self(team):
 a=app_for(team,'employee');rules={r.rule for r in a.url_map.iter_rules()}
 assert not any(r.startswith(('/manager/','/admin/','/accounting/','/hr/')) for r in rules)
 assert '/employee/leaves' in rules
 c=login(a,'rrhh');assert [p['id'] for p in c.get('/employee/calendar/people').json]==[team[1]['id']]
 assert c.get('/employee/calendar?subject_id='+team[3]['id']).status_code==403
 assert c.get('/manager/corrections').status_code==404

def test_sessions_cannot_cross_audiences_even_after_renaming_cookie(team):
 c=login(app_for(team,'employee'),'rrhh');token=c.get_cookie('inmo_hr_employee').value
 admin=app_for(team,'admin');other=admin.test_client();other.set_cookie('inmo_hr_admin',token)
 assert other.get('/employee/me/summary').status_code==401
 assert other.post('/session/login',json={'username':'worker','password':'synthetic-password-12345'}).status_code==401
 assert login(admin,'rrhh').get('/employee/me/summary').status_code==200
 assert '/manager/employee' not in {r.rule for r in admin.url_map.iter_rules()}
 assert '/manager/schedule' not in {r.rule for r in admin.url_map.iter_rules()}

def test_unlinked_account_cannot_enter_and_password_retained(team):
 with team[0].s.db(write=True) as c:
  old=c.execute('SELECT password_hash FROM hr_users WHERE id=?',(team[3]['id'],)).fetchone()[0];c.execute('UPDATE hr_users SET odoo_id=NULL WHERE id=?',(team[3]['id'],))
 c=app_for(team,'employee').test_client();assert c.post('/session/login',json={'username':'worker','password':'synthetic-password-12345'}).status_code==401
 with team[0].s.db() as db:assert db.execute('SELECT password_hash FROM hr_users WHERE id=?',(team[3]['id'],)).fetchone()[0]==old

def test_split_plan_requires_attestation_no_direct_writes_and_retry_batch(team):
 s,data=cloud(team);e=team[3];hr=team[1];p=s.preview(e,e['id'],'2026-11-02')
 assert len(p['proposals'])==2 and p['proposals'][0]['start']=='2026-11-02T08:00:00+00:00'
 args=(e,e['id'],p['day'],p['fingerprint'],'cloud-plan-operation-001')
 with pytest.raises(ValueError):s.request_plan(*args,False)
 with pytest.raises(PermissionError):s.request_plan(hr,*args[1:],True)
 r=s.request_plan(*args,True);assert r['all_confirmed']
 assert [x['id'] for x in r['results']]==[x['id'] for x in s.request_plan(*args,True)['results']]
 with s.s.db() as c:assert c.execute('SELECT count(*) FROM hr_intervals').fetchone()[0]==0
 ids=[x['id'] for x in r['results']];assert s.decide_batch(hr,e['id'],ids,'approved')['all_confirmed']
 assert all(x['already_applied'] for x in s.decide_batch(hr,e['id'],ids,'approved')['results'])
 with s.s.db() as c:
  assert c.execute('SELECT count(*) FROM hr_intervals').fetchone()[0]==2
  assert c.execute('SELECT count(*) FROM hr_interval_history').fetchone()[0]==2
 assert not s.decide_batch(hr,e['id'],ids,'rejected')['all_confirmed']

def test_untrusted_or_changed_schedule_and_absence(team):
 s,data=cloud(team);e=team[3];p=s.preview(e,e['id'],'2026-11-02')
 data['leave_requests']=[{'state':'validate','exact_start':'2026-11-02T09:00:00+01:00','exact_end':'2026-11-02T13:00:00+01:00'}]
 with s.s.db(write=True) as c:c.execute('UPDATE hr_odoo_profiles SET data=? WHERE employee=?',(json.dumps(data),e['id']))
 assert len(s.preview(e,e['id'],'2026-11-02')['proposals'])==1
 with pytest.raises(ValueError):s.request_plan(e,e['id'],p['day'],p['fingerprint'],'cloud-plan-operation-002',True)
 data['work_schedule']['source']='approved_local_override'
 with s.s.db(write=True) as c:c.execute('UPDATE hr_odoo_profiles SET data=? WHERE employee=?',(json.dumps(data),e['id']))
 with pytest.raises(ValueError):s.preview(e,e['id'],'2026-11-02')

def test_repeat_migration_password_session_and_logout_preserved(team):
 c=login(app_for(team,'employee'),'worker')
 with team[0].s.db() as db:before=[tuple(r) for r in db.execute('SELECT * FROM hr_users ORDER BY id')]
 team[0].s.migrate();team[0].s.migrate()
 with team[0].s.db() as db:assert before==[tuple(r) for r in db.execute('SELECT * FROM hr_users ORDER BY id')]
 csrf=c.get('/employee/me/summary').json['csrf'];assert c.post('/session/logout',json={},headers={'X-HR-CSRF':csrf}).status_code==200
 with team[0].s.db() as db:assert db.execute('SELECT count(*) FROM hr_session_audiences').fetchone()[0]==0
 assert cutoff(date(2026,8,31))==date(2026,2,28)

def test_new_cloud_publication_blocked_until_mfa(team):
 with patch.dict('os.environ',{'HR_AUDIT_KEY':'test-only-audit-key-'*3,'HR_SIMULATION':'true','DEPLOYMENT_ENV':'railway'}):
  with pytest.raises(RuntimeError,match='MFA'):create_app(team[0].s,profile='employee')
