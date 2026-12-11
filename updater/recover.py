"""Restore prior code/images. Never resets historical PostgreSQL or volumes."""
import argparse,json,tempfile,shutil
from pathlib import Path
from .engine import protected,UpdateError,private_dir,decrypt_file,safe_extract,digest,write_report,lock
from .docker_backend import DockerBackend

def recover(backup,installation,confirmed=False):
 backup=Path(backup).resolve();target=Path(installation).resolve()
 if not confirmed:raise UpdateError('Confirma la reversión de código; no restaura datos antiguos sobre datos nuevos')
 report={'success':False,'database_replaced':False,'volumes_deleted':False}
 with lock(backup.parent/('recovery-'+__import__('hashlib').sha256(str(target).encode()).hexdigest()[:20]+'.lock')):
  with tempfile.TemporaryDirectory(dir=private_dir(backup),prefix='recover-') as d:
   folder=Path(d);decrypt_file(backup/'respaldo.ppbackup',folder/'payload.tar.gz',(backup/'recovery.key').read_text().strip());safe_extract(folder/'payload.tar.gz',folder/'payload');payload=folder/'payload'
   for name,want in json.loads((payload/'SHA256.json').read_text()).items():
    path=Path(name)
    if path.is_absolute() or '..' in path.parts or digest(payload/path)!=want:raise UpdateError('Respaldo no íntegro')
   old=json.loads((payload/'inventory.private.json').read_text());backend=DockerBackend(old['project']);current=backend.inspect(target);backend.preflight(current)
   if any(Path(p).resolve().parent!=target for g in old['groups'] for p in g['files']):raise UpdateError('La instalación no corresponde al respaldo seleccionado')
   backend.pause(current);safe_extract(payload/'previous-files.tar.gz',folder/'previous')
   for p in (folder/'previous').rglob('*'):
    if p.is_file():
     if protected(p.relative_to(folder/'previous')):continue
     dst=target/p.relative_to(folder/'previous')
     if dst.is_symlink() or any(x.is_symlink() for x in dst.parents):raise UpdateError('Ruta de recuperación enlazada no permitida')
     dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,dst)
   # Old image IDs must still exist; Docker failures remain explicit, never success.
   backend.groups=old['groups'];backend.rollback(old,old['running'])
   report.update(success=True,restored='previous_code_and_image_health_verified',database='current_preserved_not_restored',new_files='not_deleted',new_tables='additive_kept')
 write_report(backup/'RECUPERACION.json',report);return report

def main():
 p=argparse.ArgumentParser();p.add_argument('--backup',required=True);p.add_argument('--installation',required=True);p.add_argument('--confirm-code-rollback',action='store_true');a=p.parse_args()
 try:print(json.dumps(recover(a.backup,a.installation,a.confirm_code_rollback),ensure_ascii=False));return 0
 except Exception as e:print(json.dumps({'success':False,'error':str(e) if isinstance(e,UpdateError) else type(e).__name__,'manual_recovery_required':True}));return 1
if __name__=='__main__':raise SystemExit(main())
