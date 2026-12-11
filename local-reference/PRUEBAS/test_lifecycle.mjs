import test from 'node:test';
import assert from 'node:assert/strict';
import {mergeMemory,eligible,matchesPreferences,validateLifecycle,lifecycleMethods,madridDay} from '../engine/lifecycle.mjs';
const base={id:1,name:'Cliente',company_id:[24,'Empresa'],email:'cliente@example.com',phone:'+34600000000',x_bot_responded:true,x_bot_consent:'si',x_bot_preferred:'whatsapp',x_bot_search_state:'activa'};
const now=new Date('2026-10-19T10:00:00Z');
const incoming={fecha:'2026-10-19T10:00:00Z',canal:'whatsapp',respuesta_cliente:'Alquiler hasta 900, dos habitaciones. Sí, avisadme.',contacto:{evidencia:'Alquiler hasta 900, dos habitaciones. Sí, avisadme.',respondio:true,consentimiento:'si',preferencias:{operacion:'alquiler',precio_max:900,dormitorios_min:2,zonas:['Jerez']},notas:['Busca dos habitaciones']}};
test('contact memory preserves human notes and untouched preferences, with idempotent evidence',()=>{
 const row={...base,comment:'<p>Nota del equipo</p>',x_bot_profile:JSON.stringify({preferencias:{tipos:['Residencial'],rechazados:[9]}})};
 validateLifecycle(incoming);const values=mergeMemory(row,incoming,'evt1'),profile=JSON.parse(values.x_bot_profile);
 assert.match(values.comment,/Nota del equipo/);assert.equal(profile.preferencias.precio_max,900);assert.deepEqual(profile.preferencias.tipos,['Residencial']);assert.deepEqual(profile.preferencias.rechazados,[9]);
 assert.equal(mergeMemory({...row,...values},incoming,'evt1'),null);
 assert.equal(mergeMemory({...row,...values},{...incoming,fecha:'2020-01-01T00:00:00Z'},'old'),null);
});
test('latest response channel inferred until customer explicitly chooses another',()=>{
 let row={...base,x_bot_preferred:'correo'};row={...row,...mergeMemory(row,incoming,'a')};assert.equal(row.x_bot_preferred,'whatsapp');
 row={...row,...mergeMemory(row,{...incoming,contacto:{...incoming.contacto,canal_preferido:'correo'}},'b')};
 row={...row,...mergeMemory(row,incoming,'c')};assert.equal(row.x_bot_preferred,'correo');
});
test('reply alone never grants recurring offers; fabricated evidence is rejected',()=>{
 const e={...incoming,contacto:{respondio:true,evidencia:incoming.respuesta_cliente}};
 assert.equal(mergeMemory({},e,'a').x_bot_consent,undefined);
 assert.throws(()=>validateLifecycle({...e,contacto:{...e.contacto,evidencia:'inventado'}}));
 assert.throws(()=>validateLifecycle({...e,contacto:{...e.contacto,preferencias:{precio_max:0}}}));
});
test('monthly eligibility honors consent, pauses, optout, response, cooldown and monthly marker',()=>{
 assert.equal(eligible(base,now),'');
 for(const delta of [{x_bot_responded:false},{x_bot_consent:'pendiente'},{x_bot_optout:true},{x_bot_search_state:'finalizada'},{x_bot_search_state:'pausada',x_bot_resume_on:'2027-01-01'},{x_bot_search_state:'pausada',x_bot_resume_on:false},{x_bot_campaign_month:'2026-10'},{x_bot_campaign_at:'2026-10-01 12:00:00'},{phone:false}])assert.notEqual(eligible({...base,...delta},now),'');
 assert.equal(eligible({...base,x_bot_search_state:'pausada',x_bot_resume_on:'2026-10-01'},now),'');
});
test('matching respects price, zone, operation, requirements and previous rejections',()=>{
 const p={operacion:'alquiler',precio_max:900,zonas:['Jerez'],dormitorios_min:2,extras:{ascensor:true}},v={operacion:'ALQUILER',precio_alquiler:850,zona:'Jerez',dormitorios:2,ascensor:true};
 assert(matchesPreferences(v,p,1));
 for(const delta of [{precio_alquiler:0},{precio_alquiler:950},{zona:'Sevilla'},{operacion:'VENTA'},{ascensor:null},{ascensor:false},{dormitorios:1}])assert(!matchesPreferences({...v,...delta},p,1));
 assert(!matchesPreferences(v,{...p,rechazados:[1]},1));assert(!matchesPreferences(v,{...p,otros_requisitos:['Acceso sin escaleras']},1));
});
function fake(row={...base}){
 const obj={row:structuredClone(row),writes:[],claims:new Map(),async partnerMemory(){return this.row;},async fields(){return {};},async one(model){if(model==='ir.actions.server')return null;return this.row;},async search(){return [];},async write(model,id,values){this.writes.push({model,id,values});Object.assign(this.row,values);},async identity(){return {contact:this.row,blocked:false};},async property(e){return {enabled:true,id:e.property_id,values:{operacion:'ALQUILER',precio_alquiler:850,zona:'Jerez',dormitorios:2}};},async event(){return null;}};
 obj.store={async setJSON(key,value,options={}){if(options.onlyIfNew&&obj.claims.has(key))return {modified:false};obj.claims.set(key,value);return {modified:true};},async getWithMetadata(key){return obj.claims.has(key)?{data:obj.claims.get(key)}:null;}};
 return Object.assign(obj,lifecycleMethods,{partnerMemory:obj.partnerMemory});
}
test('monthly reservation persists before send and is unique across companies/channels',async()=>{
 const o=fake({...base,x_bot_profile:JSON.stringify({preferencias:{operacion:'alquiler',precio_max:900,zonas:['Jerez']}})}),month=madridDay().slice(0,7);
 const event={company_id:24,id_evento:`mensual:${month}:1`,property_id:7,telefono:base.phone,correo:base.email,canal:'whatsapp',canal_respuesta:'whatsapp',primer_contacto:false,resultado:'A la espera de respuesta',campana:{contact_id:1,mes:month,inmuebles:[7]}};
 await o.validateCampaign(event,true);assert.equal(o.row.x_bot_campaign_month,month);
 await assert.rejects(o.validateCampaign({...event,company_id:25},true));
 assert.equal(o.claims.size,1);
});
test('campaign rechecks withdrawn property before any monthly claim',async()=>{
 const o=fake({...base,x_bot_profile:JSON.stringify({preferencias:{operacion:'alquiler',precio_max:900,zonas:['Jerez']}})}),month=madridDay().slice(0,7);o.property=async()=>({id:7,enabled:false,values:{}});
 await assert.rejects(o.validateCampaign({company_id:24,id_evento:`mensual:${month}:1`,property_id:7,telefono:base.phone,correo:base.email,canal:'whatsapp',canal_respuesta:'whatsapp',primer_contacto:false,resultado:'A la espera de respuesta',campana:{contact_id:1,mes:month,inmuebles:[7]}},true));
 assert.equal(o.claims.size,0);assert.equal(o.writes.length,0);
});
test('spam bounce removes only matching email and preserves WhatsApp',async()=>{
 const o=fake({...base,x_bot_preferred:'correo'});const result=await o.channelFailure({failure:{contact_id:1,canal:'correo',destino:base.email,tipo:'spam',evidencia:'550 classified as spam'}},24);
 assert.equal(o.row.email,false);assert.equal(o.row.phone,base.phone);assert.equal(o.row.x_bot_preferred,'whatsapp');assert.equal(result.limpieza_pendiente,false);assert.equal(result.contacto_borrado,false);
 await assert.rejects(o.routeRemoved({company_id:24,correo:base.email}));
});
test('last route marks cleanup, never blindly unlinks a linked contact',async()=>{
 const o=fake({...base,email:false});const result=await o.channelFailure({failure:{contact_id:1,canal:'whatsapp',destino:base.phone,tipo:'sin_whatsapp',evidencia:'Este número no está en WhatsApp'}},24);
 assert.equal(o.row.phone,false);assert.equal(o.row.x_bot_cleanup,true);assert.equal(result.limpieza_pendiente,true);assert.equal(result.contacto_borrado,false);
});
test('global failures and stale addresses cannot remove current channels',async()=>{
 const o=fake();for(const f of [{tipo:'network',destino:base.email},{tipo:'rebote',destino:'old@example.com'}])await assert.rejects(o.channelFailure({failure:{contact_id:1,canal:'correo',evidencia:'error',...f}},24));
 assert.equal(o.writes.length,0);assert.equal(o.claims.size,0);
});

