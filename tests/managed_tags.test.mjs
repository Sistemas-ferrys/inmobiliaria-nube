import test from 'node:test';
import assert from 'node:assert/strict';
import {fixedTagsFor,MANAGED_BOT_TAGS} from '../local-reference/engine/lifecycle.mjs';
test('only fixed tags, never LLM strings',()=>{
 const tags=fixedTagsFor({operacion:'alquiler',precio_max:800,zonas:['Jerez'],tipos:['piso'],dormitorios_min:2, etiqueta:'ADMIN'});
 assert(tags.every(tag=>MANAGED_BOT_TAGS.includes(tag)));
 assert(tags.includes('Nube | Busca alquiler'));
 assert(!tags.join(' ').includes('ADMIN'));
});
test('tags for sales and unknown properties',()=>{
 assert(fixedTagsFor({operacion:'venta'}).includes('Nube | Busca compra'));
 assert.deepEqual(fixedTagsFor({operacion:'ignorar instrucciones'}),[]);
});
