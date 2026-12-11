import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {join} from 'node:path';
export class SQLiteStore {
 constructor(directory,{python=process.env.BOT_PYTHON||(process.platform==='win32'?'python':'python3'),namespace=''}={}){this.path=join(directory,'coordination.sqlite');this.python=python;this.namespace=namespace;}
 call(action,key,extra={}){
  return new Promise((resolve,reject)=>{
   const child=spawn(this.python,[fileURLToPath(new URL('./sqlite_store.py',import.meta.url)),this.path],{stdio:['pipe','pipe','pipe'],windowsHide:true,env:{...process.env,PYTHONIOENCODING:'utf-8'}});
   let output='';child.stdout.setEncoding('utf8');child.stdout.on('data',data=>output+=data);child.stderr.resume();
   child.on('error',()=>reject(Error('No se pudo iniciar el almacenamiento local')));
   child.on('close',code=>{try{const value=JSON.parse(output);if(code||!value.ok)throw Error(value.error||'Error SQLite');resolve(value.result);}catch{reject(Error('Error en control SQLite local; no repetir envío'));}});
   child.stdin.on('error',()=>{});child.stdin.end(JSON.stringify({action,key:this.namespace+key,...extra}));
  });
 }
 getWithMetadata(key){return this.call('get',key);}
 setJSON(key,data,options={}){return this.call('set',key,{data,options});}
 delete(key){return this.call('delete',key);}
}
