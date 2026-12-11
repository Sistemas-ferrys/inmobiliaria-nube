import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import sys
import zipfile
import xml.etree.ElementTree as ET
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from captacion.servicio import Lock, assess, operation, workbook, Odoo

class CaptureTests(unittest.TestCase):
    def test_lock_excludes_and_releases(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'lock'
            with Lock(p):
                with self.assertRaises(RuntimeError):
                    with Lock(p): pass
            with Lock(p): pass
    def test_unknown_not_sale(self):
        self.assertEqual(operation({'url':'https://portal.es/piso/123'}),'Por confirmar')
        self.assertEqual(operation({'tipo_busqueda':'venta alquiler'}),'Por confirmar')
        self.assertEqual(operation({'url':'https://portal.es/alquiler/piso'}),'Alquiler')
    def row(self, i, **changes):
        return dict(id_unico=str(i),portal='p',direccion='',tipo_activo='piso',ubicacion='Cádiz',clasificacion_activo='REO',precio=200000,superficie_m2=100,tipo_busqueda='venta',**changes)
    def test_rent_not_mixed_sale(self):
        rows=[self.row(i) for i in range(6)]
        rows.append({**self.row(9),'tipo_busqueda':'alquiler','precio':500})
        self.assertFalse(assess(rows)[-1]['oportunidad'])
    def test_five_comparables_required(self):
        rows=[self.row(i) for i in range(4)]+[{**self.row(9),'precio':100000}]
        self.assertFalse(assess(rows)[-1]['oportunidad'])
        rows.insert(0,self.row(8))
        self.assertTrue(assess(rows)[-1]['oportunidad'])
    def test_crossportal_not_deleted(self):
        rows=[{**self.row(i),'direccion':'Calle A 1','portal':str(i)} for i in range(2)]
        result=assess(rows)
        self.assertEqual(len(result),2); self.assertTrue(all(r['posible_duplicado'] for r in result))
    def test_occupied_not_scored(self):
        rows=[self.row(i) for i in range(6)]+[{**self.row(9),'precio':100000,'clasificacion_activo':'OKU'}]
        self.assertFalse(assess(rows)[-1]['oportunidad'])
    def test_xlsx_untrusted_text_never_formula(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'file.xlsx'
            workbook(p,[{'titulo':'=HYPERLINK("bad")','precio':100,'url':'https://a/?x=1&y=2'}],[{'status':'Revisar'}])
            with zipfile.ZipFile(p) as z:
                for name in z.namelist(): ET.fromstring(z.read(name))
                sheet=z.read('xl/worksheets/sheet1.xml').decode()
                self.assertNotIn('<f>',sheet); self.assertIn('inlineStr',sheet); self.assertIn('<v>100</v>',sheet)
    def test_upload_reconciles_existing_document(self):
        o=Odoo.__new__(Odoo); o.uid=7;o.url='https://example.test';o.cfg={}
        o.check_documents=lambda:{'attachment_id':{},'owner_id':{}}
        calls=[]
        def call(model,method,args=None,**kw):
            calls.append((model,method,args))
            if method=='search_read': return [{'id':5,'attachment_id':[6,'file']}]
            if method=='write': return True
            raise AssertionError('Unexpected creation')
        o.call=call
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'test.xlsx';p.write_bytes(b'xlsx')
            state={};o.upload(p,state,Path(d)/'state.json')
            self.assertEqual(state['document_id'],5)
            self.assertFalse(any(m=='create' for _,m,_ in calls))
    def test_timeout_attachment_reconciled(self):
        o=Odoo.__new__(Odoo);o.uid=7;o.url='https://example.test';o.cfg={}
        o.check_documents=lambda:{'attachment_id':{}}
        calls=[]
        def call(model,method,args=None,**kw):
            calls.append((model,method))
            if method=='search_read': return []
            if method=='search': return [6]
            if method=='write': return True
            if model=='documents.document' and method=='create': return 9
            raise AssertionError('Duplicate attachment creation')
        o.call=call
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'test.xlsx';p.write_bytes(b'xlsx');state={}
            o.upload(p,state,Path(d)/'state.json')
            self.assertEqual(state['attachment_id'],6);self.assertEqual(state['document_id'],9)

if __name__=='__main__': unittest.main()
