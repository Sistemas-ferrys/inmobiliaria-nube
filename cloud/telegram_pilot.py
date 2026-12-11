"""Opt-in, one-chat Telegram commercial pilot.

This is intentionally NOT a Telegram sender in the production WhatsApp/email
pipeline. It reads a real Odoo-approved property through the existing private
engine, uses the existing deterministic response guard, and can create ONE
explicitly authorised test Asana task per property. No Odoo writes.

Never use this service as a public multi-customer Telegram bot.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone

from .community_api import telegram
from .connections import config, gateway
from .core import Store

TOKEN_ENV = 'TELEGRAM_BOT_TOKEN'
REF_PATTERN = re.compile(r'^/ref(?:@\w+)?\s+(.+?)\s*$', re.I)
VISIT_PATTERN = re.compile(r'\b(?:visita|visitar|cita|ver (?:el |la |un |una )?(?:piso|casa|vivienda|inmueble))\b', re.I)


def flag(name):
    return os.getenv(name, 'false').strip().lower() == 'true'


def number(name, required=True):
    raw = os.getenv(name, '').strip()
    if not raw and not required:
        return None
    if not re.fullmatch(r'-?\d{1,20}', raw):
        raise ValueError(name + ' debe ser un ID numérico')
    return int(raw)


def validate():
    """Fail closed: live API access is scoped to this isolated test service."""
    if not flag('TELEGRAM_PILOT_ENABLE'):
        raise RuntimeError('TELEGRAM_PILOT_ENABLE no está activado')
    if os.getenv('DEPLOYMENT_ROLE') != 'trusted-worker' or os.getenv('DEPLOYMENT_ENV') != 'local':
        raise RuntimeError('El piloto solo se permite en el worker privado local')
    if flag('SIMULATION_MODE') or not flag('EXTERNAL_ACTIONS_AUTHORIZED'):
        raise RuntimeError('El piloto requiere autorización local de acciones externas')
    if flag('SEND_ENABLED') or flag('CHATBOT_SEND_ENABLED') or flag('EXTERNAL_WRITES_ENABLED'):
        raise RuntimeError('No activar envíos generales ni escrituras externas en el piloto')
    if not flag('REQUIRE_POSTGRES') or not flag('APP_SCHEMA_MANAGED'):
        raise RuntimeError('Se requiere PostgreSQL con esquema migrado')
    if flag('ENABLE_APPROVED_CAMPAIGNS') or flag('ALLOW_UNGUARDED_AI_TEXT'):
        raise RuntimeError('Campañas y texto de IA sin filtro deben permanecer desactivados')
    if os.getenv('AI_PROVIDER', 'ollama') != 'ollama' or not flag('OLLAMA_ENABLED'):
        raise RuntimeError('Este piloto solo permite Ollama local')
    if os.getenv('OLLAMA_URL') != 'http://host.docker.internal:11434':
        raise RuntimeError('Ollama debe usar la conexión local privada')
    chat_id = number('TELEGRAM_PILOT_CHAT_ID')
    second_chat_id = number('TELEGRAM_PILOT_EXTRA_CHAT_ID', required=False)
    company_id = number('TELEGRAM_PILOT_COMPANY_ID')
    if chat_id <= 0 or company_id <= 0:
        raise RuntimeError('El chat de prueba debe ser privado y la compañía positiva')
    if second_chat_id is not None and (second_chat_id <= 0 or second_chat_id == chat_id):
        raise RuntimeError('El segundo chat debe tener un ID privado positivo y distinto del principal')
    allowed_chats = (chat_id,) if second_chat_id is None else (chat_id, second_chat_id)
    if len(allowed_chats) > 1 and flag('TELEGRAM_PILOT_ASANA_WRITES'):
        raise RuntimeError('Mantén Asana desactivada mientras haya dos chats de prueba')
    if company_id not in config().get('companies', []):
        raise RuntimeError('La compañía no figura en la configuración privada autorizada')
    if flag('TELEGRAM_PILOT_ASANA_WRITES'):
        project = number('TELEGRAM_PILOT_ASANA_PROJECT_ID')
        assignee = number('TELEGRAM_PILOT_ASANA_ASSIGNEE_ID')
        if project <= 0 or assignee <= 0:
            raise RuntimeError('Asana necesita proyecto de pruebas y responsable explícitos')
    from .vault import get
    if not get(TOKEN_ENV):
        raise RuntimeError('Falta TELEGRAM_BOT_TOKEN en el entorno privado')
    if not all(get(k) for k in ('ODOO_URL', 'ODOO_DB', 'ODOO_LOGIN', 'ODOO_API_KEY')):
        raise RuntimeError('Falta la conexión privada a Odoo')
    return allowed_chats, company_id


def safe_ref(value):
    from .response_guard import safe_label
    ref = safe_label(value, 70)
    if not ref:
        raise ValueError('Referencia no válida. Usa /ref seguido de la referencia pública exacta')
    return ref


class Journal:
    """Separate, private, persistent SQLite journal; no chat bodies or secrets."""
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path), timeout=15)
        self.db.row_factory = sqlite3.Row
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass
        with self.db:
            self.db.executescript('''
                CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS messages (
                    update_id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL, status TEXT NOT NULL,
                    error_type TEXT NOT NULL DEFAULT '', created TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tasks (
                    ref TEXT PRIMARY KEY, state TEXT NOT NULL,
                    remote_id TEXT NOT NULL DEFAULT '', created TEXT NOT NULL
                );
            ''')

    def get(self, key):
        row = self.db.execute('SELECT value FROM state WHERE key=?', (key,)).fetchone()
        return row['value'] if row else None

    def set(self, key, value):
        with self.db:
            self.db.execute('INSERT INTO state(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, str(value)))

    def start(self, update_id, chat_id, message_id):
        with self.db:
            return bool(self.db.execute(
                'INSERT OR IGNORE INTO messages(update_id,chat_id,message_id,status,created) VALUES(?,?,?,?,?)',
                (update_id, chat_id, message_id, 'processing', datetime.now(timezone.utc).isoformat())
            ).rowcount)

    def status(self, update_id, status, error_type=''):
        with self.db:
            self.db.execute('UPDATE messages SET status=?,error_type=? WHERE update_id=?', (status, error_type[:60], update_id))

    def task_state(self, ref):
        row = self.db.execute('SELECT state FROM tasks WHERE ref=?', (ref,)).fetchone()
        return row['state'] if row else None

    def task_claim(self, ref):
        with self.db:
            return bool(self.db.execute(
                'INSERT OR IGNORE INTO tasks(ref,state,created) VALUES(?,?,?)',
                (ref, 'creating', datetime.now(timezone.utc).isoformat())
            ).rowcount)

    def task_result(self, ref, state, remote_id=''):
        with self.db:
            self.db.execute('UPDATE tasks SET state=?,remote_id=? WHERE ref=?', (state, str(remote_id), ref))


class ChatJournal:
    """Isolate each additional chat's property, filters and result selections."""
    def __init__(self, shared_journal, chat_id):
        self.shared_journal = shared_journal
        self.prefix = f'chat:{chat_id}:'

    def get(self, key):
        return self.shared_journal.get(self.prefix + key)

    def set(self, key, value):
        return self.shared_journal.set(self.prefix + key, value)

    def task_state(self, ref):
        return self.shared_journal.task_state(ref)

    def task_claim(self, ref):
        return self.shared_journal.task_claim(ref)

    def task_result(self, ref, state, remote_id=''):
        return self.shared_journal.task_result(ref, state, remote_id)


