"""Optional isolated daily capture container. Reuses the existing report adapter."""
import json,os,shutil,subprocess,sys,time
from pathlib import Path
from datetime import datetime
from .core import MADRID
from .connections import config

def main():
 root=Path('/data/capture/app');source=Path(__file__).resolve().parent.parent/'local-reference'
 if not root.exists():shutil.copytree(source,root,ignore=shutil.ignore_patterns('__pycache__'))
 from .vault import read
 os.environ.update({k:v for k,v in read().items() if not os.getenv(k)})
 companies=config()['companies']
 company=int(os.getenv('CAPTACION_COMPANY_ID') or str(companies[0]))
 if company not in companies:raise ValueError('Compañía captación no autorizada')
 (root/'config.json').write_text(json.dumps({'company_id':company,'dry_run':False,'data_dir':'data'}))
 if not (root/'captacion/busquedas.json').exists():subprocess.run([sys.executable,'captacion/servicio.py','--preparar'],cwd=root,check=True,timeout=300)
 while True:
  day=datetime.now(MADRID).date().isoformat();marker=root/('completed-'+day)
  if not marker.exists():
   result=subprocess.run([sys.executable,'captacion/servicio.py'],cwd=root,timeout=14400)
   if result.returncode==0:marker.touch()
  time.sleep(3600)
if __name__=='__main__':main()
