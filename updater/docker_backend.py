"""Docker CLI adapter. Captures secrets internally, never includes stderr in reports."""
import hashlib,json,os,re,secrets,shutil,subprocess,time
from pathlib import Path
from .engine import UpdateError,digest
WRITERS={'admin','ingress','receiver','private-worker','worker','employee','hr-review','hr-odoo','hr-sync','telegram-public','telegram-pilot','capture'}
DBS={'db','hr-db'}
PROXIES={'caddy','hr-proxy'}

def run(args,*,input=None,input_file=None,output=None,timeout=180):
 try:
  if input_file:
   with open(input_file,'rb') as stream:
    r=subprocess.run(args,stdin=stream,capture_output=True,timeout=timeout)
  elif output:
   with open(output,'wb') as f:r=subprocess.run(args,input=input,stdout=f,stderr=subprocess.PIPE,timeout=timeout)
  else:r=subprocess.run(args,input=input,capture_output=True,timeout=timeout)
 except (OSError,subprocess.TimeoutExpired):raise UpdateError('Docker no responde o se agotó el plazo; no se publican comandos ni secretos') from None
 if r.returncode:raise UpdateError('Comando Docker rechazado (código '+str(r.returncode)+'). No se han publicado credenciales')
 return b'' if output else r.stdout

