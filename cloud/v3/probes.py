"""Explicit read-only installer probe; never send, consume inboxes or activate accounts."""
import argparse,json,os

def main():
 p=argparse.ArgumentParser();p.add_argument('--authorized-read-only',action='store_true');a=p.parse_args()
 if not a.authorized_read_only or os.getenv('DEPLOYMENT_ROLE')!='trusted-worker':raise PermissionError('Diagnóstico privado con autorización explícita requerido')
 os.environ['SIMULATION_MODE']='false';os.environ['EXTERNAL_ACTIONS_AUTHORIZED']='true';os.environ['SEND_ENABLED']='false';os.environ['EXTERNAL_WRITES_ENABLED']='false'
 from ..connections import config
 from .jobs import connection_check
 from .schema import EXPECTED_COMPANIES
 cfg=config();companies=cfg.get('companies',[])
 if not companies:print(json.dumps({'live_checked':False,'error':'No hay empresa autorizada en la configuración conservada'}));return
 checks={str(co):connection_check(co) for co in companies}
 telegram_checks={}
 from ..community_api import telegram
 for account in cfg.get('senders',[]):
  if account.get('channel')!='telegram':continue
  try:
   me=telegram('getMe',account['token_env']);hook=telegram('getWebhookInfo',account['token_env'])
   valid=str(me.get('id'))==str(account.get('external_id')) and me.get('is_bot') is True
   telegram_checks[account['id']]={'state':'read_verified' if valid and not hook.get('url') else 'review','identity_matches':valid,'webhook_active':bool(hook.get('url'))}
  except Exception as e:telegram_checks[account['id']]={'state':'review','error':type(e).__name__}
 print(json.dumps({'live_checked':True,'company':companies[0],'companies_configured':companies,'expected_companies_missing':sorted(set(EXPECTED_COMPANIES)-set(companies)),'services':checks[str(companies[0])],'services_by_company':checks,'telegram':telegram_checks,'telegram_scope':'Solo cuentas presentes en la configuración efectiva del trabajador privado; pilotos independientes requieren prueba manual','test_messages_sent':False,'external_records_modified':False,'telegram_updates_consumed':False}))
if __name__=='__main__':raise SystemExit(main())
