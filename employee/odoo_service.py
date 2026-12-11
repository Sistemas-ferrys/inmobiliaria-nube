"""Own effective attendance with append-only revisions; Odoo owns HR policy.

The old Workforce service is kept only for historical compatibility. The HTTP
portal uses this service, which never requires or computes a local HR policy.
"""
import json,hashlib
from datetime import timedelta
from zoneinfo import ZoneInfo
from .service import Workforce,now,stamp,uid,iso,request_key

class OdooWorkforce(Workforce):
    def profile(self,c,user):
        row=c.execute('SELECT * FROM hr_odoo_profiles WHERE employee=? AND company=?',(user['id'],user['company'])).fetchone()
        return (json.loads(row['data']),row['checked'],row['state']) if row else ({},None,'pending_configuration')
    def _identity(self,user):
        if user['role'] not in ('employee','manager','hr'):raise PermissionError('Cuenta técnica sin acceso laboral')
    def intervals(self,c,user):
        return [dict(r) for r in c.execute('SELECT * FROM hr_intervals WHERE company=? AND employee=? ORDER BY start_at,id',(user['company'],user['id']))]
    def _overlap_interval(self,c,user,start,end,exclude=''):
        # Open intervals block any subsequent interval until closed/rectified.
        stop=end.isoformat() if end else '9999-12-31T23:59:59+00:00'
        if c.execute("SELECT 1 FROM hr_intervals WHERE company=? AND employee=? AND id!=? AND start_at<? AND (end_at IS NULL OR end_at>?)",(user['company'],user['id'],exclude,stop,start.isoformat())).fetchone():raise ValueError('La jornada se solapa con otro fichaje propio')
    def _history(self,c,user,identifier,version,old,new,key):
        c.execute('INSERT INTO hr_interval_history VALUES(?,?,?,?,?,?,?,?,?,?)',(uid(),user['company'],user['id'],identifier,version,user['id'],json.dumps(old,sort_keys=True),json.dumps(new,sort_keys=True),stamp(),key))
        self.audit(c,user,'attendance_revision',identifier,{'version':version,'operation':'own_correction' if old else 'own_entry'})
    def _queue(self,c,user,interval):
        # Keep old ambiguous sends for reconciliation; never replace them silently.
        c.execute("UPDATE hr_outbox SET state='superseded' WHERE employee=? AND target='attendance.interval' AND state IN ('pending_configuration','retry') AND source_id LIKE ?",(user['id'],'interval:'+interval['id']+':%'))
        source='interval:'+interval['id']+':'+str(interval['version'])
        payload={k:interval[k] for k in ('id','start_at','end_at','version','remote_id','remote_write_date')}
        payload['employee_id']=user['odoo_id']
        c.execute('INSERT INTO hr_outbox(id,company,employee,target,source_id,payload,state) VALUES(?,?,?,?,?,?,?)',(uid(),user['company'],user['id'],'attendance.interval',source,json.dumps(payload),'pending_configuration'))
    def _legacy_seed(self,c,user):
        # Derived view of immutable originals; deterministic IDs avoid reimport duplicates.
        events=self.own_events(c,user);opening=None
        for event in events:
            if event['kind'] in ('entry','resume'):opening=event
            elif opening:
                closed=event['timestamp'];source_id=event['id']
                old=c.execute('SELECT remote_id,state FROM hr_outbox WHERE source_id=?',(source_id,)).fetchone()
                remote=int(old['remote_id']) if old and old['remote_id'] and str(old['remote_id']).isdigit() else None
                state='confirmed' if old and old['state']=='confirmed' else 'pending_configuration'
                c.execute('INSERT INTO hr_intervals VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING',(opening['id'],user['company'],user['id'],opening['timestamp'],closed,1,'legacy',remote,None,state,closed))
                existing=c.execute('SELECT * FROM hr_intervals WHERE id=?',(opening['id'],)).fetchone()
                queued=c.execute("SELECT 1 FROM hr_outbox WHERE employee=? AND target='attendance.interval' AND source_id LIKE ?",(user['id'],'interval:'+opening['id']+':%')).fetchone()
                if existing['source']=='legacy' and not queued and state!='confirmed':
                    self._queue(c,user,dict(existing))
                    if old and old['state'] in ('sending','uncertain'):
                        c.execute("UPDATE hr_outbox SET state='uncertain',error='Histórico con resultado incierto: conciliar en Odoo antes de sincronizar' WHERE target='attendance.interval' AND source_id=?",('interval:'+opening['id']+':'+str(existing['version']),))
                        c.execute("UPDATE hr_intervals SET sync_state='uncertain' WHERE id=?",(opening['id'],))
                    elif old:c.execute("UPDATE hr_outbox SET state='superseded' WHERE source_id=? AND state IN ('pending_configuration','retry')",(source_id,))
                opening=None
        if opening:c.execute('INSERT INTO hr_intervals VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING',(opening['id'],user['company'],user['id'],opening['timestamp'],None,1,'legacy',None,None,'pending_configuration',opening['timestamp']))
    def clock(self,user,kind,key):
        self._identity(user);request_key(key)
        if kind not in ('entry','pause','resume','exit'):raise ValueError('Acción de fichaje no válida')
        with self.s.db(write=True) as c:
            fresh=self.s.lock(c,user['id'])
            if not fresh or not fresh['enabled']:raise PermissionError('Cuenta desactivada')
            old=c.execute('SELECT * FROM hr_events WHERE employee=? AND key=?',(user['id'],key)).fetchone()
            if old:
                if old['kind']!=kind:raise ValueError('Operación reutilizada para otra acción')
                return {'event':dict(old),'persisted':True,'sync':'pending'}
            self._legacy_seed(c,user);events=self.own_events(c,user);last=events[-1] if events else None
            previous=last['kind'] if last else 'exit'
            open_now=c.execute('SELECT 1 FROM hr_intervals WHERE company=? AND employee=? AND end_at IS NULL',(user['company'],user['id'])).fetchone()
            if not open_now and previous in ('entry','resume'):previous='exit'
            if open_now and previous in ('exit','pause'):previous='entry'
            allowed={'exit':{'entry'},'entry':{'pause','exit'},'resume':{'pause','exit'},'pause':{'resume','exit'}}
            if kind not in allowed[previous]:raise ValueError('Acción fuera de orden; actualiza el estado de tu jornada')
            profile,_,_=self.profile(c,user);zone=profile.get('timezone') or 'Europe/Madrid';created=stamp();version=(last['version']+1 if last else 1);identifier=uid()
            if kind in ('entry','resume'):
                self._overlap_interval(c,user,iso(created),None)
                interval={'id':identifier,'start_at':created,'end_at':None,'version':1,'remote_id':None,'remote_write_date':None}
                c.execute('INSERT INTO hr_intervals VALUES(?,?,?,?,?,?,?,?,?,?,?)',(identifier,user['company'],user['id'],created,None,1,'clock',None,None,'pending_configuration',created))
                self._history(c,user,identifier,1,{},interval,'clock:'+key)
                self._queue(c,user,interval)
            else:
                row=c.execute('SELECT * FROM hr_intervals WHERE company=? AND employee=? AND end_at IS NULL ORDER BY start_at DESC LIMIT 1',(user['company'],user['id'])).fetchone()
                if previous in ('entry','resume'):
                    if not row:raise ValueError('Fichaje abierto no encontrado; corrígelo desde Mis fichajes')
                    interval={**dict(row),'end_at':created,'version':row['version']+1}
                    if iso(created)<=iso(interval['start_at']):raise ValueError('La salida debe ser posterior a la entrada')
                    c.execute("UPDATE hr_intervals SET end_at=?,version=?,sync_state='pending_configuration',updated=? WHERE id=?",(created,interval['version'],created,row['id']))
                    self._history(c,user,row['id'],interval['version'],dict(row),interval,'clock:'+key)
                    self._queue(c,user,interval)
            c.execute('INSERT INTO hr_events VALUES(?,?,?,?,?,?,?,?,?)',(identifier,user['company'],user['id'],user['id'],kind,created,zone,version,key))
            c.execute('UPDATE hr_users SET version=? WHERE id=?',(version,user['id']))
            self.audit(c,user,'attendance_'+kind,identifier,{'version':version})
        return {'event':{'id':identifier,'kind':kind,'timestamp':created,'version':version},'persisted':True,'sync':'pending_configuration'}
    def rectify(self,user,start,end,key,identifier=None,version=None):
        self._identity(user);request_key(key);start=iso(start);end=iso(end) if end else None
        if end and end<=start:raise ValueError('La salida debe ser posterior a la entrada')
        if start>now()+timedelta(minutes=5) or (end and end>now()+timedelta(minutes=5)):raise ValueError('No se pueden registrar jornadas futuras')
        with self.s.db(write=True) as c:
            self.s.lock(c,user['id']);self._legacy_seed(c,user)
            old_operation=c.execute('SELECT * FROM hr_interval_history WHERE employee=? AND key=?',(user['id'],key)).fetchone()
            if old_operation:
                payload=json.loads(old_operation['new_data'])
                if payload['start_at']!=start.isoformat() or payload['end_at']!=(end.isoformat() if end else None) or (identifier and old_operation['interval_id']!=identifier):raise ValueError('No reutilices la operación con otras fechas')
                return {'id':old_operation['interval_id'],'version':old_operation['version'],'persisted':True,'sync':'pending_configuration'}
            row=c.execute('SELECT * FROM hr_intervals WHERE id=? AND company=? AND employee=?',(identifier,user['company'],user['id'])).fetchone() if identifier else None
            if identifier and not row:raise PermissionError('Solo puedes corregir tus fichajes')
            if row and row['version']!=version:raise ValueError('El fichaje cambió; actualiza antes de corregirlo')
            self._overlap_interval(c,user,start,end,identifier or '')
            identifier=identifier or uid();next_version=row['version']+1 if row else 1
            interval={'id':identifier,'start_at':start.isoformat(),'end_at':end.isoformat() if end else None,'version':next_version,'remote_id':row['remote_id'] if row else None,'remote_write_date':row['remote_write_date'] if row else None}
            if row:c.execute("UPDATE hr_intervals SET start_at=?,end_at=?,version=?,sync_state='pending_configuration',updated=? WHERE id=? AND version=?",(interval['start_at'],interval['end_at'],next_version,stamp(),identifier,version))
            else:c.execute('INSERT INTO hr_intervals VALUES(?,?,?,?,?,?,?,?,?,?,?)',(identifier,user['company'],user['id'],interval['start_at'],interval['end_at'],next_version,'retroactive',None,None,'pending_configuration',stamp()))
            self._history(c,user,identifier,next_version,dict(row) if row else {},interval,key)
            self._queue(c,user,interval)
        return {'id':identifier,'version':next_version,'persisted':True,'sync':'pending_configuration'}
    def submit_leave(self,user,type_id,start,end,key,unit='day',period='am'):
        self._identity(user);request_key(key);start,end=self._interval(start,end)
        if type(type_id) is not int or unit not in ('day','half_day','hour') or period not in ('am','pm'):raise ValueError('Tipo o unidad no válidos')
        with self.s.db(write=True) as c:
            self.s.lock(c,user['id']);profile,checked,status=self.profile(c,user)
            if status!='confirmed' or not checked or now()-iso(checked)>timedelta(hours=24):raise ValueError('Actualiza los tipos y permisos de Odoo antes de solicitar una ausencia')
            selected=next((r for r in profile.get('leave_types',[]) if r['id']==type_id),None)
            if not selected or unit!=selected.get('unit','day'):raise ValueError('El tipo o su duración no coinciden con Odoo')
            if selected.get('support_document'):raise ValueError('Este permiso requiere documentación. Tramítalo desde Odoo por su canal autorizado')
            old=c.execute('SELECT * FROM hr_leave_mirrors WHERE employee=? AND key=?',(user['id'],key)).fetchone()
            if old:
                if (old['type_id'],old['start_at'],old['end_at'],old['unit'],old['period'])!=(type_id,start.isoformat(),end.isoformat(),unit,period):raise ValueError('Operación reutilizada con otros datos')
                return dict(old)
            # Technical local overlap protection, not a parallel entitlement calculation.
            if c.execute("SELECT 1 FROM hr_leave_mirrors WHERE employee=? AND company=? AND start_at<? AND end_at>? AND state NOT IN ('refuse','cancel','rejected')",(user['id'],user['company'],end.isoformat(),start.isoformat())).fetchone():raise ValueError('Hay una solicitud propia solapada')
            identifier=uid();created=stamp()
            c.execute('INSERT INTO hr_leave_mirrors VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(identifier,user['company'],user['id'],type_id,start.isoformat(),end.isoformat(),unit,period,'pending_sync',None,None,created,key))
            payload={'id':identifier,'employee_id':user['odoo_id'],'type_id':type_id,'start_at':start.isoformat(),'end_at':end.isoformat(),'unit':unit,'period':period}
            c.execute('INSERT INTO hr_outbox(id,company,employee,target,source_id,payload,state) VALUES(?,?,?,?,?,?,?)',(uid(),user['company'],user['id'],'leave.request','leave:'+identifier,json.dumps(payload),'pending_configuration'))
            self.audit(c,user,'leave_requested',identifier,{'type_id':type_id})
        return {'id':identifier,'state':'pending_sync','sync':'pending_configuration'}
    def summary(self,user):
        if user['role']=='technician':return {'name':user['name'],'role':user['role'],'configuration_only':True}
        with self.s.db(write=True) as c:
            self._legacy_seed(c,user);intervals=self.intervals(c,user);events=self.own_events(c,user);profile,checked,status=self.profile(c,user)
            leaves=[dict(r) for r in c.execute('SELECT * FROM hr_leave_mirrors WHERE company=? AND employee=? ORDER BY created DESC LIMIT 500',(user['company'],user['id']))]
            remote={r['remote_id']:r for r in profile.get('leave_requests',[])}
            local_remote={r['remote_id'] for r in leaves if r['remote_id']}
            leaves=[{**r,'state':remote[r['remote_id']]['state']} if r['remote_id'] in remote else r for r in leaves]
            leaves.extend(r for key,r in remote.items() if key not in local_remote)
            for r in c.execute('SELECT id,kind,start_at,end_at,state FROM hr_requests WHERE company=? AND employee=? ORDER BY created DESC LIMIT 500',(user['company'],user['id'])):
                leaves.append({**dict(r),'type_name':'Histórico anterior · '+r['kind'],'state':'legacy_review','historical_state':r['state']})
        total=sum(max(0,(iso(r['end_at'])-iso(r['start_at'])).total_seconds()) for r in intervals if r['end_at'])
        zone=ZoneInfo(profile.get('timezone') or 'Europe/Madrid');today=now().astimezone(zone).replace(hour=0,minute=0,second=0,microsecond=0);day_start=today.astimezone(now().tzinfo);day_end=(today+timedelta(days=1)).astimezone(now().tzinfo)
        today_total=sum(max(0,(min(iso(r['end_at']),day_end)-max(iso(r['start_at']),day_start)).total_seconds()) for r in intervals if r['end_at'])
        state=events[-1]['kind'] if events else 'exit'
        # Rectifying an open interval can close an incomplete shift without an approval.
        open_interval=next((r for r in reversed(intervals) if r['end_at'] is None),None)
        if not open_interval and state in ('entry','resume'):state='exit'
        if open_interval and state in ('exit','pause'):state='entry'
        return {'name':profile.get('name') or user['name'],'role':user['role'],'state':state,'worked_seconds':int(total),'today_seconds':int(today_total),'intervals':intervals,'events':events[-300:],'requests':leaves,'profile_state':status,'profile_checked':checked,'odoo_employee_id':user['odoo_id'],'leave_types':profile.get('leave_types',[]),'balances':profile.get('balances',[]),'timezone':profile.get('timezone') or 'Europe/Madrid','sync_pending':sum(r['sync_state']!='confirmed' for r in intervals),'attendance_conflicts':profile.get('attendance_conflicts',0),'odoo_url':'https://patrimonice.odoo.com/odoo/attendances','notice':'Odoo gestiona empleados, horarios, permisos y saldos. Las operaciones locales pendientes no se presentan como sincronizadas.'}
