"""Recoverable exports. Never creates saleable Odoo properties from candidates."""
import base64,hashlib,json,os
from datetime import datetime,time as daytime
from zoneinfo import ZoneInfo
from ..core import now
from ..connections import odoo
from ..asana_followup import Asana
from ..vault import get
from .capture import workbook
from .schema import enabled

def export(store,company,api=odoo):
 if not enabled(store,company,'capture_export'):raise PermissionError('Exportación no autorizada')
 if api is odoo:
  from .safety import odoo_write_allowed
  odoo_write_allowed()
 meta=api('documents.document','fields_get',company,attributes=['type','required'])
 if not all(k in meta for k in ('name','company_id','attachment_id')):raise ValueError('Verificar esquema de Odoo Documentos y aislamiento por empresa')
 with store.db() as c:versions=[(r['id'],r['data']) for r in c.execute('SELECT id,data FROM v3_capture_reports WHERE company=?',(company,))]
 name='Captacion-'+str(company)+'.xlsx';blob=workbook(store,company);checksum=hashlib.sha1(blob,usedforsecurity=False).hexdigest()
 docs=api('documents.document','search_read',company,domain=[['company_id','=',company],['name','=',name]],fields=['id','attachment_id'],limit=2)
 if len(docs)>1:raise ValueError('Documento acumulativo duplicado: revisar antes de actualizar')
 data={'name':name,'datas':base64.b64encode(blob).decode(),'mimetype':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','res_model':'res.company','res_id':company,'public':False}
 if docs:
  attachment=docs[0].get('attachment_id');aid=attachment[0] if isinstance(attachment,list) and attachment else None
  if not aid:raise ValueError('El documento no tiene adjunto verificable')
  api('ir.attachment','write',company,ids=[aid],vals=data);did=docs[0]['id']
 else:
  attachments=api('ir.attachment','search_read',company,domain=[['res_model','=','res.company'],['res_id','=',company],['name','=',name]],fields=['id'],limit=2)
  if len(attachments)>1:raise ValueError('Adjuntos acumulativos duplicados')
  if attachments:aid=attachments[0]['id'];api('ir.attachment','write',company,ids=[aid],vals=data)
  else:
   aid=claim_create(store,'v3:capture:attachment:'+str(company),lambda:api('ir.attachment','create',company,vals_list=[data]))
  did=claim_create(store,'v3:capture:document:'+str(company),lambda:api('documents.document','create',company,vals_list=[{'name':name,'company_id':company,'attachment_id':aid}]))
 with store.db() as c:
  for identifier,version in versions:c.execute("UPDATE v3_capture_reports SET document_state='done',document_id=?,error='' WHERE id=? AND company=? AND data=?",(did,identifier,company,version))
 return {'document_id':did,'sha1':checksum}

def claim_create(store,key,operation):
 # A lost acknowledgement must never trigger a second POST. Lookup reconciles
 # an actually created remote record on the next explicit export attempt.
 with store.db() as c:
  c.execute('BEGIN IMMEDIATE')
  old=c.execute('SELECT state,remote_id FROM task_links WHERE key=?',(key,)).fetchone()
  if old:
   if old['remote_id']:return int(old['remote_id'])
   raise ValueError('Creación Odoo incierta; buscar/reconciliar el documento antes de repetir')
  c.execute("INSERT INTO task_links VALUES(?,'creating',NULL)",(key,))
 result=operation();identifier=result[0] if isinstance(result,list) and len(result)==1 else result
 if type(identifier) is not int or identifier<=0:raise ValueError('Odoo no confirmó el registro creado')
 with store.db() as c:c.execute("UPDATE task_links SET state='done',remote_id=? WHERE key=?",(str(identifier),key))
 return identifier

def asana_report(store,company,day,api=None):
 from ..safe_http import json_request
 if not enabled(store,company,'capture_asana'):raise PermissionError('Informe Asana no autorizado')
 if api is None:
  from ..deployment import external_allowed
  external_allowed('actualización del informe Asana de captación')
 gid=get('ASANA_CAPTACION_TASK_ID') or get('ASANA_TASK_GID')
 if not gid or not gid.isdigit():raise ValueError('Conservar/configurar el ID de la tarea de captación existente')
 api=api or Asana();task=api.call('/tasks/'+gid+'?opt_fields=name')
 if ' '.join(task.get('name','').split()).casefold()!='dv - informes automáticos de captación inmobiliaria'.casefold():raise ValueError('La tarea configurada no es el informe de captación')
 with store.db() as c:
  reports=[dict(r) for r in c.execute('SELECT company,data FROM v3_capture_reports WHERE day=?',(day,))]
  lines=[];totals={k:0 for k in ('new','price_changes','duplicates','missing','unverifiable')}
  for r in reports:
   if not enabled(store,r['company'],'capture_asana'):continue
   for run in json.loads(r['data']).get('runs',[]):
    for key in totals:totals[key]+=run.get(key,0)
    for key in run.get('new_ids',[]):
     row=c.execute('SELECT data FROM v3_capture_candidates WHERE id=? AND company=?',(key,r['company'])).fetchone()
     if row:
      data=json.loads(row[0]);lines.append('Propiedad en '+str(data.get('municipality') or 'municipio pendiente')+' por '+str(data.get('price') if data.get('price') is not None else 'precio pendiente')+' € -> '+data['url'])
 description='\n'.join(dict.fromkeys(lines)) or 'No se han detectado nuevos inmuebles.'
 description+='\n\nResumen de búsquedas: '+json.dumps(totals,ensure_ascii=False)
 deadline=datetime.combine(datetime.fromisoformat(day).date(),daytime(12),ZoneInfo('Europe/Madrid')).astimezone(ZoneInfo('UTC')).isoformat()
 payload={'data':{'notes':description,'due_at':deadline}}
 if hasattr(api,'put'):api.put('/tasks/'+gid,payload['data'])
 else:json_request('https://app.asana.com/api/1.0/tasks/'+gid,payload,{'Authorization':'Bearer '+api.token},method='PUT',hosts={'app.asana.com'})
 with store.db() as c:c.execute("UPDATE v3_capture_reports SET asana_state='done',error='' WHERE company=? AND day=?",(company,day))
 return {'state':'updated','due_at':deadline}

def tick(store):
 import time
 # Apply module, attempt and cooldown filters BEFORE the limit, so a paused
 # company or broken source cannot starve exports for other companies.
 clauses=[]
 for field,module in [('document_state','capture_export'),('asana_state','capture_asana')]:
  clauses.append("SELECT r.*,'"+field+"' AS work_field FROM v3_capture_reports r JOIN v3_modules m ON m.company=r.company AND m.module='"+module+"' AND m.enabled=1 LEFT JOIN attempts a ON a.key='v3:export:"+field+":'||r.id WHERE r."+field+"='pending' AND (a.key IS NULL OR (a.count<5 AND a.next_at<?))")
 with store.db() as c:rows=[dict(r) for r in c.execute(' UNION ALL '.join(clauses)+' ORDER BY day,company LIMIT 10',(time.time(),time.time()))]
 for row in rows:
  field=row['work_field'];key='v3:export:'+field+':'+row['id']
  try:
   export(store,row['company']) if field=='document_state' else asana_report(store,row['company'],row['day'])
  except Exception as exc:
   with store.db() as c:
    previous=c.execute('SELECT count FROM attempts WHERE key=?',(key,)).fetchone();count=(previous[0] if previous else 0)+1
    # No external action was attempted when global authorization denied it.
    if isinstance(exc,PermissionError):count=0
    permanent=isinstance(exc,ValueError) or count>=5
    c.execute('INSERT OR REPLACE INTO attempts VALUES(?,?,?)',(key,count,time.time()+(1800 if count==0 else min(1800,30*2**count))))
    c.execute('UPDATE v3_capture_reports SET '+field+"=?,error=? WHERE id=?",('review' if permanent else 'pending',type(exc).__name__,row['id']))
