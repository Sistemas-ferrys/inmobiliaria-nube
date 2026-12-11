import test from 'node:test';
import assert from 'node:assert/strict';
import {Service,validateEvent} from '../engine/bot.mjs';
process.env.ODOO_BOT_PROPERTY_MODEL='account.analytic.account';
process.env.ODOO_BOT_FIELDS='{}';
const metadata={x_bot_enabled:{type:'boolean'},x_bot_review_hash:{type:'char'},x_bot_reviewed_at:{type:'datetime'},name:{type:'char'},company_id:{type:'many2one'},active:{type:'boolean'},x_studio_destino_comercial_1:{type:'selection',selection:[['r','ALQUILER'],['s','VENTA'],['b','VENTA/ALQUILER'],['x','ALQUILADA']]},x_studio_precio_del_alquiler:{type:'float'},x_studio_n_habitaciones:{type:'integer'},x_studio_ascensor:{type:'boolean'},x_property_type:{type:'selection',selection:[['home','Residencial']]},x_studio_zona:{type:'char'},x_studio_informacion_extra:{type:'text'}};
class Portfolio extends Service {
 constructor(){super(null,null);this.row={id:7,name:'REF',active:true,x_studio_destino_comercial_1:'r',x_studio_precio_del_alquiler:800,x_studio_ascensor:false};this.calls=[];}
 async fields(){return metadata;}
 async policy(){return {campos_prohibidos:['x_studio_informacion_extra']};}
 async one(model,d,fields){this.calls.push({model,d,fields});return this.row;}
 async search(model,d,fields,c,limit,extra){this.calls.push({model,d,fields,c,limit,extra});return [{...this.row,x_studio_informacion_extra:'PRIVATE'}];}
}
async function approve(s){const p=await s.property({company_id:24,property_id:7});Object.assign(s.row,{x_bot_enabled:true,x_bot_review_hash:p.hash,x_bot_reviewed_at:new Date().toISOString()});s.calls=[];}
test('property reads approved current values and invalidates review after changes',async()=>{
 const s=new Portfolio();await approve(s);const p=await s.property({company_id:24,property_id:7});
 assert.equal(p.enabled,true);assert.equal(p.values.disponibilidad,'ALQUILER');assert.equal(p.values.ascensor,null);
 assert.equal(p.values.precio_alquiler,800);assert.equal(p.values.informacion_autorizada,undefined);
 for(const field of ['x_bot_enabled','x_bot_review_hash','x_bot_reviewed_at'])assert(s.calls[0].fields.includes(field));
 for(const field of ['x_studio_estado','x_is_published','x_studio_fin_de_disponibilidad','x_rental_contract_id'])assert(!s.calls[0].fields.includes(field));
 s.row.x_studio_precio_del_alquiler=900;const changed=await s.property({company_id:24,property_id:7});assert.equal(changed.values.precio_alquiler,900);assert.equal(changed.enabled,false);
 s.row.x_studio_destino_comercial_1='x';assert.equal((await s.property({company_id:24,property_id:7})).enabled,false);
});
test('portfolio restricts company, operation, budget, unknown price, rooms and rejected IDs',async()=>{
 const s=new Portfolio(),r=await s.alternatives({criteria:{operacion:'alquiler',precio_max:900,dormitorios_min:2,tipo:'Residencial',extras:{ascensor:true},excluir_ids:[3,4]}},24),q=s.calls[0];
 for(const clause of [['company_id','=',24],['x_studio_destino_comercial_1','in',['r','b']],['x_studio_precio_del_alquiler','>',0],['x_studio_precio_del_alquiler','<=',900],['x_studio_n_habitaciones','>=',2],['x_property_type','=','home'],['x_studio_ascensor','=',true],['id','not in',[3,4]]])assert(q.d.some(v=>JSON.stringify(v)===JSON.stringify(clause)));
 assert(!q.fields.includes('x_studio_informacion_extra'));assert.equal(r.records[0].operacion,'ALQUILER');assert.equal(q.limit,11);
});
test('unsupported conditions and unconfirmed negatives fail instead of broadening search',async()=>{
 const s=new Portfolio();await assert.rejects(s.alternatives({criteria:{operacion:'alquiler',precio_max:-1}},24));
 await assert.rejects(s.alternatives({criteria:{operacion:'alquiler',extras:{ascensor:false}}},24));
 await assert.rejects(s.alternatives({criteria:{operacion:'alquiler',mascotas:true}},24));
 await assert.rejects(s.alternatives({criteria:{operacion:'alquiler',tipo:'inventado'}},24));
 assert.equal(s.calls.length,0);
});
test('dates inquiry accepts successful reason and uses today Madrid, not old incoming date',()=>{
 const e=validateEvent({company_id:24,canal:'whatsapp',id_evento:'dates-test',telefono:'+34600000000',resultado:'Exitoso',motivo_tarea:'Consulta disponibilidad por fechas',fecha:'2020-01-01T10:00:00Z'});
 const expected=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Madrid',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
 assert.equal(new Portfolio().due(e),expected);
});

