"""Railway-only final adapter gates; UI toggles never grant these permissions."""
import os
from urllib.parse import urlsplit
READ={'search','search_read','read','fields_get','search_count','context_get','get_param','get_allocation_data_request'}
def writes():
 if os.getenv('EXTERNAL_WRITES_ENABLED','false')!='true':raise PermissionError('Escrituras externas no autorizadas')
def sends():
 if os.getenv('SEND_ENABLED','false')!='true':raise PermissionError('Envíos externos no autorizados')
def guard_http(url,data=None,method=None):
 if os.getenv('DEPLOYMENT_ENV')!='railway':return
 if os.getenv('EXTERNAL_ACTIONS_AUTHORIZED','false')!='true':raise PermissionError('Integración externa no autorizada')
 u=urlsplit(url);verb=method or ('POST' if data is not None else 'GET');host=u.hostname or '';path=u.path
 if verb in ('GET','HEAD'):return
 if '/json/2/' in path:
  if path.rsplit('/',1)[-1] not in READ:writes()
 elif host=='generativelanguage.googleapis.com':
  if os.getenv('ALLOW_PAID_AI','false')!='true':raise PermissionError('Gemini necesita autorización de coste')
 elif host=='oauth2.googleapis.com' and path=='/token':return
 elif host=='api.telegram.org':
  if not path.rsplit('/',1)[-1].startswith('get'):sends()
 elif host=='graph.facebook.com' or host=='gmail.googleapis.com' and path.endswith('/send'):sends()
 elif host=='discord.com':sends()
 else:writes()
