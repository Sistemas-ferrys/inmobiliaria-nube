from unittest.mock import patch
import pytest
from employee.odoo_cloud import OdooHRCloud
from employee.odoo_adapter import OdooHR
USER={'id':'synthetic','odoo_id':32,'company':24}
TYPES=[{'id':7,'name':'Vacaciones','unit':'day','requires_allocation':True},{'id':8,'name':'Médico','unit':'hour','requires_allocation':False}]
def fake(raw,allocations=()):
 seen=[]
 def request(model,method,company,**kw):
  seen.append((model,method,company,kw));assert company==24
  if method=='get_allocation_data_request':
   assert kw['context']=={'employee_id':32,'allowed_company_ids':[24],'lang':'es_ES'};return raw
  if method=='fields_get':return {k:{} for k in ('id','employee_id','holiday_status_id','state','date_from','date_to')}
  if method=='search_read':assert ['employee_id','=',32] in kw['domain'];return list(allocations)
  raise AssertionError('No mutation expected')
 a=OdooHRCloud(request);a.employee=lambda u:{'id':32,'company_id':[24,'Sintética']};return a,seen
def row(**extra):return ['Vacaciones',{'employee_company':24,'request_unit':'day','max_leaves':22,'leaves_taken':2,'remaining_leaves':20,'virtual_remaining_leaves':18,'leaves_requested':2,**extra},True,7]
def test_authoritative_units_without_part_time_division():
 a,seen=fake([row()]);v=a.balances(USER,TYPES,'Europe/Madrid');assert v[0]['remaining']==20 and v[0]['available']==18 and v[0]['unit']=='day';assert v[1]['state']=='not_required';assert all(m not in ('create','write') for _,m,_,_ in seen)
@pytest.mark.parametrize('bad',[{'employee_company':26},{'request_unit':'hour'},{'remaining_leaves':float('nan')},{'remaining_leaves':True}])
def test_bad_balance_not_exposed(bad):
 a,_=fake([row(**bad)]);assert all(v['state']=='not_available' and v['remaining'] is None for v in a.balances(USER,TYPES,'Europe/Madrid'))
def test_no_allocation_not_numeric_zero():
 a,_=fake([]);assert a.balances(USER,TYPES,'Europe/Madrid')[0]['state']=='no_allocation'
 a,_=fake([], [{'id':1,'employee_id':[32,'Test'],'holiday_status_id':[7,'Vacaciones']}]);assert a.balances(USER,TYPES,'Europe/Madrid')[0]['state']=='calculation_unavailable'
 a,_=fake([row(remaining_leaves=0,virtual_remaining_leaves=0)]);assert a.balances(USER,TYPES,'Europe/Madrid')[0]['remaining']==0

def test_read_only_extension_and_company_context_not_overridden():
 legacy=OdooHR(lambda *a,**kw:[])
 with pytest.raises(PermissionError):legacy.call('hr.leave.type','get_allocation_data_request',24,context={'employee_id':32})
 a,_=fake([])
 with pytest.raises(PermissionError):a.call('hr.leave.type','get_allocation_data_request',24,context={'employee_id':32,'allowed_company_ids':[26]})
 with pytest.raises(PermissionError):a.call('hr.leave.allocation','create',24,vals_list=[])
