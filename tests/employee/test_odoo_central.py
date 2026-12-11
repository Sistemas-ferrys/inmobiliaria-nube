"""New HR contract. Synthetic records; no external requests or credentials."""
import json
from datetime import datetime, timezone
from unittest.mock import patch
import pytest
from employee.odoo_service import OdooWorkforce
from employee.odoo_worker import cycle
from employee.odoo_adapter import OdooHR
from test_workforce import team

def workforce(team):
    return OdooWorkforce(team[0].s, 'test-only-audit-key-'*3)

def profile(w, user, **extra):
    from employee.service import stamp
    data={'name':'Synthetic employee','timezone':'Europe/Madrid','user_id':1000,'leave_types':[{'id':1,'name':'Odoo leave','unit':'day','support_document':False}],**extra}
    with w.s.db(write=True) as c:
        c.execute('INSERT INTO hr_odoo_profiles VALUES(?,?,?,?,?,?) ON CONFLICT(employee) DO UPDATE SET data=excluded.data,checked=excluded.checked,state=excluded.state',(user['id'],user['company'],user['odoo_id'],json.dumps(data),stamp(),'confirmed'))

def test_free_clock_requires_no_parallel_policy_and_is_idempotent(team):
    w=workforce(team);user=team[4]  # No local policy in company 26.
    with patch('employee.odoo_service.stamp',return_value='2026-11-01T08:00:00+00:00'):
        first=w.clock(user,'entry','new-free-clock-entry-001')
        assert w.clock(user,'entry','new-free-clock-entry-001')['event']['id']==first['event']['id']
    with patch('employee.odoo_service.stamp',return_value='2026-11-01T16:00:00+00:00'):
        w.clock(user,'exit','new-free-clock-exit-001')
    summary=w.summary(user)
    assert summary['worked_seconds']==8*3600
    assert summary['intervals'][0]['end_at']
    with w.s.db() as c:
        assert c.execute("SELECT COUNT(*) FROM hr_outbox WHERE employee=? AND state='pending_configuration'",(user['id'],)).fetchone()[0]==1
        assert c.execute('SELECT COUNT(*) FROM hr_interval_history WHERE employee=?',(user['id'],)).fetchone()[0]==2

def test_own_retroactive_month_no_reason_no_approval_preserves_revisions(team):
    w=workforce(team);user=team[3];other=team[4]
    ids=[]
    for day in range(1,32):
        start=f'2026-10-{day:02d}T08:00:00+00:00';end=f'2026-10-{day:02d}T16:00:00+00:00'
        row=w.rectify(user,start,end,'month-retroactive-'+str(day));ids.append(row['id'])
        assert w.rectify(user,start,end,'month-retroactive-'+str(day))['id']==row['id']
    assert len(w.summary(user)['intervals'])==31
    assert not w.summary(other)['intervals']
    with pytest.raises(PermissionError):w.rectify(other,'2026-10-01T07:00:00Z','2026-10-01T15:00:00Z','foreign-correction-001',ids[0],1)
    w.rectify(user,'2026-10-01T07:00:00Z','2026-10-01T15:00:00Z','own-correction-001',ids[0],1)
    with pytest.raises(ValueError):w.rectify(user,'2026-10-01T06:00:00Z','2026-10-01T15:00:00Z','stale-correction-001',ids[0],1)
    with pytest.raises(ValueError):w.rectify(user,'2026-10-01T08:00:00Z','2026-10-01T14:00:00Z','overlap-correction-001')
    with pytest.raises(ValueError):w.rectify(user,'2099-10-01T08:00:00Z','2099-10-01T14:00:00Z','future-correction-001')
    with pytest.raises(Exception):
        with w.s.db(write=True) as c:c.execute('DELETE FROM hr_interval_history WHERE interval_id=?',(ids[0],))

