"""Exact Telegram/Odoo binding and append-only confirmed commercial declarations."""
import hashlib,html,json,os
from ..connections import odoo
from ..core import now
from ..intake import crm_register
from ..customer_memory import verified_link,remember,confirmed,context,safe_preferences
from ..response_guard import verified_preferences,preference_note

def customer(runtime,event,thread,sender,data,text):
 from .safety import odoo_write_allowed
 odoo_write_allowed()
 external='telegram:'+str(sender['external_id'])+':'+thread['destination']
 record={'external_identity':external,'conversation_id':thread['id'],'origin':'telegram','name':json.loads(event['payload']).get('customer_name',''),'reference':data.get('reference',''),'text':text}
 result=crm_register(runtime.s,hashlib.sha256(('v3:'+event['id']).encode()).hexdigest(),thread['company'],record)
 if result.get('contact_id'):
  verified_link(runtime.s,thread['company'],'telegram',thread['destination'],result['contact_id'],'odoo_exact_identity')
 return result

def retrieve(company,contact):
 fields=odoo('res.partner','fields_get',company,attributes=['type'])
 names=['id','company_id']+(['x_bot_profile'] if fields.get('x_bot_profile',{}).get('type') in ('text','char') else [])
 rows=odoo('res.partner','search_read',company,domain=[['id','=',contact],['company_id','=',company]],fields=names,limit=2)
 if len(rows)!=1:raise ValueError('Contacto no verificado en esta empresa')
 try:profile=json.loads(rows[0].get('x_bot_profile') or '{}')
 except ValueError:raise ValueError('Memoria Odoo no interpretable; revisar') from None
 return {'preferencias':safe_preferences(profile.get('preferencias'))}

def persist(runtime,event,thread,contact,text):
 from .safety import odoo_write_allowed
 odoo_write_allowed()
 from ..telegram_search import extract
 raw=extract(text);proposed={k:raw[k] for k in ('operacion','precio_max','dormitorios_min') if k in raw}
 if raw.get('lugar'):proposed['zonas']=[raw['lugar']]
 prefs=verified_preferences(proposed,text)
 if not prefs:return
 remember(runtime.s,thread['company'],contact,event['id'],prefs)
 fields=odoo('res.partner','fields_get',thread['company'],attributes=['type'])
 if fields.get('comment',{}).get('type') not in ('text','html'):raise ValueError('Campo de notas sin verificar')
 names=['id','comment','company_id']+(['write_date'] if 'write_date' in fields else [])+(['x_bot_profile'] if 'x_bot_profile' in fields else [])
 rows=odoo('res.partner','search_read',thread['company'],domain=[['id','=',contact],['company_id','=',thread['company']]],fields=names,limit=2)
 if len(rows)!=1:raise ValueError('Contacto no verificado para guardar memoria')
 row=rows[0];marker='V3-MEMORY:'+hashlib.sha256((str(thread['company'])+'|'+event['id']).encode()).hexdigest();old=row.get('comment') or ''
 if marker in old:confirmed(runtime.s,thread['company'],contact,event['id']);return
 try:profile=json.loads(row.get('x_bot_profile') or '{}')
 except ValueError:raise ValueError('No se sustituye una memoria Odoo no interpretable') from None
 previous=profile.get('preferencias',{});changed={k:v for k,v in prefs.items() if previous.get(k)!=v}
 if not changed:confirmed(runtime.s,thread['company'],contact,event['id']);return
 note=preference_note(changed);values={'comment':old+'<div data-v3-memory="'+marker+'"><p>'+html.escape(now().isoformat()+' — Telegram — Declaración del cliente: '+note)+'</p></div>'}
 if 'x_bot_profile' in fields:profile['preferencias']={**previous,**prefs};values['x_bot_profile']=json.dumps(profile,ensure_ascii=False)
 if row.get('write_date'):
  latest=odoo('res.partner','search_read',thread['company'],domain=[['id','=',contact],['company_id','=',thread['company']]],fields=['id','write_date'],limit=2)
  if len(latest)!=1 or latest[0]['write_date']!=row['write_date']:raise ValueError('Notas cambiadas durante la lectura; no se sobrescriben')
 odoo('res.partner','write',thread['company'],ids=[contact],vals=values);confirmed(runtime.s,thread['company'],contact,event['id'])
