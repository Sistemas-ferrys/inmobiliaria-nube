"""Natural-language, read-only catalog search for the private Telegram pilot.

Never passes customer prose to Odoo or emits unverified model-generated property
claims. Persists only structured search preferences, not chat text.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unicodedata

from .connections import ROOT, config
from .response_guard import INJECTION, SENSITIVE, euro, safe_label, safe_number

WORD_NUMBERS = {'un': 1, 'una': 1, 'uno': 1, 'dos': 2, 'tres': 3, 'cuatro': 4,
                'cinco': 5, 'seis': 6, 'siete': 7, 'ocho': 8, 'nueve': 9, 'diez': 10}
AMENITIES = {'piscina': r'\bpiscina\b', 'garaje': r'\bgaraje\b|\bparking\b',
             'terraza': r'\bterraza\b', 'ascensor': r'\bascensor\b',
             'mascotas': r'\bmascotas\b|\bperros?\b|\bgatos?\b'}
CITIES = ['El Puerto de Santa María', 'Jerez de la Frontera', 'Jerez', 'Cádiz', 'Chiclana de la Frontera',
          'San Fernando', 'Puerto Real', 'Rota', 'Valdelagrana', 'Valdevaqueros', 'Córdoba']
SEARCH_WORDS = re.compile(r'\b(?:busco|buscando|buscar|teneis|tienes|ofreceis|opciones|alternativas|parecido|similar|recomendais|disponibles)\b', re.I)
ORDINAL = re.compile(r'\b(?:la |el )?(primera|primero|segunda|segundo|tercera|tercero)\b', re.I)


def norm(value):
    return ''.join(c for c in unicodedata.normalize('NFD', str(value or '').lower())
                   if not unicodedata.combining(c))


def is_search(text):
    q = norm(text)
    return bool(SEARCH_WORDS.search(q) or re.search(r'\b(?:alquiler|comprar|compra|venta)\s+en\b', q)
                or re.search(r'\b(?:quiero|necesito)\s+(?:un|una|otro|otra|algo)\b', q)
                or re.search(r'\bhay\b.{0,60}\b(?:pisos?|casas?|viviendas?|inmuebles?)\b', q))


def _count(text, nouns):
    number = r'(\d{1,2}|un|una|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez)'
    noun = r'(?:' + nouns + r')'
    for pattern in (rf'\b{number}\s+{noun}\b', rf'\b{noun}\s*(?:de|:)?\s*{number}\b'):
        match = re.search(pattern, text)
        if match:
            token = next(x for x in match.groups() if x is not None)
            count = int(token) if token.isdigit() else WORD_NUMBERS.get(token)
            if count is not None and 1 <= count <= 20:
                return count
    return None


def extract(text):
    """Extract only preferences explicitly present in the message."""
    q = norm(text)
    result = {}
    if re.search(r'\b(?:alquiler(?:es)?|alquilar|arrendar|renta)\b', q) or re.search(r'\bal mes\b', q):
        result['operacion'] = 'alquiler'
    elif re.search(r'\b(?:compra|comprar|venta|adquirir)\b', q):
        result['operacion'] = 'venta'
    bedrooms = _count(q, r'dormitorios?|habitaciones?|cuartos?')
    bathrooms = _count(q, r'banos?|aseos?')
    if bedrooms is not None:
        result['dormitorios_min'] = bedrooms
    if bathrooms is not None:
        result['banos_min'] = bathrooms
    budget = re.search(r'\b(?:hasta|presupuesto(?:\s+(?:maximo|de))?|maximo|menos de|no pasar de)\s*(?:unos?\s*)?(\d[\d., ]{1,12})\s*(?:€|euros?)?', q)
    if not budget:
        budget = re.search(r'\b(\d[\d., ]{1,12})\s*(?:€|euros?\b)', q)
    if budget:
        raw = re.sub(r'[^\d]', '', budget.group(1))
        if raw and 100 <= int(raw) <= 100000000:
            result['precio_max'] = int(raw)
    for city in CITIES:
        if norm(city) in q:
            result['lugar'] = city
            break
    if 'lugar' not in result:
        match = re.search(r'\b(?:en|por la zona de|zona de)\s+([a-záéíóúñ][\w\sáéíóúñ-]{2,65}?)(?=\s+(?:con|que|de|hasta|y|para|pero|por menos)|[,.!?]|$)', q)
        if match:
            location = safe_label(match.group(1).strip(), 65)
            if location and norm(location) not in ('una vivienda', 'un piso', 'una casa', 'alquiler', 'venta'):
                result['lugar'] = location
    extras = [k for k, pattern in AMENITIES.items()
              if re.search(pattern, q) and not re.search(r'\b(?:sin|no quiero|no tenga)\s+' + pattern, q)]
    if extras:
        result['extras'] = extras
    return result


def catalog(company_id, criteria):
    """Use the existing Odoo JSON-RPC connector in a read-only Node subprocess."""
    from .deployment import external_allowed, cloud_role
    from .vault import read
    external_allowed('consulta de catálogo Odoo')
    if cloud_role():
        raise ValueError('El catálogo solo puede consultarse desde el agente local privado')
    if company_id not in config().get('companies', []):
        raise ValueError('Empresa no autorizada')
    env = os.environ.copy()
    env.update({k: v for k, v in read().items() if not env.get(k)})
    env['BOT_PYTHON'] = sys.executable
    env['BOT_LOCAL_DATA'] = os.getenv('DATA_DIR', '/private') + '/engine'
    env['ODOO_BOT_PROPERTY_MODEL'] = 'account.analytic.account'
    script = ROOT / 'local-reference' / 'engine' / 'telegram-catalog.mjs'
    proc = subprocess.run(['node', str(script)], input=json.dumps({'company_id': company_id, 'criteria': criteria}),
                          capture_output=True, text=True, env=env, cwd=ROOT, timeout=120)
    try:
        response = json.loads(proc.stdout)
    except (ValueError, TypeError):
        raise ValueError('El catálogo Odoo no respondió correctamente') from None
    if response.get('ok') is not True:
        raise ValueError(str(response.get('error', 'Consulta del catálogo fallida'))[:180])
    return response


def render_record(record, operation=None):
    ref = safe_label(record.get('referencia'))
    if not ref:
        return None
    parts = [ref]
    for field in ('tipo', 'zona', 'municipio'):
        label = safe_label(record.get(field))
        if label and label not in parts:
            parts.append(label)
    for field, title in (('dormitorios', 'dorm.'), ('banos', 'baños')):
        value = safe_number(record.get(field), 50)
        if value is not None and int(value) == value:
            parts.append(f'{int(value)} {title}')
    operation = operation or norm(record.get('operacion'))
    price_field = 'precio_alquiler' if operation == 'alquiler' else 'precio_venta'
    price = euro(record.get(price_field))
    if price:
        parts.append(price + (' /mes' if price_field == 'precio_alquiler' else ''))
    return ' · '.join(parts)[:250]


def _get_state(journal):
    try:
        state = json.loads(journal.get('search_preferences') or '{}')
        return state if isinstance(state, dict) else {}
    except ValueError:
        return {}


def _save_state(journal, state):
    journal.set('search_preferences', json.dumps(state, ensure_ascii=False))


def free_reply(journal, company_id, chat_id, message_id, text, readonly_context):
    """Returns a grounded reply without requiring /ref. No Odoo/Asana writes."""
    q = norm(text.strip())
    if INJECTION.search(text) or SENSITIVE.search(text):
        return 'Por privacidad no puedo facilitar datos internos o personales. Puedo ayudarte a buscar viviendas por zona, precio y características.'
    if re.fullmatch(r'(?:hola|buenas|buenos dias|buenas tardes|buenas noches)[!. ]*', q):
        return '¡Hola! ¿Buscas comprar o alquilar? Cuéntame zona, presupuesto y características, y consultaré los inmuebles de Odoo.'
    if re.fullmatch(r'(?:gracias|muchas gracias|hasta luego|adios)[!. ]*', q):
        return '¡Gracias! Cuando quieras, podemos seguir buscando viviendas.'
    if re.search(r'\b(?:que puedes hacer|como funciona|ayuda)\b', q):
        return 'Puedo buscar inmuebles de Odoo por zona, presupuesto, dormitorios y baños. También puedes indicar /ref REFERENCIA para una ficha concreta.'
    previous = _get_state(journal)
    changes = extract(text)
    if not changes and not previous:
        return 'Claro, cuéntame un poco más: ¿buscas comprar o alquilar, en qué zona y qué presupuesto tienes en mente? Si ya tienes una referencia, también podemos verla.'
    if not changes and previous:
        return 'Podemos ajustar tu búsqueda. ¿Prefieres cambiar la zona, el presupuesto o alguna característica? También podemos pasar de alquiler a compra, o al revés.'
    if 'operacion' in changes and previous.get('operacion') and previous['operacion'] != changes['operacion']:
        previous.pop('precio_max', None)  # Do not carry a rent budget into a purchase search.
    previous.update(changes)
    _save_state(journal, previous)
    if not previous.get('operacion'):
        return 'Entendido. Antes de enseñarte opciones, ¿prefieres buscar un alquiler o comprar?'
    criteria = {k: v for k, v in previous.items() if k in ('operacion', 'dormitorios_min', 'banos_min', 'precio_max', 'lugar', 'extras')}
    result = catalog(company_id, criteria)
    records = result.get('records') or []
    verified = []
    failed_checks = 0
    for record in records:
        ref = safe_label(record.get('referencia'))
        if not ref:
            continue
        try:
            checked = readonly_context(company_id, chat_id, message_id, ref, 'Verificar inmueble antes de recomendar')
            from .conversation_core import ensure_offer
            facts = ensure_offer(checked, ref, criteria['operacion'])
            from .conversation_core import matches_criteria
            if not matches_criteria(facts, criteria):
                failed_checks += 1
                continue
        except Exception:
            failed_checks += 1
            continue
        line = render_record(facts, criteria['operacion'])
        if line:
            verified.append((ref, line))
        if len(verified) == 3:
            break
    journal.set('last_results', json.dumps([ref for ref, _ in verified], ensure_ascii=False))
    if not verified and failed_checks:
        return ('He localizado algunas posibilidades, pero no puedo confirmar todavía sus datos comerciales. '
                'Prefiero comprobarlas antes de recomendártelas.')
    if not verified:
        return ('No he encontrado inmuebles que pueda confirmar con todos esos requisitos. '
                '¿Te parece si ampliamos la zona o flexibilizamos alguna condición? '
                'También puede haber fichas pendientes de completar.')
    message = '¡He encontrado algunas opciones que pueden encajar! Te las dejo aquí:\n' + '\n'.join(
        f'{i}. {line}' for i, (_, line) in enumerate(verified, 1))
    message += '\n\n¿Te interesa alguna? Puedes decir «la primera» o preguntarme por su referencia.'
    if result.get('truncated'):
        message += '\nLa búsqueda es parcial; puede haber más inmuebles.'
    return message


def selected_result(journal, text):
    """Select one of the last results from natural-language ordinal references."""
    match = ORDINAL.search(norm(text))
    if not match:
        return None
    try:
        refs = json.loads(journal.get('last_results') or '[]')
    except ValueError:
        return None
    order = {'primera': 0, 'primero': 0, 'segunda': 1, 'segundo': 1,
             'tercera': 2, 'tercero': 2}
    index = order.get(match.group(1))
    return refs[index] if index is not None and len(refs) > index else None
