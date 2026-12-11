"""One image, explicit Railway service kinds; no dependency on a Windows computer."""
import os
from .config import defaults,materialize_config,KINDS

def main():
 if hasattr(os,'geteuid') and os.geteuid()==0:raise RuntimeError('El proceso debe ejecutarse sin privilegios; utiliza el ENTRYPOINT de la imagen')
 from ops.release import verify
 from pathlib import Path
 verify(Path(__file__).resolve().parents[1],runtime=True)
 defaults();kind=os.environ['SERVICE_KIND']
 if kind not in KINDS:raise ValueError('SERVICE_KIND inválido')
 if kind=='maintenance':
  from .maintenance import main as maintenance
  return maintenance()
 if kind=='migrate':
  from .migrate import main as migrate
  return migrate()
 if kind=='backup':
  from ops.backup import main as backup
  return backup()
 from ops.seed import restore
 restore(os.environ['DATA_DIR'])
 materialize_config()
 from .schema_check import check
 check()
 port=int(os.getenv('PORT','8080'))
 if not 1024<=port<=65535:raise ValueError('Puerto no permitido')
 if kind in ('admin','personal','personal-admin','ingress'):
  os.execvp('gunicorn',['gunicorn','--bind',f'[::]:{port}','--workers','1','--threads','4','--timeout','45','--graceful-timeout','30','--access-logfile','/dev/null','--error-logfile','-','deploy.web:create_app()'])
 else:
  from .supervisor import main as worker
  worker(kind,port)
if __name__=='__main__':main()
