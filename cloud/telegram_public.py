"""Opt-in limited public Telegram beta: private chats only, no CRM/Asana writes.

Separate from the existing pilot. Uses the guarded read-only Odoo / Ollama
conversation implementation and a per-chat journal. Not a multi-company router.
"""
import argparse
import fcntl
import hashlib
import os
from pathlib import Path
import re
import sys
import time
from datetime import datetime, timezone

from .community_api import telegram
from .connections import config
from .core import Store
from .telegram_pilot import Journal, ChatJournal, compose_reply, send_once, flag, number

TOKEN_ENV = 'TELEGRAM_BOT_TOKEN'


def validate():
    if not flag('TELEGRAM_PUBLIC_ENABLE'):
        raise RuntimeError('TELEGRAM_PUBLIC_ENABLE no está activado')
    if os.getenv('DEPLOYMENT_ROLE') != 'trusted-worker' or os.getenv('DEPLOYMENT_ENV') != 'local':
        raise RuntimeError('Solo trabajador privado local autorizado')
    if flag('SIMULATION_MODE') or not flag('EXTERNAL_ACTIONS_AUTHORIZED'):
        raise RuntimeError('Falta autorización limitada de la API de Telegram')
    if any(flag(k) for k in ('SEND_ENABLED', 'CHATBOT_SEND_ENABLED', 'EXTERNAL_WRITES_ENABLED',
                             'ENABLE_APPROVED_CAMPAIGNS', 'ALLOW_UNGUARDED_AI_TEXT',
                             'TELEGRAM_PILOT_ASANA_WRITES')):
        raise RuntimeError('Deben permanecer desactivados campañas, Asana y escrituras externas')
    if not flag('REQUIRE_POSTGRES') or not flag('APP_SCHEMA_MANAGED'):
        raise RuntimeError('Se requiere esquema PostgreSQL migrado')
    if os.getenv('AI_PROVIDER', 'ollama') != 'ollama' or not flag('OLLAMA_ENABLED'):
        raise RuntimeError('Solo se admite Ollama local')
    if os.getenv('OLLAMA_URL') != 'http://host.docker.internal:11434':
        raise RuntimeError('Ollama debe utilizar la conexión local privada')
    company = number('TELEGRAM_PUBLIC_COMPANY_ID')
    if company <= 0 or company not in config().get('companies', []):
        raise RuntimeError('Empresa de consulta no autorizada')
    from .vault import get
    if not get(TOKEN_ENV) or not all(get(k) for k in ('ODOO_URL', 'ODOO_DB', 'ODOO_LOGIN', 'ODOO_API_KEY')):
        raise RuntimeError('Faltan credenciales privadas Telegram / Odoo')
    return company


