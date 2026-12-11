"""Encrypted export and conservative Linux staging; no automatic public deployment.

A staged migration imports ONLY into an empty destination. The Windows source is
never deleted, reconfigured, or stopped permanently by this tool.
"""
import argparse,base64,hashlib,json,os,secrets,shutil,tarfile,tempfile
from pathlib import Path
from .engine import UpdateError,private_dir,digest,archive_source,encrypt_file,decrypt_file,safe_extract,verify_preserved,write_report,lock
from .docker_backend import DockerBackend,run as docker,DBS

ROOT=Path(__file__).resolve().parents[1]

def export(installation,output):
 target=Path(installation).resolve();folder=private_dir(Path(output).resolve())
 if target==folder or target in folder.parents:raise UpdateError('Exporta fuera de la instalación')
 backend=DockerBackend();inventory=backend.inspect(target);backend.preflight(inventory);backend.check_space(target,folder,inventory)
 key=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode();keyfile=folder/'recovery.key'
 archive=folder/'migracion-v3.ppbackup'
 if archive.exists() or keyfile.exists():raise UpdateError('La carpeta contiene una exportación anterior; usa otra carpeta')
 with lock(folder/'export.lock'):
  try:
   backend.pause(inventory)
   with tempfile.TemporaryDirectory(dir=folder,prefix='private-') as d:
    work=Path(d);rows=backend.snapshot(inventory)
    if not backend.backup(inventory,work).get('restored_and_verified'):raise UpdateError('No se ha verificado el respaldo')
    names=[]
    for p in target.rglob('*'):
     rel=p.relative_to(target)
     if p.is_file() and not p.is_symlink() and not any(x in rel.parts for x in ('node_modules','.venv','venv','.git','__pycache__','data','var','backups','backups-local','backups-personal','.v3','.migration-private','.venv-updater')):names.append(str(rel))
    archive_source(target,work/'configuration-and-code.tar.gz',names)
    (work/'inventory.private.json').write_text(json.dumps(inventory));(work/'rows.private.json').write_text(json.dumps(rows))
    (work/'SHA256.json').write_text(json.dumps({p.name:digest(p) for p in work.iterdir() if p.is_file()}))
    archive_source(work,work/'payload.tar.gz',[p.name for p in work.iterdir() if p.is_file()])
    encrypt_file(work/'payload.tar.gz',archive,key);decrypt_file(archive,work/'verified.tar.gz',key)
    if digest(work/'payload.tar.gz')!=digest(work/'verified.tar.gz'):raise UpdateError('Exportación cifrada no íntegra')
   keyfile.write_text(key);keyfile.chmod(0o600)
  finally:backend.resume(inventory,inventory['running'])
 return {'success':True,'encrypted_archive':str(archive),'key_file':str(keyfile),'source_preserved':True,'public_deployment':False}

def rewrite_env(path,updates):
 lines=path.read_text(encoding='utf-8-sig').splitlines() if path.exists() else [];used=set();result=[]
 for line in lines:
  key=line.split('=',1)[0] if '=' in line and not line.lstrip().startswith('#') else None
  if key in updates:result.append(key+'='+updates[key]);used.add(key)
  else:result.append(line)
 result.extend(k+'='+v for k,v in updates.items() if k not in used);path.write_text('\n'.join(result)+'\n');path.chmod(0o600)

def stage(archive,keyfile,destination):
 target=Path(destination).resolve()
 if target.exists() and any(target.iterdir()):raise UpdateError('El destino Linux debe estar vacío; no se reemplaza una instalación')
 private_dir(target)
 with tempfile.TemporaryDirectory(dir=target,prefix='private-') as d:
  work=Path(d);decrypt_file(Path(archive),work/'payload.tar.gz',Path(keyfile).read_text().strip());safe_extract(work/'payload.tar.gz',work/'payload')
  bundle=work/'payload';sums=json.loads((bundle/'SHA256.json').read_text())
  for name,want in sums.items():
   if Path(name).name!=name or not (bundle/name).is_file() or digest(bundle/name)!=want:raise UpdateError('Integridad del paquete de migración incorrecta')
  safe_extract(bundle/'configuration-and-code.tar.gz',target/'source-export')
  # V3 code comes from this distribution. Config/overlays are copied separately.
  from .engine import manifest,protected
  release=manifest(ROOT)
  for name in release['files']:
   src=ROOT/name;dst=target/name;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dst)
  shutil.copy2(ROOT/'V3_RELEASE.json',target/'V3_RELEASE.json')
  old=target/'source-export'
  for p in old.rglob('*'):
   rel=p.relative_to(old)
   if p.is_file() and protected(rel):
    dst=target/rel;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,dst);dst.chmod(0o600)
  # Keep exported code/config encrypted in the original backup; don't duplicate it.
  shutil.rmtree(old)
  private=private_dir(target/'.migration-private')
  for p in bundle.iterdir():
   if p.name.endswith(('.dump','.tar','.json','.sql')):shutil.copy2(p,private/p.name);(private/p.name).chmod(0o600)
  rewrite_env(target/'.env.localdocker',{'DOCKER_PLATFORM':'linux/arm64'})
  rewrite_env(target/'.env.employee',{'HR_PLATFORM':'linux/arm64'}) if (target/'.env.employee').exists() else None
  # No callbacks or sends are activated by moving configuration to another host.
  rewrite_env(target/'.env.v3',{'V3_ENABLED':'true'})
  server=target/'.env.v3.server'
  rewrite_env(server,{'V3_PRIVATE_DOMAIN':'','V3_EMPLOYEE_DOMAIN':'','V3_WEBHOOK_DOMAIN':'','OFFICE_CIDRS':'127.0.0.1/32 ::1/128','V3_HR_NETWORK':'patrimonio-personal_hr-edge','HR_PUBLIC_ACCESS_AUTHORIZED':'false','HR_TRUSTED_PROXY_CIDRS':''})
  write_report(private/'STAGED.json',{'source_rows_available':True,'state':'staged_not_started','public_deployment':False,'messages_enabled':False,'requires_review':['DNS/HTTPS','office IP','ARM64 image manifests','empty destination restore','cutover from Windows','HR proxy CIDRs']})
 return {'success':True,'state':'staged_not_started','destination':str(target),'original_configuration_preserved_in_encrypted_export':True}

