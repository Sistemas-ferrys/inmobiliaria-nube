"""HR-only routes, reusing authentication and CSRF from the existing application."""
import json,io
from datetime import date,timedelta
from flask import request,jsonify,g,send_file
from .management import Management
from .service import stamp
from .hours import period_days
from .access_upgrade import scope, company_names, issue_activation
from .summary_exports import summary, make_xlsx, make_pdf

def register(app,store,workforce,protected,cloud=False):
    from .cloud_management import CloudManagement
    service=(CloudManagement if cloud else Management)(workforce)
    def subject():return request.args.get('subject_id') or g.user['id']
    def period():
        start=request.args.get('start') or date.today().replace(day=1).isoformat();end=request.args.get('end') or date.today().isoformat();period_days(start,end);return start,end
    if cloud:
        from .incidents import Incidents
        @app.get('/manager/sync-incidents')
        @protected
        def sync_incidents():return jsonify(Incidents(workforce).rows(g.user))
        @app.post('/manager/sync-incidents/cancel')
        @protected
        def cancel_unsent():
            d=request.get_json();return jsonify(Incidents(workforce).cancel_unsent_leave(g.user,d['id'],d.get('confirm')))
        @app.get('/employee/calendar/plan')
        @protected
        def plan_preview():return jsonify(service.preview(g.user,subject(),request.args['day']))
        @app.post('/employee/calendar/plan')
        @protected
        def plan_request():
            d=request.get_json();return jsonify(service.request_plan(g.user,d.get('subject_id') or g.user['id'],d['day'],d['fingerprint'],d['key'],d.get('confirmed')))
        @app.post('/manager/corrections/batch')
        @protected
        def batch_decisions():
            d=request.get_json();return jsonify(service.decide_batch(g.user,d['subject_id'],d['ids'],d['decision'],d.get('note','')))
        @app.get('/employee/archive')
        @protected
        def own_archive():
            start,end=period();return jsonify(service.report(g.user,subject(),start,end))
    @app.get('/management.js')
    def script():
        from pathlib import Path
        return send_file(Path(__file__).with_name('management.js'))
    @app.get('/management.css')
    def css():
        from pathlib import Path
        return send_file(Path(__file__).with_name('management.css'))
    @app.get('/employee/calendar/people')
    @protected
    def people():
        labels=company_names(store,scope(g.user))
        return jsonify([{'id':u['id'],'name':u['name'],'company':u['company'],'company_name':labels.get(u['company'],'Empresa pendiente de verificar'),'odoo_id':u['odoo_id'],'manager':u['manager'],'role':u['role'],'activation_pending':u['password_hash'].startswith('activation:')} for u in service.subjects(g.user)])
    @app.post('/manager/activation')
    @protected
    def activation():
        if g.user['role']!='hr':raise PermissionError('Solo RR. HH.')
        d=request.get_json();user=service.subject(g.user,d['subject_id'])
        if user['id']==g.user['id'] or user['role']!='employee' or not user['odoo_id']:raise PermissionError('Solo cuentas de empleado vinculadas')
        if d.get('confirm') is not True:raise ValueError('Confirma la emisión del código')
        return jsonify(issue_activation(store,workforce,g.user,user))
    @app.post('/manager/calendar/direct')
    @protected
    def direct():
        d=request.get_json();return jsonify(service.direct(g.user,d['subject_id'],d['start'],d.get('end'),d['key'],d.get('reason',''),d.get('id'),d.get('version')))
    @app.get('/employee/calendar')
    @protected
    def calendar():
        start,end=period();return jsonify(service.report(g.user,subject(),start,end))
    @app.post('/employee/calendar/corrections')
    @protected
    def calendar_correction():
        d=request.get_json();return jsonify(service.request(g.user,d.get('subject_id') or g.user['id'],d['start'],d.get('end'),d['key'],d.get('reason',''),d.get('id'),d.get('version')))
    @app.get('/manager/corrections')
    @protected
    def corrections():
        if g.user['role'] not in ('hr','manager'):raise PermissionError('Sin permiso de aprobación')
        ids=[u['id'] for u in service.subjects(g.user) if u['id']!=g.user['id']]
        with store.db() as c:return jsonify([dict(r) for r in c.execute("SELECT * FROM hr_correction_requests WHERE state='requested' AND employee IN ("+(','.join('?' for _ in ids) or 'NULL')+') ORDER BY created',ids)])
    @app.post('/manager/corrections/decide')
    @protected
    def decide():
        d=request.get_json();return jsonify(service.decide(g.user,d['id'],d['decision'],d.get('note','')))
    @app.post('/manager/weekly-review')
    @protected
    def review():return jsonify(service.review(g.user))
    @app.post('/manager/incidents/reviewed')
    @protected
    def resolve():
        if g.user['role'] not in ('hr','manager'):raise PermissionError('Sin permiso de gestión')
        d=request.get_json()
        with store.db(write=True) as c:
            row=c.execute('SELECT * FROM hr_weekly_reviews WHERE id=?',(d['id'],)).fetchone()
            if not row:raise ValueError('Incidencia no encontrada')
            user=service.subject(g.user,row['employee'])
            c.execute("UPDATE hr_weekly_reviews SET state='reviewed',updated=? WHERE id=?",(stamp(),row['id']))
            service.history(c,g.user,user,'incident_reviewed',row['id'],{'note':str(d.get('note',''))[:500]})
        return jsonify(ok=True)
    @app.post('/manager/employee')
    @protected
    def employee_update():
        if g.user['role']!='hr':raise PermissionError('Solo gestión de personal puede asignar responsables')
        d=request.get_json();user=service.subject(g.user,d['subject_id']);manager=d.get('manager') or None
        with store.db(write=True) as c:
            if manager:
                parent=c.execute("SELECT id FROM hr_users WHERE id=? AND company=? AND enabled=1 AND role IN ('hr','manager')",(manager,user['company'])).fetchone()
                if not parent or manager==user['id']:raise ValueError('Responsable inválido o de otra empresa')
            c.execute('UPDATE hr_users SET manager=? WHERE id=?',(manager,user['id']))
            service.history(c,g.user,user,'employee_manager_updated',user['id'],{'before':user['manager'],'after':manager})
        return jsonify(ok=True)
    @app.post('/manager/schedule')
    @protected
    def schedule():
        if g.user['role']!='hr':raise PermissionError('Solo gestión de personal administra horarios')
        d=request.get_json();user=service.subject(g.user,d['subject_id']);rules=d.get('rules',[])
        from zoneinfo import ZoneInfo
        ZoneInfo(d['timezone'])
        if not isinstance(rules,list) or not 1<=len(rules)<=100:raise ValueError('Indica los tramos reales de jornada')
        start=date.fromisoformat(d['valid_from']);end=date.fromisoformat(d['valid_to'])
        if end<start:raise ValueError('Vigencia no válida')
        for rule in rules:
            if type(rule.get('weekday')) is not int or not 0<=rule['weekday']<=6 or not 0<=float(rule['start'])<float(rule['end'])<=24:raise ValueError('Tramo inválido')
            rule.update(date_from=start.isoformat(),date_to=end.isoformat())
        data={'verified':True,'source':'approved_local_override','rules':rules,'holidays':d.get('holidays',[]),'valid_from':start.isoformat(),'valid_to':end.isoformat(),'timezone':d['timezone']}
        for holiday in data['holidays']:
            from .service import iso
            if iso(holiday['end'])<=iso(holiday['start']):raise ValueError('Festivo inválido')
        with store.db(write=True) as c:
            old=c.execute('SELECT * FROM hr_schedule_overrides WHERE employee=?',(user['id'],)).fetchone()
            if (old['version'] if old else 0)!=d.get('version',0):raise ValueError('Horario modificado por otra persona')
            c.execute('INSERT INTO hr_schedule_overrides VALUES(?,?,?,?,?) ON CONFLICT(employee) DO UPDATE SET data=excluded.data,version=excluded.version,updated=excluded.updated',(user['id'],user['company'],json.dumps(data),(old['version']+1) if old else 1,stamp()))
            service.history(c,g.user,user,'schedule_updated',user['id'],{'before':json.loads(old['data']) if old else None,'after':data})
        return jsonify(ok=True)
    @app.get('/accounting/hours')
    @protected
    def accounting():
        if g.user['role'] not in ('hr','manager','accountant'):raise PermissionError('Sin acceso a informes de personal')
        start,end=period();users=service.subjects(g.user);selected=request.args.get('subject_id');company=request.args.get('company')
        if company and int(company) not in scope(g.user):raise PermissionError('Empresa no autorizada')
        if company:users=[u for u in users if u['company']==int(company)]
        if selected:
            chosen=service.subject(g.user,selected)
            if company and chosen['company']!=int(company):raise PermissionError('Empleado de otra empresa')
            users=[chosen]
        reports=[service.report(g.user,u['id'],start,end) for u in users];rows=[['Empleado','Empresa','Fecha','Previstas h','Efectivas h','Diferencia h','Descansos h','Incompletos','Ausencias','Correcciones aprobadas','Fuente']]
        for report in reports:
            for day in report['days']:
                hour=lambda v:round(v/3600,4) if v is not None else None
                approved=sum(r['state']=='approved' and r['start_at'][:10]==day['date'] for r in report['corrections'])
                rows.append([report['employee']['name'],report['employee']['company'],day['date'],hour(day['expected_seconds']),hour(day['worked_seconds']),hour(day['difference_seconds']),hour(day['break_seconds']),len(day['incomplete']),', '.join(day['absences']),approved,report['source_state']])
        groups={}
        for report in reports:
            for day in report['days']:
                current=date.fromisoformat(day['date']);week=(current-timedelta(days=current.weekday())).isoformat()
                for kind,key in [('week',week),('month',day['date'][:7])]:
                    ident=(report['employee']['id'],kind,key);bucket=groups.setdefault(ident,{'employee':report['employee']['name'],'kind':kind,'period':key,'expected_seconds':0,'worked_seconds':0,'incomplete_count':0})
                    if day['expected_seconds'] is None:bucket['expected_seconds']=None
                    elif bucket['expected_seconds'] is not None:bucket['expected_seconds']+=day['expected_seconds']
                    bucket['worked_seconds']+=day['worked_seconds'];bucket['incomplete_count']+=len(day['incomplete'])
        for bucket in groups.values():bucket['difference_seconds']=bucket['worked_seconds']-bucket['expected_seconds'] if bucket['expected_seconds'] is not None else None
        fmt=request.args.get('format')
        if fmt:
            if fmt not in ('xlsx','pdf'):raise ValueError('Formato no admitido')
            report=summary(reports,start,end)
            result=make_xlsx(report) if fmt=='xlsx' else make_pdf(report)
            response=send_file(io.BytesIO(result),mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' if fmt=='xlsx' else 'application/pdf',as_attachment=True,download_name='horas-personal.'+fmt)
            with store.db(write=True) as c:workforce.audit(c,g.user,'accounting_export',detail={'start':start,'end':end,'format':fmt,'employees':len(reports)})
            return response
        return jsonify(reports=reports,totals=list(groups.values()),period={'start':start,'end':end},summary=summary(reports,start,end))
