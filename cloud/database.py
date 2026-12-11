"""Transactional PostgreSQL storage, preserving the existing repository interface.

SQLite is retained only for regression tests and the legacy engine journal.
Production refuses to silently fall back when DATABASE_URL is configured.
"""
import os,re,sqlite3
from contextlib import contextmanager

class Row(dict):
    def __getitem__(self,key):
        return list(self.values())[key] if isinstance(key,int) else super().__getitem__(key)

def row_factory(cursor):
    names=[c.name for c in cursor.description] if cursor.description else []
    return lambda values:Row(zip(names,values))

class Connection:
    def __init__(self,raw):self.raw=raw
    def execute(self,sql,params=()):
        if sql.strip().upper().startswith('PRAGMA'):return self.raw.execute('SELECT 1 WHERE FALSE')
        if sql.strip().upper()=='BEGIN IMMEDIATE':return self.raw.execute('SELECT pg_advisory_xact_lock(49281347)')
        sql=re.sub(r'\bINTEGER PRIMARY KEY\b','BIGSERIAL PRIMARY KEY',sql,flags=re.I)
        sql=re.sub(r'\bREAL\b','DOUBLE PRECISION',sql,flags=re.I)
        ignore=bool(re.match(r'\s*INSERT OR IGNORE ',sql,re.I))
        replace=bool(re.match(r'\s*INSERT OR REPLACE ',sql,re.I))
        sql=re.sub(r'INSERT OR (?:IGNORE|REPLACE) INTO','INSERT INTO',sql,flags=re.I)
        if ignore:sql+=' ON CONFLICT DO NOTHING'
        if replace:
            table=re.search(r'INSERT INTO\s+(\w+)',sql,re.I).group(1)
            metadata=self.raw.execute("SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=%s ORDER BY ordinal_position",(table,)).fetchall()
            columns=[r['column_name'] for r in metadata]
            primary=self.raw.execute("SELECT a.attname FROM pg_index i JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=ANY(i.indkey) WHERE i.indrelid=%s::regclass AND i.indisprimary",(table,)).fetchall()
            keys=[r['attname'] for r in primary]
            if not columns or not keys:raise ValueError('Tabla sin clave para UPSERT: '+table)
            sets=','.join(f'{c}=excluded.{c}' for c in columns if c not in keys)
            sql+=' ON CONFLICT ('+','.join(keys)+') DO UPDATE SET '+sets
        # All SQL is owned by the application; values always use bound parameters.
        sql=sql.replace('?', '%s')
        return self.raw.execute(sql,params)
    def executescript(self,script):
        for part in script.split(';'):
            if part.strip():self.execute(part.strip())

@contextmanager
def connect(path):
    url=os.getenv('DATABASE_URL','')
    if url:
        import psycopg
        raw=psycopg.connect(url,row_factory=row_factory,connect_timeout=15,
            options='-c statement_timeout=30000 -c lock_timeout=5000 -c idle_in_transaction_session_timeout=30000')
        try:
            with raw:yield Connection(raw)
        finally:raw.close()
    else:
        if os.getenv('REQUIRE_POSTGRES','false').lower()=='true':raise RuntimeError('Configurar DATABASE_URL; PostgreSQL obligatorio')
        raw=sqlite3.connect(str(path),timeout=20);raw.row_factory=sqlite3.Row
        try:
            with raw:yield raw
        finally:raw.close()
