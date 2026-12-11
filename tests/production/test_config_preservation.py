import json,os,tarfile,sys
from pathlib import Path
from unittest.mock import patch
from cryptography.fernet import Fernet

def test_configuration_assistant_is_idempotent_and_preserves_existing_secrets(tmp_path):
 from ops.setup_railway import main
 out=tmp_path/'private'/'variables.json';out.parent.mkdir();old={'procesos':{'ODOO_API_KEY':'synthetic-retained','CUSTOM_VALUE':'retained'}};out.write_text(json.dumps(old))
 args=['setup','--output',str(out),'--office-cidrs','203.0.113.1/32','--commercial-origin','https://crm.example.test','--personal-origin','https://staff.example.test','--hr-admin-origin','https://hr.example.test','--webhook-origin','https://hooks.example.test']
 with patch.object(sys,'argv',args):main();first=json.loads(out.read_text());main();second=json.loads(out.read_text())
 assert first==second and second['procesos']['ODOO_API_KEY']=='synthetic-retained'
 assert second['personal']['MFA_ENCRYPTION_KEY']==second['personal-admin']['MFA_ENCRYPTION_KEY']
 assert second['comercial']['EDGE_IP_RULES_CONFIRMED']=='false'
 assert all(v.get('SEND_ENABLED','false')=='false' for v in second.values())
 assert '${{comercial-db.PGHOST}}' in second['procesos']['DATABASE_URL']

def test_auxiliary_seeds_retain_files_and_separate_private_vault(tmp_path):
 from ops.migration_seeds import prepare
 from ops.seed import restore
 env={};inventory={'groups':[{'services':{}}]};bundle=tmp_path/'bundle';bundle.mkdir();folder=tmp_path/'output';folder.mkdir()
 for name,volume in [('admin','webvol'),('private-worker','privatevol')]:
  root=tmp_path/name;root.mkdir();key=Fernet.generate_key().decode();env[name]={'INTEGRATION_MASTER_KEY':key}
  values={'ODOO_API_KEY':'synthetic-retained','META_VERIFY_TOKEN':'synthetic-public'} if name=='admin' else {'ASANA_TOKEN':'synthetic-asana'}
  (root/'secrets.enc').write_bytes(Fernet(key.encode()).encrypt(json.dumps(values).encode()));(root/'kept.txt').write_text('history')
  with tarfile.open(bundle/('volume-'+volume+'.tar'),'w') as t:
   for p in root.iterdir():t.add(p,arcname=p.name)
  inventory['groups'][0]['services'][name]={'mounts':[{'Type':'volume','Destination':'/data' if name=='admin' else '/private','Name':volume}]}
 variables,all_values=prepare(bundle,inventory,env,folder)
 assert all_values['ODOO_API_KEY']=='synthetic-retained'
 for service,source in [('comercial','admin'),('procesos','private-worker')]:
  root=tmp_path/(service+'-restored');root.mkdir();(root/'seed.ppbackup').write_bytes((folder/(service+'-seed.ppbackup')).read_bytes())
  with patch.dict(os.environ,variables[service]):assert restore(root)
  values=json.loads(Fernet(env[source]['INTEGRATION_MASTER_KEY'].encode()).decrypt((root/'secrets.enc').read_bytes()))
  assert (root/'kept.txt').read_text()=='history'
  if service=='comercial':assert 'ODOO_API_KEY' not in values and values['META_VERIFY_TOKEN']=='synthetic-public'
  else:assert values['ODOO_API_KEY']=='synthetic-retained' and values['ASANA_TOKEN']=='synthetic-asana'


def test_original_vault_key_overrides_temporary_first_setup_key(tmp_path):
 from ops.setup_railway import main
 out=tmp_path/'target'/'variables.json';out.parent.mkdir();out.write_text(json.dumps({'procesos':{'INTEGRATION_MASTER_KEY':Fernet.generate_key().decode()}}))
 original=Fernet.generate_key().decode();reuse=tmp_path/'old.json';reuse.write_text(json.dumps({'procesos':{'INTEGRATION_MASTER_KEY':original}}))
 args=['setup','--output',str(out),'--reuse',str(reuse),'--office-cidrs','203.0.113.1/32','--commercial-origin','https://crm.example.test','--personal-origin','https://staff.example.test','--hr-admin-origin','https://hr.example.test','--webhook-origin','https://hooks.example.test']
 with patch.object(sys,'argv',args):main()
 assert json.loads(out.read_text())['procesos']['INTEGRATION_MASTER_KEY']==original
