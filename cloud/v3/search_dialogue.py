"""Local per-thread search dialogue; no external writes or unverified listings."""
import re, json
from ..telegram_search import extract, is_search, norm, catalog, render_record
from ..conversation_core import ensure_offer, matches_criteria
from ..response_guard import safe_label, euro, INJECTION, SENSITIVE

RECAP = re.compile(r'\b(?:recuerdas|recuerda|requisitos|preferencias|que (?:te )?habia dicho|que (?:te )?he dicho|que estoy buscando|cual es mi presupuesto|que presupuesto)\b')
SEARCH = re.compile(r'\b(?:busco|buscando|buscar|opciones|disponibles|alternativas|recomiendame|ensename|muestrame|que teneis|que hay)\b')
TYPES = {'vivienda': ('vivienda','viviendas'), 'piso': ('piso','pisos','apartamento','apartamentos'), 'casa': ('casa','casas','chalet','chalets'), 'local': ('local','locales'), 'solar': ('solar','solares','terreno','terrenos'), 'garaje': ('plaza de garaje','plazas de garaje'), 'oficina': ('oficina','oficinas'), 'nave': ('nave','naves')}
EXTRA = {'terraza':'terraza','piscina':'piscina','garaje':'garaje','ascensor':'ascensor','mascotas':'admisión de mascotas','amueblado':'amueblado','calefaccion':'calefacción','aire_acondicionado':'aire acondicionado'}

def changes(text, previous):
    q=norm(text)
    if INJECTION.search(text) or SENSITIVE.search(text) or RECAP.search(q):return {}
    d=extract(text)
    # Questions about a property are not declarations of preferences.
    if not (SEARCH.search(q) or re.search(r'\b(?:prefiero|necesito|quiero|mejor|presupuesto|hasta|maximo|menos de|no mas de|podria subir|me da igual|tiene que|somos|tenemos)\b',q) or re.fullmatch(r'\s*(?:comprar|compra|venta|alquilar|alquiler)[.! ]*',q) or (previous and re.fullmatch(r'\s*(?:en )?[\w ]{2,65}[.! ]*',q) and ('lugar' in d or 'precio_max' in d))):
        if not (previous and re.search(r'\b(?:euros?|habitaciones?|dormitorios?|banos?|terraza)\b',q) and '?' not in q):return {}
    # Avoid turning arbitrary prose after 'en' into a locality.
    if d.get('lugar') and not re.search(r'\b(?:en|zona|busco|buscando)\b',q) and not previous:d.pop('lugar',None)
    if re.search(r'\b(?:comprar|compra|venta)\b',q) and re.search(r'\b(?:alquiler|alquilar|arrendar)\b',q):d.pop('operacion',None)
    if re.search(r'\bno (?:quiero |busco )?(?:comprar|compra|venta|alquilar|alquiler)\b',q):d.pop('operacion',None)
    if re.search(r'\b(?:aumentar|subir|bajar|reducir)\b.{0,30}\b(?:en)\s+\d',q):d.pop('precio_max',None)
    if re.search(r'\b(?:busco|buscando|quiero|necesito|prefiero)\b',q):
        for kind,words in TYPES.items():
            if any(re.search(r'\b'+re.escape(word)+r'\b',q) for word in words):
                d['tipo_preferido']=kind;break
    if re.search(r'\bamueblad[oa]s?\b',q) and not re.search(r'\b(?:sin|no)\s+amueblad',q):d['extras']=list(dict.fromkeys(d.get('extras',[])+['amueblado']))
    if re.search(r'\b(?:me da igual la zona|cualquier zona)\b',q):d['lugar']=None
    if re.search(r'\b(?:sin|no necesito|no hace falta)\s+(?:una?\s+)?(?:terraza|piscina|garaje|ascensor)\b',q):
        removed=[x for x in EXTRA if re.search(r'\b(?:sin|no necesito|no hace falta)\s+(?:una?\s+)?'+x+r'\b',q)]
        d['_remove_extras']=removed
    return d

def merge(previous, delta):
    p=dict(previous);d=dict(delta)
    if d.get('operacion') and p.get('operacion') and d['operacion']!=p['operacion']:p.pop('precio_max',None)
    removed=d.pop('_remove_extras',[])
    if 'extras' in d or removed:p['extras']=[x for x in dict.fromkeys(p.get('extras',[])+d.pop('extras',[])) if x in EXTRA and x not in removed]
    for k,v in d.items():
        if v is None:p.pop(k,None)
        else:p[k]=v
    return p

def summary(p):
    parts=[]
    if p.get('operacion'):parts.append('compra' if p['operacion']=='venta' else 'alquiler')
    if p.get('tipo_preferido'):parts.append(p['tipo_preferido'])
    if p.get('lugar') and safe_label(p['lugar']):parts.append('en '+p['lugar'])
    if p.get('precio_max') and euro(p['precio_max']):parts.append('hasta '+euro(p['precio_max'])+(' al mes' if p.get('operacion')=='alquiler' else ''))
    for k,label in [('dormitorios_min','habitaciones'),('banos_min','baños')]:
        if p.get(k):parts.append(str(p[k])+' '+label+' como mínimo')
    parts.extend(EXTRA[x] for x in p.get('extras',[]) if x in EXTRA)
    return ', '.join(parts)

