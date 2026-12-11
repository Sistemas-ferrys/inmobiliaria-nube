"""No repetir un envío de campaña aunque se caiga Odoo tras enviar."""
from contextlib import closing
import hashlib,json,sqlite3
from datetime import datetime,timezone
from rutas import DATA_DIR

def claim(company,campaign,channel,target):
    value=[int(company),campaign.strip().casefold(),channel,target.strip().casefold()]
    key=hashlib.sha256(json.dumps(value,ensure_ascii=False).encode()).hexdigest()
    with closing(sqlite3.connect(DATA_DIR/'reservas_envios.sqlite3',timeout=30)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS claims (id TEXT PRIMARY KEY, created TEXT NOT NULL)')
        try:db.execute('INSERT INTO claims VALUES (?,?)',(key,datetime.now(timezone.utc).isoformat()))
        except sqlite3.IntegrityError:
            raise RuntimeError('Envío ya reservado para este contacto/campaña/canal. Comprueba el historial; no se reenvía automáticamente.') from None
    return key
