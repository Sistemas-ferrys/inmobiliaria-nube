"""Explicit synchronization contract. No configured automatic external executor.

A remote uncertain creation is never blindly retried. An approved connector must
implement find(event_key), create(payload), and read(remote_id), with a durable
remote correlation field and schema/tenant/employee validation. These contracts
are exercised with a fake adapter; no Odoo HR schema is assumed.
"""
import json
import os
from .service import stamp

def synchronize(workforce,adapter,authorized=False):
    if not authorized: raise PermissionError('Sincronización RR. HH. no autorizada')
    if os.getenv('HR_SIMULATION','true')=='true' and getattr(adapter,'is_simulation',False) is not True:
        raise PermissionError('La simulación solo admite adaptadores simulados')
    store=workforce.s
    with store.db(write=True) as c:
        # A previous interruption after sending is uncertain, never an automatic POST.
        c.execute("UPDATE hr_outbox SET state='uncertain',error='interrupted' WHERE state='sending'")
        rows=[dict(r) for r in c.execute("SELECT * FROM hr_outbox WHERE state IN ('pending_configuration','retry','uncertain') ORDER BY id LIMIT 100")]
    result=[]
    for row in rows:
        try:
            # Read-only reconciliation before any mutation. Adapter enforces company.
            found=adapter.find(row['company'],row['employee'],row['source_id'])
            if found:
                if not adapter.matches(found,json.loads(row['payload'])): raise ValueError('conflict')
                state='confirmed';remote=str(found['id']);error=''
            elif row['state']=='uncertain':
                state='uncertain';remote=None;error='reconciliation_required'
            else:
                payload=json.loads(row['payload'])
                adapter.validate(row['company'],row['employee'],row['target'],payload)
                with store.db(write=True) as c:
                    if not c.execute("UPDATE hr_outbox SET state='sending',attempts=attempts+1 WHERE id=? AND state IN ('pending_configuration','retry')",(row['id'],)).rowcount:continue
                found=adapter.create(row['company'],row['target'],payload)
                if not found or not found.get('id') or not adapter.matches(found,payload):raise RuntimeError('uncertain')
                state='confirmed';remote=str(found['id']);error=''
        except ValueError:
            state='conflict';remote=None;error='schema_or_remote_conflict'
        except Exception:
            # A POST timeout is not a proven rejection, including Odoo outage.
            state='uncertain';remote=None;error='result_unconfirmed'
        with store.db(write=True) as c:
            c.execute('UPDATE hr_outbox SET state=?,remote_id=?,error=? WHERE id=?',(state,remote,error,row['id']))
        result.append({'id':row['id'],'state':state})
    return result
