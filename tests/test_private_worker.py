"""Offline contract tests for the privileged worker; never access real accounts."""
import json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from cloud.core import Store
from cloud.runtime import Runtime
from cloud.private_worker import one_cycle,validate_private

class WorkerTest(unittest.TestCase):
    def test_private_worker_requires_trusted_role_and_no_paid_provider(self):
        required={'DEPLOYMENT_ROLE':'trusted-worker','DATABASE_URL':'postgresql://db/example',
                  'REQUIRE_POSTGRES':'true','OLLAMA_ENABLED':'true','OLLAMA_URL':'http://ollama:11434',
                  'OLLAMA_MODEL':'qwen3:4b-instruct-2507-q4_K_M','ODOO_URL':'https://test.odoo.com',
                  'ODOO_API_KEY':'fake','ODOO_DB':'fake','ODOO_LOGIN':'bot@example.com','ALLOW_PAID_AI':'false','ALLOW_WHATSAPP_TEMPLATES':'false'}
        with patch.dict(os.environ,required,clear=True):
            validate_private()
            os.environ['OPENAI_API_KEY']='prohibited'
            with self.assertRaises(RuntimeError):validate_private()
            os.environ.pop('OPENAI_API_KEY')
            os.environ['DEPLOYMENT_ROLE']='cloud'
            with self.assertRaises(RuntimeError):validate_private()

    def test_disabled_worker_does_not_touch_inbox_or_external_services(self):
        r=Mock()
        with patch('cloud.private_worker.Intake') as intake:
            result=one_cycle(r,False)
        self.assertEqual(result['mode'],'read_only')
        intake.assert_not_called()
        r.statuses.assert_not_called()
        r.process_event.assert_not_called()
        r.dispatch.assert_not_called()

    def test_live_worker_only_processes_reply_not_campaign(self):
        with tempfile.TemporaryDirectory() as td:
            s=Store(Path(td)/'test.sqlite')
            s.add_sender({'id':'wa','channel':'whatsapp','label':'TEST','company':1,
                         'external_id':'123456789','profile':'test','enabled':True})
            thread=s.thread('wa','+34600000111');s.control(thread,'automatic')
            s.ingest('wa','+34600000111','sample','text',{'text':{'body':'Precio alquiler?'}})
            with s.db() as c:
                c.execute("INSERT INTO outbound VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(
                    'campaign-id','campaign','none','wa','+34600000111','TEST','{}',
                    'ready',None,None,1,'{}','2026-11-13T00:00:00+00:00'))
            r=Runtime(s)
            def fake_process(event):
                with s.db() as c:c.execute("UPDATE events SET state='prepared' WHERE id=?",(event['id'],))
                r.stage('reply-id','reply',event['id'],'wa','+34600000111','Respuesta ficticia',
                        {'incoming_timestamp':1770000000},1,{})
            def fake_dispatch(job):
                with s.db() as c:c.execute("UPDATE outbound SET state='accepted' WHERE id=?",(job['id'],))
            with patch('cloud.private_worker.Intake') as intake, \
                 patch.object(r,'statuses'),patch.object(r,'process_event',side_effect=fake_process) as process, \
                 patch.object(r,'dispatch',side_effect=fake_dispatch) as dispatch:
                result=one_cycle(r,True)
            self.assertEqual(result['prepared'],1)
            self.assertEqual(dispatch.call_count,1)
            self.assertEqual(dispatch.call_args[0][0]['kind'],'reply')
            with s.db() as c:
                self.assertEqual(c.execute("SELECT state FROM outbound WHERE id='campaign-id'").fetchone()[0],'ready')

    def test_generate_private_configuration_no_secrets_and_no_overwrite(self):
        from scripts.configure_private import create
        import shutil
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td)
            shutil.copy(root/'.env.private.example',folder/'.env.private.example')
            (folder/'connections.cloud.json').write_text(json.dumps({
                'public_url':'https://example.com','companies':[1],
                'senders':[{'id':'wa','company':1,'channel':'whatsapp','external_id':'12345','enabled':False}],
                'inboxes':[]}))
            create(folder)
            private=json.loads((folder/'connections.private.json').read_text())
            self.assertEqual(private['senders'][0]['token_env'],'META_TOKEN_COMERCIAL_1')
            self.assertFalse(private['senders'][0]['chatbot_enabled'])
            self.assertNotIn('ODOO_API_KEY',json.dumps(private))
            with self.assertRaises(ValueError):create(folder)

if __name__=='__main__':unittest.main()
