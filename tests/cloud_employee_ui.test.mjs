import fs from 'node:fs';import vm from 'node:vm';import test from 'node:test';import assert from 'node:assert/strict';import {JSDOM} from 'jsdom';
async function settle(){for(let i=0;i<20;i++)await new Promise(r=>setImmediate(r));}
async function fixture(profile='employee'){
 const dom=new JSDOM(fs.readFileSync('employee/portal.html','utf8'),{url:'https://hr.example.test',runScripts:'outside-only'}),w=dom.window,calls=[],errors=[];w.HTMLElement.prototype.scrollIntoView=()=>{};w.addEventListener('error',e=>errors.push(e.message));
 const person={id:'own',name:'Persona sintética',company:24,odoo_id:100,role:profile==='admin'?'hr':'employee'},summary={...person,cloud_profile:profile,csrf:'test',state:'exit',intervals:[],requests:[],leave_types:[],balances:[{type_id:1,name:'Vacaciones',unit:'day',state:'confirmed',remaining:22,available:20}],timezone:'Europe/Madrid'};
 w.fetch=async(path,opt={})=>{const body=opt.body?JSON.parse(opt.body):null;calls.push({path,body});const u=new URL(path,w.location.href);let data;
 if(u.pathname==='/employee/me/summary')data=summary;
 else if(u.pathname==='/employee/calendar/people')data=[person];
 else if(u.pathname==='/manager/approvals')data=[];
 else if(u.pathname==='/manager/corrections')data=[{id:'one',employee:'own',start_at:'2026-11-02T08:00:00Z',end_at:'2026-11-02T12:00:00Z'}];
 else if(u.pathname==='/employee/calendar')data={employee:person,timezone:'Europe/Madrid',days:[{date:'2026-11-02',expected_seconds:25200,worked_seconds:0,incomplete:[],planned:[],intervals:[],absences:[]}],corrections:[],incidents:[],can_edit:true,can_correct_direct:false};
 else if(u.pathname==='/employee/calendar/plan')data=body?{all_confirmed:true,results:[{index:0,ok:true}]}:{fingerprint:'test-fingerprint',timezone:'Europe/Madrid',proposals:[{start:'2026-11-02T08:00:00Z',end:'2026-11-02T12:00:00Z'},{start:'2026-11-02T14:00:00Z',end:'2026-11-02T17:00:00Z'}]};
 else if(u.pathname==='/manager/corrections/batch')data={all_confirmed:true,results:[{id:'one',ok:true}]};else throw Error('Unexpected '+path);
 return {ok:true,status:200,json:async()=>structuredClone(data)};};
 for(const name of ['portal.js','management.js','cloud_ui.js'])new vm.Script(fs.readFileSync('employee/'+name,'utf8')).runInContext(dom.getInternalVMContext());
 await settle();return {dom,w,calls,errors};}

test('Odoo schedule preview requires attestation and submits once',async()=>{
 const x=await fixture(),d=x.w.document;assert.deepEqual(x.errors,[]);assert.match(d.querySelector('#leaveBalances').textContent,/22 días restantes/);
 d.querySelector('#calGrid button').click();d.querySelector('#previewOdooPlan').click();await settle();const plan=d.querySelector('#odooPlan'),submit=plan.querySelector('button'),check=plan.querySelector('input');assert.equal(submit.disabled,true);
 assert.equal(x.calls.filter(c=>c.body&&c.path==='/employee/calendar/plan').length,0);check.checked=true;check.dispatchEvent(new x.w.Event('change'));submit.click();submit.click();await settle();
 const posts=x.calls.filter(c=>c.body&&c.path==='/employee/calendar/plan');assert.equal(posts.length,1);assert.equal(posts[0].body.confirmed,true);assert.equal(posts[0].body.fingerprint,'test-fingerprint');assert.equal(plan.querySelector('input').disabled,true);
 assert(d.querySelector('#cloudArchive'));assert.equal(d.querySelector('#staffSearch'),null);x.dom.window.close();});

test('cloud administration removes manager assignment and batches one employee',async()=>{
 const x=await fixture('admin'),d=x.w.document;assert.deepEqual(x.errors,[]);assert(!d.querySelector('#staffCards').textContent.includes('Guardar responsable'));assert(d.querySelector('#staffSearch'));
 const queue=d.querySelector('#correctionQueue'),b=[...queue.querySelectorAll('button')].find(x=>x.textContent==='Aprobar seleccionadas');b.click();await settle();assert.equal(x.calls.filter(c=>c.path==='/manager/corrections/batch').length,0);
 queue.querySelector('input').checked=true;b.click();await settle();const call=x.calls.find(c=>c.path==='/manager/corrections/batch');assert.deepEqual(call.body.ids,['one']);assert.equal(call.body.subject_id,'own');x.dom.window.close();});
