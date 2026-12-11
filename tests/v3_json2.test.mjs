import test from 'node:test';import assert from 'node:assert/strict';import {Service} from '../local-reference/engine/bot.mjs';
test('JSON-2 preserves company scope, uses named values and no retry for writes',async()=>{
 const keys=['ODOO_URL','ODOO_DB','ODOO_API_KEY','ODOO_API_TRANSPORT','SIMULATION_MODE'];const previous=Object.fromEntries(keys.map(k=>[k,process.env[k]]));
 Object.assign(process.env,{ODOO_URL:'https://odoo.example.test',ODOO_DB:'synthetic',ODOO_API_KEY:'synthetic-key',ODOO_API_TRANSPORT:'json2',SIMULATION_MODE:'false'});
 const calls=[];let fail=false;const api=async(url,request)=>{const d=JSON.parse(request.body);calls.push([url,d]);assert.equal(request.headers.Authorization,'bearer synthetic-key');
 if(url.endsWith('context_get'))return {ok:true,json:async()=>({uid:7})};if(url.endsWith('res.users/read'))return {ok:true,json:async()=>[{company_ids:[24,26]}]};
 if(fail)throw Error('lost ACK');return {ok:true,json:async()=>url.endsWith('/create')?[51]:true};};
 try{const s=new Service(api,{});assert.equal(await s.call('crm.lead','create',[{name:'Synthetic'}],{},24),51);const last=calls.at(-1);assert.deepEqual(last[1].vals_list,[{name:'Synthetic'}]);assert.deepEqual(last[1].context.allowed_company_ids,[24]);
 await assert.rejects(s.call('res.partner','read',[[1]],{},50),/autorizada/);fail=true;const n=calls.length;await assert.rejects(s.write('res.partner',1,{comment:'Synthetic'},24),/lost ACK/);assert.equal(calls.length,n+1);
 }finally{for(const k of keys)if(previous[k]===undefined)delete process.env[k];else process.env[k]=previous[k];}
});
