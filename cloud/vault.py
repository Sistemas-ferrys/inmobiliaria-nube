"""Credentials encrypted at rest; master key only in the server environment."""
import json,os,secrets,tempfile
from pathlib import Path

def location():return Path(os.getenv('DATA_DIR','/data'))/'secrets.enc'
def cipher():
    from cryptography.fernet import Fernet
    key=os.getenv('INTEGRATION_MASTER_KEY','')
    if not key:raise ValueError('Configurar INTEGRATION_MASTER_KEY antes de guardar credenciales')
    return Fernet(key.encode())
def read():
    p=location()
    return json.loads(cipher().decrypt(p.read_bytes())) if p.exists() else {}
def get(name):return os.getenv(name,'') or read().get(name,'')
def put(name,value):
    from .deployment import cloud_role,forbidden
    if cloud_role() and forbidden(name):raise ValueError('Esa credencial pertenece al equipo local; no se guarda en nube')
    import re
    if not re.fullmatch(r'[A-Z][A-Z0-9_]{2,80}',name):raise ValueError('Nombre de variable inválido')
    if name in ('DATABASE_URL','INTEGRATION_MASTER_KEY','SESSION_SECRET','PANEL_PASSWORD'):raise ValueError('Esta variable se cambia solo en .env')
    if not isinstance(value,str) or len(value)>12000:raise ValueError('Credencial inválida')
    values=read();values[name]=value;p=location();p.parent.mkdir(parents=True,exist_ok=True)
    # Lock protects atomic read/modify/write across web threads/processes.
    import fcntl
    with open(p.with_suffix('.lock'),'a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX);values=read();values[name]=value
        fd,tmp=tempfile.mkstemp(dir=p.parent,prefix='vault-')
        try:
            os.fchmod(fd,0o600)
            with os.fdopen(fd,'wb') as f:f.write(cipher().encrypt(json.dumps(values).encode()))
            os.replace(tmp,p)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
def configured(name):return bool(get(name))
