"""F2/F3: non-public private customer service worker.

Runs against the same durable PostgreSQL inbox as the F1 public ingress, but
is the ONLY component that can read Odoo, WhatsApp delivery or Ollama secrets.
No marketing/campaign, bulk mailing, or accountancy task is scheduled here.
"""
import json
import os
import signal
import time
import fcntl
from pathlib import Path

from .ai import AI, QuotaPending
from .connections import config
from .core import Store, now
from .intake import Intake
from .runtime import Runtime
from .vault import read


def validate_private():
    simulation=os.getenv('SIMULATION_MODE','false').lower()=='true'
    local=os.getenv('DEPLOYMENT_ENV')=='local'
    provider=os.getenv('AI_PROVIDER','ollama')
    if provider not in ('ollama','groq','gemini','openai','claude'):raise RuntimeError('Proveedor IA no admitido')
    if os.getenv('DEPLOYMENT_ROLE') != 'trusted-worker':
        raise RuntimeError('Solo se puede iniciar como trusted-worker')
    if not os.getenv('DATABASE_URL','').startswith('postgresql://'):
        raise RuntimeError('PostgreSQL privado obligatorio')
    if os.getenv('REQUIRE_POSTGRES','').lower() != 'true':
        raise RuntimeError('No se permite fallback a SQLite')
    if provider!='ollama' and not simulation and os.getenv('DEPLOYMENT_ENV')!='railway' and ( os.getenv('ALLOW_PAID_AI','false')!='true' or os.getenv('EXTERNAL_ACTIONS_AUTHORIZED','false')!='true'):
        raise RuntimeError('La API de IA necesita autorización expresa y no está disponible en simulación')
    if os.getenv('ALLOW_WHATSAPP_TEMPLATES','false').lower() != 'false' and not (os.getenv('DEPLOYMENT_ENV')=='railway' and not simulation and os.getenv('EXTERNAL_ACTIONS_AUTHORIZED')=='true' and os.getenv('SEND_ENABLED')=='true'):
        raise RuntimeError('Plantillas WhatsApp con posible coste bloqueadas')
    if provider=='ollama' and os.getenv('OLLAMA_ENABLED','').lower() != 'true':
        raise RuntimeError('Este trabajador requiere Ollama local')
    expected='http://host.docker.internal:11434' if local else 'http://ollama:11434'
    if provider=='ollama' and os.getenv('OLLAMA_URL','') != expected:
        raise RuntimeError('Ollama solo puede utilizarse en la red interna')
    if not (os.getenv('OLLAMA_MODEL','') if provider=='ollama' else os.getenv('AI_MODEL','')):
        raise RuntimeError('Indica modelo de Ollama')
    if ':cloud' in os.getenv('OLLAMA_MODEL','').lower() or '-cloud' in os.getenv('OLLAMA_MODEL','').lower():raise RuntimeError('Modelo remoto de pago no autorizado')
    if local and not simulation and os.getenv('EXTERNAL_ACTIONS_AUTHORIZED','false')!='true':raise RuntimeError('Falta autorización expresa de integraciones locales')
    if simulation and os.getenv('SEND_ENABLED','false')!='false':raise RuntimeError('La simulación requiere SEND_ENABLED=false')
    if os.getenv('ALLOW_UNGUARDED_AI_TEXT','false').lower()!='false':
        raise RuntimeError('No se permite liberar texto libre de Ollama a clientes')
    if os.getenv('ENABLE_APPROVED_CAMPAIGNS','false')=='true' and os.getenv('REQUIRE_APPROVAL_SNAPSHOTS','true')!='true':
        raise RuntimeError('Campañas solo con instantánea de aprobación activada')
    # Explicitly refuse any provider with metered API credentials.
    selected_key={'groq':'GROQ_API_KEY','gemini':'GEMINI_API_KEY','openai':'OPENAI_API_KEY','claude':'ANTHROPIC_API_KEY'}.get(provider)
    for key in ('GROQ_API_KEY','GEMINI_API_KEY','OPENAI_API_KEY','ANTHROPIC_API_KEY'):
        if os.getenv('DEPLOYMENT_ENV')!='railway' and os.getenv(key) and key!=selected_key and os.getenv('ALLOW_PAID_AI','false')!='true':
            raise RuntimeError('No proporcionar claves de IA de pago en '+key)
    if not simulation and (os.getenv('DEPLOYMENT_ENV')!='railway' or os.getenv('ENABLE_ODOO_CONNECTOR')=='true') and not os.getenv('ODOO_URL','').startswith('https://'):
        raise RuntimeError('Odoo necesita URL HTTPS')
    if not simulation and (os.getenv('DEPLOYMENT_ENV')!='railway' or os.getenv('ENABLE_ODOO_CONNECTOR')=='true') and not all(os.getenv(key,'') for key in ('ODOO_API_KEY','ODOO_DB','ODOO_LOGIN')):
        raise RuntimeError('Faltan datos de Odoo Custom: ODOO_LOGIN, ODOO_DB, ODOO_API_KEY')


