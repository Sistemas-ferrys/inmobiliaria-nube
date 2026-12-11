import tempfile,os,json,unittest
from pathlib import Path
from unittest.mock import patch
from cloud.core import Store
from cloud.runtime import Runtime
from cloud.v3.accounts import save,append_config,verify
from cloud.v3.cadastre import analyse_input,contains
class Safety(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.p=patch.dict(os.environ,{'DATABASE_URL':'','REQUIRE_POSTGRES':'false','APP_SCHEMA_MANAGED':'false','DATA_DIR':self.tmp.name,'DEPLOYMENT_ROLE':'legacy','SIMULATION_MODE':'true'});self.p.start();self.s=Store(Path(self.tmp.name)/'cloud.sqlite');self.r=Runtime(self.s)
 def tearDown(self):self.p.stop();self.tmp.cleanup()
 def test_new_asana_calls_blocked_by_simulation(self):
  from cloud.v3.cases import tick
  from cloud.v3.capture_delivery import asana_report
  with self.s.db() as c:
   c.execute("INSERT INTO v3_modules VALUES(24,'asana_cases',1,'admin','now')");c.execute("INSERT INTO v3_modules VALUES(24,'capture_asana',1,'admin','now')")
   c.execute("INSERT INTO v3_cases VALUES('x',24,'thread','test','{}','pending',NULL,'','now')")
  with patch('cloud.asana_followup.json_request') as transport:
   with self.assertRaises(PermissionError):tick(self.r)
   with self.assertRaises(PermissionError):asana_report(self.s,24,'2026-11-30')
   transport.assert_not_called()
 def test_new_odoo_write_gate_blocks_even_with_valid_module(self):
  from cloud.v3.safety import odoo_write_allowed
  with patch.dict(os.environ,{'SIMULATION_MODE':'false','EXTERNAL_WRITES_ENABLED':'false'}):
   with self.assertRaises(PermissionError):odoo_write_allowed()
 def test_email_configuration_keeps_signature_and_maps_one_reply_inbox(self):
  data={'id':'email2','channel':'email','external_id':'test@example.test','address':'test@example.test','label':'Mail','smtp_host':'smtp.example.test','smtp_user':'test@example.test','smtp_port':465,'smtp_security':'ssl','password_env':'SMTP_PASSWORD_TEST','signature_html':'<b>Firmado</b>','imap_host':'imap.example.test','imap_port':993,'imap_user':'test@example.test','imap_password_env':'IMAP_PASSWORD_TEST','imap_folder':'INBOX','authserv_id':'mx.example.test'}
  save(self.s,24,data,'admin')
  with self.s.db() as c:c.execute("UPDATE v3_accounts SET enabled=1,state='verified' WHERE id='email2'")
  cfg=append_config({'companies':[24],'senders':[],'inboxes':[]})
  self.assertEqual(cfg['senders'][0]['signature_html'],'<b>Firmado</b>');self.assertEqual(cfg['inboxes'][0]['sender_id'],'email2');self.assertEqual(cfg['inboxes'][0]['folder'],'INBOX')
 def test_meta_stays_pending_without_network_request(self):
  save(self.s,24,{'id':'meta','channel':'whatsapp','label':'Meta','external_id':'123','token_env':'META_TOKEN_TEST'},'admin')
  with self.s.db() as c:row=dict(c.execute("SELECT * FROM v3_accounts WHERE id='meta'").fetchone())
  with patch('cloud.connections.http') as network:
   with self.assertRaises(ValueError):verify(self.s,row)
   network.assert_not_called()
 def test_addresses_without_verified_geometry_are_not_invented(self):
  value=analyse_input({'query':'Calle de ejemplo, Jerez'});self.assertIsNone(value['perimeter_m']);self.assertEqual(value['state'],'pending_validation');self.assertFalse(value['legal_boundary'])
  ring=[[0,0],[1,0],[1,1],[0,1],[0,0]];self.assertTrue(contains(ring,.5,.5));self.assertFalse(contains(ring,2,2))
