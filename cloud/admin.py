"""Run inside worker container. No secret in command-line arguments."""
from .policy_source import load_policy
import argparse,json,os
from .server import load_env
from .connections import gateway
load_env()
p=argparse.ArgumentParser();p.add_argument('action',choices=['diagnostic','setup','install_automations','configure_policy']);p.add_argument('--company',type=int,required=True);a=p.parse_args()
kwargs={'company_id':a.company}
if a.action=='configure_policy':
 from pathlib import Path
 kwargs['policy']=load_policy()
result=gateway(a.action,**kwargs)
print(json.dumps(result,ensure_ascii=False))
