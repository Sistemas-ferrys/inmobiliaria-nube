"""Execute backup orchestration with a fake Docker command, real AES encryption.

This proves writer stop/resume and archive scope, NOT Docker volume restoration.
"""
import base64,json,os,shutil,subprocess,sys,tarfile,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from cloud.backup_crypto import decrypt,unpack

@unittest.skipUnless(shutil.which('bash'),'bash unavailable: backup orchestration contract not executed')
class BackupOrchestration(unittest.TestCase):
 def test_local_backup_preserves_secrets_includes_private_state_and_resumes_only_running_services(self):
  source=Path(__file__).resolve().parents[1]
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);project=root/'project';(project/'scripts').mkdir(parents=True);binpath=root/'bin';binpath.mkdir()
   shutil.copy2(source/'scripts/backup.sh',project/'scripts/backup.sh')
   key=base64.urlsafe_b64encode(b'x'*32).decode()
   values={'.env.localdocker':'BACKUP_KEY='+key+'\nPOSTGRES_PASSWORD=synthetic\n',
    '.env.local.private':'INTEGRATION_MASTER_KEY=synthetic-private-key\n',
    'connections.local.cloud.json':'{"companies":[24]}',
    'connections.local.private.json':'{"companies":[24]}'}
   for name,text in values.items():(project/name).write_text(text)
   log=root/'docker-commands.jsonl'
   fake=binpath/'docker'
   fake.write_text('#!'+sys.executable+'\n'+'''import io,json,os,sys,tarfile
from pathlib import Path
from cloud.backup_crypto import encrypt
a=sys.argv[1:]
with open(os.environ['FAKE_DOCKER_LOG'],'a') as f:f.write(json.dumps(a)+'\\n')
if 'ps' in a:
 print('ingress\\nprivate-worker');sys.exit(0)
if 'exec' in a:
 sys.stdout.buffer.write(b'SYNTHETIC_PG_DUMP');sys.exit(0)
if 'tar' in a:
 with tarfile.open(fileobj=sys.stdout.buffer,mode='w|') as t:
  content=b'public-state' if 'ingress' in a else b'private-idempotency-journal'
  info=tarfile.TarInfo('synthetic-state');info.size=len(content);t.addfile(info,io.BytesIO(content))
 sys.exit(0)
if 'encrypt' in a:
 mount=next(v.split(':')[0] for v in a if v.endswith(':/backup-work'))
 i=a.index('encrypt');encrypt(a[i+1].replace('/backup-work',mount),a[i+2].replace('/backup-work',mount))
sys.exit(0)
''');fake.chmod(0o700)
   env={**os.environ,'PATH':str(binpath)+os.pathsep+os.environ['PATH'],'PYTHONPATH':str(source),'FAKE_DOCKER_LOG':str(log),'BACKUP_DIRECTORY':str(root/'backups')}
   run=subprocess.run(['bash',str(project/'scripts/backup.sh'),'--environment','local'],env=env,capture_output=True,text=True,timeout=30)
   self.assertEqual(run.returncode,0,run.stderr)
   commands=[json.loads(s) for s in log.read_text().splitlines()]
   stops=[a for a in commands if 'stop' in a];starts=[a for a in commands if 'start' in a]
   self.assertEqual(len(stops),1);self.assertEqual(stops[0][-3:],['stop','ingress','private-worker'])
   self.assertEqual(starts[0][-3:],['start','ingress','private-worker'])
   self.assertTrue(all('compose.local.yaml' in a for a in commands))
   for name,text in values.items():self.assertEqual((project/name).read_text(),text)
   copies=list((root/'backups').glob('*.ppbackup'));self.assertEqual(len(copies),1)
   self.assertNotIn(key.encode(),copies[0].read_bytes())
   with patch.dict(os.environ,{'BACKUP_KEY':key}):decrypt(copies[0],root/'plain.tar')
   unpack(root/'plain.tar',root/'restored')
   archive=root/'restored';manifest=json.loads((archive/'backup-manifest.json').read_text())
   self.assertEqual(manifest['scope'],'V2_FULL');self.assertEqual(manifest['environment'],'local')
   for name in ('db.dump','app-data.tar','private-data.tar','.env.cloud','.env.private','connections.cloud.json','connections.private.json'):
    self.assertTrue((archive/name).is_file(),name)
   with tarfile.open(archive/'private-data.tar') as t:self.assertEqual(t.extractfile('synthetic-state').read(),b'private-idempotency-journal')
