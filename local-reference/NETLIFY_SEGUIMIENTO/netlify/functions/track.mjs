const normalPhone=v=>String(v||''); // Local-only branches are not enabled here.
import {AsyncLocalStorage} from 'node:async_hooks';
const context = new AsyncLocalStorage();
import {createHash, createHmac, timingSafeEqual} from 'node:crypto';
const ALLOWED_EVENTS = new Set(['sent','open','error','reply','bounce','sweep','whatsapp','whatsapp_check','eligibility','bootstrap','setup','click']);
const PIXEL = 'R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==';
const env = name => {if(!process.env[name]) throw new Error(`Falta la variable ${name}`);return process.env[name];};
let uid;
let companies;
async function rpc(service, method, args) {
 const url=env('ODOO_URL').replace(/\/$/,'');
 if(!url.startsWith('https://')) throw new Error('ODOO_URL debe utilizar HTTPS');
 const response=await fetch(url+'/jsonrpc',{method:'POST',headers:{'Content-Type':'application/json'},
 body:JSON.stringify({jsonrpc:'2.0',method:'call',params:{service,method,args},id:1}),signal:AbortSignal.timeout(20000)});
 const result=await response.json();
 if(!response.ok || result.error) throw new Error('Odoo rechazó la operación. Revisa permisos, campos y configuración.');
 return result.result;
}
async function credentials() {
 if(!uid) uid=await rpc('common','authenticate',[env('ODOO_DB'),env('ODOO_LOGIN'),env('ODOO_API_KEY'),{}]);
 if(!uid) throw new Error('No se pudo autenticar en Odoo');
 return [env('ODOO_DB'),uid,env('ODOO_API_KEY')];
}
async function allowedCompanies() {
 if(companies)return companies;
 const auth=await credentials();
 const users=await rpc('object','execute_kw',[...auth,'res.users','read',[[uid]],{fields:['company_ids']}]);
 companies=users[0].company_ids;
 return companies;
}
export async function call(model,method,args=[],kwargs={}) {
 const auth=await credentials();
 const allowed=await allowedCompanies();
 const selected=context.getStore()?.company;
 if(selected&&!allowed.includes(selected))throw new Error('Compañía no autorizada');
 return rpc('object','execute_kw',[...auth,model,method,args,
 {...kwargs,context:{allowed_company_ids:selected?[selected]:allowed,active_test:false}}]);
}
const search=(model,domain,fields,limit=2)=>call(model,'search_read',[domain],{fields,limit});
const write=(model,id,values)=>call(model,'write',[[id],values]);
const hash=value=>createHash('sha256').update(value).digest('hex');
const company=()=>{const id=context.getStore()?.company;if(!id)throw new Error('Selecciona una compañía');return id;};
const scope=()=>context.getStore()?.company?[['company_id','=',company()]]:[];
const escapeHtml=v=>String(v||'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function asana(path, options = {}) {
  const response = await fetch(`https://app.asana.com/api/1.0${path}`, {
    ...options,
    headers: {
      Authorization: `Bearer ${env("ASANA_TOKEN")}`,
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(`Asana respondió ${response.status}`);
  return result;
}

const safeText = (value, max = 250) => String(value || "").trim().slice(0, max);

function parseInput(event) {
  let input = event.queryStringParameters || {};
  if (event.httpMethod === "POST") {
    try { input = JSON.parse(event.body || "{}"); } catch { input = {}; }
  }
  const type = safeText(input.event, 20).toLowerCase();
  const id = safeText(input.id, 80);
  if (!ALLOWED_EVENTS.has(type) || !/^[a-zA-Z0-9-]{6,80}$/.test(id)) {
    throw new Error("Petición no válida");
  }
  return {
    type,
    canal:input.canal,
    recipientError:input.recipient_error===true,
    id,
    company: Number(input.company_id)||null,
    url: safeText(input.url, 4000),
    signature: safeText(input.sig, 100),
    empresa: safeText(input.empresa),
    correo: safeText(input.correo),
    campana: safeText(input.campana),
    messageId: safeText(input.message_id, 250),
    detalleError: safeText(input.detalle_error, 1000),
    estadoError: ["Error temporal", "Error permanente"].includes(input.estado_error)
      ? input.estado_error : "Error temporal",
    cuerpoRespuesta: safeText(input.cuerpo_respuesta, 12000),
    asuntoRespuesta: safeText(input.asunto_respuesta, 500),
    secret: safeText(input.secret, 200),
    fechaMensaje: safeText(input.fecha_mensaje, 80),
    telefono: safeText(input.telefono, 30),
    nombre: safeText(input.nombre),
    estado: safeText(input.estado, 40),
    modo: safeText(input.modo, 30),
    mensaje: safeText(input.mensaje, 80000),
    detalle: safeText(input.detalle, 8000),
    fechaPreparacion: safeText(input.fecha_preparacion, 80),
    actualizado: safeText(input.actualizado, 80),
    excluido: input.excluido === true,
    correoAsociado: safeText(input.correo_asociado),
    seguimientoCorreo: safeText(input.seguimiento_correo, 80),
    fechaEnvio: safeText(input.fecha_envio, 80),
  };
}


const FIELDS=['stage_id','active','probability','team_id','company_id','id','partner_id','name','x_campaign_name','x_campaign_email','x_campaign_wa','x_campaign_email_id','x_campaign_wa_id','x_campaign_status','x_campaign_excluded'];
const decode=(row,channel)=>{try{return JSON.parse(row?.['x_campaign_'+channel]||'{}');}catch{throw new Error('Datos de campaña dañados');}};
async function unique(domain) {
 const rows=await search('crm.lead',[...scope(),...domain],FIELDS);
 if(rows.length>1) throw new Error('Hay registros CRM duplicados; revisarlos antes de sincronizar');
 return rows[0]||null;
}
async function byId(id,channel='email') {return unique([['x_campaign_'+channel+'_id','=',id]]);}
async function partner(data) {
 if(sharedService){
  const e={company_id:company(),correo:(data.correo||data.correoAsociado||'').trim().toLowerCase(),telefono:normalPhone(data.telefono),nombre:data.nombre||data.empresa};
  const identity=await sharedService.identity(e,true,true);
  if(identity.blocked)throw Error('Contacto dado de baja');
  const flags=await search('res.partner',[['id','=',identity.contact.id]],['x_campaign_blocked'],1);
  if(flags[0]?.x_campaign_blocked)throw Error('Contacto excluido de campañas');
  return identity.contact;
 }

 const email=(data.correo||data.correoAsociado||'').trim().toLowerCase();
 const phone=data.telefono||'';
 if(!email&&!phone) throw new Error('Falta correo o teléfono del contacto');
 const domain=[ '|',['company_id','=',false],['company_id','=',company()] ];
 let rows=email?await search('res.partner',[...domain,['email','=ilike',email]],['id','email','phone','x_campaign_blocked']):[];
 if(!rows.length&&phone) rows=await search('res.partner',[...domain,['phone','=',phone]],['id','email','phone','x_campaign_blocked']);
 if(rows.length>1) throw new Error('Contacto duplicado en Odoo; requiere revisión');
 if(rows.length) return rows[0];
 const id=await call('res.partner','create',[{name:data.nombre||data.empresa||email||phone,email:email||false,phone:phone||false,company_id:company()}]);
 return {id,email,phone,x_campaign_blocked:false};
}
async function ensure(data,channel) {
 let row=await byId(data.id,channel);
 if(row) return row;
 // Ambos canales comparten oportunidad por campaña y contacto.
 if(channel==='wa'&&data.seguimientoCorreo) row=await byId(data.seguimientoCorreo);
 const contact= row?null:await partner(data);
 if(!row) row=await unique([['partner_id','=',contact.id],['x_campaign_name','=',data.campana]]);
 if(row&&row['x_campaign_'+channel+'_id']&&row['x_campaign_'+channel+'_id']!==data.id)
   throw new Error('Ya existe otro envío de este canal para el contacto y campaña; no se sobrescribe');
 const values={['x_campaign_'+channel+'_id']:data.id};
 if(row){await write('crm.lead',row.id,values);return {...row,...values};}
 if(sharedService)await sharedService.claimCreation('campaign-lead/'+hash(`${company()}|${contact.id}|${data.campana}`));
 const id=await call('crm.lead','create',[{...values,name:`${data.campana||'Campaña'} - ${data.empresa||data.nombre||contact.email||contact.phone}`,
 type:'opportunity',partner_id:contact.id,email_from:contact.email||false,phone:contact.phone||false,
 company_id:company(),x_campaign_name:data.campana,
 ...(process.env.ODOO_TEAM_ID?{team_id:Number(process.env.ODOO_TEAM_ID)}:{})}]);
 return {id,company_id:company(),partner_id:[contact.id],...values,x_campaign_name:data.campana};
}
function summary(email,wa) {
 const states=[email.Estado,wa.Estado].filter(Boolean);
 if(states.includes('Respondido'))return 'Respondido';
 if(states.some(s=>['Error permanente','Buscar otro correo'].includes(s)))return 'Error permanente';
 if(states.some(s=>['Error temporal','Incierto'].includes(s)))return 'Revisar';
 if(states.includes('Sin respuesta'))return 'Sin respuesta';
 if(email['Primer clic']||wa['Primer clic'])return 'Abierto';
 if(email['Primera apertura'])return 'Visto';
 if(states.some(s=>['Enviado','Enviado Web'].includes(s)))return 'Enviado';
 if(states.includes('Omitido'))return 'Omitido';
 return 'Pendiente';
}
async function stages(create=false){
 const fields=await call('crm.stage','fields_get',[],{attributes:['type']});
 const missing=[];
 for(const [name,sequence] of [['Visto',10],['Abierto',20]]){
 const rows=await search('crm.stage',[['name','=ilike',name],...(fields.team_ids?[['team_ids','=',false]]:fields.team_id?[['team_id','=',false]]:[])],['id'],2);
 if(rows.length>1)throw new Error('Etapas duplicadas: '+name);
 if(!rows.length){missing.push(name);if(create)await call('crm.stage','create',[{name,sequence,...(fields.team_ids?{team_ids:[[5,0,0]]}:fields.team_id?{team_id:false}:{})}]);}
 }
 return {missing_stages:create?[]:missing};
}
async function advance(row,status){
 // No reabrir oportunidades perdidas ni mover las ganadas o trabajadas manualmente.
 if(row.active===false||Number(row.probability)===100)return;
 if(status==='Error permanente'){
 await call('crm.lead','action_set_lost',[[row.id]]);
 return;
 }
 if(!['Visto','Abierto'].includes(status))return;
 const fields=await call('crm.stage','fields_get',[],{attributes:['type']});
 const team=Array.isArray(row.team_id)?row.team_id[0]:row.team_id;
 let candidates=[];
 if(team&&(fields.team_ids||fields.team_id))candidates=await search('crm.stage',[['name','=ilike',status],fields.team_ids?['team_ids','in',[team]]:['team_id','=',team]],['id'],2);
 if(!candidates.length)candidates=await search('crm.stage',[['name','=ilike',status],...(fields.team_ids?[['team_ids','=',false]]:fields.team_id?[['team_id','=',false]]:[])],['id'],2);
 if(candidates.length!==1)throw new Error('Pulsa Preparar Odoo para crear las etapas Visto y Abierto, o revisa duplicados');
 const current=Array.isArray(row.stage_id)?row.stage_id[1]:'';
 if(current==='Abierto'&&status==='Visto')return;
 // Solo avanzar desde el inicio o desde las etapas de esta automatización.
 if(!['','Nuevo','Nueva','New','Enviado','Visto','Abierto'].includes(current))return;
 await write('crm.lead',row.id,{stage_id:candidates[0].id});
}
async function save(row,channel,fields) {
 const email=channel==='email'?fields:decode(row,'email');
 const wa=channel==='wa'?fields:decode(row,'wa');
 const status=summary(email,wa);
 const displayStatus=status==='Error permanente'?'Perdido':status;
 const description=[`Campaña: ${row.x_campaign_name||fields['Campaña']||''}`,`Resultado: ${displayStatus}`,
 'CORREO',...Object.entries(email).map(([k,v])=>`${k}: ${v??''}`),'WHATSAPP',...Object.entries(wa).map(([k,v])=>`${k}: ${v??''}`)].join('\n');
 await write('crm.lead',row.id,{['x_campaign_'+channel]:JSON.stringify(fields),x_campaign_status:displayStatus,
 description:'<pre>'+escapeHtml(description)+'</pre>'});
 row['x_campaign_'+channel]=JSON.stringify(fields);
 await advance(row,status);
}
async function saveWhatsApp(data){
 if(!/^\+[1-9]\d{7,14}$/.test(data.telefono)||!data.empresa||
 !['Pendiente','Abierto','Enviando','Incierto','Enviado Web','Omitido'].includes(data.estado))throw new Error('Registro de WhatsApp no válido');
 const row=await ensure(data,'wa');
 await save(row,'wa',{...decode(row,'wa'),'ID envío':data.id,Empresa:data.empresa,Nombre:data.nombre,'Teléfono':data.telefono,
 'Campaña':data.campana,Estado:data.estado,Mensaje:data.mensaje,Detalle:data.detalle,Modo:data.modo,
 'Fecha preparación':data.fechaPreparacion,'Última actualización':data.actualizado,'Fecha envío':data.fechaEnvio,
 'Correo asociado':data.correoAsociado,Excluido:data.excluido});
 if(data.excluido)await write('res.partner',row.partner_id[0],{x_campaign_blocked:true});
}

async function retireEmail(row,data){
 if(!sharedService){await write('res.partner',row.partner_id[0],{x_campaign_blocked:true});return;}
 const co=Array.isArray(row.company_id)?row.company_id[0]:row.company_id||company();
 const target=data.correo||decode(row,'email').Correo;
 const contact=await sharedService.one('res.partner',[['id','=',row.partner_id[0]]],['email'],co);
 if(!contact?.email||contact.email.trim().toLowerCase()!==String(target).trim().toLowerCase())return;
 await sharedService.channelFailure({failure:{contact_id:row.partner_id[0],canal:'correo',destino:target,tipo:'rebote',evidencia:(data.detalleError||'Rebote recibido del destinatario').slice(0,1500)}},co);
}

async function saveTracking(data){
 let row=await byId(data.id);
 if(!row&&data.type==='open')return {ignored:true};
 if(!row)row=await ensure(data,'email');
 const current=decode(row,'email'), now=new Date().toISOString();
 const fields={...current,'ID seguimiento':data.id,Empresa:data.empresa||current.Empresa,
 Correo:data.correo||current.Correo,'Campaña':data.campana||current['Campaña']};
 if(data.type==='sent'){
 // Reintentos de registro no reinician los 15 días ni borran una respuesta/rebote.
 fields['Fecha envío']=current['Fecha envío']||now;
 fields.Estado=current.Estado&&current.Estado!=='Pendiente'?current.Estado:'Enviado';
 if(data.messageId)fields['Message-ID']=data.messageId;
 }else if(data.type==='error'){
 fields.Estado=data.estadoError;fields['Detalle del error']=data.detalleError;
 if(data.messageId)fields['Message-ID']=data.messageId;
 }else{fields['Primera apertura']=current['Primera apertura']||now;fields['Última apertura']=now;fields.Aperturas=(current.Aperturas||0)+1;}
 await save(row,'email',fields);
 if(data.type==='error'&&(sharedService?data.recipientError:data.estadoError==='Error permanente'))await retireEmail(row,data);
}
async function allEmail(){
 let offset=0,rows=[];
 while(true){const page=await call('crm.lead','search_read',[[...scope(),['x_campaign_email_id','!=',false]]],{fields:FIELDS,limit:100,offset,order:'id asc'});
 rows.push(...page);if(page.length<100)return rows;offset+=100;}
}
async function processInbox(data){
 const rows=await allEmail();
 let matches=data.messageId?rows.filter(r=>decode(r,'email')['Message-ID']===data.messageId):[];
 if(!matches.length){matches=rows.filter(r=>String(decode(r,'email').Correo||'').toLowerCase()===data.correo.toLowerCase());}
 // No asignar una respuesta a una campaña arbitraria cuando falta correlación.
 if(matches.length!==1)return {matched:false,ambiguous:matches.length>1};
 const row=matches[0], fields=decode(row,'email');
 const now=new Date().toISOString(),date=Number.isNaN(Date.parse(data.fechaMensaje))?now:new Date(data.fechaMensaje).toISOString();
 if(data.type==='reply'){fields.Estado='Respondido';fields['Fecha respuesta']=date;fields['Cuerpo respuesta']=data.cuerpoRespuesta||data.asuntoRespuesta||'Respuesta sin texto';}
 else{fields.Estado=data.estadoError==='Error permanente'?'Buscar otro correo':'Error temporal';fields['Detalle del error']=data.detalleError;}
 await save(row,'email',fields);
 if(data.type==='reply'&&!fields['ID tarea Asana']){
 const due=new Date(date);due.setUTCDate(due.getUTCDate()+3);
 const claimKey='campaign-asana/'+row.id;
 const cached=sharedService?await sharedService.store.getWithMetadata(claimKey,{type:'json'}):null;
 if(cached?.data?.task_id){fields['ID tarea Asana']=cached.data.task_id;await save(row,'email',fields);}
 else {
 if(cached)throw Error('Creación de tarea anterior incierta: comprobar Asana antes de reintentar');
 if(sharedService)await sharedService.claimCreation(claimKey);
 const created=await asana('/tasks',{method:'POST',body:JSON.stringify({data:{
 name:`${row.x_campaign_name||'Campaña'} - ${fields.Empresa||data.correo}`,
 notes:`Correo: ${fields.Correo}\n\nCuerpo del correo:\n${fields['Cuerpo respuesta']}`,
 assignee:env('ASANA_ASSIGNEE_ID'),projects:[process.env.ASANA_CAMPAIGN_PROJECT_ID||env('ASANA_PROJECT_ID')],due_on:due.toISOString().slice(0,10)}})});
 if(!created.data?.gid)throw new Error('Asana no confirmó la tarea');
 fields['ID tarea Asana']=created.data.gid;
 if(sharedService)await sharedService.store.setJSON(claimKey,{task_id:created.data.gid,at:new Date().toISOString()});
 await save(row,'email',fields);
 }
 }
 if(data.type==='bounce')await retireEmail(row,data);
 return {matched:true,recordId:row.id};
}
async function sweepOverdue(){
 let updated=0;
 for(const row of await allEmail()){
 const fields=decode(row,'email');
 if(fields.Estado==='Enviado'&&Date.parse(fields['Fecha envío'])<=Date.now()-15*86400000){
 fields.Estado='Sin respuesta';await save(row,'email',fields);await write('crm.lead',row.id,{x_campaign_excluded:true});updated++;
 }}return {updated};
}
async function eligibility(data){
 if(sharedService){
  const e={company_id:company(),correo:(data.correo||data.correoAsociado||'').trim().toLowerCase(),telefono:normalPhone(data.telefono)};
  await sharedService.routeRemoved(e);
  const identity=await sharedService.identity(e);
  if(identity.blocked)return {allowed:false,reason:'Contacto dado de baja'};
  if(!identity.contact)return {allowed:true};
  const controls=await sharedService.search('crm.lead',[['company_id','=',company()],['partner_id','=',identity.contact.id],['active','=',true],['x_bot_control','in',['Humano','Pausado']]],['id'],company(),1);
  if(controls.length)return {allowed:false,reason:'Conversación bajo control humano o pausada'};
  const flags=await search('res.partner',[['id','=',identity.contact.id]],['x_campaign_blocked'],1);
  if(flags[0]?.x_campaign_blocked)return {allowed:false,reason:'Contacto excluido de campañas'};
  const row=await unique([['partner_id','=',identity.contact.id],['x_campaign_name','=',data.campana]]);
  if(row?.x_campaign_excluded)return {allowed:false,reason:'Sin respuesta; excluido de esta campaña'};
  const email=decode(row,'email'),wa=decode(row,'wa');
  const sent=(data.canal==='whatsapp'||data.telefono)?wa.Estado:email.Estado;
  if(['Enviado','Enviado Web','Respondido','Sin respuesta','Incierto','Enviando'].includes(sent))return {allowed:false,reason:'Este canal ya está enviado o pendiente de comprobar para esta campaña'};
  return {allowed:true};
 }

 const email=(data.correo||data.correoAsociado||'').toLowerCase();
 const domain=['|',['company_id','=',false],['company_id','=',company()]];
 const contacts=email?await search('res.partner',[...domain,['email','=ilike',email]],['id','x_campaign_blocked']):
 await search('res.partner',[...domain,['phone','=',data.telefono]],['id','x_campaign_blocked']);
 if(contacts.length>1)return {allowed:false,reason:'Contacto duplicado; revisar'};
 if(!contacts.length)return {allowed:true};
 if(contacts[0].x_campaign_blocked)return {allowed:false,reason:'Contacto excluido permanentemente'};
 const row=await unique([['partner_id','=',contacts[0].id],['x_campaign_name','=',data.campana]]);
 if(row?.x_campaign_excluded)return {allowed:false,reason:'Sin respuesta; excluido de esta campaña'};
 return {allowed:true};
}
function clickTarget(data){
 if(!data.company||!Number.isInteger(data.company))throw new Error('Compañía no válida');
 const expected=createHmac('sha256',env('MONITOR_SECRET')).update(`${data.id}\n${data.company}\n${data.url}`).digest('hex');
 const supplied=Buffer.from(data.signature),valid=Buffer.from(expected);
 if(supplied.length!==valid.length||!timingSafeEqual(supplied,valid))throw new Error('Enlace de seguimiento no válido');
 const url=new URL(data.url);
 if(!['https:','http:'].includes(url.protocol)||url.username||url.password)throw new Error('Destino no válido');
 return url.href;
}
async function clicked(data){
 const target=clickTarget(data);
 try{
 let row=await byId(data.id),channel='email';
 if(!row){row=await byId(data.id,'wa');channel='wa';}
 if(row){const fields=decode(row,channel),now=new Date().toISOString();
 fields['Primer clic']=fields['Primer clic']||now;fields['Último clic']=now;
 fields['Clics']=(fields['Clics']||0)+1;fields['Último enlace']=target;
 await save(row,channel,fields);}
 }catch(error){console.error('No se pudo registrar el clic:',error.message);}
 return {statusCode:302,headers:{Location:target,'Cache-Control':'no-store','Referrer-Policy':'no-referrer'},body:''};
}
const schema={'crm.lead':{
 x_campaign_name:['char','Campaña'],x_campaign_email_id:['char','ID seguimiento correo'],
 x_campaign_wa_id:['char','ID envío WhatsApp'],x_campaign_email:['text','Detalle correo'],
 x_campaign_wa:['text','Detalle WhatsApp'],x_campaign_status:['char','Resultado campaña'],
 x_campaign_excluded:['boolean','Excluido de esta campaña']},
 'res.partner':{x_campaign_blocked:['boolean','Excluido de campañas']}};
async function prepare(create=false){
 const missing=[];
 for(const [model,fields] of Object.entries(schema)){
 const existing=await call(model,'fields_get',[],{attributes:['type']});
 for(const [name,[type,label]] of Object.entries(fields)){
 if(existing[name]){if(existing[name].type!==type)throw new Error('Campo incompatible: '+name);continue;}
 missing.push(name);
 if(create){
 const models=await search('ir.model',[['model','=',model]],['id'],1);
 await call('ir.model.fields','create',[{model_id:models[0].id,name,field_description:label,ttype:type,state:'manual'}]);
 }
 }
 }
 if(create){
 for(const [model,names] of [['crm.lead',['x_campaign_name','x_campaign_status','x_campaign_excluded']],['res.partner',['x_campaign_blocked']]]){
 const name='campaign_api_'+model;
 if((await search('ir.ui.view',[['name','=',name]],['id'],1)).length)continue;
 const views=await call('ir.ui.view','search_read',[[['model','=',model],['type','=','form'],['inherit_id','=',false]]],{fields:['id'],limit:1,order:'priority,id'});
 if(views.length)await call('ir.ui.view','create',[{name,model,inherit_id:views[0].id,
 arch_db:'<data><xpath expr="//sheet" position="inside"><group string="Campañas">'+names.map(n=>'<field name="'+n+'"/>').join('')+'</group></xpath></data>'}]);
 }
 }
 const stageResult=await stages(create);
 return {ready:(create||missing.length===0)&&stageResult.missing_stages.length===0,missing:create?[]:missing,...stageResult};
}
async function bootstrap(create=false){
 const allowed=await allowedCompanies();
 const list=await search('res.company',[['id','in',allowed]],['id','name'],1000);
 return {backend:'odoo',version:'2-multiempresa',companies:list,...await prepare(create)};
}
const pixelResponse=()=>({statusCode:200,isBase64Encoded:true,body:PIXEL,headers:{'Content-Type':'image/gif','Cache-Control':'no-store'}});
const json=(statusCode,value)=>({statusCode,headers:{'Content-Type':'application/json'},body:JSON.stringify(value)});
async function handle(event){
 const pixel=event.httpMethod==='GET'&&event.queryStringParameters?.event==='open';
 try{
 const data=parseInput(event);
 if(data.type==='click'){
 if(event.httpMethod!=='GET')return json(405,{ok:false,error:'Método no válido'});
 return await clicked(data);
 }
 if(data.type!=='open'){
 const a=Buffer.from(data.secret),b=Buffer.from(env('MONITOR_SECRET'));
 if(event.httpMethod!=='POST'||a.length!==b.length||!timingSafeEqual(a,b))return json(403,{ok:false,error:'Acceso no autorizado'});
 }else if(!pixel)return json(403,{ok:false,error:'Acceso no autorizado'});
 let result={};
 if(['bootstrap','setup'].includes(data.type))return json(200,{ok:true,...await bootstrap(data.type==='setup')});
 if(['sent','error','whatsapp','eligibility'].includes(data.type)&&!context.getStore()?.company)throw new Error('Selecciona una compañía');
 if(data.type==='whatsapp_check'){await call('crm.lead','fields_get',[],{attributes:['type']});result={whatsapp:true,backend:'odoo'};}
 else if(data.type==='eligibility')result=await eligibility(data);
 else if(data.type==='whatsapp')await saveWhatsApp(data);
 else if(['reply','bounce'].includes(data.type))result=await processInbox(data);
 else if(data.type==='sweep')result=await sweepOverdue();
 else await saveTracking(data);
 return pixel?pixelResponse():json(200,{ok:true,...result});
 }catch(error){console.error('Seguimiento Odoo:',error.message);return pixel?pixelResponse():json(400,{ok:false,error:error.message});}
}

async function odooHandler(event){
 let input=event.queryStringParameters||{};
 if(event.httpMethod==='POST'){try{input=JSON.parse(event.body||'{}');}catch{}}
 const selected=Number(input.company_id)||null;
 return context.run({company:selected},()=>handle(event));
}


// Public endpoint only records opens and clicks; cannot send/create contacts or prepare Odoo.
export async function handler(event){
 const q=event.queryStringParameters||{};
 if(event.httpMethod!=='GET'||!['open','click'].includes(q.event))return json(405,{ok:false,error:'Solo seguimiento GET'});
 if(q.event==='open'){
  if(!/^[a-zA-Z0-9-]{6,80}$/.test(q.id||'')||!Number.isSafeInteger(Number(q.company_id))||Number(q.company_id)<=0)return pixelResponse();
  const secret=process.env.MONITOR_SECRET||'';
  if(!secret)return pixelResponse();
  const expected=createHmac('sha256',secret).update(`open\n${q.id}\n${Number(q.company_id)}`).digest('hex');
  const supplied=Buffer.from(q.sig||''),valid=Buffer.from(expected);
  if(supplied.length!==valid.length||!timingSafeEqual(supplied,valid)){
   if(process.env.ALLOW_LEGACY_UNSIGNED_OPENS!=='true'||q.sig)return pixelResponse();
  }
 }
 return odooHandler(event);
}
export function bindSharedService(service){sharedService=service;}
let sharedService=null;