def test_leave_requires_actual_odoo_types_not_local_policy(team):
    w=workforce(team);user=team[3];args=(1,'2027-01-04T08:00:00Z','2027-01-04T16:00:00Z','actual-leave-request-001')
    with pytest.raises(ValueError):w.submit_leave(user,*args)
    profile(w,user)
    saved=w.submit_leave(user,*args)
    assert saved['state']=='pending_sync'
    assert w.submit_leave(user,*args)['id']==saved['id']
    with pytest.raises(ValueError):w.submit_leave(user,999,*args[1:-1],'unknown-leave-request-001')
    profile(w,user,leave_types=[{'id':2,'unit':'day','support_document':True}])
    with pytest.raises(ValueError,match='documentación'):w.submit_leave(user,2,'2027-02-01T08:00:00Z','2027-02-01T16:00:00Z','documented-leave-request-001')

def test_sync_response_to_old_revision_does_not_confirm_new_revision(team):
    w=workforce(team);user=team[3];profile(w,user)
    interval=w.rectify(user,'2026-10-01T08:00:00Z','2026-10-01T16:00:00Z','sync-race-initial-001')
    class Adapter:
        def _permit_write(self,*a):pass
        def attendance(self,u,p,uncertain):
            w.rectify(user,'2026-10-01T07:00:00Z','2026-10-01T15:00:00Z','sync-race-revision-001',interval['id'],1)
            return {'id':501,'write_date':'2026-11-17 10:00:00'}
    # Other synthetic profiles are not involved in this worker fixture.
    with w.s.db(write=True) as c:c.execute('UPDATE hr_users SET odoo_id=NULL WHERE id!=?',(user['id'],))
    assert cycle(w.s,Adapter())[0]['state']=='confirmed'
    row=w.summary(user)['intervals'][0]
    assert row['version']==2 and row['sync_state']=='pending_configuration'
    assert row['remote_id']==501

class FakeOdoo:
    def __init__(self):self.calls=[];self.attendance=[];self.leaves=[];self.edited=False
    def __call__(self,model,method,company,**kw):
        self.calls.append((model,method,company,kw))
        if method=='fields_get':
            names={'hr.employee':['id','name','company_id','user_id','leave_manager_id'], 'hr.attendance':['id','employee_id','check_in','check_out','write_date'], 'hr.leave.type':['id','name','request_unit','leave_validation_type','responsible_ids','support_document'], 'hr.leave':['id','employee_id','holiday_status_id','request_date_from','request_date_to','state','write_date']}[model]
            return {n:{'type':'char'} for n in names}
        if model=='hr.employee':
            identifier=kw['domain'][0][2]
            return [{'id':identifier,'name':'Synthetic','company_id':[company,'Synthetic'],'user_id':[1000 if identifier==100 else 2000,'Synthetic'],'leave_manager_id':[1000,'Synthetic']}]
        if model=='hr.leave.type':return [{'id':1,'name':'Synthetic leave','request_unit':'day','support_document':False,'leave_validation_type':'both','responsible_ids':[3000]}]
        table=self.attendance if model=='hr.attendance' else self.leaves
        if method=='search_read':
            rows=list(table)
            for field,op,value in kw['domain']:
                if op=='=':rows=[r for r in rows if (r.get(field)[0] if isinstance(r.get(field),list) else r.get(field))==value]
            return rows
        if method=='create':
            vals=kw['vals_list'][0];row={'id':501,'write_date':'2026-11-17 10:00:00',**vals}
            if model=='hr.leave':row['state']='confirm'
            table.append(row);return [501]
        if method=='write':table[0]={**table[0],**kw['vals'],'write_date':'2026-11-17 10:01:00'};return True
        if method in ('action_approve','action_refuse'):
            table[0]={**table[0],'state':'validate1' if method=='action_approve' else 'refuse','write_date':'2026-11-17 10:01:00'};return True
        raise AssertionError((model,method))

