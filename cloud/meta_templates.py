"""Approved template categories are obtained from Meta, never inferred by the AI."""
from .connections import http,secret
from .core import now

def refresh(store,account):
    if not account.get('waba_id'):raise ValueError('Falta waba_id de la cuenta de WhatsApp')
    version=secret('META_GRAPH_VERSION');token=secret(account['token_env'])
    base='https://graph.facebook.com/'+version+'/'+str(account['waba_id'])+'/message_templates'
    result=http(base+'?fields=name,status,category,language,components&limit=100',headers={'Authorization':'Bearer '+token})
    # Following arbitrary pagination URLs could disclose the token. Reconstruct the endpoint.
    templates=list(result.get('data',[]));after=result.get('paging',{}).get('cursors',{}).get('after')
    from urllib.parse import quote
    for _ in range(20):
        if not result.get('paging',{}).get('next'):break
        if not after:raise ValueError('Paginación Meta incompleta')
        result=http(base+'?fields=name,status,category,language,components&limit=100&after='+quote(after,safe=''),headers={'Authorization':'Bearer '+token})
        templates.extend(result.get('data',[]));after=result.get('paging',{}).get('cursors',{}).get('after')
    else:raise ValueError('Demasiadas plantillas; revisar paginación')
    registry=store.setting('meta_templates',{})
    registry[account['id']]={'checked':now().isoformat(),'templates':[{k:t[k] for k in ('name','status','category','language','components')} for t in templates]}
    store.configure('meta_templates',registry)
    return registry[account['id']]

def approved(store,sender,template,marketing=False):
    from datetime import datetime,timedelta
    record=store.setting('meta_templates',{}).get(sender,{})
    if not record.get('checked') or now()-datetime.fromisoformat(record['checked'])>timedelta(hours=24):return False
    language=template.get('language',{}).get('code')
    return any(t['name']==template.get('name') and t['language']==language and t['status']=='APPROVED' and (not marketing or t['category']=='MARKETING') for t in record.get('templates',[]))

def render(store,sender,template):
    """Resolve approved BODY text so CRM/logs match the message actually sent."""
    records=store.setting('meta_templates',{}).get(sender,{}).get('templates',[])
    found=next((t for t in records if t['name']==template.get('name') and t['language']==template.get('language',{}).get('code') and t['status']=='APPROVED'),None)
    body=next((c.get('text') for c in (found or {}).get('components',[]) if c.get('type','').upper()=='BODY'),None)
    if not isinstance(body,str):raise ValueError('Falta el cuerpo de la plantilla aprobada; actualiza la verificación Meta')
    supplied=next((c.get('parameters',[]) for c in template.get('components',[]) if c.get('type','').lower()=='body'),[])
    for index,param in enumerate(supplied,1):
        if param.get('type')!='text':raise ValueError('Parámetro BODY no admitido; utiliza parámetros de texto')
        marker='{{'+str(param.get('parameter_name') or index)+'}}';body=body.replace(marker,str(param.get('text','')))
    import re
    if re.search(r'\{\{[^}]+\}\}',body):raise ValueError('Faltan parámetros de la plantilla')
    return body
