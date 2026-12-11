"""Coherent recovery: old code/images, CURRENT data; old data only in isolation."""
import argparse,json,os,secrets,shutil,tempfile,hashlib,time
from pathlib import Path
from contextlib import contextmanager
from .engine import UpdateError,private_dir,digest,decrypt_file,encrypt_file,archive_source,safe_extract,write_report,verify_preserved,protected,lock,relative_path,deployment_lock
from .final_backend import FinalBackend
from .docker_backend import run,DBS

@contextmanager
def payload(backup):
 backup=Path(backup).resolve()
 with tempfile.TemporaryDirectory(dir=private_dir(backup),prefix='recovery-private-') as d:
  root=Path(d);decrypt_file(backup/'respaldo.ppbackup',root/'payload.tar.gz',(backup/'recovery.key').read_text(encoding='ascii').strip());safe_extract(root/'payload.tar.gz',root/'payload');p=root/'payload'
  for name,want in json.loads((p/'SHA256.json').read_text(encoding='utf-8')).items():
   relative=relative_path(name)
   if digest(p/relative)!=want:raise UpdateError('Copia no íntegra')
  yield p

def load_images(p,inventory):
 images=sorted({s['image'] for g in inventory['groups'] for s in g['services'].values()})
 missing=False
 for image in images:
  try:run(['docker','image','inspect',image])
  except UpdateError:missing=True
 if missing:
  if not (p/'images.tar').is_file():raise UpdateError('No están disponibles las imágenes originales ni su archivo; no se improvisa una versión')
  run(['docker','image','load','-i',str(p/'images.tar')],timeout=3600)
  for image in images:run(['docker','image','inspect',image])

def same_data(old,current):
 try:verify_preserved(old,current);verify_preserved(current,old);return True
 except UpdateError:return False

def current_backup(backend,inventory,target,folder):
 folder=private_dir(folder);key=__import__('base64').urlsafe_b64encode(secrets.token_bytes(32)).decode();(folder/'recovery.key').write_text(key,encoding='ascii')
 with tempfile.TemporaryDirectory(dir=folder,prefix='current-private-') as d:
  root=Path(d);before=backend.snapshot(inventory);metadata=backend.backup(inventory,root)
  if metadata.get('restored_and_verified') is not True:raise UpdateError('No se pudo respaldar el estado actual antes de recuperar')
  files=[]
  for file in target.rglob('*'):
   rel=file.relative_to(target)
   if file.is_file() and not file.is_symlink() and not any(x in rel.parts for x in ('node_modules','.git','__pycache__','.pytest_cache','venv','.venv','data','var','.migration-private','backups','backups-local','backups-personal')):files.append(str(rel))
  archive_source(target,root/'previous-files.tar.gz',files)
  (root/'rows.private.json').write_text(json.dumps(before));(root/'inventory.private.json').write_text(json.dumps(inventory))
  sums={f.name:digest(f) for f in root.iterdir() if f.is_file()};(root/'SHA256.json').write_text(json.dumps(sums))
  archive_source(root,root/'payload.tar.gz',[f.name for f in root.iterdir() if f.is_file()]);encrypt_file(root/'payload.tar.gz',folder/'respaldo.ppbackup',key);decrypt_file(folder/'respaldo.ppbackup',root/'verified.tar.gz',key)
  if digest(root/'payload.tar.gz')!=digest(root/'verified.tar.gz'):raise UpdateError('La copia de seguridad actual no verifica')
 return before

