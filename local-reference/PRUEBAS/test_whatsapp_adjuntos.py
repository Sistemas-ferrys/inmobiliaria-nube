"""Exercise upload order and send-once with a simulated WhatsApp DOM driver."""
import sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'campanas/ARCHIVOS_INTERNOS_NO_MODIFICAR'))
from web_sender import NavegadorWhatsApp

class Element:
    def __init__(self,driver,role):self.driver=driver;self.role=role;self.id=role
    def is_displayed(self):return True
    def find_elements(self,*args):return []
    def click(self):
        self.driver.events.append(self.role)
        if self.role=='attach':self.driver.open=True
        if self.role=='option':self.driver.selected=True
        if self.role=='send':self.driver.sent=True
    def get_attribute(self,key):return self.driver.accept if key=='accept' else ''
    def send_keys(self,path):
        assert self.driver.open and self.driver.selected
        self.driver.events.append('upload');self.driver.loaded=True
class Driver:
    def __init__(self,kind):
        self.events=[];self.open=False;self.selected=False;self.loaded=False;self.sent=False
        self.accept='image/*,video/mp4' if kind=='imagen' else '*'
    def find_elements(self,*args):return [Element(self,'option')] if self.open else []
    def execute_script(self,script,*args):
        if 'const root=document.querySelector' in script:return Element(self,'attach')
        if script=='return window._ppInput;':return Element(self,'input') if self.selected else None
        if 'const nodes=' in script:return [Element(self,'send')] if self.loaded else []
        if 'naturalWidth' in script:return True
        if 'delete window._ppOriginalClick' in script:self.events.append('restore')

class AttachmentTests(unittest.TestCase):
    def run_case(self,kind,wrong=False):
        driver=Driver(kind)
        if wrong:driver.accept='*'
        bot=NavegadorWhatsApp.__new__(NavegadorWhatsApp);bot.driver=driver;bot.log=lambda _:None
        photo=Element(driver,'photo')
        class Bubble:
            def find_elements(self,*args):return [photo]
        bubble=Bubble()
        with patch('web_sender._salientes',side_effect=lambda *a:[bubble] if driver.sent else []),patch('web_sender._identidad',return_value='new'),patch('web_sender._texto_saliente',return_value='archivo.pdf'):
            if wrong:
                with self.assertRaisesRegex(RuntimeError,'tipo de adjunto incorrecto'):bot._enviar_adjunto(Path('archivo.jpg'),'imagen')
            else:bot._enviar_adjunto(Path('archivo.pdf' if kind=='documento' else 'archivo.jpg'),kind)
        return driver.events
    def test_photo_opens_attachment_menu_selects_uploads_then_sends_once(self):
        self.assertEqual(self.run_case('imagen'),['attach','option','upload','restore','send'])
    def test_document_uses_same_menu_workflow(self):
        self.assertEqual(self.run_case('documento'),['attach','option','upload','restore','send'])
    def test_photo_never_sent_through_document_picker(self):
        self.assertEqual(self.run_case('imagen',True),['attach','option','restore'])

class ImmediateWait:
    def __init__(self,driver,*a,**kw):self.driver=driver
    def until(self,fn):
        from selenium.common.exceptions import TimeoutException
        result=fn(self.driver)
        if not result:raise TimeoutException('simulated missing confirmation')
        return result

