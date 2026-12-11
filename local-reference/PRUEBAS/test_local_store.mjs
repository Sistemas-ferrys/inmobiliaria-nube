import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {SQLiteStore} from '../engine/local-store.mjs';
import {exclusive} from '../engine/bot.mjs';
async function folder(t){const p=await mkdtemp(join(tmpdir(),'bot-sqlite-'));t.after(()=>rm(p,{recursive:true,force:true}));return p;}
test('SQLite survives restart and isolates namespaces',async t=>{
 const p=await folder(t),a=new SQLiteStore(p,{namespace:'db-a/'});
 assert.equal((await a.setJSON('policy',{perfil:{nombre:'Equipo'}},{onlyIfNew:true})).modified,true);
 assert.deepEqual((await new SQLiteStore(p,{namespace:'db-a/'}).getWithMetadata('policy')).data,{perfil:{nombre:'Equipo'}});
 assert.equal(await new SQLiteStore(p,{namespace:'db-b/'}).getWithMetadata('policy'),null);
});
test('parallel claims authorize exactly one writer',async t=>{
 const p=await folder(t),stores=Array.from({length:8},()=>new SQLiteStore(p));
 const results=await Promise.all(stores.map(s=>s.setJSON('claim',{held:true},{onlyIfNew:true})));
 assert.equal(results.filter(r=>r.modified).length,1);
});
test('CAS version does not repeat after deletion and recreation',async t=>{
 const s=new SQLiteStore(await folder(t));await s.setJSON('k',{x:1});const old=await s.getWithMetadata('k');await s.delete('k');await s.setJSON('k',{x:2});
 assert.equal((await s.setJSON('k',{x:3},{onlyIfMatch:old.etag})).modified,false);
 assert.equal((await s.getWithMetadata('k')).data.x,2);
});
test('exclusive lock remains after interruption and releases after normal completion',async t=>{
 const s=new SQLiteStore(await folder(t));await s.setJSON('operator-lock',{locked:true,token:'interrupted'});
 await assert.rejects(()=>exclusive(s,async()=>42));await s.delete('operator-lock');
 assert.equal(await exclusive(s,async()=>42),42);assert.equal((await s.getWithMetadata('operator-lock')).data.locked,false);
});

test('SQLite preserves accents independently of Windows console encoding',async t=>{
 const s=new SQLiteStore(await folder(t)),before=process.env.PYTHONIOENCODING;
 process.env.PYTHONIOENCODING='ascii';
 try{
  const value={municipio:'Cádiz',texto:'Información: baño, ático y 185.000 €'};
  await s.setJSON('unicode',value);
  assert.deepEqual((await s.getWithMetadata('unicode')).data,value);
 }finally{if(before===undefined)delete process.env.PYTHONIOENCODING;else process.env.PYTHONIOENCODING=before;}
});
