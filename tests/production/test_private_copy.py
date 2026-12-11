import json,os
from unittest.mock import patch
import pytest
from cloud.core import Store
from cloud.runtime import Runtime
from cloud.v3.jobs import perform

def test_copy_uses_approved_asset_in_same_company_and_no_external_send(tmp_path):
 s=Store(tmp_path/'copy.sqlite');Runtime(s)
 with s.db() as c:
  # The existing document asset contract is deliberately retained.
  cols=[r[1] for r in c.execute('PRAGMA table_info(assets)')]
  data={k:'' for k in cols};data.update(id='a',company=24,reference='REF',state='approved',data=json.dumps({'public_reviewed_facts':{'tipo':'Piso'}}))
  c.execute('INSERT INTO assets('+','.join(cols)+') VALUES('+','.join('?' for _ in cols)+')',tuple(data[k] for k in cols))
 row={'company':24,'payload':json.dumps({'action':'generate_copy','data':{'asset':'a'}})}
 with patch('cloud.v3.jobs.config',return_value={'companies':[24,26]}),patch('cloud.commercial_copy.AI.complete',return_value=({'subject':'Synthetic','email':'Text','whatsapp':'Text','linkedin':'Text','publication':'Text'},{'synthetic':True})) as ai:
  assert perform(s,row)['copy']['subject']=='Synthetic';assert ai.call_count==1
  with pytest.raises(PermissionError):perform(s,{**row,'company':26})
 with s.db() as c:c.execute("UPDATE assets SET state='draft'")
 with patch('cloud.v3.jobs.config',return_value={'companies':[24]}),pytest.raises(ValueError):perform(s,row)
