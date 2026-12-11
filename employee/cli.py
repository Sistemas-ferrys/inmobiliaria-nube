"""Technician CLI; no secret on command line, no external writes."""
import argparse
import getpass
import os
from .storage import Storage
from .service import Workforce

def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['migrate','add-user','check','revoke','link-employee']);p.add_argument('--company',type=int);p.add_argument('--username');p.add_argument('--name');p.add_argument('--role',choices=['employee','manager','hr','technician','accountant'],default='employee');p.add_argument('--manager');p.add_argument('--odoo-id',type=int)
    a=p.parse_args();s=Storage()
    if a.action=='migrate': s.migrate();print('Esquema Jornada preparado; no se ha escrito en Odoo.');return
    w=Workforce(s,os.environ.get('HR_AUDIT_KEY',''))
    if a.action=='add-user':
        if not all((a.company,a.username,a.name)):p.error('Indica empresa, usuario y nombre')
        if a.odoo_id:
            with s.db() as c:
                if c.execute('SELECT 1 FROM hr_users WHERE company=? AND odoo_id=? AND enabled=1',(a.company,a.odoo_id)).fetchone():p.error('El empleado de Odoo ya tiene una cuenta activa en esta empresa')
        password=getpass.getpass('Contraseña nueva (mínimo 16 caracteres): ')
        if password!=getpass.getpass('Repite contraseña: '):p.error('Las contraseñas no coinciden')
        identifier=w.provision(a.company,a.username,password,a.name,a.role,a.manager,a.odoo_id)
        print('Cuenta creada. ID interno para asignar responsable: '+identifier)
    elif a.action=='link-employee':
        if not a.username or not a.odoo_id or a.odoo_id<=0:p.error('Indica usuario e ID del empleado existente de Odoo')
        with s.db(write=True) as c:
            user=c.execute('SELECT * FROM hr_users WHERE username=? AND enabled=1',(a.username,)).fetchone()
            if not user or user['role']=='technician':p.error('La cuenta no es un empleado activo')
            if user['odoo_id'] and user['odoo_id']!=a.odoo_id:p.error('La cuenta ya esta vinculada; no reasignar historiales a otra persona')
            if c.execute('SELECT 1 FROM hr_users WHERE company=? AND odoo_id=? AND enabled=1 AND id!=?',(user['company'],a.odoo_id,user['id'])).fetchone():p.error('Otra cuenta utiliza este empleado de Odoo')
            c.execute('UPDATE hr_users SET odoo_id=? WHERE id=?',(a.odoo_id,user['id']))
            w.audit(c,user,'employee_link_requested',user['id'],{'odoo_id':a.odoo_id})
        print('Vinculacion local guardada. El conector verificara empresa e identidad en Odoo antes de sincronizar. No se ha escrito en Odoo.')
    elif a.action=='revoke':
        if not a.username:p.error('Indica usuario')
        import secrets
        with s.db(write=True) as c:c.execute('UPDATE hr_users SET enabled=0,epoch=? WHERE username=?',(secrets.token_hex(32),a.username))
        print('Acceso desactivado y sesiones revocadas.')
    else:
        with s.db() as c:
            versions=[r['version'] for r in c.execute('SELECT version FROM hr_version ORDER BY version')]
            count=c.execute("SELECT COUNT(*) AS n FROM hr_outbox WHERE state NOT IN ('confirmed','superseded')").fetchone()['n']
        print('Esquemas '+', '.join(versions)+'; sincronizaciones pendientes: '+str(count)+'. El estado real de Odoo se consulta por empleado; esta comprobacion no lo conecta.')

if __name__=='__main__':main()
