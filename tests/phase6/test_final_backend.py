import json,os,tarfile
from pathlib import Path
from unittest.mock import patch
import pytest
from updater.final_backend import FinalBackend,impacted
from updater.engine import UpdateError,protected,manifest
from updater.docker_backend import DockerBackend


def test_select_only_affected_services_and_keep_db_proxy():
 services=['db','caddy','admin','private-worker','migrator','employee','hr-db','hr-migrate','hr-sync','hr-review','hr-proxy']
 assert impacted(['employee/management.py'],services)=={'employee','hr-migrate','hr-sync','hr-review'}
 assert impacted(['local-reference/engine/bot.mjs'],services)=={'private-worker'}
 assert impacted(['cloud/v3/conversation.py'],services)=={'private-worker','admin','migrator'}
 assert impacted(['updater/engine.py','LEEME.md'],services)==set()


def docker_fixture(tmp_path):
 for name in ('compose.local.yaml','compose.extra.yaml','.env.first','.env.second'):(tmp_path/name).write_text('synthetic')
 labels={'com.docker.compose.project':'synthetic','com.docker.compose.service':'db','com.docker.compose.project.working_dir':str(tmp_path),'com.docker.compose.project.config_files':','.join(str(tmp_path/x) for x in ('compose.local.yaml','compose.extra.yaml')),'com.docker.compose.project.environment_file':json.dumps([str(tmp_path/'.env.first'),str(tmp_path/'.env.second')])}
 item={'Id':'db-id','Config':{'Labels':labels,'Env':['TOKEN=synthetic-never-print']},'Image':'sha256:old','State':{'Running':True,'Restarting':False,'Status':'running'},'Mounts':[{'Type':'volume','Name':'retained','Destination':'/var/lib/postgresql/data'}]}
 config={'services':{'db':{'environment':{'TOKEN':'synthetic-never-print'},'volumes':[{'type':'volume','source':'retained'}]}}}
 calls=[]
 def fake(args,**kw):
  calls.append(args)
  if args[:3]==['docker','ps','-aq']:return b'db-id' if args[-1]=='label=com.docker.compose.project=synthetic' else b''
  if args[:2]==['docker','inspect']:return b'\xef\xbb\xbf'+json.dumps([item]).encode()
  if 'config' in args:return json.dumps(config).encode()
  raise AssertionError(args)
 return item,config,calls,fake


def test_label_discovery_order_utf8_and_environment_preserved(tmp_path):
 item,config,calls,fake=docker_fixture(tmp_path)
 with patch('updater.docker_backend.run',side_effect=fake):
  b=FinalBackend('synthetic');b.changed_files=set();r=b.inspect(tmp_path)
 args=b.dc(b.groups[0],v3=True)
 assert args[args.index('--env-file')+1]==str(tmp_path/'.env.first')
 assert args.index(str(tmp_path/'.env.second'))<args.index(str(tmp_path/'compose.local.yaml'))<args.index(str(tmp_path/'compose.extra.yaml'))
 assert str(tmp_path/'compose.v3.yaml') not in args
 assert r['affected_services']=={'synthetic':[]}
 assert r['previous_pending']=={'synthetic':[]}
 assert 'TOKEN' not in json.dumps(r['safe_services'])


def test_environment_drift_blocks_before_modification_without_secret(tmp_path):
 item,config,calls,fake=docker_fixture(tmp_path);config['services']['db']['environment']['TOKEN']='different-value'
 with patch('updater.docker_backend.run',side_effect=fake):
  with pytest.raises(UpdateError) as error:FinalBackend('synthetic').inspect(tmp_path)
 assert 'TOKEN' in str(error.value) and 'different-value' not in str(error.value) and 'synthetic-never-print' not in str(error.value)
 assert all('build' not in x and 'up' not in x for x in calls)


def test_env_outside_installation_and_public_database_rejected(tmp_path):
 item,config,calls,fake=docker_fixture(tmp_path);config['services']['db']['ports']=['5432:5432']
 with patch('updater.docker_backend.run',side_effect=fake),pytest.raises(UpdateError,match='puerto publicado'):FinalBackend('synthetic').inspect(tmp_path)
 item['Config']['Labels']['com.docker.compose.project.environment_file']=str(tmp_path.parent/'foreign.env')
 with patch('updater.docker_backend.run',side_effect=fake),pytest.raises(UpdateError,match='entorno'):FinalBackend('synthetic').inspect(tmp_path)


def test_recreate_only_changed_active_services_and_do_not_enable_stopped():
 b=FinalBackend();b.target=Path('/synthetic');g={'project':'p','env':'retained','files':['retained-compose'],'affected':['employee','hr-sync','hr-migrate'],'previous_pending':[],'services':{},'resolved':{'services':{}}};b.groups=[g]
 with patch('updater.final_backend.run',return_value=b'') as docker,patch.object(b,'wait_service') as wait:
  b.resume({},[('p','employee'),('p','hr-review')])
 args=[x.args[0] for x in docker.call_args_list]
 assert any(x[-2:]==['start','hr-review'] for x in args)
 assert any(x[-5:]==['up','-d','--no-deps','--no-build','employee'] for x in args)
 assert not any('hr-sync' in x or 'hr-migrate' in x for x in args)
 assert wait.call_count==2