def restore_empty(destination,confirmed=False):
 if not confirmed:raise UpdateError('Requiere confirmación explícita de restauración en servidor nuevo')
 target=Path(destination).resolve();private=target/'.migration-private';inventory=json.loads((private/'inventory.private.json').read_text());before=json.loads((private/'rows.private.json').read_text())
 # Never import on top of any installation or existing named volume.
 names=[]
 for g in inventory['groups']:
  if docker(['docker','ps','-aq','--filter','label=com.docker.compose.project='+g['project']]).strip():raise UpdateError('Ya existen contenedores del proyecto; no se restaura encima')
  names.extend(m['Name'] for s in g['services'].values() for m in s['mounts'] if m.get('Type')=='volume')
 existing=set(docker(['docker','volume','ls','--format','{{.Name}}']).decode().split())
 if existing.intersection(names):raise UpdateError('Existen volúmenes con los nombres de origen; se detiene sin modificarlos')
 backend=DockerBackend(inventory['project']);backend.target=target
 groups=[]
 # Bind mounts referring to Windows must not be blindly reused on Linux.
 for original in inventory['groups']:
  hr='hr-db' in original['services'];g={'project':original['project'],'files':[str(target/('compose.employee.yaml' if hr else 'compose.local.yaml'))],'env':'.env.employee' if hr else '.env.localdocker','services':{}}
  cfg=json.loads(docker(backend.dc(g)+['config','--format','json']))
  dbname='hr-db' if hr else 'db'
  if cfg['services'][dbname].get('ports'):raise UpdateError('PostgreSQL no debe publicar puertos')
  docker(backend.dc(g)+['up','-d','--wait',dbname],timeout=300)
  cid=docker(backend.dc(g)+['ps','-q',dbname]).decode().strip()
  if int(backend.sql(cid,"SELECT count(*) FROM information_schema.tables WHERE table_schema='public'").strip())!=0:raise UpdateError('Base de destino no vacía; no se ha importado')
  dump=private/(hashlib.sha256((g['project']+dbname).encode()).hexdigest()[:12]+'.dump')
  docker(['docker','exec','-i',cid,'sh','-c','pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --exit-on-error --no-owner --no-privileges'],input_file=dump,timeout=1800)
  g['services'][dbname]={'id':cid};groups.append(g)
 backend.groups=groups;verify_preserved(before,backend.snapshot(inventory,columns=before))
 # Recover app journals/media/vault only; server HTTPS obtains fresh certificates.
 for archive in private.glob('volume-*.tar'):
  volume=archive.name[7:-4]
  if any(v in volume for v in ('tls','caddy')):continue
  if volume not in names:raise UpdateError('Volumen no inventariado')
  from .engine import validate_volume_archive
  validate_volume_archive(archive)
  docker(['docker','volume','create',volume])
  docker(['docker','run','--rm','-i','--network','none','--read-only','--cap-drop','ALL','--cap-add','CHOWN','--cap-add','FOWNER','--cap-add','DAC_OVERRIDE','-v',volume+':/restore','--entrypoint','tar','postgres:17-bookworm','-xf','-','-C','/restore'],input_file=archive,timeout=1800)
 # Only migrations; no receiver/sender/admin publicly started by this operation.
 for g in groups:
  migration='hr-migrate' if 'hr-db' in g['services'] else 'migrator'
  docker(backend.dc(g,v3=True)+['build',migration],timeout=1800)
  docker(backend.dc(g,v3=True)+['run','--rm','--no-deps',migration],timeout=900)
 verify_preserved(before,backend.snapshot(inventory,columns=before))
 write_report(private/'RESTORED.json',{'restored_verified':True,'services_started':['databases'],'public_deployment':False,'communications_started':False})
 return {'success':True,'state':'restored_private_databases_only','public_deployment':False}

def main():
 parser=argparse.ArgumentParser();subs=parser.add_subparsers(dest='action',required=True)
 p=subs.add_parser('export');p.add_argument('--installation',required=True);p.add_argument('--output',required=True)
 p=subs.add_parser('stage-linux');p.add_argument('--archive',required=True);p.add_argument('--key-file',required=True);p.add_argument('--destination',required=True)
 p=subs.add_parser('restore-empty');p.add_argument('--destination',required=True);p.add_argument('--confirm-empty-server',action='store_true')
 args=parser.parse_args()
 try:
  if args.action=='export':result=export(args.installation,args.output)
  elif args.action=='stage-linux':result=stage(args.archive,args.key_file,args.destination)
  else:result=restore_empty(args.destination,args.confirm_empty_server)
  print(json.dumps(result,ensure_ascii=False));return 0
 except Exception as e:
  print(json.dumps({'success':False,'error':str(e) if isinstance(e,UpdateError) else type(e).__name__,'source_unchanged':True,'automatic_retry_allowed':False},ensure_ascii=False));return 1
if __name__=='__main__':raise SystemExit(main())
