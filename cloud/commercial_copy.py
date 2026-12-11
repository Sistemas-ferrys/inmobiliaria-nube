"""Shared existing campaign-copy operation, usable by the private worker."""
import json
from .ai import AI

def generate(store,row):
 if row['state']!='approved':raise ValueError('Valida el activo antes de generar una publicación')
 data=json.loads(row['data'])
 result,usage=AI(store).complete(row['company'],'commercial_copy','Redacta un asunto, correo, WhatsApp, LinkedIn y publicación breve usando solo los hechos públicos revisados. Primera persona comercial, un solo mensaje por canal; no inventes datos ni dirección exacta. No prometas disponibilidad ni rentabilidad. Conserva condiciones y honorarios tal cual se indiquen. Deja {enlace} donde irá el dossier.',{'ficha':data.get('public_reviewed_facts',{}),'referencia':row['reference']},{'type':'object','required':['subject','email','whatsapp','linkedin','publication'],'properties':{k:{'type':'string','maxLength':1800} for k in ('subject','email','whatsapp','linkedin','publication')},'additionalProperties':False})
 return {'copy':result,'usage':usage}
