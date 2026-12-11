"""One synthetic inference against Windows Ollama; no business connectors."""
import argparse,json,os,time
from .ai import AI

def run():
    if os.getenv('DEPLOYMENT_ENV')!='local' or os.getenv('SIMULATION_MODE')!='true':raise RuntimeError('Solo prueba de IA sintética en laboratorio local')
    model=os.getenv('OLLAMA_MODEL','qwen2.5:3b')
    started=time.monotonic()
    answer,usage=AI(None).request('ollama',model,[{'role':'system','content':'Clasifica la consulta ficticia. Devuelve exclusivamente JSON con intent igual a price, visit o other. No uses herramientas.'},{'role':'user','content':'Consulta ficticia: ¿Cuál es el precio del inmueble de ejemplo?'}],64)
    if not isinstance(answer,dict) or set(answer)!={'intent'} or answer['intent'] not in ('price','visit','other'):raise ValueError('Contrato JSON del modelo no válido; no habilitar atención real')
    return {'model':model,'local_only':True,'synthetic_input':True,'json_contract_valid':True,'expected_intent':answer['intent']=='price','elapsed_s':round(time.monotonic()-started,2),'usage':usage,'real_messages_sent':0,'real_odoo_writes':0,'warning':'Una clasificación no demuestra calidad general ni rendimiento sostenido.'}
def main():
    p=argparse.ArgumentParser();p.add_argument('--run',action='store_true',required=True);p.parse_args();print(json.dumps(run(),ensure_ascii=False,indent=2))
if __name__=='__main__':main()
