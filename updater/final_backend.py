"""Final integration backend. Preserves effective deployment and activation.
No external messages or provider writes are part of diagnostics/migrations.
"""
import json,os,secrets,hashlib,ssl,socket,time
from pathlib import Path
from datetime import datetime,timezone
from .docker_backend import DockerBackend,run,WRITERS,DBS,PROXIES
from .engine import UpdateError,validate_volume_archive

def impacted(files,services):
 common=any(p.startswith('cloud/') or p in ('Dockerfile.cloud','requirements.cloud.lock') for p in files)
 private=common or any(p.startswith('local-reference/') or p=='Dockerfile.private' for p in files)
 hr=any(p.startswith('employee/') or p in ('Dockerfile.employee','requirements.cloud.lock') for p in files)
 chosen=set()
 for name in services:
  if name.startswith('hr-') or name=='employee':
   if hr and name not in DBS|PROXIES:chosen.add(name)
  elif name in ('private-worker','worker','telegram-pilot','telegram-public','capture'):
   if private:chosen.add(name)
  elif name in ('admin','ingress','receiver','migrator') and common:chosen.add(name)
 return chosen

class FinalBackend(DockerBackend):
 def __init__(self,project='patrimonio-local',integrations=False):
  super().__init__(project);self.integrations_authorized=integrations;self.phase6=True
 def inspect(self,target):
  result=super().inspect(target)
  for group in self.groups:
   group['affected']=sorted(impacted(getattr(self,'changed_files',set()),group['resolved']['services']))
   group['previous_pending']=[n for n,s in group['services'].items() if s.get('state_before',{}).get('Restarting') or s.get('health_before')=='unhealthy']
   # Compose resolved env must match actual containers. Otherwise a cached env
   # selection could recreate a service with different credentials/activation.
   for name,spec in group['services'].items():
    if name not in group['resolved']['services']:raise UpdateError('Falta servicio activo en la composición detectada: '+name)
    configured=group['resolved']['services'][name].get('environment',{})
    actual=dict(x.split('=',1) for x in spec.get('environment',[]) if '=' in x)
    differing=[k for k,v in configured.items() if v is not None and actual.get(k)!=str(v)]
    if differing:raise UpdateError('El contenedor y los archivos efectivos difieren en '+name+' (solo nombres): '+', '.join(differing[:12]))
  result['affected_services']={g['project']:g['affected'] for g in self.groups}
  result['previous_pending']={g['project']:g['previous_pending'] for g in self.groups}
  return result
 def preflight(self,inventory):
  super().preflight(inventory)
  for g in self.groups:
   for name in ('db','hr-db','admin','employee'):
    s=g['services'].get(name)
    if s and s['running'] and (s.get('state_before',{}).get('Restarting') or s.get('health_before')=='unhealthy'):raise UpdateError('Servicio crítico ya inestable: '+name+'; no modificar antes de recuperarlo')
   run(self.dc(g)+['config','--quiet'])
 def check_space(self,target,backup,inventory):
  super().check_space(target,backup,inventory)
  images=sorted({s['image'] for g in self.groups for s in g['services'].values()})
  rows=json.loads(run(['docker','image','inspect',*images]).decode('utf-8-sig'))
  size=sum(r.get('Size',0) for r in rows)
  import shutil
  if shutil.disk_usage(backup).free<size*5+512*1024**2:raise UpdateError('Espacio insuficiente para respaldar/verificar las imágenes anteriores')
 def backup(self,inventory,folder):
  result=super().backup(inventory,folder)
  volumes=sorted({m['Name'] for g in self.groups for s in g['services'].values() for m in s['mounts'] if m.get('Type')=='volume'})
  networks=sorted({k for g in self.groups for s in g['services'].values() for k in s.get('network_settings',{}).get('Networks',{})})
  if volumes:(folder/'volumes.private.json').write_bytes(run(['docker','volume','inspect',*volumes]))
  if networks:(folder/'networks.private.json').write_bytes(run(['docker','network','inspect',*networks]))
  images=sorted({s['image'] for g in self.groups for s in g['services'].values()})
  run(['docker','image','save','-o',str(folder/'images.tar'),*images],timeout=3600)
  import tarfile
  with tarfile.open(folder/'images.tar') as archive:
   names=set(archive.getnames())
   if 'manifest.json' not in names and 'index.json' not in names:raise UpdateError('Respaldo de imágenes no reconocido')
  (folder/'image-ids.json').write_text(json.dumps(images),encoding='utf-8')
  result['images_saved']=len(images);return result
 def migrate(self,inventory,target):
  for g in self.groups:
   names=g.get('affected',[])
   targets=[n for n in names if g['resolved']['services'][n].get('build')]
   if targets:run(self.dc(g)+['build',*targets],timeout=3600)
   for database,migrator,migration in (('db','migrator','migrations/006_integracion_final.sql'),('hr-db','hr-migrate','employee/migrations/006_integracion_final.sql')):
    if migrator in names:
     if database not in g['services']:raise UpdateError('No se identifica PostgreSQL para la migración '+migrator)
     run(self.dc(g)+['run','--rm','--no-deps','--no-build',migrator],timeout=900)
     self.sql(g['services'][database]['id'],(target/migration).read_text(encoding='utf-8'))
   run(self.dc(g)+['config','--quiet'])
 def validate(self,inventory,target,running):
  for group in self.groups:
   for service,module in (('admin','cloud.app'),('employee','employee.app')):
    if service not in group['services']:continue
    code=('from employee.app import create_app; app=create_app(); assert app.test_client().get("/health").status_code==200' if service=='employee' else 'from cloud.app import app; assert app.test_client().get("/health").status_code==200')
    run(self.dc(group)+['run','--rm','--no-deps','--no-build','--entrypoint','python',service,'-c',code])
 def migrations(self,inventory):
  return [g['project']+':'+m for g in self.groups for m in g.get('affected',[]) if m in ('migrator','hr-migrate')]
 def resume(self,inventory,running):
  for g in self.groups:
   active=[n for p,n in running if p==g['project']]
   changed=[n for n in active if n in g.get('affected',[])]
   unchanged=[n for n in active if n not in changed]
   if unchanged:run(self.dc(g)+['start',*unchanged],timeout=300)
   if changed:run(self.dc(g)+['up','-d','--no-deps','--no-build',*changed],timeout=900)
   # Prior unresolved auxiliary failures remain explicit; they do not justify
   # enabling flags or rolling back healthy HR/core services.
   check=[(g['project'],n) for n in active if n not in g.get('previous_pending',[])]
   for _,name in check:self.wait_service(g,name)
 def wait_service(self,g,name):
  for attempt in range(30):
   ids=run(self.dc(g)+['ps','-q',name]).decode().split()
   values=json.loads(run(['docker','inspect',*ids])) if ids else []
   if values and all(x['State'].get('Running') and not x['State'].get('Restarting') and (not x['State'].get('Health') or x['State']['Health']['Status']=='healthy') for x in values):return
   time.sleep(2)
  raise UpdateError('No se pudo verificar el servicio '+name)
 def connections(self,inventory):
  if not self.integrations_authorized:return {'live_checked':False,'state':'not_requested','reason':'Usa Verificar.ps1 -Integraciones para consultas autenticadas sin envíos'}
  result=super().connections(inventory)
  hr=next((g for g in self.groups if 'hr-sync' in g['resolved']['services']),None)
  if hr:
   code='import os,json; os.environ["HR_WRITES_AUTHORIZED"]="false"; from employee.odoo_adapter import OdooHR; from employee.access_upgrade import ids; a=OdooHR(); out=[]; '+ '[(out.append({"company":co,"employee_fields":bool(a.fields("hr.employee",co)),"leave_fields":bool(a.fields("hr.leave",co))})) for co in ids("HR_IMPORT_COMPANY_IDS")]; print(json.dumps({"state":"read_verified" if out and all(x["employee_fields"] and x["leave_fields"] for x in out) else "review","hr_read_only":out}))'
   try:
    raw=run(self.dc(hr)+['run','--rm','--no-deps','--entrypoint','python','hr-sync','-c',code],timeout=240)
    result['hr']=json.loads(raw.decode().splitlines()[-1])
   except Exception as e:result['hr']={'state':'review','error':type(e).__name__}
  return result
 def validate_ports(self,inventory):
  return {str(port):tls_health(port) for port in (8443,8444)}

 def rollback(self,inventory,running):
  for g in self.groups:
   active=[n for p,n in running if p==g['project']]
   affected=[n for n in active if n in g.get('affected',active)]
   untouched=[n for n in active if n not in affected]
   overlay=self.target/('.fase6-rollback-'+g['project']+'.json')
   overlay.write_text(json.dumps({'services':{n:{'image':g['services'][n]['image'],'pull_policy':'never'} for n in affected}}),encoding='utf-8')
   try:
    if affected:run(self.dc(g)+['-f',str(overlay),'up','-d','--no-deps','--no-build',*affected],timeout=900)
    if untouched:run(self.dc(g)+['start',*untouched])
    for name in active:
     if name not in g.get('previous_pending',[]):self.wait_service(g,name)
   finally:overlay.unlink(missing_ok=True)

