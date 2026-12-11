// Contact memory, monthly campaigns and recipient-specific cleanup.
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
const require=(v,m)=>{if(!v)throw Error(m);return v;};
const html=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const hash=v=>createHash('sha256').update(v).digest('hex');
const parse=v=>v?JSON.parse(v):{};
const norm=v=>String(v||'').normalize('NFD').replace(/\p{Diacritic}/gu,'').trim().toLowerCase();
export function madridDay(now=new Date()){const p=Object.fromEntries(new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Madrid',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(now).map(x=>[x.type,x.value]));return `${p.year}-${p.month}-${p.day}`;}
const PF=['write_date','category_id','id','name','phone','email','company_id','comment','x_bot_optout','x_bot_profile','x_bot_responded','x_bot_preferred','x_bot_consent','x_bot_search_state','x_bot_resume_on','x_bot_campaign_month','x_bot_campaign_at','x_bot_cleanup','x_bot_cleanup_issue'];
const PREFS=['operacion','precio_max','dormitorios_min','zonas','tipos','extras','rechazados','otros_requisitos'];
const EXTRA_FIELDS=new Set(['ascensor','aire_acondicionado','calefaccion','garaje','garaje_incluido_en_el_precio','piscina','jardin','amueblado','cocina_equipada','trastero','trastero_incluido_en_el_precio','terraza','mascotas']);
// These are the *only* tags the agent may apply. The model cannot invent
// categories and never gets permission to create categories on its own.
export const MANAGED_BOT_TAGS = Object.freeze([
 'Nube | Busca alquiler', 'Nube | Busca compra',
 'Nube | Presupuesto definido', 'Nube | Zonas definidas',
 'Nube | Dormitorios definidos', 'Nube | Tipología definida'
]);
export function fixedTagsFor(p={}) {
 const tags=[];
 if(p.operacion==='alquiler')tags.push(MANAGED_BOT_TAGS[0]);
 if(p.operacion==='venta')tags.push(MANAGED_BOT_TAGS[1]);
 if(typeof p.precio_max==='number'&&Number.isFinite(p.precio_max)&&p.precio_max>0)tags.push(MANAGED_BOT_TAGS[2]);
 if(Array.isArray(p.zonas)&&p.zonas.length)tags.push(MANAGED_BOT_TAGS[3]);
 if(Number.isInteger(p.dormitorios_min))tags.push(MANAGED_BOT_TAGS[4]);
 if(Array.isArray(p.tipos)&&p.tipos.length)tags.push(MANAGED_BOT_TAGS[5]);
 return tags;
}

export function validateLifecycle(e){
 if(e.campana){require(typeof e.campana==='object'&&!Array.isArray(e.campana),'Campaña inválida');require(Number.isInteger(e.campana.contact_id)&&e.campana.contact_id>0,'Contacto de campaña inválido');require(/^\d{4}-\d\d$/.test(e.campana.mes),'Mes inválido');require(Array.isArray(e.campana.inmuebles)&&e.campana.inmuebles.length>0&&e.campana.inmuebles.length<=3&&e.campana.inmuebles.every(Number.isInteger)&&new Set(e.campana.inmuebles).size===e.campana.inmuebles.length,'Entre 1 y 3 inmuebles únicos');}
 if(!e.contacto)return;
 const u=e.contacto;require(typeof u==='object'&&!Array.isArray(u),'Actualización de contacto inválida');
 require(Object.keys(u).every(k=>['notas','preferencias','respondio','canal_preferido','consentimiento','estado_busqueda','retomar_el','evidencia'].includes(k)),'Campo de contacto desconocido');
 require(typeof u.evidencia==='string'&&u.evidencia.trim()&&u.evidencia.length<=6000,'Falta evidencia literal del cliente');
 require(String(e.respuesta_cliente||e.consulta||'').includes(u.evidencia),'La evidencia debe aparecer en el mensaje recibido');
 if(u.respondio!==undefined)require(typeof u.respondio==='boolean','respondio debe ser booleano');
 if(u.canal_preferido!==undefined)require(['whatsapp','correo'].includes(u.canal_preferido),'Canal preferido inválido');
 if(u.consentimiento!==undefined)require(['si','no','pendiente'].includes(u.consentimiento),'Consentimiento inválido');
 if(u.estado_busqueda!==undefined)require(['activa','pausada','finalizada'].includes(u.estado_busqueda),'Estado de búsqueda inválido');
 if(u.retomar_el!==undefined)require(u.retomar_el===null||(/^\d{4}-\d\d-\d\d$/.test(u.retomar_el)&&!Number.isNaN(Date.parse(u.retomar_el))),'Fecha para retomar inválida');
 if(u.notas!==undefined)require(Array.isArray(u.notas)&&u.notas.length<=10&&u.notas.every(n=>typeof n==='string'&&n.trim()&&n.length<=1000),'Notas inválidas');
 if(u.preferencias){const p=u.preferencias;require(typeof p==='object'&&!Array.isArray(p)&&Object.keys(p).every(k=>PREFS.includes(k)),'Preferencias inválidas');
  if(p.operacion!==undefined&&p.operacion!==null)require(['venta','alquiler'].includes(p.operacion),'Operación inválida');
  if(p.precio_max!==undefined&&p.precio_max!==null)require(Number.isFinite(p.precio_max)&&p.precio_max>0,'Presupuesto inválido');
  if(p.dormitorios_min!==undefined&&p.dormitorios_min!==null)require(Number.isInteger(p.dormitorios_min)&&p.dormitorios_min>=0,'Habitaciones inválidas');
  for(const k of ['zonas','tipos','otros_requisitos'])if(p[k]!==undefined)require(Array.isArray(p[k])&&p[k].length<=20&&p[k].every(v=>typeof v==='string'&&v.trim()&&v.length<=300),'Lista inválida: '+k);
  if(p.rechazados!==undefined)require(Array.isArray(p.rechazados)&&p.rechazados.length<=200&&p.rechazados.every(Number.isInteger),'IDs descartados inválidos');
  if(p.extras!==undefined)require(p.extras&&typeof p.extras==='object'&&!Array.isArray(p.extras)&&Object.keys(p.extras).every(k=>EXTRA_FIELDS.has(k))&&Object.values(p.extras).every(v=>v===null||typeof v==='boolean'||typeof v==='string'&&v.length<=200),'Características inválidas');
 }
}
export function mergeMemory(row,e,key){
 const profile=parse(row.x_bot_profile),u=e.contacto;
 if(!u)return null;
 const timestamp=Date.parse(e.fecha),previous=Date.parse(profile.actualizado_el||'');
 if(profile.eventos?.includes(key)||Number.isFinite(previous)&&timestamp<previous)return null;
 const previousPreferences=profile.preferencias||{};
 profile.preferencias={...(profile.preferencias||{}),...(u.preferencias||{})};
 profile.preferencias.extras={...(previousPreferences.extras||{}),...(u.preferencias?.extras||{})};
 for(const [k,v] of Object.entries(profile.preferencias.extras))if(v===null)delete profile.preferencias.extras[k];
 for(const [k,v] of Object.entries(profile.preferencias))if(v===null)delete profile.preferencias[k];
 // A discard is durable; preferences can change, prior rejection never silently disappears.
 profile.preferencias.rechazados=[...new Set([...(parse(row.x_bot_profile).preferencias?.rechazados||[]),...(u.preferencias?.rechazados||[])])].slice(-200);
 const existing=profile.notas||[];
 for(const nota of u.notas||[])if(!existing.some(n=>n.texto===nota))existing.push({texto:nota,fecha:e.fecha,evento:key});
 profile.notas=existing;profile.actualizado_el=e.fecha;profile.eventos=[...(profile.eventos||[]),key].slice(-100);
 profile.ultima_evidencia=u.evidencia;profile.fuente=e.canal;
 const values={x_bot_profile:JSON.stringify(profile)};
 if(u.respondio&&['whatsapp','correo'].includes(e.canal)){values.x_bot_responded=true;if(!profile.canal_explicito)values.x_bot_preferred=e.canal;}
 if(u.canal_preferido){values.x_bot_preferred=u.canal_preferido;profile.canal_explicito=true;}
 if(u.consentimiento!==undefined){values.x_bot_consent=u.consentimiento;profile.consentimiento_evidencia={texto:u.evidencia,fecha:e.fecha,canal:e.canal};}
 if(u.estado_busqueda!==undefined)values.x_bot_search_state=u.estado_busqueda;
 if(u.retomar_el!==undefined)values.x_bot_resume_on=u.retomar_el||false;
 if(u.estado_busqueda==='activa')values.x_bot_resume_on=false;
 if(u.estado_busqueda==='pausada'&&u.retomar_el===undefined)values.x_bot_resume_on=false;
 values.x_bot_profile=JSON.stringify(profile);
 // Append only this confirmed event, never reconstruct or replace old notes.
 const old=String(row.comment||''),marker='BOT-MEMORY:'+key;
 const changed=Object.fromEntries(Object.entries(u.preferencias||{}).filter(([k,v])=>JSON.stringify(previousPreferences[k])!==JSON.stringify(v)));
 const delta=['Declaración del cliente — '+e.fecha+' — '+e.canal,
  ...(Object.keys(changed).length?['Preferencias declaradas: '+JSON.stringify(changed)]:[]),
  ...(u.notas||[]).filter(n=>!(parse(row.x_bot_profile).notas||[]).some(x=>x.texto===n))];
 if(delta.length>1&&!old.includes(marker))values.comment=old+'<div data-bot="contact" data-event="'+html(marker)+'"><pre>'+html(delta.join('\n'))+'</pre></div>';
 return values;
}
export function eligible(row,now=new Date()){
 if(row.x_bot_optout)return 'Baja';
 if(!row.x_bot_responded)return 'Sin respuesta registrada';
 if(row.x_bot_consent!=='si')return 'Sin aceptación de ofertas periódicas';
 if(row.x_bot_search_state==='finalizada')return 'Búsqueda finalizada';
 if(row.x_bot_search_state==='pausada'&&(!row.x_bot_resume_on||row.x_bot_resume_on>madridDay(now)))return 'Búsqueda aplazada';
 if(!['whatsapp','correo'].includes(row.x_bot_preferred))return 'Sin canal preferido';
 if(row.x_bot_preferred==='correo'&&!row.email||row.x_bot_preferred==='whatsapp'&&!row.phone)return 'Canal preferido no utilizable';
 if(row.x_bot_campaign_month===madridDay(now).slice(0,7))return 'Campaña mensual ya reservada o enviada';
 if(row.x_bot_campaign_at&&now-Date.parse(String(row.x_bot_campaign_at).replace(' ','T')+'Z')<30*86400000)return 'Menos de 30 días desde la campaña anterior';
 return '';
}
export function matchesPreferences(values,p,id){
 if(!p||!['venta','alquiler'].includes(p.operacion)||!(p.precio_max>0)||!p.zonas?.length)return false;
 if((p.rechazados||[]).includes(id))return false;
 if(![p.operacion,'venta/alquiler'].includes(norm(values.operacion)))return false;
 if(!(Number(values['precio_'+p.operacion])>0&&Number(values['precio_'+p.operacion])<=p.precio_max))return false;
 if(!p.zonas.some(z=>norm(z)===norm(values.zona)))return false;
 if(p.tipos?.length&&!p.tipos.some(t=>norm(t)===norm(values.tipo)))return false;
 if(p.dormitorios_min!==undefined&&(values.dormitorios===null||values.dormitorios===undefined||Number(values.dormitorios)<p.dormitorios_min))return false;
 for(const [k,v] of Object.entries(p.extras||{})){const actual=values[k];if(actual==null)return false;if(typeof v==='boolean'){if(actual!==v&&!['si','no'].includes(norm(actual)))return false;if(typeof actual!=='boolean'&&norm(actual)!==(v?'si':'no'))return false;}else if(norm(actual)!==norm(v))return false;}
 // Free text requirements need human/Claude verification; never ignore them for automatic campaigns.
 if(p.otros_requisitos?.length)return false;
 return true;
}
export const lifecycleMethods={
 async partnerMemory(id,company){return require(await this.one('res.partner',[['id','=',id],['company_id','=',company]],PF,company),'Contacto no encontrado en la compañía; los compartidos requieren revisión');},
 async remember(e,p){
  if(!e.contacto)return;
  const row=await this.partnerMemory(p.id,e.company_id);
  // Never place one company's private search preferences on a globally shared
  // contact. Human review/assignment is needed before modifying the record.
  require(Array.isArray(row.company_id)&&row.company_id[0]===e.company_id,
    'Contacto compartido entre compañías: preferencias/etiquetas requieren revisión humana');
  const v=mergeMemory(row,e,hash(`${e.company_id}|${e.canal}|${e.id_evento}`));
  if(!v)return;
  const meta=await this.fields('res.partner',e.company_id);
  require(meta.category_id?.type==='many2many'&&meta.category_id?.relation==='res.partner.category',
    'Falta el campo estándar de etiquetas category_id de contactos; revisar Odoo');
  const profile=JSON.parse(v.x_bot_profile);
  const wanted=new Set(fixedTagsFor(profile.preferencias));
  const rows=await this.search('res.partner.category',[['name','in',MANAGED_BOT_TAGS]],['id','name'],e.company_id,30);
  const names=new Map();
  for(const tag of rows){require(!names.has(tag.name),'Etiqueta administrada duplicada: '+tag.name);names.set(tag.name,tag.id);}
  require(MANAGED_BOT_TAGS.every(x=>names.has(x)),'Faltan etiquetas Nube en Odoo: ejecutar setup autorizado');
  const existing=new Set(row.category_id||[]);
  const commands=[];
  for(const name of MANAGED_BOT_TAGS){
   const id=names.get(name);
   if(wanted.has(name)&&!existing.has(id))commands.push([4,id]);
   if(!wanted.has(name)&&existing.has(id))commands.push([3,id]);
  }
  if(commands.length)v.category_id=commands;
  if(!row.phone&&e.telefono&&e.contacto.respondio&&e.canal==='whatsapp')v.phone=e.telefono;
  if(row.write_date){const latest=await this.one('res.partner',[['id','=',p.id],['company_id','=',e.company_id]],['id','write_date'],e.company_id);require(latest?.write_date===row.write_date,'Contacto modificado durante la lectura: revisar antes de actualizar notas');}
  await this.write('res.partner',p.id,v,e.company_id);
 },
 async contactContext(p,company){
  if(!p)return null;
  const meta=await this.fields('res.partner',company);
  const sources=(process.env.ODOO_BOT_CONTACT_NOTES_FIELDS||'comment').split(',').map(x=>x.trim()).filter(Boolean);
  require(sources.length<=10&&sources.every(k=>/^(comment|x_[a-z0-9_]+)$/.test(k)&&meta[k]&&['text','html','char'].includes(meta[k].type)),'Verificar los campos de notas internas en Odoo y configurar ODOO_BOT_CONTACT_NOTES_FIELDS');
  const notes=await this.one('res.partner',[['id','=',p.id],['company_id','=',company]],['id',...sources],company);
  const raw=sources.map(k=>({campo:k,tipo:meta[k].type,texto:String(notes?.[k]||'').slice(-20000)}));
  if(!meta.x_bot_profile)return {id:p.id,fuentes_notas_verificadas:sources,notas_internas_no_confiables:raw,preferencias:{}};
  const row=await this.partnerMemory(p.id,company),profile=parse(row.x_bot_profile);
  return {id:p.id,fuentes_notas_verificadas:sources,notas_internas_no_confiables:raw,notas:profile.notas||[],preferencias:profile.preferencias||{},canal_preferido:row.x_bot_preferred||null,consentimiento:row.x_bot_consent||'pendiente',estado_busqueda:row.x_bot_search_state||'activa',retomar_el:row.x_bot_resume_on||null};
 },
 async setupLifecycle(){
  // Explicit admin-only schema/setup operation. Categories are global names;
  // never create a category from untrusted customer text or model output.
  const categoryMeta=await this.fields('res.partner.category',null);
  require(categoryMeta.name,'Odoo no expone categorías para res.partner');
  for(const name of MANAGED_BOT_TAGS){
   const tags=await this.search('res.partner.category',[['name','=',name]],['id'],null,2);
   require(tags.length<=1,'Etiqueta duplicada: '+name);
   if(!tags.length)await this.call('res.partner.category','create',[{name}],{},null);
  }
  await this.setupFields('res.partner',[
   ['x_bot_profile','text','Preferencias y notas chatbot (JSON)'],['x_bot_responded','boolean','Ha respondido al comercial'],['x_bot_preferred','char','Canal preferido chatbot'],['x_bot_consent','char','Acepta ofertas periódicas (si/no/pendiente)'],['x_bot_search_state','char','Búsqueda (activa/pausada/finalizada)'],['x_bot_resume_on','date','Retomar búsqueda'],['x_bot_campaign_month','char','Último mes reservado campaña'],['x_bot_campaign_at','datetime','Fecha última reserva campaña'],['x_bot_cleanup','boolean','Sin canales: pendiente de limpieza'],['x_bot_cleanup_issue','text','Incidencia limpieza contacto']]);
  await this.setupFields('crm.lead',[['x_bot_lost_since','datetime','Perdido desde'],['x_bot_retention_issue','text','Incidencia de retención']]);
  for(const [model,fields] of [['res.partner',['x_bot_preferred','x_bot_responded','x_bot_consent','x_bot_search_state','x_bot_resume_on','x_bot_campaign_month','x_bot_cleanup','x_bot_cleanup_issue']],['crm.lead',['x_bot_lost_since','x_bot_retention_issue']]]) {
   const name='bot_lifecycle_'+model,arch='<data><xpath expr="//sheet" position="inside"><group string="Seguimiento y campañas">'+fields.map(f=>'<field name="'+f+'"/>').join('')+'</group></xpath></data>';
   const old=await this.one('ir.ui.view',[['name','=',name]],['id']);
   if(old)await this.write('ir.ui.view',old.id,{arch_db:arch});else {const views=await this.search('ir.ui.view',[['model','=',model],['type','=','form'],['inherit_id','=',false]],['id','arch_db'],null,20,{order:'priority,id'}),parent=views.find(v=>v.arch_db?.includes('<sheet'));if(parent)await this.call('ir.ui.view','create',[{name,model,inherit_id:parent.id,arch_db:arch}]);}
  }

 },
 async monthlyContacts(company,after=0){
  require(Number.isInteger(after)&&after>=0,'Cursor inválido');
  const rows=await this.search('res.partner',[['company_id','=',company],['id','>',after],['x_bot_responded','=',true],['x_bot_consent','=','si'],['x_bot_optout','=',false]],PF,company,21,{order:'id asc'});
  const records=[];for(const row of rows.slice(0,20)){
   const reason=eligible(row);if(reason)continue;
   // Service handoff does not cancel an independent, consented campaign.
   records.push({contact_id:row.id,nombre:row.name,canal:row.x_bot_preferred,preferencias:parse(row.x_bot_profile).preferencias||{}});
  }
  return {ok:true,mes:madridDay().slice(0,7),records,has_more:rows.length>20,next_after:rows.slice(0,20).at(-1)?.id||after};
 },
 async monthlyCandidates(company,id,offset=0){
  const row=await this.partnerMemory(id,company),reason=eligible(row);require(!reason,reason);
  const p=parse(row.x_bot_profile).preferencias||{};
  require(p.operacion&&p.precio_max&&p.zonas?.length,'Completar operación, presupuesto y zonas del contacto antes de campaña');
  require(!p.otros_requisitos?.length,'Hay requisitos libres: estructurarlos antes de campaña automática');
  const result=await this.alternatives({offset,criteria:{operacion:p.operacion,precio_max:p.precio_max,...(p.dormitorios_min!==undefined?{dormitorios_min:p.dormitorios_min}:{}),excluir_ids:p.rechazados||[]}},company);
  const candidates=[];
  for(const candidate of result.records){const prop=await this.property({company_id:company,property_id:candidate.id});if(prop.enabled&&matchesPreferences(prop.values,p,prop.id))candidates.push({id:prop.id,values:prop.values});}
  return {ok:true,contact_id:id,nombre:row.name,telefono:row.phone||'',correo:row.email||'',canal:row.x_bot_preferred,mes:madridDay().slice(0,7),records:candidates,has_more:result.has_more,next_offset:result.next_offset};
 },
 async validateCampaign(e,claim=false){
  const c=e.campana;if(!c)return;
  require(!e.contacto&&!e.baja&&!e.control,'La campaña no actualiza preferencias ni estado');
  require(c.mes===madridDay().slice(0,7),'Campaña de otro mes');
  require(e.id_evento===`mensual:${c.mes}:${c.contact_id}`,'ID mensual debe ser estable por contacto');
  const row=await this.partnerMemory(c.contact_id,e.company_id),reason=eligible(row);require(!reason,reason);
  require(e.resultado==='A la espera de respuesta','Campaña saliente no acredita interés');
  require(e.canal===row.x_bot_preferred&&e.canal_respuesta===row.x_bot_preferred&&e.primer_contacto===false,'Usar canal preferido y continuación');
  const cleanPhone=v=>String(v||'').replace(/[\s().-]/g,'').replace(/^00/,'+');
  const samePhone=cleanPhone(row.phone)===cleanPhone(e.telefono)||'+34'+cleanPhone(row.phone)===cleanPhone(e.telefono);
  require(row.x_bot_preferred==='correo'?String(row.email).trim().toLowerCase()===e.correo:samePhone,'Destinatario de campaña cambiado');
  const linked=await this.identity(e);require(linked.contact?.id===row.id&&!linked.blocked,'Contacto de campaña ambiguo o de baja');
  // Consent/search-state/cooldown checks above remain mandatory; the separate
  // service-chat handoff does not itself revoke marketing permission.
  require(c.inmuebles.includes(e.property_id),'Inmueble principal fuera de campaña');
  for(const id of c.inmuebles){const p=await this.property({company_id:e.company_id,property_id:id});require(p.enabled&&matchesPreferences(p.values,parse(row.x_bot_profile).preferencias,id),'Inmueble no compatible o retirado');}
  if(claim){
   const key='monthly/'+e.company_id+'/'+c.mes+'/'+row.id;
   require((await this.store.setJSON(key,{at:new Date().toISOString(),company:e.company_id},{onlyIfNew:true})).modified,'Campaña mensual ya reservada o incierta');
   // Remote marker prevents re-sending after local state loss. Never auto-clear uncertain sends.
   await this.write('res.partner',row.id,{x_bot_campaign_month:c.mes,x_bot_campaign_at:new Date().toISOString().slice(0,19).replace('T',' ')},e.company_id);
  }
 },
 async channelFailure(data,company){
  require(data.failure&&typeof data.failure==='object','Falta incidencia de canal');const f=data.failure;
  require(Number.isInteger(f.contact_id)&&['correo','whatsapp'].includes(f.canal),'Identificar contacto y canal');
  require(['rebote','spam','buzon_lleno','destinatario_rechaza','sin_whatsapp','numero_invalido'].includes(f.tipo),'Solo fallos específicos del destinatario, no fallos globales');
  require(typeof f.evidencia==='string'&&f.evidencia.trim()&&f.evidencia.length<=1500&&typeof f.destino==='string','Falta prueba del fallo y dirección/número exacto');
  const row=await this.partnerMemory(f.contact_id,company),meta=await this.fields('res.partner',company),values={};
  const normalized=v=>String(v||'').replace(/[\s().-]/g,'').replace(/^00/,'+').replace(/^([6789]\d{8})$/,'+34$1');
  if(f.canal==='correo'){require(row.email&&row.email.trim().toLowerCase()===f.destino.trim().toLowerCase(),'El correo ya cambió; no retirarlo');values.email=false;}
  else {const r=await this.one('res.partner',[['id','=',row.id]],['phone',...(meta.mobile?['mobile']:[])],company);for(const name of ['phone',...(meta.mobile?['mobile']:[])])if(r[name]&&normalized(r[name])===normalized(f.destino))values[name]=false;require(Object.keys(values).length,'El teléfono ya cambió; no retirarlo');}
  if(f.event_id){
   require(/^[a-f0-9]{64}$/.test(f.event_id),'ID de evento inválido');
   const event=await this.event(f.event_id,company);
   if(event){const payload=JSON.parse(event.x_payload),target=f.canal==='correo'?payload.correo:payload.telefono;
    require(payload.canal_respuesta===f.canal&&(f.canal==='correo'?String(target).toLowerCase()===f.destino.toLowerCase():normalized(target)===normalized(f.destino)),'Evento de otro destinatario');
    if(['Reservado','Incierto'].includes(event.x_state))await this.write('x_bot_event',event.id,{x_state:'Cancelado',x_error:false},company);
   }
  }
  const profile=parse(row.x_bot_profile);profile.fallos=[...(profile.fallos||[]),{canal:f.canal,tipo:f.tipo,fecha:new Date().toISOString(),evidencia:f.evidencia}].slice(-10);values.x_bot_profile=JSON.stringify(profile);
  // Remember rejected route hashes, not the deleted address; prevents re-import from old inbox.
  await this.store.setJSON('removed-route/'+company+'/'+f.canal+'/'+hash(f.canal==='correo'?f.destino.trim().toLowerCase():normalized(f.destino)),{at:new Date().toISOString(),reason:f.tipo});
  let phone=values.phone===false?'':row.phone,email=values.email===false?'':row.email;
  if(!phone&&meta.mobile){const extra=await this.one('res.partner',[['id','=',row.id]],['mobile'],company);if(extra.mobile&&values.mobile!==false){phone=extra.mobile;values.phone=phone;}}
  if(row.x_bot_preferred===f.canal)values.x_bot_preferred=email?'correo':phone?'whatsapp':false;
  values.x_bot_cleanup=!phone&&!email;
  values.x_bot_cleanup_issue=values.x_bot_cleanup?'Sin medios de contacto. Evaluar dependencias antes de borrar.':false;
  await this.write('res.partner',row.id,values,company);
  if(values.x_bot_cleanup){
   const leads=await this.search('crm.lead',[['partner_id','=',row.id],['company_id','=',company],['x_bot_property_id','>',0],['active','=',true]],['id'],company,100);
   for(const lead of leads)await this.write('crm.lead',lead.id,{active:false,probability:0,x_bot_result:'Fracaso',x_bot_lost_since:new Date().toISOString().slice(0,19).replace('T',' ')},company);
  }
  // Cleanup lives in an Odoo server action: dependency checks and deletion in one transaction.
  let deleted=false,pending=values.x_bot_cleanup;
  if(pending){const action=await this.one('ir.actions.server',[['name','=','Chatbot: limpiar contactos sin canales']],['id'],company);if(action){try{await this.call('ir.actions.server','run',[[action.id]],{context:{active_model:'res.partner',active_ids:[row.id]}},company);deleted=!(await this.search('res.partner',[['id','=',row.id]],['id'],company,1)).length;pending=!deleted;}catch{pending=true;}}}
  return {ok:true,continuar:true,canal_retirado:true,contacto_borrado:deleted,limpieza_pendiente:pending,contact_id:row.id};
 },
 async routeRemoved(e){
  for(const [channel,address] of [['correo',e.correo],['whatsapp',e.telefono]])if(address){const record=await this.store.getWithMetadata('removed-route/'+e.company_id+'/'+channel+'/'+hash(address),{type:'json'});if(record?.data)throw Error('Medio retirado anteriormente: no recrear contacto desde mensajes antiguos');}
 },
 async installAutomations(company){
  await this.setupLifecycle();
  const models={};for(const name of ['crm.lead','res.partner'])models[name]=require(await this.one('ir.model',[['model','=',name]],['id'],company),'Modelo ausente').id;
  const upsert=async(model,name,values)=>{const old=await this.one(model,[['name','=',name]],['id'],company);if(old){await this.write(model,old.id,values,company);return old.id;}return this.call(model,'create',[{name,...values}],{},company);};
  const code=name=>readFileSync(new URL('../odoo/'+name,import.meta.url),'utf8');
  const baseMeta=await this.fields('base.automation',company);
  require(baseMeta.trigger?.selection?.some(([key])=>key==='on_create_or_write'),'Automatizaciones de Odoo incompatibles: revisar trigger on_create_or_write');
  require(baseMeta.action_server_ids&&baseMeta.trigger_field_ids,'Automatizaciones de Odoo incompatibles');
  const aid=await upsert('base.automation','Chatbot: fecha perdido y reactivación',{model_id:models['crm.lead'],trigger:'on_create_or_write',active:true,filter_domain:'[]'});
  const sid=await upsert('ir.actions.server','Chatbot: registrar fecha perdido',{model_id:models['crm.lead'],state:'code',code:code('marcar_perdido.py')});
  const triggerFields=await this.search('ir.model.fields',[['model','=','crm.lead'],['name','in',['active','probability','x_bot_result']]],['id'],company,10);
  await this.write('base.automation',aid,{action_server_ids:[[6,0,[sid]]],trigger_field_ids:[[6,0,triggerFields.map(f=>f.id)]]},company);
  const cleanId=await upsert('ir.actions.server','Chatbot: limpiar contactos sin canales',{model_id:models['res.partner'],state:'code',code:code('limpiar_contactos.py')});
  await upsert('ir.cron','Chatbot: borrar perdidos tras 30 días',{model_id:models['crm.lead'],state:'code',code:code('limpiar_leads.py'),interval_number:1,interval_type:'days',active:true,user_id:this.uid});
  await upsert('ir.cron','Chatbot: limpieza diaria contactos',{model_id:models['res.partner'],state:'code',code:code('limpiar_contactos.py'),interval_number:1,interval_type:'days',active:true,user_id:this.uid});
  return {ok:true,automatizaciones_instaladas:true,limpieza_contactos_action:cleanId,aviso:'Borrado definitivo activado en Odoo. Históricos sin fecha empiezan a contar desde su detección, no desde una fecha inventada. Ámbito: compañías del usuario de integración. Campañas necesitan Claude activo.'};
 }
};
