"""Read-only HR queue diagnostics and cancellation of provably unsent leave requests.
Never retries uncertain operations or cancels an absence already created in Odoo.
"""
import json
from .access_upgrade import scope
from .service import stamp
class Incidents:
 def __init__(self,workforce):self.w=workforce;self.s=workforce.s
 def rows(self,actor):
  if actor['role']!='hr':raise PermissionError('Solo administración laboral autorizada')
  companies=scope(actor)
  with self.s.db() as c:
   rows=c.execute("SELECT id,company,employee,target,state,attempts,remote_id,error FROM hr_outbox WHERE company IN ("+','.join('?' for _ in companies)+") AND state NOT IN ('confirmed','superseded','cancelled') ORDER BY id LIMIT 200",companies).fetchall()
  # The worker's error text is not returned: historical errors can contain details.
  return [{**{k:r[k] for k in ('id','company','employee','target','state','attempts')},'remote_known':bool(r['remote_id']),'action':'reconcile_only' if r['state'] in ('sending','uncertain','conflict') or r['attempts'] else 'pending_configuration','automatic_resend_allowed':False} for r in rows]
 def cancel_unsent_leave(self,actor,identifier,confirmed):
  if actor['role']!='hr':raise PermissionError('Solo administración laboral autorizada')
  if confirmed is not True:raise ValueError('Confirma la cancelación local; no cancela registros en Odoo')
  with self.s.db(write=True) as c:
   row=c.execute('SELECT * FROM hr_outbox WHERE id=?',(identifier,)).fetchone()
   if not row or row['company'] not in scope(actor):raise PermissionError('Incidencia fuera de alcance')
   if row['target']!='leave.request' or row['state'] not in ('pending_configuration','cancelled') or row['attempts']!=0 or row['remote_id']:raise ValueError('No consta que sea una solicitud sin enviar; debe conciliarse con Odoo')
   payload=json.loads(row['payload']);mirror=c.execute('SELECT * FROM hr_leave_mirrors WHERE id=? AND employee=? AND company=?',(payload['id'],row['employee'],row['company'])).fetchone()
   if not mirror or mirror['remote_id'] or mirror['state'] not in ('pending_sync','cancel'):raise ValueError('Solicitud no verificable como pendiente local')
   if row['state']=='cancelled':return {'state':'cancelled','already_applied':True,'external_writes':False}
   c.execute("UPDATE hr_outbox SET state='cancelled',error='' WHERE id=? AND state='pending_configuration' AND attempts=0",(identifier,))
   c.execute("UPDATE hr_leave_mirrors SET state='cancel' WHERE id=?",(mirror['id'],))
   self.w.audit(c,{**actor,'company':row['company']},'unsent_leave_cancelled',identifier,{'employee':row['employee']})
  return {'state':'cancelled','external_writes':False}
