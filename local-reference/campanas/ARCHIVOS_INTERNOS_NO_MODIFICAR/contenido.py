"""Texto y HTML seguros, con enlaces explícitos para todos los clientes de correo."""
import html
import re
from urllib.parse import urlsplit

URL=re.compile(r'https?://[^\s<>"\']+',re.I)

def texto_mensaje(texto,enlace=''):
    if '{enlace}' in texto:return texto.replace('{enlace}',enlace)
    urls={_partes_url(m.group())[0] for m in URL.finditer(texto)}
    return texto+('\n\n'+enlace if enlace and enlace not in urls else '')

def _partes_url(value):
    tail=''
    while value and (value[-1] in '.,;:!?' or (value[-1]==')' and value.count(')')>value.count('('))):
        tail=value[-1]+tail;value=value[:-1]
    return value,tail

def html_mensaje(texto,enlace='',pixel='',transform_url=None):
    text=texto_mensaje(texto,enlace)
    parts=[];cursor=0
    for match in URL.finditer(text):
        parts.append(html.escape(text[cursor:match.start()]))
        url,tail=_partes_url(match.group())
        try:
            parsed=urlsplit(url);host=parsed.netloc;maps=parsed.hostname or ''
        except ValueError:
            parts.append(html.escape(match.group()));cursor=match.end();continue
        if not host:
            parts.append(html.escape(match.group()));cursor=match.end();continue
        label=('Ver ubicación' if maps=='maps.app.goo.gl' or maps=='maps.google.com' or (maps in ('google.com','www.google.com') and urlsplit(url).path.startswith('/maps')) else 'Abrir enlace')
        label+=' · '+host
        target=transform_url(url) if transform_url else url
        parts.append('<a href="'+html.escape(target,quote=True)+'" style="color:#1f5134;text-decoration:underline;font-weight:bold">'+html.escape(label)+'</a>'+html.escape(tail))
        cursor=match.end()
    parts.append(html.escape(text[cursor:]))
    body=''.join(parts).replace('\n','<br>\n')
    image=('<img src="'+html.escape(pixel,quote=True)+'" width="1" height="1" alt="">') if pixel else ''
    return '<!doctype html><html><body style="font-family:Arial,sans-serif;line-height:1.6;color:#252525"><div style="max-width:620px">'+body+'</div>'+image+'</body></html>'


def texto_whatsapp(texto,enlace=''):
    """WhatsApp plain text: label + actual URL, never an HTML/Markdown anchor."""
    if '{enlace}' not in texto:
        return texto_mensaje(texto,enlace)
    if not enlace:return texto.replace('{enlace}','')
    try:host=urlsplit(enlace).netloc
    except ValueError:host=''
    label='Abrir enlace'+(' · '+host if host else '')
    return texto.replace('{enlace}',label+'\n'+enlace)
