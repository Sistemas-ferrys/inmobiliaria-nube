import os,tarfile
from pathlib import Path
from unittest.mock import patch
import pytest
from cryptography.fernet import Fernet
from cloud.backup_crypto import encrypt
from ops.seed import restore

def test_seed_requires_authorization_empty_target_and_is_idempotent(tmp_path):
 source=tmp_path/'source';source.mkdir();(source/'kept.txt').write_text('Synthetic preserved volume file')
 tar=tmp_path/'source.tar'
 with tarfile.open(tar,'w') as t:t.add(source/'kept.txt',arcname='kept.txt')
 dest=tmp_path/'volume';dest.mkdir();key=Fernet.generate_key().decode()
 with patch.dict(os.environ,{'BACKUP_KEY':key}):encrypt(tar,dest/'seed.ppbackup')
 with patch.dict(os.environ,{'SEED_RESTORE_KEY':key,'SEED_RESTORE_AUTHORIZED':'false'}):
  with pytest.raises(PermissionError):restore(dest)
 with patch.dict(os.environ,{'SEED_RESTORE_KEY':key,'SEED_RESTORE_AUTHORIZED':'true'}):
  (dest/'new.txt').write_text('Do not overwrite')
  with pytest.raises(ValueError):restore(dest)
  (dest/'new.txt').unlink();assert restore(dest);assert not restore(dest)
  assert (dest/'kept.txt').read_text()=='Synthetic preserved volume file'
