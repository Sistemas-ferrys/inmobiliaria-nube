"""Maintenance-only migration, role grants and no writes to any external API."""
import os
from .storage import Storage

def main():
    import psycopg
    from psycopg import sql
    url=os.environ['HR_DATABASE_URL']; password=os.environ['HR_APP_PASSWORD']
    if len(password)<32 or not password.isalnum():raise ValueError('Clave alfanumérica fuerte para rol Personal')
    with psycopg.connect(url,autocommit=True) as c:
        c.execute('SELECT pg_advisory_lock(73900001)')
        try:
            existing={r[0] for r in c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")}
            allowed={'hr_'+x for x in ['version','users','sessions','session_audiences','policy','events','requests','schedules','decisions','outbox','audit','periods','limits','intervals','interval_history','odoo_profiles','leave_mirrors','correction_requests','weekly_reviews','management_history','schedule_overrides']}
            from security.mfa import TABLES as MFA_TABLES
            allowed=allowed|MFA_TABLES
            if not existing<=allowed:raise ValueError('Base no dedicada a Personal; no modificar')
            Storage(url=url).migrate()
            with c.transaction():
                if not c.execute("SELECT 1 FROM pg_roles WHERE rolname='hr_app'").fetchone():c.execute('CREATE ROLE hr_app')
                c.execute(sql.SQL('ALTER ROLE hr_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS PASSWORD {}').format(sql.Literal(password)))
                for r in c.execute("SELECT parent.rolname FROM pg_auth_members m JOIN pg_roles child ON child.oid=m.member JOIN pg_roles parent ON parent.oid=m.roleid WHERE child.rolname='hr_app'").fetchall():c.execute(sql.SQL('REVOKE {} FROM hr_app').format(sql.Identifier(r[0])))
                c.execute(sql.SQL('REVOKE CONNECT ON DATABASE {} FROM PUBLIC').format(sql.Identifier(c.execute('SELECT current_database()').fetchone()[0])))
                c.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO hr_app').format(sql.Identifier(c.execute('SELECT current_database()').fetchone()[0])))
                c.execute('REVOKE ALL ON SCHEMA public FROM PUBLIC');c.execute('GRANT USAGE ON SCHEMA public TO hr_app')
                c.execute('REVOKE ALL ON ALL TABLES IN SCHEMA public FROM hr_app')
                c.execute('GRANT SELECT ON ALL TABLES IN SCHEMA public TO hr_app')
                c.execute('GRANT INSERT ON hr_events,hr_audit,hr_decisions,hr_interval_history,hr_management_history TO hr_app')
                c.execute('GRANT INSERT,UPDATE ON hr_users,hr_policy,hr_requests,hr_schedules,hr_outbox,hr_periods,hr_intervals,hr_odoo_profiles,hr_leave_mirrors,hr_correction_requests,hr_weekly_reviews,hr_schedule_overrides TO hr_app')
                c.execute('GRANT INSERT,UPDATE,DELETE ON hr_sessions,hr_limits,hr_session_audiences TO hr_app')
                c.execute('GRANT INSERT,UPDATE,DELETE ON '+','.join(sorted(MFA_TABLES))+' TO hr_app')
        finally:c.execute('SELECT pg_advisory_unlock(73900001)')
    print('Migración Personal y permisos preparados. Sin acceso comercial ni conexión Odoo.')

if __name__=='__main__':main()
