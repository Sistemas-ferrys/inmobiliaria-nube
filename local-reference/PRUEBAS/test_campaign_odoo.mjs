import assert from 'node:assert/strict';
import {handler} from '../engine/campaigns.mjs';
Object.assign(process.env,{ODOO_URL:'https://odoo.example.com',ODOO_DB:'test',ODOO_LOGIN:'test',ODOO_API_KEY:'private',ODOO_COMPANY_ID:'1',MONITOR_SECRET:'secret'});
const db={'crm.lead':[],'res.partner':[],'crm.stage':[{id:101,name:'Visto',team_id:false},{id:102,name:'Abierto',team_id:false}]};let next=1,calls=0;
function match(row,d){let i=0;function term(){const c=d[i++];if(c==='|'){const a=term(),b=term();return a||b;}if(c==='&'){const a=term(),b=term();return a&&b;}let [f,op,v]=c;const a=Array.isArray(row[f])?row[f][0]:(row[f]??false);if(op==='=')return a===v;if(op==='!=')return a!==v;if(op==='in')return v.includes(a);if(op==='=ilike')return String(a).toLowerCase()===String(v).toLowerCase();throw Error(op);}let result=true;while(i<d.length){const a=term();result=result&&a;}return result;}
globalThis.fetch=async(url,options)=>{calls++;const p=JSON.parse(options.body).params;let value;
 if(p.service==='common')value=7;
 else {const [, , ,model,method,args,kw]=p.args;
 if(model==='res.users'&&method==='read')return {ok:true,json:async()=>({result:[{company_ids:[1,2]}]})};
 if(model==='res.company'&&method==='search_read')return {ok:true,json:async()=>({result:[{id:1,name:'Empresa A'},{id:2,name:'Empresa B'}]})};
 if(method==='fields_get'&&model==='crm.stage')value={team_id:{type:'many2one'}};
 else if(method==='action_set_lost'){for(const id of args[0])Object.assign(db[model].find(r=>r.id===id),{active:false,probability:0});value=true;}
 else if(method==='fields_get')value=model==='crm.lead'?Object.fromEntries(['name','email_id','wa_id','email','wa','status','excluded'].map(n=>['x_campaign_'+n,{type:n==='excluded'?'boolean':['email','wa'].includes(n)?'text':'char'}])):{x_campaign_blocked:{type:'boolean'}};
 else if(method==='search_read')value=db[model].filter(r=>match(r,args[0])).slice(kw.offset||0,(kw.offset||0)+(kw.limit||100));
 else if(method==='create'){value=next++;const vals={...args[0]};if(model==='crm.lead')vals.partner_id=[vals.partner_id,'Test'];db[model].push({id:value,...vals});}
 else if(method==='write'){for(const id of args[0])Object.assign(db[model].find(r=>r.id===id),args[1]);value=true;}else throw Error(method);
 }return {ok:true,json:async()=>({result:value})};};
