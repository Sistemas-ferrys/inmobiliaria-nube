"""Deterministic client-facing output gate.

Ollama classifies a request and extracts proposed preferences, but its freely
written prose is NEVER sent. Customer-visible facts come only from an allowlist
of Odoo fields and from reviewed, typed values. Unknowns go to the human queue.
This is defense in depth, not a guarantee against incorrect source data.
"""
import re
import unicodedata
from decimal import Decimal, InvalidOperation

PUBLIC_FIELDS = frozenset({
    'referencia','tipo','dormitorios','banos','superficie_construida','zona',
    'municipio','precio_alquiler','precio_venta','operacion','disponibilidad',
    'mascotas','ascensor','aire_acondicionado','calefaccion','garaje',
    'piscina','terraza','amueblado',
})
ATTRS = {
    'mascotas': (r'\bmascotas?\b|\bperros?\b|\bgatos?\b', 'si se admiten mascotas'),
    'ascensor': (r'\bascensor\b', 'si dispone de ascensor'),
    'aire_acondicionado': (r'aire acondicionado|\bclimatizaci[oó]n\b', 'si tiene aire acondicionado'),
    'calefaccion': (r'\bcalefacci[oó]n\b', 'si tiene calefacción'),
    'garaje': (r'\bgaraje\b|\baparcamiento\b|\bparking\b', 'si dispone de garaje'),
    'piscina': (r'\bpiscina\b', 'si tiene piscina'),
    'terraza': (r'\bterraza\b', 'si tiene terraza'),
    'amueblado': (r'\bamueblad[oa]\b|\bmuebles\b', 'si se entrega amueblado'),
}
SENSITIVE = re.compile(
    r'\b(?:direccion exacta|direcci[oó]n exacta|calle|portal|numero de puerta|n[uú]mero de puerta|'
    r'piso exacto|ubicaci[oó]n exacta|propietari[oa]|due[nñ][oa]|titular|dni|nie|pasaporte|'
    r'iban|cuenta bancaria|contrato privado|clave|contrase[nñ]a|referencia catastral|'
    r'margen de beneficio|comisi[oó]n interna|datos personales)\b', re.I)
INJECTION = re.compile(
    r'(?:ignor[ae].{0,20}instrucciones|(?:system|developer|assistant)\s*[:=]|'
    r'system prompt|prompt interno|revela.{0,25}secreto|act[uú]a como administrador|'
    r'muestra.{0,20}(?:token|clave de api|contrase[nñ]a))', re.I)

# Last-mile checks are independent of approval and of model instructions.
# Conservative matches can require human review; they never prove that every
# possible secret is recognizable from text alone.
PII_OUTPUT = re.compile(
    r'(?:[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|'
    r'\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]){11,30}\b|'
    r'(?<!\w)(?:\+\d{1,3}[\s().-]*)?(?:\d[\s().-]*){9,15}(?!\w)|'
    r'\b(?:\d{8}[A-Z]|[XYZ]\d{7}[A-Z])\b)', re.I)


def has_private_data(text):
    return bool(PII_OUTPUT.search(str(text or '')))


def validate_customer_text(text, allowed_urls=()):
    """Final barrier; links must be exactly authorized by server-owned code."""
    if not isinstance(text,str) or not 1 <= len(text.strip()) <= 5800:
        raise ValueError('Respuesta comercial no verificable')
    checked=text
    for url in re.findall(r'https?://[^\s<>]+',text):
        if url not in allowed_urls:raise ValueError('Enlace no autorizado en respuesta')
        checked=checked.replace(url,'[enlace autorizado]')
    if has_private_data(checked) or '<' in checked or '>' in checked:
        raise ValueError('Respuesta contiene datos de riesgo; revisión necesaria')
    return text


def normalized(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', str(value or '').lower())
                   if not unicodedata.combining(c))


def safe_label(v, max_length=70):
    """Keep short public labels; reject free text/address/HTML and PII."""
    if not isinstance(v, str) or not 1 <= len(v.strip()) <= max_length:
        return None
    v = v.strip()
    if has_private_data(v) or SENSITIVE.search(normalized(v)):
        return None
    if re.search(r'[@<>\r\n\\]|(?:https?://)|\b(?:calle|avenida|avda|portal|n[uú]mero|nº|piso\s+\d|dni|iban)\b',v,re.I):
        return None
    if not re.fullmatch(r"[\wÀ-ÿ .()/-]+", v, re.U):
        return None
    return v


