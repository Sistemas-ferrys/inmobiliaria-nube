"""Independent HR integration worker. No commercial database access."""
import json,os,time
from datetime import timedelta
from .storage import Storage
from .service import now,stamp,iso,uid
from .odoo_adapter import OdooHR

def merge_snapshot(c,user,profile):
    """Cache verified remote records; never overwrite a pending own correction."""
    conflicts=0
    for remote in profile.pop('attendance',[]):
        row=c.execute('SELECT * FROM hr_intervals WHERE employee=? AND company=? AND remote_id=?',(user['id'],user['company'],remote['id'])).fetchone()
        identifier=row['id'] if row else 'odoo:'+str(user['company'])+':'+str(user['odoo_id'])+':'+str(remote['id'])
        if row and row['sync_state']!='confirmed':
            if row['remote_write_date'] and row['remote_write_date']!=remote['write_date']:conflicts+=1
            continue
        if row and row['start_at']==remote['start_at'] and row['end_at']==remote['end_at']:
            c.execute('UPDATE hr_intervals SET remote_write_date=? WHERE id=?',(remote['write_date'],identifier));continue
        version=row['version']+1 if row else 1
        new={'start_at':remote['start_at'],'end_at':remote['end_at'],'remote_id':remote['id'],'remote_write_date':remote['write_date'],'version':version,'source':'odoo'}
        key='odoo:'+str(remote['id'])+':'+remote['write_date']
        c.execute('INSERT INTO hr_interval_history VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(employee,key) DO NOTHING',(uid(),user['company'],user['id'],identifier,version,user['id'],json.dumps(dict(row) if row else {}),json.dumps(new),stamp(),key))
        if row:c.execute("UPDATE hr_intervals SET start_at=?,end_at=?,version=?,remote_write_date=?,sync_state='confirmed',updated=? WHERE id=?",(remote['start_at'],remote['end_at'],version,remote['write_date'],stamp(),identifier))
        else:
            # An unlinked local interval may represent this same remote record.
            # Do not silently merge its identity or create an overlapping copy.
            stop=remote['end_at'] or '9999-12-31T23:59:59+00:00'
            overlap=c.execute('SELECT 1 FROM hr_intervals WHERE employee=? AND company=? AND start_at<? AND (end_at IS NULL OR end_at>?)',(user['id'],user['company'],stop,remote['start_at'])).fetchone()
            if overlap:
                conflicts+=1;continue
            c.execute('INSERT INTO hr_intervals VALUES(?,?,?,?,?,?,?,?,?,?,?)',(identifier,user['company'],user['id'],remote['start_at'],remote['end_at'],version,'odoo',remote['id'],remote['write_date'],'confirmed',stamp()))
    profile['attendance_conflicts']=conflicts

