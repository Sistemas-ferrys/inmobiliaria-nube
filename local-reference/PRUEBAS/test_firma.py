import sys,tempfile,unittest
from pathlib import Path
from email.message import EmailMessage
from email import policy
from email.parser import BytesParser
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'campanas/ARCHIVOS_INTERNOS_NO_MODIFICAR'))
from firma import import_footer,from_text,append_footer,clean_html,preview

class FooterTests(unittest.TestCase):
    def test_eml_import_inlines_logo_and_preserves_plain_and_links(self):
        msg=EmailMessage();msg.set_content('Elena\nAviso legal')
        msg.add_alternative('<div>Elena<br><a href="https://example.com">Web</a><img src="cid:logo"><p>Aviso legal</p></div>',subtype='html')
        msg.get_payload()[1].add_related(b'fakepng',maintype='image',subtype='png',cid='<logo>')
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'pie.eml';p.write_bytes(msg.as_bytes());footer=import_footer(p)
        result=BytesParser(policy=policy.default).parsebytes(append_footer('Hola','<html><body>Hola</body></html>',footer).as_bytes())
        self.assertIn('Aviso legal',result.get_body(('plain',)).get_content())
        self.assertEqual(len([p for p in result.walk() if p.get_content_maintype()=='image']),1)
        self.assertIn('cid:logo',result.get_body(('html',)).get_content())
        self.assertIn('data:image/png;base64,',preview(footer))
    def test_missing_logo_rejected_instead_of_silent_broken_signature(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'pie.html';p.write_text('<img src="cid:missing">')
            with self.assertRaisesRegex(ValueError,'Faltan imágenes'):import_footer(p)
            p.write_text('<img src="file:///C:/logo.png">')
            with self.assertRaisesRegex(ValueError,'imágenes locales'):import_footer(p)
    def test_active_content_removed_but_layout_kept(self):
        result,text=clean_html('<script>bad()</script><table><tr><td style="color:red" onclick="evil()">Nombre</td></tr></table><a href="javascript:bad()">Link</a>')
        self.assertNotIn('script',result);self.assertNotIn('evil',result);self.assertNotIn('bad()',result)
        self.assertIn('table',result);self.assertIn('color:red',result);self.assertIn('Nombre',text)
    def test_sender_specific_footer_and_document_survive_message_creation(self):
        from Envio import AplicacionEnvioCorreo
        app=AplicacionEnvioCorreo.__new__(AplicacionEnvioCorreo)
        with tempfile.TemporaryDirectory() as tmp:
            doc=Path(tmp)/'archivo.pdf';doc.write_bytes(b'%PDF-1.7')
            for sender in ['Elena','Armando']:
                data={'company_id':24,'asunto':'Oferta','cuerpo':'Hola','landing':'','perfil':{'correo':'a@example.com','pie_firma':from_text(sender)},'cc':'','adjunto':[doc]}
                with patch('Envio.pixel_seguimiento',return_value=''):
                    raw=app.crear_mensaje(data,'b@example.com','Empresa','token','<test@example.com>')
                msg=BytesParser(policy=policy.default).parsebytes(raw.as_bytes())
                self.assertEqual(msg.get_body(('plain',)).get_content().count(sender),1)
                self.assertEqual(msg.get_body(('html',)).get_content().count(sender),1)
                self.assertEqual([a.get_filename() for a in msg.iter_attachments()],['archivo.pdf'])
    def test_plain_text_escaped_and_legacy_footer_supported(self):
        body=append_footer('Hola','<body>Hola</body>',from_text('A & B\n<legal>'))
        html=body.get_payload()[1].get_payload()[0].get_payload(decode=True).decode()
        self.assertIn('&lt;legal&gt;',html)
        self.assertEqual(len(append_footer('Hola','Hola',None).get_payload()),2)

if __name__=='__main__':unittest.main()
