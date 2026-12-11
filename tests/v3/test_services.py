import io,json,os,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from cloud.core import Store
from cloud.runtime import Runtime
from cloud.v3.capture import ingest,workbook,canonical
from cloud.v3.investments import analyse,xirr,TYPES,COMMON
from cloud.v3.cadastre import perimeter,parse
from cloud.v3.credentials import keypair,submit,consume
from cloud.v3.accounts import save

class Services(unittest.TestCase):
 def setUp(self):
  self.t=tempfile.TemporaryDirectory();self.patch=patch.dict(os.environ,{'DATABASE_URL':'','REQUIRE_POSTGRES':'false','DATA_DIR':self.t.name,'APP_SCHEMA_MANAGED':'false','DEPLOYMENT_ROLE':'legacy','SIMULATION_MODE':'true'});self.patch.start();self.s=Store(Path(self.t.name)/'db');Runtime(self.s)
 def tearDown(self):self.patch.stop();self.t.cleanup()
 def test_eight_expected_companies_are_metadata_not_new_permissions(self):
  with self.s.db() as c:rows=c.execute('SELECT * FROM v3_companies').fetchall()
  self.assertEqual({r['id'] for r in rows},{24,26,27,28,29,30,31,50});self.assertTrue(all(r['state']=='unverified' for r in rows))
 def test_capture_deduplicates_and_keeps_price_history(self):
  one={'url':'https://example.test/a?utm_source=one','price':100000,'municipality':'Jerez'}
  self.assertEqual(ingest(self.s,24,'s',[one,one])['new'],1)
  self.assertEqual(ingest(self.s,24,'s',[{**one,'url':'https://example.test/a','price':95000}])['price_changes'],1)
  with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM v3_capture_candidates').fetchone()[0],1);self.assertEqual(c.execute('SELECT COUNT(*) FROM v3_capture_observations').fetchone()[0],1)
 def test_incomplete_source_never_claims_disappearance(self):
  ingest(self.s,24,'s',[{'url':'https://example.test/a','price':10}]);ingest(self.s,24,'s',[],complete=False)
  with self.s.db() as c:self.assertEqual(c.execute('SELECT state FROM v3_capture_candidates').fetchone()[0],'active')
  self.assertEqual(ingest(self.s,24,'s',[],complete=True)['missing'],1)
 def test_capture_company_isolation_and_xlsx_is_text_not_formula(self):
  ingest(self.s,24,'s',[{'url':'https://example.test/a','price':10,'reference':'=HYPERLINK("http://evil")\x00'}]);ingest(self.s,26,'s',[{'url':'https://example.test/private','price':20}])
  with zipfile.ZipFile(io.BytesIO(workbook(self.s,24))) as z:
   xml=z.read('xl/worksheets/sheet1.xml');self.assertNotIn(b'example.test/private',xml);self.assertNotIn(b'<f>',xml);self.assertNotIn(b'\x00',xml)
 def test_missing_essential_costs_are_pending_not_opportunity(self):
  result=analyse({'type':'NPL','scenarios':{}});self.assertFalse(result['opportunity']);self.assertEqual(result['scenarios']['base']['state'],'pending_validation')
 def test_four_types_and_strict_twenty_percent_threshold(self):
  for kind,extra in TYPES.items():
   costs={k:0 for k in COMMON+extra};base={'acquisition':100,'market_value':150,'net_exit':120,'months':12,'costs':costs,'verified':True,'evidence':['valuation-report-1']}
   result=analyse({'type':kind,'scenarios':{k:base for k in ('conservative','base','optimistic')}});self.assertFalse(result['opportunity']);self.assertEqual(result['scenarios']['base']['annualized_return_pct'],20)
   base['net_exit']=121;self.assertTrue(analyse({'type':kind,'scenarios':{k:base for k in ('conservative','base','optimistic')}})['opportunity'])
 def test_cashflow_irr_and_multiple_roots_not_guessed(self):
  self.assertAlmostEqual(xirr([{'date':'2025-01-01','amount':-100},{'date':'2026-01-01','amount':120}]),20,places=5)
  self.assertIsNone(xirr([{'date':'2025-01-01','amount':-100},{'date':'2026-01-01','amount':230},{'date':'2027-01-01','amount':-132}]))
 def test_geo_calculations_require_closed_valid_ring(self):
  self.assertAlmostEqual(perimeter([[0,0],[0.001,0],[0.001,0.001],[0,0.001],[0,0]]),444.78,delta=0.5)
  with self.assertRaises(ValueError):perimeter([[0,0],[1,1],[2,2]])
 def test_cadastral_identity_crs_and_xml_entity_rejected(self):
  raw=b'<root xmlns:gml="http://www.opengis.net/gml"><CadastralParcel><nationalCadastralReference>1234567AB1234C</nationalCadastralReference><gml:Polygon srsName="urn:ogc:def:crs:EPSG::4326"><gml:exterior><gml:posList>36 -6 36 -5.999 36.001 -5.999 36 -6</gml:posList></gml:exterior></gml:Polygon></CadastralParcel></root>'
  result=parse(raw,'1234567AB1234C','https://official.example');self.assertFalse(result['legal_boundary']);self.assertGreater(result['perimeter_m'],0)
  with self.assertRaises(ValueError):parse(raw,'7654321AB1234C','https://official.example')
  with self.assertRaises(ValueError):parse(b'<!DOCTYPE foo>'+raw,'1234567AB1234C','https://official.example')
 def test_secret_envelope_is_encrypted_and_existing_env_unchanged(self):
  from cryptography.fernet import Fernet
  with patch.dict(os.environ,{'INTEGRATION_MASTER_KEY':Fernet.generate_key().decode(),'SMTP_PASSWORD_V3':'original'}):
   keypair(self.s);identifier=submit(self.s,24,'SMTP_PASSWORD_V3','new-synthetic-secret','admin')
   with self.s.db() as c:row=c.execute('SELECT * FROM v3_secrets_requests WHERE id=?',(identifier,)).fetchone();self.assertNotIn('new-synthetic-secret',row['ciphertext'])
   consume(self.s);self.assertEqual(os.environ['SMTP_PASSWORD_V3'],'original')
   with self.s.db() as c:self.assertEqual(c.execute('SELECT state FROM v3_secrets_requests').fetchone()[0],'review')
 def test_new_telegram_account_is_inactive_and_identity_immutable(self):
  save(self.s,24,{'id':'bot','channel':'telegram','label':'Bot','external_id':'123','token_env':'TELEGRAM_BOT_TOKEN_2'},'admin')
  with self.s.db() as c:r=c.execute('SELECT * FROM v3_accounts').fetchone();self.assertEqual(r['enabled'],0)
  with self.assertRaises(ValueError):save(self.s,26,{'id':'bot','channel':'telegram','external_id':'123','token_env':'TELEGRAM_BOT_TOKEN_2'},'admin')
