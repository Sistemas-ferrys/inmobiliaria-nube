"""Importa un .eml local como entrada para Claude; no envía mensajes."""
import argparse,email,json,hashlib
from email import policy
from email.utils import parseaddr
from pathlib import Path

def parse_message(raw,company):
    message=email.message_from_bytes(raw,policy=policy.default)
    identifier=str(message.get('Message-ID') or hashlib.sha256(raw).hexdigest())
    sender=parseaddr(str(message.get('Reply-To') or message.get('From') or ''))[1]
    part=message.get_body(preferencelist=('plain','html')) if message.is_multipart() else message
    try:body=part.get_content() if part else ''
    except Exception:body=''
    return {'id_evento':identifier,'canal':'correo','canal_respuesta':'correo','company_id':company,'correo':sender,'consulta':str(body)[:12000],'asunto':str(message.get('Subject','')),'referencia':'','mensaje_enviado':'','resultado':'A la espera de respuesta','requiere_identificar_inmueble':True}
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--archivo',required=True);p.add_argument('--company',type=int,required=True);p.add_argument('--salida',required=True);args=p.parse_args()
    result=parse_message(Path(args.archivo).read_bytes(),args.company)
    Path(args.salida).parent.mkdir(parents=True,exist_ok=True);Path(args.salida).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Entrada creada. Si es aviso de un portal, extrae el contacto real: no responder al remitente automático.')
