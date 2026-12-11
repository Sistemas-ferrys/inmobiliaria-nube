"""Official Telegram Bot API and Discord bot REST adapters.

No account sessions, browser automation, user tokens or platform scraping.
"""
import json,re,hashlib
import httpx
from .connections import secret
from .safe_http import request_bytes,json_body

class CommunityError(ValueError):
    def __init__(self,status):self.status=status;super().__init__('Canal HTTP '+str(status)+'; revisar permisos o límite del proveedor')

def discord(path,token,data=None,document=None):
    headers={'Authorization':'Bot '+secret(token),'User-Agent':'PatrimonioPlus/0.4 (official bot integration)'}
    if not path.startswith('/') or path.startswith('//'):raise ValueError('Ruta Discord no permitida')
    url='https://discord.com/api/v10'+path
    if document:
        filename,raw=document[:2]
        request=httpx.Request('POST',url,headers=headers,data={'payload_json':json.dumps(data)},files={'files[0]':(filename,raw,document[2] if len(document)>2 else 'application/pdf')})
        r=request_bytes(url,request.read(),dict(request.headers),hosts={'discord.com'},max_request_bytes=20_000_000)
    else:
        r=request_bytes(url,json.dumps(data).encode() if data is not None else None,{**headers,'Content-Type':'application/json'},hosts={'discord.com'})
    if r.status not in (200,201):raise CommunityError(r.status)
    return json_body(r)

def telegram(method,token,data=None,document=None):
    if not re.fullmatch(r'[A-Za-z]+',method):raise ValueError('Método Telegram no permitido')
    value=secret(token)
    if not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]{20,}',value):raise ValueError('Token Telegram no válido')
    url='https://api.telegram.org/bot'+value+'/'+method
    if document:
        request=httpx.Request('POST',url,data={k:str(v) for k,v in (data or {}).items()},files={('photo' if method=='sendPhoto' else 'document'):(document[0],document[1],document[2] if len(document)>2 else 'application/pdf')})
        r=request_bytes(url,request.read(),dict(request.headers),hosts={'api.telegram.org'},max_request_bytes=20_000_000)
    else:r=request_bytes(url,json.dumps(data or {}).encode(),{'Content-Type':'application/json'},hosts={'api.telegram.org'})
    if r.status!=200:raise CommunityError(r.status)
    result=json_body(r)
    if not result.get('ok'):raise CommunityError(result.get('error_code',400))
    return result['result']

def discord_permissions(config):
    token=config['token_env'];channelid=str(config['external_id'])
    if not channelid.isdigit():raise ValueError('Channel ID Discord debe ser numérico')
    me=discord('/users/@me',token);channel=discord('/channels/'+channelid,token)
    if channel.get('type')!=0 or not channel.get('guild_id'):raise ValueError('Solo canales de texto autorizados; hilos/DM requieren configuración específica')
    guild=channel['guild_id'];member=discord('/guilds/'+guild+'/members/'+me['id'],token);roles=discord('/guilds/'+guild+'/roles',token)
    roleids=set(member.get('roles',[]))|{guild};permissions=0
    for role in roles:
        if role['id'] in roleids:permissions|=int(role.get('permissions','0'))
    if not permissions & (1<<3):
        overwrites=channel.get('permission_overwrites',[])
        for o in overwrites:
            if o['id']==guild:permissions=(permissions&~int(o.get('deny','0')))|int(o.get('allow','0'))
        deny=allow=0
        for o in overwrites:
            if o.get('type')==0 and o['id'] in roleids and o['id']!=guild:deny|=int(o.get('deny','0'));allow|=int(o.get('allow','0'))
        permissions=(permissions&~deny)|allow
        for o in overwrites:
            if o.get('type')==1 and o['id']==me['id']:permissions=(permissions&~int(o.get('deny','0')))|int(o.get('allow','0'))
        required=(1<<10)|(1<<11)
        if permissions&required!=required:raise ValueError('El bot no puede ver y escribir en ese canal')
    if member.get('communication_disabled_until'):raise ValueError('Bot con restricción temporal; revisar Discord')
    return {'bot_id':me['id'],'can_attach':bool(permissions&((1<<3)|(1<<15))),'guild_id':guild,'can_read':bool(permissions&((1<<3)|(1<<16)))}

