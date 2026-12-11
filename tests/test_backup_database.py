import unittest,tempfile,os,base64
from pathlib import Path
from unittest.mock import patch
from cloud.database import Connection,Row
from cloud.backup_crypto import encrypt,decrypt,unpack,merge_env

class FakeCursor:
 def __init__(self,rows=()):self.rows=rows
 def fetchall(self):return self.rows
class Raw:
 def __init__(self):self.calls=[]
 def execute(self,sql,params=()):
  self.calls.append((sql,params))
  if 'information_schema.columns' in sql:return FakeCursor([{'column_name':'key'},{'column_name':'value'}])
  if 'pg_index' in sql:return FakeCursor([{'attname':'key'}])
  return FakeCursor()
class DatabaseDialectTests(unittest.TestCase):
 def test_dictionary_and_positional_row(self):
  r=Row([('id',12),('name','test')]);self.assertEqual(r[0],12);self.assertEqual(r['name'],'test')
 def test_insert_ignore_is_postgresql_upsert(self):
  raw=Raw();Connection(raw).execute('INSERT OR IGNORE INTO t VALUES(?,?)',('id','v'));self.assertEqual(raw.calls[-1][0],'INSERT INTO t VALUES(%s,%s) ON CONFLICT DO NOTHING')
 def test_replace_preserves_key_and_updates_values(self):
  raw=Raw();Connection(raw).execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('k','v'));self.assertIn('ON CONFLICT (key) DO UPDATE SET value=excluded.value',raw.calls[-1][0])
 def test_audit_sequence_and_float_precision(self):
  raw=Raw();Connection(raw).execute('CREATE TABLE audit(id INTEGER PRIMARY KEY,next_at REAL)');self.assertIn('BIGSERIAL PRIMARY KEY',raw.calls[-1][0]);self.assertIn('DOUBLE PRECISION',raw.calls[-1][0])
 def test_transaction_lock_is_server_side(self):
  raw=Raw();Connection(raw).execute('BEGIN IMMEDIATE');self.assertIn('pg_advisory_xact_lock',raw.calls[-1][0])
class BackupTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.env=patch.dict(os.environ,{'BACKUP_KEY':base64.urlsafe_b64encode(b'x'*32).decode()});self.env.start()
 def tearDown(self):self.env.stop();self.tmp.cleanup()
 def test_authenticated_roundtrip(self):
  (self.root/'plain').write_bytes(b'private-data'*200000);encrypt(self.root/'plain',self.root/'encrypted');decrypt(self.root/'encrypted',self.root/'restored');self.assertEqual((self.root/'plain').read_bytes(),(self.root/'restored').read_bytes())
 def test_tampered_backup_is_rejected(self):
  (self.root/'plain').write_bytes(b'private');encrypt(self.root/'plain',self.root/'encrypted');data=bytearray((self.root/'encrypted').read_bytes());data[-1]^=1;(self.root/'encrypted').write_bytes(data)
  with self.assertRaises(Exception):decrypt(self.root/'encrypted',self.root/'restored')
  self.assertFalse((self.root/'restored').exists());self.assertFalse((self.root/'restored.tmp').exists())
 def test_restore_keeps_current_infrastructure_and_disables_sends(self):
  (self.root/'old').write_text('APP_DOMAIN=old.example\nINTEGRATION_MASTER_KEY=old-vault-key\nSEND_ENABLED=true\n')
  (self.root/'current').write_text('APP_DOMAIN=new.example\nPOSTGRES_PASSWORD=new-db-pass\n')
  merge_env(self.root/'old',self.root/'current');result=(self.root/'current').read_text();self.assertIn('APP_DOMAIN=new.example',result);self.assertIn('INTEGRATION_MASTER_KEY=old-vault-key',result);self.assertIn('SEND_ENABLED=false',result);self.assertIn('SIMULATION_MODE=true',result);self.assertIn('EXTERNAL_ACTIONS_AUTHORIZED=false',result)
 def test_tar_traversal_is_rejected(self):
  import tarfile,io
  with tarfile.open(self.root/'unsafe.tar','w') as t:
   info=tarfile.TarInfo('../outside');info.size=1;t.addfile(info,io.BytesIO(b'x'))
  with self.assertRaises(Exception):unpack(self.root/'unsafe.tar',self.root/'safe')
  self.assertFalse((self.root/'outside').exists())
