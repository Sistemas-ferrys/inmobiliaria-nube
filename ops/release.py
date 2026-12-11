"""Manifest hashes and forbidden payload guard. No external actions."""
import argparse,hashlib,json
from pathlib import Path,PurePosixPath,PureWindowsPath

def verify(root,runtime=False):
 root=Path(root);m=json.loads((root/'RELEASE.json').read_text());names=set()
 for n,h in m['files'].items():
  if runtime and n not in m['runtime_files']:continue
  p=PurePosixPath(n)
  if p.is_absolute() or '..' in p.parts or '\\' in n or PureWindowsPath(n).drive or n.casefold() in names:raise ValueError('Ruta de versión inválida')
  names.add(n.casefold());path=root/n
  if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=h:raise ValueError('Archivo no íntegro: '+n)
  if p.name.startswith('.env') and not p.name.endswith('.example') or p.suffix in ('.dump','.key','.pem','.sqlite','.log'):raise ValueError('Contenido privado no distribuible')
 return {'ok':True,'version':m['version'],'files':len(m['files'])}
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('root',nargs='?',default='.');a=p.parse_args();print(json.dumps(verify(a.root)))
