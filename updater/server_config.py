"""Configure NEW server routing only; preserves every integration credential."""
import argparse,ipaddress,re,json
from pathlib import Path
from .transfer import rewrite_env
from .engine import UpdateError

def configure(root,private_domain,employee_domain,webhook_domain,office_cidrs,hr_proxy_cidrs=''):
 root=Path(root).resolve();domains=(private_domain,employee_domain,webhook_domain)
 if len(set(domains))!=3 or any(not re.fullmatch(r'(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}',x) for x in domains):raise UpdateError('Tres subdominios DNS distintos, sin rutas ni comodines, requeridos')
 networks=[ipaddress.ip_network(x,strict=False) for x in office_cidrs.split()]
 if not networks or any(n.prefixlen<(24 if n.version==4 else 64) for n in networks):raise UpdateError('Usa la IP exacta de la oficina (/32 o /128), o una red privada pequeña. Se rechaza permitir todo Internet')
 if hr_proxy_cidrs:
  for item in hr_proxy_cidrs.split(','):
   n=ipaddress.ip_network(item.strip(),strict=False)
   if not n.is_private or n.prefixlen<(16 if n.version==4 else 64):raise UpdateError('La red del proxy de empleados debe ser privada y concreta')
 # Rewrite only host-specific URL metadata; integration credentials stay untouched.
 for name in ('connections.local.cloud.json','connections.local.private.json'):
  file=root/name
  if file.is_file():
   config=json.loads(file.read_text(encoding='utf-8-sig'));config['public_url']='https://'+private_domain
   file.write_text(json.dumps(config,ensure_ascii=False,indent=2)+'\n');file.chmod(0o600)
 if (root/'.env.localdocker').is_file():rewrite_env(root/'.env.localdocker',{'APP_DOMAIN':private_domain})
 hr_network='patrimonio-personal_hr-edge'
 inventory=root/'.migration-private/inventory.private.json'
 if inventory.is_file():
  groups=json.loads(inventory.read_text()).get('groups',[])
  hr=[g for g in groups if 'hr-db' in g.get('services',{})]
  if len(hr)==1:hr_network=hr[0]['project']+'_hr-edge'
 path=root/'.env.v3.server'
 rewrite_env(path,{'V3_PRIVATE_DOMAIN':private_domain,'V3_EMPLOYEE_DOMAIN':employee_domain,'V3_WEBHOOK_DOMAIN':webhook_domain,'OFFICE_CIDRS':' '.join(str(x) for x in networks),'V3_HR_NETWORK':hr_network,'HR_PUBLIC_ACCESS_AUTHORIZED':'false','HR_TRUSTED_PROXY_CIDRS':hr_proxy_cidrs})
 return {'configured':True,'file':str(path),'public_deployment':False,'employee_public_access_authorized':False}

def main():
 p=argparse.ArgumentParser();p.add_argument('--root',default='.');p.add_argument('--private-domain',required=True);p.add_argument('--employee-domain',required=True);p.add_argument('--webhook-domain',required=True);p.add_argument('--office-cidrs',required=True);p.add_argument('--hr-proxy-cidrs',default='');a=p.parse_args()
 try:print(json.dumps(configure(a.root,a.private_domain,a.employee_domain,a.webhook_domain,a.office_cidrs,a.hr_proxy_cidrs),ensure_ascii=False));return 0
 except Exception as e:print(json.dumps({'configured':False,'error':str(e) if isinstance(e,UpdateError) else 'Configuración no válida'}));return 1
if __name__=='__main__':raise SystemExit(main())
