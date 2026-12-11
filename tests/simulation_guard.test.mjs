import test from 'node:test';
import assert from 'node:assert/strict';
import {Service} from '../local-reference/engine/bot.mjs';
import {externalAllowed} from '../local-reference/engine/external-guard.mjs';
import {validateLifecycle} from '../local-reference/engine/lifecycle.mjs';

test('simulation blocks Node Odoo and Asana before credentials or network',async()=>{
 const previous=process.env.SIMULATION_MODE;process.env.SIMULATION_MODE='true';let requests=0;
 try {
  const service=new Service(async()=>{requests++;throw Error('Must not fetch')},{});
  await assert.rejects(service.rpc('common','authenticate',[]),/SIMULATION_MODE/);
  await assert.rejects(service.asana('/users/me'),/SIMULATION_MODE/);
  assert.equal(requests,0);
 } finally {if(previous===undefined)delete process.env.SIMULATION_MODE;else process.env.SIMULATION_MODE=previous;}
});
test('explicit non-simulation retains provider adapter availability',()=>{
 const previous=process.env.SIMULATION_MODE;process.env.SIMULATION_MODE='false';
 try {assert.doesNotThrow(()=>externalAllowed());}
 finally {if(previous===undefined)delete process.env.SIMULATION_MODE;else process.env.SIMULATION_MODE=previous;}
});
test('contact extra fields are a closed public-property list',()=>{
 const event={consulta:'Quiero ascensor',contacto:{evidencia:'Quiero ascensor',preferencias:{extras:{bank_account:'private'}}}};
 assert.throws(()=>validateLifecycle(event),/Características inválidas/);
 assert.doesNotThrow(()=>validateLifecycle({...event,contacto:{...event.contacto,preferencias:{extras:{ascensor:true}}}}));
});
