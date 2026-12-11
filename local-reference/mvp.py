"""Operador local v2. El navegador de Claude realiza los envíos."""
import argparse
import hashlib
import json
import os
import sqlite3
import shutil
import subprocess
import sys
from node_runtime import find_node
from contextlib import contextmanager, closing
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ADMIN = {'setup', 'enable', 'unlock', 'resolve', 'resolve_task', 'recover_claim', 'recover_identity', 'resolve_notice', 'configure_policy', 'answer_question'}


def require(value, message):
    if not value:
        raise ValueError(message)
    return value


def load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def save_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temp, path)


def load_env(path):
    if not Path(path).is_file():
        return
    pending = {}
    for line in Path(path).read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        require('=' in line, 'Línea inválida en .env (no se muestra su contenido)')
        name, value = line.split('=', 1)
        name, value = name.strip(), value.strip()
        require(name.isidentifier(), 'Nombre inválido en .env')
        if value[:1] in ('"', "'"):
            require(len(value) >= 2 and value[-1] == value[0], 'Comillas sin cerrar en .env')
            value = value[1:-1]
        if value:
            pending[name] = value
    for name, value in pending.items():
        os.environ.setdefault(name, value)


def settings():
    load_env(ROOT / '.env')
    config = load_json(ROOT / 'config.json') if (ROOT / 'config.json').exists() else {}
    config.setdefault('company_id', None)
    config.setdefault('dry_run', True)
    config.setdefault('data_dir', 'data')
    require(type(config['dry_run']) is bool, 'dry_run debe ser booleano')
    require(not Path(config['data_dir']).is_absolute() and '..' not in Path(config['data_dir']).parts, 'data_dir debe estar dentro de esta carpeta')
    return config


class Gateway:
    """Direct local engine; no HTTP listener, hosting or external gateway."""
    def __init__(self, config=None):
        self.config = config or settings()

    def call(self, action, **values):
        node = require(find_node(ROOT), 'No encuentro Node.js. Copia Node 22 o superior en Preparar_PC\\node-vVERSION-win-x64, con node.exe dentro, o instálalo en Windows.')
        child_env = os.environ.copy()
        child_env['BOT_PYTHON'] = sys.executable
        child_env['BOT_LOCAL_DATA'] = str(ROOT / self.config.get('data_dir', 'data'))
        for key, name in [('property_model', 'ODOO_BOT_PROPERTY_MODEL'), ('field_mapping', 'ODOO_BOT_FIELDS'), ('process_from', 'ODOO_BOT_PROCESS_FROM')]:
            if self.config.get(key):
                value = self.config[key]
                child_env[name] = json.dumps(value, ensure_ascii=False) if isinstance(value, dict) else str(value)
        body = json.dumps({'action': action, **values}, ensure_ascii=False)
        try:
            result = subprocess.run([node, str(ROOT / 'engine/direct.mjs')], input=body, text=True, encoding='utf-8', stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=child_env, cwd=ROOT, timeout=600 if action == 'setup' else 180)
        except subprocess.TimeoutExpired:
            raise RuntimeError('Motor local agotó el tiempo. Revisar pendientes y bloqueo; no repetir el envío.') from None
        try:
            data = json.loads(result.stdout)
        except (ValueError, TypeError):
            raise RuntimeError('Motor local no respondió correctamente. Comprueba Python y Node; no repetir el envío.') from None
        require(result.returncode == 0 and data.get('ok'), data.get('error') or 'La operación local no se confirmó')
        return data


