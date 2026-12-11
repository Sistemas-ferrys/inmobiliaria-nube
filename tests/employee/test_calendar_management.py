import json,io,zipfile
from datetime import date
from unittest.mock import patch
import pytest
from employee.hours import calculate
from employee.management import Management
from employee.odoo_service import OdooWorkforce
from employee.exports import xlsx,pdf
from test_workforce import team

def profile(w,user):
    from employee.service import stamp
    data={'timezone':'Europe/Madrid','work_schedule':{'verified':True,'rules':[{'weekday':d,'start':9,'end':17} for d in range(5)],'holidays':[]}}
    with w.s.db(write=True) as c:c.execute('INSERT INTO hr_odoo_profiles VALUES(?,?,?,?,?,?)',(user['id'],user['company'],user['odoo_id'],json.dumps(data),stamp(),'confirmed'))
    return data

def test_hours_week_absence_holiday_union_and_unknown():
    p={'timezone':'Europe/Madrid','work_schedule':{'verified':True,'rules':[{'weekday':d,'start':9,'end':17} for d in range(5)],'holidays':[{'start':'2026-11-02T00:00:00+01:00','end':'2026-11-03T00:00:00+01:00'}]},'leave_requests':[{'state':'validate','exact_start':'2026-11-03T09:00:00+01:00','exact_end':'2026-11-03T13:00:00+01:00','name':'Permiso'},{'state':'confirm','exact_start':'2026-11-04T09:00:00+01:00','exact_end':'2026-11-04T17:00:00+01:00'}]}
    r=calculate(p,[],'2026-11-02','2026-11-08');assert r['expected_seconds']==28*3600
    assert r['worked_seconds']==0 and r['days'][0]['holiday']
    assert calculate({},[],'2026-11-02','2026-11-08')['expected_seconds'] is None

def test_dst_closed_midnight_and_incomplete_do_not_invent_hours():
    intervals=[{'id':'x','start_at':'2026-10-24T23:00:00+02:00','end_at':'2026-10-25T04:00:00+01:00'},{'id':'y','start_at':'2026-10-25T10:00:00+01:00','end_at':None}]
    r=calculate({'timezone':'Europe/Madrid'},intervals,'2026-10-24','2026-10-25')
    assert r['worked_seconds']==6*3600 and r['incomplete_count']==1
    assert r['days'][0]['worked_seconds']==3600

def test_approval_retains_original_and_requires_other_authorized_actor(team):
    w=OdooWorkforce(team[0].s,'test-only-audit-key-'*3);service=Management(w);hr,manager,employee,other=team[1:5]
    own=w.rectify(employee,'2026-10-01T08:00:00Z','2026-10-01T16:00:00Z','calendar-original-001')
    req=service.request(employee,employee['id'],'2026-10-01T07:00:00Z','2026-10-01T15:00:00Z','calendar-correction-001','Hora incorrecta',own['id'],1)
    assert w.summary(employee)['intervals'][0]['version']==1
    with pytest.raises(PermissionError):service.decide(employee,req['id'],'approved')
    with pytest.raises(PermissionError):service.decide(other,req['id'],'approved')
    service.decide(manager,req['id'],'approved','Contrastado')
    assert w.summary(employee)['intervals'][0]['version']==2
    with w.s.db() as c:assert c.execute('SELECT COUNT(*) FROM hr_interval_history').fetchone()[0]==2
    with pytest.raises(ValueError):service.decide(manager,req['id'],'approved')

def test_rejected_request_and_batch_idempotency(team):
    w=OdooWorkforce(team[0].s,'test-only-audit-key-'*3);service=Management(w);manager,employee=team[2:4]
    args=(employee,employee['id'],'2026-10-01T08:00:00Z','2026-10-01T16:00:00Z','calendar-rejected-001','Olvido')
    req=service.request(*args);assert service.request(*args)['id']==req['id']
    service.decide(manager,req['id'],'rejected','Fechas incorrectas');assert not w.summary(employee)['intervals']

