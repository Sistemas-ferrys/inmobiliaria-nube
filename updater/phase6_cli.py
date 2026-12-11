"""One read-only diagnostic or explicit local update. No live installation at build time."""
import argparse,json,os
from pathlib import Path
from datetime import datetime,timezone
from .engine import run,manifest,UpdateError,write_report
from .final_backend import FinalBackend

def discover(project='patrimonio-local'):
 from .docker_backend import run as docker
 ids=docker(['docker','ps','-aq','--filter','label=com.docker.compose.project='+project]).decode().split()
 if not ids:raise UpdateError('No se identifica el proyecto Docker. Indica -Ruta y -Proyecto; no se creará otra instalación')
 items=json.loads(docker(['docker','inspect',*ids]).decode('utf-8-sig'))
 roots={x['Config']['Labels'].get('com.docker.compose.project.working_dir') for x in items}
 if len(roots)!=1 or not next(iter(roots)):raise UpdateError('Etiquetas de instalación ambiguas; no se modifica nada')
 return Path(next(iter(roots))).resolve()

def check(root,source,project,integrations=False):
 backend=FinalBackend(project,integrations=integrations);backend.changed_files=set(manifest(source)['files']);backend.phase6=True
 inventory=backend.inspect(root);backend.preflight(inventory)
 rows=backend.snapshot(inventory)
 result={'ok':True,'mode':'read_only','checked_at':datetime.now(timezone.utc).isoformat(),'installation':str(root),'projects':inventory['safe_services'],'affected_services':inventory['affected_services'],'previous_pending':inventory['previous_pending'],'records':{db:{t:len(e['rows']) for t,e in tables.items()} for db,tables in rows.items()},'ports':backend.validate_ports(inventory),'integrations':backend.connections(inventory),'provider_messages_sent':False,'external_records_written':False}
 result['integration_issues']=[]
 def inspect_checks(value,path=''):
  if isinstance(value,dict):
   if value.get('state') in ('review','blocked','failed','pending'):result['integration_issues'].append(path or 'integrations')
   if value.get('configured_model_available') is False:result['integration_issues'].append(path+':model_missing')
   if value.get('expected_companies_missing'):result['integration_issues'].append(path+':companies_missing')
   for key,item in value.items():inspect_checks(item,path+'/'+str(key))
  elif isinstance(value,list):
   for item in value:inspect_checks(item,path)
 if integrations:inspect_checks(result['integrations'])
 result['ready']=all(p['state']=='verified' for p in result['ports'].values()) and not any(inventory['previous_pending'].values()) and not result['integration_issues']
 return result

def main():
 p=argparse.ArgumentParser();p.add_argument('action',choices=['locate','plan','install','verify']);p.add_argument('--installation');p.add_argument('--project',default='patrimonio-local');p.add_argument('--integrations',action='store_true');p.add_argument('--report');p.add_argument('--backup-directory');a=p.parse_args()
 try:
  root=Path(a.installation).resolve() if a.installation else discover(a.project);source=Path(__file__).resolve().parents[1]
  if a.action=='locate':result={'installation':str(root),'project':a.project}
  elif a.action in ('plan','install'):result=run(source,root,FinalBackend(a.project,integrations=a.integrations),apply=a.action=='install',backup_root=a.backup_directory)
  else:result=check(root,source,a.project,a.integrations)
  if a.report:write_report(Path(a.report),result)
  print(json.dumps(result,ensure_ascii=True,indent=2));return 0 if result.get('success') or result.get('ok') or result.get('ready') or a.action=='locate' else 1
 except Exception as e:
  result={'ok':False,'success':False,'error':str(e) if isinstance(e,UpdateError) else type(e).__name__,'no_success_claimed':True}
  if a.report:write_report(Path(a.report),result)
  print(json.dumps(result,ensure_ascii=True));return 1
if __name__=='__main__':raise SystemExit(main())
