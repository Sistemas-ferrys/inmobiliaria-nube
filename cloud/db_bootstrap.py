"""Owner-only migrations and grants. No provider calls; never part of HTTP runtime.

All names are fixed by this module. Passwords are maintenance environment values,
never the inbound event or model output. Fresh staging only: existing deployments
must back up and migrate explicitly before replacing application credentials.
"""
import json,os,tempfile
from pathlib import Path

ROLES={'ingress':'patrimonio_ingress','receiver':'patrimonio_receiver',
       'admin':'patrimonio_admin','private':'patrimonio_private'}
APPLICATION_TABLES=frozenset('''attempts settings senders threads events incidents
campaigns jobs audit outbound appointments thread_context waiting_answers ai_cache
cursors task_links materials receipts followups schema_versions auth_users ai_requests
ai_responses assets documents document_sources delivery_times channel_permissions
commercial_consents permission_events monthly_permissions portal_inquiries mail_ingress
document_sharing document_tokens channels publications publication_days community_messages
scheduled_runs integration_checks email_replies campaign_tracking provider_observations
approval_history approval_snapshots exclusions crm_pending interface_jobs ai_attempts ai_costs contact_links conversation_summaries memory_pending'''.split())
from .v3.schema import TABLES as V3_TABLES
from security.mfa import TABLES as MFA_TABLES
APPLICATION_TABLES=APPLICATION_TABLES|V3_TABLES|MFA_TABLES
PRIVATE_SETTING_KEYS=('ai','policy','send_limits','portal_routes','meta_templates',
    'diffusion_approver_id','monthly_day','monthly_notify','budget')

def provision(raw,passwords):
    from psycopg import sql
    actual={r[0] for r in raw.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")}
    if actual!=APPLICATION_TABLES:
        raise ValueError('Esquema no dedicado o incompleto; no cambiar permisos de una base ajena. Revisar tablas y migraciones.')
    roles=list(ROLES.values())
    for purpose,role in ROLES.items():
        password=passwords.get(purpose,'')
        if len(password)<32 or not password.isalnum():
            raise ValueError('Necesita contraseña alfanumérica fuerte de rol: '+purpose)
        if not raw.execute('SELECT 1 FROM pg_roles WHERE rolname=%s',(role,)).fetchone():
            raw.execute(sql.SQL('CREATE ROLE {}').format(sql.Identifier(role)))
        raw.execute(sql.SQL('ALTER ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS PASSWORD {}').format(sql.Identifier(role),sql.Literal(password)))
        # NOINHERIT alone does not prevent SET ROLE through an old membership.
        memberships=raw.execute('SELECT parent.rolname FROM pg_auth_members m JOIN pg_roles child ON child.oid=m.member JOIN pg_roles parent ON parent.oid=m.roleid WHERE child.rolname=%s',(role,)).fetchall()
        for membership in memberships:
            raw.execute(sql.SQL('REVOKE {} FROM {}').format(sql.Identifier(membership[0]),sql.Identifier(role)))
    database=raw.execute('SELECT current_database()').fetchone()[0]
    raw.execute(sql.SQL('REVOKE ALL ON DATABASE {} FROM PUBLIC').format(sql.Identifier(database)))
    raw.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}').format(sql.Identifier(database),sql.SQL(',').join(map(sql.Identifier,roles))))
    raw.execute('REVOKE ALL ON SCHEMA public FROM PUBLIC')
    raw.execute(sql.SQL('GRANT USAGE ON SCHEMA public TO {}').format(sql.SQL(',').join(map(sql.Identifier,roles))))
    for role in roles:
        identity=sql.Identifier(role)
        raw.execute(sql.SQL('REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}').format(identity))
        raw.execute(sql.SQL('REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {}').format(identity))
        raw.execute(sql.SQL('GRANT SELECT ON schema_versions TO {}').format(identity))
    tables=sql.SQL(',').join(sql.Identifier(t) for t in sorted(APPLICATION_TABLES))
    raw.execute(sql.SQL('GRANT SELECT,INSERT,UPDATE,DELETE ON {} TO {}').format(tables,sql.Identifier(ROLES['admin'])))
    raw.execute(sql.SQL('GRANT USAGE,SELECT ON SEQUENCE audit_id_seq TO {}').format(sql.Identifier(ROLES['admin'])))
    raw.execute(sql.SQL('REVOKE UPDATE,DELETE ON audit FROM {}').format(sql.Identifier(ROLES['admin'])))
    raw.execute(sql.SQL('REVOKE INSERT,UPDATE,DELETE ON v3_public_keys FROM {}').format(sql.Identifier(ROLES['admin'])))
    private=sql.Identifier(ROLES['private'])
    private_tables=sql.SQL(',').join(sql.Identifier(t) for t in sorted(APPLICATION_TABLES-{'auth_users','settings','audit','schema_versions'}-MFA_TABLES))
    raw.execute(sql.SQL('GRANT SELECT,INSERT,UPDATE,DELETE ON {} TO {}').format(private_tables,private))
    raw.execute(sql.SQL('GRANT SELECT,INSERT,UPDATE ON settings TO {}').format(private))
    raw.execute(sql.SQL('GRANT SELECT,INSERT ON audit TO {}').format(private))
    raw.execute(sql.SQL('GRANT USAGE ON SEQUENCE audit_id_seq TO {}').format(private))
    ingress=sql.Identifier(ROLES['ingress']);receiver=sql.Identifier(ROLES['receiver'])
    raw.execute(sql.SQL('GRANT SELECT ON senders,threads TO {}').format(ingress))
    raw.execute(sql.SQL('GRANT INSERT ON threads,events,incidents,audit TO {}').format(ingress))
    raw.execute(sql.SQL('GRANT UPDATE(control) ON threads TO {}').format(ingress))
    raw.execute(sql.SQL('GRANT USAGE ON SEQUENCE audit_id_seq TO {}').format(ingress))
    raw.execute(sql.SQL('GRANT SELECT ON senders,settings TO {}').format(receiver))
    raw.execute(sql.SQL('GRANT SELECT,INSERT,UPDATE ON attempts,cursors,mail_ingress TO {}').format(receiver))
    raw.execute(sql.SQL('GRANT INSERT ON incidents,portal_inquiries TO {}').format(receiver))
    # An IMAP parser may read routing only, never private_connections or secrets.
    raw.execute('ALTER TABLE settings ENABLE ROW LEVEL SECURITY')
    raw.execute('DROP POLICY IF EXISTS settings_private ON settings')
    raw.execute('DROP POLICY IF EXISTS settings_admin ON settings')
    raw.execute('DROP POLICY IF EXISTS settings_receiver ON settings')
    raw.execute(sql.SQL('CREATE POLICY settings_admin ON settings TO {} USING (true) WITH CHECK (true)').format(sql.Identifier(ROLES['admin'])))
    keys=sql.SQL(',').join(sql.Literal(k) for k in PRIVATE_SETTING_KEYS)
    raw.execute(sql.SQL("CREATE POLICY settings_private ON settings TO {} USING (key IN ({}) OR key ~ '^ai_company:[1-9][0-9]*$') WITH CHECK (key IN ({}) OR key ~ '^ai_company:[1-9][0-9]*$')").format(private,keys,keys))
    raw.execute(sql.SQL("CREATE POLICY settings_receiver ON settings FOR SELECT TO {} USING (key='portal_routes')").format(receiver))

