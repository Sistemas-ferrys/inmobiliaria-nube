import json,os,shutil,subprocess,tempfile
from pathlib import Path
import pytest

@pytest.mark.parametrize('arm',[False,True])
@pytest.mark.parametrize('integration',[False,True])
def test_personal_compose_is_private_and_has_no_master_in_runtime(arm,integration):
    cli=os.getenv('DOCKER_COMPOSE_BIN')
    if not cli:pytest.skip('Compose CLI not configured; no daemon test implied')
    root=Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory() as folder:
        directory=Path(folder)
        names=['compose.employee.yaml']+(['compose.employee.oracle.yaml'] if arm else [])+(['compose.employee.odoo.yaml'] if integration else [])+(['compose.employee.odoo.oracle.yaml'] if arm and integration else [])
        for name in names:shutil.copy2(root/name,directory/name)
        (directory/'.env.employee').write_text('HR_POSTGRES_PASSWORD='+'A'*40+'\nHR_APP_PASSWORD='+'B'*40+'\nHR_AUDIT_KEY='+'C'*40+'\n')
        if integration:shutil.copy2(root/'.env.employee.integration.example',directory/'.env.employee.integration')
        cmd=[cli,'--project-directory',folder,'--env-file',str(directory/'.env.employee')]
        for name in names:cmd+=['-f',str(directory/name)]
        output=subprocess.run(cmd+(['--profile','odoo'] if integration else [])+['config','--format','json'],capture_output=True,text=True,timeout=30)
        assert output.returncode==0,output.stderr
        data=json.loads(output.stdout);services=data['services']
        assert all(s['platform']==('linux/arm64' if arm else 'linux/amd64') for s in services.values())
        assert not services['hr-db'].get('ports')
        assert services['hr-proxy']['ports'][0]['host_ip']=='127.0.0.1'
        assert data['networks']['hr-database']['internal']
        runtime=services['employee']['environment']
        assert 'HR_POSTGRES_PASSWORD' not in runtime
        assert 'hr_maintenance' not in runtime['HR_DATABASE_URL']
        assert runtime['HR_SIMULATION']=='true'
        assert 'ODOO_API_KEY' not in runtime
        assert 'private-worker' not in services and 'ollama' not in services
        if integration:
            sync=services['hr-sync']
            assert not sync.get('ports') and sync['read_only']
            assert sync['environment']['HR_WRITES_AUTHORIZED']=='false'
            assert sync['environment']['SIMULATION_MODE']=='true'
            assert 'HR_ODOO_API_KEY' not in runtime
            assert 'HR_POSTGRES_PASSWORD' not in sync['environment']
