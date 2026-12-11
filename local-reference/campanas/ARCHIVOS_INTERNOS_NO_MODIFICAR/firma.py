"""Per-sender email footer, stored with the sender; no Outlook dependency."""
import base64
import html
import re
from email import policy
from email.parser import BytesParser
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.image import MIMEImage
from html.parser import HTMLParser
from pathlib import Path

class Cleaner(HTMLParser):
    tags = set('p br div span table tbody thead tr td th a img b strong i em u small hr ul ol li'.split())
    attrs = set('style href src alt title width height colspan rowspan cellpadding cellspacing border align'.split())
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out=[]; self.text=[]; self.block=0
    def handle_starttag(self, tag, attrs):
        if tag in ('script','style','iframe','object','head'):
            self.block+=1; return
        if self.block or tag not in self.tags: return
        clean=[]
        for k,v in attrs:
            v=v or ''
            if k not in self.attrs: continue
            if k=='href' and not re.match(r'^(https?://|mailto:|tel:)',v,re.I): continue
            if k=='src' and not re.match(r'^(https://|cid:)',v,re.I): continue
            if k=='style' and re.search(r'url\s*\(|expression|@|behavior|javascript',v,re.I): continue
            clean.append(k+'="'+html.escape(v,quote=True)+'"')
        self.out.append('<'+tag+(' '+' '.join(clean) if clean else '')+'>')
        if tag in ('br','p','div','tr'): self.text.append('\n')
    def handle_endtag(self,tag):
        if tag in ('script','style','iframe','object','head'):
            self.block=max(0,self.block-1); return
        if not self.block and tag in self.tags and tag not in ('img','br','hr'):
            self.out.append('</'+tag+'>')
            if tag in ('p','div','tr'): self.text.append('\n')
    def handle_data(self,data):
        if not self.block:
            self.out.append(html.escape(data));self.text.append(data)

def clean_html(value):
    parser=Cleaner();parser.feed(value)
    return ''.join(parser.out),re.sub(r'\n{3,}','\n\n',''.join(parser.text)).strip()

def from_text(value):
    return {'html':'<div>'+html.escape(value).replace('\n','<br>')+'</div>','text':value,'images':[]}

def import_footer(path):
    path=Path(path)
    if path.stat().st_size>10*1024*1024: raise ValueError('El pie supera 10 MB. Usa un correo que contenga solo la firma.')
    images=[]
    if path.suffix.lower()=='.eml':
        msg=BytesParser(policy=policy.default).parsebytes(path.read_bytes())
        body=msg.get_body(preferencelist=('html','plain'))
        if body is None: raise ValueError('El correo no contiene un cuerpo de texto o HTML.')
        if body.get_content_type()=='text/plain': return from_text(body.get_content())
        value=body.get_content()
        for part in msg.walk():
            cid=str(part.get('Content-ID','')).strip('<>')
            if cid and part.get_content_type() in ('image/png','image/jpeg','image/gif'):
                images.append({'cid':cid,'subtype':part.get_content_subtype(),'data':base64.b64encode(part.get_payload(decode=True) or b'').decode()})
    else:
        raw=path.read_bytes()
        try: value=raw.decode('utf-8-sig')
        except UnicodeDecodeError: value=raw.decode('cp1252')
        if path.suffix.lower()=='.txt': return from_text(value)
    content,text=clean_html(value)
    refs=set(re.findall(r'cid:([^"\s<>]+)',content,re.I))
    found={x['cid'] for x in images}
    if refs-found: raise ValueError('Faltan imágenes incrustadas. Importa el correo original .eml completo.')
    if re.search(r'<img[^>]*>',content,re.I) and re.search(r'<img(?![^>]*\bsrc=)[^>]*>',content,re.I):
        raise ValueError('Hay imágenes locales no incluidas. Envía la firma desde Outlook e importa ese correo .eml.')
    return {'html':content,'text':text,'images':[x for x in images if x['cid'] in refs]}

def append_footer(plain,html_body,footer):
    footer=footer or {}
    content,_=clean_html(footer.get('html',''))
    if content:
        block='<div style="margin-top:24px">'+content+'</div>'
        html_body=re.sub(r'</body>',lambda _:block+'</body>',html_body,count=1,flags=re.I) if re.search(r'</body>',html_body,re.I) else html_body+block
        plain+='\n\n'+(footer.get('text') or clean_html(content)[1])
    alternative=MIMEMultipart('alternative')
    alternative.attach(MIMEText(plain,'plain','utf-8'))
    related=MIMEMultipart('related')
    related.attach(MIMEText(html_body,'html','utf-8'))
    for image in footer.get('images',[]) if content else []:
        cid=image['cid']
        if any(c in cid for c in '\r\n<>'): raise ValueError('Identificador de imagen inválido')
        part=MIMEImage(base64.b64decode(image['data'],validate=True),_subtype=image['subtype'])
        part.add_header('Content-ID','<'+cid+'>')
        part.add_header('Content-Disposition','inline')
        related.attach(part)
    alternative.attach(related)
    return alternative

def preview(footer):
    content,_=clean_html(footer.get('html',''))
    for image in footer.get('images',[]):
        content=content.replace('cid:'+image['cid'],'data:image/'+image['subtype']+';base64,'+image['data'])
    return '<!doctype html><meta charset="utf-8"><body>'+content+'</body>'
