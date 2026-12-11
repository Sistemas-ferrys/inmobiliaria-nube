"""Execute the actual Odoo safe_eval scripts on deterministic business fixtures."""
import datetime
import unittest
from pathlib import Path
from types import SimpleNamespace
ROOT = Path(__file__).resolve().parents[1]
NOW = datetime.datetime(2026, 10, 19, 12, 0)
class Clock(datetime.datetime):
    @classmethod
    def utcnow(cls): return NOW
class Row:
    def __init__(self, **values):
        self.__dict__.update(values); self.deleted=False
    def write(self, values): self.__dict__.update(values)
    def unlink(self): self.deleted=True
    def exists(self): return not self.deleted
    def invalidate_recordset(self): pass
class Rows(list):
    def write(self, values):
        for row in self: row.write(values)
class Cursor:
    def savepoint(self): return self
    def __enter__(self): return self
    def __exit__(self,*args): return False
    def execute(self,*args): pass
    def fetchone(self): return (1,)
class LeadModel:
    def __init__(self,rows): self.rows=rows
    def with_context(self,**kw): return self
    def search(self,domain,**kw):
        if ('x_bot_lost_since','=',False) in domain:
            return Rows(r for r in self.rows if not r.active and r.probability==0 and not r.x_bot_lost_since)
        if '|' in domain:
            return Rows(r for r in self.rows if r.x_bot_lost_since and (r.active or r.probability!=0))
        return Rows(r for r in self.rows if not r.active and r.probability==0 and r.x_bot_lost_since and r.x_bot_lost_since<=NOW-datetime.timedelta(days=30))
class PartnerModel:
    _fields={'phone':True,'email':True}
    def __init__(self,rows): self.rows=rows
    def with_context(self,**kw): return self
    def search(self,domain,**kw):return [r for r in self.rows if r.x_bot_cleanup and not r.email and not r.phone]
class Related:
    _transient=False
    _fields={'partner_id':True}
    def __init__(self,count=0,denied=False):self.count,self.denied=count,denied
    def with_context(self,**kw):return self
    def search_count(self,*args,**kw):
        if self.denied:raise PermissionError('denied')
        return self.count
class Env:
    def __init__(self,models):
        self.models={'ir.config_parameter':SimpleNamespace(get_param=lambda k,d:d,set_param=lambda k,v:None),**models};self.uid=1;self.cr=Cursor();self.context={};self.user=SimpleNamespace(company_ids=SimpleNamespace(ids=[24]))
    def __getitem__(self,name):return self.models[name]
    def __contains__(self,name):return name in self.models
class RetentionTests(unittest.TestCase):
    def run_script(self,name,env,records=()):
        exec(compile((ROOT/'odoo'/name).read_text(),'odoo/'+name,'exec'),{'env':env,'records':records,'datetime':SimpleNamespace(datetime=Clock,timedelta=datetime.timedelta)})
    def lead(self,days=31,**kw):
        return Row(**dict({'id':1,'active':False,'probability':0,'x_bot_lost_since':NOW-datetime.timedelta(days=days),'x_bot_asana_state':False,'description':'<p>Preferencias conservadas</p>','partner_id':Row(comment='<p>Manual</p>')},**kw))
    def test_only_old_lost_deleted_notes_retained_new_clock_for_unknown_history(self):
        old=self.lead();recent=self.lead(29);won=self.lead(probability=100);active=self.lead(active=True);unknown=self.lead(x_bot_lost_since=False)
        env=Env({'crm.lead':LeadModel([old,recent,won,active,unknown]),'x_bot_event':Related()})
        self.run_script('limpiar_leads.py',env)
        self.assertTrue(old.deleted);self.assertIn('Manual',old.partner_id.comment);self.assertIn('Preferencias conservadas',old.partner_id.comment)
        for r in [recent,won,active,unknown]:self.assertFalse(r.deleted)
        self.assertEqual(unknown.x_bot_lost_since,NOW);self.assertFalse(active.x_bot_lost_since)
    def test_pending_send_or_missing_contact_prevents_loss_of_records(self):
        lead=self.lead();env=Env({'crm.lead':LeadModel([lead]),'x_bot_event':Related(1)})
        self.run_script('limpiar_leads.py',env);self.assertFalse(lead.deleted)
        lead.partner_id=False;env.models['x_bot_event']=Related(0)
        self.run_script('limpiar_leads.py',env);self.assertFalse(lead.deleted)
    def test_loss_date_is_stable_and_restoring_resets_it(self):
        lead=self.lead();date=lead.x_bot_lost_since;lead.x_bot_result='Fracaso'
        self.run_script('marcar_perdido.py',Env({}),[lead]);self.assertEqual(lead.x_bot_lost_since,date)
        lead.active=True;self.run_script('marcar_perdido.py',Env({}),[lead]);self.assertFalse(lead.x_bot_lost_since);self.assertEqual(lead.x_bot_result,'A la espera de respuesta')
    def test_contact_with_contract_or_unknown_access_kept_but_unlinked_contact_deleted(self):
        for count,denied,deleted in [(1,False,False),(0,True,False),(0,False,True)]:
            p=Row(id=4,x_bot_cleanup=True,phone=False,email=False)
            fields=SimpleNamespace(search=lambda *a,**k:[SimpleNamespace(model='x_contract',name='partner_id')])
            env=Env({'res.partner':PartnerModel([p]),'ir.model.fields':fields,'x_contract':Related(count,denied)})
            self.run_script('limpiar_contactos.py',env);self.assertEqual(p.deleted,deleted)
    def test_contact_with_another_channel_is_never_deleted(self):
        p=Row(id=4,x_bot_cleanup=True,phone='+34600000000',email=False)
        env=Env({'res.partner':PartnerModel([p]),'ir.model.fields':SimpleNamespace(search=lambda *a,**k:[])})
        self.run_script('limpiar_contactos.py',env);self.assertFalse(p.deleted)
if __name__=='__main__':unittest.main()
