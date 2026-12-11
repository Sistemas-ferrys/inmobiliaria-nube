"""Reproducible distribution builder; never packages a configured installation.

Usage: python scripts/build_v3_release.py --output /safe/destination.zip
Optionally pass --baseline PATH repeatedly for audited code compatibility hashes.
"""
import argparse,hashlib,json,os,re,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
IGNORE={'node_modules','venv','.venv','.venv-updater','.git','__pycache__','.pytest_cache','data','var','backups','backups-local','backups-personal','backups-auditada','.migration-private','.v3','source-export','Respaldos_Inmobiliaria_Nube'}
PRIVATE_SUFFIX=('.pyc','.sqlite','.sqlite3','.db','.log','.eml','.enc','.key','.pem','.ppbackup')

def include(path):
 rel=path.relative_to(ROOT);name=path.name
 if not path.is_file() or path.is_symlink() or any(x in IGNORE for x in rel.parts):return False
 if name=='V3_RELEASE.json' or name.endswith(PRIVATE_SUFFIX) or name.endswith('.zip') and rel.as_posix()!='tests/fixtures/v2_reference.zip':return False
 if name.startswith('.env') and not name.endswith('.example'):return False
 if name.startswith('connections') and name.endswith('.json'):return False
 if '.private.' in name and not name.endswith('.example'):return False
 return True

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);parser.add_argument('--baseline',action='append',default=[]);args=parser.parse_args()
 paths=sorted((p for p in ROOT.rglob('*') if include(p)),key=lambda p:p.relative_to(ROOT).as_posix())
 files={p.relative_to(ROOT).as_posix():sha(p) for p in paths};baselines={}
 from sys import path as syspath
 syspath.insert(0,str(ROOT))
 from updater.engine import protected
 for base in args.baseline:
  base=Path(base)
  for name in files:
   if protected(name):continue
   old=base/name
   if old.is_file() and not old.is_symlink():baselines.setdefault(name,set()).add(sha(old))
 release={'version':'3.0.0','built':'2026-11-30','status':'candidate-tested-representative-upgrade-final-user-Docker-validation-pending','original_release_sha256':'e7034a227c20d596ae8d633731b5a89b8bc41f76a8444a757b07a2796a41af94','files':files,'compatible_baselines':{k:sorted(v) for k,v in baselines.items()}}
 (ROOT/'V3_RELEASE.json').write_text(json.dumps(release,ensure_ascii=True,indent=2)+'\n',encoding='utf-8')
 output=Path(args.output).resolve()
 if ROOT in output.parents:raise SystemExit('El ZIP debe quedar fuera del árbol de origen')
 output.parent.mkdir(parents=True,exist_ok=True)
 with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
  for p in [*paths,ROOT/'V3_RELEASE.json']:
   rel='Inmobiliaria_Nube/'+p.relative_to(ROOT).as_posix();info=zipfile.ZipInfo(rel,date_time=(2026,11,30,12,0,0));info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=(0o100755 if p.suffix=='.sh' else 0o100644)<<16;z.writestr(info,p.read_bytes())
 print(json.dumps({'zip':str(output),'files':len(paths)+1,'bytes':output.stat().st_size,'sha256':sha(output),'production_certified':False}))
if __name__=='__main__':main()
