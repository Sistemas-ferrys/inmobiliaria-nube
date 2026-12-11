"""Opt-in authoritative Odoo 19 leave balances. Never compute entitlement locally."""
import math
from datetime import datetime
from zoneinfo import ZoneInfo
from .odoo_adapter import OdooHR
from .service import stamp
class OdooHRCloud(OdooHR):
 additional_read_models={'hr.leave.type':{'fields_get','search_read','get_allocation_data_request'},'hr.leave.allocation':{'fields_get','search_read'}}
 def refresh(self,user):
  p=super().refresh(user);p['balances']=self.balances(user,p['leave_types'],p['timezone']);return p
 def balances(self,user,types,timezone):
  self.employee(user)
  target=datetime.now(ZoneInfo(timezone)).date().isoformat();base={'source':'Odoo','checked':stamp(),'as_of':target};allowed={t['id']:t for t in types}
  try:
   raw=self.call('hr.leave.type','get_allocation_data_request',user['company'],context={'employee_id':user['odoo_id']},target_date=target,hidden_allocations=True)
   if not isinstance(raw,list) or len(raw)>500:raise ValueError('Respuesta inválida')
   indexed={}
   for row in raw:
    if not isinstance(row,(list,tuple)) or len(row)!=4 or type(row[3]) is not int or row[3] not in allowed or row[3] in indexed:raise ValueError('Tipo inesperado o duplicado')
    v=row[1];t=allowed[row[3]]
    if not isinstance(v,dict) or v.get('employee_company')!=user['company'] or v.get('request_unit')!=t['unit']:raise PermissionError('Saldo de otra empresa o unidad')
    fields={'allocated':'max_leaves','taken':'leaves_taken','remaining':'remaining_leaves','available':'virtual_remaining_leaves','requested':'leaves_requested'};numbers={k:v.get(f) for k,f in fields.items()}
    if any(type(n) not in (int,float) or not math.isfinite(n) for n in numbers.values()):raise ValueError('Saldo no numérico')
    indexed[t['id']]={**base,'type_id':t['id'],'name':t['name'],'unit':t['unit'],'state':'confirmed',**numbers}
   result=[]
   for t in types:
    if t['id'] in indexed:result.append(indexed[t['id']]);continue
    state='not_required' if t.get('requires_allocation') is False else 'not_available'
    if state!='not_required':
     try:
      required=['id','employee_id','holiday_status_id','state','date_from','date_to'];meta=self.fields('hr.leave.allocation',user['company'])
      if not all(f in meta for f in required):raise ValueError('Esquema sin verificar')
      domain=[['employee_id','=',user['odoo_id']],['holiday_status_id','=',t['id']],['state','=','validate'],['date_from','<=',target],'|',['date_to','=',False],['date_to','>=',target]]
      rows=self.call('hr.leave.allocation','search_read',user['company'],domain=domain,fields=required,limit=1)
      if rows:
       if self.rel(rows[0]['employee_id'])!=user['odoo_id'] or self.rel(rows[0]['holiday_status_id'])!=t['id']:raise PermissionError('Asignación ajena')
       state='calculation_unavailable'
      else:state='no_allocation'
     except Exception:state='not_available'
    result.append({**base,'type_id':t['id'],'name':t['name'],'unit':t['unit'],'state':state,'remaining':None,'available':None})
   return result
  except Exception:return [{**base,'type_id':t['id'],'name':t['name'],'unit':t['unit'],'state':'not_available','remaining':None,'available':None} for t in types]
