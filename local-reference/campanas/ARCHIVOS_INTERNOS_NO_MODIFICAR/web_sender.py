"""Automatización optativa de Chrome, limitada a la sesión activa de WhatsApp Web."""
from pathlib import Path
import importlib
import mimetypes
import re
import subprocess
import sys
import time
import tempfile
from contextlib import contextmanager
from core import chat_url

class EnviosInciertos(RuntimeError): pass

def _preparar_selenium(log):
    """Prepara Selenium una sola vez al usar WhatsApp en este Python."""
    try:
        return importlib.import_module('selenium.webdriver'), importlib.import_module('selenium.webdriver.chrome.options').Options
    except ImportError:
        log('Preparando WhatsApp automáticamente. Puede tardar unos minutos la primera vez…')
    python=Path(sys.executable)
    if python.name.lower()=='pythonw.exe':python=python.with_name('python.exe')
    base=[str(python),'-m']
    try:
        pip=subprocess.run(base+['pip','--version'],capture_output=True,timeout=15)
        if pip.returncode:
            subprocess.run(base+['ensurepip','--upgrade'],capture_output=True,timeout=180,check=True)
        install=base+['pip','install']
        if sys.prefix==sys.base_prefix:install+=['--user']
        subprocess.run(install+['selenium>=4.20,<5'],capture_output=True,timeout=300,check=True)
        importlib.invalidate_caches()
        webdriver=importlib.import_module('selenium.webdriver')
        options=importlib.import_module('selenium.webdriver.chrome.options').Options
        log('WhatsApp preparado. Abriendo Chrome…')
        return webdriver,options
    except (OSError,subprocess.SubprocessError,ImportError) as exc:
        raise RuntimeError('No se pudo preparar WhatsApp automáticamente. Comprueba Internet y prueba PREPARAR_AUTOMATICO.bat. No se inició el envío.') from exc

def _texto_visible(value):
    value=re.sub(r'[\u200b-\u200f\u2060\ufeff]', '', value or '')
    return ' '.join(value.split())

def _identidad(element):
    return element.get_attribute('data-id') or element.id

def _salientes(driver,by):
    return driver.find_elements(by,'div.message-out, #main [data-id^="true_"]')

def _texto_saliente(element):
    return _texto_visible(element.get_attribute('textContent') or
                          element.get_attribute('innerText') or element.text)

def tipo_adjunto(path):
    """Detect file content, not only the filename. Never send an image as a document."""
    path=Path(path)
    try:
        from PIL import Image
    except ImportError:
        raise RuntimeError('Ejecuta PREPARAR_WHATSAPP.cmd para instalar Pillow antes de enviar adjuntos') from None
    try:
        with Image.open(path) as image:
            image.verify()
        return 'imagen'
    except (OSError,ValueError):
        mime=mimetypes.guess_type(path.name)[0] or ''
        if mime.startswith('image/') or path.suffix.lower() in {'.heic','.heif','.avif','.svg'}:
            raise RuntimeError('Imagen no compatible o dañada: '+path.name+'. Guarda una copia JPG o PNG. No se enviará como documento.')
        return 'documento'

@contextmanager
def preparar_adjunto(path):
    path=Path(path);kind=tipo_adjunto(path)
    if kind=='documento':
        yield kind,path
        return
    from PIL import Image,ImageOps
    with Image.open(path) as original:
        # Normalize static photos to JPEG, including TIFF/BMP/WebP, without changing the source.
        if getattr(original,'is_animated',False):
            raise RuntimeError('Imagen animada: '+path.name+'. Prepara una foto JPG/PNG; no se enviará como documento.')
        with tempfile.TemporaryDirectory(prefix='pp-foto-') as folder:
            image=ImageOps.exif_transpose(original).convert('RGBA')
            image.thumbnail((4096,4096))
            background=Image.new('RGB',image.size,'white');background.paste(image,mask=image.getchannel('A'))
            target=Path(folder)/(path.stem+'.jpg')
            background.save(target,'JPEG',quality=92,optimize=True)
            yield kind,target

def input_compatible(accept,kind):
    value=(accept or '').lower()
    if kind=='imagen':return 'image' in value or any(x in value for x in ('.jpg','.jpeg','.png','.webp'))
    return value in ('','*','*/*') or not any(x in value for x in ('image','video','.jpg','.png'))

