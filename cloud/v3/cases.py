"""One human task per persistent case. Ambiguous create never blindly repeated."""
import json
from ..asana_followup import Asana
from ..vault import get
from .schema import enabled

def tick(runtime,api=None):
 supplied=api is not None
 api=api or Asana()
 with runtime.s.db() as c:rows=[dict(r) for r in c.execute("SELECT k.* FROM v3_cases k JOIN v3_modules m ON m.company=k.company AND m.module='asana_cases' AND m.enabled=1 WHERE k.state='pending' ORDER BY k.created LIMIT 5")]
 for row in rows:
  if not enabled(runtime.s,row['company'],'asana_cases'):continue
  if not supplied:
   from ..deployment import external_allowed
   external_allowed('tarea Asana para revisión humana')
  project=get('ASANA_PROJECT_ID')
  if not project or not project.isdigit():continue
  data=json.loads(row['data']);marker='V3-CASE:'+row['id'];notes='\n'.join([marker,'Empresa: '+str(row['company']),'Canal: '+data.get('contact_channel',''),'Contacto: '+data.get('name','')+' · '+data.get('destination',''),'Correo: '+data.get('email',''),'Teléfono: '+data.get('phone',''),'Inmueble: '+data.get('reference',''),'Contacto Odoo: '+str(data.get('contact_id') or ''),'Lead Odoo: '+str(data.get('lead_id') or ''),'Motivo: '+row['reason'],'Consulta: '+data.get('query','')])
  with runtime.s.db() as c:
   if not c.execute("UPDATE v3_cases SET state='creating' WHERE id=? AND state='pending'",(row['id'],)).rowcount:continue
  try:
   if row['remote_id']:
    from ..safe_http import json_request
    json_request('https://app.asana.com/api/1.0/tasks/'+row['remote_id'],{'data':{'notes':notes,'completed':False}},{'Authorization':'Bearer '+api.token},method='PUT',hosts={'app.asana.com'});gid=row['remote_id']
   else:
    operation=str(data.get('operation','')).casefold();prefix='V' if operation=='venta' else 'A' if operation=='alquiler' else 'V/A'
    task={'name':prefix+' - '+(data.get('name') or 'Contacto Telegram')+' - Telegram - '+(data.get('phone') or data.get('email') or data.get('destination','')),'notes':notes,'projects':[project]}
    from ..core import now,MADRID
    task['due_on']=now().astimezone(MADRID).date().isoformat()
    assignee=get('ASANA_ASSIGNEE_ID') or get('ASANA_ELENA_ID')
    if assignee and not assignee.isdigit():raise ValueError('El responsable Asana necesita ID numérico; se conserva la incidencia sin asignar a otra persona')
    if assignee:task['assignee']=assignee
    value=api.call('/tasks',task);gid=value['gid']
   with runtime.s.db() as c:c.execute("UPDATE v3_cases SET state='open',remote_id=?,error='' WHERE id=?",(gid,row['id']))
  except Exception as e:
   with runtime.s.db() as c:c.execute("UPDATE v3_cases SET state='review',error=? WHERE id=?",(type(e).__name__,row['id']))
