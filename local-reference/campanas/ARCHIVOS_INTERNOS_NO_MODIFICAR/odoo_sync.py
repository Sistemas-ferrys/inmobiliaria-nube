import ctypes
import hashlib
import json
import os
import time
from ctypes import wintypes
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

def _iso(value):
    if not value: return None
    date = datetime.fromisoformat(value)
    if date.tzinfo is None: date = date.astimezone()
    return date.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def _pending(db):
    excluded = db.excluidos()
    with db.db() as connection:
        connection.execute('CREATE TABLE IF NOT EXISTS odoo_sync_v3 (id TEXT PRIMARY KEY, digest TEXT NOT NULL)')
        done = dict(connection.execute('SELECT id,digest FROM odoo_sync_v3'))
    pending = []
    for row in db.rows():
        if not row.get('company_id'): continue  # Historial anterior: no asignar sociedad por suposición.
        fields = {
            'company_id': row['company_id'], 'ID envío': row['id'], 'Empresa': row['empresa'], 'Nombre': row['nombre'],
            'Teléfono': row['telefono'], 'Campaña': row['campana'],
            'Fecha preparación': _iso(row['fecha']), 'Estado': row['estado'],
            'Modo': row['modo'] or 'anterior', 'Mensaje': row['texto'],
            'Detalle': row['detalle'], 'Última actualización': _iso(row['actualizado'] or row['fecha']),
            'Excluido': row['telefono'] in excluded,
            'Correo asociado': row.get('correo_asociado') or None,
            'ID seguimiento correo': row.get('seguimiento_correo') or None,
            'Fecha envío WhatsApp': _iso(row.get('fecha_envio')),
        }
        encoded = json.dumps(fields, ensure_ascii=False, sort_keys=True).encode('utf-8')
        digest = hashlib.sha256(encoded).hexdigest()
        if done.get(row['id']) != digest: pending.append((row['id'], digest, fields))
    return pending


def _mark(db,batch):
    with db.db() as connection:
        connection.executemany('INSERT OR REPLACE INTO odoo_sync_v3 (id,digest) VALUES (?,?)',
                               [(identifier, digest) for identifier, digest, _ in batch])


def sync_via_service(db,endpoint=None,secret=None,probe=True):
    from odoo_service import request
    pending=_pending(db)
    if probe:request({'event':'whatsapp_check','id':'check-000001'})
    count=0
    for identifier,digest,fields in pending:
        body={
            'backend':'odoo','event':'whatsapp','id':identifier,'secret':secret,'company_id':fields['company_id'],
            'empresa':fields['Empresa'],'nombre':fields['Nombre'],
            'telefono':fields['Teléfono'],'campana':fields['Campaña'],
            'fecha_preparacion':fields['Fecha preparación'],
            'estado':fields['Estado'],'modo':fields['Modo'],
            'mensaje':fields['Mensaje'],'detalle':fields['Detalle'],
            'actualizado':fields['Última actualización'],
            'excluido':fields['Excluido'],
            'correo_asociado':fields['Correo asociado'],
            'seguimiento_correo':fields['ID seguimiento correo'],
            'fecha_envio':fields['Fecha envío WhatsApp'],
        }
        request(body)
        _mark(db,[(identifier,digest,fields)])
        count+=1
        if count<len(pending):time.sleep(0.25)
    return count,len(pending)-count