def main():
    if os.getenv('DEPLOYMENT_ROLE')!='migration':raise RuntimeError('Solo mantenimiento: DEPLOYMENT_ROLE=migration')
    if os.getenv('APP_SCHEMA_MANAGED')=='true':raise RuntimeError('Migrador necesita inicialización de esquema')
    import psycopg
    url=os.environ['DATABASE_URL']
    passwords={purpose:os.environ['PG_'+purpose.upper()+'_PASSWORD'] for purpose in ROLES}
    with psycopg.connect(url,autocommit=True) as owner:
        if not owner.execute('SELECT rolsuper FROM pg_roles WHERE rolname=current_user').fetchone()[0]:
            raise RuntimeError('El migrador usa exclusivamente la cuenta de mantenimiento del clúster')
        owner.execute('SELECT pg_advisory_lock(719305611)')
        try:
            existing={r[0] for r in owner.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")}
            if not existing<=APPLICATION_TABLES:raise RuntimeError('Base no dedicada: no inicializar ni alterar tablas ajenas')
            from .core import Store
            from .runtime import Runtime
            # PostgreSQL is mandatory, so this path is never a local database;
            # a private temporary directory avoids any fixed-path ambiguity.
            with tempfile.TemporaryDirectory(prefix='patrimonio-migration-') as directory:
                store=Store(Path(directory)/'unused.sqlite');Runtime(store)
                cfg=json.loads(Path(os.environ['CONNECTIONS_FILE']).read_text())
                # Reuse public routing validation without provider secrets.
                from .deployment import validate_connections
                previous=os.environ.get('DEPLOYMENT_ROLE')
                try:
                    os.environ['DEPLOYMENT_ROLE']='cloud';validate_connections(cfg)
                finally:os.environ['DEPLOYMENT_ROLE']=previous
                for sender in cfg.get('senders',[]):store.add_sender(sender)
            with owner.transaction():provision(owner,passwords)
        finally:owner.execute('SELECT pg_advisory_unlock(719305611)')
    print('Migraciones y roles mínimos preparados; no se han llamado proveedores ni enviado mensajes.')

if __name__=='__main__':main()
