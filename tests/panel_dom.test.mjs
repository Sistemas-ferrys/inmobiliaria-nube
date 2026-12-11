import fs from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import {JSDOM} from 'jsdom';
const source=fs.readFileSync(new URL('../cloud/panel.html',import.meta.url),'utf8');
const script=fs.readFileSync(new URL('../cloud/panel.js',import.meta.url),'utf8');
const extra=fs.readFileSync(new URL('../cloud/panel-extra.js',import.meta.url),'utf8');
const workspace=fs.readFileSync(new URL('../cloud/workspace.js',import.meta.url),'utf8');
async function fixture(role='admin',options={}){
 const dom=new JSDOM(source,{url:'https://bot.example.test/',runScripts:'outside-only',pretendToBeVisual:true});const w=dom.window,requests=[],errors=[];
 w.HTMLElement.prototype.scrollIntoView=()=>{};w.setInterval=()=>0;w.prompt=()=>null;w.open=()=>{};w.navigator.clipboard={writeText:async()=>{}};w.addEventListener('error',e=>errors.push(e.message));
 const state={senders:[{id:'sender',channel:'whatsapp',company:24,external_id:'123',label:'Comercial'}],threads:[],events:[],campaigns:[],jobs:[],incidents:[],appointments:[],materials:[],followups:[],outbound:[]};
 const ops={assets:[{id:'a',company:24,reference:'P01',state:'approved',data:'{}',version:1}],documents:[],channels:[{id:'ch',company:24,name:'Grupo permitido',mode:'manual',kind:'whatsapp',config:'{}'}],publications:[],community_messages:[],email_replies:[],campaign_tracking:[],provider_observations:[],exclusions:[],ai_requests:[],crm_pending:[],scheduled_runs:[],users:[],integration_states:{Groq:'pending_configuration'},ai:{provider:'groq',model:'free-model',fallback:'none',fallback_model:'',daily_calls:100,monthly_calls:6000,daily_tokens:100000,rpm:10,output_tokens:900,free_account_confirmed:true}};
 const user={id:'user',username:'test',role,companies:[24],public_url:'https://bot.example.test'};Object.assign(state,options.state);Object.assign(ops,options.ops);
 w.fetch=async(path,requestOptions={})=>{const body=requestOptions.body?JSON.parse(requestOptions.body):null;requests.push({path,body});let data;
  if(options.routes?.[path])data=options.routes[path];
  else if(path==='/api/me')data=user;
  else if(path==='/api/state')data=state;
  else if(path==='/api/operations')data=ops;
  else if(path.startsWith('/api/workspace/inbox'))data={items:[],counts:{all:0,pending:0,human:0,portal:0,review:0},next_offset:null,coverage:'complete'};
  else if(path.startsWith('/api/workspace/campaign-metrics'))data={items:[]};
  else if(path==='/api/workspace/preferences')data={companies:[{id:24,name:'Empresa sintética'}],accounts:state.senders.map(s=>({...s,enabled:1})),routes:{},budget:{forecast_eur:0,authorized_eur:100},can_edit:role==='admin'};
  else if(path==='/api/intake/overview')data={entries:[],handoffs:[]};
  else if(requestOptions.method==='POST')data={ok:true,id:'saved'};
  else throw Error('Unexpected request '+path);
  return {ok:true,status:200,json:async()=>structuredClone(data)};
 };
 new vm.Script(script,{filename:'panel.js'}).runInContext(dom.getInternalVMContext());new vm.Script(extra,{filename:'panel-extra.js'}).runInContext(dom.getInternalVMContext());new vm.Script(workspace,{filename:'workspace.js'}).runInContext(dom.getInternalVMContext());for(let i=0;i<5;i++)await new Promise(resolve=>setImmediate(resolve));return {dom,w,requests,errors,state,ops,user};
}
test('all panel sections load without uncaught JavaScript errors',async()=>{const x=await fixture();assert.deepEqual(x.errors,[]);assert.match(x.w.document.querySelector('#userLabel').textContent,/test/);assert.match(x.w.document.querySelector('#serviceStates').textContent,/Pendiente/);x.dom.window.close()});
test('asset validation is preserved inside configuration with the actual import endpoint',async()=>{const x=await fixture();x.w.document.querySelector('[data-view="settings"]').click();assert.equal(x.w.document.querySelector('#settings').hidden,false);x.w.document.querySelector('#importAssets').click();await new Promise(r=>setImmediate(r));assert(x.requests.some(r=>r.path==='/api/manage/assets/import'&&r.body.company===24));x.dom.window.close()});
test('publication submit retains approval prerequisites and exact destination',async()=>{const x=await fixture();const f=x.w.document.querySelector('#publication');f.elements.text.value='Texto final';f.elements.geography.checked=true;f.elements.rules.checked=true;f.dispatchEvent(new x.w.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));const r=x.requests.find(r=>r.path==='/api/manage/publications');assert.equal(r.body.text,'Texto final');assert.equal(r.body.channel,'ch');assert.equal(r.body.config.geography_confirmed,true);assert.equal(r.body.config.rules_confirmed,true);x.dom.window.close()});
test('campaign form posts to persistent campaign endpoint',async()=>{const x=await fixture();const f=x.w.document.querySelector('#campaign');f.elements.name.value='Campaña real';f.elements.destinations.value='+34600111222';f.elements.text.value='Hola';f.elements.local_due.value='2026-12-01T10:00';f.elements.consent.checked=true;f.dispatchEvent(new x.w.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));const r=x.requests.find(r=>r.path==='/api/campaigns');assert.equal(r.body.sender,'sender');assert.equal(r.body.content.consent_confirmed,true);assert.deepEqual(r.body.destinations,['+34600111222']);x.dom.window.close()});
test('non-admin does not see integration administration',async()=>{const x=await fixture('editor');assert.equal(x.w.document.querySelector('#admin').hidden,true);assert.equal(x.w.document.querySelector('#secretConfig input').disabled,true);x.dom.window.close()});
test('older assets load from scoped pagination and disappear after company scope changes',async()=>{
 const old={id:'old',company:24,reference:'OLDER-24',state:'approved',data:'{}'};
 const x=await fixture('admin',{ops:{pagination:{assets:'cursor24'}},routes:{'/api/records/assets?limit=500&cursor=cursor24':{items:[old],next_cursor:null}}});
 [...x.w.document.querySelectorAll('button')].find(b=>b.textContent==='Cargar inmuebles anteriores').click();for(let i=0;i<5;i++)await new Promise(r=>setImmediate(r));
 assert.match(x.w.document.querySelector('#assetList').textContent,/OLDER-24/);
 x.user.companies=[26];x.ops.assets=[{id:'new',company:26,reference:'ONLY-26',state:'approved',data:'{}'}];await x.w.refresh();
 assert.doesNotMatch(x.w.document.querySelector('#assetList').textContent,/OLDER-24/);assert.match(x.w.document.querySelector('#assetList').textContent,/ONLY-26/);x.dom.window.close();
});
test('older conversations and preserved mail retry use actual API routes',async()=>{
 const x=await fixture('admin',{state:{pagination:{threads:'cursor24'}},ops:{mail_ingress:[{id:'receipt',account:'portal',uid:'9',state:'review',error:'ValueError'}]},routes:{'/api/records/threads?limit=500&cursor=cursor24':{items:[{id:'old',sender:'sender',destination:'FICTITIOUS-OLDER',control:'manual'}],next_cursor:null}}});
 [...x.w.document.querySelectorAll('button')].find(b=>b.textContent==='Cargar conversaciones anteriores').click();for(let i=0;i<5;i++)await new Promise(r=>setImmediate(r));
 assert.match(x.w.document.querySelector('#threadList').textContent,/FICTITIOUS-OLDER/);
 [...x.w.document.querySelector('#mailReviewList').querySelectorAll('button')].find(b=>b.textContent==='Reprocesar copia conservada').click();await new Promise(r=>setImmediate(r));
 assert(x.requests.some(r=>r.path==='/api/manage/mail/retry'&&r.body.id==='receipt'));assert.deepEqual(x.errors,[]);x.dom.window.close();
});
test('simplified navigation and nested workflows preserve API permissions',async()=>{const x=await fixture();const labels=[...x.w.document.querySelectorAll('#navigation button')].map(n=>n.textContent.replace(/[⌂☷↗⚙]/g,'').trim());assert.deepEqual(labels,['Inicio','Conversaciones','Campañas','Configuración']);assert.equal(x.w.document.querySelector('#capture').closest('#compatibility').hasAttribute('inert'),true);assert(x.w.document.querySelector('#personalLink'));assert.equal(x.w.document.querySelector('#calendar').hidden,true);assert.equal(x.w.document.querySelector('#leads').hidden,true);assert.equal(x.w.document.querySelector('#diffusion').closest('.view').id,'campaigns');assert.equal(x.w.document.querySelector('#channels').closest('.view').id,'settings');assert.equal(x.w.document.querySelector('#documentUploadBox').hidden,true);x.dom.window.close();});

