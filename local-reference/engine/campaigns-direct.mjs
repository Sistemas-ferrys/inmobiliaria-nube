// Private stdin bridge; no web server, no hosting, no keys in command-line arguments.
import {Service,exclusive} from './bot.mjs';
import {SQLiteStore} from './local-store.mjs';
import {handler,bindSharedService} from './campaigns.mjs';
import {createHash,randomUUID} from 'node:crypto';
let raw='';process.stdin.setEncoding('utf8');
for await(const chunk of process.stdin){raw+=chunk;if(raw.length>200000)throw Error('Petición demasiado grande');}
try{
 const input=JSON.parse(raw),directory=process.env.BOT_LOCAL_DATA;
 if(!directory)throw Error('Falta directorio local de coordinación');
 const namespace=createHash('sha256').update((process.env.ODOO_URL||'')+'|'+(process.env.ODOO_DB||'')).digest('hex')+'/';
 const store=new SQLiteStore(directory,{namespace});
 bindSharedService(new Service(globalThis.fetch,store));
 // A fresh in-process value, never transmitted to an external HTTP endpoint.
 process.env.MONITOR_SECRET=randomUUID();
 const response=await exclusive(store,()=>handler({httpMethod:'POST',body:JSON.stringify({...input,backend:'odoo',secret:process.env.MONITOR_SECRET})}));
 const result=JSON.parse(response.body);
 if(response.statusCode!==200||!result.ok)throw Error(result.error||'Odoo no confirmó la operación');
 process.stdout.write(JSON.stringify(result));
}catch(error){
 let message=String(error.message||'Error local');
 for(const key of ['ODOO_API_KEY','ASANA_TOKEN','MONITOR_SECRET'])if(process.env[key])message=message.split(process.env[key]).join('[oculto]');
 process.stdout.write(JSON.stringify({ok:false,error:message}));process.exitCode=1;
}
