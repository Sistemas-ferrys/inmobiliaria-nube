import unittest,os,tempfile,json,tarfile,base64,secrets
from pathlib import Path
from unittest.mock import patch
import yaml
from updater.engine import digest,archive_source,encrypt_file,UpdateError
import updater.transfer as transfer
ROOT=Path(__file__).resolve().parents[2]
class Loader(yaml.SafeLoader):pass
Loader.add_constructor('!override',lambda loader,node:loader.construct_sequence(node))
class Deployment(unittest.TestCase):
 def test_compose_documents_parse_and_private_services_publish_no_ports(self):
  for name in ('compose.local.yaml','compose.v3.yaml','compose.employee.yaml','compose.v3.server.yaml','compose.employee.v3.server.yaml'):
   value=yaml.load((ROOT/name).read_text(),Loader=Loader);self.assertIsInstance(value['services'],dict)
   for service in ('db','hr-db','private-worker','ollama','admin','employee'):
    if service in value['services']:self.assertFalse(value['services'][service].get('ports'),name+':'+service)
 def test_private_proxy_uses_peer_ip_not_forgeable_forwarded_header(self):
  text=(ROOT/'Caddyfile.v3.server').read_text();self.assertIn('@office remote_ip',text);self.assertNotIn('client_ip',text);self.assertNotIn('X-Forwarded-For',text);self.assertIn('reverse_proxy employee:8080',text);self.assertIn('handle /webhooks/meta',text)
  self.assertEqual(text.count('reverse_proxy admin:8080'),1)
 def test_linux_staging_preserves_credentials_and_does_not_start_docker(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);source=root/'release';source.mkdir();(source/'main.py').write_text('synthetic code');(source/'V3_RELEASE.json').write_text(json.dumps({'version':'3.0.0','files':{'main.py':digest(source/'main.py')}}))
   cfg=root/'configuration';cfg.mkdir();(cfg/'.env.local.private').write_text('ODOO_API_KEY=synthetic-preserved\n');(cfg/'.env.localdocker').write_text('POSTGRES_PASSWORD=synthetic-db\nDOCKER_PLATFORM=linux/amd64\n');(cfg/'connections.local.private.json').write_text('{"companies":[24,26,27,28,29,30,31,50]}')
   payload=root/'payload';payload.mkdir();archive_source(cfg,payload/'configuration-and-code.tar.gz',[p.name for p in cfg.iterdir()]);(payload/'inventory.private.json').write_text('{"groups":[]}');(payload/'rows.private.json').write_text('{}');(payload/'fake.dump').write_bytes(b'synthetic')
   (payload/'SHA256.json').write_text(json.dumps({p.name:digest(p) for p in payload.iterdir()}));archive_source(payload,root/'payload.tar.gz',[p.name for p in payload.iterdir()]);key=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode();(root/'key').write_text(key);encrypt_file(root/'payload.tar.gz',root/'bundle.ppbackup',key)
   with patch.object(transfer,'ROOT',source),patch.object(transfer,'docker') as docker:
    result=transfer.stage(root/'bundle.ppbackup',root/'key',root/'linux');docker.assert_not_called()
   self.assertEqual(result['state'],'staged_not_started');self.assertEqual((root/'linux/.env.local.private').read_bytes(),(cfg/'.env.local.private').read_bytes())
   self.assertIn('POSTGRES_PASSWORD=synthetic-db',(root/'linux/.env.localdocker').read_text());self.assertIn('DOCKER_PLATFORM=linux/arm64',(root/'linux/.env.localdocker').read_text());self.assertIn('HR_PUBLIC_ACCESS_AUTHORIZED=false',(root/'linux/.env.v3.server').read_text())
   with self.assertRaises(UpdateError):transfer.stage(root/'bundle.ppbackup',root/'key',root/'linux')
 def test_restore_requires_confirmation_before_loading_private_inventory(self):
  with self.assertRaises(UpdateError):transfer.restore_empty('/not-a-real-server',False)
 def test_updater_never_erases_volumes(self):
  for name in ('updater/engine.py','updater/docker_backend.py','updater/transfer.py','ACTUALIZAR_INMOBILIARIA_NUBE_V3.ps1'):
   text=(ROOT/name).read_text();self.assertNotIn('down -v',text);self.assertNotIn("'volume','rm'",text);self.assertNotIn('DROP TABLE',text.upper())
 def test_server_config_rejects_open_internet_and_preserves_integration_values(self):
  from updater.server_config import configure
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);(root/'connections.local.private.json').write_text(json.dumps({'companies':[24,26],'senders':[{'id':'preserved'}],'public_url':'https://localhost:8443'}));(root/'.env.localdocker').write_text('POSTGRES_PASSWORD=synthetic-preserved\nAPP_DOMAIN=localhost:8443\n')
   with self.assertRaises(UpdateError):configure(root,'panel.example.test','staff.example.test','hooks.example.test','0.0.0.0/0')
   result=configure(root,'panel.example.test','staff.example.test','hooks.example.test','203.0.113.8/32','172.25.0.0/24')
   self.assertFalse(result['public_deployment']);cfg=json.loads((root/'connections.local.private.json').read_text());self.assertEqual(cfg['companies'],[24,26]);self.assertEqual(cfg['senders'],[{'id':'preserved'}]);self.assertIn('POSTGRES_PASSWORD=synthetic-preserved',(root/'.env.localdocker').read_text())