def admission(journal, chat_id, now=None):
    """Allow up to 12 messages/hour and 40/day per chat; persist in SQLite.

    No message text is stored; throttled messages are silently ignored except
    the first over-limit event in each hour to avoid reply-amplification.
    """
    now = int(time.time() if now is None else now)
    hour = now // 3600
    day = now // 86400
    base = hashlib.sha256(str(chat_id).encode()).hexdigest()[:24]
    hour_key = 'rl:h:' + base + ':' + str(hour)
    day_key = 'rl:d:' + base + ':' + str(day)
    with journal.db:
        def get(k):
            row = journal.db.execute('SELECT value FROM state WHERE key=?', (k,)).fetchone()
            return int(row['value']) if row else 0
        h, d = get(hour_key), get(day_key)
        if h >= 12 or d >= 40:
            
            if h == 12:
                journal.db.execute('INSERT INTO state(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (hour_key, '13'))
                return 'notify'
            return 'silent'
        for key, value in ((hour_key, h + 1), (day_key, d + 1)):
            journal.db.execute('INSERT INTO state(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, str(value)))
        return 'allow'


def erase_chat(journal, chat_id):
    """Remove structured chat preferences and transport metadata (not Odoo)."""
    prefix = 'chat:' + str(chat_id) + ':'
    with journal.db:
        journal.db.execute('DELETE FROM state WHERE key LIKE ?', (prefix + '%',))
        journal.db.execute('DELETE FROM messages WHERE chat_id=?', (chat_id,))


def handle_update(journal, store, update, company):
    message = update.get('message')
    if not isinstance(message, dict):
        return
    chat = message.get('chat') or {}
    sender = message.get('from') or {}
    chat_id = chat.get('id')
    if (chat.get('type') != 'private' or not isinstance(chat_id, int) or chat_id <= 0 or
            sender.get('id') != chat_id or sender.get('is_bot')):
        return
    uid, mid = update.get('update_id'), message.get('message_id')
    if not isinstance(uid, int) or not isinstance(mid, int):
        return
    if not journal.start(uid, chat_id, mid):
        return
    text = message.get('text')
    try:
        if not isinstance(text, str):
            reply = 'Por ahora solo puedo atender mensajes de texto.'
        elif re.fullmatch(r'/privacidad(?:@\w+)?', text.strip(), re.I):
            reply = ('Este servicio guarda preferencias de búsqueda por chat y metadatos de entrega para evitar duplicados. '
                     'No envíes documentos personales, contraseñas ni información sensible. '
                     'Escribe /borrar para eliminar las preferencias de esta conversación.')
        elif re.fullmatch(r'/borrar(?:@\w+)?', text.strip(), re.I):
            erase_chat(journal, chat_id)
            journal.start(uid, chat_id, mid)
            reply = ('He eliminado las preferencias de búsqueda y los metadatos locales de este chat. '
                     'No modifica datos existentes en Telegram ni en Odoo.')
        else:
            decision = admission(journal, chat_id)
            if decision == 'silent':
                journal.status(uid, 'rate_limited')
                return
            if decision == 'notify':
                reply = 'Has alcanzado el límite temporal de consultas. Prueba de nuevo más tarde.'
            elif len(text) > 1500:
                reply = 'Por favor, resume tu consulta en menos de 1.500 caracteres.'
            elif re.fullmatch(r'/start(?:@\w+)?', text.strip(), re.I):
                reply = ('Hola, soy el asistente virtual de Patrimonio Plus. Puedo orientar sobre inmuebles '
                         'con información comercial verificada. Las visitas y la disponibilidad deben confirmarse '
                         'con nuestro equipo. No compartas datos sensibles. Usa /privacidad o /borrar.')
            else:
                # Explicitly separate preferences for every customer, including the first.
                reply, _ = compose_reply(ChatJournal(journal, chat_id), store,
                                         company, chat_id, mid, text)
        send_once(journal, uid, chat_id, reply)
    except Exception as exc:
        journal.status(uid, 'failed', type(exc).__name__)
        # No automatic resend after a possible delivery or a provider error.
        print('Telegram público: incidencia ' + type(exc).__name__, flush=True)


def check():
    company = validate()
    bot = telegram('getMe', TOKEN_ENV)
    hook = telegram('getWebhookInfo', TOKEN_ENV)
    if hook.get('url'):
        raise RuntimeError('Existe webhook activo: no se puede usar getUpdates simultáneamente')
    print('Telegram público: conexión OK, bot @' + str(bot.get('username', 'desconocido')))
    print('Empresa de consulta: ' + str(company) + '; mensajes privados de todos los usuarios')
    print('Odoo solo lectura; Asana, campañas y envíos generales desactivados')
    print('NOTA: comprobar lector getUpdates previo y privacidad antes de abrir a clientes reales')


def run():
    company = validate()
    root = Path(os.getenv('DATA_DIR', '/private'))
    root.mkdir(parents=True, exist_ok=True)
    with open(root / 'telegram-public.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check()
        journal = Journal(root / 'telegram-public.sqlite')
        store = Store(root / 'cloud.sqlite')
        if journal.get('cursor') is None:
            latest = telegram('getUpdates', TOKEN_ENV, {
                'offset': -1, 'limit': 1, 'timeout': 0, 'allowed_updates': ['message']})
            journal.set('cursor', latest[-1]['update_id'] + 1 if latest else 0)
            print('Servicio iniciado. Mensajes anteriores ignorados.', flush=True)
        while True:
            try:
                cursor = int(journal.get('cursor') or '0')
                updates = telegram('getUpdates', TOKEN_ENV, {
                    'offset': cursor, 'limit': 20, 'timeout': 10, 'allowed_updates': ['message']})
                for item in updates:
                    uid = item.get('update_id')
                    if not isinstance(uid, int) or uid < cursor:
                        continue
                    handle_update(journal, store, item, company)
                    cursor = uid + 1
                    journal.set('cursor', cursor)
            except KeyboardInterrupt:
                raise
            except Exception as exc:
                print('Telegram público: lectura temporalmente no disponible ' + type(exc).__name__, flush=True)
                time.sleep(15)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    try:
        check() if args.check else run()
    except Exception as exc:
        print('Telegram público detenido: ' + type(exc).__name__ + ' - ' + str(exc)[:140], file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
