"""Authenticated application tests with synthetic data; providers never called."""
import json,secrets
from datetime import timedelta
from unittest.mock import patch
import pytest
import tests_support
from cloud.app import app,auth,store,runtime
from cloud.core import now
from cloud import interface_jobs

@pytest.fixture
def scope():
    key='ux-'+secrets.token_hex(6)
    for suffix,role,companies in [('sales','editor',[24]),('foreign','editor',[26]),('viewer','viewer',[24]),('approver','approver',[24])]:
        auth.save({'username':key+suffix,'role':role,'companies':companies,'password':'synthetic-workspace-password-001'})
    sender=key+'-sender';store.add_sender({'id':sender,'channel':'whatsapp','company':24,'external_id':str(int(secrets.token_hex(7),16)),'label':'Cuenta sintética','enabled':True})
    thread=store.thread(sender,'+34600111222');event=store.ingest(sender,'+34600111222',key+'incoming','text',{'text':{'body':'Consulta sintética <script>test</script>'},'timestamp':str(now().timestamp())})
    def client(suffix):
        c=app.test_client();assert c.post('/session/login',json={'username':key+suffix,'password':'synthetic-workspace-password-001'},headers={'X-Panel-Request':'1'}).status_code==200
        return c
    yield key,sender,thread,event,client
    with store.db() as con:
        con.execute('DELETE FROM campaigns WHERE id=?',(key,))
        con.execute('DELETE FROM jobs WHERE campaign=?',(key,))

def post(c,path,d):return c.post(path,json=d,headers={'X-Panel-Request':'1'})

def test_unified_inbox_filters_scope_and_chronological_content(scope):
    key,sender,thread,event,client=scope
    own=client('sales');other=client('foreign')
    result=own.get('/api/workspace/inbox?filter=human').json
    assert any(r['id']=='thread:'+thread for r in result['items'])
    assert result['counts']['human']>=1
    assert not any(r['id']=='thread:'+thread for r in other.get('/api/workspace/inbox').json['items'])
    assert other.get('/api/workspace/conversation?id=thread:'+thread).status_code==403
    d=own.get('/api/workspace/conversation?id=thread:'+thread).json
    assert d['messages'][0]['role']=='customer' and '<script>' in d['messages'][0]['text']
    assert d['item']['sync']=='pending' and d['item']['odoo_url'] is None
    assert post(own,'/api/threads/control',{'id':thread,'control':'automatic'}).status_code==200
    assert own.get('/api/workspace/conversation?id=thread:'+thread).json['can_reply'] is False
    assert post(client('viewer'),'/api/threads/control',{'id':thread,'control':'human'}).status_code==403

def test_property_search_is_private_scoped_expiring_and_not_arbitrary_id(scope):
    _,_,thread,_,client=scope;c=client('sales')
    job=c.get('/api/workspace/properties?company=24&q=REF').json
    assert job['state']=='pending'
    assert c.get('/api/workspace/properties?company=26&q=REF').status_code==403
    assert post(c,'/api/workspace/bind',{'thread':thread,'search':job['id'],'property_id':55}).status_code==400
    answer={'ok':True,'records':[{'id':55,'company':24,'reference':'REF-55','address':'Dirección sintética'}]}
    with patch('cloud.interface_jobs.gateway',return_value=answer) as gateway:
        interface_jobs.run(store)
        assert any(call.args[0]=='property_search' and call.kwargs['company_id']==24 for call in gateway.call_args_list)
    assert post(c,'/api/workspace/bind',{'thread':thread,'search':job['id'],'property_id':56}).status_code==403
    assert post(c,'/api/workspace/bind',{'thread':thread,'search':job['id'],'property_id':55}).status_code==200
    d=c.get('/api/workspace/conversation?id=thread:'+thread).json
    assert d['item']['reference']=='REF-55' and d['item']['property_id']==55
    with store.db() as con:con.execute('UPDATE interface_jobs SET expires=? WHERE id=?',((now()-timedelta(minutes=1)).isoformat(),job['id']))
    assert post(c,'/api/workspace/bind',{'thread':thread,'search':job['id'],'property_id':55}).status_code==400

