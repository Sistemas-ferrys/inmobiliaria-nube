"""One-time volume restoration from authenticated encryption, only to empty volumes."""
import hashlib,json,os,tempfile
from pathlib import Path
from cloud.backup_crypto import decrypt
from updater.engine import safe_extract

def restore(root):
 root=Path(root);source=root/'seed.ppbackup';marker=root/'.seed-restored.json'
 if not source.exists():return False
 h=hashlib.sha256(source.read_bytes()).hexdigest()
 if marker.exists():
  if json.loads(marker.read_text())['sha256']!=h:raise ValueError('Volumen ya restaurado desde otro paquete')
  return False
 if os.getenv('SEED_RESTORE_AUTHORIZED','false')!='true':raise PermissionError('Restauración de volumen no autorizada')
 if any(p.name!='seed.ppbackup' for p in root.iterdir()):raise ValueError('Volumen no vacío: no sustituir archivos nuevos')
 previous=os.environ.get('BACKUP_KEY');os.environ['BACKUP_KEY']=os.environ['SEED_RESTORE_KEY']
 try:
  with tempfile.TemporaryDirectory() as d:
   tar=Path(d)/'data.tar';decrypt(source,tar);safe_extract(tar,root)
 finally:
  if previous is None:os.environ.pop('BACKUP_KEY',None)
  else:os.environ['BACKUP_KEY']=previous
 marker.write_text(json.dumps({'sha256':h}));marker.chmod(0o600);return True