def readonly_context(company_id, chat_id, message_id, ref, text):
    """Existing Odoo engine 'context' is read-only; never call reserve/confirm.

    The engine does not yet accept Telegram as a commercial channel. Use a
    synthetic, non-routable identity solely for this read-only test. Never
    persist it in Odoo or use it to send email.
    """
    alias = hashlib.sha256(str(chat_id).encode()).hexdigest()[:16]
    event = {
        'id_evento': f'telegram-pilot:{chat_id}:{message_id}',
        'company_id': company_id,
        'canal': 'correo', 'canal_respuesta': 'correo',
        'correo': f'telegram-pilot-{alias}@example.invalid',
        'nombre': 'Prueba privada de Telegram',
        'referencia': ref, 'consulta': text[:4000],
        'fecha': datetime.now(timezone.utc).isoformat(),
        'finalidad': 'atencion',
    }
    ctx = gateway('context', event=event)
    prop = ctx.get('property') or {}
    if ctx.get('allowed') is not True or prop.get('ofertable') is not True:
        raise ValueError('Inmueble no habilitado para respuesta automática en Odoo')
    if str((prop.get('values') or {}).get('referencia', '')).strip() != ref:
        raise ValueError('La referencia devuelta por Odoo no coincide')
    ctx['company_id'] = company_id
    from .conversation_core import ensure_offer
    ensure_offer(ctx,ref)
    return ctx