class NavegadorWhatsApp:
    def __init__(self,profile,log):
        self.log=log
        webdriver,Options=_preparar_selenium(log)
        options=Options()
        bundled=Path(__file__).resolve().parents[2]/'Preparar_PC/navegadores'
        binaries=sorted(bundled.glob('chromium-*/**/chrome.exe')) if bundled.exists() else []
        if binaries: options.binary_location=str(binaries[-1])
        options.add_argument('--user-data-dir='+str(Path(profile).resolve()))
        options.add_argument('--start-maximized')
        self.diag_dir=Path(profile).resolve().parent
        self.driver=webdriver.Chrome(options=options)
        self.driver.get('https://web.whatsapp.com/')

    def listo(self,seconds=180):
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support.ui import WebDriverWait
        self.log('Esperando la sesión de WhatsApp Web. Escanea el QR si aparece.')
        WebDriverWait(self.driver,seconds).until(lambda d: bool(d.find_elements(By.CSS_SELECTOR,'#pane-side')))
        return True

    def enviar(self,phone,msg,adjunto=None):
        from selenium.webdriver.common.by import By
        from selenium.webdriver.common.keys import Keys
        from selenium.webdriver.support.ui import WebDriverWait
        
        paths=[Path(p).resolve() for p in (adjunto if isinstance(adjunto,(list,tuple)) else [adjunto]) if p]
        if any(not p.is_file() or not 0<p.stat().st_size<=50*1024*1024 for p in paths):
            raise RuntimeError('Un adjunto no existe, está vacío o supera 50 MB. No se inició el envío.')
        
        for attachment in paths:
            with preparar_adjunto(attachment):pass
        self.driver.get(chat_url(phone,msg))
        
        def composer(d):
            candidates=d.find_elements(By.CSS_SELECTOR,'footer [contenteditable="true"]')
            return next((e for e in candidates if e.is_displayed()),False)
        
        self.sin_confirmacion=[]
        text_confirmed=False
        text_sent_uncertain=False
        sent_files=[]
        self._fase_documento="preparar el texto"
        
        try:
            editable=WebDriverWait(self.driver,60).until(composer)
            expected=_texto_visible(msg)
            if expected:
                WebDriverWait(self.driver,15).until(lambda d: _texto_visible(editable.text)==expected)
                before={_identidad(e) for e in _salientes(self.driver,By.CSS_SELECTOR)}
                self._fase_documento="confirmar el texto enviado"
                editable.send_keys(Keys.ENTER)
                
                def observed(d):
                    for outgoing in reversed(_salientes(d,By.CSS_SELECTOR)[-30:]):
                        if _identidad(outgoing) in before: continue
                        actual=_texto_saliente(outgoing)
                        if actual and expected in actual:
                            return True
                    return False
                
                try:
                    WebDriverWait(self.driver, 15).until(observed)
                    text_confirmed=True
                except Exception:
                    current=composer(self.driver)
                    if not current or _texto_visible(current.text): raise
                    text_sent_uncertain=True
                    self.sin_confirmacion.append('Texto aceptado sin confirmación visual')
                    self.log('[ACEPTADO] Se pulsó Enviar y el cuadro quedó vacío; continúo con los adjuntos sin repetir el texto.')
            else:
                text_confirmed=True

            for path in paths:
                status_txt = "Texto confirmado. " if text_confirmed else "Texto enviado. "
                with preparar_adjunto(path) as (kind,prepared):
                    self.log(status_txt + ('Cargando foto: ' if kind=='imagen' else 'Cargando documento: ') + path.name)
                    self._enviar_adjunto(prepared,kind)
                sent_files.append(path.name)
                time.sleep(1.5)
                
        except Exception as exc:
            pending=path.name if paths and 'path' in locals() else ''
            detail=('Texto confirmado; archivo no confirmado: '+pending+'. ') if text_confirmed and paths and pending not in sent_files else ''
            if text_sent_uncertain and paths:
                detail=('Texto sin confirmar; documento observado: ' if pending in sent_files else
                        'Texto sin confirmar; archivo no confirmado: ')+pending+'. '
            if sent_files and len(paths)>1:
                detail+='Archivos ya observados: '+', '.join(sent_files)+'. No los reenvíes. '
            detail+='Fase: '+self._fase_documento+' ('+type(exc).__name__+'). '
            if isinstance(exc,RuntimeError) and not isinstance(exc,EnviosInciertos) and str(exc).strip():
                detail+=str(exc).strip()+' '
            self.log(detail)
            self._diagnostico_controles()
            raise EnviosInciertos(detail+'No se pudo confirmar el envío completo en WhatsApp Web. Comprueba el chat; no reenvíes lo que ya aparezca. Estado Incierto en el historial local y pendiente de sincronizar con Odoo.') from exc

    def _botones_envio(self):
        return self.driver.execute_script(r"""
          const nodes=[...document.querySelectorAll('[data-icon],[aria-label],button,[role="button"]')];
          const visible=e=>e.getClientRects().length&&!e.closest('[hidden],[aria-hidden="true"]')&&getComputedStyle(e).visibility!=='hidden';
          const matches=nodes.filter(e=>{
            const icon=e.getAttribute('data-icon')||'';
            const label=(e.getAttribute('aria-label')||'').trim();
            return /(^|[-_])send([-_]|$)/i.test(icon)||/^(?:(?:enviar|send)(?:\s+(?:mensaje|message|archivo|file))?|enviar\s+\d+\s+seleccionad[oa]s?|send\s+\d+\s+selected)$/i.test(label);
          }).map(e=>e.closest('button,[role="button"]')||e);
          return [...new Set(matches)].filter(e=>visible(e)&&!e.closest('.message-out,.message-in,#pane-side,header')&&e.getAttribute('aria-disabled')!=='true'&&!e.disabled);
        """) or []

    def _enviar_adjunto(self,path,kind):
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support.ui import WebDriverWait
        from selenium.common.exceptions import StaleElementReferenceException
        wait=WebDriverWait(self.driver,30,ignored_exceptions=(StaleElementReferenceException,))
        selector=('[aria-label="Fotos y vídeos" i], [aria-label="Fotos y videos" i], [aria-label="Photos & videos" i], [aria-label="Photos and videos" i]' if kind=='imagen' else '[aria-label="Documento" i], [aria-label="Document" i]')
        self._fase_documento='elegir '+kind+' en el menú de adjuntos'
        # Capture only the file picker selected by WhatsApp; always restore the browser method.
        self.driver.execute_script("""
          window._ppInput=null;window._ppOriginalClick=HTMLInputElement.prototype.click;
          HTMLInputElement.prototype.click=function(){if(this.type==='file'){window._ppInput=this;return;}return window._ppOriginalClick.apply(this,arguments);};
        """)
        try:
            def menu_option(driver):
                options=[e for e in driver.find_elements(By.CSS_SELECTOR,selector) if e.is_displayed() and not e.find_elements(By.XPATH,'ancestor::*[contains(@class,"message-out") or contains(@class,"message-in")]')]
                if options:return options[0]
                # Some WhatsApp versions use visible text instead of aria-labels.
                phrases=['Fotos y vídeos','Fotos y videos','Fotos y video','Fotos y vídeo','Photos & videos','Photos and videos','Photos & Videos'] if kind=='imagen' else ['Documento','Document']
                for phrase in phrases:
                    for e in reversed(driver.find_elements(By.XPATH,'//*[not(self::script) and not(self::style) and normalize-space(.)="'+phrase+'"]')):
                        if e.is_displayed() and not e.find_elements(By.XPATH,'ancestor::*[contains(@class,"message-out") or contains(@class,"message-in")]'):return e
                return False
            if not menu_option(self.driver):
                self._fase_documento='abrir menú Adjuntar'
                def attach_button(driver):
                    # WhatsApp sometimes renders the icon inside a button, with new wds names.
                    return driver.execute_script("""
                      const root=document.querySelector('#main footer');if(!root)return null;
                      const visible=e=>e.getClientRects().length&&!e.closest('[aria-hidden="true"]');
                      const nodes=[...root.querySelectorAll('button,[role="button"],[data-icon]')];
                      const matches=nodes.filter(e=>{
                        const label=(e.getAttribute('aria-label')||e.getAttribute('title')||'').toLowerCase();
                        const icon=(e.getAttribute('data-icon')||'').toLowerCase();
                        return visible(e)&&(/adjuntar|attach/.test(label)||
                          ['attach','attachment','paperclip','plus','clip','plus-rounded','attach-menu-plus','wds-ic-plus-rounded','wds-ic-plus','wds-ic-attach','wds-ic-attach-file'].includes(icon));
                      }).map(e=>e.closest('button,[role="button"]')||e);
                      const unique=[...new Set(matches)].filter(visible);
                      return unique.length===1?unique[0]:null;
                    """)
                button=wait.until(attach_button)
                button.click()
            self._fase_documento='seleccionar Fotos y videos' if kind=='imagen' else 'seleccionar Documento'
            wait.until(menu_option).click()
            def selected_input(driver):
                return driver.execute_script('return window._ppInput;') or False
            # The menu may create its picker asynchronously.
            from selenium.common.exceptions import TimeoutException
            try: upload=WebDriverWait(self.driver,5).until(selected_input)
            except TimeoutException: upload=None
            if upload is None:
                candidates=[e for e in self.driver.find_elements(By.CSS_SELECTOR,'input[type="file"]') if input_compatible(e.get_attribute('accept'),kind)]
                if len(candidates)!=1:raise RuntimeError('Selector de '+kind+' ambiguo. Revisar sin reenviar.')
                upload=candidates[0]
            if not input_compatible(upload.get_attribute('accept'),kind):raise RuntimeError('WhatsApp abrió un tipo de adjunto incorrecto. No se enviará como documento una imagen.')
            self._fase_documento='cargar '+kind+' y comprobar vista previa'
            previous_send={e.id for e in self._botones_envio()}
            upload.send_keys(str(path))
            self.log('Archivo cargado; esperando botón de envío de la vista previa: '+path.name)
        finally:
            self.driver.execute_script('if(window._ppOriginalClick){HTMLInputElement.prototype.click=window._ppOriginalClick;delete window._ppOriginalClick;}delete window._ppInput;')
        def preview_send(driver):
            # Accept preview footers. Only buttons newly visible after file selection qualify.
            buttons=[e for e in self._botones_envio() if e.id not in previous_send]
            return buttons[0] if len(buttons)==1 else False
        self._fase_documento='localizar botón Enviar de la vista previa'
        button=wait.until(preview_send)
        before={_identidad(e) for e in _salientes(self.driver,By.CSS_SELECTOR)}
        self._fase_documento='enviar '+kind+' desde la vista previa'
        button.click()  # Exactly one send action. Never follow with a second Enter.
        self._fase_documento='comprobar nueva burbuja de '+kind
        def observed(driver):
            for outgoing in reversed(_salientes(driver,By.CSS_SELECTOR)[-30:]):
                if _identidad(outgoing) in before:continue
                if kind=='documento' and path.name in _texto_saliente(outgoing):return True
                if kind=='imagen':
                    for img in outgoing.find_elements(By.CSS_SELECTOR,'img'):
                        if driver.execute_script('return arguments[0].naturalWidth>80&&arguments[0].naturalHeight>80;',img):return True
            return False
        from selenium.common.exceptions import TimeoutException
        try:
            wait.until(observed)
        except TimeoutException:
            # Only after a single preview-send click. Loading/menu errors remain errors.
            try:
                WebDriverWait(self.driver,5).until(lambda d:not preview_send(d))
            except TimeoutException:
                raise EnviosInciertos('La vista previa sigue abierta después de pulsar Enviar. No se da por enviado el archivo.')
            if not hasattr(self,'sin_confirmacion'):self.sin_confirmacion=[]
            self.sin_confirmacion.append(path.name+': aceptado sin confirmación visual')
            self.log('[ACEPTADO] Archivo enviado desde vista previa; sin confirmación visual: '+path.name)
            return
        self.log(('Foto' if kind=='imagen' else 'Documento')+' observado en el chat: '+path.name+' (no confirma entrega).')

    def _diagnostico_controles(self):
        """Structural troubleshooting only: no chat bodies, screenshots, phones or URLs."""
        try:
            import json
            values=self.driver.execute_script("""
              return [...document.querySelectorAll('[data-icon],input[type="file"],button,[role="button"]')]
                .filter(e=>e.matches('input[type="file"]')||e.getClientRects().length)
                .filter(e=>!e.closest('.message-in,.message-out,#pane-side,header'))
                .map(e=>({tag:e.tagName,icon:e.getAttribute('data-icon'),
                  accept:e.matches('input[type="file"]')?e.getAttribute('accept'):null,
                  role:e.getAttribute('role'),footer:!!e.closest('footer')})).slice(0,150);
            """)
            folder=Path(getattr(self,'diag_dir',tempfile.gettempdir()));folder.mkdir(parents=True,exist_ok=True)
            target=folder/('controles_whatsapp_'+time.strftime('%Y%m%d_%H%M%S')+'.json')
            target.write_text(json.dumps({'fase':self._fase_documento,'controles':values},ensure_ascii=False,indent=2),encoding='utf-8')
            self.log('Diagnóstico de controles (sin conversaciones): '+str(target))
        except Exception:
            self.log('No fue posible guardar el diagnóstico de controles.')

    def _diagnostico(self,nombre):
        try:
            import tempfile
            carpeta=getattr(self,'diag_dir',None) or Path(tempfile.gettempdir())
            carpeta=Path(carpeta);carpeta.mkdir(parents=True,exist_ok=True)
            base=carpeta/('diagnostico_whatsapp_'+time.strftime('%Y%m%d_%H%M%S'))
            html=self.driver.execute_script("var m=document.querySelector('#main');return m?m.outerHTML:document.body.outerHTML;") or ''
            base.with_suffix('.html').write_text(html[:600000],encoding='utf-8')
            try:self.driver.save_screenshot(str(base.with_suffix('.png')))
            except Exception:pass
            self.log('Diagnóstico guardado: '+str(base.with_suffix('.html')))
            return str(base)+'.html/.png'
        except Exception:
            return ''

    def cerrar(self):
        self.driver.quit()