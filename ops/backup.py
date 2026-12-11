"""Consistent PostgreSQL dumps verified by isolated restore, encrypted at rest.
Credentials are environment-only; restore never overwrites a nonempty database.
"""
import argparse,hashlib,json,os,secrets,subprocess,tarfile,tempfile,shutil
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlsplit,unquote
import psycopg
from psycopg import sql
from cloud.backup_crypto import encrypt,decrypt

def pg_env(url):
 u=urlsplit(url)
 if u.scheme not in ('postgresql','postgres') or not u.hostname or not u.path.strip('/'):raise ValueError('URL PostgreSQL inválida')
 return {**os.environ,'PGHOST':u.hostname,'PGPORT':str(u.port or 5432),'PGDATABASE':unquote(u.path[1:]),'PGUSER':unquote(u.username or ''),'PGPASSWORD':unquote(u.password or ''),'PGSSLMODE':'prefer'}
def run(command,url,*args):
 r=subprocess.run([command,*map(str,args)],env=pg_env(url),capture_output=True,timeout=900)
 if r.returncode:raise RuntimeError('No se pudo completar '+command+'; revisar versión y permisos del cliente PostgreSQL')
 return r.stdout

def snapshot(c):
 c.execute("SET timezone='UTC'")
 result={}
 for (name,) in c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename").fetchall():
  # Names come from the server catalogue and are quoted, never client/model SQL.
  rows=c.execute(sql.SQL('SELECT row_to_json(t)::text FROM {} t').format(sql.Identifier(name)))
  hashes=sorted(hashlib.sha256(r[0].encode()).hexdigest() for r in rows)
  result[name]={'rows':len(hashes),'digest':hashlib.sha256(''.join(hashes).encode()).hexdigest()}
 return result

def verify_dump(url,dump,wanted):
 name='inmo_verify_'+secrets.token_hex(8);u=urlsplit(url);target=u._replace(path='/'+name).geturl()
 with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
 try:
  run('pg_restore',target,'--no-owner','--no-acl','--single-transaction','--exit-on-error','-d',pg_env(target)['PGDATABASE'],dump)
  with psycopg.connect(target) as c:
   if snapshot(c)!=wanted:raise ValueError('El respaldo no conserva las huellas de los registros')
 finally:
  with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(name)))

def create(folder=None):
 urls={k:os.environ[v] for k,v in [('commercial','COMMERCIAL_OWNER_URL'),('personal','PERSONAL_OWNER_URL')]}
 # Validate encryption before collecting any sensitive data.
 from cloud.backup_crypto import key
 key();root=Path(folder or os.getenv('BACKUP_DIR','/backups'));root.mkdir(parents=True,exist_ok=True);root.chmod(0o700)
 total=0
 for url in urls.values():
  with psycopg.connect(url) as c:total+=c.execute('SELECT pg_database_size(current_database())').fetchone()[0]
 if shutil.disk_usage(root).free<max(256*1024*1024,total*4):raise ValueError('Espacio insuficiente para copia y verificación; no se modifica el esquema')
 name=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(4);destination=root/(name+'.ppbackup')
 with tempfile.TemporaryDirectory(dir=root,prefix='private-') as d:
  work=Path(d);proof={}
  for group,url in urls.items():
   path=work/(group+'.dump')
   with psycopg.connect(url) as c:
    c.execute('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
    exported=c.execute('SELECT pg_export_snapshot()').fetchone()[0];proof[group]=snapshot(c)
    run('pg_dump',url,'--format=custom','--no-owner','--no-acl','--snapshot='+exported,'--file='+str(path))
   verify_dump(url,path,proof[group])
  config={k:v for k,v in os.environ.items() if k.startswith(('ODOO_','ASANA_','META_','TELEGRAM_','SMTP_','IMAP_','GMAIL_','HR_','AI_','PG_','CONNECTIONS_','MIGRATION_POLICY_')) or k in ('SESSION_SECRET','PANEL_PASSWORD','MFA_ENCRYPTION_KEY','INTEGRATION_MASTER_KEY','PUBLIC_ORIGIN','OFFICE_CIDRS')}
  (work/'configuration.private.json').write_text(json.dumps(config));(work/'records.json').write_text(json.dumps(proof,sort_keys=True));(work/'version.json').write_text(json.dumps({'version':'production-1.0','databases_verified_by_restore':True,'native_volume_backups_required':True}))
  manifest={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in work.iterdir()};(work/'SHA256.json').write_text(json.dumps(manifest))
  archive=work/'payload.tar'
  with tarfile.open(archive,'w') as t:
   for p in sorted(work.iterdir()):
    if p!=archive:t.add(p,arcname=p.name)
  encrypt(archive,destination);check=work/'decrypted.tar';decrypt(destination,check)
  if hashlib.sha256(check.read_bytes()).digest()!=hashlib.sha256(archive.read_bytes()).digest():raise ValueError('Respaldo cifrado no verificable')
 result={'ok':True,'archive':str(destination),'sha256':hashlib.sha256(destination.read_bytes()).hexdigest(),'databases_verified_by_restore':True,'native_volumes_verified':False}
 destination.with_suffix('.json').write_text(json.dumps(result,indent=2));return result

def restore(archive,group,url,confirmed=False):
 if not confirmed or group not in ('commercial','personal'):raise PermissionError('Confirma restauración en un destino vacío')
 with psycopg.connect(url) as c:
  if c.execute("SELECT count(*) FROM pg_tables WHERE schemaname='public'").fetchone()[0]:raise ValueError('Destino no vacío: no sobrescribir registros posteriores; restaurar aparte y conciliar')
 with tempfile.TemporaryDirectory() as d:
  work=Path(d);raw=work/'backup.tar';decrypt(archive,raw)
  with tarfile.open(raw) as t:
   members=t.getmembers()
   if any(not m.isfile() or Path(m.name).name!=m.name for m in members):raise ValueError('Respaldo contiene rutas no permitidas')
   t.extractall(work,filter='data')
  manifest=json.loads((work/'SHA256.json').read_text())
  for n,h in manifest.items():
   if Path(n).name!=n or hashlib.sha256((work/n).read_bytes()).hexdigest()!=h:raise ValueError('Integridad de respaldo incorrecta')
  dump=work/(group+'.dump');expected=json.loads((work/'records.json').read_text())[group]
  run('pg_restore',url,'--no-owner','--no-acl','--single-transaction','--exit-on-error','-d',pg_env(url)['PGDATABASE'],dump)
  with psycopg.connect(url) as c:
   if snapshot(c)!=expected:raise ValueError('Restauración no verificada; conservar origen y respaldos')
 return {'ok':True,'restored_to_empty_database':True,'source_untouched':True}

def main():
 p=argparse.ArgumentParser();sub=p.add_subparsers(dest='action',required=True);a=sub.add_parser('create');a.add_argument('--folder');r=sub.add_parser('restore');r.add_argument('archive');r.add_argument('--group',choices=['commercial','personal'],required=True);r.add_argument('--confirm-empty',action='store_true');args=p.parse_args()
 print(json.dumps(create(args.folder) if args.action=='create' else restore(args.archive,args.group,os.environ['RESTORE_DATABASE_URL'],args.confirm_empty)))
if __name__=='__main__':main()