USER={'company':24,'odoo_id':100,'role':'manager'}
PAYLOAD={'id':'local','version':1,'start_at':'2026-10-01T08:00:00Z','end_at':'2026-10-01T16:00:00Z','remote_id':None,'remote_write_date':None}

def test_adapter_creates_once_reads_back_and_respects_external_conflicts():
    fake=FakeOdoo();adapter=OdooHR(fake)
    first=adapter.attendance(USER,PAYLOAD)
    assert first['id']==501
    assert adapter.attendance(USER,PAYLOAD)['id']==501
    assert sum(method=='create' for _,method,_,_ in fake.calls)==1
    with pytest.raises(RuntimeError):adapter.attendance(USER,PAYLOAD,uncertain=True)
    with pytest.raises(ValueError):adapter.attendance(USER,{**PAYLOAD,'end_at':'2026-10-01T15:00:00Z','remote_id':501,'remote_write_date':'stale'})
    assert not any(method=='write' for _,method,_,_ in fake.calls)

def test_actual_double_approval_uses_only_eligible_actor_and_stage():
    fake=FakeOdoo();fake.leaves=[{'id':600,'employee_id':[200,'Synthetic'],'holiday_status_id':[1,'Synthetic'],'state':'confirm','write_date':'original'}]
    adapter=OdooHR(fake);payload={'remote_id':600,'target_odoo_employee':200,'decision':'approve','write_date':'original'}
    result=adapter.approve(USER,payload)
    assert result['state']=='validate1'  # Never claim final approval after stage one.
    with pytest.raises(PermissionError):adapter.approve(USER,{**payload,'write_date':result['write_date']})
    assert sum(method=='action_approve' for _,method,_,_ in fake.calls)==1

def test_default_real_transport_cannot_read_or_write(monkeypatch):
    monkeypatch.setenv('HR_ODOO_URL','https://example.invalid');monkeypatch.setenv('HR_READ_AUTHORIZED','true');monkeypatch.setenv('SIMULATION_MODE','true')
    adapter=OdooHR()
    with patch('cloud.safe_http.json_request') as transport:
        with pytest.raises(PermissionError):adapter.employee(USER)
        with pytest.raises(PermissionError):adapter._permit_write(USER,'attendance.interval')
        transport.assert_not_called()

def test_remote_snapshot_preserves_pending_correction_and_imports_actual_records(team):
    from employee.odoo_worker import merge_snapshot
    w=workforce(team);user=team[3]
    remote={'id':501,'start_at':'2026-10-01T08:00:00+00:00','end_at':'2026-10-01T16:00:00+00:00','write_date':'2026-11-17 10:00:00'}
    with w.s.db(write=True) as c:merge_snapshot(c,user,{'attendance':[remote]})
    interval=w.summary(user)['intervals'][0]
    assert interval['remote_id']==501 and interval['sync_state']=='confirmed'
    w.rectify(user,'2026-10-01T07:00:00Z','2026-10-01T15:00:00Z','correct-remote-import-001',interval['id'],1)
    snapshot={'attendance':[{**remote,'end_at':'2026-10-01T17:00:00+00:00','write_date':'2026-11-17 11:00:00'}]}
    with w.s.db(write=True) as c:merge_snapshot(c,user,snapshot)
    actual=w.summary(user)['intervals'][0]
    assert actual['end_at']=='2026-10-01T15:00:00+00:00' and actual['sync_state']=='pending_configuration'
    assert snapshot['attendance_conflicts']==1

def test_leave_create_is_read_back_and_does_not_mean_approval():
    fake=FakeOdoo();adapter=OdooHR(fake)
    payload={'type_id':1,'unit':'day','period':'am','start_at':'2027-01-04T08:00:00Z','end_at':'2027-01-04T16:00:00Z'}
    result=adapter.leave(USER,payload)
    assert result['state']=='confirm'
    with pytest.raises(ValueError):adapter.leave(USER,payload)
    assert sum(method=='create' for _,method,_,_ in fake.calls)==1