def create_test_task(journal, ref, company_id):
    """One task per reference, no automatic retry after an uncertain POST."""
    if not flag('TELEGRAM_PILOT_ASANA_WRITES'):
        return 'disabled'
    state = journal.task_state(ref)
    if state:
        return state
    if not journal.task_claim(ref):
        return journal.task_state(ref) or 'uncertain'
    from .asana_followup import Asana
    api = Asana()
    project = number('TELEGRAM_PILOT_ASANA_PROJECT_ID')
    assignee = number('TELEGRAM_PILOT_ASANA_ASSIGNEE_ID')
    try:
        # Validate exact configured destinations before any mutation.
        api.call('/projects/' + str(project))
        api.call('/users/' + str(assignee))
        result = api.call('/tasks', {
            'name': '[PRUEBA TELEGRAM] Solicitud de visita - ' + ref,
            'projects': [str(project)],
            'assignee': str(assignee),
            'notes': ('PRUEBA CONTROLADA. No es una cita confirmada.\n'
                      f'Empresa Odoo: {company_id}\nReferencia pública: {ref}\n'
                      'Origen: chat privado autorizado de Telegram.\n'
                      'Acción: revisar manualmente la solicitud antes de contactar.'),
        })
        gid = result.get('gid')
        if not gid:
            raise ValueError('Asana no confirmó el ID de la tarea')
        journal.task_result(ref, 'done', gid)
        return 'done'
    except Exception:
        journal.task_result(ref, 'uncertain')
        return 'uncertain'


def compose_reply(journal, store, company_id, chat_id, message_id, text):
    text = text.strip()
    if not text:
        return 'Solo puedo procesar mensajes de texto en esta prueba.', False
    if len(text) > 3500:
        return 'El mensaje es demasiado largo para esta prueba. Envíame una consulta más breve.', False
    if re.fullmatch(r'/start(?:@\w+)?|/ayuda(?:@\w+)?', text, re.I):
        return ('¡Hola! Soy el asistente virtual de Patrimonio Plus. '
                'Puedo ayudarte a encontrar una vivienda para comprar o alquilar. '
                'Cuéntame la zona, el presupuesto o las características que buscas y lo vemos. '
                'También puedes escribir /ref REFERENCIA si ya tienes un inmueble en mente. '
                'Las visitas las confirma el equipo comercial.'), False
    if re.fullmatch(r'/estado(?:@\w+)?', text, re.I):
        ref = journal.get('ref')
        if ref:
            return 'Referencia seleccionada: ' + ref, False
        from .telegram_search import _get_state
        prefs = _get_state(journal)
        return ('Búsqueda activa: ' + ', '.join(f'{k}={v}' for k, v in prefs.items()) if prefs
                else 'Sin inmueble seleccionado. Puedes buscar libremente o usar /ref REFERENCIA.'), False
    if re.fullmatch(r'/reset(?:@\w+)?', text, re.I):
        journal.set('ref', '')
        journal.set('search_preferences', '{}')
        journal.set('last_results', '[]')
        return 'Listo, he borrado la búsqueda anterior. ¿Qué tipo de vivienda te gustaría encontrar?', False
    match = REF_PATTERN.fullmatch(text)
    if match:
        ref = safe_ref(match.group(1))
        readonly_context(company_id, chat_id, message_id, ref, 'Comprobar ficha pública aprobada')
        journal.set('ref', ref)
        return ('He encontrado el inmueble ' + ref + ' en nuestra cartera. ¿Qué te gustaría saber sobre él?'), False
    if text.startswith('/'):
        return 'Comando no reconocido. Usa /ref REFERENCIA, /estado, /reset o /ayuda.', False
    from .conversation_core import general_reply, _known_intent, reference_in_question, status_question, factual_price, ensure_offer
    if _known_intent(text) == 'human':
        # Durable local handoff, with no claim of a remote commercial notification.
        key = 'handoff:' + str(company_id) + ':' + str(chat_id)
        journal.set(key, json.dumps({'state':'pending','message_id':message_id,
                    'created':datetime.now(timezone.utc).isoformat()}))
        if hasattr(store, 'incident'):
            store.incident('telegram-handoff:' + str(company_id) + ':' + hashlib.sha256(key.encode()).hexdigest()[:24],
                           'commercial', 'Solicitud de atención humana de Telegram; revisar piloto privado.')
        return ('He guardado tu solicitud de atención humana para revisión. El tiempo de respuesta depende del horario del equipo comercial. '
                'Este piloto no puede transferir el chat ni confirmar un aviso externo.'), False
    if status_question(text):
        return ('Los inmuebles ya alquilados o vendidos no se ofrecen como disponibles. '
                'Puedo consultar la cartera disponible; ¿buscas comprar o alquilar y en qué zona?'), False
    explicit_ref = reference_in_question(text)
    if explicit_ref:
        ref = safe_ref(explicit_ref)
        ctx = readonly_context(company_id, chat_id, message_id, ref, text)
        # A known discrepancy is kept for human verification, never guessed.
        try:
            ensure_offer(ctx, ref)
        except ValueError:
            return ('La ficha de ' + ref + ' necesita una revisión comercial; no puedo confirmar su operación o precio todavía.'), False
        journal.set('ref', ref)
        price = factual_price(ctx, text)
        if price:
            return price, False
    general = general_reply(store, text, message_id, has_reference=bool(journal.get('ref')),
                            has_search=bool(journal.get('search_preferences') and journal.get('search_preferences') != '{}'),company=company_id)
    if general is not None:
        return general, False
    from .telegram_search import free_reply, is_search, selected_result
    selected = selected_result(journal, text)
    if selected:
        readonly_context(company_id, chat_id, message_id, selected, 'Verificar selección de inmueble')
        journal.set('ref', selected)
        if VISIT_PATTERN.search(text):
            task = create_test_task(journal, selected, company_id)
            if task == 'done':
                return ('He registrado una tarea de PRUEBA en Asana para ' + selected + '. La visita no está confirmada.'), True
            return ('He registrado tu interés por ' + selected + ' en esta conversación de prueba. '
                    'No se ha confirmado ninguna visita ni se ha creado una tarea en Asana.'), True
        if len(text.split()) <= 3:
            return 'Perfecto, nos centramos en ' + selected + '. ¿Quieres conocer sus características o te interesa visitarlo?', False
    ref = journal.get('ref')
    if not ref or (is_search(text) and not selected):
        if is_search(text):
            journal.set('ref', '')
        return free_reply(journal, company_id, chat_id, message_id, text, readonly_context), False
    ctx = readonly_context(company_id, chat_id, message_id, ref, text)
    try:
        ensure_offer(ctx, ref)
    except ValueError:
        return 'La ficha necesita revisión comercial antes de ofrecer sus datos.', False
    price = factual_price(ctx, text)
    if price:
        return price, False
    from .ai import generate
    answer, _usage = generate(store, ctx, text, 'Asistente virtual comercial')
    reply = str(answer['texto']).strip()
    visit = answer.get('motivo') == 'Solicita visita' and bool(VISIT_PATTERN.search(text))
    if visit:
        task = create_test_task(journal, ref, company_id)
        suffix = {
            'done': 'He registrado una tarea de PRUEBA en Asana. La visita no está confirmada.',
            'disabled': 'Asana todavía no está habilitado para crear tareas en esta prueba; no se ha registrado una cita.',
            'uncertain': 'El resultado de Asana es incierto; hay que revisarlo manualmente antes de repetir la solicitud.',
            'creating': 'La tarea de Asana está pendiente de comprobación; no se creará otra automáticamente.',
        }.get(task, 'Ya existe una tarea de prueba para esta referencia; no he creado otra.')
        reply += '\n\n' + suffix
    return reply, visit


