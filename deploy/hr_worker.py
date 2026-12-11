"""Odoo HR remains independent. Missing credentials do not erase local records."""
import os,time,json,signal
from employee.storage import Storage
from employee.odoo_adapter import OdooHR
from employee.odoo_cloud import OdooHRCloud
from employee.access_upgrade import import_employees
from employee.odoo_worker import cycle

def main():
 store=Storage();running=True;adapter=None;next_import=0
 def stop(*_):
  nonlocal running;running=False
 signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
 while running:
  try:
   if os.getenv('HR_READ_AUTHORIZED','false')=='true' and os.getenv('SIMULATION_MODE')=='false':
    adapter=adapter or (OdooHRCloud if os.getenv('HR_TYPED_BALANCES')=='true' else OdooHR)()
    a=adapter
    if os.getenv('HR_IMPORT_EMPLOYEES','false')=='true' and time.monotonic()>=next_import:
     import_employees(store,a);next_import=time.monotonic()+900
    cycle(store,a)
  except Exception as e:print(json.dumps({'service':'hr-sync','state':'review','error_type':type(e).__name__}),flush=True)
  for _ in range(60):
   if not running:break
   time.sleep(1)
if __name__=='__main__':main()
