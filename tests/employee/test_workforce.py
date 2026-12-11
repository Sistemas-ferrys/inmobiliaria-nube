"""Local business and permission tests: synthetic staff, no external network."""
import json
import os
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
import pytest
from employee.storage import Storage
from employee.service import Workforce

POLICY={'timezone':'Europe/Madrid','weekly_hours':40,'max_daily_hours':9,'min_rest_hours':12,'annual_leave_days':30,'notice_days':0,'leave_types':['medical_appointment','personal'],'holidays':[],'flexible_self_service':False}
@pytest.fixture
def team(tmp_path):
    s=Storage(tmp_path/'hr.sqlite',url='');s.migrate();w=Workforce(s,'test-only-audit-key-'*3)
    def add(name,company=24,role='employee',manager=None):
        ident=w.provision(company,name,'synthetic-password-12345',name,role,manager,100)
        with s.db() as c:return dict(c.execute('SELECT * FROM hr_users WHERE id=?',(ident,)).fetchone())
    hr=add('rrhh',role='hr');m=add('manager',role='manager');e=add('worker',manager=m['id']);other=add('other',company=26);unmanaged=add('unmanaged');tech=add('tech',role='technician')
    w.set_policy(hr,POLICY,0)
    return w,hr,m,e,other,unmanaged,tech

def test_clock_persists_order_and_retries_once(team):
    w,hr,m,e,*_=team
    times=[datetime(2026,11,16,h,tzinfo=timezone.utc) for h in [8,10,11,15]]
    for i,kind in enumerate(['entry','pause','resume','exit']):
        with patch('employee.service.now',return_value=times[i]):
            a=w.clock(e,kind,'operation-key-'+str(i).zfill(6));b=w.clock(e,kind,'operation-key-'+str(i).zfill(6))
            assert a['event']['id']==b['event']['id']
    with w.s.db() as c:
        assert c.execute('SELECT COUNT(*) FROM hr_events').fetchone()[0]==4
        assert c.execute('SELECT COUNT(*) FROM hr_outbox').fetchone()[0]==2
    assert w.summary(e)['worked_seconds']==6*3600
    assert w.summary(e)['sync_pending']==2
    with pytest.raises(ValueError):w.clock(e,'exit','another-operation-key')

def test_originals_append_only_and_private(team):
    w,hr,m,e,other,_,tech=team
    event=w.clock(e,'entry','unique-operation-123')['event']['id']
    with pytest.raises(Exception):
        with w.s.db(write=True) as c:c.execute('DELETE FROM hr_events WHERE id=?',(event,))
    assert not w.summary(other)['events']
    assert w.summary(tech)['configuration_only']
    with pytest.raises(PermissionError):w.clock(tech,'entry','unique-operation-123')

def test_leave_approval_scope_self_and_duplicates(team):
    w,hr,m,e,other,unmanaged,_=team
    args=('vacation','2027-02-01T08:00:00+01:00','2027-02-02T16:00:00+01:00','Descanso solicitado','vacation-request-001')
    request=w.submit(e,*args)
    assert w.submit(e,*args)['id']==request['id']
    with pytest.raises(ValueError):w.submit(e,*args[:-1],'vacation-request-002')
    with pytest.raises(PermissionError):w.decide(e,request['id'],'approved','Me lo apruebo',1)
    with pytest.raises(PermissionError):w.decide(other,request['id'],'approved','Otro tenant',1)
    with pytest.raises(PermissionError):w.decide(unmanaged,request['id'],'approved','No soy responsable',1)
    assert w.approvals(m)[0]['id']==request['id']
    assert 'detail' not in w.approvals(m)[0]
    w.decide(m,request['id'],'approved','Cobertura revisada',1)
    with pytest.raises(ValueError):w.decide(m,request['id'],'approved','Duplicado',1)
    assert w.summary(e)['worked_seconds']==0
    assert len(w.summary(e)['requests'])==1

