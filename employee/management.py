"""Scoped employee operations; no access to Jarvis or commercial databases."""
import json,hashlib
from .access_upgrade import scope, company_names
from datetime import timedelta,date
from .service import now,stamp,uid,iso,request_key
from .hours import calculate,period_days

class Management:
    def __init__(self,workforce):self.w=workforce;self.s=workforce.s
    def subjects(self,actor):
        if actor['role']=='technician':raise PermissionError('Cuenta técnica sin acceso a personal')
        with self.s.db() as c:
            companies=scope(actor)
            users=[dict(r) for r in c.execute('SELECT * FROM hr_users WHERE company IN ('+','.join('?' for _ in companies)+') AND enabled=1 AND odoo_id IS NOT NULL AND odoo_id>0 AND role NOT IN (?,?) ORDER BY name',(*companies,'technician','accountant'))]
        if actor['role'] in ('hr','accountant'):return users
        if actor['role']=='manager':return [u for u in users if u['id']==actor['id'] or u['manager']==actor['id']]
        return [u for u in users if u['id']==actor['id']]
    def subject(self,actor,identifier):
        user=next((u for u in self.subjects(actor) if u['id']==identifier),None)
        if not user:raise PermissionError('Empleado fuera de tus permisos')
        return user
    def history(self,c,actor,user,kind,obj,data):
        c.execute('INSERT INTO hr_management_history VALUES(?,?,?,?,?,?,?,?)',(uid(),user['company'],user['id'],actor['id'],kind,obj,json.dumps(data,sort_keys=True),stamp()))
        self.w.audit(c,{**actor,'company':user['company']},kind,obj,{'employee':user['id']})
    def report(self,actor,identifier,start,end):
        user=self.subject(actor,identifier)
        with self.s.db(write=True) as c:
            self.w._legacy_seed(c,user);profile,checked,state=self.w.profile(c,user);rows=self.w.intervals(c,user)
            override=c.execute('SELECT data,version FROM hr_schedule_overrides WHERE employee=? AND company=?',(user['id'],user['company'])).fetchone()
            if override and state!='confirmed':
                plan=json.loads(override['data']);profile={**profile,'work_schedule':plan,'timezone':plan.get('timezone') or profile.get('timezone')}
            elif state!='confirmed' or not checked or now()-iso(checked)>timedelta(hours=24):profile={**profile,'work_schedule':{'verified':False,'error':'Conexión Odoo sin confirmar'}}
            corrections=[dict(r) for r in c.execute('SELECT * FROM hr_correction_requests WHERE employee=? AND company=? ORDER BY created',(user['id'],user['company']))]
            incidents=[dict(r) for r in c.execute('SELECT * FROM hr_weekly_reviews WHERE employee=? AND company=? AND start_date<=? AND end_date>=?',(user['id'],user['company'],end,start))]
        if actor['role']=='accountant':
            corrections=[{k:v for k,v in r.items() if k not in ('reason','decision_note')} for r in corrections]
        result=calculate(profile,rows,start,end)
        result.update(schedule_version=override['version'] if override else 0,employee={'id':user['id'],'name':profile.get('name') or user['name'],'company':user['company'],'company_name':company_names(self.s,scope(actor)).get(user['company'],'Empresa pendiente de verificar'),'odoo_id':user['odoo_id'],'manager':user['manager']},corrections=corrections,incidents=incidents,profile_checked=checked,source_state=state,can_edit=actor['id']==user['id'] or actor['role']=='hr' or actor['role']=='manager' and user['manager']==actor['id'],can_manage=actor['role']=='hr' or actor['role']=='manager' and user['manager']==actor['id'],can_correct_direct=actor['role']=='hr' and actor['id']!=user['id'])
        return result
    def request(self,actor,identifier,start,end,key,reason='',interval=None,version=None):
        user=self.subject(actor,identifier)
        if actor['role']=='accountant':raise PermissionError('Contabilidad solo consulta y exporta')
        if actor['id']!=identifier and not(actor['role']=='hr' or actor['role']=='manager' and user['manager']==actor['id']):raise PermissionError('Sin permiso de gestión')
        request_key(key);start=iso(start);end=iso(end) if end else None
        if end and end<=start:raise ValueError('La salida debe ser posterior a la entrada')
        if start>now()+timedelta(minutes=5) or end and end>now()+timedelta(minutes=5):raise ValueError('No se pueden registrar fichajes futuros')
        reason=str(reason).strip()[:500]
        with self.s.db(write=True) as c:
            self.s.lock(c,user['id']);self.w._legacy_seed(c,user)
            old=c.execute('SELECT * FROM hr_correction_requests WHERE employee=? AND key=?',(identifier,key)).fetchone()
            if old:
                if (old['start_at'],old['end_at'],old['interval_id'],old['reason'])!=(start.isoformat(),end.isoformat() if end else None,interval,reason):raise ValueError('Clave reutilizada con otros datos')
                return dict(old)
            original=c.execute('SELECT * FROM hr_intervals WHERE id=? AND employee=? AND company=?',(interval,identifier,user['company'])).fetchone() if interval else None
            if interval and (not original or original['version']!=version):raise ValueError('El registro no es propio o ha cambiado')
            self.w._overlap_interval(c,user,start,end,interval or '')
            pending=c.execute("SELECT 1 FROM hr_correction_requests WHERE employee=? AND state='requested' AND start_at<? AND (end_at IS NULL OR end_at>?)",(identifier,end.isoformat() if end else '9999',start.isoformat())).fetchone()
            if pending:raise ValueError('Ya hay una corrección pendiente para ese periodo')
            ident=uid();created=stamp()
            c.execute('INSERT INTO hr_correction_requests(id,company,employee,interval_id,base_version,start_at,end_at,reason,state,requested_by,created,key) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(ident,user['company'],identifier,interval,version,start.isoformat(),end.isoformat() if end else None,reason,'requested',actor['id'],created,key))
            self.history(c,actor,user,'correction_requested',ident,{'start':start.isoformat(),'end':end.isoformat() if end else None,'reason':reason,'original':dict(original) if original else None})
        return {'id':ident,'state':'requested','persisted':True,'sync':'approval_required'}
    def direct(self,actor,identifier,start,end,key,reason,interval=None,version=None):
        if actor['role']!='hr' or actor['id']==identifier:raise PermissionError('Solo RR. HH. puede corregir directamente fichajes ajenos autorizados')
        user=self.subject(actor,identifier)
        request_key(key);start=iso(start);end=iso(end) if end else None
        if end and end<=start:raise ValueError('La salida debe ser posterior a la entrada')
        if start>now() or end and end>now():raise ValueError('No se permiten fichajes futuros')
        reason=str(reason).strip()
        if not 1<=len(reason)<=500:raise ValueError('Indica un motivo de corrección de 1 a 500 caracteres')
        with self.s.db(write=True) as c:
            fresh=self.s.lock(c,user['id'])
            if not fresh or not fresh['enabled'] or fresh['company'] not in scope(actor):raise PermissionError('Empleado fuera de alcance')
            self.w._legacy_seed(c,user)
            history_key='admin:'+key
            prior=c.execute('SELECT * FROM hr_interval_history WHERE employee=? AND key=?',(identifier,history_key)).fetchone()
            if prior:
                old=c.execute('SELECT * FROM hr_correction_requests WHERE employee=? AND key=?',(identifier,history_key)).fetchone()
                if not old or old['requested_by']!=actor['id'] or (old['start_at'],old['end_at'],old['interval_id'],old['base_version'],old['reason'])!=(start.isoformat(),end.isoformat() if end else None,interval,version,reason):raise ValueError('Clave reutilizada con otros datos')
                return {'state':'approved','sync':'pending_configuration','id':old['id']}
            original=c.execute('SELECT * FROM hr_intervals WHERE id=? AND employee=? AND company=?',(interval,identifier,user['company'])).fetchone() if interval else None
            if interval and (not original or original['version']!=version):raise ValueError('El fichaje cambió. Actualiza el calendario')
            self.w._overlap_interval(c,user,start,end,interval or '')
            if c.execute("SELECT 1 FROM hr_correction_requests WHERE employee=? AND state='requested' AND (interval_id=? OR (start_at<? AND (end_at IS NULL OR end_at>?)))",(identifier,interval,end.isoformat() if end else '9999',start.isoformat())).fetchone():raise ValueError('Existe una solicitud pendiente para ese periodo; resuélvela antes')
            ident=interval or uid();v=original['version']+1 if original else 1;created=stamp();request_id=uid()
            payload={'id':ident,'start_at':start.isoformat(),'end_at':end.isoformat() if end else None,'version':v,'remote_id':original['remote_id'] if original else None,'remote_write_date':original['remote_write_date'] if original else None}
            if original:c.execute("UPDATE hr_intervals SET start_at=?,end_at=?,version=?,sync_state='pending_configuration',updated=? WHERE id=?",(payload['start_at'],payload['end_at'],v,created,ident))
            else:c.execute('INSERT INTO hr_intervals VALUES(?,?,?,?,?,?,?,?,?,?,?)',(ident,user['company'],identifier,payload['start_at'],payload['end_at'],v,'approved_correction',None,None,'pending_configuration',created))
            c.execute('INSERT INTO hr_interval_history VALUES(?,?,?,?,?,?,?,?,?,?)',(uid(),user['company'],identifier,ident,v,actor['id'],json.dumps(dict(original) if original else {}),json.dumps(payload),created,history_key))
            c.execute('INSERT INTO hr_correction_requests(id,company,employee,interval_id,base_version,start_at,end_at,reason,state,requested_by,created,key,decided_by,decided_at,decision_note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(request_id,user['company'],identifier,interval,version,payload['start_at'],payload['end_at'],reason,'approved',actor['id'],created,history_key,actor['id'],created,'Corrección directa por administración'))
            self.w._queue(c,user,payload)
            self.history(c,actor,user,'attendance_admin_corrected',ident,{'reason':reason,'original':dict(original) if original else None,'new':payload})
        return {'state':'approved','sync':'pending_configuration','id':request_id}
    def decide(self,actor,identifier,decision,note=''):
        if actor['role'] not in ('manager','hr'):raise PermissionError('Solo gestión de personal puede resolver')
        if decision not in ('approved','rejected'):raise ValueError('Decisión inválida')
        with self.s.db() as c:row=c.execute('SELECT * FROM hr_correction_requests WHERE id=?',(identifier,)).fetchone()
        if not row:raise ValueError('Solicitud no encontrada')
        user=self.subject(actor,row['employee'])
        if row['employee']==actor['id'] or row['requested_by']==actor['id']:raise PermissionError('Otra persona autorizada debe revisar tu solicitud')
        # Serialize decision with other HR writes; application of the interval and
        # decision are in a single transaction through the service connection.
        with self.s.db(write=True) as c:
            self.s.lock(c,user['id']);row=c.execute('SELECT * FROM hr_correction_requests WHERE id=?',(identifier,)).fetchone()
            if row['state']!= 'requested':raise ValueError('Solicitud ya resuelta')
            if decision=='approved':
                original=c.execute('SELECT * FROM hr_intervals WHERE id=? AND employee=?',(row['interval_id'],user['id'])).fetchone() if row['interval_id'] else None
                if row['interval_id'] and (not original or original['version']!=row['base_version']):raise ValueError('El fichaje cambió; revisa una nueva solicitud')
                self.w._overlap_interval(c,user,iso(row['start_at']),iso(row['end_at']) if row['end_at'] else None,row['interval_id'] or '')
                ident=row['interval_id'] or uid();version=(original['version']+1) if original else 1
                payload={'id':ident,'start_at':row['start_at'],'end_at':row['end_at'],'version':version,'remote_id':original['remote_id'] if original else None,'remote_write_date':original['remote_write_date'] if original else None}
                if original:c.execute("UPDATE hr_intervals SET start_at=?,end_at=?,version=?,sync_state='pending_configuration',updated=? WHERE id=?",(row['start_at'],row['end_at'],version,stamp(),ident))
                else:c.execute('INSERT INTO hr_intervals VALUES(?,?,?,?,?,?,?,?,?,?,?)',(ident,user['company'],user['id'],row['start_at'],row['end_at'],version,'approved_correction',None,None,'pending_configuration',stamp()))
                c.execute('INSERT INTO hr_interval_history VALUES(?,?,?,?,?,?,?,?,?,?)',(uid(),user['company'],user['id'],ident,version,actor['id'],json.dumps(dict(original) if original else {}),json.dumps(payload),stamp(),'approval:'+identifier))
                self.w._queue(c,user,payload)
            c.execute('UPDATE hr_correction_requests SET state=?,decided_by=?,decided_at=?,decision_note=? WHERE id=?',(decision,actor['id'],stamp(),str(note)[:500],identifier))
            self.history(c,actor,user,'correction_'+decision,identifier,{'note':str(note)[:500],'reason':row['reason']})
        return {'state':decision,'sync':'pending_configuration' if decision=='approved' else 'not_applicable'}
    def review(self,actor,reference=None):
        if actor['role'] not in ('manager','hr'):raise PermissionError('Solo gestión de personal puede revisar')
        results=[]
        for user in self.subjects(actor):
            with self.s.db() as c:profile,_,_=self.w.profile(c,user)
            from zoneinfo import ZoneInfo
            today=reference or now().astimezone(ZoneInfo(profile.get('timezone') or 'Europe/Madrid')).date()
            monday=today-timedelta(days=today.weekday()+7);sunday=monday+timedelta(days=6)
            report=self.report(actor,user['id'],monday.isoformat(),sunday.isoformat())
            delta=report['difference_seconds'];state='missing_calendar' if delta is None else 'open' if abs(delta)>=3600 else 'balanced'
            if report['incomplete_count']:state='incomplete'
            payload=json.dumps(report,sort_keys=True);digest=hashlib.sha256(payload.encode()).hexdigest();identifier=f"{user['company']}:{user['id']}:{monday}"
            with self.s.db(write=True) as c:
                old=c.execute('SELECT * FROM hr_weekly_reviews WHERE id=?',(identifier,)).fetchone()
                # Review metadata is excluded from its own input fingerprint.
                source={k:v for k,v in report.items() if k not in ('incidents','profile_checked')};encoded=json.dumps(source,sort_keys=True)
                if old and old['calculation']==encoded:continue
                if old and old['state']=='reviewed' and state=='open' and old['difference_seconds']==delta:state='reviewed'
                c.execute('INSERT INTO hr_weekly_reviews VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(company,employee,start_date) DO UPDATE SET expected_seconds=excluded.expected_seconds,worked_seconds=excluded.worked_seconds,difference_seconds=excluded.difference_seconds,state=excluded.state,calculation=excluded.calculation,updated=excluded.updated',(identifier,user['company'],user['id'],monday.isoformat(),sunday.isoformat(),report['expected_seconds'],report['worked_seconds'],delta,state,encoded,stamp()))
                self.history(c,actor,user,'weekly_review',identifier,{'state':state,'expected':report['expected_seconds'],'worked':report['worked_seconds'],'difference':delta})
            results.append({'employee':user['id'],'state':state,'period':monday.isoformat()})
        return results
