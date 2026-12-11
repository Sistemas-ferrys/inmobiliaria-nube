"""Dedicated JSON-2 connector, discovered schema and scoped HR operations only.

No commercial keys, no impersonation via client IDs, no blind repeat after a
possibly committed create. Actual Odoo API use is disabled until configured and
expressly authorized. Never use a master administrator account for this worker.
"""
import os,json
from datetime import datetime,timezone,timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
from .service import iso

class OdooHR:
    def __init__(self,requester=None):
        self.url=os.getenv('HR_ODOO_URL','').rstrip('/');self.key=os.getenv('HR_ODOO_API_KEY','');self.database=os.getenv('HR_ODOO_DB','')
        self.requester=requester;self.metadata={};self.current={}
        if requester is None:
            u=urlsplit(self.url)
            if u.scheme!='https' or not u.hostname or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:raise ValueError('Configura el origen HTTPS de Odoo HR')
    def call(self,model,method,company,**values):
        allowed={'hr.employee':{'fields_get','search_read'},'hr.attendance':{'fields_get','search_read','create','write'},'hr.leave.type':{'fields_get','search_read'},'resource.calendar.attendance':{'fields_get','search_read'},'resource.calendar.leaves':{'fields_get','search_read'},'resource.calendar':{'fields_get','search_read'},'hr.leave':{'fields_get','search_read','create','action_approve','action_refuse'}}
        allowed.update(getattr(self,'additional_read_models',{}))
        if method not in allowed.get(model,set()):raise PermissionError('Operación HR no permitida')
        if type(company) is not int or company<=0:raise ValueError('Compañía inválida')
        read=method in ('fields_get','search_read','get_allocation_data_request')
        context={'allowed_company_ids':[company],'lang':'es_ES'}
        extra=values.pop('context',{})
        if extra:
            if model!='hr.leave.type' or method!='get_allocation_data_request' or set(extra)!={'employee_id'} or type(extra['employee_id']) is not int or extra['employee_id']<=0:raise PermissionError('Contexto HR no autorizado')
            context.update(extra)
        if self.requester is None:
            if os.getenv('HR_READ_AUTHORIZED','false')!='true':raise PermissionError('Lectura Odoo HR sin autorización')
            if os.getenv('SIMULATION_MODE','true')!='false':raise PermissionError('Integración Odoo HR desactivada en simulación')
            if not self.key or not self.database:raise ValueError('Falta configuración privada Odoo HR')
            if not read:
                if os.getenv('HR_WRITES_AUTHORIZED','false')!='true' or os.getenv('SIMULATION_MODE','true')=='true':raise PermissionError('Escrituras Odoo HR bloqueadas')
            from cloud.safe_http import json_request
            return json_request(self.url+'/json/2/'+model+'/'+method,{**values,'context':context},{'Authorization':'bearer '+self.key,'X-Odoo-Database':self.database},hosts={urlsplit(self.url).hostname})
        return self.requester(model,method,company,**values,**({'context':context} if extra else {}))
    def fields(self,model,company):
        key=(model,company)
        if key not in self.metadata:self.metadata[key]=self.call(model,'fields_get',company,attributes=['type','relation','selection','readonly','required'])
        return self.metadata[key]
    def employee(self,user):
        if type(user.get('odoo_id')) is not int or user['odoo_id']<=0:raise ValueError('La cuenta no está vinculada a un empleado existente de Odoo')
        company=user['company'];meta=self.fields('hr.employee',company)
        if not all(f in meta for f in ('id','name','company_id')):raise ValueError('El esquema del empleado requiere revisar su relación con la empresa')
        fields=[f for f in ('id','name','company_id','user_id','parent_id','resource_calendar_id','attendance_manager_id','leave_manager_id','allocation_remaining_display','tz','write_date','resource_id') if f in meta]
        rows=self.call('hr.employee','search_read',company,domain=[['id','=',user['odoo_id']],['company_id','=',company]]+([['active','=',True]] if 'active' in meta else []),fields=fields,limit=2)
        if len(rows)!=1 or self.rel(rows[0].get('company_id'))!=company:raise PermissionError('Empleado no encontrado en la empresa autorizada')
        return rows[0]
    @staticmethod
    def rel(value):return value[0] if isinstance(value,(list,tuple)) and value else value if type(value) is int else None
    @staticmethod
    def dbtime(value):return iso(value).strftime('%Y-%m-%d %H:%M:%S') if value else False
    @staticmethod
    def utc(value):
        if not value:return None
        parsed=datetime.fromisoformat(str(value))
        return parsed.replace(tzinfo=timezone.utc).isoformat() if parsed.tzinfo is None else parsed.astimezone(timezone.utc).isoformat()
    def own_history(self,model,user,fields,date_field):
        # Read only this verified employee, with stable pagination. Odoo remains
        # authoritative, including records entered directly in its own UI.
        days=max(1,min(3660,int(os.getenv('HR_HISTORY_DAYS','366'))))
        since=(datetime.now(timezone.utc)-timedelta(days=days)).strftime('%Y-%m-%d')
        records=[];last=0
        for _ in range(200):
            page=self.call(model,'search_read',user['company'],domain=[['employee_id','=',user['odoo_id']],[date_field,'>=',since],['id','>',last]],fields=fields,limit=500,order='id asc')
            if any(self.rel(r.get('employee_id'))!=user['odoo_id'] or type(r.get('id')) is not int or r['id']<=last for r in page):raise PermissionError('Historial de otra identidad o paginación no confirmada')
            records.extend(page)
            if len(page)<500:return records
            last=page[-1]['id']
        raise ValueError('Historial demasiado grande: revisar el periodo de consulta')
    def refresh(self,user):
        employee=self.employee(user);company=user['company'];meta=self.fields('hr.leave.type',company)
        names=[f for f in ('id','name','company_id','request_unit','leave_validation_type','requires_allocation','support_document','responsible_ids') if f in meta]
        if not all(k in names for k in ('id','name','request_unit')):raise ValueError('Tipos de ausencia no compatibles; revisar esquema')
        domain=['|',['company_id','=',False],['company_id','=',company]] if 'company_id' in meta else []
        rows=self.call('hr.leave.type','search_read',company,domain=domain,fields=names,limit=200)
        timezone_name=employee.get('tz') or os.getenv('HR_TIMEZONE','Europe/Madrid')
        calendar=self.rel(employee.get('resource_calendar_id'))
        if calendar:
            calmeta=self.fields('resource.calendar',company)
            if 'tz' in calmeta:
                calendars=self.call('resource.calendar','search_read',company,domain=[['id','=',calendar]],fields=['id','tz'],limit=2)
                if len(calendars)==1 and calendars[0].get('tz'):timezone_name=calendars[0]['tz']
        ZoneInfo(timezone_name)
        leave_meta=self.fields('hr.leave',company);pending=[];leave_requests=[]
        if all(f in leave_meta for f in ('id','employee_id','state','holiday_status_id','request_date_from','request_date_to','write_date')):
            raw=self.own_history('hr.leave',user,['id','employee_id','state','holiday_status_id','request_date_from','request_date_to','write_date']+[f for f in ('date_from','date_to') if f in leave_meta],'request_date_from')
            for leave in raw:
                typ=next((t for t in rows if t['id']==self.rel(leave.get('holiday_status_id'))),None)
                if not typ:continue
                item={'id':leave['id'],'remote_id':leave['id'],'state':leave['state'],'write_date':leave['write_date'],'type_id':typ['id'],'start_at':datetime.fromisoformat(str(leave['request_date_from'])).replace(tzinfo=ZoneInfo(timezone_name)).isoformat(),'end_at':datetime.fromisoformat(str(leave['request_date_to'])).replace(hour=23,minute=59,second=59,tzinfo=ZoneInfo(timezone_name)).isoformat(),'approver_user_ids':self.approver_ids(employee,typ,leave['state'])}
                item.update(name=typ['name'],exact_start=self.utc(leave.get('date_from')),exact_end=self.utc(leave.get('date_to')))
                leave_requests.append(item)
                if leave['state'] in ('confirm','validate1'):pending.append(item)
        attendance_meta=self.fields('hr.attendance',company)
        fields=['id','employee_id','check_in','check_out','write_date']
        if not all(f in attendance_meta for f in fields):raise ValueError('Esquema de Asistencias sin confirmar')
        attendance=self.own_history('hr.attendance',user,fields,'check_in')
        for r in attendance:
            r['start_at']=self.utc(r['check_in']);r['end_at']=self.utc(r.get('check_out'))
            if not r['start_at'] or (r['end_at'] and iso(r['end_at'])<=iso(r['start_at'])):raise ValueError('Intervalo de Odoo inconsistente: revisar sin alterar')
        return {'name':employee['name'],'odoo_id':employee['id'],'company':company,'company_name':employee['company_id'][1] if isinstance(employee['company_id'],(list,tuple)) and len(employee['company_id'])>1 else '','user_id':self.rel(employee.get('user_id')),'parent_id':self.rel(employee.get('parent_id')),'attendance_manager_id':self.rel(employee.get('attendance_manager_id')),'leave_manager_id':self.rel(employee.get('leave_manager_id')),'timezone':timezone_name,'work_schedule':self.schedule(company,calendar,employee),'attendance':attendance,'leave_requests':leave_requests,'pending_leaves':pending,'leave_types':[{'id':r['id'],'name':r['name'],'unit':r.get('request_unit','day'),'validation':r.get('leave_validation_type'),'requires_allocation':r.get('requires_allocation'),'support_document':bool(r.get('support_document'))} for r in rows],'balances':[{'text':employee['allocation_remaining_display'],'source':'Odoo'}] if employee.get('allocation_remaining_display') else []}
    def schedule(self,company,calendar,employee):
        if not calendar:return {'verified':False,'error':'Empleado sin calendario asignado'}
        try:
            meta=self.fields('resource.calendar',company)
            names=[f for f in ('id','name','tz','flexible_hours','two_weeks_calendar') if f in meta]
            calendars=self.call('resource.calendar','search_read',company,domain=[['id','=',calendar]],fields=names,limit=2)
            if len(calendars)!=1:raise ValueError()
            am=self.fields('resource.calendar.attendance',company)
            required=['id','calendar_id','dayofweek','hour_from','hour_to']
            if not all(f in am for f in required):raise ValueError()
            fields=required+[f for f in ('date_from','date_to','week_type','display_type','day_period') if f in am]
            records=self.call('resource.calendar.attendance','search_read',company,domain=[['calendar_id','=',calendar]],fields=fields,limit=1001)
            if len(records)>1000:raise ValueError()
            rules=[{'weekday':int(r['dayofweek']),'start':r['hour_from'],'end':r['hour_to'],'date_from':r.get('date_from') or None,'date_to':r.get('date_to') or None,'week_type':r.get('week_type'),'day_period':r.get('day_period')} for r in records if not r.get('display_type')]
            lm=self.fields('resource.calendar.leaves',company)
            if not all(f in lm for f in ('id','calendar_id','resource_id','date_from','date_to')):raise ValueError()
            resource=self.rel(employee.get('resource_id'))
            domain=[['calendar_id','=',calendar]]+(['|',['resource_id','=',False],['resource_id','=',resource]] if resource else [['resource_id','=',False]])
            leaves=self.call('resource.calendar.leaves','search_read',company,domain=domain,fields=['id','resource_id','date_from','date_to'],limit=1001)
            if len(leaves)>1000:raise ValueError()
            return {'verified':bool(rules),'source':'Odoo','valid_from':datetime.now(ZoneInfo(calendars[0].get('tz') or os.getenv('HR_TIMEZONE','Europe/Madrid'))).date().isoformat(),'calendar_id':calendar,'calendar_name':calendars[0].get('name',''),'flexible':bool(calendars[0].get('flexible_hours')),'rules':rules,'holidays':[{'start':self.utc(r['date_from']),'end':self.utc(r['date_to'])} for r in leaves if not r.get('resource_id')],'excluded_intervals':[{'start':self.utc(r['date_from']),'end':self.utc(r['date_to'])} for r in leaves if r.get('resource_id')]}
        except Exception:return {'verified':False,'error':'Horario, festivos o permisos de lectura sin verificar'}
    def approver_ids(self,employee,typ,state):
        mode=typ.get('leave_validation_type');officers=typ.get('responsible_ids') or [];manager=self.rel(employee.get('leave_manager_id'))
        if mode=='both':return [manager] if state=='confirm' and manager else officers if state=='validate1' else []
        if mode=='manager':return [manager] if manager and state=='confirm' else []
        if mode=='hr':return officers if state=='confirm' else []
        return []

    def _permit_write(self,user,kind):
        if self.requester is not None:return
        if os.getenv('HR_WRITES_AUTHORIZED','false')!='true' or os.getenv('SIMULATION_MODE','true')!='false':raise PermissionError('Escrituras HR globalmente bloqueadas')
        permitted={int(x) for x in os.getenv('HR_WRITE_EMPLOYEE_IDS','').split(',') if x.strip().isdigit()}
        flag={'attendance.interval':'HR_ATTENDANCE_WRITES','leave.request':'HR_LEAVE_WRITES','leave.approval':'HR_APPROVAL_WRITES'}[kind]
        if user['odoo_id'] not in permitted or os.getenv(flag,'false')!='true':raise PermissionError('Empleado u operación sin autorización de escritura')
    def attendance(self,user,payload,uncertain=False):
        employee=self.employee(user);company=user['company'];meta=self.fields('hr.attendance',company)
        if not all(f in meta for f in ('id','employee_id','check_in','check_out','write_date')):raise ValueError('Campos de Asistencias no confirmados')
        fields=['id','employee_id','check_in','check_out','write_date'];start=self.dbtime(payload['start_at']);end=self.dbtime(payload['end_at']);remote=payload.get('remote_id')
        domain=[['employee_id','=',employee['id']]]+([['id','=',remote]] if remote else [['check_in','=',start]])
        rows=self.call('hr.attendance','search_read',company,domain=domain,fields=fields,limit=3)
        if len(rows)>1:raise ValueError('Coincidencias de fichaje ambiguas')
        row=rows[0] if rows else None
        if row and self.rel(row.get('employee_id'))!=employee['id']:raise PermissionError('Asistencia de otro empleado')
        if row and not remote and uncertain:raise RuntimeError('La creación incierta necesita vinculación manual verificada')
        if row and row.get('check_in')==start and (row.get('check_out') or False)==end:return row
        if uncertain:raise RuntimeError('Resultado incierto; conciliar antes de repetir')
        if remote:
            if not row or not payload.get('remote_write_date') or row['write_date']!=payload['remote_write_date']:raise ValueError('La asistencia fue modificada directamente en Odoo; revisar conflicto')
            self._permit_write(user,'attendance.interval')
            result=self.call('hr.attendance','write',company,ids=[remote],vals={'check_in':start,'check_out':end})
            if result is not True:raise RuntimeError('Odoo no confirmó la modificación')
        else:
            if row:raise ValueError('Existe un fichaje con la misma entrada y otra salida; no modificar a ciegas')
            self._permit_write(user,'attendance.interval')
            created=self.call('hr.attendance','create',company,vals_list=[{'employee_id':employee['id'],'check_in':start,'check_out':end}]);remote=created[0] if isinstance(created,list) and len(created)==1 else created if type(created) is int else None
            if not remote:raise RuntimeError('Odoo no confirmó la creación')
        rows=self.call('hr.attendance','search_read',company,domain=[['id','=',remote],['employee_id','=',employee['id']]],fields=fields,limit=2)
        if len(rows)!=1 or rows[0].get('check_in')!=start or (rows[0].get('check_out') or False)!=end:raise RuntimeError('No se ha confirmado el contenido del fichaje')
        return rows[0]
    def leave(self,user,payload,uncertain=False):
        employee=self.employee(user);company=user['company'];meta=self.fields('hr.leave',company)
        required=('id','employee_id','holiday_status_id','request_date_from','request_date_to','state','write_date')
        if not all(f in meta for f in required):raise ValueError('Campos de Ausencias no confirmados')
        timezone_name=employee.get('tz') or os.getenv('HR_TIMEZONE','Europe/Madrid')
        calendar=self.rel(employee.get('resource_calendar_id'))
        if calendar and 'tz' in self.fields('resource.calendar',company):
            calendars=self.call('resource.calendar','search_read',company,domain=[['id','=',calendar]],fields=['id','tz'],limit=2)
            if len(calendars)==1 and calendars[0].get('tz'):timezone_name=calendars[0]['tz']
        zone=ZoneInfo(timezone_name);start=iso(payload['start_at']).astimezone(zone);end=iso(payload['end_at']).astimezone(zone)
        types_meta=self.fields('hr.leave.type',company)
        if not all(f in types_meta for f in ('id','request_unit','support_document')):raise ValueError('Permisos de ausencia sin verificar')
        types=self.call('hr.leave.type','search_read',company,domain=[['id','=',payload['type_id']]],fields=['id','request_unit','support_document'],limit=2)
        if len(types)!=1 or types[0]['request_unit']!=payload['unit'] or types[0].get('support_document'):raise ValueError('El tipo de ausencia ha cambiado o requiere documentación en Odoo')
        fields=list(required);domain=[['employee_id','=',employee['id']],['holiday_status_id','=',payload['type_id']],['request_date_from','=',start.date().isoformat()],['request_date_to','=',end.date().isoformat()]]
        # Without a remote correlation field, an existing exact candidate is reviewed,
        # never automatically adopted after a create whose outcome was uncertain.
        rows=self.call('hr.leave','search_read',company,domain=domain,fields=fields,limit=3)
        if rows or uncertain:raise ValueError('Solicitud ya existente o incierta: conciliar en Odoo antes de repetir')
        values={'employee_id':employee['id'],'holiday_status_id':payload['type_id'],'request_date_from':start.date().isoformat(),'request_date_to':end.date().isoformat()}
        if payload['unit']=='hour':
            if start.date()!=end.date():raise ValueError('Los permisos por horas deben indicarse por día')
            for field in ('request_unit_hours','request_hour_from','request_hour_to'):
                if field not in meta:raise ValueError('Solicitud por horas no soportada por el esquema')
            values.update(request_unit_hours=True,request_hour_from=start.hour+start.minute/60,request_hour_to=end.hour+end.minute/60)
        elif payload['unit']=='half_day':
            for field in ('request_unit_half','request_date_from_period'):
                if field not in meta:raise ValueError('Medio día no soportado por el esquema')
            values.update(request_unit_half=True,request_date_from_period=payload['period'])
        self._permit_write(user,'leave.request')
        created=self.call('hr.leave','create',company,vals_list=[values]);remote=created[0] if isinstance(created,list) and len(created)==1 else created if type(created) is int else None
        if not remote:raise RuntimeError('Odoo no confirmó la solicitud')
        result=self.call('hr.leave','search_read',company,domain=[['id','=',remote],['employee_id','=',employee['id']]],fields=fields,limit=2)
        if len(result)!=1 or self.rel(result[0].get('employee_id'))!=employee['id'] or self.rel(result[0].get('holiday_status_id'))!=payload['type_id'] or result[0].get('request_date_from')!=values['request_date_from'] or result[0].get('request_date_to')!=values['request_date_to']:raise RuntimeError('No se confirmó el contenido de la solicitud en Odoo')
        return result[0]
    def approve(self,user,payload,uncertain=False):
        # Local HR role is necessary but never sufficient: Odoo's dedicated user
        # must itself be an authorized approver. No sudo/context impersonation.
        if user['role'] not in ('manager','hr'):raise PermissionError('No es un perfil aprobador')
        self._permit_write(user,'leave.approval');company=user['company']
        actor=self.employee(user)
        fields=['id','employee_id','holiday_status_id','state','write_date'];rows=self.call('hr.leave','search_read',company,domain=[['id','=',payload['remote_id']]],fields=fields,limit=2)
        if len(rows)!=1 or self.rel(rows[0]['employee_id'])!=payload['target_odoo_employee']:raise PermissionError('La solicitud pertenece a otra identidad')
        current=rows[0]
        target=self.employee({'company':company,'odoo_id':payload['target_odoo_employee']})
        typmeta=self.fields('hr.leave.type',company)
        if not all(k in typmeta for k in ('id','leave_validation_type','responsible_ids')):raise ValueError('Flujo de aprobación no verificado')
        types=self.call('hr.leave.type','search_read',company,domain=[['id','=',self.rel(current['holiday_status_id'])]],fields=['id','leave_validation_type','responsible_ids'],limit=2)
        actor_uid=self.rel(actor.get('user_id'))
        if len(types)!=1 or not actor_uid or actor_uid not in self.approver_ids(target,types[0],current['state']):raise PermissionError('Odoo no identifica al actor como aprobador de esta fase')
        if current['write_date']!=payload['write_date']:raise ValueError('La solicitud cambió en Odoo; actualiza')
        if uncertain:raise RuntimeError('Decisión incierta: consultar estado en Odoo')
        method='action_approve' if payload['decision']=='approve' else 'action_refuse'
        self.call('hr.leave',method,company,ids=[payload['remote_id']])
        result=self.call('hr.leave','search_read',company,domain=[['id','=',payload['remote_id']]],fields=fields,limit=2)
        if len(result)!=1:raise RuntimeError('No se confirmó la decisión')
        if result[0]['state']==current['state']:raise RuntimeError('Odoo no confirmó una transición de aprobación')
        return result[0]
