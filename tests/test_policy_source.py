import json
from unittest.mock import patch
import pytest
from cloud.policy_source import load_policy

def test_private_policy_no_example_fallback(tmp_path):
 p=tmp_path/'policy.json';p.write_text(json.dumps({'company':'synthetic','rules':[]}))
 with patch.dict('os.environ',{'MIGRATION_POLICY_FILE':str(p)}):assert load_policy()['company']=='synthetic'
 p.rename(tmp_path/'policy.json.example')
 with patch.dict('os.environ',{'MIGRATION_POLICY_FILE':str(p)}):
  with pytest.raises(ValueError):load_policy()
 with patch.dict('os.environ',{'MIGRATION_POLICY_FILE':str(tmp_path/'policy.json.example')}):
  with pytest.raises(ValueError):load_policy()
def test_bad_policy_is_not_replaced(tmp_path):
 p=tmp_path/'bad.json';p.write_text('[]')
 with patch.dict('os.environ',{'MIGRATION_POLICY_FILE':str(p)}):
  with pytest.raises(ValueError):load_policy()
