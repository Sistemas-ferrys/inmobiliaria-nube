import fs from 'node:fs';import vm from 'node:vm';import test from 'node:test';import assert from 'node:assert/strict';import {JSDOM} from 'jsdom';
async function fixture(role='employee'){
 const dom=new JSDOM(fs.readFileSync('employee/portal.html','utf8'),{url:'https://localhost:8444',runScripts:'outside-only'}),w=dom.window,calls=[];w.HTMLElement.prototype.scrollIntoView=()=>{};
 const person={id:'employee-1',name:'Persona sintética',company:24,odoo_id:100};const summary={...person,role,csrf:'synthetic',state:'exit',intervals:[],events:[],requests:[],leave_types:[],balances:[],timezone:'Europe/Madrid',sync_pending:0};
 w.fetch=async(path,options={})=>{calls.push({path,body:options.body?JSON.parse(options.body):null});const u=new URL(path,'https://localhost:8444');let data;
 if(path==='/employee/me/summary')data=summary;
 else if(path==='/employee/calendar/people')data=[person];
 else if(path==='/manager/approvals'||path==='/manager/corrections')data=[];
 else if(u.pathname==='/employee/calendar'){
 const start=new Date(u.searchParams.get('start')+'T12:00Z'),end=new Date(u.searchParams.get('end')+'T12:00Z'),days=[];
 for(const d=new Date(start);d<=end;d.setUTCDate(d.getUTCDate()+1))days.push({date:d.toISOString().slice(0,10),expected_seconds:28800,worked_seconds:0,difference_seconds:-28800,break_seconds:0,incomplete:[],holiday:false,absences:[],intervals:[],planned:[]});
 data={days,timezone:'Europe/Madrid',employee:person,expected_seconds:28800*days.length,worked_seconds:0,difference_seconds:-28800*days.length,incomplete_count:0,corrections:[],incidents:[],can_edit:role!=='accountant',can_manage:role==='hr',schedule_version:0};
 }else if(u.pathname==='/employee/calendar/corrections')data={id:'request',state:'requested'};
 else if(path==='/manager/weekly-review')data=[];
 else if(u.pathname==='/accounting/hours')data={reports:[],totals:[]};
 else if(options.method==='POST')data={ok:true};else throw Error('Unexpected '+path);
 return {ok:true,status:200,json:async()=>structuredClone(data)};};
 for(const name of ['portal.js','management.js'])new vm.Script(fs.readFileSync('employee/'+name,'utf8')).runInContext(dom.getInternalVMContext());
 for(let i=0;i<15;i++)await new Promise(r=>setImmediate(r));
 return {dom,w,calls};
}
async function settle(){for(let i=0;i<8;i++)await new Promise(r=>setImmediate(r));}
test('month navigation, week view, contextual form and legacy forms are hidden',async()=>{
 const x=await fixture(),d=x.w.document;d.querySelector('#calMonth').value='2026-11';d.querySelector('#calMonth').dispatchEvent(new x.w.Event('change'));await settle();
 assert.equal(d.querySelectorAll('#calGrid button').length,30);assert(d.querySelector('#legacyAttendance').hidden);assert(d.querySelector('#legacyAttendance').hasAttribute('inert'));
 d.querySelector('#calGrid button').click();[...d.querySelectorAll('#calDay button')].find(b=>b.textContent==='Añadir jornada olvidada').click();assert.equal(d.querySelector('#calEditor').hidden,false);
 d.querySelector('#calForm').elements.start.value='2026-11-01T09:00';d.querySelector('#calForm').elements.end.value='2026-11-01T17:00';d.querySelector('#calForm').dispatchEvent(new x.w.Event('submit',{cancelable:true,bubbles:true}));await settle();assert.match(d.querySelector('#calStatus').textContent,/pendiente de aprobación/);
 assert(x.calls.some(c=>c.path==='/employee/calendar/corrections'&&c.body.subject_id==='employee-1'));
 d.querySelector('#calMode').value='week';d.querySelector('#calMode').dispatchEvent(new x.w.Event('change'));await settle();assert.equal(d.querySelectorAll('#calGrid button').length,7);x.dom.window.close();
});
test('multiple selected dates keep separate idempotency keys; accounting has no clock actions',async()=>{
 const account=await fixture('accountant');assert.equal(account.w.document.querySelector('#staffNav').hidden,false);assert.equal(account.w.document.querySelector('#runWeekly').hidden,true);assert.equal(account.w.document.querySelector('#calMultiple').disabled,true);account.dom.window.close();const x=await fixture(),d=x.w.document;
 d.querySelector('#calMultiple').checked=true;d.querySelectorAll('#calGrid button')[0].click();d.querySelectorAll('#calGrid button')[1].click();assert.equal(d.querySelector('#calBatch').hidden,false);
 const f=d.querySelector('#calBatchForm');f.elements.start.value='09:00';f.elements.end.value='17:00';f.dispatchEvent(new x.w.Event('submit',{cancelable:true,bubbles:true}));await settle();
 const writes=x.calls.filter(c=>c.path==='/employee/calendar/corrections');assert.equal(writes.length,2);assert.notEqual(writes[0].body.key,writes[1].body.key);x.dom.window.close();
});
