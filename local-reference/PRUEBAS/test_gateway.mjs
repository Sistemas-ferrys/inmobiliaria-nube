import test from 'node:test';
import {mkdtemp,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {SQLiteStore} from '../engine/local-store.mjs';
import assert from 'node:assert/strict';
import {makeHandler,eventKey,validateEvent,checkMessage} from '../engine/bot.mjs';

Object.assign(process.env,{ODOO_URL:'https://odoo.test',ODOO_DB:'test',ODOO_LOGIN:'integration',ODOO_API_KEY:'fake',MONITOR_SECRET:'operator',BOT_ADMIN_SECRET:'admin',ODOO_BOT_PROPERTY_MODEL:'x_property',ODOO_BOT_FIELDS:JSON.stringify({referencia:'x_ref',precio:'x_price',disponibilidad:'x_available',enlace_idealista:'x_url'}),ODOO_BOT_PROCESS_FROM:'2020-01-01T00:00:00Z',ASANA_TOKEN:'fake',ASANA_ASSIGNEE_ID:'10',ASANA_ARMANDO_ID:'11',ASANA_PROJECT_ID:'12'});
class MemoryStore {
 constructor(){this.map=new Map();this.counter=0;}
 async getWithMetadata(key){const r=this.map.get(key);return r?structuredClone(r):null;}
 async setJSON(key,data,opts={}){
  const old=this.map.get(key);
  if(opts.onlyIfNew&&old||opts.onlyIfMatch&&old?.etag!==opts.onlyIfMatch)return {modified:false};
  const etag='v'+(++this.counter);this.map.set(key,{data:structuredClone(data),etag});return {modified:true,etag};
 }
 async delete(key){this.map.delete(key);}
}
function match(row,domain){
 let i=0;
 const read=()=>{
  const term=domain[i++];
  if(term==='|'){const a=read(),b=read();return a||b;}
  if(term==='&'){const a=read(),b=read();return a&&b;}
  const [name,op,val]=term,actual=Array.isArray(row[name])?row[name][0]:(row[name]??false);
  if(op==='=')return actual===val;
  if(op==='!=')return actual!==val;
  if(op==='in')return val.includes(actual);
  if(op==='=ilike')return String(actual).toLowerCase()===String(val).toLowerCase();
  if(op==='ilike')return new RegExp(String(val).split('%').map(x=>x.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('.*'),'i').test(String(actual));
  if(op==='=like')return String(actual).startsWith(val.replace('%',''));
  throw Error('Unsupported test operator '+op);
 };
 let result=true;while(i<domain.length){const v=read();result=result&&v;}return result;
}
function rig(options={}){
 let next=100,taskN=0,storyN=0;
 const store=options.store||new MemoryStore(),calls=[],tasks=new Map(),stories=new Map(),fail={};
 const db={x_property:[{id:5,company_id:[24,'Empresa'],active:true,x_ref:'REF',x_price:700,x_available:'Disponible',x_url:'https://www.idealista.com/inmueble/123/'}],
  'res.partner':[],'res.partner.category':[],'crm.lead':[],x_bot_event:[],
  'res.company':[{id:24,name:'Empresa'},{id:25,name:'Otra'}],
  'ir.model':[{id:1,model:'x_property',name:'Propiedades'},{id:2,model:'crm.lead'},{id:3,model:'res.partner'},{id:4,model:'x_bot_event'}],
  'ir.model.fields':[],'ir.model.data':[{id:11,module:'sales_team',name:'group_sale_salesman',res_id:9}],'ir.model.access':[],'ir.rule':[],'ir.ui.view':[]};
 const meta={x_property:{id:{type:'integer'},company_id:{type:'many2one'},active:{type:'boolean'},x_ref:{type:'char'},x_price:{type:'float'},x_available:{type:'selection',selection:[['Disponible','Disponible'],['retirado','Retirado']]},x_url:{type:'char'}},
  'crm.lead':Object.fromEntries(['id','name','description','partner_id','company_id'].map(n=>[n,{type:['partner_id','company_id'].includes(n)?'many2one':'char'}])),
  'res.partner':{comment:{type:'html'},...Object.fromEntries(['id','name','email','phone','mobile','company_id'].map(n=>[n,{type:'char'}])),category_id:{type:'many2many',relation:'res.partner.category'}}, 'res.partner.category':{id:{type:'integer'},name:{type:'char'}},x_bot_event:{id:{type:'integer'},create_date:{type:'datetime'}}};
 const response=data=>({ok:true,json:async()=>data});
 const fetcher=async(url,opts)=>{
  calls.push(url);
  if(url.startsWith('https://app.asana.com/')){
   const path=new URL(url).pathname.replace('/api/1.0',''),method=opts.method||'GET',data=opts.body?JSON.parse(opts.body).data:null;
   if(path==='/tasks'&&method==='POST'){
    if(fail.taskBefore){fail.taskBefore=false;throw Error('Task request did not arrive');}
    const gid=String(1000+(++taskN));tasks.set(gid,{gid,...data});
    if(fail.taskPost){fail.taskPost=false;throw Error('Task POST reply lost');}
    return response({data:{gid}});
   }
   if(path==='/tasks')return response({data:[...tasks.values()]});
   const m=path.match(/^\/tasks\/(\d+)(\/stories)?$/);
   if(m?.[2]){
    const a=stories.get(m[1])||[];
    if(method==='POST'){
     const story={gid:String(2000+(++storyN)),text:data.html_text,...data};a.push(story);stories.set(m[1],a);
     if(fail.storyPost){fail.storyPost=false;throw Error('Story POST reply lost');}
     return response({data:story});
    }
    return response({data:a});
   }
   if(m){const t=tasks.get(m[1]);if(!t)return {ok:false,json:async()=>({errors:[]})};if(method==='PUT')Object.assign(t,data);return response({data:t});}
   if(path.startsWith('/projects/')||path.startsWith('/users/'))return response({data:{gid:'10'}});
   throw Error('Unexpected Asana call '+url);
  }
  const p=JSON.parse(opts.body).params;
  if(p.service==='common')return response({result:7});
  const [,,,model,method,args,kw]=p.args;
  if(model==='res.users')return response({result:[{company_ids:[24,25]}]});
  if(method==='fields_get')return response({result:meta[model]||{}});
  if(method==='check_access_rights')return response({result:!fail.permissions});
  if(method==='search_read'){
   let rows=(db[model]||[]).filter(r=>match(r,args[0]));
   const allowed=kw.context.allowed_company_ids;
   if(['x_property','res.partner','crm.lead'].includes(model))rows=rows.filter(r=>!r.company_id||allowed.includes(r.company_id[0]));
   rows=rows.slice(kw.offset||0,(kw.offset||0)+(kw.limit||100));
   return response({result:rows.map(r=>Object.fromEntries(kw.fields.map(f=>[f,r[f]??false])))});
  }
  if(method==='create'){
   if(model==='res.partner'&&fail.contactBefore){fail.contactBefore=false;throw Error('Contact request outcome unknown');}
   const v=args[0],id=next++,copy={...v,id,create_date:'2025-01-01 00:00:00'};
   for(const f of ['partner_id','company_id','x_company_id','x_lead_id'])if(typeof copy[f]==='number')copy[f]=[copy[f],'Related'];
   db[model]??=[];db[model].push(copy);
   if(model==='ir.model.fields'){
    const target=db['ir.model'].find(r=>r.id===v.model_id).model;
    meta[target]??={};meta[target][v.name]={type:v.ttype,relation:v.relation};
   }
   if(model==='x_bot_event'&&fail.eventCreate){fail.eventCreate=false;throw Error('Event create reply lost');}
   return response({result:id});
  }
  if(method==='write'){
   if(model==='crm.lead'&&args[1].x_bot_asana_id&&fail.taskWrite){fail.taskWrite=false;throw Error('Task ID persistence failed');}
   for(const id of args[0]){
    const record=db[model].find(r=>r.id===id);
    const v={...args[1]};
    if(model==='res.partner'&&Array.isArray(v.category_id)){
     const ids=new Set(record.category_id||[]);
     for(const cmd of v.category_id){if(cmd[0]===4)ids.add(cmd[1]);else if(cmd[0]===3)ids.delete(cmd[1]);}
     v.category_id=[...ids];
    }
    Object.assign(record,v);
   }return response({result:true});
  }
  throw Error('Unexpected Odoo '+model+' '+method);
 };
 const handle=makeHandler({store,fetcher});
 const raw=(action,values={},admin=false)=>handle({httpMethod:'POST',body:JSON.stringify({action,secret:admin?'admin':'operator',...values})});
 const post=async(action,values={},admin=false)=>{const r=await raw(action,values,admin);assert.equal(r.statusCode,200,r.body);const data=JSON.parse(r.body);assert.equal(data.ok,true);return data;};
 const base={id_evento:'message-1',canal:'idealista',canal_respuesta:'whatsapp',company_id:24,telefono:'+34600111222',nombre:'Prueba',referencia:'REF',consulta:'¿Precio?',mensaje_enviado:'El precio es 700',resultado:'A la espera de respuesta',fecha:'2025-01-01T10:00:00.000Z'};
 return {db,meta,store,tasks,stories,calls,fail,raw,post,base,async ready(){await post('setup',{},true);await post('configure_policy',{company_id:24,policy:{perfil:{nombre:'Comercial de prueba',empresa:'Prueba',cargo:'Comercial',tono:'Profesional'},temas_prohibidos:[],frases_prohibidas:[],campos_prohibidos:[]}},true);await post('enable',{event:base},true);}};
}

test('autenticación y separación de credencial de administración',async()=>{
 const r=rig();assert.equal((await r.raw('setup')).statusCode,403);assert.equal(r.calls.length,0);
 await r.ready();const result=await r.post('diagnostic',{company_id:24});assert.equal(result.ready,true);
});
test('setup v2 idempotente y relación real con inmueble',async()=>{
 const r=rig();await r.ready();const n=r.db['ir.model.fields'].length;await r.post('setup',{},true);
 assert.equal(r.db['ir.model.fields'].length,n);assert.equal(r.db['ir.model.access'].length,1);assert.equal(r.meta['crm.lead'].x_bot_property_record_id.relation,'x_property');
});
test('reserva y confirmación no duplican evento ni historial',async()=>{
 const r=rig();await r.ready();const a=await r.post('reserve',{event:r.base});assert.equal(a.enviar,true);
 assert.equal((await r.post('reserve',{event:r.base})).enviar,false);
 await r.post('confirm',{id:a.id,company_id:24});await r.post('confirm',{id:a.id,company_id:24});
 assert.equal(r.db.x_bot_event.length,1);assert.equal(JSON.parse(r.db['crm.lead'][0].x_bot_thread).length,1);
});
test('dos portales no autorizan dos presentaciones, incluso primer_contacto false',async()=>{
 const r=rig();await r.ready();const a=await r.post('reserve',{event:r.base});await r.post('confirm',{id:a.id,company_id:24});
 const b=await r.post('reserve',{event:{...r.base,id_evento:'fotocasa-1',canal:'fotocasa',primer_contacto:false}});
 assert.equal(b.enviar,false);assert.equal(r.db['crm.lead'].length,1);
});
test('exclusión compartida bloquea dos reservas concurrentes',async()=>{
 const r=rig();await r.ready();const responses=await Promise.all([r.raw('reserve',{event:r.base}),r.raw('reserve',{event:{...r.base,id_evento:'other'}})]);
 assert.equal(responses.filter(x=>x.statusCode===200&&JSON.parse(x.body).enviar).length,1);assert.equal(r.db.x_bot_event.length,1);
});
test('respuesta WhatsApp posterior sí puede continuar la conversación',async()=>{
 const r=rig();await r.ready();const a=await r.post('reserve',{event:r.base});await r.post('confirm',{id:a.id,company_id:24});
 const b=await r.post('reserve',{event:{...r.base,id_evento:'wa-reply',canal:'whatsapp',primer_contacto:false,fecha:'2025-01-02T10:00:00Z'}});assert.equal(b.enviar,true);
});
test('registrar rechaza un texto sin confirmación de envío',async()=>{
 const r=rig();await r.ready();assert.equal((await r.raw('record',{event:r.base})).statusCode,400);assert.equal(r.db.x_bot_event.length,0);
});
test('la baja funciona sin inmueble y nunca modifica contactos de otra compañía',async()=>{
 const r=rig();await r.ready();r.db['res.partner'].push({id:51,name:'Empresa24',company_id:[24,'Empresa'],phone:'600 111 222'},{id:50,name:'Otra',company_id:[25,'Otra'],phone:'600 111 222'});
 await r.post('record',{event:{...r.base,referencia:'NO EXISTE',mensaje_enviado:'',baja:true}});
 assert.equal(r.db['res.partner'].find(p=>p.id===51).x_bot_optout,true);assert.equal(r.db['res.partner'].find(p=>p.id===50).x_bot_optout,undefined);assert.equal((await r.post('context',{event:r.base})).allowed,false);
});
test('teléfono formateado y móvil no duplican contacto, completa email vacío',async()=>{
 const r=rig();await r.ready();r.db['res.partner'].push({id:50,name:'Existente',company_id:[24,'Empresa'],phone:false,mobile:'600 111 222'});
 const a=await r.post('reserve',{event:{...r.base,correo:'a@example.com'}});assert.equal(a.enviar,true);assert.equal(r.db['res.partner'].length,1);assert.equal(r.db['res.partner'][0].email,'a@example.com');
});
test('contactos con correo y teléfono contradictorios se bloquean',async()=>{
 const r=rig();await r.ready();r.db['res.partner'].push({id:50,name:'A',phone:r.base.telefono},{id:51,name:'B',email:'b@example.com'});
 assert.equal((await r.raw('reserve',{event:{...r.base,correo:'b@example.com'}})).statusCode,400);
});
test('archivado, retirado o precio cambiado deshabilitan respuestas',async()=>{
 for(const change of [{active:false},{x_available:'retirado'},{x_price:800}]){
  const r=rig();await r.ready();Object.assign(r.db.x_property[0],change);const c=await r.post('context',{event:r.base});assert.equal(c.allowed,false);
 }
});
test('renovar revisión permite datos nuevos y etiquetas de selección',async()=>{
 const r=rig();await r.ready();r.db.x_property[0].x_price=900;await r.post('enable',{event:r.base},true);
 const c=await r.post('context',{event:r.base});assert.equal(c.allowed,true);assert.equal(c.property.values.precio,900);assert.equal(c.property.values.disponibilidad,'Disponible');
});
test('mensajes anteriores al inicio y fechas futuras se bloquean',async()=>{
 const r=rig();await r.ready();assert.equal((await r.raw('reserve',{event:{...r.base,fecha:'2019-01-01T00:00:00Z'}})).statusCode,400);
 assert.equal((await r.raw('reserve',{event:{...r.base,fecha:'2099-01-01T00:00:00Z'}})).statusCode,400);
});
test('una tarea por lead, con enlace, mensaje, seguidores y menciones',async()=>{
 const r=rig();await r.ready();const success={...r.base,resultado:'Exitoso',motivo_tarea:'Solicita visita'};
 const a=await r.post('reserve',{event:success});await r.post('confirm',{id:a.id,company_id:24});
 await r.post('record',{event:{...success,id_evento:'visit-2',mensaje_enviado:'',fecha:'2025-01-02T10:00:00Z'}});
 assert.equal(r.tasks.size,1);const t=[...r.tasks.values()][0];assert.match(t.notes,/idealista.com/);assert.match(t.notes,/BOT-LEAD/);assert.deepEqual(t.followers,['10','11']);
 assert.match([...r.stories.values()][0][0].html_text,/data-asana-gid="11"/);
});
test('Asana recupera POST incierto sin crear otra tarea',async()=>{
 const r=rig();await r.ready();r.fail.taskPost=true;
 const a=await r.post('record',{event:{...r.base,mensaje_enviado:'',resultado:'Exitoso',motivo_tarea:'Solicita visita'}});assert.equal(a.asana_pending,true);
 await r.post('sync',{id:a.id,company_id:24});assert.equal(r.tasks.size,1);assert.equal(r.db['crm.lead'][0].x_bot_asana_state,'Lista');
});
test('Asana recupera fallo al guardar ID y comentario incierto sin duplicar',async()=>{
 for(const flag of ['taskWrite','storyPost']){
  const r=rig();await r.ready();r.fail[flag]=true;
  const a=await r.post('record',{event:{...r.base,mensaje_enviado:'',resultado:'Exitoso',motivo_tarea:'Solicita visita'}});assert.equal(a.asana_pending,true);
  await r.post('sync',{id:a.id,company_id:24});assert.equal(r.tasks.size,1);assert.equal([...r.stories.values()][0].length,1);
 }
});
test('evento antiguo recuperado no rebaja estado ni sobrescribe notas humanas',async()=>{
 const r=rig();await r.ready();const a=await r.post('reserve',{event:r.base});await r.post('confirm',{id:a.id,company_id:24});
 r.db['crm.lead'][0].description+='<p>Nota manual</p>';
 await r.post('record',{event:{...r.base,id_evento:'visit',fecha:'2025-01-02T10:00:00Z',mensaje_enviado:'',resultado:'Exitoso',motivo_tarea:'Solicita visita'}});
 await r.post('sync',{id:a.id,company_id:24,confirmed:true});assert.equal(r.db['crm.lead'][0].x_bot_result,'Exitoso');assert.match(r.db['crm.lead'][0].description,/Nota manual/);
});
test('incompletos de Asana permanecen en pendientes remotos',async()=>{
 const r=rig();await r.ready();r.fail.taskPost=true;
 await r.post('record',{event:{...r.base,mensaje_enviado:'',resultado:'Exitoso',motivo_tarea:'Solicita visita'}});
 assert.equal((await r.post('pending',{company_id:24})).records.length,1);
});
test('historial compacto solo se devuelve una vez',async()=>{
 const r=rig();await r.ready();await r.post('record',{event:{...r.base,mensaje_enviado:''}});
 const c=await r.post('context',{event:r.base});assert.equal(c.lead.x_bot_thread,undefined);assert.equal(c.history.length,1);assert.equal(c.property.hash,undefined);
});
test('control humano y separación de sociedades impiden respuesta',async()=>{
 const r=rig();await r.ready();await r.post('record',{event:{...r.base,mensaje_enviado:'',control:'Humano'}});
 assert.equal((await r.post('context',{event:r.base})).allowed,false);assert.equal((await r.raw('context',{event:{...r.base,company_id:25}})).statusCode,400);assert.equal((await r.raw('catalog',{company_id:99})).statusCode,400);
});
test('confirmación incierta solo se resuelve por administración',async()=>{
 const r=rig();await r.ready();const a=await r.post('reserve',{event:r.base});await r.post('uncertain',{id:a.id,company_id:24});
 assert.equal((await r.raw('confirm',{id:a.id,company_id:24})).statusCode,400);
 await r.post('resolve',{id:a.id,company_id:24,revisado:true,enviado:true},true);assert.equal(r.db.x_bot_event[0].x_state,'Confirmado');
});
test('diagnóstico falla si faltan permisos, sin escribir ni crear tarea',async()=>{
 const r=rig();await r.ready();r.fail.permissions=true;assert.equal((await r.post('diagnostic',{company_id:24})).ready,false);assert.equal(r.db['crm.lead'].length,0);assert.equal(r.tasks.size,0);
});
test('eventos legado siguen utilizando la misma clave',()=>{
 const e={company_id:24,canal:'idealista',id_evento:'abc'};assert.equal(eventKey(e).length,64);assert.notEqual(eventKey(e),eventKey({...e,company_id:25}));
 assert.throws(()=>validateEvent({...e,telefono:'+34600111222',baja:'true'}));
});
test('reserva cuya respuesta se pierde no vuelve a autorizar envío',async()=>{
 const r=rig();await r.ready();r.fail.eventCreate=true;
 assert.equal((await r.raw('reserve',{event:r.base})).statusCode,400);
 const retry=await r.post('reserve',{event:r.base});assert.equal(retry.enviar,false);assert.equal(r.db.x_bot_event.length,1);
});
test('creación incierta de contacto bloquea otra petición para la misma identidad',async()=>{
 const r=rig();await r.ready();r.fail.contactBefore=true;
 assert.equal((await r.raw('reserve',{event:r.base})).statusCode,400);
 assert.equal((await r.raw('reserve',{event:{...r.base,id_evento:'different'}})).statusCode,400);assert.equal(r.db['res.partner'].length,0);
});
test('revisión caducada y referencias ambiguas se bloquean',async()=>{
 const r=rig();await r.ready();r.db.x_property[0].x_bot_reviewed_at='2000-01-01 00:00:00';
 assert.equal((await r.post('context',{event:r.base})).allowed,false);
 r.db.x_property.push({...r.db.x_property[0],id:6});assert.equal((await r.raw('context',{event:r.base})).statusCode,400);
});
test('un POST Asana sin tarea visible queda pendiente, sin repetir creación',async()=>{
 const r=rig();await r.ready();r.fail.taskBefore=true;
 const a=await r.post('record',{event:{...r.base,mensaje_enviado:'',resultado:'Exitoso',motivo_tarea:'Solicita visita'}});
 assert.equal(a.asana_pending,true);const again=await r.post('sync',{id:a.id,company_id:24});assert.equal(again.asana_pending,true);assert.equal(r.tasks.size,0);
 await r.post('resolve_task',{company_id:24,lead_id:r.db['crm.lead'][0].id,no_creada:true,revisado:true},true);
 await r.post('sync',{id:a.id,company_id:24});assert.equal(r.tasks.size,1);
});
test('un bloqueo interrumpido solo se libera con token, edad y revisión',async()=>{
 const r=rig();await r.ready();await r.store.setJSON('operator-lock',{locked:true,token:'crashed',at:new Date(Date.now()-360000).toISOString()});
 assert.equal((await r.raw('reserve',{event:r.base})).statusCode,400);
 assert.equal((await r.raw('unlock',{token:'bad',revisado:true},true)).statusCode,400);
 await r.post('unlock',{token:'crashed',revisado:true},true);assert.equal((await r.post('reserve',{event:r.base})).enviar,true);
});
test('timestamps de la misma segunda no revierten el evento más reciente',async()=>{
 const r=rig();await r.ready();const a=await r.post('record',{event:{...r.base,fecha:'2025-01-01T10:00:00.100Z',mensaje_enviado:''}});
 await r.post('record',{event:{...r.base,id_evento:'new',fecha:'2025-01-01T10:00:00.900Z',mensaje_enviado:'',resultado:'Fracaso'}});
 await r.post('sync',{id:a.id,company_id:24});assert.equal(r.db['crm.lead'][0].x_bot_result,'Fracaso');
});

test('policy rejects sensitive text and configurable confidential phrases',()=>{
 assert.throws(()=>checkMessage('DNI 12345678Z'));
 assert.throws(()=>checkMessage('IBAN ES12 1234 1234 1234 1234 1234'));
 assert.throws(()=>checkMessage('Contraseña: secreto'));
 assert.throws(()=>checkMessage('Margen interno 20%',{frases_prohibidas:['margen interno']}));
 assert.equal(checkMessage('El precio publicado es 700 euros.'),true);
});
test('incident without a known client creates one review and processing continues',async()=>{
 const r=rig();await r.ready();const event={company_id:24,canal:'idealista',id_evento:'missing',referencia:'REF',nombre:'Sin teléfono'};
 const a=await r.post('incident',{event,reason:'No hay teléfono fiable'});
 const b=await r.post('incident',{event,reason:'Revisado: falta contacto'});
 assert.equal(a.lead_id,b.lead_id);assert.equal(a.continuar,true);assert.equal(r.db['crm.lead'].length,1);
 assert.equal(r.db['crm.lead'][0].x_bot_result,'Revisar');assert.ok(r.db['crm.lead'][0].stage_id);
 assert.equal((await r.post('reserve',{event:r.base})).enviar,true);
});
test('unknown answer stays pending in Odoo until an authorized property-specific answer',async()=>{
 const r=rig();await r.ready();const event={...r.base,motivo_tarea:'Información no disponible',resultado:'Exitoso',consulta:'¿Se admiten mascotas?',mensaje_enviado:'Voy a consultar esta condición con el equipo.'};
 const reservation=await r.post('reserve',{event});await r.post('confirm',{id:reservation.id,company_id:24});
 let list=JSON.parse(r.db.x_property[0].x_bot_questions);assert.equal(list[0].estado,'Pendiente');
 assert.ok(r.db['crm.lead'][0].stage_id);
 const context=await r.post('context',{event});assert.deepEqual(context.conocimiento_autorizado,[]);
 const values={company_id:24,event,id:reservation.id,answer:'Se admite una mascota previa autorización.',author:'Responsable de prueba',revisado:true};
 assert.equal((await r.raw('answer_question',values)).statusCode,403);
 await r.post('answer_question',values,true);
 const updated=await r.post('context',{event});assert.equal(updated.conocimiento_autorizado.length,1);
 list=JSON.parse(r.db.x_property[0].x_bot_questions);assert.equal(list[0].autorizado_por,'Responsable de prueba');
 assert.equal(r.tasks.size,1);
});
test('profile is required and server blocks confidential messages before reservation',async()=>{
 const r=rig();await r.post('setup',{},true);await r.post('enable',{event:r.base},true);
 assert.equal((await r.raw('reserve',{event:r.base})).statusCode,400);
 await r.ready();assert.equal((await r.raw('reserve',{event:{...r.base,mensaje_enviado:'Su DNI es 12345678Z'}})).statusCode,400);
 assert.equal(r.db.x_bot_event.length,0);assert.equal(r.db['res.partner'].length,0);
});
test('policy updates require admin and exclude configured mapped fields',async()=>{
 const r=rig();await r.ready();const policy={perfil:{nombre:'Equipo',empresa:'Prueba',cargo:'Comercial',tono:'Profesional'},temas_prohibidos:['Propietarios'],frases_prohibidas:['margen secreto'],campos_prohibidos:['x_price']};
 assert.equal((await r.raw('configure_policy',{company_id:24,policy})).statusCode,403);
 await r.post('configure_policy',{company_id:24,policy},true);
 const ctx=await r.post('context',{event:r.base});assert.equal(ctx.property.values.precio,undefined);assert.equal(ctx.allowed,false);
 await r.post('enable',{event:r.base},true);assert.equal((await r.post('context',{event:r.base})).allowed,true);
});

test('full local SQLite flow: profile, reservation, confirmation, Odoo and Asana reuse',async t=>{
 const dir=await mkdtemp(join(tmpdir(),'local-full-'));t.after(()=>rm(dir,{recursive:true,force:true}));
 const r=rig({store:new SQLiteStore(dir)});await r.ready();
 const a=await r.post('reserve',{event:r.base});assert.equal(a.enviar,true);
 const b=await r.post('reserve',{event:r.base});assert.equal(b.enviar,false);
 const c=await r.post('confirm',{id:a.id,company_id:24});assert.equal(c.state,'Confirmado');
 const next={...r.base,id_evento:'reply',canal:'whatsapp',primer_contacto:false,fecha:'2025-01-02T10:00:00Z',mensaje_enviado:'',respuesta_cliente:'Quiero una visita',resultado:'Exitoso',motivo_tarea:'Solicita visita'};
 await r.post('record',{event:next});await r.post('record',{event:next});
 assert.equal(r.tasks.size,1);assert.equal(r.db['crm.lead'].length,1);assert.equal(r.db['res.partner'].length,1);
 assert.equal((await new SQLiteStore(dir).getWithMetadata('operator-lock')).data.locked,false);
});

test('consulta por fechas creates one successful Asana task today with Elena and Armando',async()=>{
 const r=rig();await r.ready();const event={...r.base,resultado:'Exitoso',motivo_tarea:'Consulta disponibilidad por fechas',consulta:'¿Libre del 1 al 15 de diciembre?',resumen:'Solicita confirmar del 1 al 15 de diciembre para REF',mensaje_enviado:'Voy a consultar esas fechas con el equipo.'};
 const a=await r.post('reserve',{event});await r.post('confirm',{id:a.id,company_id:24});await r.post('confirm',{id:a.id,company_id:24});
 assert.equal(r.tasks.size,1);const t=[...r.tasks.values()][0];assert.equal(t.assignee,'10');assert.deepEqual(t.followers,['10','11']);assert.match(t.notes,/1 al 15 de diciembre/);
 const today=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Madrid',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());assert.equal(t.due_on,today);
 assert.equal(r.db['crm.lead'][0].x_bot_result,'Exitoso');assert.equal(JSON.parse(r.db.x_property[0].x_bot_questions||'[]').length,0);
});

test('incoming reply creates and links contact, saves private notes and inferred channel without duplicate',async()=>{
 const r=rig();await r.ready();const text='Busco alquiler hasta 900 euros en Jerez. Trabajo por cuenta ajena. Sí, mandadme opciones.';
 const e={...r.base,canal:'whatsapp',primer_contacto:false,mensaje_enviado:'',respuesta_cliente:text,contacto:{evidencia:text,respondio:true,consentimiento:'si',preferencias:{operacion:'alquiler',precio_max:900,zonas:['Jerez']},notas:['Trabajo por cuenta ajena, indicado por el cliente.']}};
 await r.post('record',{event:e});await r.post('record',{event:e});
 assert.equal(r.db['res.partner'].length,1);const p=r.db['res.partner'][0];assert.equal(p.x_bot_preferred,'whatsapp');assert.equal(p.x_bot_consent,'si');assert.match(p.comment,/Trabajo por cuenta ajena/);
 assert.equal(r.db['crm.lead'][0].partner_id[0],p.id);
 const ctx=await r.post('context',{event:e});assert.equal(ctx.memoria_contacto.preferencias.precio_max,900);
});
test('reconciling a lost lead does not reset its retention clock',async()=>{
 const r=rig();await r.ready();const a=await r.post('record',{event:{...r.base,mensaje_enviado:'',resultado:'Fracaso'}}),lead=r.db['crm.lead'][0];
 assert.equal(lead.active,false);assert.equal(lead.probability,0);lead.x_bot_lost_since='2026-01-01 10:00:00';
 await r.post('sync',{id:a.id,company_id:24});assert.equal(lead.x_bot_lost_since,'2026-01-01 10:00:00');
});
