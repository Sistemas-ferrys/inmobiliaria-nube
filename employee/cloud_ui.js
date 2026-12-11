/* Cloud-only additions; all permissions remain enforced by the API. */
'use strict';
const originalShowDay=showDay;
showDay=function(day){
 originalShowDay(day);
 if(!me.cloud_profile||!calendarState.data?.can_edit||calendarState.data.employee.id!==me.id)return;
 const box=$('#calDay'),button=el('button','Revisar jornada según horario de Odoo');button.type='button';button.id='previewOdooPlan';
 button.onclick=async()=>{
  button.disabled=true;const target=el('section');target.id='odooPlan';box.querySelector('#odooPlan')?.remove();box.append(target);
  try{
   const plan=await api('/employee/calendar/plan?'+new URLSearchParams({day}));target.append(el('h3','Vista previa · '+plan.timezone));
   for(const p of plan.proposals)target.append(el('p',format(p.start,plan.timezone)+' → '+format(p.end,plan.timezone)));
   const label=el('label'),check=el('input');check.type='checkbox';label.append(check,document.createTextNode('Confirmo que estos tramos reflejan el trabajo que realmente he realizado.'));
   const submit=el('button','Solicitar corrección de estos tramos');submit.type='button';submit.disabled=true;check.onchange=()=>submit.disabled=!check.checked;
   const key=crypto.randomUUID();submit.onclick=async()=>{if(!check.checked)return;submit.disabled=true;try{
    const r=await api('/employee/calendar/plan',{day,fingerprint:plan.fingerprint,key,confirmed:true});
    const status=el('p',r.results.map(x=>'Tramo '+(x.index+1)+': '+(x.ok?'Solicitado para revisión':x.error)).join(' · '));status.setAttribute('role','status');target.append(status);
    if(r.all_confirmed){check.disabled=true;submit.textContent='Solicitudes guardadas';}else submit.disabled=false;
   }catch(e){target.append(el('p',e.message));submit.disabled=false;}};
   target.append(label,el('p','Se conserva el original. Otra persona autorizada debe aprobar; no se confirma trabajo futuro.'),submit);
  }catch(e){target.append(el('p',e.message));}finally{button.disabled=false;}
 };box.append(button);
};
const originalQueue=showCorrectionQueue;
showCorrectionQueue=async function(){
 if(!me.cloud_profile)return originalQueue();if(me.role!=='hr')return;
 let box=$('#correctionQueue');if(!box){box=el('div');box.id='correctionQueue';$('#approvalList').after(box);}box.replaceChildren(el('h2','Correcciones pendientes por empleado'));
 const groups=new Map();for(const r of await api('/manager/corrections')){if(!groups.has(r.employee))groups.set(r.employee,[]);groups.get(r.employee).push(r);}
 if(!groups.size)box.append(el('p','No hay correcciones pendientes.'));
 for(const [employee,rows] of groups){
  const card=el('article'),checks=[],person=calendarState.people.find(p=>p.id===employee);card.append(el('h3',person?.name||'Empleado autorizado'));
  for(const r of rows){const label=el('label'),check=el('input');check.type='checkbox';check.value=r.id;label.append(check,document.createTextNode(format(r.start_at)+' → '+format(r.end_at)+' · '+(r.reason||'Corrección')));checks.push(check);card.append(label);}
  for(const [decision,text] of [['approved','Aprobar seleccionadas'],['rejected','Rechazar seleccionadas']]){
   const b=el('button',text);b.type='button';b.onclick=async()=>{const ids=checks.filter(c=>c.checked).map(c=>c.value);if(!ids.length){notice('Selecciona al menos una solicitud del empleado.');return;}b.disabled=true;try{
    const result=await api('/manager/corrections/batch',{subject_id:employee,ids,decision,note:'Revisión agrupada por empleado'});notice(result.results.map(r=>r.ok?'Decisión guardada':r.error).join(' · '));await showCorrectionQueue();await refreshCalendar();
   }catch(e){notice(e.message);}finally{b.disabled=false;}};card.append(b);
  }box.append(card);
 }
};
const originalInitCalendar=initCalendar;
initCalendar=async function(){
 await originalInitCalendar();if(!me.cloud_profile)return;
 if(!$('#cloudArchive')){
  const details=el('details');details.id='cloudArchive';details.append(el('summary','Archivo de jornadas anteriores'));
  const form=el('form');for(const [name,text] of [['start','Desde'],['end','Hasta']]){const label=el('label',text),input=el('input');input.type='date';input.name=name;input.required=true;label.append(input);form.append(label);}
  const b=el('button','Consultar mi archivo'),out=el('div');out.setAttribute('role','status');form.append(b);details.append(form,out);$('#history').append(details);
  form.onsubmit=async e=>{e.preventDefault();b.disabled=true;try{const p=new URLSearchParams(new FormData(form));const r=await api('/employee/archive?'+p);out.replaceChildren();for(const d of r.days)out.append(el('p',d.date+' · '+hours(d.worked_seconds)+' · Diferencia '+hours(d.difference_seconds)));}catch(e){out.textContent=e.message;}finally{b.disabled=false;}};
 }
 if(!$('#staffSearch')&&me.cloud_profile==='admin'){
  const label=el('label','Buscar empleado'),input=el('input');input.type='search';input.id='staffSearch';label.append(input);$('#staffCards').before(label);
  input.oninput=()=>{const query=input.value.toLocaleLowerCase('es');for(const card of $('#staffCards').children)card.hidden=!card.textContent.toLocaleLowerCase('es').includes(query);};
 }
};
