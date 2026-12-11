import argparse,json,sys
from pathlib import Path
from .engine import run,UpdateError
from .docker_backend import DockerBackend

def main():
 p=argparse.ArgumentParser(description='Actualizar Inmobiliaria Nube sin sustituir configuración privada');p.add_argument('--installation',required=True);p.add_argument('--apply',action='store_true');p.add_argument('--project',default='patrimonio-local');p.add_argument('--backup-directory');a=p.parse_args()
 try:
  result=run(Path(__file__).resolve().parents[1],Path(a.installation),DockerBackend(a.project),apply=a.apply,backup_root=a.backup_directory)
  print(json.dumps(result,ensure_ascii=False,indent=2));return 0 if result.get('success') or not a.apply and result.get('ready') else 1
 except UpdateError as error:print(json.dumps({'success':False,'error':str(error),'message':'No se ha declarado completada la actualización.'},ensure_ascii=False));return 1
 except Exception:print('{"success":false,"error":"Fallo técnico. Conserva el respaldo y revisa el informe privado."}');return 1
if __name__=='__main__':sys.exit(main())
