import test from 'node:test';
import assert from 'node:assert/strict';
import {Service} from '../../local-reference/engine/bot.mjs';
function memory(){let item=null,revision=0;return {async getWithMetadata(){return item?{data:item,etag:String(revision)}:null;},async setJSON(key,value){item=value;revision++;return {modified:true};}};}
for(const blocked of [false,true])test(`campaign delivery never creates CRM leads (blocked=${blocked})`,async()=>{
 const s=new Service(()=>{throw Error('No external network in test');},memory());
 s.companies=async()=>[24];let count=0;
 s.identity=async(e,create,campaign)=>{assert.equal(create,true);assert.equal(campaign,true);count++;return {contact:{id:123},blocked};};
 for(const name of ['one','call','write','lead','search'])s[name]=async()=>{throw Error('Unexpected CRM operation '+name);};
 const action=()=>s.dispatch({action:'campaign_record',event:{company_id:24,canal:'correo',canal_respuesta:'correo',id_evento:'same-campaign-delivery',correo:'synthetic@example.test'}});
 if(blocked)await assert.rejects(action,/excluido/);
 else{assert.deepEqual(await action(),{contact_id:123,lead_id:null,crm_lead_created:false});assert.deepEqual(await action(),{contact_id:123,lead_id:null,crm_lead_created:false});}
 assert.equal(count,blocked?1:2);
});
