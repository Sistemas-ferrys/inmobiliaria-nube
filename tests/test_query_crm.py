import json
from unittest.mock import patch
from cloud.core import Store
from cloud.runtime import Runtime
from cloud.query_crm import run

def test_human_mode_registers_commercial_lead_once_and_never_sends(tmp_path):
    store=Store(tmp_path/'test.sqlite');runtime=Runtime(store)
    store.add_sender({'id':'mail','company':24,'channel':'email','external_id':'a@example.invalid','label':'Synthetic','enabled':True})
    first=store.ingest('mail','customer@example.invalid','one','text',{'text':{'body':'Busco un piso de alquiler'}})
    thread=first['thread'];store.control(thread,'human')
    with patch('cloud.query_crm.crm_register',return_value={'contact_id':10,'lead_id':100}) as register,patch('cloud.runtime.send') as send:
        run(runtime);run(runtime)
        store.ingest('mail','customer@example.invalid','two','text',{'text':{'body':'Quiero dos habitaciones'}})
        run(runtime)
        assert register.call_count==1
        assert register.call_args.args[3]['email']=='customer@example.invalid'
        send.assert_not_called()
    with store.db() as c:
        assert c.execute('SELECT control FROM threads WHERE id=?',(thread,)).fetchone()[0]=='human'
        assert json.loads(c.execute('SELECT data FROM thread_context WHERE thread=?',(thread,)).fetchone()[0])['lead_id']==100

def test_failure_does_not_prevent_other_queries_and_no_greeting_lead(tmp_path):
    store=Store(tmp_path/'test.sqlite');runtime=Runtime(store)
    store.add_sender({'id':'mail','company':24,'channel':'email','external_id':'a@example.invalid','label':'Synthetic','enabled':True})
    for i,text in enumerate(['Hola','Busco un piso','Quiero comprar una vivienda']):store.ingest('mail',str(i)+'@example.invalid',str(i),'text',{'text':{'body':text}})
    with patch('cloud.query_crm.crm_register',side_effect=[TimeoutError(),{'contact_id':11,'lead_id':101}]) as register:
        run(runtime);run(runtime)
        assert register.call_count==2
    with store.db() as c:
        states={r[0] for r in c.execute('SELECT state FROM crm_pending')}
        assert states=={'not_commercial_or_continuation','uncertain','done'}