def test_restarting_is_not_a_healthy_container():
 b=FinalBackend();b.target=Path('/synthetic');g={'project':'p','env':'env','files':[]}
 def fake(args,**kw):return json.dumps([{'State':{'Running':True,'Restarting':True}}]).encode() if args[:2]==['docker','inspect'] else b'cid'
 with patch('updater.final_backend.run',side_effect=fake),patch('updater.final_backend.time.sleep'),pytest.raises(UpdateError,match='verificar'):b.wait_service(g,'employee')


def test_probes_do_not_run_without_explicit_read_authorization():
 with patch('updater.final_backend.run') as docker:
  assert FinalBackend().connections({})['live_checked'] is False
  docker.assert_not_called()


def test_powershell_contract_encoding_no_secret_overwrites():
 root=Path(__file__).resolve().parents[2]
 for n in ('Instalar.ps1','Restaurar.ps1','Verificar.ps1','Fase6-Comun.ps1'):
  raw=(root/n).read_bytes();assert raw.startswith(b'\xef\xbb\xbf');text=raw.decode('utf-8-sig')
  for banned in ('Invoke-Expression','docker compose down','Remove-Item .env','Set-Content .env'):assert banned not in text
 assert 'INSTALAR' in (root/'Instalar.ps1').read_text(encoding='utf-8-sig')
 assert 'RESTAURAR' in (root/'Restaurar.ps1').read_text(encoding='utf-8-sig')
 assert 'ConvertFrom-Json' in (root/'Fase6-Comun.ps1').read_text(encoding='utf-8-sig')
 assert "'code','isolated'" in (root/'updater/phase6_recovery.py').read_text()


def test_windows_drive_and_alternate_stream_paths_rejected_on_every_platform():
 from updater.engine import relative_path
 for name in ('C:/outside/file.py','C:relative.py','config:secret','//server/share/file','../file','a\\file'):
  with pytest.raises(UpdateError):relative_path(name)
 assert str(relative_path('employee/management.py'))=='employee/management.py'


def test_migrations_are_versioned_idempotent_and_build_only_affected(tmp_path):
 b=FinalBackend();b.target=tmp_path
 (tmp_path/'employee/migrations').mkdir(parents=True)
 (tmp_path/'employee/migrations/006_integracion_final.sql').write_text("INSERT INTO hr_version VALUES('6-integracion-final') ON CONFLICT DO NOTHING;")
 g={'project':'personal','env':'retained','files':['retained.yaml'],'affected':['employee','hr-migrate','hr-sync'],'services':{'hr-db':{'id':'original-db'},'employee':{},'hr-sync':{}},'resolved':{'services':{'employee':{'build':{}},'hr-migrate':{'build':{'context':'.'}},'hr-sync':{'build':{'context':'.'}}}}}
 b.groups=[g]
 with patch('updater.final_backend.run',return_value=b'') as docker,patch.object(b,'sql') as sql:
  b.migrate({},tmp_path)
  assert sql.call_args.args[0]=='original-db' and 'ON CONFLICT DO NOTHING' in sql.call_args.args[1]
 calls=[c.args[0] for c in docker.call_args_list]
 assert any('build' in c and c[-2:]==['hr-migrate','hr-sync'] for c in calls)
 assert any(c[-5:]==['run','--rm','--no-deps','--no-build','hr-migrate'] for c in calls)
 assert all('up' not in c and 'down' not in c for c in calls)


def test_read_probe_does_not_consume_telegram_or_mutate_odoo():
 import sys,io
 from cloud.v3 import probes
 with patch.dict(os.environ,{'DEPLOYMENT_ROLE':'trusted-worker'},clear=False),patch.object(sys,'argv',['probe','--authorized-read-only']),patch('cloud.connections.config',return_value={'companies':[24,50],'senders':[{'id':'synthetic','channel':'telegram','external_id':'123','token_env':'TELEGRAM_BOT_TOKEN'}]}),patch('cloud.v3.jobs.connection_check',return_value={'odoo':{'state':'read_verified'}}) as check,patch('cloud.community_api.telegram',side_effect=[{'id':123,'is_bot':True},{'url':''}]) as tg,patch('sys.stdout',new_callable=io.StringIO) as out:
  probes.main();result=json.loads(out.getvalue())
 assert check.call_count==2 and result['companies_configured']==[24,50]
 assert result['expected_companies_missing']==[26,27,28,29,30,31]
 assert result['telegram']['synthetic']['state']=='read_verified'
 assert [c.args[0] for c in tg.call_args_list]==['getMe','getWebhookInfo']
 assert result['telegram_updates_consumed'] is False


def test_update_and_recovery_share_one_installation_lock_independent_of_backup_folder(tmp_path):
 from updater.engine import deployment_lock
 target=tmp_path/'installed';target.mkdir()
 assert deployment_lock(target)==deployment_lock(target/Path('.'))
 assert deployment_lock(target).parent==tmp_path/'.inmobiliaria-update-locks'


def test_unknown_unmodified_core_dependency_blocks_update_before_pause(tmp_path):
 from updater.engine import run,digest
 source=tmp_path/'patch';target=tmp_path/'installed';source.mkdir();target.mkdir()
 (source/'changed.py').write_text('new')
 (target/'compose.local.yaml').write_text('retained')
 (target/'core.py').write_text('unknown local change')
 (source/'V3_RELEASE.json').write_text(json.dumps({'version':'3.0.0','phase':6,'files':{'changed.py':digest(source/'changed.py')},'compatibility_files':{'core.py':['a'*64]}}))
 with patch.object(FinalBackend,'inspect') as inspect,pytest.raises(UpdateError,match='core.py'):run(source,target,FinalBackend(),apply=True)
 inspect.assert_not_called();assert not (target/'changed.py').exists()