class NoVisualConfirmationTests(unittest.TestCase):
    def test_empty_composer_after_enter_continues_to_photo_without_second_text(self):
        from selenium.webdriver.common.keys import Keys
        class Composer:
            text='Hola'
            presses=0
            def is_displayed(self):return True
            def send_keys(self,key):
                self.presses+=1;self.text=''
        composer=Composer()
        class Chat:
            def get(self,url):pass
            def find_elements(self,*args):return [composer]
        bot=NavegadorWhatsApp.__new__(NavegadorWhatsApp);bot.driver=Chat();bot.log=lambda _:None
        import tempfile
        from contextlib import contextmanager
        @contextmanager
        def prepare(path):yield 'imagen',path
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'photo.jpg';p.write_bytes(b'fixture')
            with patch('selenium.webdriver.support.ui.WebDriverWait',ImmediateWait),patch('web_sender._salientes',return_value=[]),patch('web_sender.preparar_adjunto',prepare),patch.object(bot,'_enviar_adjunto') as upload,patch('web_sender.time.sleep'):
                bot.enviar('+34600111222','Hola',[p])
            upload.assert_called_once_with(p,'imagen')
        self.assertEqual(composer.presses,1)
        self.assertTrue(bot.sin_confirmacion)
    def test_clicked_attachment_without_new_bubble_is_accepted_when_preview_closed(self):
        driver=Driver('imagen')
        original=driver.execute_script
        def execute(script,*args):
            if 'const nodes=' in script and driver.sent:return None
            return original(script,*args)
        driver.execute_script=execute
        bot=NavegadorWhatsApp.__new__(NavegadorWhatsApp);bot.driver=driver;bot.log=lambda _:None
        with patch('selenium.webdriver.support.ui.WebDriverWait',ImmediateWait),patch('web_sender._salientes',return_value=[]):
            bot._enviar_adjunto(Path('photo.jpg'),'imagen')
        self.assertEqual(driver.events.count('send'),1)
        self.assertIn('sin confirmación',bot.sin_confirmacion[0])
    def test_attachment_preview_still_open_is_not_reported_as_success(self):
        from web_sender import EnviosInciertos
        driver=Driver('imagen')
        bot=NavegadorWhatsApp.__new__(NavegadorWhatsApp);bot.driver=driver;bot.log=lambda _:None
        with patch('selenium.webdriver.support.ui.WebDriverWait',ImmediateWait),patch('web_sender._salientes',return_value=[]):
            with self.assertRaisesRegex(EnviosInciertos,'vista previa sigue abierta'):
                bot._enviar_adjunto(Path('photo.jpg'),'imagen')
        self.assertEqual(driver.events.count('send'),1)
    def test_whatsapp_direct_url_label_and_no_tracking_mutation(self):
        from Envio import AplicacionEnvioCorreo
        data={'cuerpo':'Hola {empresa}: {enlace}','landing':'https://example.com/piso'}
        text=AplicacionEnvioCorreo.mensaje_whatsapp(data,'Elena')
        self.assertEqual(text,'Hola Elena: Abrir enlace · example.com\nhttps://example.com/piso')
        app=AplicacionEnvioCorreo.__new__(AplicacionEnvioCorreo)
        with patch('Envio.pixel_seguimiento') as track:
            app.preparar_enlaces_whatsapp('campaign',data)
            track.assert_not_called()
    def test_accepted_log_does_not_claim_delivery_or_visual_confirmation(self):
        from Envio import AplicacionEnvioCorreo
        from types import SimpleNamespace
        result=AplicacionEnvioCorreo.detalle_confirmacion_whatsapp(SimpleNamespace(sin_confirmacion=['Texto']))
        self.assertIn('sin confirmación visual',result)
        self.assertIn('Entrega no comprobada',result)

class PreviewSelectionTests(unittest.TestCase):
    def test_menu_already_open_is_not_toggled_closed(self):
        driver=Driver('imagen');driver.open=True
        bot=NavegadorWhatsApp.__new__(NavegadorWhatsApp);bot.driver=driver;bot.log=lambda _:None
        original=driver.execute_script
        driver.execute_script=lambda s,*a:[] if 'const nodes=' in s and driver.sent else original(s,*a)
        with patch('selenium.webdriver.support.ui.WebDriverWait',ImmediateWait),patch('web_sender._salientes',return_value=[]):
            bot._enviar_adjunto(Path('photo.jpg'),'imagen')
        self.assertNotIn('attach',driver.events)
        self.assertEqual(driver.events.count('send'),1)
    def test_existing_chat_send_button_is_not_clicked(self):
        driver=Driver('documento');old=Element(driver,'old-chat-send')
        bot=NavegadorWhatsApp.__new__(NavegadorWhatsApp);bot.driver=driver;bot.log=lambda _:None
        def buttons():return [old]+([Element(driver,'send')] if driver.loaded and not driver.sent else [])
        with patch.object(bot,'_botones_envio',side_effect=buttons),patch('selenium.webdriver.support.ui.WebDriverWait',ImmediateWait),patch('web_sender._salientes',return_value=[]):
            bot._enviar_adjunto(Path('document.pdf'),'documento')
        self.assertNotIn('old-chat-send',driver.events)
        self.assertEqual(driver.events.count('send'),1)
