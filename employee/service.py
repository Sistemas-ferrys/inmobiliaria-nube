"""Deterministic workforce rules; no model, browser, or external writes."""
from datetime import datetime, timezone, timedelta, date
from zoneinfo import ZoneInfo
from decimal import Decimal
import hashlib
import hmac
import json
import re
import secrets
from werkzeug.security import generate_password_hash

UTC = timezone.utc
ROLES = {'employee','manager','hr','technician','accountant'}

def now(): return datetime.now(UTC)
def stamp(): return now().isoformat()
def uid(): return secrets.token_hex(16)
def iso(text):
    value = datetime.fromisoformat(str(text))
    if value.tzinfo is None: raise ValueError('Incluye zona horaria en las fechas')
    return value.astimezone(UTC)
def clean(text, limit=300):
    if not isinstance(text,str) or not 1 <= len(text.strip()) <= limit: raise ValueError('Motivo obligatorio o demasiado largo')
    return text.strip()
def request_key(key):
    if not isinstance(key,str) or not re.fullmatch(r'[\w-]{16,100}',key): raise ValueError('Falta clave única de operación')
    return key

class Workforce:
    def __init__(self, store, audit_key):
        if len(audit_key)<32: raise ValueError('HR_AUDIT_KEY debe ser independiente y fuerte')
        self.s=store; self.key=audit_key.encode()
    def audit(self,c,user,action,object_id='',detail=None):
        # Serialize per company through a dedicated policy row/advisory lock.
        if self.s.url: c.execute('SELECT pg_advisory_xact_lock(?)',(73900000+user['company'],))
        previous=c.execute('SELECT digest FROM hr_audit WHERE company=? ORDER BY created DESC,id DESC LIMIT 1',(user['company'],)).fetchone()
        prior=previous['digest'] if previous else ''
        identifier=uid(); created=stamp(); data=json.dumps(detail or {},sort_keys=True,separators=(',',':'))
        values=[identifier,user['company'],user['id'],action,object_id,created,prior,data]
        digest=hmac.new(self.key,json.dumps(values,separators=(',',':')).encode(),hashlib.sha256).hexdigest()
        c.execute('INSERT INTO hr_audit VALUES(?,?,?,?,?,?,?,?,?)',tuple(values[:7])+ (digest,data))
    def provision(self,company,username,password,name,role='employee',manager=None,odoo_id=None):
        if type(company) is not int or company<=0 or role not in ROLES: raise ValueError('Empresa o rol inválido')
        if len(password)<16: raise ValueError('Contraseña de al menos 16 caracteres')
        username=clean(username,80).lower(); name=clean(name,80); identifier=uid()
        with self.s.db(write=True) as c:
            if manager:
                m=c.execute('SELECT * FROM hr_users WHERE id=? AND company=? AND enabled=1',(manager,company)).fetchone()
                if not m or m['role'] not in ('manager','hr'): raise ValueError('Responsable de otra empresa o no autorizado')
            c.execute('INSERT INTO hr_users VALUES(?,?,?,?,?,?,?,?,?,?,?)',(identifier,company,username,generate_password_hash(password),name,role,manager,1,odoo_id,uid(),0))
        return identifier
    def policy(self,c,company):
        row=c.execute('SELECT data,version FROM hr_policy WHERE company=?',(company,)).fetchone()
        return (json.loads(row['data']),row['version']) if row else ({},0)
    def set_policy(self,user,data,expected):
        if user['role']!='hr': raise PermissionError('Solo RR. HH. configura reglas laborales')
        allowed={'timezone','weekly_hours','max_daily_hours','min_rest_hours','annual_leave_days','leave_types','holidays','flexible_self_service','notice_days'}
        if set(data)-allowed: raise ValueError('Regla no reconocida')
        ZoneInfo(data.get('timezone','Europe/Madrid'))
        for field,lower,upper in [('weekly_hours',1,80),('max_daily_hours',1,24),('min_rest_hours',0,48),('annual_leave_days',0,366),('notice_days',0,365)]:
            if field not in data or type(data[field]) not in (int,float) or not lower<=data[field]<=upper: raise ValueError('Configurar regla: '+field)
        types=data.get('leave_types',[])
        if not isinstance(types,list) or not types or len(types)>20 or not all(re.fullmatch(r'[a-z_]{2,30}',str(x)) for x in types): raise ValueError('Configurar tipos de ausencia sin detalles clínicos')
        holidays=data.get('holidays',[])
        if not isinstance(holidays,list) or len(holidays)>1000: raise ValueError('Festivos inválidos')
        for day in holidays: date.fromisoformat(day)
        if type(data.get('flexible_self_service')) is not bool: raise ValueError('Indica política de autoservicio')
        with self.s.db(write=True) as c:
            self.s.lock(c,user['id']); _,version=self.policy(c,user['company'])
            if version!=expected: raise ValueError('La política cambió; actualiza antes de guardar')
            c.execute('INSERT INTO hr_policy VALUES(?,?,?,?) ON CONFLICT(company) DO UPDATE SET version=excluded.version,data=excluded.data,updated=excluded.updated',(user['company'],version+1,json.dumps(data),stamp()))
            self.audit(c,user,'policy_updated',detail={'version':version+1})
        return {'version':version+1}
    def require_policy(self,c,user):
        policy,_=self.policy(c,user['company'])
        if not policy: raise ValueError('RR. HH. debe configurar y validar primero la política de la empresa')
        return policy
    def own_events(self,c,user):
        return [dict(r) for r in c.execute('SELECT * FROM hr_events WHERE company=? AND employee=? ORDER BY version',(user['company'],user['id']))]
    def clock(self,user,kind,key):
        if user['role'] not in ('employee','manager','hr'): raise PermissionError('Cuenta técnica sin acceso al fichaje')
        request_key(key)
        with self.s.db(write=True) as c:
            self.s.lock(c,user['id']); policy=self.require_policy(c,user)
            old=c.execute('SELECT * FROM hr_events WHERE employee=? AND key=?',(user['id'],key)).fetchone()
            if old:
                if old['kind']!=kind: raise ValueError('Clave reutilizada para otra acción')
                return {'event':dict(old),'persisted':True,'sync':'pending'}
            events=self.own_events(c,user); last=events[-1] if events else None
            previous=last['kind'] if last else 'exit'
            allowed={'exit':{'entry'},'entry':{'pause','exit'},'pause':{'resume','exit'},'resume':{'pause','exit'}}
            if kind not in allowed[previous]: raise ValueError('Acción fuera de orden; actualiza tu estado')
            created=stamp(); local=iso(created).astimezone(ZoneInfo(policy['timezone'])); period=local.strftime('%Y-%m')
            if c.execute('SELECT 1 FROM hr_periods WHERE company=? AND period=?',(user['company'],period)).fetchone(): raise ValueError('Período cerrado; solicita revisión a RR. HH.')
            version=(last['version']+1 if last else 1); identifier=uid()
            c.execute('INSERT INTO hr_events VALUES(?,?,?,?,?,?,?,?,?)',(identifier,user['company'],user['id'],user['id'],kind,created,policy['timezone'],version,key))
            c.execute('UPDATE hr_users SET version=? WHERE id=?',(version,user['id']))
            if kind in ('pause','exit') and previous in ('entry','resume'):
                payload={'employee_id':user['odoo_id'],'check_in':last['timestamp'],'check_out':created,'event_key':identifier}
                c.execute('INSERT INTO hr_outbox(id,company,employee,target,source_id,payload,state) VALUES(?,?,?,?,?,?,?)',(uid(),user['company'],user['id'],'hr.attendance',identifier,json.dumps(payload),'pending_configuration'))
            self.audit(c,user,'attendance_'+kind,identifier,{'version':version})
        return {'event':{'id':identifier,'kind':kind,'timestamp':created,'version':version},'persisted':True,'sync':'pending'}
    def _interval(self,start,end):
        start,end=iso(start),iso(end)
        if end<=start or end-start>timedelta(days=366): raise ValueError('Intervalo incorrecto; máximo un año')
        return start,end
    def _open_period(self,c,user,start,end,policy):
        current=start
        while current<=end:
            period=current.astimezone(ZoneInfo(policy['timezone'])).strftime('%Y-%m')
            if c.execute('SELECT 1 FROM hr_periods WHERE company=? AND period=?',(user['company'],period)).fetchone(): raise ValueError('Intervalo afecta a período cerrado')
            current=(current.replace(day=1)+timedelta(days=32)).replace(day=1)
        period=end.astimezone(ZoneInfo(policy['timezone'])).strftime('%Y-%m')
        if c.execute('SELECT 1 FROM hr_periods WHERE company=? AND period=?',(user['company'],period)).fetchone(): raise ValueError('Intervalo afecta a período cerrado')
    def _overlap(self,c,user,start,end,table='hr_requests',states=('pending','approved')):
        if table not in ('hr_requests','hr_schedules'): raise ValueError('Tabla inválida')
        marks=','.join('?' for _ in states)
        return c.execute('SELECT 1 FROM '+table+' WHERE company=? AND employee=? AND start_at<? AND end_at>? AND state IN ('+marks+')',(user['company'],user['id'],end.isoformat(),start.isoformat(),*states)).fetchone()
    def submit(self,user,kind,start,end,reason,key,event_id=None):
        if user['role']=='technician': raise PermissionError('Cuenta técnica sin acceso laboral')
        start,end=self._interval(start,end); request_key(key); reason=clean(reason)
        if kind not in ('vacation','correction','schedule','cancel') and not re.fullmatch(r'[a-z_]{2,30}',str(kind)): raise ValueError('Tipo inválido')
        with self.s.db(write=True) as c:
            self.s.lock(c,user['id']); policy=self.require_policy(c,user)
            existing=c.execute('SELECT * FROM hr_requests WHERE employee=? AND key=?',(user['id'],key)).fetchone()
            detail={'reason':reason,'event_id':event_id}
            if existing:
                if existing['kind']!=kind or existing['start_at']!=start.isoformat() or existing['end_at']!=end.isoformat() or json.loads(existing['detail'])!=detail: raise ValueError('Clave reutilizada con otro contenido')
                return dict(existing)
            if kind not in ('vacation','correction','schedule','cancel') and kind not in policy['leave_types']: raise ValueError('Ausencia no configurada')
            self._open_period(c,user,start,end,policy)
            if kind=='correction':
                original=c.execute('SELECT * FROM hr_events WHERE company=? AND employee=? AND id=?',(user['company'],user['id'],event_id)).fetchone()
                if not original: raise ValueError('Evento original no encontrado')
            elif kind=='cancel':
                original=c.execute("SELECT * FROM hr_requests WHERE id=? AND company=? AND employee=? AND state='approved'",(event_id,user['company'],user['id'])).fetchone()
                if not original or original['kind'] in ('cancel','correction'): raise ValueError('Solicitud aprobada no cancelable')
                if original['start_at']!=start.isoformat() or original['end_at']!=end.isoformat(): raise ValueError('La cancelación debe conservar el intervalo original')
            elif self._overlap(c,user,start,end): raise ValueError('Intervalo solapado con otra solicitud')
            units=round((end-start).total_seconds()/3600,4)
            if kind=='vacation':
                if start < now()+timedelta(days=policy['notice_days']): raise ValueError('No cumple el preaviso configurado; solicita revisión a RR. HH.')
                zone=ZoneInfo(policy['timezone']); first=start.astimezone(zone).date(); final=end.astimezone(zone).date()
                if first.year!=final.year: raise ValueError('Separa las vacaciones por año')
                # Defined unit: calendar days; configurable number, no assumed entitlement.
                units=(final-first).days+1
                used=sum(r['units'] for r in c.execute("SELECT units,start_at FROM hr_requests WHERE company=? AND employee=? AND kind='vacation' AND state IN ('pending','approved')",(user['company'],user['id'])) if iso(r['start_at']).astimezone(zone).year==first.year)
                if units+used>policy['annual_leave_days']: raise ValueError('Saldo insuficiente; pendiente y aprobado reservan saldo')
            if kind=='schedule': self.validate_schedule(c,user,start,end,policy)
            identifier=uid(); created=stamp()
            c.execute('INSERT INTO hr_requests VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(identifier,user['company'],user['id'],kind,start.isoformat(),end.isoformat(),units,json.dumps(detail),'pending',1,user['id'],created,key))
            self.audit(c,user,'request_submitted',identifier,{'kind':kind})
        return {'id':identifier,'state':'pending','version':1}
    def validate_schedule(self,c,user,start,end,policy):
        if end-start>timedelta(hours=policy['max_daily_hours']): raise ValueError('Supera el máximo diario autorizado')
        local=start.astimezone(ZoneInfo(policy['timezone']))
        if local.date().isoformat() in policy.get('holidays',[]): raise ValueError('Día festivo: requiere revisión de la política')
        if self._overlap(c,user,start,end,'hr_schedules',('approved',)): raise ValueError('Solapa horario aprobado')
        rest=timedelta(hours=policy['min_rest_hours'])
        for row in c.execute("SELECT start_at,end_at FROM hr_schedules WHERE company=? AND employee=? AND state='approved'",(user['company'],user['id'])):
            a,b=iso(row['start_at']),iso(row['end_at'])
            if (b<=start and start-b<rest) or (a>=end and a-end<rest): raise ValueError('No cumple el descanso mínimo configurado')
        monday=(local-timedelta(days=local.weekday())).date()
        seconds=(end-start).total_seconds()
        for row in c.execute("SELECT start_at,end_at FROM hr_schedules WHERE company=? AND employee=? AND state='approved'",(user['company'],user['id'])):
            when=iso(row['start_at']).astimezone(ZoneInfo(policy['timezone']))
            if (when-timedelta(days=when.weekday())).date()==monday: seconds+=(iso(row['end_at'])-iso(row['start_at'])).total_seconds()
        if seconds>policy['weekly_hours']*3600: raise ValueError('Supera la jornada semanal pactada')
    def can_review(self,c,user,target):
        employee=c.execute('SELECT * FROM hr_users WHERE id=? AND company=? AND enabled=1',(target,user['company'])).fetchone()
        if not employee or target==user['id']: raise PermissionError('No puedes aprobar esta solicitud')
        if user['role']=='hr' or (user['role']=='manager' and employee['manager']==user['id']): return employee
        raise PermissionError('Empleado fuera de tu equipo')
    def decide(self,user,identifier,decision,reason,version):
        if decision not in ('approved','denied'): raise ValueError('Decisión inválida')
        reason=clean(reason)
        with self.s.db(write=True) as c:
            row=c.execute('SELECT * FROM hr_requests WHERE id=? AND company=?',(identifier,user['company'])).fetchone()
            if not row: raise PermissionError('Solicitud no accesible')
            employee=self.can_review(c,user,row['employee']); self.s.lock(c,employee['id'])
            if row['state']!='pending' or row['version']!=version: raise ValueError('Solicitud ya resuelta o modificada; actualiza')
            policy=self.require_policy(c,user); start,end=iso(row['start_at']),iso(row['end_at']); self._open_period(c,user,start,end,policy)
            if decision=='approved' and row['kind']=='vacation':
                year=start.astimezone(ZoneInfo(policy['timezone'])).year
                reserved=sum(r['units'] for r in c.execute("SELECT units,start_at FROM hr_requests WHERE company=? AND employee=? AND kind='vacation' AND state IN ('pending','approved')",(user['company'],employee['id'])) if iso(r['start_at']).astimezone(ZoneInfo(policy['timezone'])).year==year)
                if reserved>policy['annual_leave_days']: raise ValueError('Saldo cambiado; RR. HH. debe revisar las solicitudes')
            if decision=='approved' and row['kind']=='schedule':
                self.validate_schedule(c,employee,start,end,policy)
                c.execute('INSERT INTO hr_schedules VALUES(?,?,?,?,?,?,?,?,?)',(uid(),user['company'],employee['id'],row['start_at'],row['end_at'],'approved',1,json.loads(row['detail'])['reason'],identifier))
            if decision=='approved' and row['kind']=='cancel':
                original=json.loads(row['detail'])['event_id']
                c.execute("UPDATE hr_schedules SET state='cancelled',version=version+1 WHERE company=? AND employee=? AND key=? AND state='approved'",(user['company'],employee['id'],original))
                if not c.execute("UPDATE hr_requests SET state='cancelled',version=version+1 WHERE id=? AND employee=? AND state='approved'",(original,employee['id'])).rowcount: raise ValueError('Solicitud original ya modificada')
            if not c.execute("UPDATE hr_requests SET state=?,version=version+1 WHERE id=? AND version=? AND state='pending'",(decision,identifier,version)).rowcount: raise ValueError('Resolución concurrente; actualiza')
            c.execute('INSERT INTO hr_decisions VALUES(?,?,?,?,?,?,?)',(uid(),user['company'],identifier,user['id'],decision,reason,stamp()))
            if decision=='approved' and row['kind']!='schedule':
                # Explicitly staged, never silently write hr.leave or rewrite attendance.
                target='hr.attendance.correction' if row['kind']=='correction' else 'hr.leave'
                c.execute('INSERT INTO hr_outbox(id,company,employee,target,source_id,payload,state) VALUES(?,?,?,?,?,?,?)',(uid(),user['company'],employee['id'],target,identifier,json.dumps({'request_id':identifier,'employee_id':employee['odoo_id']}),'pending_configuration'))
            self.audit(c,user,'request_'+decision,identifier,{'kind':row['kind']})
        return {'state':decision,'version':version+1,'sync':'pending_configuration'}
    def summary(self,user):
        if user['role']=='technician': return {'name':user['name'],'role':user['role'],'configuration_only':True}
        with self.s.db() as c:
            events=self.own_events(c,user); policy,version=self.policy(c,user['company'])
            requests=[dict(r) for r in c.execute('SELECT * FROM hr_requests WHERE company=? AND employee=? ORDER BY created DESC LIMIT 300',(user['company'],user['id']))]
            schedule=[dict(r) for r in c.execute("SELECT * FROM hr_schedules WHERE company=? AND employee=? AND state='approved' ORDER BY start_at DESC LIMIT 300",(user['company'],user['id']))]
            pending=c.execute("SELECT COUNT(*) AS n FROM hr_outbox WHERE company=? AND employee=? AND state!='confirmed'",(user['company'],user['id'])).fetchone()['n']
        seconds=0; opening=None
        for e in events:
            if e['kind'] in ('entry','resume'): opening=iso(e['timestamp'])
            elif opening:
                seconds+=max(0,(iso(e['timestamp'])-opening).total_seconds()); opening=None
        zone=ZoneInfo(policy.get('timezone','Europe/Madrid')); today=now().astimezone(zone)
        week=(today-timedelta(days=today.weekday())).replace(hour=0,minute=0,second=0,microsecond=0).astimezone(UTC)
        week_end=week+timedelta(days=7); weekly=0; opened=None
        for event in events:
            if event['kind'] in ('entry','resume'): opened=iso(event['timestamp'])
            elif opened:
                weekly+=max(0,(min(iso(event['timestamp']),week_end)-max(opened,week)).total_seconds());opened=None
        planned=sum(max(0,(min(iso(r['end_at']),week_end)-max(iso(r['start_at']),week)).total_seconds()) for r in schedule)
        reserved=sum(r['units'] for r in requests if r['kind']=='vacation' and r['state'] in ('approved','pending') and iso(r['start_at']).astimezone(zone).year==today.year)
        return {'name':user['name'],'role':user['role'],'state':events[-1]['kind'] if events else 'exit','worked_seconds':int(seconds),'week_worked_seconds':int(weekly),'week_planned_seconds':int(planned),'vacation_days_reserved':reserved,'vacation_days_remaining':max(0,policy['annual_leave_days']-reserved) if policy else None,'open_since':opening.isoformat() if opening else None,'events':events[-300:],'requests':requests,'schedule':schedule,'policy':policy,'policy_version':version,'sync_pending':pending,'notice':'Registro propio persistido. La sincronización Odoo se confirma por separado. No equivale a horas extra remunerables.'}

    def approvals(self,user):
        if user['role'] not in ('manager','hr'): raise PermissionError('Sin acceso a aprobaciones')
        with self.s.db() as c:
            query="SELECT r.*,u.name FROM hr_requests r JOIN hr_users u ON r.employee=u.id AND r.company=u.company WHERE r.company=? AND r.employee!=? AND r.state='pending'"
            params=[user['company'],user['id']]
            if user['role']=='manager': query+=' AND u.manager=?';params.append(user['id'])
            rows=[dict(r) for r in c.execute(query+' ORDER BY created LIMIT 300',params)]
        # Do not return justifications/clinical details in team lists.
        for row in rows: row.pop('detail',None)
        return rows
    def close_period(self,user,period,reason):
        if user['role']!='hr': raise PermissionError('Solo RR. HH. cierra períodos')
        if not re.fullmatch(r'\d{4}-(?:0[1-9]|1[0-2])',period): raise ValueError('Período inválido')
        clean(reason)
        with self.s.db(write=True) as c:
            self.s.lock(c,user['id'])
            policy=self.require_policy(c,user)
            zone=ZoneInfo(policy['timezone'])
            first=datetime.fromisoformat(period+'-01T00:00:00').replace(tzinfo=zone).astimezone(UTC)
            following=(first.astimezone(zone).replace(day=1)+timedelta(days=32)).replace(day=1).astimezone(UTC)
            if c.execute("SELECT 1 FROM hr_requests WHERE company=? AND state='pending' AND start_at<? AND end_at>=?",(user['company'],following.isoformat(),first.isoformat())).fetchone(): raise ValueError('Hay solicitudes pendientes en el período')
            c.execute('INSERT INTO hr_periods VALUES(?,?,?,?)',(user['company'],period,user['id'],stamp()))
            self.audit(c,user,'period_closed',period)
        return {'closed':period}
