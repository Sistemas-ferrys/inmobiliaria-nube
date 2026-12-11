"""Manual, console-only preflight commands for the private worker.

The 'setup' command changes Odoo schema and therefore needs a separate,
explicit flag. None of these commands exposes a TCP port or sends WhatsApp.
"""
import argparse,json,os,sys
from .private_worker import validate_private
from .connections import config,gateway
from .ai import AI

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['preflight','diagnostic','ollama','setup','review-property','approve-property'])
    parser.add_argument('--company',type=int)
    parser.add_argument('--approve-odoo-schema-changes',action='store_true')
    parser.add_argument('--reference',default='')
    parser.add_argument('--approve-property-reviewed',action='store_true')
    args=parser.parse_args()
    validate_private()
    cfg=config()
    if args.action=='preflight':
        print(json.dumps({'status':'ok','companies':cfg.get('companies',[]),
          'senders':[{'id':x['id'],'company':x['company'],'channel':x['channel'],
            'enabled':x['enabled']} for x in cfg.get('senders',[])],
          'sending_enabled':os.getenv('SEND_ENABLED')=='true','model':os.getenv('OLLAMA_MODEL')},ensure_ascii=False,indent=2))
        return
    if args.action=='ollama':
        answer,usage=AI(None).request('ollama',os.environ['OLLAMA_MODEL'],[
          {'role':'system','content':'Devuelve un JSON con la clave "ok" cuyo valor sea true. No agregues otros datos.'},
          {'role':'user','content':'Comprobación local de conectividad sin datos de cliente.'}],80)
        if answer.get('ok') is not True:raise RuntimeError('El modelo no devolvió el JSON esperado')
        print(json.dumps({'status':'ok','provider':'local_ollama','model':os.environ['OLLAMA_MODEL']},ensure_ascii=False))
        return
    company=args.company
    if not company or company not in cfg['companies']:
        parser.error('Indica --company con un ID autorizado')
    if args.action=='diagnostic':
        result=gateway('diagnostic',company_id=company)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    elif args.action=='review-property':
        if not args.reference or len(args.reference)>80:
            parser.error('Indica --reference con referencia exacta (máximo 80 caracteres)')
        result=gateway('public_property',company_id=company,referencia=args.reference)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    elif args.action=='approve-property':
        if not args.reference or len(args.reference)>80 or not args.approve_property_reviewed:
            parser.error('Revisa primero review-property y usa --approve-property-reviewed para habilitar expresamente esa ficha')
        result=gateway('enable',event={'company_id':company,'referencia':args.reference})
        print(json.dumps(result,ensure_ascii=False,indent=2))
    elif args.action=='setup':
        if not args.approve_odoo_schema_changes:
            parser.error('SETUP MODIFICA ODOO; necesitas --approve-odoo-schema-changes después de un backup y revisión')
        result=gateway('setup',company_id=company)
        print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