def test_previous_natural_week_and_threshold_and_dedupe(team):
    w=OdooWorkforce(team[0].s,'test-only-audit-key-'*3);service=Management(w);manager,employee=team[2:4];profile(w,employee)
    for day in range(2,7):w.rectify(employee,f'2026-11-{day:02d}T08:00:00Z',f'2026-11-{day:02d}T15:00:00Z','weekly-day-operation-'+str(day))
    service.review(manager,date(2026,11,11))
    with w.s.db() as c:
        row=c.execute('SELECT * FROM hr_weekly_reviews WHERE employee=?',(employee['id'],)).fetchone()
        assert row['start_date']=='2026-11-02' and row['end_date']=='2026-11-08' and row['difference_seconds']==-5*3600 and row['state']=='open'
        before=c.execute('SELECT COUNT(*) FROM hr_management_history').fetchone()[0]
    service.review(manager,date(2026,11,11))
    with w.s.db() as c:assert c.execute('SELECT COUNT(*) FROM hr_management_history').fetchone()[0]==before

def test_export_formats_parse_and_do_not_execute_formulas():
    rows=[['Empleado','Horas'],['=HYPERLINK("evil")',8],['José',-1]]
    raw=xlsx(rows)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        import xml.etree.ElementTree as ET
        for name in z.namelist():ET.fromstring(z.read(name))
        assert b'<f>' not in z.read('xl/worksheets/sheet1.xml')
    from pypdf import PdfReader
    result=PdfReader(io.BytesIO(pdf(rows)));assert len(result.pages)==1 and 'Horas' in result.pages[0].extract_text()

def test_accountant_scope_and_no_changes(team):
    w=OdooWorkforce(team[0].s,'test-only-audit-key-'*3);service=Management(w);employee=team[3];actor={**team[1],'role':'accountant'}
    assert service.subject(actor,employee['id'])['id']==employee['id']
    with pytest.raises(PermissionError):service.subject(actor,team[4]['id'])
    with pytest.raises(PermissionError):service.request(actor,employee['id'],'2026-10-01T08:00:00Z','2026-10-01T16:00:00Z','accountant-write-001')
    with pytest.raises(PermissionError):service.review(actor)

def test_http_accounting_exports_and_calendar_scope(team):
    from employee.app import create_app
    w=team[0];employee=team[3];profile(w,employee)
    account=w.provision(24,'accountant','synthetic-password-12345','Contabilidad','accountant')
    with patch.dict('os.environ',{'HR_AUDIT_KEY':'test-only-audit-key-'*3,'HR_COOKIE_SECURE':'false','HR_SIMULATION':'true'}):app=create_app(w.s)
    def client(name):
        c=app.test_client();assert c.post('/session/login',json={'username':name,'password':'synthetic-password-12345'}).status_code==200
        csrf=c.get('/employee/me/summary').json['csrf'];return c,{'X-HR-CSRF':csrf}
    c,h=client('accountant');query='?start=2026-11-02&end=2026-11-08&subject_id='+employee['id']
    assert c.get('/accounting/hours'+query).json['reports'][0]['expected_seconds']==40*3600
    assert c.get('/accounting/hours'+query+'&format=xlsx').data.startswith(b'PK')
    assert c.get('/accounting/hours'+query+'&format=pdf').data.startswith(b'%PDF')
    assert c.post('/manager/weekly-review',json={},headers=h).status_code==403
    assert c.get('/employee/calendar?subject_id='+team[4]['id']+'&start=2026-11-02&end=2026-11-08').status_code==403
    employee_client,eh=client('worker')
    assert employee_client.get('/accounting/hours'+query).status_code==403
    assert employee_client.get('/employee/calendar'+query).status_code==200
    result=employee_client.post('/employee/calendar/corrections',json={'start':'2026-11-02T08:00:00Z','end':'2026-11-02T16:00:00Z','key':'http-calendar-request-001'},headers=eh)
    assert result.status_code==200 and result.json['state']=='requested'
    assert not employee_client.get('/employee/me/summary').json['intervals']
