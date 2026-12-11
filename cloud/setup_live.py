"""Read-only Odoo diagnostic + local commercial policy; never creates fields."""
from .policy_source import load_policy
import json,os
from pathlib import Path
from .server import load_env
from .connections import gateway,config
from .vault import get
load_env();cfg=config()
required=['ODOO_URL','ODOO_DB','ODOO_LOGIN','ODOO_API_KEY','ODOO_BOT_PROCESS_FROM']
missing=[k for k in required if not get(k)]
if missing:raise SystemExit('Faltan variables: '+', '.join(missing))
policy=load_policy()
for company in cfg['companies']:
 gateway('configure_policy',company_id=company,policy=policy)
 result=gateway('diagnostic',company_id=company)
 print(json.dumps({'company':company,'diagnostic':result},ensure_ascii=False))
print('Sin envíos y sin creación de modelos/campos. Si falta estructura anterior, queda pendiente de configuración Odoo explícita.')
