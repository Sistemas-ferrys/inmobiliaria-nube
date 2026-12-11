"""Read-only live probe, invoked manually before starting hr-sync."""
import os
from .odoo_adapter import OdooHR
from .access_upgrade import ids

def main():
    if os.getenv('HR_WRITES_AUTHORIZED','false')!='false':raise SystemExit('La comprobación exige escrituras desactivadas')
    adapter=OdooHR();total=0;bad=0;companies=ids('HR_IMPORT_COMPANY_IDS')
    if not companies:raise SystemExit('Falta lista de empresas autorizadas')
    for co in companies:
        try:
            rows=adapter.call('hr.employee','search_read',co,domain=[['company_id','=',co],['active','=',True]],fields=['id','name','company_id'],limit=1001)
            if len(rows)>1000:raise ValueError('Demasiados empleados')
            if any(adapter.rel(r['company_id'])!=co for r in rows):raise ValueError('Empresa de respuesta incorrecta')
            print('Empresa:', rows[0]['company_id'][1] if rows and isinstance(rows[0]['company_id'],list) else str(co),'| empleados:',len(rows),flush=True)
            for r in rows:
                try:
                    p=adapter.refresh({'company':co,'odoo_id':r['id']});total+=1
                    print('  ',r['name'],'| tipos de ausencia:',len(p['leave_types']),'| horario:', 'verificado' if p['work_schedule'].get('verified') else 'pendiente de comprobar',flush=True)
                except Exception as e:
                    bad+=1;print('  ',r['name'],'| perfil no confirmado:',type(e).__name__,flush=True)
        except Exception as e:
            bad+=1;print('Empresa',co,'| lectura no confirmada:',type(e).__name__,flush=True)
    print('Perfiles comprobados:',total,'| fallos:',bad,flush=True)
    if bad or total==0:raise SystemExit(2)

if __name__=='__main__':main()
