"""Read-only deployment report. Configured never means live-verified."""
import argparse,json,os
from pathlib import Path

def main():
 p=argparse.ArgumentParser();p.add_argument('--external-read-authorized',action='store_true');a=p.parse_args()
 if a.external_read_authorized:
  # This command is explicit and non-mutating; it must run on the private worker.
  from cloud.v3.probes import main as probes
  import sys
  sys.argv=[sys.argv[0],'--authorized-read-only'];return probes()
 result={'version':'production-1.0','kind':os.getenv('SERVICE_KIND'),'external_checks_executed':False,'messages_sent':False,'read_mode':os.getenv('SIMULATION_MODE','true'),'services':{}}
 for label,key in [('Odoo','ODOO_API_KEY'),('Odoo HR','HR_ODOO_API_KEY'),('Asana','ASANA_TOKEN'),('Gemini','GEMINI_API_KEY'),('Meta','META_APP_SECRET'),('Gmail OAuth','GMAIL_REFRESH_TOKEN')]:result['services'][label]='configured_not_verified' if os.getenv(key) else 'pending_or_in_vault'
 from deploy.schema_check import check
 try:check();result['schema']='verified'
 except Exception as e:result['schema']='pending';result['error_type']=type(e).__name__
 print(json.dumps(result))
if __name__=='__main__':main()
