import os
from unittest.mock import patch
from employee.storage import Storage
from employee.service import Workforce
from employee.management import Management


def test_local_admin_and_provisional_accounts_are_preserved_but_not_real_staff(tmp_path):
 s=Storage(path=tmp_path/'hr.sqlite',url='');s.migrate();w=Workforce(s,'synthetic-audit-key-long-enough-1234567')
 admin=w.provision(24,'admin','synthetic-password-long-123','Admin','hr')
 provisional=w.provision(24,'provisional','synthetic-password-long-123','Provisional')
 real=w.provision(24,'odoo-imported','synthetic-password-long-123','Real employee')
 with s.db(write=True) as c:
  c.execute('UPDATE hr_users SET odoo_id=101 WHERE id=?',(real,))
  actor=dict(c.execute('SELECT * FROM hr_users WHERE id=?',(admin,)).fetchone())
 with patch.dict(os.environ,{'HR_GLOBAL_ADMIN_ID':admin,'HR_ADMIN_COMPANY_IDS':'24,26,27,28,29,30,31,50'}):
  subjects=Management(w).subjects(actor)
 assert [u['id'] for u in subjects]==[real]
 with s.db() as c:
  assert c.execute('SELECT count(*) AS n FROM hr_users').fetchone()['n']==3
  assert c.execute('SELECT password_hash FROM hr_users WHERE id=?',(provisional,)).fetchone()['password_hash']


def test_supplied_personal_selftest_runs_isolated(monkeypatch):
 # This existing test exercises Odoo employee import stub, activation, permissions,
 # direct corrections, optimistic conflicts, audit and valid PDF/XLSX exports.
 monkeypatch.setenv('HR_GLOBAL_ADMIN_ID','')
 from employee.patch_selftest import main
 with patch.dict(os.environ,{},clear=False):main()
