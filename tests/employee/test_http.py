import os
from unittest.mock import patch
import pytest
from employee.app import create_app
from test_workforce import team

@pytest.fixture
def web(team):
    w,hr,m,e,other,_,tech=team
    with patch.dict(os.environ,{'HR_AUDIT_KEY':'test-only-audit-key-'*3,'HR_SIMULATION':'true','HR_COOKIE_SECURE':'false'}):
        app=create_app(w.s);app.config['TESTING']=True
    return app,team

def sign(app,name):
    client=app.test_client()
    assert client.post('/session/login',json={'username':name,'password':'synthetic-password-12345'}).status_code==200
    r=client.get('/employee/me/summary');assert r.status_code==200
    return client,{'X-HR-CSRF':r.json['csrf']}

def test_session_isolation_csrf_and_injected_identity(web):
    app,team=web
    assert app.test_client().get('/employee/me/summary').status_code==401
    client,headers=sign(app,'worker')
    assert client.post('/employee/attendance',json={'kind':'entry','key':'unique-clock-operation'}).status_code==403
    assert client.post('/employee/attendance',json={'kind':'entry','key':'unique-clock-operation','company_id':26},headers=headers).status_code==403
    assert client.post('/employee/attendance',json={'kind':'entry','key':'unique-clock-operation'},headers={**headers,'Origin':'https://foreign.example'}).status_code==403
    assert client.post('/employee/attendance',json={'kind':'entry','key':'unique-clock-operation'},headers=headers).status_code==200
    other,h=sign(app,'other');assert other.get('/employee/me/summary').json['events']==[]
    assert client.get('/manager/approvals').status_code==403
    assert client.post('/hr/policy',json={'policy':{},'version':0},headers=headers).status_code==410
    assert app.test_client().get('/api/state').status_code==404

def test_revocation_and_technician_no_labor_data(web):
    app,(w,hr,m,e,*_)=web
    client,headers=sign(app,'worker')
    with w.s.db(write=True) as c:c.execute('UPDATE hr_users SET epoch=? WHERE id=?',('revoked',e['id']))
    assert client.get('/employee/me/summary').status_code==401
    tech,h=sign(app,'tech')
    assert tech.get('/employee/me/summary').json['configuration_only']
    assert tech.get('/manager/approvals').status_code==403
    assert tech.get('/employee/export?start=2026-01-01T00:00:00Z&end=2026-12-31T00:00:00Z&reason=consulta').status_code==403

def test_no_public_enable_override(web):
    app,team=web
    with patch.dict(os.environ,{'HR_AUDIT_KEY':'test-only-audit-key-'*3,'HR_SIMULATION':'false'}):
        with pytest.raises(RuntimeError):create_app(team[0].s)

def test_login_rate_limit_survives_app_instance(web):
    app,(w,*_)=web
    for _ in range(8):assert app.test_client().post('/session/login',json={'username':'worker','password':'incorrect'}).status_code==401
    assert app.test_client().post('/session/login',json={'username':'worker','password':'incorrect'}).status_code==429

def test_schema_idempotent_and_no_original_update(web):
    app,(w,hr,m,e,*_)=web
    client,h=sign(app,'worker');client.post('/employee/attendance',json={'kind':'entry','key':'repeatable-clock-key'},headers=h)
    w.s.migrate();assert len(w.summary(e)['events'])==1

def test_own_month_batch_and_export_no_reason_or_download_audit(web):
    app,(w,hr,m,e,other,*_)=web;client,h=sign(app,'worker')
    rows=[{'start':f'2026-10-{day:02d}T08:00:00Z','end':f'2026-10-{day:02d}T16:00:00Z','key':f'http-month-day-{day:02d}-001'} for day in range(1,32)]
    result=client.post('/employee/attendance/batch',json={'rows':rows},headers=h)
    assert result.status_code==200 and all(r['ok'] for r in result.json['results'])
    again=client.post('/employee/attendance/batch',json={'rows':rows},headers=h)
    assert [r['id'] for r in result.json['results']]==[r['id'] for r in again.json['results']]
    from employee.management import Management
    from employee.odoo_service import OdooWorkforce
    manager=Management(OdooWorkforce(w.s,'test-only-audit-key-'*3))
    for record in result.json['results']:manager.decide(m,record['id'],'approved','Prueba controlada')
    with w.s.db() as c:before=c.execute('SELECT COUNT(*) FROM hr_audit').fetchone()[0]
    response=client.get('/employee/export?start=2026-10-01T00:00:00Z&end=2026-10-31T23:59:59Z')
    assert response.status_code==200 and len(response.get_data(as_text=True).splitlines())==32
    with w.s.db() as c:assert c.execute('SELECT COUNT(*) FROM hr_audit').fetchone()[0]==before
    other_client,_=sign(app,'other')
    assert not other_client.get('/employee/me/summary').json['intervals']