def test_vacation_balance_and_cancellation(team):
    w,hr,m,e,*_=team
    a=w.submit(e,'vacation','2027-01-01T08:00:00+01:00','2027-01-30T16:00:00+01:00','Vacaciones','vacation-all-001')
    w.decide(m,a['id'],'approved','Revisado',1)
    with pytest.raises(ValueError,match='Saldo'):w.submit(e,'vacation','2027-02-01T08:00:00+01:00','2027-02-01T16:00:00+01:00','Otro día','vacation-extra-001')
    cancel=w.submit(e,'cancel','2027-01-01T08:00:00+01:00','2027-01-30T16:00:00+01:00','Cancelar','cancel-request-001',a['id'])
    w.decide(m,cancel['id'],'approved','Cancelación revisada',1)
    assert w.submit(e,'vacation','2027-02-01T08:00:00+01:00','2027-02-01T16:00:00+01:00','Otro día','vacation-extra-002')

def test_schedule_rules_and_stale_policy(team):
    w,hr,m,e,*_=team
    with pytest.raises(ValueError):w.set_policy(hr,POLICY,0)
    a=w.submit(e,'schedule','2027-03-01T08:00:00+01:00','2027-03-01T16:00:00+01:00','Jornada','schedule-first-001')
    w.decide(m,a['id'],'approved','Horario acordado',1)
    with pytest.raises(ValueError,match='descanso'):w.submit(e,'schedule','2027-03-01T19:00:00+01:00','2027-03-01T21:00:00+01:00','Más horas','schedule-second-001')
    with pytest.raises(ValueError,match='máximo diario'):w.submit(e,'schedule','2027-03-03T08:00:00+01:00','2027-03-03T19:00:00+01:00','Más horas','schedule-third-001')

def test_correction_preserves_original_and_scopes(team):
    w,hr,m,e,other,*_=team
    event=w.clock(e,'entry','unique-original-001')['event']['id']
    with pytest.raises(ValueError):w.submit(other,'correction','2026-11-16T08:00:00+00:00','2026-11-16T16:00:00+00:00','Error','correction-001001',event)
    a=w.submit(e,'correction','2026-11-16T08:00:00+00:00','2026-11-16T16:00:00+00:00','Olvido','correction-001001',event)
    w.decide(m,a['id'],'approved','Corrección verificada',1)
    assert len(w.summary(e)['events'])==1
    assert w.summary(e)['requests'][0]['state']=='approved'

def test_audit_hash_chain(team):
    import hashlib,hmac
    w,hr,m,e,*_=team;w.clock(e,'entry','audited-operation-001')
    prior=''
    with w.s.db() as c: rows=c.execute('SELECT * FROM hr_audit WHERE company=? ORDER BY created,id',(24,)).fetchall()
    for r in rows:
        assert r['prev_hash']==prior
        data=[r[k] for k in ['id','company','actor','action','object_id','created','prev_hash','detail']]
        assert hmac.compare_digest(r['digest'],hmac.new(w.key,json.dumps(data,separators=(',',':')).encode(),hashlib.sha256).hexdigest())
        prior=r['digest']

def test_no_policy_means_no_fabricated_entitlement(team):
    w,hr,m,e,other,*_=team
    with pytest.raises(ValueError,match='política'):w.clock(other,'entry','unconfigured-operation-1')

def test_sync_timeout_does_not_duplicate_and_reads_reconcile(team):
    from employee.sync import synchronize
    w,hr,m,e,*_=team
    w.clock(e,'entry','synchronize-entry-001');w.clock(e,'exit','synchronize-exit-001')
    class Adapter:
        is_simulation=True
        calls=0;created=None
        def find(self,*a):return self.created
        def matches(self,a,b):return a.get('event_key')==b.get('event_key')
        def validate(self,*a):pass
        def create(self,company,target,payload):
            self.calls+=1;self.created={**payload,'id':42};raise TimeoutError()
    adapter=Adapter()
    with pytest.raises(PermissionError):synchronize(w,adapter)
    assert synchronize(w,adapter,True)[0]['state']=='uncertain'
    assert synchronize(w,adapter,True)[0]['state']=='confirmed'
    assert adapter.calls==1
