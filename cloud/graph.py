"""Microsoft Graph delegated OAuth, refresh token encrypted, read-only files."""
import hashlib,base64,json,secrets,time,re,os
from urllib.parse import urlencode,quote,urlsplit
from .safe_http import request_bytes,json_body
from .connections import config,secret
from .vault import get,put

def tenant():
    t=get('ONEDRIVE_TENANT_ID') or 'common'
    if not re.fullmatch(r'(common|consumers|organizations|[a-fA-F0-9-]{36})',t):raise ValueError('Tenant Microsoft inválido')
    return t
def redirect_uri():return config()['public_url'].rstrip('/')+'/oauth/microsoft/callback'
def authorize(session):
    state=secrets.token_urlsafe(32);verifier=secrets.token_urlsafe(64);session['ms_oauth']={'state':state,'verifier':verifier,'created':time.time()}
    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    return 'https://login.microsoftonline.com/'+tenant()+'/oauth2/v2.0/authorize?'+urlencode({'client_id':secret('ONEDRIVE_CLIENT_ID'),'response_type':'code','redirect_uri':redirect_uri(),'response_mode':'query','scope':'offline_access Files.Read','state':state,'code_challenge':challenge,'code_challenge_method':'S256'})
def token(data):
    data={**data,'client_id':secret('ONEDRIVE_CLIENT_ID')}
    if get('ONEDRIVE_CLIENT_SECRET'):data['client_secret']=get('ONEDRIVE_CLIENT_SECRET')
    r=request_bytes('https://login.microsoftonline.com/'+tenant()+'/oauth2/v2.0/token',urlencode(data).encode(),{'Content-Type':'application/x-www-form-urlencoded'},hosts={'login.microsoftonline.com'})
    if r.status!=200:raise ValueError('Autorización Microsoft rechazada; revisar aplicación y permisos')
    result=json_body(r)
    if result.get('refresh_token'):put('ONEDRIVE_REFRESH_TOKEN',result['refresh_token'])
    put('ONEDRIVE_ACCESS_TOKEN',result['access_token']);put('ONEDRIVE_EXPIRES',str(time.time()+int(result.get('expires_in',3600))-90))
    return result['access_token']
def callback(session,state,code):
    saved=session.pop('ms_oauth',{})
    if not saved or time.time()-saved['created']>600 or not secrets.compare_digest(saved['state'],state):raise ValueError('Sesión OAuth caducada o inválida')
    token({'grant_type':'authorization_code','code':code,'redirect_uri':redirect_uri(),'code_verifier':saved['verifier']})
def access():
    if float(get('ONEDRIVE_EXPIRES') or 0)>time.time():return secret('ONEDRIVE_ACCESS_TOKEN')
    return token({'grant_type':'refresh_token','refresh_token':secret('ONEDRIVE_REFRESH_TOKEN'),'scope':'offline_access Files.Read'})
def call(path):
    if not path.startswith('/me/drive'):raise ValueError('Ruta Graph no permitida')
    r=request_bytes('https://graph.microsoft.com/v1.0'+path,headers={'Authorization':'Bearer '+access()},hosts={'graph.microsoft.com'})
    if r.status!=200:raise ValueError('Graph HTTP '+str(r.status)+': acceso o carpeta pendiente de configurar')
    return json_body(r)
def folder(name='Dossiers',query='',cursor=''):
    if cursor:
        parsed=urlsplit(cursor)
        if parsed.scheme!='https' or parsed.hostname!='graph.microsoft.com' or not parsed.path.startswith('/v1.0/me/drive/'):raise ValueError('Cursor de Graph no válido')
        return call(parsed.path[len('/v1.0'):]+('?' + parsed.query if parsed.query else ''))
    if not name or '..' in name.split('/'):raise ValueError('Carpeta inválida')
    path='/me/drive/root:/'+quote(name,safe='/')
    if query:
        if len(query)>120:raise ValueError('Búsqueda demasiado larga')
        info=call(path);item=quote(info['id'],safe='')
        return call('/me/drive/items/'+item+"/search(q='"+quote(query.replace("'","''"),safe='')+"')?$top=100")
    return call(path+':/children?$top=100&$select=id,name,size,eTag,file,folder,lastModifiedDateTime')
def download(item):
    if not re.fullmatch(r'[A-Za-z0-9!_.-]{1,200}',item):raise ValueError('ID de OneDrive inválido')
    metadata=call('/me/drive/items/'+quote(item)+'?$select=id,name,size,eTag,file')
    if not metadata.get('file') or not metadata['name'].lower().endswith('.pdf') or int(metadata.get('size',0))>15000000:raise ValueError('Selecciona un PDF de hasta 15 MB')
    r=request_bytes('https://graph.microsoft.com/v1.0/me/drive/items/'+quote(item)+'/content',headers={'Authorization':'Bearer '+access()},hosts={'graph.microsoft.com'},max_bytes=15_000_000)
    if r.status==302:
        location=next((v for k,v in r.headers.items() if k.lower()=='location'),'')
        allowed=('.sharepoint.com','.1drv.com','.1drvusercontent.com','.onedrive.com','.storage.live.com')
        # Explicit second request has no Graph bearer; DNS, IP, port and size
        # are checked again and a further redirect is never followed.
        downloaded=request_bytes(location,suffixes=allowed,max_bytes=15_000_000)
        if downloaded.status!=200:raise ValueError('Descarga Microsoft no disponible')
        return metadata['name'],downloaded.body,metadata
    if r.status==200:return metadata['name'],r.body,metadata
    raise ValueError('No se pudo descargar el PDF desde Graph')
