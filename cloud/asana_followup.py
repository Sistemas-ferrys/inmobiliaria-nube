"""A task per campaign and one subtask per contact. No blind retry of POST."""
import json,os,hashlib
from datetime import datetime,timedelta
from urllib.error import HTTPError
from .safe_http import json_request
from .core import MADRID,now
from .vault import get as credential

class Asana:
 def __init__(self,token=None):self.token=token or credential('ASANA_TOKEN')
 def call(self,path,data=None):
  if not self.token:raise ValueError('Falta ASANA_TOKEN')
  if not path.startswith('/') or path.startswith('//'):raise ValueError('Ruta Asana no permitida')
  return json_request('https://app.asana.com/api/1.0'+path,{'data':data} if data is not None else None,headers={'Authorization':'Bearer '+self.token},hosts={'app.asana.com'})['data']

def enqueue(materials,campaign,job,person,status,provider_id,confirmed_at):
 if status not in ('sent','delivered','read','smtp_accepted'):raise ValueError('Falta confirmación del proveedor')
 timestamp=datetime.fromisoformat(confirmed_at)
 if timestamp.tzinfo is None:raise ValueError('Fecha con zona requerida')
 contact=str(person.get('contact_id') or person.get('email') or person.get('phone') or '').strip().lower()
 if not contact:raise ValueError('Se necesita identidad de contacto')
 key=hashlib.sha256(f'{campaign}|{contact}'.encode()).hexdigest()
 payload={**person,'campaign':campaign,'due_on':(timestamp.astimezone(MADRID).date()+timedelta(days=1)).isoformat(),'provider_id':provider_id,'confirmed_at':confirmed_at,'status':status}
 with materials.store.db() as c:
  # Receipts come from a connected transport, not from untrusted public input.
  c.execute('INSERT OR IGNORE INTO receipts VALUES(?,?,?,?,?,?,?,?)',(job,provider_id,status,confirmed_at,person.get('name',''),person.get('email',''),person.get('phone',''),contact))
  c.execute('INSERT OR IGNORE INTO followups(key,campaign,contact_key,payload) VALUES(?,?,?,?)',(key,campaign,contact,json.dumps(payload,ensure_ascii=False)))
 return key

def sync_one(materials,key,api=None):
 store=materials.store;api=api or Asana()
 assignee=credential('ASANA_ELENA_ID');project=credential('ASANA_FOLLOWUP_PROJECT_ID')
 if not assignee.isdigit() or not project.isdigit():raise ValueError('Configura ID de Elena y proyecto de seguimiento; no se adivinan por nombre')
 # Resolve Elena in read-only request before creating anything.
 user=api.call('/users/'+assignee)
 if str(user.get('email','')).lower()!='comercial@ferrys.info':raise ValueError('El ID configurado no corresponde a Elena')
 with store.db() as c:
  c.execute('BEGIN IMMEDIATE');row=c.execute('SELECT * FROM followups WHERE key=?',(key,)).fetchone()
  if not row or row['state']!='pending':return {'state':row['state'] if row else 'missing'}
  d=json.loads(row['payload']);campaign=c.execute('SELECT name FROM campaigns WHERE id=?',(row['campaign'],)).fetchone()
  if not campaign:raise ValueError('Campaña no encontrada')
  parentkey='parent:'+row['campaign'];parent=c.execute('SELECT * FROM followups WHERE key=?',(parentkey,)).fetchone()
  if parent and parent['state']!='done':raise ValueError('Tarea principal incierta; revisar en Asana antes de continuar')
  if not parent:c.execute("INSERT INTO followups(key,campaign,contact_key,payload,state) VALUES(?,?,?,'{}','creating')",(parentkey,row['campaign'],''))
 if not parent:
  try:
   task=api.call('/tasks',{'name':'Llamadas · '+campaign['name'],'projects':[project],'assignee':assignee,'due_on':d['due_on'],'notes':'Seguimiento de contactos con aceptación registrada por el proveedor. No implica lectura ni entrega final. Campaña: '+row['campaign']})
  except Exception:
   with store.db() as c:c.execute("UPDATE followups SET state='uncertain' WHERE key=?",(parentkey,))
   raise RuntimeError('Creación de tarea principal no confirmada. Revisar antes de reintentar.') from None
  parentid=task['gid']
  with store.db() as c:c.execute("UPDATE followups SET state='done',remote_id=? WHERE key=?",(parentid,parentkey))
 else:parentid=parent['remote_id']
 with store.db() as c:
  if not c.execute("UPDATE followups SET state='creating' WHERE key=? AND state='pending'",(key,)).rowcount:return {'state':'busy'}
 try:
  notes='\n'.join([f"Campaña: {campaign['name']}",f"Contacto: {d.get('name','')}",f"Teléfono: {d.get('phone','')}",f"Correo: {d.get('email','')}",f"Inmueble: {d.get('property','')}",f"Canal: {d.get('channel','')}",f"Estado técnico: {d['status']}",f"Referencia proveedor: {d['provider_id']}",'Acción: llamar y registrar resultado.'])
  sub=api.call('/tasks/'+parentid+'/subtasks',{'name':d.get('name') or d.get('phone') or d.get('email'),'assignee':assignee,'due_on':d['due_on'],'notes':notes})
 except Exception:
  with store.db() as c:c.execute("UPDATE followups SET state='uncertain' WHERE key=?",(key,))
  raise RuntimeError('Subtarea no confirmada. No se repetirá automáticamente.') from None
 with store.db() as c:c.execute("UPDATE followups SET state='done',remote_id=? WHERE key=?",(sub['gid'],key))
 return {'state':'done','remote_id':sub['gid']}