def send_once(journal, update_id, chat_id, text):
    if not text or len(text) > 4096:
        raise ValueError('Respuesta Telegram vacía o demasiado larga')
    journal.status(update_id, 'sending')
    try:
        telegram('sendMessage', TOKEN_ENV, {
            'chat_id': chat_id, 'text': text,
            'protect_content': True, 'link_preview_options': {'is_disabled': True},
        })
    except Exception:
        journal.status(update_id, 'uncertain', 'TelegramSend')
        raise
    journal.status(update_id, 'sent')


def process_update(journal, store, update, allowed_chats, company_id):
    if isinstance(allowed_chats, int):
        allowed_chats = (allowed_chats,)  # Backward-compatible internal test invocation.
    update_id = update['update_id']
    message = update.get('message')
    if not isinstance(message, dict):
        return
    chat = message.get('chat') or {}
    sender = message.get('from') or {}
    chat_id = chat.get('id')
    if (chat.get('type') != 'private' or chat_id not in allowed_chats
            or sender.get('id') != chat_id or sender.get('is_bot')):
        return
    message_id = message.get('message_id')
    if not isinstance(message_id, int):
        return
    if not journal.start(update_id, chat_id, message_id):
        return  # Never blindly repeat a possibly delivered response.
    try:
        chat_journal = journal if chat_id == allowed_chats[0] else ChatJournal(journal, chat_id)
        reply, _visit = compose_reply(chat_journal, store, company_id, chat_id,
                                      message_id, message.get('text') or '')
    except Exception as exc:
        journal.status(update_id, 'failed', type(exc).__name__)
        reply = ('Ahora mismo no he podido comprobar esa información con seguridad. '
                 'Prefiero no darte datos sin verificar. Puedes intentarlo de nuevo más tarde '
                 'o solicitar atención del equipo comercial. No se ha confirmado ninguna visita.')
    try:
        send_once(journal, update_id, chat_id, reply)
    except Exception as exc:
        # No retry: Telegram might have delivered the message despite an error.
        print('Telegram: envío pendiente de comprobación (' + type(exc).__name__ + ')', flush=True)


