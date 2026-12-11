"""Authenticated callers enqueue a closed action; no provider credentials in web."""
import json,secrets
from datetime import timedelta
from .core import now
ACTIONS={'catalog','public_property','crm_options','crm_leads','connection_check'}
def submit(store,actor,company,action,data=None):
 if action not in ACTIONS or len(json.dumps(data or {}))>6000:raise ValueError('Acción privada no admitida')
 identifier=secrets.token_hex(16)
 with store.db() as c:c.execute('INSERT INTO interface_jobs VALUES(?,?,?,?,?,?,?,?,?,?)',(identifier,company,actor,'v3',json.dumps({'action':'console_read','data':{'operation':action,'arguments':data or {}}}),'pending','{}','',now().isoformat(),(now()+timedelta(minutes=5)).isoformat()))
 return {'private_job':identifier}
