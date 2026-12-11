"""Local operator only. Secret values go to Railway over stdin, never argv/logs.
No automatic invocation, no account creation, and no deployment is triggered.
"""
import argparse,json,subprocess,re
from pathlib import Path

def main():
 p=argparse.ArgumentParser();p.add_argument('file');p.add_argument('--confirm-project',required=True);a=p.parse_args()
 status=subprocess.run(['railway','status','--json'],capture_output=True,check=True,timeout=30)
 linked=json.loads(status.stdout)
 if (linked.get('id') or linked.get('project',{}).get('id'))!=a.confirm_project:raise ValueError('Proyecto Railway distinto del autorizado; no se cambia nada')
 values=json.loads(Path(a.file).read_text(encoding='utf-8-sig'))
 for service,variables in values.items():
  if not re.fullmatch(r'[A-Za-z0-9_-]+',service):raise ValueError('Servicio inválido')
  for key,value in variables.items():
   if not re.fullmatch(r'[A-Z][A-Z0-9_]*',key):raise ValueError('Variable inválida')
   cmd=['railway','variable','set',key,'--stdin','--skip-deploys','--service',service]
   r=subprocess.run(cmd,input=str(value).encode(),capture_output=True,timeout=60)
   if r.returncode:raise RuntimeError('No se guardó '+key+' en '+service+'; no publicar el diagnóstico con secretos')
  print('Variables actualizadas sin desplegar: '+service)
 print('Comprueba en Railway que el proyecto enlazado corresponde a '+a.confirm_project)
if __name__=='__main__':main()
