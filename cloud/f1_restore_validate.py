"""Validate archive scope before stopping services or changing any cloud data."""
import json,sys,tarfile
from pathlib import Path,PurePosixPath
from .deployment import forbidden,validate_connections

def validate_data_archive(path):
    count=0;size=0
    with tarfile.open(path) as archive:
        for member in archive:
            relative=PurePosixPath(member.name)
            if relative.is_absolute() or '..' in relative.parts or '\\' in member.name or not (member.isfile() or member.isdir()):raise ValueError('Archivo de datos inseguro en copia')
            count+=1;size+=member.size
            if count>250000 or size>50*1024**3:raise ValueError('Copia excede límites de restauración: requiere revisión administrativa')

def validate(folder):
    root=Path(folder);manifest=json.loads((root/'backup-manifest.json').read_text())
    scope=manifest.get('scope')
    if scope not in ('F1_CLOUD_ONLY','V2_FULL'):raise ValueError('Copia de otra zona: no restaurar secretos ajenos')
    names=['db.dump','app-data.tar','.env.cloud','connections.cloud.json']
    if scope=='V2_FULL':names+=['private-data.tar','.env.private','connections.private.json']
    for name in names:
        if not (root/name).is_file():raise ValueError('Copia incompleta: '+name)
    env={line.split('=',1)[0]:line.split('=',1)[1] for line in (root/'.env.cloud').read_text().splitlines() if line and not line.startswith('#') and '=' in line}
    if any(value and forbidden(key) for key,value in env.items()):raise ValueError('Copia pública contiene credenciales privadas')
    with open(root/'db.dump','rb') as dump:
        if dump.read(5)!=b'PGDMP':raise ValueError('La copia PostgreSQL necesita formato custom pg_dump')
    validate_data_archive(root/'app-data.tar')
    public=json.loads((root/'connections.cloud.json').read_text());validate_connections(public)
    if scope=='V2_FULL':
        validate_data_archive(root/'private-data.tar')
        private=json.loads((root/'connections.private.json').read_text())
        if private.get('public_url')!=public.get('public_url') or set(private.get('companies',[]))!=set(public.get('companies',[])):
            raise ValueError('Ámbito privado y público no coincide')
        public_wa={s['id']:(s['company'],str(s['external_id'])) for s in public.get('senders',[]) if s.get('channel')=='whatsapp'}
        private_wa={s['id']:(s['company'],str(s['external_id'])) for s in private.get('senders',[]) if s.get('channel')=='whatsapp'}
        if public_wa!=private_wa:raise ValueError('Identidades WhatsApp privadas/públicas distintas')
        # No attempt is made to connect providers. Secrets remain encrypted inside
        # the authenticated outer archive until an authorized staging restore.
    return True
if __name__=='__main__':validate(sys.argv[1]);print('Ámbito y archivos de copia validados; faltan verificaciones de restore real.')
