import os
from unittest.mock import patch
import pytest
from cryptography.fernet import Fernet
from employee.backup import pack,unpack

def test_backup_authenticated_and_keeps_originals(tmp_path):
    root=tmp_path/'input';root.mkdir();(root/'jornada.dump').write_bytes(b'PGDMPsynthetic-dump');(root/'.env.employee').write_text('HR_SIMULATION=true\n')
    out=tmp_path/'personal.ppbackup'
    with patch.dict(os.environ,{'BACKUP_KEY':Fernet.generate_key().decode()}):
        pack(root,out);unpack(out,tmp_path/'out')
        assert (tmp_path/'out/jornada.dump').read_bytes()==b'PGDMPsynthetic-dump'
        damaged=bytearray(out.read_bytes());damaged[40]^=1;out.write_bytes(damaged)
        with pytest.raises(Exception):unpack(out,tmp_path/'broken')
        assert not (tmp_path/'broken/jornada.dump').exists()

def test_optional_integration_configuration_is_encrypted_and_restored(tmp_path):
    root=tmp_path/'input';root.mkdir();(root/'jornada.dump').write_bytes(b'PGDMPsynthetic-dump');(root/'.env.employee').write_text('HR_SIMULATION=true\n')
    (root/'.env.employee.integration').write_text('HR_READ_AUTHORIZED=false\nHR_ODOO_API_KEY=synthetic-only\n')
    out=tmp_path/'personal.ppbackup'
    with patch.dict(os.environ,{'BACKUP_KEY':Fernet.generate_key().decode()}):
        pack(root,out);unpack(out,tmp_path/'out')
    assert (tmp_path/'out/.env.employee.integration').read_bytes()==(root/'.env.employee.integration').read_bytes()
    assert b'synthetic-only' not in out.read_bytes()