def check_services():
    allowed_chats, company = validate()
    bot = telegram('getMe', TOKEN_ENV)
    webhook = telegram('getWebhookInfo', TOKEN_ENV)
    if webhook.get('url'):
        raise RuntimeError('Hay un webhook Telegram configurado; getUpdates no puede funcionar simultáneamente')
    print('Telegram: conectado (' + str(bot.get('username', 'bot')) + ')')
    print('Chats autorizados: ' + ', '.join(map(str, allowed_chats)) + '; empresa autorizada: ' + str(company))
    if flag('TELEGRAM_PILOT_ASANA_WRITES'):
        from .asana_followup import Asana
        api = Asana()
        api.call('/projects/' + str(number('TELEGRAM_PILOT_ASANA_PROJECT_ID')))
        api.call('/users/' + str(number('TELEGRAM_PILOT_ASANA_ASSIGNEE_ID')))
        print('Asana: proyecto y responsable accesibles; tareas de prueba AUTORIZADAS')
    else:
        print('Asana: creación de tareas desactivada')
    print('Odoo: credenciales presentes; consulta real pendiente de /ref REFERENCIA')


def discover():
    from .vault import get
    if not get(TOKEN_ENV):
        raise RuntimeError('Falta TELEGRAM_BOT_TOKEN')
    results = telegram('getUpdates', TOKEN_ENV, {'limit': 100, 'timeout': 0, 'allowed_updates': ['message']})
    ids = sorted({str(m['chat']['id']) for u in results
                  if (m := u.get('message')) and m.get('chat', {}).get('type') == 'private'
                  and m.get('from', {}).get('id') == m['chat']['id']})
    print('IDs de chats privados que han escrito al bot: ' + (', '.join(ids) if ids else 'ninguno; escribe /start al bot y repite'))


def run():
    allowed_chats, company_id = validate()
    root = Path(os.getenv('DATA_DIR', '/private'))
    root.mkdir(parents=True, exist_ok=True)
    lock_path = root / 'telegram-pilot.lock'
    with open(lock_path, 'a') as lock:
        os.chmod(lock_path, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Ya hay un piloto de Telegram ejecutándose')
        check_services()
        journal = Journal(root / 'telegram-pilot.sqlite')
        store = Store(root / 'cloud.sqlite')
        if journal.get('cursor') is None:
            # Drop historical updates deliberately: only new messages after start.
            recent = telegram('getUpdates', TOKEN_ENV, {
                'offset': -1, 'limit': 1, 'timeout': 0,
                'allowed_updates': ['message'],
            })
            journal.set('cursor', recent[-1]['update_id'] + 1 if recent else 0)
            print('Piloto iniciado: mensajes anteriores ignorados. Envía ahora /start.', flush=True)
        while True:
            cursor = int(journal.get('cursor') or '0')
            try:
                updates = telegram('getUpdates', TOKEN_ENV, {
                    'offset': cursor, 'limit': 20, 'timeout': 10,
                    'allowed_updates': ['message'],
                })
                for update in updates:
                    uid = update['update_id']
                    if uid < cursor:
                        continue
                    try:
                        process_update(journal, store, update, allowed_chats, company_id)
                    except Exception as exc:
                        print('Telegram: actualización en revisión (' + type(exc).__name__ + ')', flush=True)
                    # Acknowledge after durable status; no blind resend on failure.
                    cursor = uid + 1
                    journal.set('cursor', cursor)
            except KeyboardInterrupt:
                raise
            except Exception as exc:
                print('Telegram: lectura temporalmente no disponible (' + type(exc).__name__ + ')', flush=True)
                time.sleep(15)


def main():
    parser = argparse.ArgumentParser(description='Piloto privado Telegram/Odoo/Asana')
    parser.add_argument('--check', action='store_true', help='Verificar configuración y permisos, sin enviar')
    parser.add_argument('--discover', action='store_true', help='Mostrar IDs privados sin consumir mensajes')
    args = parser.parse_args()
    try:
        if args.discover:
            discover()
        elif args.check:
            check_services()
        else:
            run()
    except KeyboardInterrupt:
        print('Piloto detenido')
    except Exception as exc:
        print('Piloto detenido: ' + type(exc).__name__ + ' - ' + str(exc)[:180], file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
