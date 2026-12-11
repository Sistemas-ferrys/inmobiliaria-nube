"""Transactional code update orchestrator. Private files and Compose stay in place.

A backend owns container operations; tests can use the SAME orchestrator with an
isolated real PostgreSQL backend. No rollback drops a production database.
"""
import base64,collections,contextlib,hashlib,json,os,re,secrets,shutil,tarfile,tempfile,time
from pathlib import Path,PurePosixPath,PureWindowsPath
from datetime import datetime,timezone
VERSION='3.0.0'
class UpdateError(RuntimeError):pass

def digest(path):
 h=hashlib.sha256()
 with open(path,'rb') as f:
  while chunk:=f.read(1024*1024):h.update(chunk)
 return h.hexdigest()

def protected(path):
 p=Path(path);name=p.name.lower()
 return name.startswith('.env') and not name.endswith('.example') or name.startswith('connections') and name.endswith('.json') or name.startswith('compose.') or name.startswith('caddyfile') or any(x in p.parts for x in ('data','var','backups','backups-local','backups-personal','.git','node_modules','.venv','venv','.v3')) or p.suffix.lower() in ('.key','.enc','.sqlite','.db','.ppbackup','.log','.pem')

def private_dir(path):
 path=Path(path);path.mkdir(parents=True,exist_ok=True);path.chmod(0o700)
 if os.name=='nt':
  import subprocess
  # Do not grant Everyone/Users. Failure must stop before any private copy.
  owner=os.environ.get('USERDOMAIN','')+'\\'+os.environ['USERNAME']
  p=subprocess.run(['icacls',str(path),'/inheritance:r','/grant:r',owner+':(OI)(CI)F','SYSTEM:(OI)(CI)F'],capture_output=True)
  if p.returncode:raise UpdateError('No se pudo proteger la carpeta de respaldo con ACL')
 return path

def relative_path(name):
 name=str(name);rel=PurePosixPath(name)
 if rel.is_absolute() or PureWindowsPath(name).drive or '..' in rel.parts or '\\' in name or ':' in name:raise UpdateError('Ruta insegura en el paquete o respaldo')
 return rel

def manifest(source):
 source=Path(source).resolve();p=source/'V3_RELEASE.json'
 try:data=json.loads(p.read_text(encoding='utf-8-sig'))
 except (OSError,ValueError):raise UpdateError('No se encuentra V3_RELEASE.json válido') from None
 if data.get('version')!=VERSION or not isinstance(data.get('files'),dict):raise UpdateError('Versión de paquete incompatible')
 for name,want in data['files'].items():
  rel=relative_path(name)
  path=source/rel
  if any(x.is_symlink() for x in (path,*path.parents)) or not path.is_file() or digest(path)!=want:raise UpdateError('Paquete incompleto o modificado: '+name)
 return data

def deployment_lock(target):
 target=Path(target).resolve()
 return private_dir(target.parent/'.inmobiliaria-update-locks')/(hashlib.sha256(str(target).encode()).hexdigest()[:20]+'.lock')

@contextlib.contextmanager
def lock(path):
 with open(path,'a+b') as f:
  if os.name=='nt':
   import msvcrt
   f.seek(0);f.write(b'0');f.flush();f.seek(0)
   try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
   except OSError:raise UpdateError('Ya hay una actualización en curso') from None
  else:
   import fcntl
   try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
   except BlockingIOError:raise UpdateError('Ya hay una actualización en curso') from None
  yield

def env_names(root):
 result={}
 for p in root.glob('.env*'):
  if not p.is_file() or p.name.endswith('.example'):continue
  names=[]
  for line in p.read_text(encoding='utf-8-sig').splitlines():
   if re.match(r'^[A-Za-z_][A-Za-z0-9_]*=',line):names.append(line.split('=',1)[0])
  result[p.name]=sorted(set(names))
 return result

def archive_source(target,payload,names):
 with tarfile.open(payload,'w:gz') as t:
  for rel in names:
   p=target/rel
   if p.is_file() and not p.is_symlink():t.add(p,arcname=str(rel),recursive=False)

