"""Dedicated database and migrations; cannot access commercial tables."""
from contextlib import contextmanager
from pathlib import Path
import os
import sqlite3

class Pg:
    def __init__(self, raw): self.raw = raw
    def execute(self, query, args=()): return self.raw.execute(query.replace('?', '%s'), args)

class Storage:
    def __init__(self, path=None, url=None):
        self.path = str(path or Path(os.getenv('HR_DATA_DIR','/hr-data')) / 'jornada.sqlite')
        self.url = url if url is not None else os.getenv('HR_DATABASE_URL','')
        if not self.url and os.getenv('HR_REQUIRE_POSTGRES','false') == 'true':
            raise RuntimeError('Jornada requiere su propia HR_DATABASE_URL')
    @contextmanager
    def db(self, write=False):
        if self.url:
            import psycopg
            from psycopg.rows import dict_row
            raw = psycopg.connect(self.url, row_factory=dict_row, connect_timeout=10,
                                  options='-c statement_timeout=15000 -c lock_timeout=5000')
            try:
                with raw:
                    if write: raw.execute('SELECT pg_advisory_xact_lock(73900000)')
                    yield Pg(raw)
            finally: raw.close()
        else:
            raw = sqlite3.connect(self.path, timeout=15)
            raw.row_factory = sqlite3.Row
            raw.execute('PRAGMA foreign_keys=ON')
            try:
                with raw:
                    if write: raw.execute('BEGIN IMMEDIATE')
                    yield raw
            finally: raw.close()
    def lock(self, c, employee):
        suffix = ' FOR UPDATE' if self.url else ''
        return c.execute('SELECT * FROM hr_users WHERE id=?'+suffix,(employee,)).fetchone()
    def migrate(self):
        with self.db(write=True) as c:
            for query in Path(__file__).with_name('schema.sql').read_text().split(';'):
                if query.strip(): c.execute(query)
            # Only migration owner may change or delete append-only originals.
            if self.url:
                c.execute('''CREATE OR REPLACE FUNCTION hr_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'immutable employee original'; END; $$''')
                for table in ('hr_events','hr_decisions','hr_audit','hr_interval_history','hr_management_history'):
                    c.execute('DROP TRIGGER IF EXISTS immutable_original ON '+table)
                    c.execute('CREATE TRIGGER immutable_original BEFORE UPDATE OR DELETE ON '+table+' FOR EACH ROW EXECUTE FUNCTION hr_immutable()')
            else:
                for table in ('hr_events','hr_decisions','hr_audit','hr_interval_history','hr_management_history'):
                    for action in ('UPDATE','DELETE'):
                        c.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_{action.lower()} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'immutable employee original'); END")