test('unified inbox renders customer text safely, clears notices, and changes real attention control',async()=>{
 const item={id:'thread:t1',thread:'t1',kind:'thread',company:24,name:'Contacto sintético',destination:'+34600111222',channel:'whatsapp',origin:'Idealista',control:'automatic',reference:'REF-1',pending:true,review:false,sync:'pending',preview:'Consulta sintética',updated:'2026-11-17T08:00:00Z'};
 const x=await fixture('editor',{routes:{'/api/workspace/inbox?filter=all&q=&offset=0':{items:[item],counts:{all:1,pending:1,human:0,portal:1,review:0},next_offset:null},'/api/workspace/conversation?id=thread%3At1':{item,messages:[{id:'m1',role:'customer',text:'<img src=x onerror=alert(1)>',at:'2026-11-17T08:00:00Z',state:'pending'}],can_reply:false}}});
 x.w.notice('Aviso anterior');x.w.document.querySelector('[data-view="threads"]').click();for(let i=0;i<5;i++)await new Promise(r=>setImmediate(r));
 assert.equal(x.w.document.querySelector('#message').textContent,'');x.w.document.querySelector('.ux-thread').click();for(let i=0;i<5;i++)await new Promise(r=>setImmediate(r));
 assert.match(x.w.document.querySelector('#uxChatMessages').textContent,/<img/);assert.equal(x.w.document.querySelector('#uxChatMessages img'),null);assert.equal(x.w.document.querySelectorAll('#uxChatHeader select').length,1);
 const select=x.w.document.querySelector('#uxChatHeader select');select.value='human';select.dispatchEvent(new x.w.Event('change'));for(let i=0;i<5;i++)await new Promise(r=>setImmediate(r));
 assert(x.requests.some(r=>r.path==='/api/threads/control'&&r.body.id==='t1'&&r.body.control==='human'));assert.equal(x.w.document.querySelector('#binding').closest('#compatibility').hasAttribute('inert'),true);x.dom.window.close();
});

