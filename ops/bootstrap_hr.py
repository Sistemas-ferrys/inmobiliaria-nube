"""Explicit private technical HR administrator; never an invented Odoo employee.
Does not replace existing administrators or employee passwords.
"""
import os,json
from employee.storage import Storage
from employee.service import Workforce

def main():
 if os.getenv('MIGRATION_AUTHORIZED','false')!='true':raise PermissionError('Mantenimiento no autorizado')
 s=Storage(url=os.environ['PERSONAL_OWNER_URL'])
 with s.db() as c:
  if c.execute("SELECT 1 FROM hr_users WHERE role='hr' AND enabled=1 LIMIT 1").fetchone():print('Administrador existente conservado; no se cambia su contraseña');return
 password=os.environ['HR_BOOTSTRAP_PASSWORD'];w=Workforce(s,os.environ['HR_AUDIT_KEY'])
 identifier=w.provision(24,os.getenv('HR_BOOTSTRAP_USERNAME','armando'),password,'Administración de Personal','hr')
 print(json.dumps({'created_technical_admin_id':identifier,'employee_created':False,'next':'Configurar HR_GLOBAL_ADMIN_ID con este identificador en personal-admin; iniciar MFA'}))
if __name__=='__main__':main()