def recover(backup,target,mode='code',configuration=False):
 backup=Path(backup).resolve();target=Path(target).resolve()
 if backup==target or target in backup.parents:raise UpdateError('El respaldo debe estar fuera de la instalación')
 with lock(deployment_lock(target)):
  with payload(backup) as p:
   old=json.loads((p/'inventory.private.json').read_text());original=json.loads((p/'rows.private.json').read_text());load_images(p,old)
   if mode=='isolated':return restore_isolated(p,old,original,backup)
   backend=FinalBackend(old['project']);backend.changed_files=set();current=backend.inspect(target);backend.preflight(current)
   if any(target not in Path(f).resolve().parents for g in old['groups'] for f in g['files']):raise UpdateError('El respaldo corresponde a otra carpeta')
   code=p/'previous';safe_extract(p/'previous-files.tar.gz',code)
   differences=[]
   for file in code.rglob('*'):
    if file.is_file() and protected(file.relative_to(code)):
     live=target/file.relative_to(code)
     if not live.is_file() or digest(live)!=digest(file):differences.append(file.relative_to(code).as_posix())
   if configuration and differences:raise UpdateError('La configuración cambió desde el respaldo; se requiere conciliación. No se reemplaza: '+', '.join(differences[:12]))
   save=backup.parent/('antes-restaurar-'+secrets.token_hex(8));backend.check_space(target,private_dir(save),current)
   backend.pause(current)
   changed=False
   try:
    now=current_backup(backend,current,target,save)
    for file in code.rglob('*'):
     if not file.is_file() or protected(file.relative_to(code)):continue
     out=target/file.relative_to(code)
     if any(x.is_symlink() or getattr(x,'is_junction',lambda:False)() for x in (out,*out.parents)):raise UpdateError('Ruta enlazada no restaurable')
     out.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(file,out);changed=True
    backend.groups=old['groups'];backend.rollback(old,old['running'])
    # The current database is retained even when new data exists.
    after=backend.snapshot(old,columns=now);verify_preserved(now,after)
    result={'success':True,'mode':'code','current_data_preserved':True,'new_data_since_backup':not same_data(original,now),'production_database_replaced':False,'configuration_changed_since_backup':differences,'current_configuration_preserved':True,'before_recovery_backup':str(save)}
   except Exception:
    # No old DB import is attempted on recovery failure.
    if not changed:
     try:backend.resume(current,current['running'])
     except Exception:pass
    write_report(backup/'RECUPERACION_FASE6.json',{'success':False,'manual_recovery_required':True,'before_recovery_backup':str(save),'production_database_replaced':False});raise
   write_report(backup/'RECUPERACION_FASE6.json',result);return result

def restore_isolated(p,inventory,original,backup):
 backend=FinalBackend(inventory['project']);backend.groups=[];created=[];project='fase6-recuperacion-'+secrets.token_hex(6)
 for group in inventory['groups']:
  g={'project':group['project'],'services':{}}
  for name,spec in group['services'].items():
   if name not in DBS:continue
   tag=hashlib.sha256((group['project']+name).encode()).hexdigest()[:12];env=dict(x.split('=',1) for x in spec['environment'] if '=' in x)
   values={k:env[k] for k in ('POSTGRES_USER','POSTGRES_PASSWORD','POSTGRES_DB') if k in env}
   if 'PGDATA' in env:values['PGDATA']=env['PGDATA']
   if len(values)<3 or any('\n' in v or '\r' in v for v in values.values()):raise UpdateError('Entorno PostgreSQL no restaurable por este asistente')
   filename=p/('isolated-'+tag+'.env');filename.write_text('\n'.join(k+'='+v for k,v in values.items())+'\n');filename.chmod(0o600)
   mounts=[m for m in spec['mounts'] if m.get('Type')=='volume' and m.get('Destination') in ('/var/lib/postgresql/data','/var/lib/postgresql')]
   if len(mounts)!=1:raise UpdateError('Montaje PostgreSQL ambiguo')
   volume=project+'-'+tag;container=volume
   run(['docker','volume','create',volume])
   run(['docker','run','-d','--name',container,'--network','none','--env-file',str(filename),'--mount','type=volume,source='+volume+',target='+mounts[0]['Destination'],'--label','inmobiliaria.phase6.recovery='+project,spec['image']])
   created.append({'container':container,'volume':volume})
   for attempt in range(30):
    try:run(['docker','exec',container,'sh','-c','pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"']);break
    except UpdateError:time.sleep(1)
   else:raise UpdateError('La base aislada no arrancó; no se ha tocado producción')
   run(['docker','exec','-i',container,'sh','-c','pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --exit-on-error --no-owner --no-privileges'],input_file=p/(tag+'.dump'),timeout=1800)
   g['services'][name]={'id':container}
  backend.groups.append(g)
 restored=backend.snapshot(inventory,columns=original);verify_preserved(original,restored);verify_preserved(restored,original)
 result={'success':True,'mode':'isolated','restored_and_verified':True,'production_database_replaced':False,'new_data_overwritten':False,'created':created,'network':'none','public_ports':False,'next':'Conciliar datos y autorizar explícitamente el cambio; no activar emisores duplicados'}
 write_report(backup/'RECUPERACION_AISLADA_FASE6.json',result);return result

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--backup',required=True);parser.add_argument('--installation',required=True);parser.add_argument('--mode',choices=['code','isolated'],default='code');parser.add_argument('--configuration',action='store_true');parser.add_argument('--confirm',action='store_true');a=parser.parse_args()
 try:
  if not a.confirm:raise UpdateError('Confirmación de recuperación requerida')
  print(json.dumps(recover(a.backup,a.installation,a.mode,a.configuration),ensure_ascii=True,indent=2));return 0
 except Exception as e:print(json.dumps({'success':False,'error':str(e) if isinstance(e,UpdateError) else type(e).__name__,'production_database_replaced':False,'manual_recovery_required':True}));return 1
if __name__=='__main__':raise SystemExit(main())
