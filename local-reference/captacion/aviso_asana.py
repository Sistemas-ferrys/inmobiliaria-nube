"""Actualiza la tarea de captación existente y conserva sus comentarios históricos."""
import hashlib
import html
import json
import os
import urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal, InvalidOperation
from mvp import save_json


def request(method, path, data=None):
    token=os.getenv('ASANA_TOKEN','').strip()
    if not token: raise RuntimeError('Falta ASANA_TOKEN para avisar de la captación.')
    body=json.dumps({'data':data}).encode() if data is not None else None
    req=urllib.request.Request('https://app.asana.com/api/1.0/'+path,body,
        {'Authorization':'Bearer '+token,'Content-Type':'application/json'},method=method)
    with urllib.request.urlopen(req,timeout=45) as response: return json.load(response)


TASK_NAME = 'Dv - Informes automáticos de captación inmobiliaria'


def deadline(day):
    local = datetime.fromisoformat(day + 'T12:00:00').replace(tzinfo=ZoneInfo('Europe/Madrid'))
    return local.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def format_price(value):
    try:
        number = Decimal(str(value))
        if not number.is_finite() or number < 0: raise ValueError()
        places = 0 if number == number.to_integral() else 2
        return format(number, ',.' + str(places) + 'f').replace(',', '_').replace('.', ',').replace('_', '.') + ' €'
    except (InvalidOperation, ValueError, TypeError):
        return 'precio no disponible'


def description(rows):
    lines=[]
    seen=set()
    for row in sorted(rows,key=lambda x:(str(x.get('ubicacion','')),str(x.get('url','')))):
        key=row.get('id_unico') or row.get('url')
        if not key or key in seen: continue
        seen.add(key)
        town=' '.join(str(row.get('ubicacion') or 'municipio no disponible').split())
        url=' '.join(str(row.get('url') or 'enlace no disponible').split())
        lines.append(f"Propiedad en {town} por {format_price(row.get('precio'))} -> {url}")
    return '\n'.join(lines) if lines else 'No se han detectado nuevos inmuebles.'


def notify(state, checkpoint):
    task=os.getenv('ASANA_CAPTACION_TASK_ID',os.getenv('ASANA_TASK_GID','1217677483800374')).strip()
    person=os.getenv('ASANA_ARMANDO_ID',os.getenv('ASANA_MENTION_USER_GID','634178661575029')).strip()
    if not task.isdigit() or not person.isdigit(): raise RuntimeError('Revisar identificadores de captación y Armando en Asana.')
    target=request('GET','tasks/'+task+'?opt_fields=name').get('data',{})
    if ' '.join(target.get('name','').split()).casefold()!=TASK_NAME.casefold():
        raise RuntimeError('La tarea configurada no es '+TASK_NAME+'. Revisar ASANA_CAPTACION_TASK_ID; no se ha sobrescrito otra tarea.')
    if 'new_properties' not in state:
        raise RuntimeError('Falta calcular los inmuebles nuevos antes de actualizar Asana.')
    text=description(state['new_properties'])
    if len(text.encode('utf-8'))>60000:
        raise RuntimeError('El informe supera el tamaño seguro de Asana. Revisar antes de publicar; no se recortan inmuebles.')
    report=sorted(state['searches'].values(),key=lambda x:(x['portal'],x.get('clave','')))
    summary=f"Captación {state['day']}: {len(state['new_properties'])} nuevos; {state['errors']} búsquedas para revisar.\nExcel: {state['document_url']}\n"
    summary+='\n'.join(f"{r['portal']} · {r.get('clave','')}: {r['status']} ({r.get('count',0)})" for r in report)
    comment=summary+'\n\n'+text
    marker='Captacion '+state['day']+' '+hashlib.sha256((task+comment).encode()).hexdigest()[:16]
    request('PUT','tasks/'+task,{'notes':text,'due_at':deadline(state['day'])})
    if state.get('asana_marker')==marker: return
    # Reconcile ambiguous POST before any retry. Never delete older comments.
    path='tasks/'+task+'/stories?limit=100&opt_fields=gid,text,resource_subtype'
    found=False
    while path:
        result=request('GET',path)
        found=found or any(marker in s.get('text','') for s in result.get('data',[]))
        offset=(result.get('next_page') or {}).get('offset')
        if offset:
            from urllib.parse import quote
            path='tasks/'+task+'/stories?limit=100&opt_fields=gid,text,resource_subtype&offset='+quote(offset,safe='')
        else: path=None
    if found:
        state['asana_marker']=marker; state.pop('asana_pending',None);save_json(checkpoint,state);return
    if state.get('asana_pending'):
        raise RuntimeError('Aviso de Asana con resultado incierto: revisar la tarea antes de reenviar. El Excel ya está actualizado.')
    # Preserve followers; addFollowers is additive and safe to repeat.
    request('POST','tasks/'+task+'/addFollowers',{'followers':[person]})
    state['asana_pending']=marker;save_json(checkpoint,state)
    body='<body><a data-asana-gid="'+person+'"></a> '+html.escape(comment).replace('\n','<br/>')+'<br/>'+marker+'</body>'
    request('POST','tasks/'+task+'/stories',{'html_text':body})
    state['asana_marker']=marker;state.pop('asana_pending',None);save_json(checkpoint,state)
