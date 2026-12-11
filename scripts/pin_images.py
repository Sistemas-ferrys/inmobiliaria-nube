"""Resolve configured multiarch images to digests; never claim a runtime test."""
import argparse,json,os,re,subprocess,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent

def pin(root,run=subprocess.run,environment='oracle'):
    if environment not in ('local','oracle'):raise ValueError('Entorno no permitido')
    path=root/('.env.localdocker' if environment=='local' else '.env.cloud')
    lines=path.read_text().splitlines();values=dict(line.split('=',1) for line in lines if line and not line.startswith('#') and '=' in line)
    platform=values.get('DOCKER_PLATFORM','linux/arm64')
    if platform not in ('linux/arm64','linux/amd64'):raise ValueError('Plataforma no permitida')
    updates={}
    images=[('PYTHON_IMAGE','python:3.12-slim-bookworm'),('POSTGRES_IMAGE','postgres:17-bookworm'),('CADDY_IMAGE','caddy:2'),('NODE_IMAGE','node:22-bookworm-slim')]
    if environment=='oracle':images.append(('OLLAMA_IMAGE','ollama/ollama:latest'))
    for key,default in images:
        image=values.get(key) or default
        if not re.fullmatch(r'[a-zA-Z0-9./:@_-]{1,240}',image):raise ValueError('Referencia de imagen inválida')
        run(['docker','pull','--platform',platform,image],check=True,capture_output=True,text=True)
        result=run(['docker','image','inspect','--format','{{json .RepoDigests}}',image],check=True,capture_output=True,text=True)
        digests=json.loads(result.stdout)
        digest=next((x for x in digests if re.fullmatch(r'[a-zA-Z0-9./:_-]+@sha256:[0-9a-f]{64}',x)),None)
        if not digest:raise ValueError('No hay digest verificable para la imagen')
        updates[key]=digest
    for key,value in updates.items():
        lines=[line for line in lines if not line.startswith(key+'=')];lines.append(key+'='+value)
    fd,temp=tempfile.mkstemp(prefix='env-f1-',dir=root)
    try:
        os.fchmod(fd,0o600)
        with os.fdopen(fd,'w') as stream:stream.write('\n'.join(lines)+'\n')
        os.replace(temp,path)
    finally:
        if os.path.exists(temp):os.unlink(temp)
    return {'ok':True,'platform':platform,'images_pinned':list(updates)}
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--environment',choices=('local','oracle'),default='oracle');args=parser.parse_args()
    print(json.dumps(pin(ROOT,environment=args.environment)))
