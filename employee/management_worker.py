"""Local HR scheduler; no provider keys, network calls or Odoo Studio action."""
import os,time
from .storage import Storage
from .odoo_service import OdooWorkforce
from .management import Management

def cycle(store):
    w=OdooWorkforce(store,os.environ['HR_AUDIT_KEY']);service=Management(w);result=[]
    with store.db() as c:actors=[dict(r) for r in c.execute("SELECT * FROM hr_users WHERE role='hr' AND enabled=1 ORDER BY id")]
    seen=set()
    for actor in actors:
        if actor['company'] in seen:continue
        seen.add(actor['company'])
        try:result.extend(service.review(actor))
        except Exception:print('Revision semanal pendiente. Revisar configuracion de Personal.',flush=True)
    return result

def main():
    store=Storage()
    while True:
        try:cycle(store)
        except Exception:print('No se completo la revision de horas; no se han eliminado registros.',flush=True)
        time.sleep(600)
if __name__=='__main__':main()