def cycle(store,adapter):
    with store.db() as c:users=[dict(r) for r in c.execute("SELECT * FROM hr_users WHERE enabled=1 AND odoo_id IS NOT NULL AND role!='technician'")]
    from .access_upgrade import ids
    allowed=ids('HR_IMPORT_COMPANY_IDS')
    if allowed:users=[u for u in users if u['company'] in allowed]
    for user in users:
        with store.db() as c:old=c.execute('SELECT checked,state FROM hr_odoo_profiles WHERE employee=?',(user['id'],)).fetchone()
        if old and old['checked'] and now()-iso(old['checked'])<timedelta(minutes=15 if old['state']=='confirmed' else 1):continue
        try:
            profile=adapter.refresh(user)
            with store.db(write=True) as c:
                store.lock(c,user['id']);merge_snapshot(c,user,profile)
                c.execute('INSERT INTO hr_odoo_profiles VALUES(?,?,?,?,?,?) ON CONFLICT(employee) DO UPDATE SET data=excluded.data,checked=excluded.checked,state=excluded.state',(user['id'],user['company'],user['odoo_id'],json.dumps(profile),stamp(),'confirmed'))
        except Exception:
            # Never erase a previous snapshot or present it as freshly confirmed.
            with store.db(write=True) as c:c.execute("INSERT INTO hr_odoo_profiles VALUES(?,?,?,?,?,?) ON CONFLICT(employee) DO UPDATE SET checked=excluded.checked,state='error'",(user['id'],user['company'],user['odoo_id'],'{}',stamp(),'error'))
    byid={u['id']:u for u in users};done=[]
    with store.db() as c:rows=[dict(r) for r in c.execute("SELECT * FROM hr_outbox WHERE target IN ('attendance.interval','leave.request','leave.approval') AND state IN ('pending_configuration','retry','uncertain') ORDER BY id LIMIT 100")]
    for row in rows:
        user=byid.get(row['employee'])
        if not user or user['company']!=row['company']:continue
        payload=json.loads(row['payload']);uncertain=row['state']=='uncertain'
        if row['target']=='attendance.interval':
            with store.db() as c:
                interval=c.execute('SELECT * FROM hr_intervals WHERE id=? AND employee=? AND company=?',(payload['id'],user['id'],user['company'])).fetchone()
                prior=c.execute("SELECT 1 FROM hr_outbox WHERE employee=? AND target='attendance.interval' AND state IN ('sending','uncertain') AND source_id LIKE ? AND id!=?",(user['id'],'interval:'+payload['id']+':%',row['id'])).fetchone()
            if prior:continue
            if not interval:continue
            if interval['version']!=payload['version'] and not uncertain:
                with store.db(write=True) as c:c.execute("UPDATE hr_outbox SET state='superseded' WHERE id=?",(row['id'],))
                continue
            if interval['remote_id'] and payload.get('remote_id') not in (None,interval['remote_id']):
                with store.db(write=True) as c:c.execute("UPDATE hr_outbox SET state='conflict',error='La identidad remota cambió; revisar' WHERE id=?",(row['id'],))
                continue
            if interval['remote_id']:
                payload.update(remote_id=interval['remote_id'],remote_write_date=interval['remote_write_date'])
        # Do not claim a write if it is not explicitly enabled for this destination.
        try:adapter._permit_write(user,row['target'])
        except PermissionError:continue
        with store.db(write=True) as c:
            if not c.execute("UPDATE hr_outbox SET state='sending',attempts=attempts+1 WHERE id=? AND state IN ('pending_configuration','retry','uncertain')",(row['id'],)).rowcount:continue
        try:
            result=adapter.attendance(user,payload,uncertain) if row['target']=='attendance.interval' else adapter.leave(user,payload,uncertain) if row['target']=='leave.request' else adapter.approve(user,payload,uncertain)
            state='confirmed';error=''
        except (ValueError,PermissionError):state='conflict';error='Revisar identidad, esquema, permisos o cambios directos de Odoo';result=None
        except Exception:state='uncertain';error='Resultado sin confirmar. Conciliar con Odoo antes de repetir';result=None
        with store.db(write=True) as c:
            c.execute('UPDATE hr_outbox SET state=?,remote_id=?,error=? WHERE id=?',(state,str(result['id']) if result else None,error,row['id']))
            if row['target']=='attendance.interval':
                if result:
                    # A correction may have been saved while Odoo was replying.
                    # Retain the remote identity, but only confirm the exact revision
                    # that was sent. The newer revision remains pending.
                    c.execute('UPDATE hr_intervals SET remote_id=?,remote_write_date=?,sync_state=CASE WHEN version=? THEN ? ELSE sync_state END WHERE id=? AND employee=?',(result['id'],result.get('write_date'),payload['version'],state,payload['id'],user['id']))
                else:c.execute('UPDATE hr_intervals SET sync_state=? WHERE id=? AND employee=? AND version=?',(state,payload['id'],user['id'],payload['version']))
            elif row['target']=='leave.request':
                c.execute('UPDATE hr_leave_mirrors SET remote_id=?,remote_write_date=?,state=? WHERE id=? AND employee=?',(result['id'] if result else None,result.get('write_date') if result else None,result.get('state','confirmed') if result else state,payload['id'],user['id']))
        done.append({'id':row['id'],'state':state})
    return done

def main():
    if os.getenv('HR_READ_AUTHORIZED','false')!='true':raise RuntimeError('Autoriza primero la lectura del usuario de integración HR')
    if os.getenv('SIMULATION_MODE','true')=='true':raise RuntimeError('Worker real desactivado. No se utilizarán credenciales en simulación')
    store=Storage()
    if os.getenv('HR_TYPED_BALANCES','false')=='true':
        from .odoo_cloud import OdooHRCloud
        adapter=OdooHRCloud()
    else:adapter=OdooHR()
    with store.db(write=True) as c:c.execute("UPDATE hr_outbox SET state='uncertain',error='Reinicio durante operación; conciliar' WHERE state='sending'")
    next_import=0
    while True:
        if os.getenv('HR_IMPORT_EMPLOYEES','false')=='true' and time.monotonic()>=next_import:
            try:
                from .access_upgrade import import_employees
                result=import_employees(store,adapter)
                print('Importación Personal: '+json.dumps(result),flush=True)
            except Exception as exc:print('Importación pendiente: '+type(exc).__name__,flush=True)
            next_import=time.monotonic()+900
        try:cycle(store,adapter)
        except Exception:print('Integración HR pendiente de revisión; no se han registrado datos sensibles en logs.',flush=True)
        time.sleep(15)
if __name__=='__main__':main()