def tls_health(port):
 # Read /health only. Never send a password/token through an unverified TLS channel.
 from urllib.request import build_opener,ProxyHandler,HTTPSHandler,Request
 from urllib.error import URLError
 result={'port':port,'reachable':False,'certificate_trusted':False,'application_health':False}
 for verify in (True,False):
  ctx=ssl.create_default_context() if verify else ssl._create_unverified_context()
  try:
   with socket.create_connection(('127.0.0.1',port),timeout=4) as raw:
    with ctx.wrap_socket(raw,server_hostname='localhost') as tls:
     cert=tls.getpeercert(binary_form=True)
   from cryptography import x509
   parsed=x509.load_der_x509_certificate(cert);now=datetime.now(timezone.utc)
   result.update(reachable=True,certificate_trusted=verify,certificate_valid_dates=parsed.not_valid_before_utc<=now<=parsed.not_valid_after_utc,expires=parsed.not_valid_after_utc.isoformat())
   opener=build_opener(ProxyHandler({}),HTTPSHandler(context=ctx))
   with opener.open(Request('https://localhost:'+str(port)+'/health'),timeout=6) as response:
    body=json.loads(response.read(12000));result['application_health']=response.status==200 and body.get('ok') is True
   break
  except Exception as e:result['error']=type(e).__name__
 result['state']='verified' if result['certificate_trusted'] and result['application_health'] and result.get('certificate_valid_dates') else 'review'
 return result
