"""Diagnóstico opcional de SOLO LECTURA. Nunca imprime claves ni cuerpos de error."""
import json,os
from urllib.error import HTTPError,URLError
from urllib.parse import urlsplit
from .safe_http import json_request
from .server import load_env

def post(url,body,headers):
 configured=urlsplit(os.environ.get('ODOO_URL',''))
 if configured.scheme!='https' or configured.username or configured.password or configured.path not in ('','/') or configured.query or configured.fragment:raise ValueError('Origen Odoo no válido')
 return json_request(url,body,headers,hosts={configured.hostname})

def main():
 load_env();results={}
 if os.getenv('ODOO_API_KEY') and os.getenv('ODOO_URL'):
  try:
   url=os.environ['ODOO_URL'].rstrip('/')
   if not url.startswith('https://'):raise ValueError('Odoo requiere HTTPS')
   headers={'Authorization':'bearer '+os.environ['ODOO_API_KEY'],'X-Odoo-Database':os.getenv('ODOO_DB','patrimonice')}
   data=post(url+'/json/2/res.users/context_get',{},headers)
   results['odoo']={'ok':isinstance(data,dict),'allowed_company_ids':data.get('allowed_company_ids',[])}
  except HTTPError as e:results['odoo']={'ok':False,'http_status':e.code}
  except Exception:results['odoo']={'ok':False,'error':'No se pudo conectar; revisar URL, permisos y disponibilidad'}
 else:results['odoo']={'configured':False}
 if os.getenv('ASANA_TOKEN'):
  try:
   data=json_request('https://app.asana.com/api/1.0/users/me',headers={'Authorization':'Bearer '+os.environ['ASANA_TOKEN']},hosts={'app.asana.com'})
   results['asana']={'ok':bool(data.get('data',{}).get('gid'))}
  except HTTPError as e:results['asana']={'ok':False,'http_status':e.code}
  except Exception:results['asana']={'ok':False,'error':'Conexión no disponible'}
 else:results['asana']={'configured':False}
 results['meta']={'app_secret_configured':bool(os.getenv('META_APP_SECRET')),'verify_token_configured':bool(os.getenv('META_VERIFY_TOKEN')),'production_numbers_not_validated':True}
 results['aviso']='Solo lectura. No crea contactos, citas, tareas ni envíos.'
 print(json.dumps(results,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