def prepare(store):
    cfg = config()
    with store.db() as c:
        registered = [dict(r) for r in c.execute('SELECT * FROM senders')]
    for sender in cfg.get('senders', []):
        if sender.get('channel') not in ('whatsapp','email','telegram'):
            raise ValueError('Canal desconocido')
        if sender.get('channel') == 'whatsapp' and sender.get('enabled'):
            if not sender.get('token_env','').startswith('META_TOKEN_'):
                raise ValueError('Cuenta WhatsApp necesita META_TOKEN_* independiente')
        store.add_sender(sender)
    # Never let the public ingress and the trusted worker disagree about owner.
    registered_by_id = {row['id']: row for row in registered}
    for sender in cfg.get('senders', []):
        before=registered_by_id.get(sender['id'])
        if before and (before['company'] != sender['company'] or before['external_id'] != sender['external_id']):
            raise ValueError('Asignación de canal cambiada: revisión requerida')
    settings = AI(store).settings()
    provider=os.getenv('AI_PROVIDER','ollama')
    selected = os.environ['OLLAMA_MODEL'] if provider=='ollama' else os.environ['AI_MODEL']
    if not store.setting('ai',{}):
        AI(store).configure({
            'provider': provider, 'model': selected,
            'fallback': os.getenv('AI_FALLBACK_PROVIDER','none'), 'fallback_model': os.getenv('AI_FALLBACK_MODEL',''),
            'fallback_privacy_approved':os.getenv('AI_FALLBACK_PRIVACY_APPROVED','false')=='true',
            **{key:int(os.getenv(env,default)) for key,env,default in [('monthly_tokens','AI_MONTHLY_TOKEN_BUDGET','3000000'),('daily_cost_microusd','AI_DAILY_COST_MICROUSD','1000000'),('monthly_cost_microusd','AI_MONTHLY_COST_MICROUSD','10000000'),('input_microusd_per_million','AI_INPUT_MICROUSD_PER_MILLION','0'),('output_microusd_per_million','AI_OUTPUT_MICROUSD_PER_MILLION','0')]},
            'free_account_confirmed': os.getenv('GROQ_FREE_ACCOUNT_CONFIRMED','false')=='true',
            'daily_calls': int(os.getenv('AI_DAILY_CALLS','100')),
            'monthly_calls': int(os.getenv('AI_MONTHLY_CALLS','3000')),
            'daily_tokens': int(os.getenv('AI_DAILY_TOKEN_BUDGET','120000')),
            'rpm': int(os.getenv('AI_MAX_RPM','3')),
            'output_tokens': 850,
        })
    return cfg


def heartbeat(store, data):
    with store.db() as c:
        c.execute('INSERT OR REPLACE INTO scheduled_runs VALUES(?,?,?,?)',
                  ('trusted-worker:heartbeat',now().isoformat(),'running',json.dumps(data)))

def prepare_incoming(runtime):
    """Route each new thread once; human/paused choices are never overwritten."""
    accounts={a['id']:a for a in runtime.cfg().get('senders',[])}
    with runtime.s.db() as c:
        rows=[dict(r) for r in c.execute("SELECT t.* FROM threads t WHERE t.control='manual' AND NOT EXISTS (SELECT 1 FROM cursors x WHERE x.key='autoroute:'||t.id) ORDER BY t.id LIMIT 100")]
    for thread in rows:
        account=accounts.get(thread['sender'],{})
        if not account.get('chatbot_enabled'):continue
        with runtime.s.db() as c:
            if not c.execute('INSERT OR IGNORE INTO cursors VALUES(?,?)',('autoroute:'+thread['id'],'v1')).rowcount:continue
            c.execute("UPDATE threads SET control='automatic' WHERE id=? AND control='manual' AND optout=0",(thread['id'],))
            c.execute("UPDATE events SET state='queued' WHERE thread=? AND kind='text' AND state='manual' AND EXISTS(SELECT 1 FROM threads WHERE id=? AND control='automatic' AND optout=0)",(thread['id'],thread['id']))