test('six-step campaign validates audience before review and saves a persistent draft',async()=>{
 const x=await fixture('editor',{routes:{'/api/contacts/import':{destinations:['+34600111222'],contacts:{},skipped_rows:[]}}});
 const d=x.w.document;d.querySelector('#uxNewCampaign').click();for(let i=0;i<5;i++)await new Promise(r=>setImmediate(r));
 d.querySelector('#uxWizardNext').click();d.querySelector('#uxWizardDestinations').value='+34600111222';d.querySelector('#uxWizardNext').click();d.querySelector('.ux-wizard-account[data-channel="whatsapp"]').value='sender';d.querySelector('#uxWizardNext').click();
 d.querySelector('#uxWizardName').value='Campaña sintética';d.querySelector('#uxWizardMessage').value='Mensaje sintético. BAJA';d.querySelector('#uxWizardNext').click();for(let i=0;i<5;i++)await new Promise(r=>setImmediate(r));
 assert.match(d.querySelector('#uxWizardReview').textContent,/1 por WhatsApp/);d.querySelector('#uxWizardConsent').checked=true;d.querySelector('#uxWizardNext').click();d.querySelector('#uxWizardDue').value='2027-01-10T10:00';d.querySelector('#uxCampaignWizard').dispatchEvent(new x.w.Event('submit',{bubbles:true,cancelable:true}));for(let i=0;i<8;i++)await new Promise(r=>setImmediate(r));
 const created=x.requests.find(r=>r.path==='/api/campaigns');assert(created);assert.equal(created.body.company,24);assert.equal(created.body.content.channel_senders.whatsapp,'sender');assert.deepEqual(created.body.destinations_by_channel.whatsapp,['+34600111222']);assert(!x.requests.some(r=>r.path.includes('/approve')));x.dom.window.close();
});

