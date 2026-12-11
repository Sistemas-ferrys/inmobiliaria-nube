import json,secrets,tempfile
from pathlib import Path
from unittest.mock import patch
import pytest
from updater.engine import archive_source,digest,encrypt_file,UpdateError
from updater.phase6_recovery import recover,payload,load_images,same_data


def make_backup(root,target):
 backup=root/'backups'/'old';backup.mkdir(parents=True)
 work=root/'payload';work.mkdir();old=root/'old-code';old.mkdir()
 (old/'main.py').write_text('previous code')
 (old/'.env.local.private').write_text('TOKEN=synthetic-prior-credential\n')
 (old/'compose.local.yaml').write_text('same composition')
 inventory={'project':'p','groups':[{'project':'p','files':[str(target/'compose.local.yaml')],'services':{'admin':{'image':'sha256:old'}},'affected':['admin']}],'running':[('p','admin')]}
 rows={'p/db':{'records':{'columns':['id'],'rows':['original-user']}}}
 archive_source(old,work/'previous-files.tar.gz',['main.py','.env.local.private','compose.local.yaml'])
 (work/'inventory.private.json').write_text(json.dumps(inventory));(work/'rows.private.json').write_text(json.dumps(rows))
 (work/'SHA256.json').write_text(json.dumps({f.name:digest(f) for f in work.iterdir()}))
 archive_source(work,root/'source.tar.gz',[f.name for f in work.iterdir()])
 import base64
 key=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode();(backup/'recovery.key').write_text(key);encrypt_file(root/'source.tar.gz',backup/'respaldo.ppbackup',key)
 return backup,rows

class Backend:
 def __init__(self,*args):self.groups=[];self.paused=False;self.resumed=False
 def inspect(self,target):return {'project':'p','groups':self.groups,'running':[('p','admin')]}
 def preflight(self,i):pass
 def check_space(self,*args):pass
 def pause(self,i):self.paused=True
 def snapshot(self,i,columns=None):return {'p/db':{'records':{'columns':['id'],'rows':['original-user','new-record']}}}
 def backup(self,i,p):
  (p/'db.dump').write_bytes(b'synthetic-current');return {'restored_and_verified':True}
 def rollback(self,*args):self.resumed=True
 def resume(self,*args):self.resumed=True


def test_old_code_restored_while_new_records_and_current_configuration_survive(tmp_path):
 target=tmp_path/'installation';target.mkdir();(target/'main.py').write_text('new code');(target/'.env.local.private').write_text('TOKEN=synthetic-new-credential\n');(target/'compose.local.yaml').write_text('same composition')
 backup,before=make_backup(tmp_path,target)
 with patch('updater.phase6_recovery.FinalBackend',Backend),patch('updater.phase6_recovery.run',return_value=b'[]') as docker:
  result=recover(backup,target)
 assert result['success'] and result['new_data_since_backup'] and result['current_data_preserved']
 assert result['production_database_replaced'] is False
 assert (target/'main.py').read_text()=='previous code'
 assert 'synthetic-new-credential' in (target/'.env.local.private').read_text()
 assert Path(result['before_recovery_backup'],'respaldo.ppbackup').is_file()
 assert all('pg_restore' not in str(c.args) for c in docker.call_args_list)
 assert 'synthetic-new-credential' not in (backup/'RECUPERACION_FASE6.json').read_text()


def test_changed_credentials_require_reconciliation_before_pausing(tmp_path):
 target=tmp_path/'installation';target.mkdir();(target/'main.py').write_text('new code');(target/'.env.local.private').write_text('TOKEN=different\n');(target/'compose.local.yaml').write_text('same composition')
 backup,_=make_backup(tmp_path,target)
 with patch('updater.phase6_recovery.FinalBackend',Backend),patch('updater.phase6_recovery.run',return_value=b'[]'),pytest.raises(UpdateError,match='conciliación'):
  recover(backup,target,configuration=True)
 assert (target/'main.py').read_text()=='new code'
 assert not any(backup.parent.glob('antes-restaurar-*'))


def test_tampered_backup_never_touches_current_installation(tmp_path):
 target=tmp_path/'installation';target.mkdir();backup,_=make_backup(tmp_path,target)
 p=backup/'respaldo.ppbackup';raw=bytearray(p.read_bytes());raw[-2]^=1;p.write_bytes(raw)
 with patch('updater.phase6_recovery.FinalBackend') as backend,pytest.raises(Exception):
  with payload(backup):pass
 backend.assert_not_called()


def test_incomplete_image_backup_fails_without_inventing_versions(tmp_path):
 i={'groups':[{'services':{'admin':{'image':'sha256:exact'}}}]}
 with patch('updater.phase6_recovery.run',side_effect=UpdateError('missing')),pytest.raises(UpdateError,match='imágenes originales'):load_images(tmp_path,i)
 assert same_data({'db':{'users':{'rows':['a']}}},{'db':{'users':{'rows':['a']}}})
 assert not same_data({'db':{'users':{'rows':['a']}}},{'db':{'users':{'rows':['a','b']}}})
