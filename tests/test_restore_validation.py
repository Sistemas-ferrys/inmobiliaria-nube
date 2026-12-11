import io,json,os,tarfile,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from cloud.f1_restore_validate import validate

class RestoreValidation(unittest.TestCase):
 def test_private_tar_is_validated_before_restore_can_change_the_database(self):
  with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'DEPLOYMENT_ROLE':'legacy'}):
   root=Path(tmp)
   (root/'backup-manifest.json').write_text('{"scope":"V2_FULL","environment":"local"}')
   (root/'db.dump').write_bytes(b'PGDMP-synthetic-custom-format-header')
   (root/'.env.cloud').write_text('SEND_ENABLED=false\n');(root/'.env.private').write_text('SEND_ENABLED=false\n')
   config={'public_url':'https://localhost','companies':[24],'senders':[]}
   for name in ('connections.cloud.json','connections.private.json'):(root/name).write_text(json.dumps(config))
   for name in ('app-data.tar','private-data.tar'):
    with tarfile.open(root/name,'w') as archive:
     info=tarfile.TarInfo('synthetic-state');info.size=1;archive.addfile(info,io.BytesIO(b'x'))
   self.assertTrue(validate(root))
   with tarfile.open(root/'private-data.tar','w') as archive:
    info=tarfile.TarInfo('../escape');info.size=1;archive.addfile(info,io.BytesIO(b'x'))
   with self.assertRaises(ValueError):validate(root)
   self.assertFalse((root.parent/'escape').exists())