test('comparison keeps unknown metrics separate from simulated outcomes',async()=>{
 const metric={id:'c',name:'Campaña sintética',state:'processed',due:'2026-11-17T08:00:00Z',recipients:10,accepted:2,read:null,delivered:null,responses:null,interested:null,leads:null,conversions:null,cost:null,simulated:3};
 const x=await fixture('editor',{routes:{'/api/workspace/campaign-metrics?limit=3':{items:[metric]},'/api/workspace/campaign-metrics?limit=5':{items:[metric]}}});x.w.document.querySelector('[data-view="campaigns"]').click();for(let i=0;i<5;i++)await new Promise(r=>setImmediate(r));
 const chart=x.w.document.querySelector('#uxCampaignChart');assert.match(chart.textContent,/Lecturas notificadas: Sin dato/);assert.match(chart.textContent,/3 resultados simulados, excluidos/);const select=x.w.document.querySelector('#uxMetricLimit');select.value='5';select.dispatchEvent(new x.w.Event('change'));for(let i=0;i<5;i++)await new Promise(r=>setImmediate(r));assert(x.requests.some(r=>r.path==='/api/workspace/campaign-metrics?limit=5'));x.dom.window.close();
});

test('publication guide preserves preview and cannot skip permission review',async()=>{
 const x=await fixture('editor'),d=x.w.document;d.querySelector('#uxPublicationNext').click();d.querySelector('#uxPublicationNext').click();const f=d.querySelector('#publication');f.elements.text.value='Publicación sintética';d.querySelector('#uxPublicationNext').click();assert.match(d.querySelector('#uxPublicationPreview').textContent,/Publicación sintética/);d.querySelector('#uxPublicationNext').click();d.querySelector('#uxPublicationNext').click();assert.match(d.querySelector('#uxPublicationStatus').textContent,/Revisa|Completa/);assert.equal(d.querySelector('[data-publication-step="5"]').hidden,true);assert(!x.requests.some(r=>r.path==='/api/manage/publications/approve'));x.dom.window.close();
});

test('AI settings save provider, company, fallback privacy and cost limits without keys',async()=>{
 const x=await fixture();const f=x.w.document.querySelector('#aiConfig');
 f.elements.company.value='24';f.elements.provider.value='openai';f.elements.model.value='model-primary';
 f.elements.fallback.value='claude';f.elements.fallback_model.value='model-alternative';f.elements.fallback_privacy_approved.checked=true;
 for(const [key,value] of Object.entries({monthly_tokens:3000000,daily_cost_microusd:1000000,monthly_cost_microusd:10000000,input_microusd_per_million:100000,output_microusd_per_million:400000}))f.elements[key].value=String(value);
 f.dispatchEvent(new x.w.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
 const saved=x.requests.find(r=>r.path==='/api/manage/admin/ai');assert(saved);assert.equal(saved.body.company,24);assert.equal(saved.body.provider,'openai');assert.equal(saved.body.fallback,'claude');assert.equal(saved.body.fallback_privacy_approved,true);assert.equal(saved.body.monthly_cost_microusd,10000000);assert.equal(Object.keys(saved.body).some(k=>/secret|api_key|token_env/.test(k)),false);x.dom.window.close();
});