def test_search_worker_rejects_foreign_results(scope):
    _,_,_,_,client=scope;c=client('sales');job=c.get('/api/workspace/properties?company=24&q=OTHER').json
    with patch('cloud.interface_jobs.gateway',return_value={'records':[{'id':55,'company':26,'reference':'REF','address':'Foreign'}]}):interface_jobs.run(store)
    assert c.get('/api/workspace/properties?company=24&q=OTHER').json['state']=='blocked'

def test_business_preferences_cannot_disclose_or_overwrite_foreign_scope(scope):
    key,_,_,_,client=scope
    foreign=key+'-foreign-account';store.add_sender({'id':foreign,'channel':'email','company':26,'external_id':'a@example.invalid','label':'Cuenta ajena sintética','enabled':True})
    with patch('cloud.connections.config',return_value={'companies':[24,26]}):
        store.configure('portal_routes',{'idealista':{'email':foreign}})
        c=client('approver');r=c.get('/api/workspace/preferences')
        assert r.status_code==200
        assert foreign not in json.dumps(r.json) and r.json['can_edit'] is False
        assert post(c,'/api/workspace/preferences',{'routes':{},'budget':{'forecast_eur':0,'authorized_eur':100}}).status_code==403
    store.configure('portal_routes',{})

def test_null_metrics_do_not_claim_delivery_or_read_for_smtp(scope):
    key,_,_,_,client=scope;sender=key+'-email'
    store.add_sender({'id':sender,'channel':'email','company':24,'external_id':'a@example.invalid','label':'Email sintético','enabled':True})
    store.campaign({'id':key,'company':24,'name':'Métrica sintética','sender':sender,'due':'2099-12-31T23:59:00+00:00','destinations':['b@example.invalid'],'content':{}})
    runtime.stage(key+'-out','campaign',key,sender,'b@example.invalid','Mensaje sintético',{},24,{})
    with store.db() as c:c.execute("UPDATE outbound SET state='smtp_accepted' WHERE id=?",(key+'-out',))
    metric=next(r for r in client('sales').get('/api/workspace/campaign-metrics?limit=5').json['items'] if r['id']==key)
    assert metric['accepted']==1 and metric['delivered'] is None and metric['read'] is None
    assert metric['cost'] is None and metric['conversions'] is None

def test_manual_human_reply_prepares_only_no_transport(scope):
    _,_,thread,_,client=scope;c=client('sales')
    with patch('cloud.runtime.send') as send:
        assert post(c,'/api/manage/conversations/reply',{'thread':thread,'text':'Respuesta manual sintética'}).status_code==200
        send.assert_not_called()
    with store.db() as con:
        row=con.execute("SELECT state,content FROM outbound WHERE source IN (SELECT id FROM events WHERE thread=?) ORDER BY created DESC LIMIT 1",(thread,)).fetchone()
    assert row['state']=='ready' and json.loads(row['content'])['manual_reply']

def test_telegram_handoff_is_in_unified_inbox_and_resolves_with_scope(scope):
    key,_,_,_,client=scope;identifier='telegram-handoff:24:'+key
    store.incident(identifier,'commercial','Solicitud sintética de atención humana')
    c=client('sales');r=c.get('/api/workspace/conversation?id=handoff:'+identifier)
    assert r.status_code==200 and r.json['messages'][0]['role']=='system'
    assert client('foreign').get('/api/workspace/conversation?id=handoff:'+identifier).status_code==403
    assert post(c,'/api/intake/resolve',{'id':identifier}).status_code==200

def test_single_column_csv_is_accepted(scope):
    *_,client=scope
    r=post(client('sales'),'/api/contacts/import',{'channel':'email','csv':'email\nsynthetic@example.invalid\n'})
    assert r.status_code==200 and r.json['destinations']==['synthetic@example.invalid']