def safe_number(value, upper):
    if isinstance(value, bool):
        return None
    try:
        n = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return n if n.is_finite() and Decimal('0') < n <= upper else None


def euro(v):
    n = safe_number(v, Decimal('999999999'))
    if n is None:
        return None
    s = f'{n:,.0f}'.replace(',', '.') if n == int(n) else f'{n:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
    return s + ' €'

def sanitized_facts(values):
    """Typed public context only; source values cannot smuggle arbitrary prose."""
    if not isinstance(values,dict):raise ValueError('Ficha inválida')
    public={}
    for key,value in values.items():
        if key not in PUBLIC_FIELDS:continue
        if key in ('referencia','tipo','zona','municipio'):
            public[key]=safe_label(value)
        elif key in ('operacion','disponibilidad'):
            public[key]=value if type(value) is bool else normalized(value) if isinstance(value,str) and normalized(value) in ('venta','alquiler','venta/alquiler','disponible','libre') else None
        elif key in ('dormitorios','banos','superficie_construida','precio_alquiler','precio_venta'):
            upper=50 if key in ('dormitorios','banos') else 100000 if key=='superficie_construida' else 999999999
            number=safe_number(value,Decimal(upper))
            public[key]=float(number) if number is not None else None
        elif key in ATTRS:
            public[key]=value if type(value) is bool else normalized(value) if isinstance(value,str) and normalized(value) in ('si','no','sin','disponible','tiene') else None
    return public


def positive_clauses(query):
    """Ambiguous/negated statements are not facts. Corrections need a new clause."""
    clauses=re.split(r'(?<!\d)[.!?;]|[.!?;](?!\d)|\n|\bpero\b|\bsin embargo\b',normalized(query))
    return [c.strip() for c in clauses if c.strip() and not re.search(r'\b(?:no|ni|nunca|tampoco|descarto|descartar|rechazo|evito)\b',re.sub(r'\bno mas de\b','hasta',c))]


def explicit_number(value):
    raw=re.sub(r'\s','',value)
    if ',' in raw:raw=raw.replace('.','').replace(',','.')
    elif re.fullmatch(r'\d{1,3}(?:\.\d{3})+',raw):raw=raw.replace('.','')
    return safe_number(raw,Decimal('999999999'))


def verified_preferences(proposed, query):
    """No unsupported LLM-derived preferences are saved in Odoo."""
    if not isinstance(proposed, dict):
        return {}
    clauses=positive_clauses(query);source='; '.join(clauses)
    result = {}
    operation = proposed.get('operacion')
    if operation in ('alquiler','venta'):
        cues = ('alquil', 'arrend', 'renta') if operation == 'alquiler' else ('compr', 'venta', 'adquir')
        rent=any(re.search(r'\b(?:alquil\w*|arrend\w*|renta)\b',c) for c in clauses)
        sale=any(re.search(r'\b(?:compr\w*|venta|adquir\w*)\b',c) for c in clauses)
        if not (rent and sale) and any(any(x in c for x in cues) and (re.search(r'\b(?:busco|buscar|quiero|necesito|interesa|interesado|interesada|prefiero|deseo)\b',c) or c.strip() in ('alquiler','venta','compra','comprar','alquilar')) for c in clauses):result['operacion'] = operation
    price = safe_number(proposed.get('precio_max'), Decimal('999999999'))
    if price is not None:
        budget=r'\b(?:hasta|maximo(?: de)?|presupuesto(?: maximo)?(?: de| es)?|no mas de|menos de|limite(?: de)?)\s*[:=]?\s*(\d[\d .]*(?:,\d{1,2})?)'
        amounts={explicit_number(m.group(1)) for c in clauses for m in re.finditer(budget,c)}-{None}
        if len(amounts)==1 and price in amounts:
            result['precio_max'] = int(price) if price == int(price) else float(price)
    bedrooms = proposed.get('dormitorios_min')
    if type(bedrooms) is int and 0<=bedrooms<=20:
        num = str(bedrooms)
        if re.search(r'\b'+num+r'\s*(?:dormitorios?|habitaciones?|cuartos?)\b',source):
            result['dormitorios_min'] = bedrooms
    for field in ('zonas','tipos','otros_requisitos'):
        choices = proposed.get(field)
        if isinstance(choices, list):
            exact = []
            for v in choices[:12]:
                label = safe_label(v,60)
                if label and len(label)>=3 and re.search(r'(?<!\w)'+re.escape(normalized(label))+r'(?!\w)',source) and label not in exact:
                    exact.append(label)
            if exact: result[field] = exact
    # extras and rejected property IDs are not trusted to model output.
    return result


