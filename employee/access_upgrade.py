"""Local account activation and scoped, read-only Odoo employee discovery."""
import json, os, re, secrets, time, unicodedata
from werkzeug.security import generate_password_hash, check_password_hash
from .service import uid, stamp


def ids(name):
    return sorted({int(x) for x in os.getenv(name,'').split(',') if x.strip().isdigit() and int(x)>0})


def scope(actor):
    company=int(actor['company'])
    if actor['role']=='hr' and actor['id']==os.getenv('HR_GLOBAL_ADMIN_ID',''):
        return sorted(set([company]+ids('HR_ADMIN_COMPANY_IDS')))
    return [company]


def company_names(store,companies):
    if not companies:return {}
    with store.db() as c:
        rows=c.execute('SELECT company,data,state FROM hr_odoo_profiles WHERE company IN ('+','.join('?' for _ in companies)+') ORDER BY checked',(tuple(companies))).fetchall()
    result={}
    for r in rows:
        try:
            name=json.loads(r['data']).get('company_name')
            if isinstance(name,str) and name.strip():result[r['company']]=name.strip()[:160]
        except (ValueError,TypeError):pass
    return result


def activation_hash(code, expiry):
    return 'activation:'+str(int(expiry))+':'+generate_password_hash(code)


def activation_valid(value,code):
    if not isinstance(code,str) or not 1<=len(code)<=128:return False
    try:
        tag,expiry,encoded=value.split(':',2)
        return tag=='activation' and int(expiry)>time.time() and check_password_hash(encoded,code)
    except (ValueError,TypeError):return False


def issue_activation(store,workforce,actor,user):
    if actor['role']!='hr' or user['role']!='employee' or user['company'] not in scope(actor) or actor['id']==user['id'] or not user['odoo_id']:
        raise PermissionError('Empleado fuera de alcance')
    code=secrets.token_urlsafe(24)
    with store.db(write=True) as c:
        fresh=store.lock(c,user['id'])
        if not fresh or not fresh['enabled'] or fresh['role']!='employee' or fresh['company'] not in scope(actor) or not fresh['odoo_id']:raise PermissionError('Cuenta no disponible')
        profile=c.execute('SELECT state,checked FROM hr_odoo_profiles WHERE employee=? AND company=?',(fresh['id'],fresh['company'])).fetchone()
        from .service import iso,now
        from datetime import timedelta
        if not profile or profile['state']!='confirmed' or not profile['checked'] or now()-iso(profile['checked'])>timedelta(hours=24):raise ValueError('Comprueba primero la vinculación del empleado con Odoo')
        c.execute('UPDATE hr_users SET password_hash=?,epoch=? WHERE id=?',(activation_hash(code,time.time()+86400),uid(),fresh['id']))
        c.execute('DELETE FROM hr_sessions WHERE user_id=?',(fresh['id'],))
        workforce.audit(c,{**actor,'company':fresh['company']},'account_activation_issued',fresh['id'])
    return {'username':fresh['username'],'code':code,'expires_hours':24}


def import_employees(store,adapter):
    """Use explicit company allowlist. No Odoo writes, no automatic role changes or linking by name."""
    companies=ids('HR_IMPORT_COMPANY_IDS')
    if not companies:raise ValueError('Sin empresas autorizadas para importar')
    result={'created':0,'updated':0,'unchanged':0,'errors':0,'duplicates':0}
    for company in companies:
        try:
            rows=adapter.call('hr.employee','search_read',company,domain=[['company_id','=',company],['active','=',True]],fields=['id','name','company_id'],limit=1001,order='id asc')
            if len(rows)>1000 or len({r['id'] for r in rows})!=len(rows):raise ValueError('Listado incompleto o duplicado')
            if any(type(r['id']) is not int or r['id']<=0 or adapter.rel(r['company_id'])!=company or not isinstance(r['name'],str) or not r['name'].strip() for r in rows):raise ValueError('Identidad no verificada')
            with store.db(write=True) as c:
                for r in rows:
                    name=r['name'].strip()[:80]; co=r['company_id']; label=co[1] if isinstance(co,(list,tuple)) and len(co)>1 else ''
                    matches=c.execute('SELECT * FROM hr_users WHERE company=? AND odoo_id=?',(company,r['id'])).fetchall()
                    if len(matches)>1:result['duplicates']+=1;continue
                    if matches:
                        old=matches[0];identifier=old['id']
                        if old['name']!=name:c.execute('UPDATE hr_users SET name=? WHERE id=?',(name,identifier));result['updated']+=1
                        else:result['unchanged']+=1
                    else:
                        # Unique username without requiring a corporate email. The random expired code is never shown.
                        stem=unicodedata.normalize('NFKD',name).encode('ascii','ignore').decode().lower()
                        stem=re.sub(r'[^a-z0-9]+','.',stem).strip('.')[:55] or 'empleado'
                        username=stem
                        if c.execute('SELECT 1 FROM hr_users WHERE username=?',(username,)).fetchone():username=stem+'.'+str(r['id'])
                        if c.execute('SELECT 1 FROM hr_users WHERE username=?',(username,)).fetchone():username=stem+'.'+str(r['id'])+'.'+str(company)
                        if c.execute('SELECT 1 FROM hr_users WHERE username=?',(username,)).fetchone():result['duplicates']+=1;continue
                        identifier=uid()
                        c.execute('INSERT INTO hr_users VALUES(?,?,?,?,?,?,?,?,?,?,?)',(identifier,company,username,activation_hash(secrets.token_urlsafe(32),0),name,'employee',None,1,r['id'],uid(),0))
                        result['created']+=1
                    if label:
                        old=c.execute('SELECT data FROM hr_odoo_profiles WHERE employee=?',(identifier,)).fetchone()
                        if not old:
                            c.execute('INSERT INTO hr_odoo_profiles VALUES(?,?,?,?,?,?)',(identifier,company,r['id'],json.dumps({'company_name':label,'name':name}), '1970-01-01T00:00:00+00:00','pending_configuration'))
                        else:
                            p=json.loads(old['data']);p['company_name']=label
                            c.execute('UPDATE hr_odoo_profiles SET data=? WHERE employee=?',(json.dumps(p),identifier))
        except Exception:
            result['errors']+=1
    return result
