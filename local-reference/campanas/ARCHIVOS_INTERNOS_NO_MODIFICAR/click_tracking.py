"""Seguimiento público opcional. Los registros de envío siguen conectando directamente a Odoo."""
import hashlib,hmac,os,sys
from pathlib import Path
from urllib.parse import urlsplit,urlencode,parse_qs
from contenido import URL,_partes_url,texto_mensaje
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from mvp import load_env

def config_tracking():
    load_env(ROOT/'.env')
    url=os.environ.get('TRACKING_URL','').strip().rstrip('/')
    secret=os.environ.get('MONITOR_SECRET','')
    if not url:return '', ''
    p=urlsplit(url)
    if p.scheme!='https' or not p.netloc or p.username or p.password or p.query or p.fragment:
        raise ValueError('TRACKING_URL debe ser HTTPS sin usuario, parámetros ni fragmentos')
    if len(secret)<32:raise ValueError('MONITOR_SECRET debe tener al menos 32 caracteres')
    return url,secret

def pixel_seguimiento(identifier,company):
    url,secret=config_tracking()
    if not url:return ''
    sig=hmac.new(secret.encode(),f'open\n{identifier}\n{int(company)}'.encode(),hashlib.sha256).hexdigest()
    return url+'?'+urlencode({'backend':'odoo','event':'open','id':identifier,'company_id':int(company),'sig':sig})

def enlace_seguimiento(url,pixel):
    if not pixel:return url
    p=urlsplit(pixel);q=parse_qs(p.query)
    if p.scheme!='https' or q.get('backend')!=['odoo']:return url
    endpoint,secret=config_tracking()
    if not endpoint:return url
    identifier=q['id'][0];company=int(q['company_id'][0])
    sig=hmac.new(secret.encode(),f'{identifier}\n{company}\n{url}'.encode(),hashlib.sha256).hexdigest()
    return endpoint+'?'+urlencode({'backend':'odoo','event':'click','id':identifier,'company_id':company,'url':url,'sig':sig})

def texto_seguimiento(texto,enlace,pixel):
    def replace(match):
        url,tail=_partes_url(match.group())
        return enlace_seguimiento(url,pixel)+tail
    return URL.sub(replace,texto_mensaje(texto,enlace))
