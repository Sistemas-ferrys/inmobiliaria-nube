import test from 'node:test';
import assert from 'node:assert/strict';
import {Service} from '../local-reference/engine/bot.mjs';

class ScopedService extends Service {
 constructor(){super(()=>{throw Error('No network allowed')},{});this.records=[{id:50,company_id:[24,'Synthetic'],name:'REF-50',x_property_address:'Dirección sintética'}];this.calls=[];this.metadata={company_id:{},name:{},x_property_address:{},active:{}};}
 companies(){return [24];}
 config(){return {model:'account.analytic.account',mapping:{referencia:'name',direccion:'x_property_address'}};}
 fields(){return this.metadata;}
 search(...args){this.calls.push(args);return this.records;}
}
test('property lookup searches exact company by reference/address and returns only safe fields',async()=>{
 const service=new ScopedService();const answer=await service.dispatch({action:'property_search',company_id:24,query:'REF'});
 assert.deepEqual(service.calls[0][1],[['company_id','=',24],'|',['name','ilike','REF'],['x_property_address','ilike','REF'],['active','=',true]]);
 assert.equal(service.calls[0][4],30);assert.deepEqual(answer.records,[{id:50,company:24,reference:'REF-50',address:'Dirección sintética'}]);
});
test('property lookup refuses missing company metadata and a foreign record',async()=>{
 const service=new ScopedService();delete service.metadata.company_id;
 await assert.rejects(()=>service.dispatch({action:'property_search',company_id:24,query:'REF'}),/empresa/);
 service.metadata.company_id={};service.records[0].company_id=[26,'Foreign'];
 await assert.rejects(()=>service.dispatch({action:'property_search',company_id:24,query:'REF'}),/empresa/);
 await assert.rejects(()=>service.dispatch({action:'property_search',company_id:26,query:'REF'}),/autorizada/);
});