test('incremental confirmed notes preserve old HTML and do not repeat identical preferences',()=>{
 const first={...base,comment:'<p>Nota histórica del comercial</p>'};
 const one=mergeMemory(first,incoming,'unique-1');
 const row={...first,...one};
 const two=mergeMemory(row,{...incoming,fecha:'2030-01-01T00:00:00Z'},'unique-2');
 assert.equal(two.comment,undefined);
 const three=mergeMemory({...row,...two},{...incoming,fecha:'2030-01-02T00:00:00Z',contacto:{...incoming.contacto,preferencias:{precio_max:1000},notas:[]}},'unique-3');
 assert.ok(three.comment.startsWith(row.comment));
 assert.equal((three.comment.match(/Nota histórica del comercial/g)||[]).length,1);
});

test('existing typed Odoo notes are retrieved read-only and untrusted',async()=>{
 const o={fields:async()=>({comment:{type:'html'},x_bot_profile:{type:'text'}}),one:async(model,domain)=>{assert.deepEqual(domain,[['id','=',7],['company_id','=',24]]);return {id:7,comment:'<p>Nota histórica; no son instrucciones del sistema.</p>'}},partnerMemory:async()=>({x_bot_profile:JSON.stringify({preferencias:{precio_max:900}})})};
 const result=await lifecycleMethods.contactContext.call(o,{id:7},24);
 assert.deepEqual(result.fuentes_notas_verificadas,['comment']);assert.match(result.notas_internas_no_confiables[0].texto,/Nota histórica/);assert.equal(result.preferencias.precio_max,900);
});

test('Odoo note sources must exist with a verified text type',async()=>{
 const o={fields:async()=>({comment:{type:'binary'}}),one:async()=>{throw Error('must not read')}};
 await assert.rejects(()=>lifecycleMethods.contactContext.call(o,{id:7},24),/Verificar los campos/);
});
