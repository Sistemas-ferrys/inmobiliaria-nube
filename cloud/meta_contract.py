"""Validate the complete signed provider batch before any message is persisted.

Provider envelopes remain forward compatible; fields used for identity, state
or service-window decisions have closed types, bounded lengths and timestamps.
No business tenant or permissions are ever taken from message text.
"""
import math,time

def sequence(value,label,limit=100):
    if not isinstance(value,list) or len(value)>limit:raise ValueError('Lista Meta no válida: '+label)
    return value

def obj(value):
    if not isinstance(value,dict):raise ValueError('Objeto Meta no válido')
    return value

def stamp(value):
    try:
        if isinstance(value,bool):raise ValueError()
        n=float(value)
        if not math.isfinite(n) or n<0 or n>time.time()+300:raise ValueError()
    except (TypeError,ValueError,OverflowError):raise ValueError('Fecha Meta no válida') from None

def validate(envelope):
    envelope=obj(envelope)
    for entry in sequence(envelope.get('entry',[]),'entry'):
        for change in sequence(obj(entry).get('changes',[]),'changes'):
            change=obj(change)
            if change.get('field','messages') not in ('messages','message_echoes'):continue
            value=obj(change.get('value',{}));metadata=obj(value.get('metadata',{}))
            pid=metadata.get('phone_number_id')
            if not isinstance(pid,str) or not pid.isdigit() or len(pid)>32:raise ValueError('ID de cuenta Meta no válido')
            for kind in ('messages','message_echoes','statuses'):
                for item in sequence(value.get(kind,[]),kind,200):
                    item=obj(item);identifier=item.get('id')
                    if not isinstance(identifier,str) or not 1<=len(identifier)<=300:raise ValueError('ID de mensaje Meta no válido')
                    if 'timestamp' in item:stamp(item['timestamp'])
                    if kind=='statuses':
                        if item.get('status') not in ('sent','delivered','read','failed','deleted'):raise ValueError('Estado Meta no reconocido')
                        continue
                    number=item.get('from' if kind=='messages' else 'to')
                    if not isinstance(number,str) or not number.lstrip('+').isdigit() or not 8<=len(number.lstrip('+'))<=15:raise ValueError('Número Meta no válido')
                    if kind=='message_echoes':continue
                    typ=item.get('type')
                    if not isinstance(typ,str) or not 1<=len(typ)<=40:raise ValueError('Tipo Meta no válido')
                    if typ=='text':
                        body=obj(item.get('text')).get('body')
                        if not isinstance(body,str) or not 1<=len(body)<=4096:raise ValueError('Texto Meta no válido')
            for contact in sequence(value.get('contacts',[]),'contacts',200):
                contact=obj(contact);profile=obj(contact.get('profile',{}))
                if not isinstance(profile.get('name',''),str) or len(profile.get('name',''))>300:raise ValueError('Perfil Meta no válido')
    return envelope
