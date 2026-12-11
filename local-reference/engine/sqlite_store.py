"""Private stdin/stdout bridge for the local Node engine. No HTTP service."""
import json
import sqlite3
from contextlib import closing
import sys
from pathlib import Path

def transact(path, request):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=30)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS coordination (key TEXT PRIMARY KEY,value TEXT NOT NULL,version INTEGER NOT NULL)')
        db.execute('BEGIN IMMEDIATE')
        key, action = request['key'], request['action']
        row = db.execute('SELECT value,version FROM coordination WHERE key=?', (key,)).fetchone()
        if action == 'get':
            return {'data': json.loads(row[0]), 'etag': str(row[1])} if row else None
        if action == 'delete':
            db.execute('DELETE FROM coordination WHERE key=?', (key,))
            return {'deleted': True}
        if action != 'set':
            raise ValueError('Invalid store operation')
        options = request.get('options', {})
        if (options.get('onlyIfNew') and row) or ('onlyIfMatch' in options and (not row or options['onlyIfMatch'] != str(row[1]))):
            return {'modified': False}
        # A global sequence prevents ABA after a key is deleted and recreated.
        db.execute('CREATE TABLE IF NOT EXISTS sequence (id INTEGER PRIMARY KEY CHECK(id=1),value INTEGER NOT NULL)')
        db.execute('INSERT OR IGNORE INTO sequence VALUES (1,0)')
        db.execute('UPDATE sequence SET value=value+1 WHERE id=1')
        version = db.execute('SELECT value FROM sequence WHERE id=1').fetchone()[0]
        db.execute('INSERT INTO coordination VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,version=excluded.version', (key, json.dumps(request['data'], ensure_ascii=False), version))
        return {'modified': True, 'etag': str(version)}

if __name__ == '__main__':
    try:
        result = transact(sys.argv[1], json.load(sys.stdin))
        print(json.dumps({'ok': True, 'result': result}, ensure_ascii=False))
    except Exception:
        print(json.dumps({'ok': False, 'error': 'No se pudo guardar el control SQLite local; no repetir envío'}))
        sys.exit(1)
