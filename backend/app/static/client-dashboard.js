(() => {
 'use strict';
 const root=document.getElementById('diary-three-tables'),$=s=>root.querySelector(s),$$=s=>[...root.querySelectorAll(s)];
 const iso=i=>date(i).toISOString().slice(0,10),index=v=>Math.round((Date.parse(v)-date(0).getTime())/86400000);
 const escape=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const uiIcon=name=>'<svg viewBox="0 0 24 24" aria-hidden="true"><use href="/assets/ui-icons/lucide.svg#'+name+'"></use></svg>';
 $('[data-range-toggle]').innerHTML=uiIcon('calendar-days');
 $('[data-header-toggle]').innerHTML=uiIcon('chevron-down');
 $('[data-header-restore]').innerHTML=uiIcon('chevron-down');
 let headerHidden=false,inlineEdit=null;
 root.dashboardCanLeave=()=>!inlineEdit;
 const dailyStart=window.dashboardSource.tableFromIndex||0;
 let start=0,end=49,scale=50,heatCount=30,dailyCount=30,heatMode='portions';
 const toggles={bju:false,energy:false,workout:false};let columns=[],rangeAnchor=null,rangeMoved=false,rangeActive=false,pending=null,cellSelection=null;
 let edits=window.dashboardSource.edits;
 ensure(Math.max(50,dailyStart+30));
 function ensure(n){while(records.length<n)records.push({p:null,scores:null,div:null,total:null,weight:null,steps:null,kcal:null,protein:null,fat:null,carbs:null,training:null,trainingName:'',note:'',base:null,fixed:null,stepRate:null,trainingKnown:false});}
 const weekend=i=>[0,6].includes(date(i).getUTCDay()),monday=i=>date(i).getUTCDay()===1;
 const dateCell=i=>'<span class="day-number">'+(i+1)+'</span><span class="date-divider">·</span><span class="day-date">'+dayLabel(i)+'</span>';
 const selected=i=>i>=start&&i<=end;
 function sma(key,i,n){if(i<n-1)return null;return avg(records.slice(i-n+1,i+1).map(r=>r[key]).filter(Number.isFinite));}
 function expense(r){return [r.base,r.fixed,r.stepRate,r.steps,r.training].every(Number.isFinite)?r.base+r.fixed+r.steps*r.stepRate+r.training:null;}
 function setRange(a,b){if(!Number.isFinite(a)||!Number.isFinite(b))return;const lo=Math.max(0,Math.min(records.length-1,Math.min(a,b))),hi=Math.max(0,Math.min(records.length-1,Math.max(a,b)));if(start===lo&&end===hi)return;start=lo;end=hi;render();}
 function localControls(){const txt=dayLabel(start)+' — '+dayLabel(end);$$('[data-local-period]').forEach(e=>{e.textContent=txt;});}
 function renderRail(){const rail=$('.day-rail'),scroll=rail.scrollTop;const items=Array.from({length:scale},(_,i)=>'<button data-range-day="'+i+'" aria-label="День '+(i+1)+', '+dayLabel(i)+'" aria-pressed="'+selected(i)+'" class="'+(weekend(i)?'weekend ':'')+(monday(i)?'week-start ':'')+(i===start||i===end?'edge':'')+'">'+dateCell(i)+'</button>').join('');rail.innerHTML=items;rail.scrollTop=scroll;$('.header-days').style.setProperty('--visible-days',scale);$('.header-days').innerHTML=items.replace(/<span class="date-divider">.*?<\/span><span class="day-date">.*?<\/span>/g,'');syncSticky();}
 function renderSummary(){const chosen=records.slice(start,end+1).filter(r=>r.p),means=rules.map((r,j)=>avg(chosen.map(d=>d.scores[j]))),ceiling=Math.max(1,...means.filter(Number.isFinite).map(Math.abs));
 $('[data-total]').textContent=f(avg(chosen.map(r=>r.total)));$('[data-plus]').textContent=chosen.length?'+'+f(avg(chosen.map(r=>r.scores.reduce((s,v)=>s+Math.max(0,v),0)))):'';$('[data-minus]').textContent=f(avg(chosen.map(r=>r.scores.reduce((s,v)=>s+Math.min(0,v),0))));$('[data-filled]').textContent=chosen.length+' / '+(end-start+1);
 $('.summary tbody').innerHTML=rules.map((r,j)=>{const portion=avg(chosen.map(d=>d.p[j])),points=means[j];return '<tr><td>'+r[1]+' '+r[2]+'</td><td>'+f(portion)+'</td><td>'+f(portion===null?null:portion*r[3])+'</td><td class="points">'+f(points)+'</td><td><div class="track"><div class="bar '+(points<0?'negative':'')+'" style="width:'+(points===null?0:Math.abs(points)/ceiling*100)+'%"></div></div></td></tr>';}).join('');sizeTable($('.summary'));}
 function mark(j,v){if(j<5||[8,9,10].includes(j))return v===0?'zero':v<=1.5?'low':'';if(j===6)return v===0?'zero':v>2?'high':'';return j>=11&&v>2.5?'high':'';}
 function renderHeat(){const head='<colgroup><col style="width:94px"><col style="width:43px"><col style="width:42px">'+rules.map(()=>'<col>').join('')+'</colgroup><thead><tr><th rowspan="2">№ · Дата</th><th rowspan="2">DQS</th><th rowspan="2" class="separator diversity-head" title="Разнообразие"><span class="vertical-label">Разн.</span></th><th colspan="3">Растительные</th><th colspan="2">Белковые</th><th colspan="3">Жиры</th><th colspan="4">Гарниры</th><th colspan="5">Ограничиваемые</th></tr><tr>'+rules.map(r=>'<th title="'+r[2]+'"><button data-cat="'+r[0]+'" aria-label="'+r[2]+'">'+r[1]+'</button></th>').join('')+'</tr></thead>';
 $('.heat').innerHTML=head+'<tbody>'+records.slice(0,heatCount).map((r,i)=>'<tr class="'+(monday(i)?'week-start ':'')+(selected(i)?'':'outside')+'"><th class="date-cell '+(selected(i)?'in-range ':'')+(weekend(i)?'weekend':'')+'" data-range-day="'+i+'">'+dateCell(i)+'</th><td>'+f(r.total)+'</td><td class="separator '+(r.div===0?'div-low':'')+'">'+(r.div??'')+'</td>'+rules.map((c,j)=>'<td class="'+(r.p?mark(j,r.p[j]):'')+'" title="'+dayLabel(i)+' · '+c[2]+'">'+f(r.p?(heatMode==='portions'?r.p[j]:r.scores[j]):null)+'</td>').join('')+'</tr>').join('')+'</tbody>';
 $('[data-more-heat]').textContent=heatCount===30?'Ещё 20 дней':'Свернуть до 30';$$('[data-heat-mode]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.heatMode===heatMode)));sizeTable($('.heat'));}
 function getColumns(){const c=[{label:'№ · Дата',date:true},{label:'DQS',key:'total'},{label:'Вес, кг',key:'weight',digits:2,split:true},{label:'SMA 7',value:(r,i)=>sma('weight',i,7),digits:2,soft:true},{label:'Δ SMA',value:(r,i)=>{const a=sma('weight',i,7),b=sma('weight',i-7,7);return a===null||b===null?null:a-b;},digits:2},{label:'Шаги',key:'steps',digits:0,split:true},{label:'Пн–Вс',weekly:true,digits:0},{label:'Ккал',key:'kcal',digits:0,split:true}];
 if(toggles.bju)c.push({label:'Б, г',key:'protein',digits:0,split:true},{label:'Ж, г',key:'fat',digits:0},{label:'У, г',key:'carbs',digits:0});
 if(toggles.energy)c.push({label:'База',key:'base',split:true,digits:0},{label:'Доп.',key:'fixed',digits:0},{label:'Шаги ⓚ',value:r=>Number.isFinite(r.stepRate)&&Number.isFinite(r.steps)?r.stepRate*r.steps:null,digits:0},{label:'Расход',value:expense,digits:0},{label:'Дефицит',value:r=>expense(r)!==null&&r.kcal!==null?expense(r)-r.kcal:null,digits:0});
 if(toggles.workout)c.push({label:'Тренировка',key:'trainingName',text:true,edit:true,split:true},{label:'Трен. ⓚ',key:'training',digits:0,edit:true});
 c.push({label:'Комментарий',key:'note',text:true,note:true,split:true});return c;}
 const value=(c,r,i)=>c.key?r[c.key]:c.value?c.value(r,i):null;
 function renderDaily(){if(inlineEdit)return;columns=getColumns();const subset=records.slice(start,end+1);const widths=columns.map(c=>c.note?null:c.date?80:c.weekly?90:c.text?150:c.label.includes('Шаги')?88:c.label.includes('Вес')?82:c.label.includes('SMA')?70:78);let head='<colgroup>'+widths.map(w=>'<col'+(w?' style="width:'+w+'px"':'')+'>').join('')+'</colgroup><thead><tr>'+columns.map(c=>'<th class="'+(c.split?'split':c.soft?'soft':'')+'" title="'+(c.label==='Δ SMA'?'SMA веса сегодня минус SMA 7 дней назад':c.label==='Пн–Вс'?'Среднее шагов за календарную неделю, только записанные дни':c.label==='База'?'База из калькулятора с термическим эффектом пищи, ккал':c.key==='fixed'?'Фиксированная надбавка из калькулятора, ккал':c.label==='Шаги ⓚ'?'Расход на шаги по коэффициенту калькулятора, ккал':c.label==='Расход'?'Общий расход: база + надбавка + шаги + тренировки, ккал':c.label==='Дефицит'?'Общий расход минус съеденные калории, ккал':c.label==='Трен. ⓚ'?'Расход тренировки, ккал':c.label)+'">'+c.label+'</th>').join('')+'</tr><tr class="averages">'+columns.map(c=>{const values=c.date||c.text||c.weekly?[]:subset.map((r,j)=>value(c,r,start+j)).filter(Number.isFinite);return '<th title="'+values.length+' записей">'+(c.date?'Среднее →':c.weekly?'':f(avg(values),c.digits??1))+'</th>';}).join('')+'</tr></thead>';
 let body='';for(let i=dailyStart;i<dailyStart+dailyCount;i++){const r=records[i];body+='<tr class="'+(monday(i)?'week-start ':'')+(selected(i)?'':'outside')+'">';columns.forEach((c,j)=>{const cls=(c.split?'split ':c.soft?'soft ':'')+(c.note?'note ':'');if(c.date){body+='<th class="date-cell '+(selected(i)?'in-range ':'')+(weekend(i)?'weekend':'')+'" data-range-day="'+i+'">'+dateCell(i)+'</th>';return;}
 if(c.weekly){if(i!==dailyStart&&!monday(i))return;const stop=Math.min(dailyStart+dailyCount,i+(i===dailyStart?7-(date(i).getUTCDay()+6)%7:7)),weekMonday=i-(date(i).getUTCDay()+6)%7,from=Math.max(0,weekMonday),until=Math.min(records.length,weekMonday+7),known=records.slice(from,until).map(d=>d.steps).filter(Number.isFinite);body+='<td class="week-average" rowspan="'+(stop-i)+'" title="'+known.length+' заполненных дней · '+dayLabel(from)+' — '+dayLabel(until-1)+'">'+f(avg(known),0)+'</td>';return;}
 const v=value(c,r,i);body+='<td class="'+cls+(c.edit?'editing-cell':'')+'"'+(c.note?' tabindex="0" role="button" title="'+escape([r.note,r.source].filter(Boolean).join(' · '))+'"':'')+' data-row="'+i+'" data-col="'+j+'"'+(Number.isFinite(v)?' data-value="'+v+'"':'')+(c.note?' data-note-cell':'')+(c.edit?' data-edit="'+c.key+'" tabindex="0" role="button" aria-label="Изменить '+c.label+', '+dayLabel(i)+'"':'')+'>'+ (c.text?escape(v):c.key==='training'&&r.trainingEstimated&&Number.isFinite(v)?'≈ '+f(v,c.digits??1):c.key==='steps'&&r.stepsQualifier?escape(r.stepsQualifier)+' '+f(r.stepsLowerBound,0):f(v,c.digits??1))+(c.edit?'<button class="cell-history" data-cell-history="'+c.key+'" aria-label="История: '+c.label+', '+dayLabel(i)+'" title="История правок">'+uiIcon('undo-2')+'</button>':'')+'</td>';});body+='</tr>';}
 $('.data-table').style.minWidth=(widths.reduce((s,w)=>s+(w||145),0))+'px';$('.data-table').innerHTML=head+'<tbody>'+body+'</tbody>';sizeTable($('.data-table'));syncSticky();}
 let savedWidths={};let resizing=null;
 try{const parsed=JSON.parse(localStorage.getItem('client-dashboard-column-widths-v3')||'{}');if(parsed&&typeof parsed==='object'&&!Array.isArray(parsed))savedWidths=parsed;}catch{}
 function tableSpec(table){
  if(table.classList.contains('summary')){const available=Math.max(522,Math.min(800,$('#quality').clientWidth-24));return {id:'summary',keys:['category','portions','grams','score','bar'],defaults:[130,42,50,40,available-262],mins:[120,40,46,36,260],heads:[...table.tHead.rows[0].cells]};}
  if(table.classList.contains('heat'))return {id:'heat',fixed:true,keys:['date','DQS','div',...rules.map(r=>r[0])],defaults:[84,38,22,...rules.map(()=>27)],mins:[84,38,22,...rules.map(()=>27)],heads:[]};
  const width=c=>c.date?84:c.note?125:c.text?135:c.weekly?56:c.key==='total'?38:c.key==='weight'?55:c.label.includes('SMA')?54:c.key==='steps'?55:['protein','fat','carbs'].includes(c.key)?36:c.key==='training'?62:c.label==='Дефицит'?58:52;
  return {id:'daily',keys:columns.map(c=>c.label),defaults:columns.map(width),mins:columns.map(width),heads:[...table.tHead.rows[0].cells]};
 }
 function sizeTable(table){if(!table.tHead)return;const spec=tableSpec(table);let total=0;[...table.querySelectorAll('col')].forEach((col,i)=>{const key=spec.id+':'+spec.keys[i],saved=savedWidths[key],width=!spec.fixed&&Number.isFinite(saved)?Math.min(1600,Math.max(spec.mins[i],saved)):spec.defaults[i];col.style.width=width+'px';total+=width;const th=spec.heads[i];if(th&&!th.querySelector('.col-resizer')){const handle=document.createElement('span');handle.className='col-resizer';handle.dataset.resizeCol=i;handle.tabIndex=0;handle.setAttribute('role','separator');handle.setAttribute('aria-orientation','vertical');handle.setAttribute('aria-label','Ширина: '+(th.textContent.trim()||spec.keys[i]));handle.title='Потяните границу · двойной щелчок — исходная ширина';th.append(handle);}if(th)th.querySelector('.col-resizer').setAttribute('aria-valuenow',String(width));});table.style.width=total+'px';table.style.minWidth=total+'px';if(spec.id==='heat')$('#heat-section').style.width=(total+22)+'px';syncSticky();}
 function saveColumnWidths(){try{localStorage.setItem('client-dashboard-column-widths-v3',JSON.stringify(savedWidths));}catch{}}
 root.addEventListener('pointerdown',e=>{const h=e.target.closest('.col-resizer');if(!h||e.button!==0)return;e.preventDefault();e.stopPropagation();const table=h.closest('table'),spec=tableSpec(table),i=Number(h.dataset.resizeCol);resizing={table,spec,i,startX:e.clientX,startWidth:parseFloat(table.querySelectorAll('col')[i].style.width)};h.setPointerCapture(e.pointerId);document.body.classList.add('resizing-columns');},true);
 document.addEventListener('pointermove',e=>{if(!resizing)return;const r=resizing;savedWidths[r.spec.id+':'+r.spec.keys[r.i]]=Math.max(r.spec.mins[r.i],Math.min(1600,Math.round(r.startWidth+e.clientX-r.startX)));sizeTable(r.table);});
 document.addEventListener('pointerup',()=>{if(resizing){saveColumnWidths();resizing=null;document.body.classList.remove('resizing-columns');}});
 document.addEventListener('pointercancel',()=>{if(resizing){saveColumnWidths();resizing=null;document.body.classList.remove('resizing-columns');}});
 root.addEventListener('dblclick',e=>{const h=e.target.closest('.col-resizer');if(!h)return;const t=h.closest('table'),spec=tableSpec(t),i=Number(h.dataset.resizeCol);delete savedWidths[spec.id+':'+spec.keys[i]];saveColumnWidths();sizeTable(t);});
 root.addEventListener('keydown',e=>{const h=e.target.closest('.col-resizer');if(!h||!['ArrowLeft','ArrowRight'].includes(e.key))return;e.preventDefault();const t=h.closest('table'),spec=tableSpec(t),i=Number(h.dataset.resizeCol),w=parseFloat(t.querySelectorAll('col')[i].style.width);savedWidths[spec.id+':'+spec.keys[i]]=Math.max(spec.mins[i],Math.min(1600,w+(e.key==='ArrowRight'?8:-8)));sizeTable(t);saveColumnWidths();});
 function render(){ensure(Math.max(scale,dailyStart+dailyCount,50));$('[data-from]').value=iso(start);$('[data-to]').value=iso(end);$('[data-from]').min=$('[data-to]').min=iso(0);$('[data-from]').max=$('[data-to]').max=iso(records.length-1);$('[data-period-label]').textContent=dayLabel(start)+' — '+dayLabel(end);localControls();renderSummary();renderRail();renderHeat();renderDaily();draw();$('.float-stat').hidden=true;}
 function dialog(title,html){const d=$('#detail-dialog');$('.dialog-head h3').textContent=title;$('#detail-dialog .dialog-body').innerHTML=html;d.showModal();}
 $('#detail-dialog [data-close]').onclick=()=>$('#detail-dialog').close();$('#detail-dialog').onclick=e=>{if(e.target===$('#detail-dialog')){const b=e.target.getBoundingClientRect();if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)e.target.close();}};
 function syncSticky(){
  const days=$('.header-days'),rail=$('.header-range'),space=rail.clientWidth-16,gap=scale>70?0:1,width=Math.min(space,scale*22),cell=(width-gap*(scale-1))/scale;days.classList.remove('wrap-days');days.style.width=width+'px';days.style.setProperty('--day-gap',gap+'px');days.style.setProperty('--day-number-font',Math.min(11,cell/(String(scale).length*.7))+'px');
  const headerHeight=headerHidden?0:Math.ceil($('.app-header').getBoundingClientRect().height);
  root.style.setProperty('--app-header-height',headerHeight+'px');
  $$('.surface').forEach(section=>{const h=section.querySelector('.heading');if(!h)return;const full=section.classList.contains('fullscreen');section.style.setProperty('--section-table-top',(full?Math.ceil(h.getBoundingClientRect().height)-12:headerHeight+Math.ceil(h.getBoundingClientRect().height))+'px');});
 }
 window.addEventListener('resize',()=>{sizeTable($('.summary'));syncSticky();});
 function setHeaderHidden(on){
  headerHidden=on;root.classList.toggle('header-hidden',on);
  $('[data-header-toggle]').setAttribute('aria-pressed',String(on));
  $('[data-header-restore]').hidden=!on;syncSticky();draw();
  (on?$('[data-header-restore]'):$('[data-header-toggle]')).focus({preventScroll:true});
 }
 $('[data-header-toggle]').onclick=()=>setHeaderHidden(true);
 $('[data-header-restore]').onclick=()=>setHeaderHidden(false);
 $('[data-range-toggle]').onclick=e=>{const hidden=!$('.header-range').hidden;$('.header-range').hidden=hidden;e.currentTarget.setAttribute('aria-expanded',String(!hidden));e.currentTarget.setAttribute('aria-label',hidden?'Показать шкалу дней':'Скрыть шкалу дней');syncSticky();};
 const notes=$('#client-notes'),notesParent=notes.parentElement,drawer=$('#notes-drawer');
 $('[data-notes-open]').onclick=()=>{drawer.append(notes);$('[data-notes-close]').hidden=false;drawer.showModal();};
 $('[data-notes-close]').onclick=()=>drawer.close();
 drawer.addEventListener('close',()=>{notesParent.append(notes);$('[data-notes-close]').hidden=true;$('[data-notes-open]').focus({preventScroll:true});});
 drawer.addEventListener('click',e=>{if(e.target===drawer){const r=drawer.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)drawer.close();}});
 function history(day,key){return edits.filter(e=>e.day===day&&e.key===key).reverse().map(e=>'<div class="history-row"><b>'+escape(e.who)+'</b> · '+escape(e.before??'исходное')+' → '+escape(e.after??'пусто')+'<br><small>'+escape(new Date(e.at).toLocaleString('ru-RU'))+' · ручная правка</small></div>').join('')||'<p>Ручных правок пока нет.</p>';}
 function trainingDetails(r){return (r.trainingSessions||[]).map(s=>'<div class="history-row"><b>'+escape(s.start)+' · '+escape(s.type)+'</b><br>Чистое: '+f(s.moving_seconds/60,0)+' мин; общее: '+f(s.elapsed_seconds/60,0)+' мин<br>Калории: '+f(s.kcal_total)+' общие; '+(s.active_estimated?'≈ ':'')+f(s.kcal_active)+' активные'+(s.active_estimated?'<br>Оценка: общие − БМР '+f(s.basal_kcal_day)+' × '+(s.duration_basis==='moving'?'чистое':'общее')+' время / 24 ч':'')+(/^https?:\/\//.test(s.source_url||'')?'<br><a href="'+escape(s.source_url)+'" target="_blank" rel="noopener noreferrer">Источник тренировки</a>':'')+'</div>').join('');}
 function showTrainingHistory(day,key){dialog('История тренировки · '+dayLabel(day),'<div class="history-row"><b>Исходная запись</b> · '+escape(window.dashboardSource.original[day]?.[key]??'пусто')+'</div>'+trainingDetails(records[day])+history(day,key));}
 function editor(cell){
  if(inlineEdit)return;const day=Number(cell.dataset.row),key=cell.dataset.edit,r=records[day],isNumber=key==='training';
  const input=document.createElement('input'),message=document.createElement('span');
  input.type=isNumber?'number':'text';input.value=r[key]??'';input.setAttribute('aria-label','Изменить '+(isNumber?'калории тренировки':'название тренировки')+', '+dayLabel(day));
  if(isNumber){input.min='0';input.max='20000';input.step='1';}else input.maxLength=180;
  message.className='cell-edit-error';message.setAttribute('role','alert');
  cell.replaceChildren(input,message);cell.classList.add('is-editing');cell.removeAttribute('role');cell.removeAttribute('tabindex');
  const state=inlineEdit={day,key,input,saving:false};
  const cancel=()=>{if(state.saving)return;inlineEdit=null;renderDaily();};
  const commit=async()=>{
   if(state!==inlineEdit||state.saving)return;
   if(!input.checkValidity()){input.reportValidity();return;}
   const raw=input.value.trim(),after=isNumber?(raw===''?null:Number(raw)):raw;
   if(after===r[key]){cancel();return;}
   state.saving=true;input.disabled=true;message.textContent='';
   try{await window.dashboardSource.saveTraining(iso(day),key,after);edits.push({day,key,before:r[key],after,who:'Тренер',at:new Date().toISOString()});r[key]=after;if(isNumber)r.trainingEstimated=false;window.ClientDashboardData.refreshTrainingFact(r);inlineEdit=null;render();}
   catch(error){state.saving=false;input.disabled=false;message.textContent=error.message;input.focus();}
  };
  input.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();e.stopPropagation();commit();}if(e.key==='Escape'){e.preventDefault();e.stopPropagation();cancel();}});
  input.addEventListener('blur',commit);input.focus();input.select();
 }
 root.addEventListener('click',e=>{
  const all=e.target.closest('[data-all]');if(all){pending=null;setRange(0,records.length-1);return;}
  const h=e.target.closest('[data-cell-history]');if(h){showTrainingHistory(Number(h.closest('[data-row]').dataset.row),h.dataset.cellHistory);return;}
  const cell=e.target.closest('[data-edit]');if(cell&&!cellSelection?.moved&&!e.target.closest('input'))editor(cell);
  const note=e.target.closest('[data-note-cell]');if(note)dialog('Комментарий · '+dayLabel(Number(note.dataset.row)),'<p class="note-content">'+escape(records[Number(note.dataset.row)].note||'Комментария пока нет.')+'</p>');
  const cat=e.target.closest('[data-cat]');if(cat){const r=rules.find(r=>r[0]===cat.dataset.cat);dialog(r[1]+' '+r[2],'<p>Порции и баллы за выбранный период. Приблизительно '+f(r[3],0)+' г / мл в порции.</p>');}
 });
 document.addEventListener('keydown',e=>{
  if(e.altKey&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&e.code==='KeyQ'&&!e.repeat&&!e.target.closest('input,textarea,select,[contenteditable=true]')&&!root.querySelector('dialog[open]')){e.preventDefault();setHeaderHidden(!headerHidden);return;}
  if(e.key==='Escape'&&headerHidden&&!root.querySelector('dialog[open]')){setHeaderHidden(false);return;}
  const cell=e.target.closest('[data-edit],[data-note-cell]');if(cell&&!e.target.closest('input,button')&&(e.key==='Enter'||e.key===' ')){e.preventDefault();cell.click();}
  if(e.key==='Escape'){$('.float-stat').hidden=true;$$('.cell-selected').forEach(e=>e.classList.remove('cell-selected'));}
 });
 $('[data-scale]').onchange=e=>{scale=Math.min(100,Math.max(7,Math.round(Number(e.target.value)||50)));e.target.value=scale;ensure(scale);render();};
 for(const attr of ['from','to'])$('[data-'+attr+']').onchange=()=>{if($('[data-from]').value&&$('[data-to]').value)setRange(index($('[data-from]').value),index($('[data-to]').value));};
 $('[data-more-heat]').onclick=()=>{heatCount=heatCount===30?50:30;renderHeat();};$('[data-add-days]').onclick=()=>{dailyCount+=15;ensure(dailyStart+dailyCount);render();};$$('[data-toggle]').forEach(b=>b.onclick=()=>{toggles[b.dataset.toggle]=!toggles[b.dataset.toggle];b.setAttribute('aria-pressed',String(toggles[b.dataset.toggle]));renderDaily();});$$('[data-heat-mode]').forEach(b=>b.onclick=()=>{heatMode=b.dataset.heatMode;renderHeat();});
 $('[data-legend]').onclick=()=>dialog('Подсветка тепловой карты','<p>Фиолетовый: разнообразие не отмечено (0). Высокое разнообразие не подсвечивается.</p><p>Жёлтый: 0 порций фруктов, овощей, зелени, мяса, молочных продуктов, цельнозерновых, бобовых, картофеля или орехов. Зелёный: больше 0 и не больше 1,5 порции в этих категориях, кроме орехов.</p><p>Оранжевый: орехи больше 2 порций; другие гарниры, сладости, напитки, алкоголь, жареное или «Типа мясо» — больше 2,5 порции.</p><p>Белый: нет сигнала по этим порогам. Поэтому 0 в ограничиваемых категориях остаётся белым. Пустая ячейка — записи нет.</p>');
 root.addEventListener('pointerdown',e=>{const d=e.target.closest('[data-range-day]');if(!d||e.button!==0)return;rangeAnchor=Number(d.dataset.rangeDay);rangeActive=true;rangeMoved=false;e.preventDefault();});
 root.addEventListener('pointerover',e=>{const d=e.target.closest('[data-range-day]');if(rangeActive&&d&&Number(d.dataset.rangeDay)!==rangeAnchor){rangeMoved=true;setRange(rangeAnchor,Number(d.dataset.rangeDay));}});
 root.addEventListener('click',e=>{const d=e.target.closest('[data-range-day]');if(!d)return;const i=Number(d.dataset.rangeDay);if(rangeMoved){rangeMoved=false;pending=null;return;}if(e.shiftKey){setRange(start,i);pending=null;}else if(pending!==null){setRange(pending,i);pending=null;}else{pending=i;setRange(i,i);}});
 document.addEventListener('pointerup',()=>{rangeActive=false;if(cellSelection)cellSelection.dragging=false;});
 const daily=$('.data-table');
 function selectCells(row,col){const s=cellSelection;if(!s)return;s.endRow=row;s.endCol=col;s.moved=s.moved||row!==s.row||col!==s.col;const r0=Math.min(s.row,row),r1=Math.max(s.row,row),c0=Math.min(s.col,col),c1=Math.max(s.col,col),sets=new Map(),rects=[];daily.querySelectorAll('[data-row]').forEach(e=>{const r=Number(e.dataset.row),c=Number(e.dataset.col),on=r>=r0&&r<=r1&&c>=c0&&c<=c1;e.classList.toggle('cell-selected',on);if(on){rects.push(e.getBoundingClientRect());if(e.dataset.value!==undefined){if(!sets.has(c))sets.set(c,[]);sets.get(c).push(Number(e.dataset.value));}}});const tip=$('.float-stat');tip.textContent=[...sets].map(([c,a])=>columns[c].label+': '+f(avg(a),columns[c].digits??1)+' · '+a.length+' знач.').join('\n');tip.hidden=!sets.size;if(rects.length&&sets.size){const left=Math.min(...rects.map(r=>r.left)),right=Math.max(...rects.map(r=>r.right)),top=Math.min(...rects.map(r=>r.top)),bottom=Math.max(...rects.map(r=>r.bottom)),b=tip.getBoundingClientRect();let x=right+10,y=top;if(x+b.width>innerWidth-8){if(left-b.width-10>=8)x=left-b.width-10;else{x=Math.max(8,Math.min(left,innerWidth-b.width-8));y=top-b.height-10;if(y<8)y=bottom+10;}}tip.style.left=Math.max(8,x)+'px';tip.style.top=Math.max(8,Math.min(y,innerHeight-b.height-8))+'px';}}
 daily.addEventListener('pointerdown',e=>{const c=e.target.closest('[data-row]');if(!c||e.button!==0||e.target.closest('input,button'))return;cellSelection={row:Number(c.dataset.row),col:Number(c.dataset.col),dragging:true,moved:false};if(!c.dataset.edit)e.preventDefault();selectCells(cellSelection.row,cellSelection.col);});daily.addEventListener('pointerover',e=>{const c=e.target.closest('[data-row]');if(c&&cellSelection?.dragging)selectCells(Number(c.dataset.row),Number(c.dataset.col));});
 const chart=new ClientDiaryChart({root,records,avg,sma,expense,format:f,dayLabel,getRange:()=>({start,end}),setRange,isReadOnly:()=>false});
 function draw(){chart.draw();}
 new ResizeObserver(syncSticky).observe($('.app-header'));render();document.fonts.ready.then(()=>{syncSticky();draw();});
})();
