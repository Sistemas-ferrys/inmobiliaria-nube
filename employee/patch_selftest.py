"""Run only on an isolated SQLite database with synthetic records; no network."""
import io, os, tempfile, zipfile
from datetime import datetime, timezone, timedelta
from pathlib import Path

def main():
    os.environ.update(HR_REQUIRE_POSTGRES='false',HR_SIMULATION='true',HR_COOKIE_SECURE='false',HR_PUBLIC_ACCESS_AUTHORIZED='false',HR_AUDIT_KEY='x'*64,HR_IMPORT_COMPANY_IDS='24,28')
    os.environ.pop('HR_DATABASE_URL',None)
    from .storage import Storage
    from .odoo_service import OdooWorkforce
    from .management import Management
    from .access_upgrade import import_employees,issue_activation,activation_valid,scope,activation_hash
    from .summary_exports import summary,make_pdf,make_xlsx
    from .app import create_app
    from .service import now,uid
    with tempfile.TemporaryDirectory() as d:
        s=Storage(path=Path(d)/'synthetic.sqlite',url='');s.migrate();w=OdooWorkforce(s,'x'*64)
        aid=w.provision(24,'admin-test','Admin-test-long-pass!','Admin sintético','hr')
        with s.db() as c:a=dict(c.execute('SELECT * FROM hr_users WHERE id=?',(aid,)).fetchone())
        class Adapter:
            @staticmethod
            def rel(x):return x[0]
            def call(self,model,method,company,**kw):
                assert model=='hr.employee' and method=='search_read'
                return [{'id':company+100,'name':'Empleado sintético '+str(company),'company_id':[company,'Empresa sintética '+str(company)]}]
        one=import_employees(s,Adapter());two=import_employees(s,Adapter());assert one['created']==2 and one['errors']==0 and two['created']==0 and two['unchanged']==2,(one,two)
        with s.db(write=True) as c:
            u=dict(c.execute('SELECT * FROM hr_users WHERE odoo_id=?',(128,)).fetchone())
            c.execute("UPDATE hr_odoo_profiles SET state='confirmed',checked=? WHERE employee=?",(now().isoformat(),u['id']))
        os.environ['HR_GLOBAL_ADMIN_ID']='';os.environ['HR_ADMIN_COMPANY_IDS']='24,28'
        try:Management(w).subject(a,u['id']);raise AssertionError('cross-company escape')
        except PermissionError:pass
        os.environ['HR_GLOBAL_ADMIN_ID']=aid;assert scope(a)==[24,28]
        act=issue_activation(s,w,a,u)
        with s.db() as c:stored=c.execute('SELECT password_hash FROM hr_users WHERE id=?',(u['id'],)).fetchone()['password_hash']
        assert activation_valid(stored,act['code']) and not activation_valid(stored,'wrong') and not activation_valid(activation_hash('test',1),'test')
        app=create_app(s);app.testing=True
        employee=app.test_client();username=act['username'];password='Employee-test-long-pass!'
        assert employee.post('/session/login',json={'username':username,'password':act['code']}).status_code==401
        assert employee.post('/session/login',json={'username':username,'activation_code':act['code'],'password':password,'password_repeat':password}).status_code==200
        again=app.test_client();assert again.post('/session/login',json={'username':username,'activation_code':act['code'],'password':password,'password_repeat':password}).status_code==401
        admin=app.test_client();assert admin.post('/session/login',json={'username':'admin-test','password':'Admin-test-long-pass!'}).status_code==200
        token=admin.get('/employee/me/summary').get_json()['csrf'];headers={'X-HR-CSRF':token}
        end=now()-timedelta(days=2);start=end-timedelta(hours=3)
        body={'subject_id':u['id'],'start':start.isoformat(),'end':end.isoformat(),'reason':'Prueba sintética','key':uid()}
        assert admin.post('/manager/calendar/direct',json={**body,'subject_id':aid},headers=headers).status_code==403
        employee_token=employee.get('/employee/me/summary').get_json()['csrf']
        assert employee.post('/manager/calendar/direct',json=body,headers={'X-HR-CSRF':employee_token}).status_code==403
        first=admin.post('/manager/calendar/direct',json=body,headers=headers);assert first.status_code==200,first.get_json()
        second=admin.post('/manager/calendar/direct',json=body,headers=headers);assert second.status_code==200 and first.get_json()['id']==second.get_json()['id']
        with s.db() as c:
            intervals=c.execute('SELECT * FROM hr_intervals WHERE employee=?',(u['id'],)).fetchall();assert len(intervals)==1
            row=dict(intervals[0]);assert row['sync_state']=='pending_configuration'
        change={**body,'id':row['id'],'version':row['version'],'end':(end+timedelta(minutes=30)).isoformat(),'key':uid()}
        assert admin.post('/manager/calendar/direct',json=change,headers=headers).status_code==200
        assert admin.post('/manager/calendar/direct',json={**change,'key':uid()},headers=headers).status_code==400
        with s.db() as c:
            assert c.execute('SELECT COUNT(*) AS n FROM hr_interval_history WHERE employee=?',(u['id'],)).fetchone()['n']==2
        begin=(start-timedelta(days=1)).date().isoformat();finish=(end+timedelta(days=1)).date().isoformat()
        r=admin.get('/accounting/hours',query_string={'company':28,'subject_id':u['id'],'start':begin,'end':finish});assert r.status_code==200,r.get_json()
        result=r.get_json()['summary'];assert result['employees'][0]['total_seconds']==12600 and result['employees'][0]['company_name']=='Empresa sintética 28',result
        assert make_pdf(result).startswith(b'%PDF-1.4')
        with zipfile.ZipFile(io.BytesIO(make_xlsx(result))) as z:assert z.testzip() is None and 'xl/styles.xml' in z.namelist()
        assert admin.get('/accounting/hours',query_string={'company':24,'subject_id':u['id'],'start':begin,'end':finish}).status_code==403
    print('PRUEBAS PERSONAL CORRECTAS (base sintética, sin red)')
if __name__=='__main__':main()