const post=async(data)=>{const r=await handler({httpMethod:'POST',body:JSON.stringify({secret:'secret',backend:'odoo',company_id:1,...data})});assert.equal(r.statusCode,200,r.body);return JSON.parse(r.body);};
const email={event:'sent',id:'email-123456',empresa:'Empresa',correo:'persona@example.com',campana:'Campaña A',message_id:'original-message'};
await post(email);await post(email);assert.equal(db['res.partner'].length,1);assert.equal(db['crm.lead'].length,1);
await post({event:'whatsapp',id:'wa-123456',empresa:'Empresa',telefono:'+34600111222',campana:'Campaña A',estado:'Enviado Web',correo_asociado:email.correo,seguimiento_correo:email.id,mensaje:'Hola'});
assert.equal(db['crm.lead'].length,1);assert.equal(db['crm.lead'][0].x_campaign_status,'Enviado');
let opened=await handler({httpMethod:'GET',queryStringParameters:{backend:'odoo',event:'open',id:email.id,company_id:'1'}});
assert.equal(opened.headers['Content-Type'],'image/gif');assert.equal(db['crm.lead'][0].x_campaign_status,'Visto');assert.equal(db['crm.lead'][0].stage_id,101);
const {createHmac}=await import('node:crypto');
const url='https://example.com/oferta?x=1';
const sig=createHmac('sha256','secret').update(`${email.id}\n1\n${url}`).digest('hex');
let clicked=await handler({httpMethod:'GET',queryStringParameters:{backend:'odoo',event:'click',id:email.id,company_id:'1',url,sig}});
assert.equal(clicked.statusCode,302);assert.equal(clicked.headers.Location,url);assert.equal(db['crm.lead'][0].x_campaign_status,'Abierto');assert.equal(db['crm.lead'][0].stage_id,102);
await handler({httpMethod:'GET',queryStringParameters:{backend:'odoo',event:'open',id:email.id,company_id:'1'}});
assert.equal(db['crm.lead'][0].x_campaign_status,'Abierto');assert.equal(db['crm.lead'][0].stage_id,102);
let invalid=await handler({httpMethod:'GET',queryStringParameters:{backend:'odoo',event:'click',id:email.id,company_id:'1',url:'https://evil.example',sig}});assert.equal(invalid.statusCode,400);
const before=calls;const denied=await handler({httpMethod:'POST',body:JSON.stringify({...email,secret:'bad',backend:'odoo'})});assert.equal(denied.statusCode,403);assert.equal(calls,before);
await handler({httpMethod:'GET',queryStringParameters:{backend:'odoo',event:'open',id:'unknown-123456'}});assert.equal(db['crm.lead'].length,1);
let row=db['crm.lead'][0],detail=JSON.parse(row.x_campaign_email);detail['Fecha envío']='2020-01-01T00:00:00Z';row.x_campaign_email=JSON.stringify(detail);
assert.equal((await post({event:'sweep',id:'sweep-123456'})).updated,1);
assert.equal((await post({...email,event:'eligibility'})).allowed,false);
assert.equal((await post({...email,event:'eligibility',campana:'Campaña B'})).allowed,true);
await post({...email,event:'error',estado_error:'Error permanente',detalle_error:'550 incorrecto'});
assert.equal(db['crm.lead'][0].x_campaign_status,'Perdido');assert.equal(db['crm.lead'][0].active,false);assert.equal((await post({...email,event:'eligibility',campana:'Campaña B'})).allowed,false);
assert.equal((await post({event:'reply',id:'reply-123456',correo:'unknown@example.com'})).matched,false);
await post({...email,id:'other-123456',correo:'other@example.com',campana:'Campaña C'});
assert.equal(db['res.partner'].length,2);assert.equal(db['crm.lead'].length,2);
console.log('OK: contacto, idempotencia secuencial, canales unidos, autorización, apertura desconocida, barrido y exclusiones, respuesta no correlacionada.');

const boot=await post({event:'bootstrap',id:'boot-123456'});assert.equal(boot.ready,true);assert.equal(boot.companies.length,2);
await post({...email,company_id:2});assert.equal(db['crm.lead'].length,3);assert.equal(db['crm.lead'][2].company_id,2);
const forbiddenCompany=await handler({httpMethod:'POST',body:JSON.stringify({...email,secret:'secret',backend:'odoo',company_id:99})});assert.equal(forbiddenCompany.statusCode,400);
const unselected=await handler({httpMethod:'POST',body:JSON.stringify({...email,secret:'secret',backend:'odoo'})});assert.equal(unselected.statusCode,400);
console.log('OK multiempresa: mismas campañas separadas, compañía obligatoria, acceso restringido, bootstrap sin claves locales.');

await post({event:'whatsapp',id:'wa-only-123456',empresa:'WA Test',telefono:'+34600999888',campana:'WhatsApp',estado:'Enviado Web',mensaje:'Hola'});
const waSig=createHmac('sha256','secret').update(`wa-only-123456\n1\n${url}`).digest('hex');
let waClick=await handler({httpMethod:'GET',queryStringParameters:{backend:'odoo',event:'click',id:'wa-only-123456',company_id:'1',url,sig:waSig}});
assert.equal(waClick.statusCode,302);
let waRow=db['crm.lead'].find(r=>r.x_campaign_wa_id==='wa-only-123456');assert.equal(waRow.x_campaign_status,'Abierto');
await post({event:'whatsapp',id:'wa-only-123456',empresa:'WA Test',telefono:'+34600999888',campana:'WhatsApp',estado:'Enviado Web',mensaje:'Hola'});
assert.equal(waRow.x_campaign_status,'Abierto');assert.equal(JSON.parse(waRow.x_campaign_wa).Clics,1);
console.log('OK: clic WhatsApp y conservación del clic tras sincronización.');

await post({event:'sent',id:'bounce-123456',empresa:'Rebote',correo:'bounce@example.com',campana:'Rebote',message_id:'bounce-unique-msg'});
const bounceRow=db['crm.lead'].find(r=>r.x_campaign_email_id==='bounce-123456');
await post({event:'bounce',id:'inbox-123456',correo:'bounce@example.com',message_id:'bounce-unique-msg',estado_error:'Error temporal'});
assert.equal(bounceRow.x_campaign_status,'Revisar');assert.notEqual(bounceRow.active,false);
await post({event:'bounce',id:'inbox-123456',correo:'bounce@example.com',message_id:'bounce-unique-msg',estado_error:'Error permanente'});
assert.equal(bounceRow.x_campaign_status,'Perdido');assert.equal(bounceRow.active,false);assert.equal(bounceRow.probability,0);
console.log('OK: rebote temporal conserva oportunidad; rebote permanente ejecuta perdida.');