def manual_optouts(runtime):
    """Deferred opt-outs from public ingress, without replying into human chats."""
    from .permissions import Permissions,reject
    key='manual-optouts:v1'
    with runtime.s.db() as c:
        saved=c.execute('SELECT value FROM cursors WHERE key=?',(key,)).fetchone()
        cursor=json.loads(saved['value']) if saved else ['','']
        rows=[dict(r) for r in c.execute("SELECT e.*,t.company,t.sender,t.destination FROM events e JOIN threads t ON t.id=e.thread WHERE e.state='manual' AND e.kind='text' AND (e.created>? OR (e.created=? AND e.id>?)) ORDER BY e.created,e.id LIMIT 100",(cursor[0],cursor[0],cursor[1]))]
    for row in rows:
        payload=json.loads(row['payload']);text=payload.get('text',{}).get('body','')
        if reject(text):
            Permissions(runtime.s).consume(row,{'id':row['thread'],'sender':row['sender'],'company':row['company'],'destination':row['destination']},text)
            with runtime.s.db() as c:c.execute("UPDATE events SET state='done' WHERE id=?",(row['id'],))
        with runtime.s.db() as c:c.execute('INSERT OR REPLACE INTO cursors VALUES(?,?)',(key,json.dumps([row['created'],row['id']])))


