"""Enforce the F1 trust boundary; privileged credentials never belong in cloud."""
import os
FORBIDDEN_PREFIXES=('ODOO_','ASANA_','ONEDRIVE_','MS_','BOT_ADMIN_','SMTP_PASSWORD_','GEMINI_','GROQ_','OPENAI_API_KEY','ANTHROPIC_API_KEY','TELEGRAM_BOT_','GMAIL_','HR_ODOO_','HR_AUDIT_KEY')

def forbidden(name):return name.startswith(FORBIDDEN_PREFIXES)
def cloud_role():return os.getenv('DEPLOYMENT_ROLE')=='cloud'
def external_allowed(operation='operación externa'):
    """Simulation is enforced at adapter boundaries, not only by UI switches."""
    if os.getenv('DEPLOYMENT_ENV')=='railway' and os.getenv('EXTERNAL_ACTIONS_AUTHORIZED','false')!='true':raise PermissionError('Railway sin autorización explícita de integraciones')
    if os.getenv('SIMULATION_MODE','false').lower()=='true':raise PermissionError('Simulación: bloqueada '+operation)
    if os.getenv('DEPLOYMENT_ENV')=='local' and os.getenv('EXTERNAL_ACTIONS_AUTHORIZED','false').lower()!='true':raise PermissionError('Entorno local sin autorización expresa de integraciones')
def validate_environment():
    if not cloud_role():return
    bad=[k for k,v in os.environ.items() if v and forbidden(k)]
    # This date is a reception boundary, not an Odoo credential.
    bad=[k for k in bad if k!='ODOO_BOT_PROCESS_FROM']
    if bad:raise ValueError('No se inicia nube: variables privadas fuera de su zona: '+', '.join(sorted(bad)))
    if os.getenv('SEND_ENABLED','false')!='false':raise ValueError('F1 solo recepción; no activar envíos antes de F3/F4')
    if os.getenv('ALLOW_BASIC_AUTH','false')=='true':raise ValueError('Basic Auth no está permitido en la nube F1')
    if os.getenv('REQUIRE_POSTGRES','false')!='true' and os.getenv('F1_TEST_MODE')!='true':raise ValueError('La nube F1 requiere PostgreSQL')

def validate_connections(cfg):
    if not cloud_role():return
    from urllib.parse import urlsplit
    url=urlsplit(cfg.get('public_url',''))
    if url.scheme!='https' or not url.hostname or url.username or url.password or (os.getenv('APP_DOMAIN') and url.netloc!=os.environ['APP_DOMAIN']):raise ValueError('URL publica HTTPS de la instancia obligatoria')
    companies=cfg.get('companies',[])
    if not companies or any(type(c) is not int or c<=0 for c in companies):raise ValueError('Configura IDs de compañía autorizados, no nombres')
    ids=set();external=set()
    for sender in cfg.get('senders',[]):
        if sender['id'] in ids or sender.get('company') not in companies:raise ValueError('Identidad de remitente duplicada o fuera de compañía')
        ids.add(sender['id'])
        if sender.get('channel')!='whatsapp':raise ValueError('F1 nube solo cuentas WhatsApp de recepción; correo personal/salida en local')
        if sender.get('enabled'):
            key=str(sender['external_id'])
            if key in external:raise ValueError('Phone Number ID activo repetido')
            external.add(key)
        if any(k in sender for k in ('token','password','api_key','smtp_host')):raise ValueError('No guardar credenciales privadas en configuración pública')
    for inbox in cfg.get('inboxes',[]):
        if inbox.get('kind')!='portal' or inbox.get('company') not in companies:raise ValueError('Nube solo buzones dedicados de avisos, con empresa explícita')
        name=inbox.get('password_env','')
        if not name.startswith('PORTAL_IMAP_'):raise ValueError('El buzón usa exclusivamente su clave PORTAL_IMAP_* dedicada')
