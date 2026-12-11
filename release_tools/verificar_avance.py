"""Read-only package verifier. Does not authorize installation or import code."""
import argparse,hashlib,json,stat,zipfile
from pathlib import PurePosixPath,PureWindowsPath

def verify(path):
 with zipfile.ZipFile(path) as z:
  entries=z.infolist();names=[]
  for e in entries:
   name=e.filename;p=PurePosixPath(name)
   if p.is_absolute() or PureWindowsPath(name).drive or '..' in p.parts or '\\' in name or ':' in name or str(p)!=name or e.is_dir() or stat.S_ISLNK(e.external_attr>>16):raise ValueError('Ruta insegura')
   names.append(name)
  if len({n.casefold() for n in names})!=len(names):raise ValueError('Entradas duplicadas')
  m=json.loads(z.read('CHECKPOINT_SHA256.json'))
  if set(names)!=set(m['files'])|{'CHECKPOINT_SHA256.json'}:raise ValueError('Paquete incompleto o con archivos ajenos')
  for name,h in m['files'].items():
   if hashlib.sha256(z.read(name)).hexdigest()!=h:raise ValueError('Archivo alterado: '+name)
  if m['installable'] or m['production_ready']:raise ValueError('Este verificador solo admite avances no instalables')
  return {'ok':True,'files':len(m['files']),'installable':False,'production_ready':False}
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('zip');a=p.parse_args();print(json.dumps(verify(a.zip)))
