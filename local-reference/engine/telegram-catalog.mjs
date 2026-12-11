// Read-only, bounded Telegram pilot catalog search. No writes, contacts, or private fields.
// Runs in the existing trusted local worker, never in a public container.
import {Service} from './bot.mjs';
import {SQLiteStore} from './local-store.mjs';
import {createHash} from 'node:crypto';

const fail=(condition,message)=>{if(!condition)throw Error(message);};
const normalize=value=>String(value??'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').trim().toLowerCase();
const scalar=value=>Array.isArray(value)?value[1]:value===false||value===undefined?null:value;
const positive=value=>typeof value==='number'&&Number.isFinite(value)&&value>0;
const safeText=value=>typeof value==='string'&&value.length<=75&&!/[<>@\r\n]/.test(value);
const keys=['referencia','operacion','disponibilidad','tipo','zona','municipio','dormitorios','banos','precio_alquiler','precio_venta','superficie_construida','piscina','garaje','terraza','ascensor','mascotas'];

let raw='';process.stdin.setEncoding('utf8');
for await(const chunk of process.stdin){raw+=chunk;fail(raw.length<=3500,'Consulta demasiado larga');}
try{
 const input=JSON.parse(raw),company=input.company_id,criteria=input.criteria||{};
 fail(Number.isInteger(company)&&company>0,'Empresa no válida');
 fail(criteria&&typeof criteria==='object'&&!Array.isArray(criteria),'Filtros inválidos');
 fail(Object.keys(criteria).every(k=>['operacion','dormitorios_min','banos_min','precio_max','lugar','extras'].includes(k)),'Filtro no autorizado');
 fail(['venta','alquiler'].includes(criteria.operacion),'Indica compra o alquiler');
 for(const k of ['dormitorios_min','banos_min'])if(criteria[k]!==undefined)fail(Number.isInteger(criteria[k])&&criteria[k]>=1&&criteria[k]<=20,'Cantidad no válida');
 if(criteria.precio_max!==undefined)fail(positive(criteria.precio_max)&&criteria.precio_max<=100000000,'Precio no válido');
 if(criteria.lugar!==undefined)fail(safeText(criteria.lugar),'Localidad/zona no válida');
 const extras=criteria.extras||[];
 fail(Array.isArray(extras)&&extras.length<=5&&extras.every(x=>['piscina','garaje','terraza','ascensor','mascotas'].includes(x)),'Características no admitidas');
 const namespace=createHash('sha256').update((process.env.ODOO_URL||'')+'|'+(process.env.ODOO_DB||'')).digest('hex')+'/';
 const service=new Service(globalThis.fetch,new SQLiteStore(process.env.BOT_LOCAL_DATA,{namespace}));
 fail((await service.companies()).includes(company),'Compañía no autorizada en Odoo');
 const {model,mapping}=service.config();
 fail(model==='account.analytic.account','Modelo de inmuebles incompatible');
 const meta=await service.fields(model,company),policy=await service.policy(company);
 const allowed=keys.filter(k=>mapping[k]&&meta[mapping[k]]&&!(policy.campos_prohibidos||[]).includes(mapping[k]));
 for(const k of ['referencia','operacion','disponibilidad'])fail(allowed.includes(k),'Falta campo comercial público '+k);
 for(const [criterion,field] of [['dormitorios_min','dormitorios'],['banos_min','banos'],['precio_max','precio_'+criteria.operacion]])if(criteria[criterion]!==undefined)fail(allowed.includes(field),'El campo '+field+' no está disponible para filtrar');
 if(criteria.lugar)fail(allowed.includes('zona')||allowed.includes('municipio'),'La zona no está disponible para filtrar');
 for(const extra of extras)fail(allowed.includes(extra),'No se puede verificar '+extra);
 const domain=meta.company_id?['|',['company_id','=',false],['company_id','=',company]]:[];
 if(meta.x_is_property){fail(meta.x_is_property.type==='boolean','x_is_property incompatible');domain.push(['x_is_property','=',true]);}
 if(meta.x_bot_enabled)domain.push(['x_bot_enabled','=',true]);
 if(meta.active)domain.push(['active','=',true]);
 const selection=meta[mapping.disponibilidad];
 fail(selection.type==='selection','Destino comercial debe ser selección');
 const selected=(selection.selection||[]).filter(([code,label])=>{
  const text=normalize(label),key=normalize(code);
  return [criteria.operacion,'venta/alquiler'].includes(text)||[criteria.operacion,'venta/alquiler'].includes(key);
 }).map(([code])=>code);
 fail(selected.length>0,'No hay valores de destino comercial para la operación');
 domain.push([mapping.disponibilidad,'in',selected]);
 const fields=['id',...new Set(allowed.map(k=>mapping[k]))];
 const toPublic=row=>Object.fromEntries(allowed.map(k=>{
  const field=meta[mapping[k]],value=row[mapping[k]];
  return [k,field.type==='selection'?(Object.fromEntries(field.selection||[])[value]||scalar(value)):scalar(value)];
 }));
 const matches=[],limit=120,maxScan=600;
 let scanned=0,truncated=false;
 while(scanned<maxScan){
  const rows=await service.search(model,domain,fields,company,limit,{offset:scanned,order:'id asc'});
  if(!rows.length)break;
  scanned+=rows.length;
  for(const row of rows){
   const approved=await service.property({company_id:company,property_id:row.id});
   if(!approved.enabled)continue;
   const p=toPublic(row);
   const op=normalize(p.operacion);
   if(![criteria.operacion,'venta/alquiler'].includes(op))continue;
   if(criteria.dormitorios_min!==undefined&&!(typeof p.dormitorios==='number'&&p.dormitorios>=criteria.dormitorios_min))continue;
   if(criteria.banos_min!==undefined&&!(typeof p.banos==='number'&&p.banos>=criteria.banos_min))continue;
   if(criteria.precio_max!==undefined){const amount=p['precio_'+criteria.operacion];if(!(positive(amount)&&amount<=criteria.precio_max))continue;}
   if(criteria.lugar){const where=normalize(criteria.lugar),labels=[p.zona,p.municipio].map(normalize).filter(Boolean);
    if(!labels.some(label=>label.includes(where)||where.includes(label)))continue;
   }
   if(!extras.every(extra=>p[extra]===true||['si','sí','yes'].includes(normalize(p[extra]))))continue;
   matches.push(p);
   if(matches.length>=12)break;
  }
  if(matches.length>=12){truncated=true;break;}
  if(rows.length<limit)break;
  if(scanned>=maxScan){truncated=true;break;}
 }
 process.stdout.write(JSON.stringify({ok:true,records:matches.slice(0,12),scanned,truncated}));
}catch(error){
 let message=String(error?.message||'Error de búsqueda');
 for(const key of ['ODOO_API_KEY','ASANA_TOKEN','BOT_ADMIN_SECRET','MONITOR_SECRET'])if(process.env[key])message=message.split(process.env[key]).join('[oculto]');
 process.stdout.write(JSON.stringify({ok:false,error:message.slice(0,220)}));process.exitCode=1;
}