class State:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY,state TEXT NOT NULL,event TEXT NOT NULL,error TEXT NOT NULL DEFAULT "")')
            db.execute('CREATE TABLE IF NOT EXISTS reviews (id TEXT PRIMARY KEY,event TEXT NOT NULL,reason TEXT NOT NULL)')
            columns = {r[1] for r in db.execute('PRAGMA table_info(events)')}
            if 'result' not in columns:
                db.execute('ALTER TABLE events ADD COLUMN result TEXT NOT NULL DEFAULT "{}"')

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            yield db

    def claim(self, key, event):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT state FROM events WHERE id=?', (key,)).fetchone()
            if row and row[0] != 'Bloqueado':
                return False, row[0]
            if row:
                db.execute('UPDATE events SET state=?,event=?,error=? WHERE id=?', ('Preparando', json.dumps(event, ensure_ascii=False), '', key))
            else:
                db.execute('INSERT INTO events (id,state,event) VALUES (?,?,?)', (key, 'Preparando', json.dumps(event, ensure_ascii=False)))
        return True, 'Preparando'

    def set(self, key, state, error='', result=None):
        with self.connect() as db:
            db.execute('UPDATE events SET state=?,error=?,result=? WHERE id=?', (state, error, json.dumps(result or {}, ensure_ascii=False), key))

    def get(self, key):
        with self.connect() as db:
            row = db.execute('SELECT state,event,error,result FROM events WHERE id=?', (key,)).fetchone()
        require(row, 'Evento local no encontrado; consultar pendientes en Odoo')
        return {'state': row[0], 'event': json.loads(row[1]), 'error': row[2], 'result': json.loads(row[3])}

    def pending(self):
        with self.connect() as db:
            return [{'id': r[0], 'estado': r[1], 'incidencia': r[2]} for r in db.execute("SELECT id,state,error FROM events WHERE state NOT IN ('Confirmado','Registrado','Cancelado') ORDER BY rowid")]


def key_for(event):
    return hashlib.sha256(f"{event['company_id']}|{event['canal']}|{event['id_evento']}".encode()).hexdigest()


def normalize(event, config):
    require(isinstance(event, dict), 'Evento debe ser un objeto JSON')
    event = dict(event)
    event.setdefault('company_id', config.get('company_id'))
    require(type(event.get('company_id')) is int and event['company_id'] > 0, 'Selecciona compañía')
    require(event.get('canal') in ['idealista', 'fotocasa', 'habitaclia', 'milanuncios', 'whatsapp', 'correo'], 'Canal no válido')
    require(isinstance(event.get('id_evento'), str) and event['id_evento'].strip(), 'Falta ID estable')
    return event


class Operator:
    def __init__(self, config, gateway, state):
        self.config, self.gateway, self.state = config, gateway, state

    def review(self, event, reason):
        event = normalize(event, self.config)
        key = key_for(event)
        # Persist first: a disconnected CRM cannot acknowledge this incident.
        safe = {k: event[k] for k in ('company_id', 'canal', 'id_evento', 'nombre', 'telefono', 'correo', 'referencia', 'property_id', 'consulta') if k in event}
        with self.state.connect() as db:
            db.execute('INSERT OR REPLACE INTO reviews VALUES (?,?,?)', (key, json.dumps(safe, ensure_ascii=False), str(reason)[:1000]))
        try:
            result = self.gateway.call('incident', event=safe, reason=str(reason)[:1000])
        except Exception:
            return {'ok': True, 'enviar': False, 'continuar': True, 'revision_guardada': False, 'revision_local_pendiente': True, 'id': key}
        with self.state.connect() as db:
            db.execute('DELETE FROM reviews WHERE id=?', (key,))
        return result

    def sync_reviews(self):
        with self.state.connect() as db:
            rows = db.execute('SELECT event,reason FROM reviews ORDER BY rowid LIMIT 100').fetchall()
        results = [self.review(json.loads(event), reason) for event, reason in rows]
        return {'ok': True, 'guardadas': sum(bool(x.get('revision_guardada')) for x in results), 'pendientes': sum(not x.get('revision_guardada') for x in results)}

    def finish(self, key, result, sent):
        state = 'Asana pendiente' if result.get('asana_pending') else result.get('state') or ('Confirmado' if sent else 'Registrado')
        self.state.set(key, state, result.get('incidencia', ''), result)
        return result

    def reserve(self, event, send=True):
        event = normalize(event, self.config)
        key = key_for(event)
        require(send or not event.get('mensaje_enviado'), 'registrar no admite mensaje_enviado')
        if send and self.config.get('dry_run', True):
            return {'ok': True, 'enviar': False, 'simulacion': True, 'id': key, 'contexto': self.gateway.call('context', event=event)}
        claimed, status = self.state.claim(key, event)
        if not claimed:
            if not send and status in ('Registro pendiente', 'Registrando', 'Asana pendiente', 'Registrado'):
                return self.sync(key)
            return {'ok': True, 'enviar': False, 'duplicate': True, 'id': key, 'estado': status}
        try:
            result = self.gateway.call('reserve' if send else 'record', event=event)
        except Exception as exc:
            self.state.set(key, 'Incierto' if send else 'Registro pendiente', str(exc))
            raise
        if send:
            state = 'Reservado' if result.get('enviar') else result.get('state') or 'Bloqueado'
            self.state.set(key, state, result.get('reason', ''), result)
        else:
            self.finish(key, result, False)
        return result

    def confirm(self, key):
        row = self.state.get(key)
        require(row['state'] == 'Reservado', 'Solo confirmar tras comprobar visualmente el mensaje. Para un envío incierto usar resolver.')
        self.state.set(key, 'Confirmando')
        try:
            result = self.gateway.call('confirm', id=key, company_id=row['event']['company_id'])
        except Exception as exc:
            self.state.set(key, 'Confirmando', str(exc))
            raise
        return self.finish(key, result, True)

    def sync(self, key):
        row = self.state.get(key)
        sent = bool(row['event'].get('mensaje_enviado'))
        # Preserve the old v1 Incierto state, but recover inbound-only records.
        require(not sent or row['state'] in ('Confirmando', 'Confirmado', 'Asana pendiente'), 'Envío reservado/incierto: comprobar el chat y usar resolver; no confirmar a ciegas')
        try:
            status = self.gateway.call('status', id=key, company_id=row['event']['company_id'])
            if not status.get('exists'):
                require(not sent, 'Reserva remota ausente: revisión manual requerida')
                result = self.gateway.call('record', event=row['event'])
            else:
                result = self.gateway.call('sync', id=key, company_id=row['event']['company_id'], confirmed=sent)
        except Exception as exc:
            self.state.set(key, row['state'], str(exc), row['result'])
            raise
        return self.finish(key, result, sent)


