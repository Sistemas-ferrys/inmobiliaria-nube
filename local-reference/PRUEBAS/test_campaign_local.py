import json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
INTERNAL=Path(__file__).resolve().parents[1]/'campanas/ARCHIVOS_INTERNOS_NO_MODIFICAR'
sys.path.insert(0,str(INTERNAL))
from web_sender import tipo_adjunto,preparar_adjunto,input_compatible
import odoo_service,send_guard
from contenido import html_mensaje
from click_tracking import enlace_seguimiento
try:
    from PIL import Image
except ImportError:
    Image=None

class CampaignTests(unittest.TestCase):
    @unittest.skipUnless(Image,'Ejecutar PREPARAR_WHATSAPP.cmd para pruebas de fotos')
    def test_images_use_photo_even_when_extension_is_wrong(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'photo.bin';Image.new('RGB',(100,120),'red').save(p,format='PNG')
            self.assertEqual(tipo_adjunto(p),'imagen')
            with preparar_adjunto(p) as (kind,photo):
                self.assertEqual(kind,'imagen');self.assertTrue(photo.exists())
                with Image.open(photo) as saved:self.assertEqual(saved.format,'JPEG')
            self.assertFalse(photo.exists());self.assertTrue(p.exists())
    @unittest.skipUnless(Image,'Pillow necesario')
    def test_pdf_remains_document_and_bad_image_does_not_fall_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'contrato.pdf';p.write_bytes(b'%PDF-1.7 example')
            with preparar_adjunto(p) as (kind,file):self.assertEqual(kind,'documento');self.assertEqual(file,p)
            p=Path(tmp)/'invalid.png';p.write_bytes(b'broken')
            with self.assertRaisesRegex(RuntimeError,'No se enviar'):tipo_adjunto(p)
    @unittest.skipUnless(Image,'Pillow necesario')
    def test_tiff_converted_but_animated_gif_rejected_before_sending(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'scan.tiff';Image.new('RGB',(100,100),'blue').save(p)
            with preparar_adjunto(p) as (kind,image):self.assertEqual(kind,'imagen');self.assertEqual(image.suffix,'.jpg')
            p=Path(tmp)/'animation.gif';Image.new('RGB',(100,100),'red').save(p,save_all=True,append_images=[Image.new('RGB',(100,100),'blue')],duration=100,loop=0)
            with self.assertRaisesRegex(RuntimeError,'animada'):
                with preparar_adjunto(p):pass
    def test_no_photo_document_selector_confusion(self):
        self.assertFalse(input_compatible('*','imagen'));self.assertTrue(input_compatible('image/*,video/mp4','imagen'))
        self.assertFalse(input_compatible('image/*,video/mp4','documento'));self.assertTrue(input_compatible('*','documento'))
    def test_local_transport_shares_env_and_does_not_send_secrets_as_arguments(self):
        from types import SimpleNamespace
        with patch('odoo_service.settings',return_value={'data_dir':'data'}),patch('odoo_service.find_node',return_value='/usr/bin/node'),patch('odoo_service.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout='{"ok":true}')) as run:
            odoo_service.request({'event':'bootstrap','id':'test-123456','secret':'never-copy'})
        args,kwargs=run.call_args
        self.assertTrue(args[0][1].endswith('campaigns-direct.mjs'));self.assertNotIn('never-copy',kwargs['input']);self.assertIn('BOT_LOCAL_DATA',kwargs['env'])
    def test_claims_survive_restart_and_separate_channels_and_companies(self):
        with tempfile.TemporaryDirectory() as tmp,patch('send_guard.DATA_DIR',Path(tmp)):
            send_guard.claim(1,'Oferta','correo','a@example.com')
            with self.assertRaisesRegex(RuntimeError,'ya reservado'):send_guard.claim(1,'oferta','correo','A@EXAMPLE.COM')
            send_guard.claim(2,'Oferta','correo','a@example.com');send_guard.claim(1,'Oferta','whatsapp','+34600000000')
    def test_local_links_never_route_to_retired_host(self):
        self.assertEqual(enlace_seguimiento('https://example.com','local://odoo?event=open'),'https://example.com')
        self.assertNotIn('<img',html_mensaje('Texto','https://example.com',''))

class MonitorTests(unittest.TestCase):
    def test_one_failed_message_keeps_review_and_continues_other_messages(self):
        import Seguimiento
        from email.message import EmailMessage
        messages={}
        for uid in ('1','2','3'):
            msg=EmailMessage();msg['From']='sender@example.com';msg['Subject']='Respuesta '+uid
            msg['In-Reply-To']='<original-'+uid+'>';msg.set_content('Quiero información')
            if uid=='3':msg['Auto-Submitted']='auto-replied'
            messages[uid]=msg.as_bytes()
        class Mailbox:
            def __enter__(self):return self
            def __exit__(self,*a):pass
            def login(self,*a):pass
            def select(self,*a,**kw):return 'OK',[]
            def uid(self,action,*args):
                if action=='search':return 'OK',[b'1 2 3']
                return 'OK',[(b'meta',messages[args[0].decode()])]
        monitor=Seguimiento.Monitor.__new__(Seguimiento.Monitor)
        monitor.log=lambda *a:None;monitor.guardar_estado=lambda state:None
        calls=[]
        def register(endpoint,payload):
            calls.append(payload)
            if len(calls)==1:raise RuntimeError('Asana pendiente')
            return {'ok':True,'matched':True}
        monitor.registrar=register;state={'uids':{}}
        with patch('Seguimiento.descifrar',return_value='placeholder'),patch('Seguimiento.imaplib.IMAP4_SSL',return_value=Mailbox()):
            monitor.revisar_perfil({'correo':'comercial@example.com'},'local://odoo','local',state)
        self.assertEqual(len(calls),2)
        self.assertEqual(state['uids']['comercial@example.com'],['2','3'])
        self.assertEqual(state['revisar']['comercial@example.com'],{'1':'Asana pendiente'})

class OdooCSVTests(unittest.TestCase):
    def test_odoo_export_three_variants_and_empty_contacts(self):
        from Envio import AplicacionEnvioCorreo as A
        headers=['id','name','email','phone']
        rows=[['external_1','Sin medios','',''],['external_2','Prueba','test@example.com',"'+34 600 111 222"]]
        for columns,channels in [([0,1,2,3],['correo','whatsapp']),([0,1,2],['correo']),([0,1,3],['whatsapp'])]:
            result=A.normalizar_filas([headers[i] for i in columns],[[r[i] for i in columns] for r in rows])
            self.assertEqual([x['canal'] for x in result],channels);self.assertEqual(len(A.avisos_csv),1)
            for item in result:
                if item['canal']=='whatsapp':self.assertEqual(item['telefono'],'+34600111222')
    def test_missing_both_channel_columns_and_duplicate_aliases_rejected(self):
        from Envio import AplicacionEnvioCorreo as A
        for heads,row in [(['id','name'],['x','Name']),(['name','email','correo'],['Name','a@example.com','b@example.com'])]:
            with self.assertRaises(ValueError):A.normalizar_filas(heads,[row])
    def test_invalid_channel_does_not_discard_other_channel(self):
        from Envio import AplicacionEnvioCorreo as A
        rows=A.normalizar_filas(['name','email','phone'],[['Prueba','a@example.com','incorrecto'],['Otra','invalid','600111223']])
        self.assertEqual([r['canal'] for r in rows],['correo','whatsapp']);self.assertEqual(len(A.avisos_csv),2)

class TrackingSignatureTests(unittest.TestCase):
    def test_signed_pixel_and_click_contain_no_secret_or_contact_details(self):
        import click_tracking as track,hashlib,hmac
        from urllib.parse import urlsplit,parse_qs
        secret='a'*40
        with patch.dict('os.environ',{'TRACKING_URL':'https://tracking.example/.netlify/functions/track','MONITOR_SECRET':secret}),patch('click_tracking.load_env'):
            pixel=track.pixel_seguimiento('email-123456',1);q=parse_qs(urlsplit(pixel).query)
            self.assertEqual(q['sig'][0],hmac.new(secret.encode(),b'open\nemail-123456\n1',hashlib.sha256).hexdigest())
            self.assertNotIn(secret,pixel);self.assertNotIn('correo=',pixel)
            url='https://example.com/piso?x=1&y=2';click=track.enlace_seguimiento(url,pixel);q=parse_qs(urlsplit(click).query)
            self.assertEqual(q['url'],[url]);self.assertEqual(q['sig'][0],hmac.new(secret.encode(),('email-123456\n1\n'+url).encode(),hashlib.sha256).hexdigest())
    def test_disabled_tracking_direct_links_and_invalid_config_fail_closed(self):
        import click_tracking as track
        with patch('click_tracking.load_env'),patch.dict('os.environ',{'TRACKING_URL':'','MONITOR_SECRET':''}):self.assertEqual(track.pixel_seguimiento('test-123456',1),'')
        with patch('click_tracking.load_env'),patch.dict('os.environ',{'TRACKING_URL':'https://tracker.example','MONITOR_SECRET':'short'}):
            with self.assertRaises(ValueError):track.pixel_seguimiento('test-123456',1)
