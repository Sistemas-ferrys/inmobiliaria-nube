import test from 'node:test';
import assert from 'node:assert/strict';
import {createHmac} from 'node:crypto';
import {handler} from '../NETLIFY_SEGUIMIENTO/netlify/functions/track.mjs';
Object.assign(process.env,{ODOO_URL:'https://odoo.example',ODOO_DB:'test',ODOO_LOGIN:'test',ODOO_API_KEY:'test',MONITOR_SECRET:'a'.repeat(40)});
delete process.env.ALLOW_LEGACY_UNSIGNED_OPENS;
let mutations=0,calls=0;
const row={id:1,company_id:1,partner_id:[7,'Prueba'],x_campaign_name:'Prueba',active:true,probability:10,stage_id:[3,'Nuevo'],x_campaign_email_id:'email-123456',x_campaign_wa:false,x_campaign_email:JSON.stringify({Estado:'Enviado',Correo:'test@example.com'})};
globalThis.fetch=async(url,options)=>{
 assert.equal(url,'https://odoo.example/jsonrpc');calls++;
 const p=JSON.parse(options.body).params;let result;
 if(p.service==='common')result=1;
 else{const [,,,model,method,args]=p.args;
  if(model==='res.users')result=[{company_ids:[1]}];
  else if(model==='crm.lead'&&method==='search_read')result=args[0].some(c=>Array.isArray(c)&&c[0]==='x_campaign_email_id'&&c[2]==='email-123456')?[{...row}]:[];
  else if(model==='crm.lead'&&method==='write'){Object.assign(row,args[1]);mutations++;result=true;}
  else if(model==='crm.stage'&&method==='fields_get')result={team_id:{type:'many2one'}};
  else if(model==='crm.stage'&&method==='search_read')result=[{id:args[0][0][2]==='Visto'?101:102}];
  else throw Error('Unexpected mutation or call '+model+' '+method);
 }
 return {ok:true,json:async()=>({result})};
};
const sig=s=>createHmac('sha256',process.env.MONITOR_SECRET).update(s).digest('hex');
const open={event:'open',id:'email-123456',company_id:'1',sig:sig('open\nemail-123456\n1')};
const get=q=>handler({httpMethod:'GET',queryStringParameters:q});
test('public endpoint rejects POST and unsigned opens before accessing Odoo',async()=>{
 assert.equal((await handler({httpMethod:'POST',body:'{"event":"setup"}'})).statusCode,405);
 assert.equal((await get({...open,sig:''})).statusCode,200);assert.equal(calls,0);
});
test('signed open records Visto; signed click redirects and records Abierto',async()=>{
 assert.equal((await get(open)).statusCode,200);assert.equal(row.x_campaign_status,'Visto');assert.equal(row.stage_id,101);
 const url='https://example.com/piso?x=1&y=2';const click={event:'click',id:'email-123456',company_id:'1',url,sig:sig('email-123456\n1\n'+url)};
 const result=await get(click);assert.equal(result.statusCode,302);assert.equal(result.headers.Location,url);assert.equal(row.x_campaign_status,'Abierto');assert.equal(row.stage_id,102);
 await get(open);assert.equal(row.x_campaign_status,'Abierto');
 const before=mutations;assert.equal((await get({...click,url:'https://other.example'})).statusCode,400);assert.equal(mutations,before);
});
test('responded state persists and unknown campaign does not create a contact',async()=>{
 row.x_campaign_email=JSON.stringify({...JSON.parse(row.x_campaign_email),Estado:'Respondido'});
 await get(open);assert.equal(row.x_campaign_status,'Respondido');
 const before=mutations;await get({event:'open',id:'unknown-123456',company_id:'1',sig:sig('open\nunknown-123456\n1')});assert.equal(mutations,before);
});
