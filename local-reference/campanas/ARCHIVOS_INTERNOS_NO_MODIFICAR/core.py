"""Teléfonos, enlaces de chat y estado para campañas WhatsApp Web."""
import re
import sqlite3
import uuid
from contextlib import contextmanager, closing
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode


def normalizar_telefono(value):
    value = re.sub(r'[\s().-]', '', str(value or '').strip().removeprefix("'"))
    if value.startswith('00'):
        value = '+' + value[2:]
    if re.fullmatch(r'[6789]\d{8}', value):
        value = '+34' + value
    if not re.fullmatch(r'\+[1-9]\d{7,14}', value):
        return ''
    return value


def chat_url(phone,text):
    return 'https://web.whatsapp.com/send?' + urlencode({'phone':phone.lstrip('+'),'text':text})


class Estado:
    def __init__(self,path):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.db() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS envios (
                id TEXT PRIMARY KEY, campana_id TEXT NOT NULL, campana TEXT NOT NULL,
                fecha TEXT NOT NULL, telefono TEXT NOT NULL, empresa TEXT NOT NULL,
                nombre TEXT NOT NULL, texto TEXT NOT NULL, origen_permiso TEXT NOT NULL,
                estado TEXT NOT NULL, detalle TEXT NOT NULL DEFAULT '')''')
            db.execute('CREATE INDEX IF NOT EXISTS idx_campana ON envios(campana_id)')
            db.execute('CREATE TABLE IF NOT EXISTS bajas (telefono TEXT PRIMARY KEY, fecha TEXT NOT NULL, motivo TEXT NOT NULL)')
            columns={r[1] for r in db.execute('PRAGMA table_info(envios)')}
            if 'modo' not in columns: db.execute("ALTER TABLE envios ADD COLUMN modo TEXT NOT NULL DEFAULT ''")
            if 'actualizado' not in columns: db.execute("ALTER TABLE envios ADD COLUMN actualizado TEXT NOT NULL DEFAULT ''")
            if 'correo_asociado' not in columns: db.execute("ALTER TABLE envios ADD COLUMN correo_asociado TEXT NOT NULL DEFAULT ''")
            if 'seguimiento_correo' not in columns: db.execute("ALTER TABLE envios ADD COLUMN seguimiento_correo TEXT NOT NULL DEFAULT ''")
            if 'fecha_envio' not in columns: db.execute("ALTER TABLE envios ADD COLUMN fecha_envio TEXT NOT NULL DEFAULT ''")
            if 'company_id' not in columns: db.execute('ALTER TABLE envios ADD COLUMN company_id INTEGER')
            db.execute('CREATE TABLE IF NOT EXISTS airtable_sync (id TEXT PRIMARY KEY, digest TEXT NOT NULL)')

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path,timeout=30)) as db, db:
            yield db

    def guardar(self,name,prepared,mode='automatico',company_id=None):
        cid=uuid.uuid4().hex
        with self.db() as db:
            for row in prepared:
                now=datetime.now().astimezone().isoformat(timespec='seconds')
                db.execute('''INSERT INTO envios
                    (id,campana_id,campana,fecha,telefono,empresa,nombre,texto,origen_permiso,estado,detalle,modo,actualizado,correo_asociado,seguimiento_correo)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                    (uuid.uuid4().hex,cid,name,now,
                     row['telefono'],row['empresa'],row['nombre'],row['texto'],
                     '', 'Pendiente',row.get('detalle',''),mode,now,row.get('correo_asociado',''),row.get('seguimiento_correo','')))
            db.execute('UPDATE envios SET company_id=? WHERE campana_id=?',(company_id,cid))
        return cid

    def rows(self,cid=None):
        with self.db() as db:
            if cid:
                values=db.execute('SELECT id,campana,fecha,telefono,empresa,nombre,texto,origen_permiso,estado,detalle,modo,actualizado,correo_asociado,seguimiento_correo,fecha_envio,company_id FROM envios WHERE campana_id=? ORDER BY rowid',(cid,)).fetchall()
            else:
                values=db.execute('SELECT id,campana,fecha,telefono,empresa,nombre,texto,origen_permiso,estado,detalle,modo,actualizado,correo_asociado,seguimiento_correo,fecha_envio,company_id FROM envios ORDER BY rowid DESC').fetchall()
        return [dict(zip(('id','campana','fecha','telefono','empresa','nombre','texto','origen_permiso','estado','detalle','modo','actualizado','correo_asociado','seguimiento_correo','fecha_envio','company_id'),v)) for v in values]

    def transition(self,identifier,expected,new,detail=''):
        with self.db() as db:
            now=datetime.now().astimezone().isoformat(timespec='seconds')
            cur=db.execute('''UPDATE envios SET estado=?,detalle=?,actualizado=?,
                              fecha_envio=CASE WHEN ?='Enviado Web' THEN ? ELSE fecha_envio END
                              WHERE id=? AND estado=?''',
                           (new,detail,now,new,now,identifier,expected))
            if cur.rowcount!=1:
                raise ValueError('El estado cambió; comprueba Odoo antes de continuar.')

    def excluir(self,phone,reason='Baja solicitada'):
        with self.db() as db:
            db.execute('INSERT OR REPLACE INTO bajas VALUES (?,?,?)',
                       (phone,datetime.now().isoformat(timespec='seconds'),reason))
            db.execute('UPDATE envios SET actualizado=? WHERE telefono=?',
                       (datetime.now().astimezone().isoformat(timespec='seconds'),phone))

    def excluidos(self):
        with self.db() as db:
            return {r[0] for r in db.execute('SELECT telefono FROM bajas')}