def safe_extract(archive,folder):
 with tarfile.open(archive) as t:
  for member in t.getmembers():
   p=relative_path(member.name)
   if not(member.isfile() or member.isdir()):raise UpdateError('Respaldo contiene rutas o enlaces inseguros')
  t.extractall(folder,filter='data')

def validate_volume_archive(path):
 # Extracting volume backups later must not follow links or escape the mount.
 with tarfile.open(path) as archive:
  count=0
  for member in archive:
   count+=1;rel=relative_path(member.name)
   if count>1_000_000 or rel.is_absolute() or '..' in rel.parts or not(member.isfile() or member.isdir()):raise UpdateError('Volumen contiene enlaces/rutas no restaurables de forma automática')

def encrypt_file(src,dst,key):
 # Reuse the audited streaming backup format; do not put key in a command line.
 from cloud.backup_crypto import encrypt
 with temporary_env('BACKUP_KEY',key):encrypt(src,dst)

def decrypt_file(src,dst,key):
 from cloud.backup_crypto import decrypt
 with temporary_env('BACKUP_KEY',key):decrypt(src,dst)
@contextlib.contextmanager
def temporary_env(name,value):
 old=os.environ.get(name);os.environ[name]=value
 try:yield
 finally:
  if old is None:os.environ.pop(name,None)
  else:os.environ[name]=old

def write_report(path,data):
 # Callers provide only controlled metadata. No stderr, env values or message text.
 tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');tmp.chmod(0o600);os.replace(tmp,path)

def verify_preserved(before,after):
 problems=[]
 for db,tables in before.items():
  for table,entry in tables.items():
   current=after.get(db,{}).get(table)
   if current is None or not (collections.Counter(entry['rows'])<=collections.Counter(current['rows'])):problems.append(db+':'+table)
 if problems:raise UpdateError('No coincide la conservación de filas originales: '+', '.join(problems[:10]))