def env_dict(rows):return dict(x.split('=',1) for x in rows if '=' in x)
def name_quote(name):return '"'+name.replace('"','""')+'"'
class DockerBackend:
 def __init__(self,project='patrimonio-local',employee_project='patrimonio-personal'):
  self.project=project;self.employee_project=employee_project;self.target=None;self.groups=[];self.previous_columns={}
 def inspect(self,target):
  self.target=target
  ids=run(['docker','ps','-aq','--filter','label=com.docker.compose.project='+self.project]).decode().split()
  if not ids:raise UpdateError('No hay contenedores del proyecto '+self.project+'; no se creará otro proyecto ni otra base')
  extra=run(['docker','ps','-aq','--filter','label=com.docker.compose.project='+self.employee_project]).decode().split()
  colocated=run(['docker','ps','-aq','--filter','label=com.docker.compose.project.working_dir='+str(target)]).decode().split()
  recovery_ids=run(['docker','ps','-aq','--filter','label=com.docker.compose.project=personal-recuperacion-820e29a9d6d8']).decode().split()
  if recovery_ids:
   recovery=json.loads(run(['docker','inspect',*recovery_ids]))
   if len(recovery)!=1 or recovery[0].get('Config',{}).get('Labels',{}).get('com.docker.compose.service')!='hr-db':
    raise UpdateError('Proyecto de recuperacion desconocido: revision manual necesaria')
   recovery_vol={m.get('Name') for m in recovery[0].get('Mounts',[]) if m.get('Type')=='volume' and m.get('Destination') in ('/var/lib/postgresql/data','/var/lib/postgresql')}
   main_containers=json.loads(run(['docker','inspect',*extra])) if extra else []
   main_vol={m.get('Name') for c in main_containers if c.get('Config',{}).get('Labels',{}).get('com.docker.compose.service')=='hr-db' for m in c.get('Mounts',[]) if m.get('Type')=='volume' and m.get('Destination') in ('/var/lib/postgresql/data','/var/lib/postgresql')}
   if len(recovery_vol)!=1 or len(main_vol)!=1 or recovery_vol & main_vol:
    raise UpdateError('No se puede aislar con seguridad la base de recuperacion')
   if any(recovery[0].get('HostConfig',{}).get('PortBindings',{}).values()):
    raise UpdateError('La base de recuperacion publica puertos: revision necesaria')
  colocated=[cid for cid in colocated if cid not in recovery_ids]
  selected=list(dict.fromkeys([*ids,*extra,*colocated]))
  containers=json.loads(run(['docker','inspect',*selected]).decode('utf-8-sig'))
  groups={}
  for item in containers:
   labels=item.get('Config',{}).get('Labels',{});project=labels.get('com.docker.compose.project');service=labels.get('com.docker.compose.service')
   if not project or not service:raise UpdateError('Contenedor sin identidad Compose')
   if not re.fullmatch(r'[a-z0-9][a-z0-9_-]*',project) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*',service):raise UpdateError('Identidad Compose no válida')
   if service in DBS and any(item.get('HostConfig',{}).get('PortBindings',{}).values()):raise UpdateError('PostgreSQL activo publica puertos; revisar antes de actualizar')
   working=Path(labels.get('com.docker.compose.project.working_dir','')).resolve()
   if working!=target.resolve():raise UpdateError('El proyecto está asociado a otra carpeta. Confirma su instalación real')
   files=labels.get('com.docker.compose.project.config_files','').split(',')
   if not files or any(not Path(p).is_file() or target.resolve() not in Path(p).resolve().parents for p in files):raise UpdateError('No se reconocen todos los overlays Compose originales')
   group=groups.setdefault(project,{'project':project,'files':files,'env':'.env.employee' if service.startswith('hr-') or service=='employee' else '.env.localdocker','env_files':[],'services':{}})
   if files!=group['files']:raise UpdateError('Los servicios tienen listas Compose diferentes; se requiere conciliar el orden efectivo sin adivinarlo')
   if service in group['services']:raise UpdateError('Servicio escalado o duplicado: requiere actualización coordinada')
   group['services'][service]={'id':item['Id'],'running':item['State']['Running'],'image':item['Image'],'mounts':item.get('Mounts',[]),'environment':item.get('Config',{}).get('Env',[]),'healthcheck':item.get('Config',{}).get('Healthcheck'),'state_before':{k:item['State'].get(k) for k in ('Running','Restarting','Status','ExitCode')},'health_before':item['State'].get('Health',{}).get('Status'),'labels':labels,'network_settings':{k:item.get('NetworkSettings',{}).get(k,{}) for k in ('Networks','Ports')},'restart_policy':item.get('HostConfig',{}).get('RestartPolicy',{}),'ports':item.get('HostConfig',{}).get('PortBindings',{})}
  self.groups=sorted(groups.values(),key=lambda g:g['project']!=self.project)
  hr=[g['project'] for g in self.groups if 'hr-db' in g['services']]
  if len(hr)>1:raise UpdateError('Varios proyectos Personal: se requiere actualización coordinada')
  if hr:self.employee_project=hr[0]
  # Docker records supplementary env files in a label only on some versions.
  # Existing custom env selection can be supplied explicitly; no inferred overwrite.
  for g in self.groups:
   # Preserve the interpolation environment files and their order from labels.
   matching=[x for x in containers if x.get('Config',{}).get('Labels',{}).get('com.docker.compose.project')==g['project']]
   selections=[]
   for item in matching:
    lab=item['Config']['Labels']
    raw=lab.get('com.docker.compose.project.environment_file') or lab.get('com.docker.compose.project.environment_files')
    if raw:
     paths=json.loads(raw) if raw.startswith('[') else raw.split(',')
     if isinstance(paths,str):paths=[paths]
     paths=[str((Path(x) if Path(x).is_absolute() else target/x).resolve()) for x in paths]
     if any(not Path(x).is_file() or target.resolve() not in Path(x).resolve().parents for x in paths):raise UpdateError('Archivo de entorno de Compose no reconocido; no se sustituye')
     selections.append(paths)
   if selections and any(x!=selections[0] for x in selections):raise UpdateError('Los servicios tienen órdenes de entorno diferentes; revisar el despliegue')
   g['env_files']=selections[0] if selections else [str(target/g['env'])]
   if any(not Path(x).is_file() for x in g['env_files']):raise UpdateError('No se encuentra el archivo de entorno del proyecto: '+g['project'])
   cfg=json.loads(run(self.dc(g)+['config','--format','json']).decode('utf-8-sig'))
   for name,spec in cfg.get('services',{}).items():
    if name in DBS and spec.get('ports'):raise UpdateError('PostgreSQL tiene un puerto publicado: revisar sin actualizar')
   for spec in cfg.get('services',{}).values():
    for mount in spec.get('volumes',[]):
     if isinstance(mount,dict) and mount.get('type')=='bind':
      origin=Path(mount.get('source','')).resolve()
      if origin!=target.resolve() and target.resolve() not in origin.parents:raise UpdateError('Hay un bind mount fuera de la instalación; requiere un respaldo específico antes de actualizar')
   # Re-resolve with actual label-selected interpolation before any mutation.
   cfg=json.loads(run(self.dc(g)+['config','--format','json']).decode('utf-8-sig'))
   g['resolved']=cfg
  return {'project':self.project,'groups':self.groups,'running':[(g['project'],name) for g in self.groups for name,s in g['services'].items() if s['running'] and name in WRITERS],'safe_services':{g['project']:{n:{'running':s['running']} for n,s in g['services'].items()} for g in self.groups}}
 def dc(self,group,*,v3=False,maintenance=False):
  args=['docker','compose','--project-directory',str(self.target),'-p',group['project']]
  for filename in group.get('env_files') or [str(self.target/group['env'])]:args+=['--env-file',filename]
  for path in group['files']:args+=['-f',path]
  if v3 and not getattr(self,'phase6',False) and (self.target/'compose.v3.yaml').is_file() and group['project']==self.project and str(self.target/'compose.v3.yaml') not in group['files']:args+=['-f',str(self.target/'compose.v3.yaml')]
  return args
 def preflight(self,inventory):
  kind=run(['docker','info','--format','{{.OSType}}']).decode().strip()
  if kind!='linux':raise UpdateError('Docker requiere motor de contenedores Linux')
  version=run(['docker','compose','version','--short']).decode().strip()
  if not re.match(r'^v?[2-9]\.',version):raise UpdateError('Se requiere Docker Compose v2')
  for g in self.groups:
   if not any(n in DBS for n in g['services']):raise UpdateError('No se identifica PostgreSQL para '+g['project'])
   for name,s in g['services'].items():
    if s['running'] and name not in WRITERS|DBS|PROXIES:raise UpdateError('Servicio activo no inventariado: '+name+'; revisar su función antes de copiar datos')
    if name in DBS and not s['running']:raise UpdateError('La base de datos debe estar activa para crear una copia consistente')
 def check_space(self,target,backup,inventory):
  size=0
  for g in self.groups:
   for name,s in g['services'].items():
    if name in DBS:
     result=run(['docker','exec',s['id'],'sh','-c','psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT pg_database_size(current_database())"'])
     amount=int(result.strip());size+=amount
     free=run(['docker','exec',s['id'],'sh','-c','df -Pk "${PGDATA:-/var/lib/postgresql/data}"']).decode().splitlines()[-1].split()
     if int(free[3])*1024<amount*3+256*1024**2:raise UpdateError('Espacio insuficiente en el disco Docker para restaurar y verificar la copia')
  dbvolumes={m['Name'] for g in self.groups for name,s in g['services'].items() if name in DBS for m in s['mounts'] if m.get('Type')=='volume'}
  auxiliary={m['Name'] for g in self.groups for s in g['services'].values() for m in s['mounts'] if m.get('Type')=='volume'}-dbvolumes
  image=next(s['image'] for g in self.groups for name,s in g['services'].items() if name in DBS)
  volume_size=0
  for volume in auxiliary:
   if not re.fullmatch(r'[A-Za-z0-9_.-]+',volume):raise UpdateError('Nombre de volumen inesperado')
   raw=run(['docker','run','--rm','--network','none','--read-only','--cap-drop','ALL','--cap-add','DAC_READ_SEARCH','-v',volume+':/volume:ro','--entrypoint','du',image,'-sk','/volume'],timeout=300)
   volume_size+=int(raw.decode().split()[0])*1024
  # Raw dumps/volume tar, compressed payload, encrypted output and decryption
  # validation coexist temporarily. Account for media/vault volumes as well.
  required=max(512*1024**2,(size+volume_size)*8)
  if shutil.disk_usage(target).free<64*1024**2:raise UpdateError('No hay espacio para sustituir archivos en la instalación')
  if shutil.disk_usage(backup).free<required:raise UpdateError('Espacio insuficiente fuera de la instalación para respaldo y reversión')
 def pause(self,inventory):
  for g in self.groups:
   running=[n for n,s in g['services'].items() if s['running'] and n in WRITERS]
   if running:run(self.dc(g)+['stop',*running])
  return inventory['running']
 def sql(self,container,sql,database=None):
  return run(['docker','exec',container,'sh','-c','psql -U "$POSTGRES_USER" -d "${2:-$POSTGRES_DB}" -A -t -v ON_ERROR_STOP=1 -c "$1"','v3',sql,*([database] if database else [])],timeout=300)
 def snapshot(self,inventory,columns=None,database=None):
  result={}
  for g in self.groups:
   for name,s in g['services'].items():
    if name not in DBS:continue
    key=g['project']+'/'+name;tables={}
    if columns and key in columns:specs={n:v['columns'] for n,v in columns[key].items()}
    else:
     meta=self.sql(s['id'],"SELECT table_name||'|'||string_agg(column_name,',' ORDER BY ordinal_position) FROM information_schema.columns WHERE table_schema='public' GROUP BY table_name ORDER BY table_name",database).decode().splitlines()
     specs={line.split('|',1)[0]:line.split('|',1)[1].split(',') for line in meta}
    for table,names in specs.items():
     sql='SET timezone=\'UTC\'; SELECT row_to_json(x) FROM (SELECT '+','.join(map(name_quote,names))+' FROM public.'+name_quote(table)+') x'
     raw=self.sql(s['id'],sql,database)
     rows=[hashlib.sha256(row).hexdigest() for row in raw.splitlines() if row and row!=b'SET']
     if len(rows)>1_000_000:raise UpdateError('Tabla demasiado grande para la verificación automática; usar mantenimiento coordinado')
     tables[table]={'columns':names,'rows':rows}
    result[key]=tables
  return result
 def backup(self,inventory,folder):
  dbmounts=set();images=[]
  for g in self.groups:
   for name,s in g['services'].items():
    if name not in DBS:continue
    filename=hashlib.sha256((g['project']+name).encode()).hexdigest()[:12]+'.dump';dump=folder/filename
    run(['docker','exec',s['id'],'sh','-c','pg_dumpall -U "$POSTGRES_USER" --globals-only'],output=folder/(filename+'.globals.sql'),timeout=300)
    run(['docker','exec',s['id'],'sh','-c','pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc --no-owner --no-privileges'],output=dump,timeout=1800)
    if not dump.stat().st_size:raise UpdateError('Volcado PostgreSQL vacío')
    run(['docker','exec','-i',s['id'],'pg_restore','--list'],input_file=dump)
    # Restore to a fresh, randomly named DB, never drop/recreate the live DB.
    verify='v3_verify_'+secrets.token_hex(8)
    run(['docker','exec',s['id'],'sh','-c','createdb -U "$POSTGRES_USER" "$1"','v3',verify])
    try:
     run(['docker','exec','-i',s['id'],'sh','-c','pg_restore -U "$POSTGRES_USER" -d "$1" --exit-on-error --no-owner --no-privileges','v3',verify],input_file=dump,timeout=1800)
     count=run(['docker','exec',s['id'],'sh','-c','psql -U "$POSTGRES_USER" -d "$1" -Atc "SELECT count(*) FROM information_schema.tables WHERE table_schema=\'public\'"','v3',verify])
     if int(count)<1:raise UpdateError('La restauración no contiene las tablas esperadas')
     from .engine import verify_preserved
     subset={'groups':[{'project':g['project'],'services':{name:s}}]}
     # Compare every original row and column, not merely a successful pg_restore.
     saved=self.groups;self.groups=subset['groups']
     try:
      original=self.snapshot(subset);restored=self.snapshot(subset,columns=original,database=verify)
      verify_preserved(original,restored);verify_preserved(restored,original)
     finally:self.groups=saved
    finally:
     run(['docker','exec',s['id'],'sh','-c','dropdb -U "$POSTGRES_USER" "$1"','v3',verify])
    for m in s['mounts']:
     if m.get('Type')=='volume':dbmounts.add(m['Name'])
    images.append(s['image'])
  volumes={m['Name'] for g in self.groups for s in g['services'].values() for m in s['mounts'] if m.get('Type')=='volume'}-dbmounts
  for volume in volumes:
   if not re.fullmatch(r'[A-Za-z0-9_.-]+',volume):raise UpdateError('Nombre de volumen inesperado')
   run(['docker','run','--rm','--network','none','--read-only','--cap-drop','ALL','--cap-add','DAC_READ_SEARCH','-v',volume+':/volume:ro','--entrypoint','tar',images[0],'-cf','-','-C','/volume','.'],output=folder/('volume-'+volume+'.tar'),timeout=1800)
   from .engine import validate_volume_archive
   validate_volume_archive(folder/('volume-'+volume+'.tar'))
  return {'restored_and_verified':True}
 def migrate(self,inventory,target):
  for g in self.groups:
   # Build code only. Never pull/recreate the database/proxy or erase a volume.
   targets=[n for n in g['services'] if n in WRITERS|{'migrator','hr-migrate'} and g['resolved']['services'].get(n,{}).get('build')]
   if targets:run(self.dc(g,v3=True)+['build',*targets],timeout=1800)
   migrator='hr-migrate' if g['project']==self.employee_project else 'migrator'
   run(self.dc(g,v3=True)+['run','--rm','--no-deps',migrator],timeout=900)
 def validate(self,inventory,target,running):
  # Import/database checks run in one-shot private processes; do not start sender loops.
  for g in self.groups:
   service='employee' if g['project']==self.employee_project else 'admin'
   code=('from employee.app import create_app; a=create_app(); assert a.test_client().get("/health").status_code==200' if service=='employee' else 'from cloud.app import app; assert app.test_client().get("/health").status_code==200')
   run(self.dc(g,v3=True)+['run','--rm','--no-deps','--entrypoint','python',service,'-c',code])
  # Network/port/config identity is still defined by the unchanged original files.
 def migrations(self,inventory):return ['additive commercial schema V3','existing HR idempotent migrations']
 def connections(self,inventory):
  group=next(g for g in self.groups if g['project']==self.project)
  raw=run(self.dc(group,v3=True)+['run','--rm','--no-deps','--entrypoint','python','private-worker','-m','cloud.v3.probes','--authorized-read-only'],timeout=240)
  # Compose startup notices may precede stdout; only accept the final JSON object.
  for line in reversed(raw.decode().splitlines()):
   try:
    result=json.loads(line)
    if isinstance(result,dict) and 'live_checked' in result:return result
   except ValueError:pass
  raise UpdateError('No se ha obtenido un diagnóstico de conexiones interpretable')
 def resume(self,inventory,running):
  for g in self.groups:
   services=[n for project,n in running if project==g['project']]
   if services:run(self.dc(g,v3=True)+['up','-d','--no-deps','--no-build',*services],timeout=600)
   for name in services:
    # Verify running + health where the existing service defines a healthcheck.
    for attempt in range(30):
     ids=run(self.dc(g,v3=True)+['ps','-q',name]).decode().split()
     values=json.loads(run(['docker','inspect',*ids])) if ids else []
     if values and all(v['State'].get('Running') and not v['State'].get('Restarting') and (not v['State'].get('Health') or v['State']['Health']['Status']=='healthy') for v in values):break
     time.sleep(2)
    else:raise UpdateError('No se pudo verificar el servicio después de arrancar: '+name)
 def rollback(self,inventory,running):
  # Pin the exact previously inspected image IDs; never re-run the old migrator.
  for g in self.groups:
   services=[n for project,n in running if project==g['project']]
   overlay=self.target/('.v3-rollback-'+g['project']+'.json')
   overlay.write_text(json.dumps({'services':{n:{'image':g['services'][n]['image']} for n in services}}))
   try:
    if services:run(self.dc(g)+['-f',str(overlay),'up','-d','--no-deps','--no-build',*services],timeout=600)
    for name in services:
     for attempt in range(30):
      ids=run(self.dc(g)+['ps','-q',name]).decode().split()
      values=json.loads(run(['docker','inspect',*ids])) if ids else []
      if values and all(v['State'].get('Running') and not v['State'].get('Restarting') and (not v['State'].get('Health') or v['State']['Health']['Status']=='healthy') for v in values):break
      time.sleep(2)
     else:raise UpdateError('No se pudo verificar el servicio restaurado: '+name)
   finally:overlay.unlink(missing_ok=True)
