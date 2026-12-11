"""Authenticated streaming encryption and safe extraction of server backups."""
import base64,os,sys,secrets,tarfile
from pathlib import Path
from cryptography.hazmat.primitives.ciphers import Cipher,algorithms,modes

MAGIC=b'PPBACKUP1'
def key():
    raw=base64.urlsafe_b64decode(os.environ['BACKUP_KEY'])
    if len(raw)!=32:raise ValueError('BACKUP_KEY debe contener 32 bytes codificados en base64')
    return raw
def encrypt(source,destination):
    nonce=secrets.token_bytes(12);worker=Cipher(algorithms.AES(key()),modes.GCM(nonce)).encryptor();worker.authenticate_additional_data(MAGIC)
    tmp=Path(str(destination)+'.tmp')
    try:
        with open(source,'rb') as src,open(tmp,'wb') as dst:
            os.chmod(tmp,0o600);dst.write(MAGIC+nonce)
            while chunk:=src.read(1024*1024):dst.write(worker.update(chunk))
            dst.write(worker.finalize());dst.write(worker.tag)
        os.replace(tmp,destination)
    finally:tmp.unlink(missing_ok=True)
def decrypt(source,destination):
    tmp=Path(str(destination)+'.tmp')
    try:
        with open(source,'rb') as src:
            if src.read(len(MAGIC))!=MAGIC:raise ValueError('Formato de copia incorrecto')
            nonce=src.read(12);src.seek(-16,2);tag=src.read(16);remaining=src.tell()-16-len(MAGIC)-12;src.seek(len(MAGIC)+12)
            worker=Cipher(algorithms.AES(key()),modes.GCM(nonce,tag)).decryptor();worker.authenticate_additional_data(MAGIC)
            with open(tmp,'wb') as dst:
                os.chmod(tmp,0o600)
                while remaining:
                    chunk=src.read(min(1024*1024,remaining))
                    if not chunk:raise ValueError('Copia truncada')
                    remaining-=len(chunk);dst.write(worker.update(chunk))
                dst.write(worker.finalize())
        os.replace(tmp,destination)
    finally:tmp.unlink(missing_ok=True)
def unpack(source,destination):
    root=Path(destination);root.mkdir(parents=True,exist_ok=True)
    with tarfile.open(source) as archive:
        for member in archive.getmembers():
            if not member.isfile() and not member.isdir():raise ValueError('La copia contiene enlaces o elementos no permitidos')
        archive.extractall(root,filter='data')
def replace_data(source,destination):
    import shutil,tempfile
    root=Path(destination)
    if str(root) not in ('/data','/private'):raise ValueError('La sustitución completa solo admite /data o /private dentro del contenedor')
    with tempfile.TemporaryDirectory() as directory:
        unpack(source,directory)
        for item in root.iterdir():
            if item.is_dir() and not item.is_symlink():shutil.rmtree(item)
            else:item.unlink()
        for item in Path(directory).iterdir():shutil.move(str(item),root/item.name)

def replace_data_stdin(source,destination):
    import tempfile,shutil
    if source!='-':raise ValueError('La restauración de datos usa stdin')
    with tempfile.TemporaryDirectory() as folder:
        path=Path(folder)/'data.tar'
        with open(path,'wb') as stream:shutil.copyfileobj(sys.stdin.buffer,stream)
        replace_data(path,destination)

def merge_env(old,current):
    def read(p):return {line.split('=',1)[0]:line.split('=',1)[1] for line in Path(p).read_text().splitlines() if line and not line.startswith('#') and '=' in line}
    incoming=read(old);existing=read(current)
    preserve=('APP_DOMAIN','POSTGRES_PASSWORD','POSTGRES_USER','POSTGRES_DB','DOCKER_PLATFORM','COMPOSE_PROJECT_NAME','BACKUP_KEY','PANEL_PASSWORD','SESSION_SECRET','PG_INGRESS_PASSWORD','PG_RECEIVER_PASSWORD','PG_ADMIN_PASSWORD','PG_PRIVATE_PASSWORD','DEPLOYMENT_ENV','OLLAMA_URL','OLLAMA_MODEL','LOCAL_PANEL_PORT','PYTHON_IMAGE','POSTGRES_IMAGE','NODE_IMAGE','CADDY_IMAGE','OLLAMA_IMAGE')
    for k in preserve:
        if k in existing:incoming[k]=existing[k]
    # Resume with sending disabled; restored queued jobs need review.
    incoming['SEND_ENABLED']='false'
    incoming['CHATBOT_SEND_ENABLED']='false'
    incoming['SIMULATION_MODE']='true'
    incoming['EXTERNAL_ACTIONS_AUTHORIZED']='false'
    Path(current).write_text('\n'.join(k+'='+v for k,v in incoming.items())+'\n');os.chmod(current,0o600)
if __name__=='__main__':
    actions={'encrypt':encrypt,'decrypt':decrypt,'unpack':unpack,'merge-env':merge_env,'replace-data':replace_data,'replace-data-stdin':replace_data_stdin}
    if len(sys.argv)!=4 or sys.argv[1] not in actions:raise SystemExit('Uso: backup_crypto encrypt|decrypt|unpack|merge-env origen destino')
    actions[sys.argv[1]](sys.argv[2],sys.argv[3])
