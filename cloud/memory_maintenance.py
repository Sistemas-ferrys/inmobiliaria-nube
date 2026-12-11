"""Explicit administrative maintenance. Default: report only; never touches Odoo."""
import argparse,json
from datetime import timedelta
from pathlib import Path
from .core import Store,now
from .runtime import Runtime

def run(store,company,days=90,apply=False,confirmation=''):
    if type(company) is not int or company<=0 or type(days) is not int or not 7<=days<=3650:raise ValueError('Empresa/plazo no válido')
    if apply and confirmation!='PURGAR_MEMORIA_'+str(company):raise PermissionError('Confirmación de empresa obligatoria')
    cutoff=(now()-timedelta(days=days)).isoformat()
    with store.db() as c:
        rows=c.execute("SELECT e.id FROM events e JOIN threads t ON e.thread=t.id WHERE t.company=? AND e.created<? AND e.state IN ('done','prepared','review') AND NOT EXISTS (SELECT 1 FROM outbound o WHERE o.source=e.id AND o.state IN ('ready','sending','uncertain'))",(company,cutoff)).fetchall()
        result={'company':company,'days':days,'events_to_redact':len(rows),'applied':bool(apply),'scope':'recent conversational content, compact memory; Odoo/business ledgers not deleted'}
        if apply:
            for row in rows:
                c.execute("UPDATE events SET payload='{}' WHERE id=?",(row['id'],))
                c.execute('DELETE FROM ai_cache WHERE key=?',(row['id'],))
            c.execute("DELETE FROM memory_pending WHERE company=? AND created<? AND state='confirmed'",(company,cutoff))
            c.execute('DELETE FROM conversation_summaries WHERE company=? AND updated<?',(company,cutoff))
            store.audit(c,'memory_retention',result)
    return result

def main():
    import os
    if os.getenv('DEPLOYMENT_ROLE') not in ('trusted-worker','migration'):raise PermissionError('Solo mantenimiento privado')
    p=argparse.ArgumentParser();p.add_argument('--company',type=int,required=True);p.add_argument('--days',type=int,default=90);p.add_argument('--apply',action='store_true');p.add_argument('--confirm',default='');a=p.parse_args()
    s=Store(Path(os.getenv('DATA_DIR','/private'))/'cloud.sqlite');Runtime(s)
    print(json.dumps(run(s,a.company,a.days,a.apply,a.confirm)))
if __name__=='__main__':main()
