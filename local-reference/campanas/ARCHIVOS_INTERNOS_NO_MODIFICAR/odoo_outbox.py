"""Cola durable de eventos de correo; reintentar no vuelve a enviar mensajes."""
from contextlib import closing
import json, sqlite3, threading
from urllib.request import Request, urlopen
from rutas import DATA_DIR
_lock=threading.Lock()
def flush():
    with _lock, closing(sqlite3.connect(DATA_DIR/'odoo_eventos.sqlite3',timeout=30)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, endpoint TEXT, payload TEXT)')
        errors=[]
        for key,endpoint,payload in db.execute('SELECT id,endpoint,payload FROM events ORDER BY id').fetchall():
            from odoo_service import request
            try:request(json.loads(payload))
            except Exception as exc:
                errors.append(str(exc));continue
            db.execute('DELETE FROM events WHERE id=?',(key,));db.commit()
        if errors:raise RuntimeError(str(len(errors))+' registros de correo pendientes: '+errors[0])
def enqueue(endpoint,payload):
    with _lock, closing(sqlite3.connect(DATA_DIR/'odoo_eventos.sqlite3',timeout=30)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, endpoint TEXT, payload TEXT)')
        db.execute('INSERT INTO events (endpoint,payload) VALUES (?,?)',(endpoint,json.dumps({k:v for k,v in payload.items() if k!='secret'},ensure_ascii=False)))
    flush()