def check(channel):
    cfg=json.loads(channel['config']);kind=channel['kind']
    if channel['mode']!='api':return {'state':'manual','detail':'Publicación y lectura manuales; no se afirma conexión API'}
    if cfg.get('permission_confirmed') is not True:raise ValueError('Falta autorización del administrador de la comunidad')
    if kind=='telegram':
        external=str(cfg.get('external_id',''))
        if not re.fullmatch(r'-?\d+|@[A-Za-z0-9_]{5,}',external):raise ValueError('Chat ID Telegram inválido')
        me=telegram('getMe',cfg['token_env']);chat=telegram('getChat',cfg['token_env'],{'chat_id':external});member=telegram('getChatMember',cfg['token_env'],{'chat_id':chat['id'],'user_id':me['id']})
        state=member['status']
        if state in ('left','kicked','restricted') or (chat['type']=='channel' and not (state=='creator' or (state=='administrator' and member.get('can_post_messages')))):raise ValueError('Bot sin permiso de publicación en Telegram')
        if chat.get('permissions',{}).get('can_send_messages') is False and state not in ('creator','administrator'):raise ValueError('Grupo Telegram restringido')
        return {'state':'connected','bot_id':me['id'],'chat_id':str(chat['id']),'detail':'Permisos de publicación consultados; la lectura depende de privacidad del bot'}
    if kind=='discord':return {'state':'connected',**discord_permissions(cfg),'detail':'Permisos consultados en Discord'}
    raise ValueError('No existe conector API para este canal; usar modo manual')

def publish(channel,post,document=None):
    result=check(channel);cfg=json.loads(channel['config']);text=post['text'];reply=json.loads(post['config']).get('reply_to')
    if channel['kind']=='telegram':
        body={'chat_id':result['chat_id'],'protect_content':True}
        if reply:body['reply_parameters']={'message_id':int(reply)}
        if document:
            if len(text)>1024:raise ValueError('Con PDF, el mensaje Telegram debe tener como máximo 1024 caracteres')
            result=telegram('sendPhoto' if len(document)>2 and document[2].startswith('image/') else 'sendDocument',cfg['token_env'],{**body,'caption':text},document)
        else:
            if len(text)>4096:raise ValueError('Telegram permite hasta 4096 caracteres')
            result=telegram('sendMessage',cfg['token_env'],{**body,'text':text})
        return str(result['message_id'])
    if channel['kind']=='discord':
        if document and not result['can_attach']:raise ValueError('El bot carece de ATTACH_FILES')
        if len(text)>2000:raise ValueError('Discord: máximo 2000 caracteres en este conector')
        body={'content':text,'allowed_mentions':{'parse':[]},'nonce':str(int(hashlib.sha256(post['id'].encode()).hexdigest()[:16],16)),'enforce_nonce':True}
        if reply:body['message_reference']={'message_id':str(reply),'fail_if_not_exists':True}
        return discord('/channels/'+str(cfg['external_id'])+'/messages',cfg['token_env'],body,document)['id']
    raise ValueError('Canal sin envío API autorizado')

def read_discord(channel,after):
    cfg=json.loads(channel['config']);permissions=check(channel)
    if not permissions.get('can_read'):raise ValueError('Falta READ_MESSAGE_HISTORY')
    if not str(after).isdigit():raise ValueError('Cursor Discord inválido')
    return discord('/channels/'+str(cfg['external_id'])+'/messages?limit=100&after='+str(after),cfg['token_env'])
