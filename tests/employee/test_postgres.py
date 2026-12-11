"""Dedicated, real PostgreSQL HR permissions and restore test. Loopback only."""
import os
from pathlib import Path
from unittest.mock import patch
import pytest

@pytest.mark.skipif(not os.getenv('TEST_POSTGRES_BIN'),reason='No PostgreSQL server configured')
def test_real_hr_database_append_only_roles_retry_and_encrypted_restore(tmp_path):
    import psycopg
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from test_postgres_security import PostgreSQLSecurity as PG
    from employee.storage import Storage
    from employee.service import Workforce
    from employee.bootstrap import main
    from employee.backup import pack,unpack
    from cryptography.fernet import Fernet
    PG.setUpClass()
    try:
        PG.command('createdb','-h','127.0.0.1','-p',PG.port,'jornada_test')
        owner=PG.owner_url.rsplit('/',1)[0]+'/jornada_test'
        password='HrSyntheticPassword01234567890123456789'
        with patch.dict(os.environ,{'HR_DATABASE_URL':owner,'HR_APP_PASSWORD':password}):main()
        url=f'postgresql://hr_app:{password}@127.0.0.1:{PG.port}/jornada_test'
        w=Workforce(Storage(url=url),'synthetic-independent-audit-key-00001')
        hr_id=w.provision(24,'rrhh','synthetic-password-only-001','RRHH sintético','hr')
        employee=w.provision(24,'empleado','synthetic-password-only-001','Empleado sintético')
        with w.s.db() as c:
            hr=dict(c.execute('SELECT * FROM hr_users WHERE id=?',(hr_id,)).fetchone());e=dict(c.execute('SELECT * FROM hr_users WHERE id=?',(employee,)).fetchone())
        from test_workforce import POLICY
        w.set_policy(hr,POLICY,0)
        a=w.clock(e,'entry','postgres-operation-001');b=w.clock(e,'entry','postgres-operation-001');assert a['event']['id']==b['event']['id']
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=8) as pool:
            parallel=list(pool.map(lambda _:w.clock(e,'entry','postgres-operation-001')['event']['id'],range(32)))
        assert len(set(parallel))==1
        from employee.odoo_service import OdooWorkforce
        updated=OdooWorkforce(w.s,'synthetic-independent-audit-key-00001')
        own=updated.rectify(e,'2026-10-01T08:00:00Z','2026-10-01T16:00:00Z','postgres-retroactive-001')
        updated.rectify(e,'2026-10-01T07:00:00Z','2026-10-01T15:00:00Z','postgres-correction-001',own['id'],1)
        with psycopg.connect(url) as c:
            for query in ('DELETE FROM hr_events','UPDATE hr_events SET kind=\'exit\'','DELETE FROM hr_audit','DELETE FROM hr_interval_history','UPDATE hr_interval_history SET version=0','CREATE TABLE should_fail(id int)','SELECT * FROM public.auth_users'):
                with pytest.raises((psycopg.errors.InsufficientPrivilege,psycopg.errors.UndefinedTable)):
                    with c.transaction():c.execute(query)
        folder=tmp_path/'backup';folder.mkdir()
        # pg_dump bytes, not a decoded text subprocess stream.
        import subprocess
        raw=subprocess.run([str(Path(os.environ['TEST_POSTGRES_BIN'])/'pg_dump'),'-h','127.0.0.1','-p',str(PG.port),'-U',PG.owner,'-d','jornada_test','-Fc'],env={**os.environ,'PGPASSWORD':PG.owner_password},capture_output=True,check=True).stdout
        (folder/'jornada.dump').write_bytes(raw);(folder/'.env.employee').write_text('HR_SIMULATION=true\nHR_AUDIT_KEY=synthetic-independent-audit-key-00001\n')
        with patch.dict(os.environ,{'BACKUP_KEY':Fernet.generate_key().decode()}):
            encrypted=tmp_path/'backup.ppbackup';pack(folder,encrypted);restored=tmp_path/'restored';unpack(encrypted,restored)
            assert (restored/'jornada.dump').read_bytes()==raw
        PG.command('createdb','-h','127.0.0.1','-p',PG.port,'jornada_restore')
        PG.command('pg_restore','-h','127.0.0.1','-p',PG.port,'--single-transaction','--no-owner','--no-acl','-d','jornada_restore',restored/'jornada.dump')
        with psycopg.connect(owner.rsplit('/',1)[0]+'/jornada_restore') as c:
            assert c.execute('SELECT count(*) FROM hr_events').fetchone()[0]==1
            assert c.execute('SELECT count(*) FROM hr_audit').fetchone()[0]>=2
            assert c.execute('SELECT count(*) FROM hr_interval_history').fetchone()[0]==2
            assert c.execute("SELECT version FROM hr_intervals WHERE source='retroactive'").fetchone()[0]==2
    finally:PG.tearDownClass()
