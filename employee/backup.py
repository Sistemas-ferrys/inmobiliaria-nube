"""HR-only encrypted backup format, validated before any manual restoration."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
from cloud.backup_crypto import encrypt,decrypt

FILES={'jornada.dump','.env.employee','manifest.json'}
OPTIONAL={'.env.employee.integration'}
def pack(directory,destination):
    root=Path(directory);dump=root/'jornada.dump'
    if dump.read_bytes()[:5]!=b'PGDMP':raise ValueError('La copia no es un pg_dump custom válido')
    if not (root/'.env.employee').is_file():raise ValueError('Falta configuración independiente de Personal')
    names=(FILES-{'manifest.json'})|{n for n in OPTIONAL if (root/n).is_file()}
    entries={n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in names}
    (root/'manifest.json').write_text(json.dumps({'format':'JORNADA-1','sha256':entries}))
    with tempfile.TemporaryDirectory() as temp:
        path=Path(temp)/'data.tar'
        with tarfile.open(path,'w') as archive:
            for name in sorted(names|{'manifest.json'}):archive.add(root/name,arcname=name)
        encrypt(path,destination)
def unpack(source,directory):
    root=Path(directory)
    if root.exists() and any(root.iterdir()):raise ValueError('Extraer exclusivamente en directorio vacío y privado')
    root.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        archive=Path(temp)/'data.tar';decrypt(source,archive)
        with tarfile.open(archive) as tar:
            members=tar.getmembers()
            names={m.name for m in members}
            if len(members)!=len(names) or not FILES<=names or names-(FILES|OPTIONAL) or any(not m.isfile() or m.size>5*1024**3 for m in members):raise ValueError('Contenido de copia no permitido')
            manifest=json.load(tar.extractfile('manifest.json'))
            if manifest.get('format')!='JORNADA-1':raise ValueError('Formato incorrecto')
            if set(manifest.get('sha256',{}))!=names-{'manifest.json'}:raise ValueError('Manifiesto de copia incompleto')
            for name in names-{'manifest.json'}:
                content=tar.extractfile(name).read()
                if hashlib.sha256(content).hexdigest()!=manifest['sha256'].get(name):raise ValueError('Hash de copia incorrecto')
            if tar.extractfile('jornada.dump').read(5)!=b'PGDMP':raise ValueError('Dump incorrecto')
            tar.extractall(root,filter='data')
            for p in root.iterdir():p.chmod(0o600)
    # No database operations or automatic writer startup occur during unpack.
if __name__=='__main__':
    if len(sys.argv)!=4 or sys.argv[1] not in ('pack','unpack'):raise SystemExit('Uso: employee.backup pack|unpack origen destino')
    {'pack':pack,'unpack':unpack}[sys.argv[1]](*sys.argv[2:])
