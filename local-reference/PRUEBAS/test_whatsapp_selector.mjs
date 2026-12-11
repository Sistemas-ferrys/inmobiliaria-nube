import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
const code=readFileSync(new URL('../campanas/ARCHIVOS_INTERNOS_NO_MODIFICAR/web_sender.py',import.meta.url),'utf8');
const script=code.split('    def _botones_envio(self):')[1].match(/execute_script\(r"""([\s\S]*?)"""\)/)[1];
test('WhatsApp accepts actual Enviar 1 seleccionado button without data-icon; rejects hidden/disabled/chat controls',()=>{
 function button(label,extra={}){
  return {getAttribute:key=>key==='aria-label'?label:key==='aria-disabled'?(extra.disabled?'true':'false'):null,
   getClientRects:()=>extra.hidden?[]:[{}],closest:selector=>selector==='button,[role="button"]'?null:selector.startsWith('.message-out')&&extra.chat?{}:null,...extra};
 }
 for(const label of ['Enviar 1 seleccionado','Enviar 2 seleccionados','Enviar 1 seleccionada','Send 1 selected','Enviar','Send message']){
  const good=button(label),disabled=button(label,{disabled:true}),hidden=button(label,{hidden:true}),chat=button(label,{chat:true}),wrong=button('Enviar contacto a otra conversación');
  const result=runInNewContext('(function(){'+script+'})()',{
    document:{querySelectorAll:()=>[good,disabled,hidden,chat,wrong]},getComputedStyle:()=>({visibility:'visible'})});
  assert.equal(result.length,1,label);assert.equal(result[0],good,label);
 }
});
