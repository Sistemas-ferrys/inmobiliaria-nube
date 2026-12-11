"""Parse real Compose configurations without a daemon. No provider calls.

Set DOCKER_COMPOSE_BIN to an independently verified Compose CLI, or run with a
local Docker CLI. Missing CLI is an explicit skip, never a passed engine test.
"""
import json,os,shutil,subprocess,tempfile,unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

class ComposeConfigTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  binary=os.environ.get('DOCKER_COMPOSE_BIN')
  if binary:cls.command=[binary]
  elif shutil.which('docker'):cls.command=['docker','compose']
  else:raise unittest.SkipTest('Compose CLI no disponible; arranque Docker y Windows reales pendientes')
 def render(self,names,platform='linux/amd64'):
  with tempfile.TemporaryDirectory() as td:
   directory=Path(td)
   keys=['POSTGRES_PASSWORD','PG_INGRESS_PASSWORD','PG_RECEIVER_PASSWORD','PG_ADMIN_PASSWORD','PG_PRIVATE_PASSWORD','INTEGRATION_MASTER_KEY','PANEL_PASSWORD','SESSION_SECRET']
   env={k:'a'*48 for k in keys}
   env.update(APP_DOMAIN='localhost:8443',DOCKER_PLATFORM=platform,INGRESS_PROCESS_FROM='2026-11-13T00:00:00+00:00',COMPOSE_PROJECT_NAME='audit-config-test',SIMULATION_MODE='true',EXTERNAL_WRITES_ENABLED='false',CHATBOT_SEND_ENABLED='false')
   content='\n'.join(k+'='+v for k,v in env.items())+'\n'
   (directory/'test.env').write_text(content)
   for name in ('.env.private','.env.local.private','.env.localdocker'):(directory/name).write_text(content)
   for name in ('compose.local.yaml','compose.cloud.yaml','compose.final.yaml','compose.oracle.yaml','compose.yaml'):shutil.copy2(ROOT/name,directory/name)
   args=self.command+['--project-directory',td,'--env-file',str(directory/'test.env'),'--profile','admin']
   for name in names:args+=['-f',str(directory/name)]
   result=subprocess.run(args+['config','--format','json'],capture_output=True,text=True,timeout=45)
   self.assertEqual(result.returncode,0,result.stderr)
   return json.loads(result.stdout)
 def test_local_uses_host_ollama_and_exposes_only_loopback_tls(self):
  data=self.render(['compose.local.yaml']);services=data['services']
  self.assertNotIn('ollama',services)
  worker=services['private-worker'];self.assertEqual(worker['environment']['OLLAMA_URL'],'http://host.docker.internal:11434')
  self.assertEqual(worker['environment']['OLLAMA_MODEL'],'qwen2.5:3b')
  for name,service in services.items():
   self.assertEqual(service['platform'],'linux/amd64')
   for port in service.get('ports',[]):self.assertEqual(port.get('host_ip'),'127.0.0.1')
   if name not in ('db','migrator','caddy'):
    self.assertEqual(service['environment']['SIMULATION_MODE'],'true')
    self.assertEqual(service['environment']['SEND_ENABLED'],'false')
    self.assertEqual(service['environment']['EXTERNAL_WRITES_ENABLED'],'false')
  self.assertFalse(services['db'].get('ports'))
  self.assertTrue(data['networks']['database']['internal'])
 def test_oracle_configuration_is_arm_and_has_no_windows_dependency(self):
  data=self.render(['compose.cloud.yaml','compose.final.yaml','compose.oracle.yaml'],'linux/arm64')
  services=data['services']
  self.assertIn('ollama',services)
  self.assertEqual(services['private-worker']['environment']['OLLAMA_URL'],'http://ollama:11434')
  self.assertNotIn('host.docker.internal',json.dumps(data))
  for service in services.values():self.assertEqual(service['platform'],'linux/arm64')
  for name in ('db','ollama','private-worker','admin','ingress','receiver'):self.assertFalse(services[name].get('ports'))
 def test_default_compose_resolves_to_safe_local(self):
  data=self.render(['compose.yaml'])
  self.assertEqual(data['services']['private-worker']['environment']['SIMULATION_MODE'],'true')
  self.assertNotIn('ollama',data['services'])

if __name__=='__main__':unittest.main()
