"""Bounded private read tasks; provider calls never execute in the public panel."""
import json
from .core import now
from .connections import gateway

def run(store):
    with store.db() as c:
        rows=[dict(r) for r in c.execute("SELECT * FROM interface_jobs WHERE state='pending' AND expires>? ORDER BY created LIMIT 10",(now().isoformat(),))]
    for row in rows:
        with store.db() as c:
            if not c.execute("UPDATE interface_jobs SET state='reading' WHERE id=? AND state='pending'",(row['id'],)).rowcount:continue
        try:
            if row['kind']=='v3':
                from .v3.jobs import perform
                result=perform(store,row)
                with store.db() as c:c.execute("UPDATE interface_jobs SET state='done',result=?,error='' WHERE id=?",(json.dumps(result,ensure_ascii=False),row['id']))
                continue
            if row['kind']!='property_search':raise ValueError('Acción no permitida')
            payload=json.loads(row['payload']);answer=gateway('property_search',company_id=row['company'],query=payload['query'])
            records=answer.get('records',[])
            if not isinstance(records,list) or len(records)>30:raise ValueError('Resultado demasiado grande')
            if any(not isinstance(r,dict) or type(r.get('id')) is not int or r['id']<=0 or r.get('company')!=row['company'] or not isinstance(r.get('reference'),str) or not isinstance(r.get('address'),str) for r in records):raise ValueError('Resultado de otra empresa o esquema no confirmado')
            records=[{k:r[k] for k in ('id','company','reference','address')} for r in records]
            with store.db() as c:c.execute("UPDATE interface_jobs SET state='done',result=?,error='' WHERE id=?",(json.dumps({'records':records}),row['id']))
        except Exception as exc:
            detail=('Solicitud V3 pendiente de revisión: '+type(exc).__name__) if row['kind']=='v3' else 'No se pudo consultar Odoo. El técnico debe comprobar la conexión y los permisos de lectura.'
            with store.db() as c:c.execute("UPDATE interface_jobs SET state='blocked',error=? WHERE id=?",(detail,row['id']))