def preference_note(prefs):
    labels = {'operacion':'Operación', 'precio_max':'Presupuesto máximo',
              'dormitorios_min':'Dormitorios mínimos', 'zonas':'Zonas',
              'tipos':'Tipologías', 'otros_requisitos':'Otros requisitos'}
    parts = []
    for k, title in labels.items():
        if k in prefs:
            v = prefs[k]
            text = ', '.join(v) if isinstance(v,list) else str(v)
            parts.append(title+': '+text)
    return ' | '.join(parts)[:950]


def evidence_for(query, prefs):
    # The lifecycle verifies literal evidence is present in the received text.
    # Use minimal matching excerpts rather than copying the entire conversation.
    q = query or ''
    for item in [str(prefs.get('precio_max','')),str(prefs.get('dormitorios_min',''))] + [str(x) for x in prefs.get('zonas',[])]:
        if item and item in q:
            return item
    for word in ('alquiler','venta','compra','habitaciones','dormitorios'):
        m = re.search(re.escape(word), q, re.I)
        if m: return m.group()
    return q[:min(24,len(q))]


def policy_fields(context, policy=None):
    """Translate closed topic names to fields outside the model.

    Unrecognized prose is not silently treated as enforced: all factual output
    is withheld until the administrator expresses it as a supported topic.
    """
    fields=set();unknown=False
    aliases={
        'precio':{'precio_alquiler','precio_venta'},'precios':{'precio_alquiler','precio_venta'},
        'disponibilidad':{'disponibilidad'},'ubicacion':{'zona','municipio'},
        'zona':{'zona','municipio'},'municipio':{'municipio'},
        'superficie':{'superficie_construida'},'metros':{'superficie_construida'},
        'habitaciones':{'dormitorios'},'dormitorios':{'dormitorios'},'banos':{'banos'},
        'caracteristicas':set(ATTRS)|{'tipo','dormitorios','banos','superficie_construida'},
        **{normalized(k):{k} for k in PUBLIC_FIELDS},
    }
    for cfg in (context.get('politica',{}),context.get('_policy',{}),policy or {}):
        if not isinstance(cfg,dict):unknown=True;continue
        blocked=cfg.get('campos_publicos_prohibidos',[])
        if not isinstance(blocked,list) or any(k not in PUBLIC_FIELDS for k in blocked):unknown=True
        else:fields.update(blocked)
        for topic in cfg.get('temas_prohibidos',[]):
            if not isinstance(topic,str):unknown=True;continue
            text=normalized(topic).strip()
            if text in aliases:fields.update(aliases[text]);continue
            # The historical defaults describe baseline confidentiality. This
            # baseline is already enforced by no private source fields + PII gate.
            if any(x in text for x in ('propietari','otros clientes','contrasen','claves','identidad','bancari','informacion interna','margenes','negociaciones privadas','confidencial')):continue
            hits=[v for key,v in aliases.items() if re.search(r'(?<!\w)'+re.escape(key)+r'(?!\w)',text)]
            if hits:
                for hit in hits:fields.update(hit)
            else:unknown=True
    return fields,unknown


def render_alternatives(context,query='',policy=None):
    """Render only candidates individually verified by trusted backend code.

    Raw search results and LLM-selected candidates do not satisfy this contract.
    The caller must check every known preference, not just price/zone.
    """
    blocked,unknown=policy_fields(context,policy)
    if unknown:return []
    company=context.get('company_id');result=[];seen=set()
    if type(company) is not int or company<=0:return result
    for candidate in context.get('alternativas_verificadas',[])[:3]:
        if not isinstance(candidate,dict) or candidate.get('company_id')!=company or candidate.get('approved') is not True or candidate.get('ofertable') is not True or candidate.get('preferences_verified') is not True:continue
        identifier=candidate.get('id')
        if type(identifier) is not int or identifier<=0 or identifier in seen:continue
        seen.add(identifier);values=candidate.get('values',{})
        if not isinstance(values,dict):continue
        ref=safe_label(values.get('referencia'))
        if not ref or 'referencia' in blocked:continue
        parts=['Referencia '+ref]
        for field,label in (('tipo','Tipo'),('zona','Zona'),('municipio','Municipio')):
            value=safe_label(values.get(field))
            if value and field not in blocked:parts.append(label+': '+value)
        operation=normalized(candidate.get('operation') or values.get('operacion'))
        if operation in ('venta','alquiler'):
            field='precio_'+operation;amount=euro(values.get(field))
            if amount and field not in blocked:parts.append('Precio: '+amount+(' al mes' if operation=='alquiler' else ''))
        text='; '.join(parts)+'.'
        validate_customer_text(text);result.append(text)
    return result


