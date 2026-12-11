// Unified runtime intentionally removes the old Airtable/hosted fallback.
import test from 'node:test';
import assert from 'node:assert/strict';
import {handler,bindSharedService} from '../engine/campaigns.mjs';
Object.assign(process.env,{ODOO_URL:'https://odoo.example.com',ODOO_DB:'test',ODOO_LOGIN:'test',ODOO_API_KEY:'private',MONITOR_SECRET:'test'});
let requests=[],identity=[],blocked=false,removed=false,control=false,state='Pendiente';
globalThis.fetch=async(url,options)=>{
 requests.push(url);assert.equal(url,'https://odoo.example.com/jsonrpc');
 const p=JSON.parse(options.body).params;let result;
 if(p.service==='common')result=1;
 else {const [,,,model,method]=p.args;
  if(model==='res.users')result=[{company_ids:[1]}];
  else if(model==='res.partner')result=[{id:7,x_campaign_blocked:false}];
  else if(model==='crm.lead')result=[{id:12,x_campaign_name:'X',x_campaign_email:JSON.stringify({Estado:'Enviado'}),x_campaign_wa:JSON.stringify({Estado:state})}];
  else throw Error(model+' '+method);
 }
 return {ok:true,json:async()=>({result})};
};
bindSharedService({routeRemoved:async()=>{if(removed)throw Error('Medio retirado');},identity:async(e)=>{identity.push(e);return {contact:{id:7},blocked};},search:async()=>control?[{id:3}]:[]});
const post=async(values={})=>{const r=await handler({httpMethod:'POST',body:JSON.stringify({event:'eligibility',id:'check-123456',secret:'test',company_id:1,campana:'X',correo:'USER@EXAMPLE.COM',telefono:'600 111 222',...values})});return {status:r.statusCode,...JSON.parse(r.body)};};
test('campaign uses shared normalized identity and chooses WhatsApp even with associated email',async()=>{
 const r=await post();assert.equal(r.allowed,true);assert.equal(identity[0].telefono,'+34600111222');assert.equal(identity[0].correo,'user@example.com');
 state='Enviado Web';assert.equal((await post()).allowed,false);state='Pendiente';
 assert.equal((await post({telefono:'',canal:'correo'})).allowed,false);
});
test('optout and removed channel block campaign; human handoff alone does not',async()=>{
 blocked=true;assert.equal((await post()).allowed,false);blocked=false;
 removed=true;assert.equal((await post()).status,400);removed=false;
 control=true;assert.equal((await post()).allowed,true);control=false;
 const before=requests.length;assert.equal((await post({secret:'incorrect'})).status,403);assert.equal(requests.length,before);
 assert(requests.every(x=>!x.includes('netlify')&&!x.includes('airtable')));
});
