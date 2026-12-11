"""Repackage existing auxiliary volumes without exposing private connector keys
in the HTTP service. Original ciphertext remains in the encrypted source export.
"""
import json,os,tempfile,tarfile
from pathlib import Path
from cryptography.fernet import Fernet
from cloud.deployment import forbidden
from cloud.backup_crypto import encrypt
from updater.engine import safe_extract

def prepare(bundle,inventory,envs,folder):
 roots={};vaults={};variables={};all_secrets={}
 with tempfile.TemporaryDirectory() as d:
  temp=Path(d)
  for group in inventory['groups']:
   for name,target in (('admin','comercial'),('private-worker','procesos')):
    spec=group['services'].get(name)
    if not spec:continue
    for mount in spec.get('mounts',[]):
     if mount.get('Type')!='volume' or mount.get('Destination') not in ('/data','/private'):continue
     if target in roots:raise ValueError('Múltiples volúmenes del mismo servicio; requiere conciliación')
     archive=bundle/('volume-'+mount['Name']+'.tar')
     if not archive.is_file():raise ValueError('Falta volumen auxiliar imprescindible del origen')
     root=temp/target;safe_extract(archive,root);roots[target]=root
     vault=root/'secrets.enc'
     if vault.exists():
      master=envs.get(name,{}).get('INTEGRATION_MASTER_KEY')
      if not master:raise ValueError('No se puede descifrar la bóveda conservada sin su clave original')
      vaults[target]=json.loads(Fernet(master.encode()).decrypt(vault.read_bytes()))
      all_secrets.update(vaults[target])
  # The worker must retain private values that used to reside on the web process.
  public=vaults.get('comercial',{})
  excluded=lambda n:forbidden(n) or n.startswith(('IMAP_','SMTP_','TELEGRAM_','META_TOKEN_','PORTAL_IMAP_'))
  public_clean={k:v for k,v in public.items() if not excluded(k)}
  private={**{k:v for k,v in public.items() if excluded(k)},**vaults.get('procesos',{})}
  if private and 'procesos' not in roots:raise ValueError('Falta el volumen privado para trasladar la bóveda')
  for name,values,source in (('comercial',public_clean,'admin'),('procesos',private,'private-worker')):
   if name not in roots:continue
   root=roots[name];master=envs.get(source,{}).get('INTEGRATION_MASTER_KEY')
   if values:
    if not master:raise ValueError('No se sustituye ni inventa la clave de una bóveda existente')
    p=root/'secrets.enc';p.write_bytes(Fernet(master.encode()).encrypt(json.dumps(values).encode()));p.chmod(0o600)
   elif (root/'secrets.enc').exists():(root/'secrets.enc').unlink()
   payload=temp/(name+'.tar')
   with tarfile.open(payload,'w') as t:
    for child in sorted(root.iterdir()):t.add(child,arcname=child.name)
   key=Fernet.generate_key().decode();old=os.environ.get('BACKUP_KEY');os.environ['BACKUP_KEY']=key
   try:encrypt(payload,folder/(name+'-seed.ppbackup'))
   finally:
    if old is None:os.environ.pop('BACKUP_KEY',None)
    else:os.environ['BACKUP_KEY']=old
   variables[name]={'SEED_RESTORE_KEY':key,'SEED_RESTORE_AUTHORIZED':'true'}
 return variables,all_secrets