def run(source,target,backend,*,apply=False,backup_root=None):
 source=Path(source).resolve();target=Path(target).resolve();release=manifest(source)
 if source==target or target in source.parents or source in target.parents:raise UpdateError('Extrae la V3 fuera de la instalación actual')
 if not target.is_dir() or not (target/'compose.local.yaml').is_file():raise UpdateError('No se reconoce la instalación existente')
 # Refuse symlink/junction destinations before backup or service interruption.
 for name in release['files']:
  dst=target/name
  if any(x.is_symlink() or getattr(x,'is_junction',lambda:False)() for x in (dst,*dst.parents)):
   raise UpdateError('La instalación contiene un enlace/junction en una ruta que se actualizaría')
 unknown=[]
 for name,accepted in release.get('compatibility_files',{}).items():
  relative_path(name);path=target/name
  if not path.is_file() or path.is_symlink() or digest(path) not in accepted:unknown.append(name)
 for name,want in release['files'].items():
  path=target/name
  if protected(name) or not path.is_file():continue
  accepted={want,*release.get('compatible_baselines',{}).get(name,[])}
  if digest(path) not in accepted:unknown.append(name)
 if unknown:raise UpdateError('Archivos modificados no reconocidos; se conservan sin sobrescribir: '+', '.join(unknown[:20]))
 backend.changed_files=set(release['files']);backend.phase6=release.get('phase')==6
 inventory=backend.inspect(target);backend.preflight(inventory)
 previous={'version':'not_declared','code_manifest_sha256':digest(target/'MANIFEST_SHA256.json') if (target/'MANIFEST_SHA256.json').is_file() else None}
 if (target/'V3_RELEASE.json').is_file():
  try:previous.update(version=json.loads((target/'V3_RELEASE.json').read_text(encoding='utf-8-sig')).get('version','not_declared'),release_hash=digest(target/'V3_RELEASE.json'))
  except ValueError:raise UpdateError('Manifiesto anterior no interpretable; se conserva sin actualizar') from None
 if (target/'.v3/installed.json').is_file():
  try:
   installed=json.loads((target/'.v3/installed.json').read_text(encoding='utf-8-sig'));previous={'version':installed.get('version','not_declared'),'release_hash':installed.get('release_hash')}
  except ValueError:raise UpdateError('El registro de versión anterior no es interpretable') from None
 report={'version':VERSION,'previous_release':previous,'installation':str(target),'phase':'diagnostico','success':False,'project':inventory['project'],'services':inventory['safe_services'],'configuration_keys':env_names(target),'external_messages_sent':False,'real_connections_tested':False,'ready_for_production':False,'pending_final_validation':'Docker Desktop/Windows y módulos externos con cuentas autorizadas'}
 report['affected_services']=inventory.get('affected_services',{})
 report['previous_pending']=inventory.get('previous_pending',{})
 report['compose_effective']=[{'project':g['project'],'files':g['files'],'env_files':g.get('env_files',[])} for g in inventory.get('groups',[])]
 if not apply:return {**report,'phase':'plan','ready':True}
 parent=Path(backup_root).resolve() if backup_root else target.parent/'Respaldos_Inmobiliaria_Nube'
 if parent==target or target in parent.parents:raise UpdateError('El respaldo debe estar fuera de la instalación')
 private_dir(parent)
 with lock(deployment_lock(target)):
  run_id=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(4);backup=private_dir(parent/run_id)
  report.update(run=run_id,backup=str(backup),phase='respaldo');write_report(backup/'INFORME.json',report)
  key=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode();(backup/'recovery.key').write_text(key);(backup/'recovery.key').chmod(0o600)
  old_running=[];copied=[];modified=False;before=None
  # Never persist raw docker inspect/env outside the encrypted backup.
  try:
   backend.check_space(target,backup,inventory)
   old_running=inventory.get('running',[])
   backend.pause(inventory)
   with tempfile.TemporaryDirectory(dir=backup,prefix='private-') as directory:
    work=Path(directory);before=backend.snapshot(inventory)
    backup_meta=backend.backup(inventory,work) # actual dump + disposable restore
    report['backup_restore_verified']=bool(backup_meta.get('restored_and_verified'))
    if not report['backup_restore_verified']:raise UpdateError('No se ha verificado una restauración del respaldo')
    keep=set(release['files'])|{'V3_RELEASE.json'}
    if release.get('phase')==6:
     for old in target.rglob('*'):
      rel=old.relative_to(target)
      if old.is_file() and not old.is_symlink() and not any(x in rel.parts for x in ('.git','node_modules','venv','.venv','__pycache__','.pytest_cache','var','data','backups','backups-local','backups-personal','.migration-private')):keep.add(str(rel))
    for p in target.rglob('*'):
     rel=p.relative_to(target)
     if p.is_file() and not p.is_symlink() and (protected(rel) or p.name.startswith('Dockerfile')) and not any(x in rel.parts for x in ('.git','node_modules','venv','.venv','__pycache__','var','data','backups','backups-local','backups-personal')):keep.add(str(rel))
    archive_source(target,work/'previous-files.tar.gz',sorted(keep))
    (work/'inventory.private.json').write_text(json.dumps(inventory))
    (work/'rows.private.json').write_text(json.dumps(before))
    sums={str(p.relative_to(work)):digest(p) for p in work.rglob('*') if p.is_file()}
    (work/'SHA256.json').write_text(json.dumps(sums))
    archive_source(work,work/'payload.tar.gz',[str(p.relative_to(work)) for p in work.rglob('*') if p.is_file()])
    encrypt_file(work/'payload.tar.gz',backup/'respaldo.ppbackup',key)
    decrypt_file(backup/'respaldo.ppbackup',work/'verified.tar.gz',key)
    if digest(work/'payload.tar.gz')!=digest(work/'verified.tar.gz'):raise UpdateError('No coincide el respaldo cifrado')
    (work/'payload.tar.gz').unlink();(work/'verified.tar.gz').unlink()
   # All risky filesystem mutations begin only after a restorable backup exists.
   private_before={str(p.relative_to(target)):digest(p) for p in target.rglob('*') if p.is_file() and protected(p.relative_to(target)) and not any(x in p.parts for x in ('node_modules','venv','.venv','.git','var','data','backups-local','backups-personal'))}
   report['phase']='actualizacion';write_report(backup/'INFORME.json',report)
   for name in [*release['files'],'V3_RELEASE.json']:
    if protected(name):
     references={'compose.v3.server.yaml','compose.employee.v3.server.yaml','Caddyfile.v3.server'}
     if not (release.get('phase')==6 and name in references and name in release.get('new_reference_files',[]) and not (target/name).exists()):continue
    src=source/name;dst=target/name;dst.parent.mkdir(parents=True,exist_ok=True)
    copied.append({'path':name,'existed':dst.exists()});tmp=dst.with_name(dst.name+'.v3tmp');shutil.copy2(src,tmp);os.replace(tmp,dst);modified=True
   # Only NEW deployment files are installed; existing overlays/proxy stay byte-for-byte.
   for name in ('compose.v3.yaml','.env.v3','Caddyfile.v3.office'):
    dst=target/name
    if not dst.exists():
     src=source/(name+'.example' if name=='.env.v3' else name)
     if src.exists():shutil.copy2(src,dst);dst.chmod(0o600);copied.append({'path':name,'existed':False})
   report['phase']='migracion';write_report(backup/'INFORME.json',report)
   backend.migrate(inventory,target)
   report['phase']='comprobacion_datos_y_configuracion';write_report(backup/'INFORME.json',report)
   after=backend.snapshot(inventory,columns=before);verify_preserved(before,after)
   for name,want in private_before.items():
    if not (target/name).is_file() or digest(target/name)!=want:raise UpdateError('Configuración privada o red modificada inesperadamente: '+name)
   report['phase']='validacion_servicios';write_report(backup/'INFORME.json',report)
   backend.validate(inventory,target,old_running)
   report.update(phase='validacion_conexiones',preserved_original_rows=True,configuration_preserved=True,migrations=backend.migrations(inventory));write_report(backup/'INFORME.json',report)
   report['connections']=backend.connections(inventory)
   # Resume exactly the previous activation, not newly added public services.
   report['phase']='reanudacion_servicios';write_report(backup/'INFORME.json',report)
   backend.resume(inventory,old_running)
   if hasattr(backend,'validate_ports'):report['ports']=backend.validate_ports(inventory)
   report['pending_services']=inventory.get('previous_pending',{})
   report['operational_validation_complete']=bool(report.get('ports')) and all(x.get('state')=='verified' for x in report['ports'].values()) and not any(report['pending_services'].values())
   report.update(phase='completado',success=True,real_connections_tested=bool(report.get('connections',{}).get('live_checked')))
   target.joinpath('.v3').mkdir(exist_ok=True);write_report(target/'.v3/installed.json',{'version':VERSION,'run':run_id,'release_hash':digest(source/'V3_RELEASE.json'),'backup':str(backup),'updated':datetime.now(timezone.utc).isoformat(),'phase':release.get('phase')})
  except Exception as error:
   report['failed_phase']=report['phase']
   report.update(phase='fallo',error=type(error).__name__,message=str(error) if isinstance(error,UpdateError) else 'Fallo técnico; consulta el diagnóstico privado sin publicar secretos',success=False)
   if modified:
    try:
     # Code rollback only. Additive tables remain; never discard new records.
     with tempfile.TemporaryDirectory(dir=backup,prefix='rollback-') as directory:
      folder=Path(directory);decrypt_file(backup/'respaldo.ppbackup',folder/'payload.tar.gz',key);safe_extract(folder/'payload.tar.gz',folder/'payload');safe_extract(folder/'payload/previous-files.tar.gz',folder/'previous')
      for item in copied:
       dst=target/item['path'];old=folder/'previous'/item['path']
       if old.is_file():dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(old,dst)
       elif not item['existed'] and dst.is_file():dst.unlink()
      backend.rollback(inventory,old_running)
      verify_preserved(before,backend.snapshot(inventory,columns=before))
      report['code_rollback_verified']=True
    except Exception:report['code_rollback_verified']=False;report['manual_recovery_required']=True
   else:
    try:backend.resume(inventory,old_running);report['previous_services_resumed']=True
    except Exception:report['manual_recovery_required']=True
  write_report(backup/'INFORME.json',report)
  return report