@contextmanager
def local_lock(directory):
    path = directory / 'operation.lock'
    directory.mkdir(parents=True, exist_ok=True)
    try:
        stream = path.open('x')
    except FileExistsError:
        raise ValueError('Otra operación local o interrupción pendiente. Comprobar procesos antes de retirar data/operation.lock') from None
    try:
        with stream:
            stream.write(str(os.getpid()))
        yield
    finally:
        path.unlink(missing_ok=True)


def configure():
    gateway = Gateway()
    boot = gateway.call('bootstrap')
    config = gateway.config
    for c in boot['companies']:
        print(f"{c['id']}: {c['name']}")
    company = int(input('Compañía predeterminada: '))
    require(company in [c['id'] for c in boot['companies']], 'Compañía no autorizada')
    config['company_id'] = company
    for i, model in enumerate(boot['models'], 1):
        print(f"{i}: {model['name']} ({model['model']})")
    number = int(input('Número del modelo de inmuebles: ')) - 1
    require(0 <= number < len(boot['models']), 'Modelo no válido')
    model = boot['models'][number]['model']
    fields = gateway.call('fields', model=model)['fields']
    if model == 'account.analytic.account':
        mapping = load_json(ROOT / 'campos-inmuebles.json')
        require('name' in fields and 'x_studio_destino_comercial_1' in fields, 'Faltan referencia o destino comercial')
        print('Mapa público automático aplicado. No requiere habilitar inmuebles.')
    else:
        choices = [(name, f) for name, f in fields.items() if f['type'] in ['char', 'text', 'html', 'float', 'integer', 'monetary', 'selection', 'boolean', 'many2one'] and not name.startswith('x_bot_') and name not in ('id', 'create_uid', 'write_uid')]
        for i, (name, field) in enumerate(choices, 1):
            print(f"{i}: {field['string']} ({name})")
        mapping = {}
        for key in ['referencia', 'titulo', 'precio', 'superficie', 'dormitorios', 'banos', 'municipio', 'operacion', 'disponibilidad', 'descripcion', 'enlace_idealista', 'enlace_fotocasa', 'condiciones', 'informacion_autorizada', 'moneda']:
            answer = input(key + ' — número del campo público, Enter si no existe: ').strip()
            if answer:
                n = int(answer) - 1
                require(0 <= n < len(choices), 'Campo no válido')
                require(choices[n][1]['type'] != 'many2one' or key in ('municipio', 'moneda'), 'Relación no pública admitida aquí')
                mapping[key] = choices[n][0]
    require('referencia' in mapping and 'disponibilidad' in mapping, 'Referencia y disponibilidad son obligatorias')
    config.update(property_model=model, field_mapping=mapping, dry_run=True)
    config.setdefault('process_from', datetime.now(timezone.utc).isoformat())
    save_json(ROOT / 'config.json', config)
    print('Configuración local guardada en simulación. Ejecuta preparar.cmd y sesion.cmd; no hay despliegue ni servidor intermedio.')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['instalar-automatizaciones', 'contactos-mensuales', 'candidatos-mensuales', 'fallo-canal', 'alternativas', 'configurar', 'diagnostico', 'preparar', 'catalogo', 'contexto', 'reservar', 'confirmar', 'registrar', 'sincronizar', 'pendientes', 'incierto', 'activar', 'habilitar', 'resolver', 'resolver-asana', 'desbloquear', 'recuperar-creacion', 'recuperar-identidad', 'resolver-aviso', 'sesion', 'politica', 'revisar', 'sincronizar-revisiones', 'responder-consulta'])
    parser.add_argument('--contacto', type=int)
    parser.add_argument('--after', type=int, default=0)
    parser.add_argument('--incidencia')
    parser.add_argument('--criterios')
    parser.add_argument('--offset', type=int, default=0)
    parser.add_argument('--archivo')
    parser.add_argument('--id')
    parser.add_argument('--company', type=int)
    parser.add_argument('--modo', choices=['prueba', 'produccion'])
    parser.add_argument('--referencia')
    parser.add_argument('--inmueble', type=int)
    parser.add_argument('--revisado', action='store_true')
    parser.add_argument('--enviado', choices=['si', 'no'])
    parser.add_argument('--lead', type=int)
    parser.add_argument('--tarea')
    parser.add_argument('--no-creada', '--no-creado', action='store_true')
    parser.add_argument('--token')
    parser.add_argument('--motivo')
    parser.add_argument('--respuesta')
    parser.add_argument('--autor')
    args = parser.parse_args()
    if args.command == 'configurar':
        configure()
        return
    config = settings()
    gateway = Gateway(config)
    state = State(ROOT / config['data_dir'] / 'state.sqlite')
    operator = Operator(config, gateway, state)
    event = normalize(load_json(args.archivo), config) if args.archivo and args.command != 'politica' else None
    company = args.company or config['company_id']
    with local_lock(ROOT / config['data_dir']):
        cmd = args.command
        if cmd == 'sesion':
            policy = gateway.call('policy', company_id=company)
            if not policy.get('perfil') and (ROOT / 'politica.json').is_file():
                saved = load_json(ROOT / 'politica.json')
                if saved.get('perfil'):
                    gateway.call('configure_policy', company_id=company, policy=saved)
                    policy = saved
            if not policy.get('perfil'):
                profile = {k: input(label + ': ').strip() for k, label in [('nombre', 'Nombre comercial autorizado'), ('empresa', 'Inmobiliaria'), ('cargo', 'Cargo'), ('tono', 'Tono de respuesta')]}
                policy = {**load_json(ROOT / 'politica.example.json'), 'perfil': profile}
                gateway.call('configure_policy', company_id=company, policy=policy)
                save_json(ROOT / 'politica.json', policy)
            result = {'ok': True, 'perfil': policy['perfil'], 'aviso': 'Perfil conservado; editar politica.json y ejecutar politica para cambiarlo'}
        elif cmd == 'politica':
            policy = load_json(args.archivo or ROOT / 'politica.json')
            result = gateway.call('configure_policy', company_id=company, policy=policy)
            save_json(ROOT / 'politica.json', policy)
        elif cmd == 'revisar':
            result = operator.review(require(event, 'Falta --archivo'), require(args.motivo, 'Falta --motivo'))
        elif cmd == 'sincronizar-revisiones':
            result = operator.sync_reviews()
        elif cmd == 'responder-consulta':
            result = gateway.call('answer_question', company_id=company, event=require(event, 'Falta --archivo'), id=require(args.id, 'Falta --id'), answer=Path(require(args.respuesta, 'Falta --respuesta con fichero de texto')).read_text(encoding='utf-8-sig'), author=require(args.autor, 'Falta --autor'), revisado=args.revisado)
        elif cmd == 'diagnostico':
            result = gateway.call('diagnostic', company_id=company)
            result['simulacion'] = config['dry_run']
        elif cmd == 'preparar':
            result = gateway.call('setup')
        elif cmd == 'instalar-automatizaciones':
            result = gateway.call('install_automations', company_id=require(company, 'Falta compañía'))
        elif cmd == 'contactos-mensuales':
            result = gateway.call('monthly_contacts', company_id=require(company, 'Falta compañía'), after=args.after)
        elif cmd == 'candidatos-mensuales':
            result = gateway.call('monthly_candidates', company_id=require(company, 'Falta compañía'), contact_id=require(args.contacto, 'Falta --contacto ID'), offset=args.offset)
        elif cmd == 'fallo-canal':
            require(not config['dry_run'], 'En simulación no se retiran medios ni contactos')
            result = gateway.call('channel_failure', company_id=require(company, 'Falta compañía'), failure=load_json(require(args.incidencia, 'Falta --incidencia archivo.json')))
        elif cmd == 'alternativas':
            result = gateway.call('alternatives', company_id=require(company, 'Falta compañía'), criteria=load_json(require(args.criterios, 'Falta --criterios')), offset=args.offset)
        elif cmd == 'catalogo':
            result = gateway.call('catalog', company_id=require(company, 'Falta compañía'), referencia=args.referencia, offset=args.offset)
            result['aviso'] = 'Máximo 100 fichas; buscar referencia exacta para ahorrar contexto'
        elif cmd == 'contexto':
            try:
                result = gateway.call('context', event=require(event, 'Falta --archivo'))
            except Exception as exc:
                result = operator.review(require(event, 'Falta --archivo'), str(exc))
        elif cmd in ('reservar', 'registrar'):
            try:
                result = operator.reserve(require(event, 'Falta --archivo'), cmd == 'reservar')
            except Exception as exc:
                result = operator.review(require(event, 'Falta --archivo'), str(exc))
        elif cmd == 'confirmar':
            result = operator.confirm(require(args.id, 'Falta --id'))
        elif cmd == 'sincronizar':
            result = operator.sync(require(args.id, 'Falta --id'))
        elif cmd == 'incierto':
            row = state.get(require(args.id, 'Falta --id'))
            state.set(args.id, 'Incierto')
            result = gateway.call('uncertain', id=args.id, company_id=row['event']['company_id'])
        elif cmd == 'pendientes':
            with state.connect() as db:
                reviews = db.execute('SELECT id,reason FROM reviews').fetchall()
            result = {'ok': True, 'locales': state.pending(), 'revisiones_locales': [{'id': k, 'motivo': reason} for k, reason in reviews]}
            try:
                pending = gateway.call('pending', company_id=require(company, 'Falta compañía'))
                result['odoo'], result['hay_mas'] = pending['records'], pending.get('has_more', False)
            except Exception as exc:
                result['incidencia_motor'] = str(exc)
        elif cmd == 'activar':
            require(args.modo, 'Falta --modo')
            if args.modo == 'produccion':
                check = gateway.call('diagnostic', company_id=company)
                require(check.get('ready') and not check.get('lock'), 'Diagnóstico no preparado: ejecuta comprobar.cmd')
            config['dry_run'] = args.modo == 'prueba'
            save_json(ROOT / 'config.json', config)
            result = {'ok': True, 'simulacion': config['dry_run']}
        elif cmd == 'habilitar':
            identification = event or {'company_id': company, 'referencia': args.referencia, 'property_id': args.inmueble}
            require(identification.get('referencia') or identification.get('property_id'), 'Indica --referencia o --inmueble')
            result = gateway.call('enable', company_id=identification['company_id'], event=identification)
        elif cmd == 'resolver':
            require(args.revisado and args.enviado, 'Revisar chat y usar --revisado --enviado si/no')
            result = gateway.call('resolve', company_id=company, id=require(args.id, 'Falta --id'), revisado=True, enviado=args.enviado == 'si')
            try:
                operator.finish(args.id, result, args.enviado == 'si')
            except ValueError:
                pass  # Recovery of a Odoo event recovered on the same operator installation.
        elif cmd == 'resolver-asana':
            result = gateway.call('resolve_task', company_id=company, lead_id=args.lead, task_id=args.tarea, no_creada=args.no_creada, revisado=args.revisado)
        elif cmd == 'desbloquear':
            result = gateway.call('unlock', token=args.token, revisado=args.revisado)
        elif cmd == 'recuperar-identidad':
            result = gateway.call('recover_identity', event=require(event, 'Falta --archivo'), revisado=args.revisado)
        elif cmd == 'resolver-aviso':
            result = gateway.call('resolve_notice', id=args.id, company_id=company, revisado=args.revisado, no_creada=args.no_creada)
        else:
            result = gateway.call('recover_claim', id=args.id, company_id=company, revisado=args.revisado)
    print(json.dumps(result, ensure_ascii=False, separators=(',', ':')))
    if args.command == 'diagnostico' and not result.get('ready'):
        raise SystemExit(2)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