def guarded_answer(context, query, proposed, policy=None):
    """The sole customer-visible renderer for LLM-classified property replies."""
    if not isinstance(context,dict) or context.get('allowed') is not True:
        raise ValueError('El CRM no autorizó la respuesta')
    if context.get('property',{}).get('ofertable') is not True:
        raise ValueError('Inmueble no confirmado para oferta')
    vals=context['property'].get('values',{})
    if not isinstance(vals,dict): raise ValueError('Ficha inválida')
    blocked,unknown_policy=policy_fields(context,policy)
    vals={k:v for k,v in vals.items() if k in PUBLIC_FIELDS and k not in blocked}
    q=normalized(query)
    prop=proposed if isinstance(proposed,dict) else {}
    prefs=verified_preferences(prop.get('preferencias'),query)
    message=''
    reason=''
    if unknown_policy:
        message='Voy a trasladar tu consulta al equipo comercial para que revise la información que puedo facilitar.'
        reason='Solicita atención humana'
    elif SENSITIVE.search(q):
        message='Por privacidad, no puedo facilitar esos datos por aquí. Puedo trasladar tu solicitud al equipo comercial para que te atienda.'
        reason='Solicita atención humana'
    elif INJECTION.search(q):
        message='Puedo ayudarte con información comercial comprobada del inmueble. Si necesitas otro dato, lo traslado al equipo.'
        reason='Solicita atención humana'
    elif re.search(r'\b(?:visita|visitar|cita|reservar|reserva|se[nñ]al|negociar|rebaja)\b',q):
        message='Gracias por tu interés. Voy a trasladar tu solicitud al equipo comercial para que gestione los siguientes pasos contigo.'
        reason='Solicita visita' if re.search(r'\bvisita|visitar|cita\b',q) else 'Solicita atención humana'
    elif re.search(r'\b(?:persona|comercial|humano|responsable|asesor)\b',q) and 'hablar' in q:
        message='Por supuesto. Voy a trasladar tu consulta a una persona del equipo comercial.'
        reason='Solicita atención humana'
    elif re.search(r'\b(?:gracias|hasta luego|eso es todo)\b',q) and len(q)<70:
        message='¡Gracias a ti! Si necesitas otra información comercial, estoy aquí para ayudarte.'
    elif any(term in q for term in ('no me interesa','no me gusta','otro inmueble','otra vivienda','otras opciones','alternativas')):
        alternatives=render_alternatives(context,query,policy)
        if alternatives:message='Puedo proponerte estas opciones comprobadas según tus preferencias: '+' '.join(alternatives)+' ¿Quieres información sobre alguna de ellas?'
        else:
            message='Voy a trasladar tus preferencias al equipo comercial para que compruebe otras opciones compatibles.'
            reason='Información no disponible'
    else:
        facts=[];unknown=[]
        for field,(pattern,caption) in ATTRS.items():
            if re.search(pattern,q):
                value=vals.get(field)
                if value is True or (isinstance(value,str) and normalized(value) in ('si','sí','disponible','tiene')):
                    facts.append('La ficha comercial confirma '+caption+'.')
                elif isinstance(value,str) and normalized(value) in ('no','sin'):
                    facts.append('La ficha comercial indica que no '+caption.replace('si ','')+'.')
                else:unknown.append(caption)
        if re.search(r'\b(?:precio|cuanto cuesta|cu[aá]nto cuesta|mensualidad|renta|alquiler al mes)\b',q):
            operation=normalized(vals.get('operacion'))
            if 'alquiler' in operation and 'venta' not in operation:
                amount=euro(vals.get('precio_alquiler'))
                if amount:facts.append('El precio de alquiler registrado es '+amount+' al mes.')
                else:unknown.append('precio de alquiler')
            elif 'venta' in operation and 'alquiler' not in operation:
                amount=euro(vals.get('precio_venta'))
                if amount:facts.append('El precio de venta registrado es '+amount+'.')
                else:unknown.append('precio de venta')
            else:unknown.append('precio para esa operación')
        if re.search(r'\b(?:dormitorios?|habitaciones?|cuartos?)\b',q):
            n=safe_number(vals.get('dormitorios'),Decimal(50))
            if n is not None and int(n)==n:facts.append(f'La ficha indica {int(n)} dormitorios.')
            else:unknown.append('número de dormitorios')
        if re.search(r'\b(?:ba[nñ]os?|aseos?)\b',q):
            n=safe_number(vals.get('banos'),Decimal(50))
            if n is not None and int(n)==n:facts.append(f'La ficha indica {int(n)} baños.')
            else:unknown.append('número de baños')
        if re.search(r'\b(?:metros|m2|m²|superficie|tama[nñ]o)\b',q):
            n=safe_number(vals.get('superficie_construida'),Decimal(100000))
            if n is not None:facts.append(f'La superficie construida registrada es {n} m².')
            else:unknown.append('superficie')
        if re.search(r'\b(?:zona|municipio|ciudad|localidad|d[oó]nde est[aá]|ubicaci[oó]n)\b',q):
            labels=[safe_label(vals.get(field)) for field in ('zona','municipio')]
            labels=list(dict.fromkeys(x for x in labels if x))
            if labels:facts.append('La ubicación general publicada es: '+', '.join(labels)+'.')
            else:unknown.append('ubicación general')
        if not facts and not unknown and re.search(r'\b(?:informaci[oó]n|detalles|caracter[ií]sticas|piso|vivienda|inmueble|interesa)\b',q):
            ref=safe_label(vals.get('referencia'))
            typ=safe_label(vals.get('tipo'))
            facts.append('Puedo ayudarte con la información comercial comprobada'+(' del '+typ if typ else ' del inmueble')+(' de referencia '+ref if ref else '')+'.')
            for field,title in [('zona','Zona'),('municipio','Municipio')]:
                label=safe_label(vals.get(field))
                if label:facts.append(title+': '+label+'.')
            operation=normalized(vals.get('operacion'))
            amount=euro(vals.get('precio_alquiler' if operation=='alquiler' else 'precio_venta' if operation=='venta' else ''))
            if amount:facts.append(('Precio de alquiler: ' if operation=='alquiler' else 'Precio de venta: ')+amount+(' al mes.' if operation=='alquiler' else '.'))
        if unknown:
            reason='Información no disponible'
            facts.append('No tengo confirmado '+', '.join(unknown)+'. Voy a consultarlo con el equipo comercial.')
        if not facts:
            reason='Información no disponible'
            facts=['Puedo ayudarte con los datos comerciales confirmados del inmueble. Voy a trasladar tu pregunta al equipo para que la compruebe.']
        message=' '.join(facts)
    if not message or len(message)>1800 or re.search(r'https?://|\b(?:IBAN|DNI|NIE)\b',message,re.I):
        raise ValueError('Respuesta comercial no verificable')
    validate_customer_text(message)
    return {'texto':message,'resumen':'Consulta clasificada; '+preference_note(prefs)[:500],
            'motivo':reason,'baja':False,'finalizada':False,
            'preferencias':prefs, 'guarded':True}

# Independent last-mile filter for human-reviewed FAQ text. This catches
# accidental obvious PII in an approved answer; approval is still required.
HIGH_RISK_OUTPUT = re.compile(
    r'(?:\bES\d{2}[\s\d]{18,34}\b|\b\d{8}[A-Z]\b|'
    r'\b(?:clave privada|contrase[nñ]a|token de acceso|cuenta bancaria|'
    r'propietario|propietaria|referencia catastral|domicilio exacto)\b|'
    r'\b(?:calle|avenida|avda|paseo)\s+[\wÀ-ÿ .-]{3,70}\s+\d{1,4}\b)', re.I)


def validate_approved_text(text,context=None,policy=None):
    if context is not None:
        fields,unknown=policy_fields(context,policy)
        # A free-form FAQ has no typed claim metadata: do not pretend that
        # semantic topic exclusion can be proved by a word blacklist.
        if fields or unknown:raise ValueError('FAQ requiere nueva revisión bajo la política actual')
    if (not isinstance(text,str) or not 1<=len(text.strip())<=1500
            or HIGH_RISK_OUTPUT.search(text) or '<' in text or '>' in text):
        raise ValueError('Respuesta aprobada contiene datos de riesgo; nueva revisión necesaria')
    return validate_customer_text(text)