def one_cycle(runtime, delivery_enabled):
    """Bounded work. There is no campaign or mass-send path in this loop."""
    if os.getenv('ENABLE_INTERFACE_READS','false')=='true':
        from .interface_jobs import run as interface_reads
        interface_reads(runtime.s)
    if os.getenv('ENABLE_QUERY_CRM_REGISTRATION','false')=='true' and os.getenv('EXTERNAL_WRITES_ENABLED','false')=='true' and os.getenv('SIMULATION_MODE','true')=='false' and os.getenv('EXTERNAL_ACTIONS_AUTHORIZED','false')=='true':
        from .query_crm import run as register_queries
        register_queries(runtime)
    if os.getenv('V3_ENABLED','false')=='true':
        try:
            from .v3.worker import tick
            tick(runtime)
        except Exception as exc:runtime.issue('v3-service','technical','Servicios V3 pendientes: '+type(exc).__name__)
    # No CRM writes or sends while in preproduction/read-only mode.
    if not delivery_enabled:
        return {'mode':'read_only'}
    def ancillary(name, callback):
        try:callback()
        except Exception as exc:
            runtime.issue('aux:'+name, 'technical', name+': '+type(exc).__name__)
    if os.getenv('ENABLE_PRIVATE_EMAIL_RECEPTION','false')=='true' and runtime.eligible('private-mailbox-poll'):
        from .mailbox import poll
        from .mail_inbox import drain
        for account in runtime.cfg().get('inboxes',[]):
            if account.get('kind')!='portal':
                ancillary('private-mail:'+account['id'],lambda account=account:poll(runtime,account))
        ancillary('private-mail-drain',lambda:drain(runtime))
        with runtime.s.db() as c:c.execute("INSERT OR REPLACE INTO attempts VALUES('private-mailbox-poll',0,?)",(time.time()+60,))
    # Portal emails are verified/persisted by F1 before any registration.
    ancillary('portal-intake',lambda:Intake(runtime).run())
    ancillary('provider-statuses',runtime.statuses)
    ancillary('manual-optouts',lambda:manual_optouts(runtime))
    ancillary('route-new-threads',lambda:prepare_incoming(runtime))
    with runtime.s.db() as c:
        incoming = [dict(r) for r in c.execute(
            "SELECT e.* FROM events e JOIN threads t ON t.id=e.thread JOIN senders transport ON transport.id=t.sender LEFT JOIN attempts a ON a.key=e.id "
            "WHERE e.state='queued' AND e.kind='text' AND t.control='automatic' AND transport.channel<>'telegram' "
            "AND t.optout=0 AND (a.key IS NULL OR (a.count<3 AND a.next_at<?)) "
            "AND NOT EXISTS (SELECT 1 FROM events previous WHERE previous.thread=e.thread AND previous.state='queued' AND (previous.created<e.created OR (previous.created=e.created AND previous.id<e.id))) "
            "ORDER BY e.created,e.id LIMIT 5",(time.time(),))]
    prepared=0
    for e in incoming:
        if not runtime.eligible(e['id']):
            continue
        try:
            runtime.process_event(e)
            prepared += 1
        except QuotaPending:
            # Preserve event for later without flooding incidents.
            with runtime.s.db() as c:
                c.execute('INSERT OR REPLACE INTO attempts VALUES(?,0,?)',
                          (e['id'],time.time()+1800))
        except Exception as ex:
            with runtime.s.db() as c:c.execute("UPDATE memory_pending SET error=? WHERE event=? AND state='pending'",(type(ex).__name__,e['id']))
            runtime.backoff(e['id'])
            with runtime.s.db() as c:
                row=c.execute('SELECT count FROM attempts WHERE key=?',(e['id'],)).fetchone()
            if row and row[0] >= 3:
                runtime.review_event(e,type(ex).__name__)
            runtime.issue('chat:'+e['id'],'technical','Respuesta en revisión: '+type(ex).__name__)
    # Auxiliary workflows are separate and permission-gated. Failure in one
    # does not prevent the main inbox from being processed during the next cycle.
    if os.getenv('ENABLE_ODOO_PREFERENCE_SYNC','false')=='true':
        from .permissions import Permissions
        ancillary('odoo-preferences',lambda:Permissions(runtime.s).sync())
    if os.getenv('ENABLE_ASANA_INCIDENTS','false')=='true':
        ancillary('asana-incidents', runtime.issues)
    if os.getenv('ENABLE_CONFIRMED_APPOINTMENTS','false')=='true':
        ancillary('confirmed-appointments', runtime.appointments)
    if os.getenv('ENABLE_RESUME_APPROVED_ANSWERS','false')=='true':
        from .knowledge import resume
        ancillary('approved-answers',lambda:resume(runtime))
    if os.getenv('ENABLE_ASANA_FOLLOWUPS','false')=='true':
        from .asana_followup import sync_one
        with runtime.s.db() as c:
            keys=[r['key'] for r in c.execute("SELECT key FROM followups WHERE state='pending' ORDER BY key LIMIT 5")]
        for key in keys:
            ancillary('asana-followup-'+key[:14],lambda key=key:sync_one(runtime.m,key))
    campaigns=os.getenv('ENABLE_APPROVED_CAMPAIGNS','false')=='true'
    if campaigns:
        ancillary('approved-campaigns',runtime.campaigns)
    if os.getenv('ENABLE_MONTHLY_PROPOSALS','false')=='true' and runtime.eligible('monthly'):
        from .monthly import prepare
        ancillary('monthly-proposals',lambda:prepare(runtime))
        with runtime.s.db() as c:c.execute('INSERT OR REPLACE INTO attempts VALUES(?,0,?)',('monthly',time.time()+3600))
    if os.getenv('ENABLE_ASANA_FOLLOWUPS','false')=='true':
        from .mail_followup import run
        ancillary('campaign-replies-and-no-response',lambda:run(runtime))
    with runtime.s.db() as c:
        kinds=('reply','campaign') if campaigns else ('reply',)
        outbound=[dict(r) for r in c.execute(
            "SELECT o.* FROM outbound o LEFT JOIN attempts a ON a.key='send:'||o.id "
            "WHERE o.state='ready' AND NOT EXISTS (SELECT 1 FROM senders sx WHERE sx.id=o.sender AND sx.channel='telegram') AND (a.key IS NULL OR (a.count<5 AND a.next_at<?)) AND o.kind IN ("+','.join('?' for _ in kinds)+") ORDER BY o.created,o.id LIMIT 5", (time.time(),*kinds))]
    delivered=0
    for row in outbound:
        if not runtime.eligible('send:'+row['id']):
            continue
        try:
            runtime.dispatch(row)
            delivered += 1
        except Exception as ex:
            runtime.backoff('send:'+row['id'])
            runtime.issue('send:'+row['id'],'technical','Envío por verificar: '+type(ex).__name__)
    if campaigns:ancillary('complete-campaigns',runtime.complete_campaigns)
    return {'mode':'live','prepared':prepared,'dispatch_attempts':delivered,'campaigns':campaigns}


def main():
    validate_private()
    root=Path(os.getenv('DATA_DIR','/data'));root.mkdir(parents=True,exist_ok=True)
    lock=open(root/'trusted-worker.lock','w')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:raise SystemExit('Ya hay un trusted-worker en ejecución')
    store=Store(root/'cloud.sqlite')
    cfg=prepare(store)
    runtime=Runtime(store,recover=True)
    from .extensions import recover
    recover(store)
    enabled=os.getenv('SEND_ENABLED','false')=='true'
    running=True
    def stop(*_):
        nonlocal running
        running=False
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    while running:
        try:
            result=one_cycle(runtime,enabled)
            heartbeat(store,result)
        except Exception as ex:
            # No secret or original message body logged.
            runtime.issue('trusted-worker','technical','Servicio privado: '+type(ex).__name__)
        for _ in range(10):
            if not running:break
            time.sleep(1)

if __name__ == '__main__':main()
