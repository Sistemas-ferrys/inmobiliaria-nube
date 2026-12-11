"""Meaningful enquiry correlation, independent from customer/property titles."""
from unittest.mock import patch
from cloud.intake import crm_register,created_id
import pytest

class Odoo:
    def __init__(self):self.leads=[]
    def call(self,model,method,company,**kw):
        if method=='fields_get':return {k:{'type':'char'} for k in ['id','name','company_id','phone','email','ref','partner_id','description','email_from','user_id']}
        if model=='res.partner':return [{'id':10,'name':'Synthetic','company_id':[company,'Synthetic'],'phone':'+34600111222','email':False}]
        if method=='search_read':
            rows=self.leads
            for field,op,value in kw['domain']:
                if op=='=':rows=[r for r in rows if r.get(field)==value]
                elif op=='ilike':rows=[r for r in rows if value in r.get(field,'')]
            return rows
        if method=='create':
            row={'id':100+len(self.leads),**kw['vals_list'][0]};self.leads.append(row);return [row['id']]
        if method=='write':
            for r in self.leads:
                if r['id'] in kw['ids']:r.update(kw['vals'])
            return True
        raise AssertionError((model,method))

DATA={'phone':'+34600111222','email':'','name':'Synthetic','origin':'WhatsApp','reference':'','text':'Consulta sintética'}

def test_generic_same_customer_titles_do_not_merge_unrelated_enquiries():
    fake=Odoo()
    with patch('cloud.intake.odoo',side_effect=fake.call):
        a=crm_register(None,'enquiry-1',24,DATA);b=crm_register(None,'enquiry-2',24,DATA)
        assert a['lead_id']!=b['lead_id']

def test_same_conversation_continuation_joins_but_another_property_does_not():
    fake=Odoo()
    with patch('cloud.intake.odoo',side_effect=fake.call):
        data={**DATA,'conversation_id':'server-owned-thread','reference':'REF-1'}
        a=crm_register(None,'enquiry-1',24,data);b=crm_register(None,'enquiry-2',24,data)
        assert a['lead_id']==b['lead_id']
        c=crm_register(None,'enquiry-3',24,{**data,'reference':'REF-2'})
        assert c['lead_id']!=a['lead_id']
        assert crm_register(None,'enquiry-1',24,data)['lead_id']==a['lead_id']

def test_unconfirmed_create_is_never_reported_as_a_real_id():
    for value in [False,True,None,[],[1,2],{},'123']:
        with pytest.raises(RuntimeError):created_id(value)