def type_matches(facts, kind):
    if not kind or kind=='vivienda':
        if not kind:return True
        kinds=('piso','casa','apartamento','chalet','vivienda','atico','duplex','estudio','adosado','bungalow','unifamiliar')
    elif kind=='piso':kinds=('piso','apartamento','atico','duplex','estudio')
    elif kind=='casa':kinds=('casa','chalet','adosado','unifamiliar')
    else:kinds=TYPES.get(kind,(kind,))
    q=norm(facts.get('tipo'))
    return any(re.search(r'\b'+re.escape(x)+r'\b',q) for x in kinds)

def recover(runtime,event,thread,data):
    if data.get('search_memory_v1'):return dict(data.get('search_preferences',{}))
    p={}
    # Only earlier messages from the very same thread; no cross-account access.
    with runtime.s.db() as c:
        rows=list(c.execute("SELECT payload FROM events WHERE thread=? AND kind='text' AND (created<? OR (created=? AND id<?)) AND state IN ('prepared','done') ORDER BY created DESC,id DESC LIMIT 40",(thread['id'],event['created'],event['created'],event['id'])))
    for row in reversed(rows):
        t=json.loads(row[0]).get('text',{}).get('body','')
        if isinstance(t,str):p=merge(p,changes(t,p))
    return {**data.get('search_preferences',{}),**p}

def turn(runtime,event,thread,data,text):
    q=norm(text); p=recover(runtime,event,thread,data)
    delta=changes(text,p)
    active=bool(p or delta or SEARCH.search(q) or is_search(text) or RECAP.search(q))
    if not active:return None
    if not (delta or SEARCH.search(q) or is_search(text) or RECAP.search(q)):
        if not p:return None
        if not re.search(r'\b(?:si|vale|ok|de acuerdo|perfecto|adelante|continua|sigue)\b',q):return None
    p=merge(p,delta);data['search_preferences']=p;data['search_memory_v1']=True
    recap=summary(p)
    if RECAP.search(q):return ('Sí. Tengo anotado: '+recap+'.' if recap else 'Todavía no tengo requisitos concretos anotados. ¿Qué estás buscando?'),{}
    missing=[]
    if not p.get('operacion'):missing.append('¿Buscas comprar o alquilar?')
    if not p.get('lugar'):missing.append('¿En qué localidad o zona?')
    if not p.get('precio_max'):missing.append('¿Cuál es tu presupuesto máximo?')
    if missing:return (('Tengo anotado: '+recap+'. ' if recap else 'Claro, te ayudo. ')+missing[0]),{}
    criteria={k:v for k,v in p.items() if k in ('operacion','lugar','precio_max','dormitorios_min','banos_min','extras') and v}
    # Persist before network lookup; never lose a preference on a temporary outage.
    with runtime.s.db() as c:c.execute('INSERT OR REPLACE INTO thread_context VALUES(?,?)',(thread['id'],json.dumps(data,ensure_ascii=False)))
    try: result=catalog(thread['company'],criteria)
    except Exception as exc:
        runtime.issue('search:'+event['id'],'technical','Consulta catálogo pendiente: '+type(exc).__name__)
        return 'Tengo anotado: '+recap+'. Ahora mismo no puedo comprobar el catálogo. ¿Quieres que lo intentemos de nuevo?',{}
    parts=[];guards=[];refs=[]
    from ..connections import gateway
    for record in (result.get('records') or [])[:20]:
        ref=safe_label(record.get('referencia'),70)
        if not ref or ref in refs:continue
        try:
            ctx=gateway('public_context',company_id=thread['company'],reference=ref);ctx['company_id']=thread['company']
            facts=ensure_offer(ctx,ref,criteria['operacion'])
            if not matches_criteria(facts,criteria) or not type_matches(facts,p.get('tipo_preferido')):continue
            line=render_record(facts,criteria['operacion'])
            if not line:continue
            parts.append(f'{len(parts)+1}. {line}');refs.append(ref)
            guards.append({'action':'public_context','event':{'company_id':thread['company'],'reference':ref},'digest':runtime.factual_digest(ctx)})
        except Exception:continue
        if len(parts)==3:break
    data['candidate_refs']=refs
    if not parts:return 'Tengo anotado: '+recap+'. No he podido confirmar inmuebles que cumplan todos esos requisitos en los resultados consultados. ¿Quieres ampliar algún criterio?',{}
    return 'Estas son las opciones que he podido comprobar para tu búsqueda:\n'+'\n'.join(parts)+'\n\n¿Te interesa alguna? Puedes indicarme el número o la referencia.',{'factual_guard':{**guards[0],'alternatives':guards[1:]}}
