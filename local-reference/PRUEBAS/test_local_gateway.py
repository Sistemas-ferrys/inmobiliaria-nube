import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from mvp import Gateway, settings

class LocalGatewayTests(unittest.TestCase):
    def test_gateway_runs_locally_without_url_secret_or_network(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=False):
            for name in ('BOT_URL','MONITOR_SECRET','BOT_ADMIN_SECRET','ODOO_URL','ODOO_DB'):
                os.environ.pop(name,None)
            # policy is intentionally a local-only action and must make no RPC.
            result=Gateway({'data_dir':tmp}).call('policy',company_id=24)
            self.assertTrue(result['ok']);self.assertIsNone(result['perfil'])
            self.assertTrue((Path(tmp)/'coordination.sqlite').exists())
    def test_missing_node_produces_actionable_error(self):
        with patch('mvp.find_node',return_value=None):
            with self.assertRaisesRegex(ValueError,'Node.js'):
                Gateway({'data_dir':'data'}).call('diagnostic',company_id=24)
    def test_timeout_never_claims_confirmation(self):
        import subprocess
        with patch('mvp.find_node',return_value='/fake/node'),patch('mvp.subprocess.run',side_effect=subprocess.TimeoutExpired('node',180)):
            with self.assertRaisesRegex(RuntimeError,'no repetir'):
                Gateway({'data_dir':'data'}).call('confirm',id='x',company_id=24)
    def test_settings_no_longer_requires_a_hosted_url(self):
        import mvp
        with tempfile.TemporaryDirectory() as tmp,patch('mvp.ROOT',Path(tmp)):
            value=settings();self.assertNotIn('bot_url',value);self.assertTrue(value['dry_run'])