test('garage and storage are scoped one-hop properties, prices stay separate and rent is monthly',async()=>{
 const extra={...metadata,x_studio_enlace_garaje:{type:'many2one',relation:'account.analytic.account'},x_studio_enlace_trastero:{type:'many2one',relation:'account.analytic.account'},x_studio_precio_de_venta_1:{type:'float'},x_studio_trastero_incluido_en_el_precio:{type:'boolean'},x_studio_municipio:{type:'many2one',relation:'res.city'},x_studio_provincia:{type:'many2one',relation:'res.country.state'}};
 const s=new Portfolio();s.fields=async()=>extra;
 s.row={...s.row,x_studio_enlace_garaje:[9,'Garaje'],x_studio_enlace_trastero:[10,'Trastero'],x_studio_trastero_incluido_en_el_precio:false,x_studio_municipio:[1,'Cádiz'],x_studio_provincia:[1,'Cádiz']};
 s.one=async(model,d,fields)=>{s.calls.push({model,d,fields});const id=d.find(x=>x[0]==='id')?.[2];return id===7?s.row:id===9?{id:9,name:'GAR-9',active:true,x_studio_destino_comercial_1:'r',x_studio_precio_del_alquiler:80}:null;};
 await approve(s);
 const p=await s.property({company_id:24,property_id:7});
 assert.equal(p.values.precio_alquiler,800);assert.equal(p.values.enlace_garaje.precio_alquiler,80);
 assert.equal(p.values.enlace_garaje.periodicidad_precio_alquiler,'mensual');
 assert.equal(p.values.periodicidad_precio_alquiler,'mensual');assert.equal(p.values.municipio,'Cádiz');
 assert.equal(p.values.trastero_incluido_en_el_precio,null);assert.equal(p.values.enlace_trastero.consultable,false);
 assert.equal(s.calls.length,3);
 for(const q of s.calls.slice(1)){
  assert(q.d.some(x=>JSON.stringify(x)===JSON.stringify(['company_id','=',24])));
  assert(!q.fields.includes('x_studio_enlace_garaje'));assert(!q.fields.includes('x_studio_informacion_extra'));
 }
 assert(s.calls.every(q=>!q.fields.includes('x_studio_precio_del_garaje')));
});
test('garage links to other models rejected and prohibited linked prices never read',async()=>{
 const s=new Portfolio();
 s.fields=async()=>({...metadata,x_studio_enlace_garaje:{type:'many2one',relation:'res.partner'}});
 await assert.rejects(s.property({company_id:24,property_id:7}),/Campo incompatible/);
 s.fields=async()=>({...metadata,x_studio_enlace_garaje:{type:'many2one',relation:'account.analytic.account'}});
 s.row.x_studio_enlace_garaje=[9,'GAR'];s.policy=async()=>({campos_prohibidos:['x_studio_enlace_garaje']});
 await approve(s);
 const p=await s.property({company_id:24,property_id:7});assert.equal(p.values.enlace_garaje,undefined);assert.equal(s.calls.length,1);
});
