import json
import pytest
from test_workforce import team
from employee.incidents import Incidents

def pending(team,state='pending_configuration',attempts=0):
 s=team[0].s;e=team[3]
 with s.db(write=True) as c:
  c.execute('INSERT INTO hr_leave_mirrors VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',('leave-test',24,e['id'],1,'2026-11-04T00:00:00Z','2026-11-11T00:00:00Z','day','am','pending_sync',None,None,'2026-11-01T00:00:00Z','synthetic-leave-key'))
  c.execute('INSERT INTO hr_outbox(id,company,employee,target,source_id,payload,state,attempts) VALUES(?,?,?,?,?,?,?,?)',('queue-test',24,e['id'],'leave.request','leave:leave-test',json.dumps({'id':'leave-test'}),state,attempts))
 return Incidents(team[0])

def test_uncertain_or_conflict_never_resent_or_cancelled(team):
 s=pending(team,'uncertain',1)
 assert s.rows(team[1])[0]['action']=='reconcile_only'
 assert not s.rows(team[1])[0]['automatic_resend_allowed']
 with pytest.raises(ValueError):s.cancel_unsent_leave(team[1],'queue-test',True)
 with s.s.db() as c:assert c.execute('SELECT state FROM hr_outbox').fetchone()[0]=='uncertain'

def test_definitively_unsent_cancel_preserves_original_and_retry_is_idempotent(team):
 s=pending(team)
 with pytest.raises(ValueError):s.cancel_unsent_leave(team[1],'queue-test',False)
 assert s.cancel_unsent_leave(team[1],'queue-test',True)['state']=='cancelled'
 assert s.cancel_unsent_leave(team[1],'queue-test',True)['already_applied']
 with s.s.db() as c:
  assert c.execute('SELECT count(*) FROM hr_leave_mirrors').fetchone()[0]==1
  assert c.execute('SELECT count(*) FROM hr_audit WHERE action=?',('unsent_leave_cancelled',)).fetchone()[0]==1

def test_incident_scope_no_employee_or_other_company_access(team):
 s=pending(team)
 with pytest.raises(PermissionError):s.rows(team[3])
 with pytest.raises(PermissionError):s.cancel_unsent_leave({**team[1],'company':26},'queue-test',True)
