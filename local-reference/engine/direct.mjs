// Called by Python via stdin. There is no web server or hosted function.
import {Service} from './bot.mjs';
import {SQLiteStore} from './local-store.mjs';
import {createHash} from 'node:crypto';
let input='';process.stdin.setEncoding('utf8');
for await(const chunk of process.stdin){input+=chunk;if(input.length>80000)throw Error('Petición demasiado grande');}
try{
 const request=JSON.parse(input),directory=process.env.BOT_LOCAL_DATA;
 if(!directory)throw Error('Falta directorio de datos local');
 const namespace=createHash('sha256').update((process.env.ODOO_URL||'')+'|'+(process.env.ODOO_DB||'')).digest('hex')+'/';
 const service=new Service(globalThis.fetch,new SQLiteStore(directory,{namespace}));
 const result=await service.dispatch(request);
 process.stdout.write(JSON.stringify({ok:true,...result}));
}catch(error){
 let message=String(error.message||'Error del motor local');
 for(const key of ['ODOO_API_KEY','ASANA_TOKEN','BOT_ADMIN_SECRET','MONITOR_SECRET'])if(process.env[key])message=message.split(process.env[key]).join('[oculto]');
 process.stdout.write(JSON.stringify({ok:false,error:message}));process.exitCode=1;
}
