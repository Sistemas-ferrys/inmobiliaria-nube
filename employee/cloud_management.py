"""Odoo-only schedules, employee attestations, independent batch decisions."""
import calendar,hashlib,json
from datetime import date,timedelta
from .management import Management
from .access_upgrade import scope
from .service import now,iso,request_key
from .hours import calculate,subtract

def cutoff(today):
 y,m=divmod(today.year*12+today.month-1-6,12);m+=1
 return date(y,m,min(today.day,calendar.monthrange(y,m)[1]))
class CloudManagement(Management):
 def subjects(self,actor):
  if actor['role']=='technician':raise PermissionError('Cuenta técnica sin acceso laboral')
  with self.s.db() as c:
   companies=scope(actor)
   rows=[dict(r) for r in c.execute('SELECT * FROM hr_users WHERE company IN ('+','.join('?' for _ in companies)+') AND enabled=1 AND odoo_id>0 AND role NOT IN (?,?) ORDER BY name',(*companies,'technician','accountant'))]
  return rows if actor['role'] in ('hr','accountant') else [r for r in rows if r['id']==actor['id']]
 def report(self,actor,identifier,start,end):
  result=super().report(actor,identifier,start,end);user=self.subject(actor,identifier)
  with self.s.db() as c:profile,checked,state=self.w.profile(c,user)
  if state!='confirmed' or not checked or now()-iso(checked)>timedelta(hours=24) or profile.get('work_schedule',{}).get('source')!='Odoo':profile={**profile,'work_schedule':{'verified':False,'error':'Horario Odoo sin confirmar'}}
  with self.s.db() as c:rows=self.w.intervals(c,user)
  result.update(calculate(profile,rows,start,end));result['schedule_version']=None
  result['can_edit']=actor['role']!='accountant' and (actor['id']==identifier or actor['role']=='hr');result['can_manage']=actor['role']=='hr';result['can_correct_direct']=actor['role']=='hr' and actor['id']!=identifier
  return result
 def decide(self,actor,*args,**kwargs):
  if actor['role']!='hr':raise PermissionError('Solo administración laboral autorizada')
  return super().decide(actor,*args,**kwargs)
 def preview(self,actor,identifier,day):
  user=self.subject(actor,identifier);report=self.report(actor,identifier,day,day);row=report['days'][0]
  if row['expected_seconds'] is None:raise ValueError('No hay horario Odoo verificable para ese día')
  with self.s.db() as c:profile,checked,_=self.w.profile(c,user)
  cuts=[(iso(x['start']),iso(x['end'])) for x in profile['work_schedule'].get('holidays',[])+profile['work_schedule'].get('excluded_intervals',[])]
  cuts += [(iso(x['exact_start']),iso(x['exact_end'])) for x in profile.get('leave_requests',[]) if x.get('state')=='validate' and x.get('exact_start') and x.get('exact_end')]
  spans=subtract([(iso(x['start']),iso(x['end'])) for x in row['planned']],cuts)
  if not spans:raise ValueError('Día sin jornada prevista')
  if any(b>now() for a,b in spans):raise ValueError('No se puede confirmar trabajo futuro')
  old=row['intervals']
  if old and len(old)!=len(spans):raise ValueError('Los tramos requieren revisión individual')
  proposals=[]
  from zoneinfo import ZoneInfo
  for index,(a,b) in enumerate(spans):
   prior=old[index] if old else None
   if prior and (iso(prior['start_at']).astimezone(ZoneInfo(report['timezone'])).date().isoformat()!=day or not prior['end_at'] or iso(prior['end_at']).astimezone(ZoneInfo(report['timezone'])).date().isoformat()!=day):raise ValueError('Fichaje incompleto o entre días: revisar individualmente')
   proposals.append({'start':a.isoformat(),'end':b.isoformat(),'id':prior['id'] if prior else None,'version':prior['version'] if prior else None})
  payload={'day':day,'employee':identifier,'timezone':report['timezone'],'profile_checked':checked,'proposals':proposals}
  payload['fingerprint']=hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()
  return payload
 def request_plan(self,actor,identifier,day,fingerprint,key,confirmed):
  if actor['role']=='accountant' or actor['id']!=identifier:raise PermissionError('La declaración debe hacerla el propio empleado')
  if confirmed is not True:raise ValueError('Confirma que los tramos reflejan el trabajo realmente realizado')
  request_key(key);plan=self.preview(actor,identifier,day)
  if fingerprint!=plan['fingerprint']:raise ValueError('El horario o los fichajes han cambiado; revisa otra vista previa')
  results=[]
  for index,p in enumerate(plan['proposals']):
   try:
    value=self.request(actor,identifier,p['start'],p['end'],hashlib.sha256((key+':'+str(index)).encode()).hexdigest(),'Confirmo que estos tramos reflejan el trabajo realmente realizado.',p['id'],p['version']);results.append({'index':index,'ok':True,**value})
   except (ValueError,PermissionError) as e:results.append({'index':index,'ok':False,'error':str(e)})
  return {'results':results,'all_confirmed':all(r['ok'] for r in results),'external_writes':False}
 def decide_batch(self,actor,identifier,ids,decision,note=''):
  if actor['role']!='hr':raise PermissionError('Solo administración laboral autorizada')
  self.subject(actor,identifier)
  if not isinstance(ids,list) or not 1<=len(ids)<=100 or len(set(ids))!=len(ids) or decision not in ('approved','rejected'):raise ValueError('Selección o decisión inválida')
  with self.s.db() as c:
   for key in ids:
    row=c.execute('SELECT employee FROM hr_correction_requests WHERE id=?',(key,)).fetchone()
    if not row or row['employee']!=identifier:raise PermissionError('Las solicitudes deben pertenecer al empleado seleccionado')
  results=[]
  for key in ids:
   try:
    with self.s.db() as c:old=dict(c.execute('SELECT * FROM hr_correction_requests WHERE id=?',(key,)).fetchone())
    if old['employee']==actor['id'] or old['requested_by']==actor['id']:raise PermissionError('No puedes aprobar tus propias solicitudes')
    if old['state']==decision:results.append({'id':key,'ok':True,'state':decision,'already_applied':True});continue
    value=self.decide(actor,key,decision,note);results.append({'id':key,'ok':True,**value})
   except (ValueError,PermissionError) as e:results.append({'id':key,'ok':False,'error':str(e)})
  return {'results':results,'all_confirmed':all(r['ok'] for r in results),'external_writes':False}
