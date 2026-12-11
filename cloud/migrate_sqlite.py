"""Explicit offline transfer of existing cloud data to PostgreSQL.

Original SQLite and the auxiliary engine journal are never deleted.
"""
import os,re,sqlite3,sys,json
from pathlib import Path
from .core import Store
from .runtime import Runtime

def main():
    if '--confirmar-migracion' not in sys.argv:raise SystemExit('Detén web/worker, realiza copia y usa --confirmar-migracion')
    if not os.getenv('DATABASE_URL'):raise SystemExit('DATABASE_URL PostgreSQL requerida')
    source=Path(os.getenv('DATA_DIR','/data'))/'cloud.sqlite'
    if not source.is_file():raise SystemExit('No existe cloud.sqlite anterior; no se ha modificado nada')
    old=sqlite3.connect('file:'+str(source)+'?mode=ro',uri=True);old.row_factory=sqlite3.Row
    store=Store(source);Runtime(store)
    tables=[r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    counts={}
    with store.db() as c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute("SELECT 1 FROM schema_versions WHERE version='migrated-sqlite-0.3'").fetchone():raise ValueError('Esta base ya se migró; no repetir')
        for table in tables:
            if not re.fullmatch('[a-z_]+',table):raise ValueError('Nombre de tabla inesperado')
            rows=old.execute('SELECT * FROM '+table).fetchall()
            if not rows:continue
            if c.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]:raise ValueError('Destino no vacío: '+table+'. Restaurar una copia o usar una instalación limpia.')
            columns=list(rows[0].keys())
            if not all(re.fullmatch('[a-z_][a-z_0-9]*',column) for column in columns):raise ValueError('Nombre de columna inesperado')
            query='INSERT INTO '+table+'('+','.join(columns)+') VALUES('+','.join('?' for _ in columns)+')'
            for row in rows:c.execute(query,tuple(row))
            counts[table]=len(rows)
        c.execute("SELECT setval(pg_get_serial_sequence('audit','id'), COALESCE(MAX(id),1), MAX(id) IS NOT NULL) FROM audit")
        from .core import now
        c.execute('INSERT INTO schema_versions VALUES(?,?)',('migrated-sqlite-0.3',now().isoformat()))
    old.close();print(json.dumps({'migrated':counts,'source_preserved':True}))
if __name__=='__main__':main()
