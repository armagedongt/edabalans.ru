/** Shared presentation only. Adapters own identity, data access and writes. */
const instances=new WeakMap();
const months=['янв','фев','мар','апр','май','июн','июл','авг','сен','окт','ноя','дек'];
const avg=values=>{const a=values.filter(Number.isFinite);return a.length?a.reduce((s,n)=>s+n,0)/a.length:null;};
const f=(v,d=1)=>Number.isFinite(v)?v.toLocaleString('ru-RU',{minimumFractionDigits:d,maximumFractionDigits:d}):'';
const empty=()=>({p:null,scores:null,div:null,total:null,weight:null,steps:null,kcal:null,protein:null,fat:null,carbs:null,training:null,trainingName:'',trainingFact:null,note:'',base:null,fixed:null,stepRate:null});
function prepareData(data){
 const input=structuredClone(data||{}),days=input.days||[];
 const valid=v=>typeof v==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(v)&&Number.isFinite(Date.parse(v))&&new Date(v).toISOString().slice(0,10)===v;
 if(!Array.isArray(days)||days.some(d=>!valid(d.date)))throw new TypeError('days must contain ISO calendar dates');
 const first=input.startDate||days.map(d=>d.date).sort()[0]||new Date().toISOString().slice(0,10);
 if(!valid(first))throw new TypeError('startDate must be an ISO calendar date');
 const date=i=>new Date(Date.parse(first)+i*86400000),index=d=>Math.round((Date.parse(d)-Date.parse(first))/86400000);
 if(days.some(d=>index(d.date)<0))throw new TypeError('day precedes startDate');
 const count=Math.max(50,...days.map(d=>index(d.date)+1)),records=Array.from({length:count},empty);
 for(const row of days){const i=index(row.date);records[i]={...empty(),...row};}
 const rules=(input.categories||[]).map(c=>[c.id,c.icon||'',c.label,c.grams??null,c.scores||[]]);
 for(const row of records)if(row.p&&(!Array.isArray(row.scores)||row.scores.length!==rules.length))throw new TypeError('DQS portions require category scores');
 const original=input.original||records.map(r=>({training:r.training,trainingName:r.trainingName}));
 return {records,rules,date,original,edits:input.edits||[],tableFromIndex:valid(input.tableFrom)?Math.max(0,index(input.tableFrom)):0};
}
const PANEL_MARKUP=`<div class="nutrition-grid"><section class="surface" data-diary-section="quality">
 <div class="heading"><h3>Качество питания</h3><div class="tools" data-local-period></div></div>
 <div class="summary-layout"><aside class="day-rail" aria-label="Период анализа по дням"></aside><table class="summary" aria-label="Категории питания"><colgroup><col><col><col><col><col></colgroup><thead><tr><th>Категория</th><th>Порции</th><th>≈ г / мл</th><th>Баллы</th><th class="inline-stats"><div class="scores"><span class="score-total">DQS <b data-total></b></span><span class="score-plus">Плюс <b data-plus></b></span><span class="score-minus">Минус <b data-minus></b></span><span class="score-filled">Дни <b data-filled></b></span></div></th></tr></thead><tbody></tbody></table></div>
</section>
<section class="surface" data-diary-section="heat">
 <div class="heading"><h3>DQS по дням</h3><div class="tools" data-local-period></div><div class="tools"><button data-heat-mode="portions" aria-pressed="true">Порции</button><button data-heat-mode="scores" aria-pressed="false">Баллы</button></div></div>
 <table class="heat" aria-label="Тепловая карта DQS"></table>
 <div class="table-bottom"><div class="legend"><span><i class="swatch" style="background:var(--violet)"></i>Разнообразие: 0</span><span><i class="swatch" style="background:var(--yellow)"></i>Нет нужной категории</span><span><i class="swatch" style="background:#c9e6c6"></i>До 1,5 порции</span><span><i class="swatch" style="background:#ffc990"></i>Выше порога</span><span><i class="swatch normal-swatch"></i>Без сигнала</span><button data-legend>Правила</button></div><button data-more-heat>Ещё 20 дней</button></div>
</section></div>
<section class="surface" data-diary-section="daily">
 <div class="heading"><h3>Показатели по дням</h3><div class="tools"><button data-toggle="bju" aria-pressed="false">БЖУ</button><button data-toggle="energy" aria-pressed="false">Расчёт расхода</button><button data-toggle="workout" aria-pressed="false">Тренировки</button></div><div class="tools" data-local-period></div></div>
 <table class="data-table" aria-label="Дневные показатели клиента"></table>
 <div class="table-bottom"><span></span><button data-add-days>Добавить 15 дней</button></div>
</section>
<section class="surface" data-diary-section="chart">
 <div class="heading"><h3>Динамика</h3><div class="tools" data-local-period></div></div>
 <div class="chart-quick" data-chart-quick aria-label="Показатели графика"></div><div class="chart-config" hidden><div data-chart-rows></div><div class="chart-actions"><button data-chart-reset>Сбросить график</button></div></div>
 <canvas data-diary-chart role="img" aria-label="График показателей с общей шкалой дат"></canvas><div class="chart-readout" aria-live="polite"></div><div class="chart-legend"><span class="dashed-key"></span> Измерения <span class="red-key"></span> SMA · протяните по графику, чтобы выбрать период</div>
</section>
<div class="float-stat" role="status" hidden></div>
<dialog data-diary-detail><div class="dialog-head"><h3></h3><button data-close aria-label="Закрыть">✕</button></div><div class="dialog-body"></div></dialog>
`;
export function mountClientDiaryView(root,options={}){
 if(!(root instanceof HTMLElement)||instances.has(root))throw new TypeError('Use an unmounted HTMLElement');
 if(typeof options.storageKey!=='string'||!options.storageKey.trim())throw new TypeError('storageKey is required');
 const abort=new AbortController();let destroyed=false;
 const on=(node,type,fn,extra={})=>node?.addEventListener(type,fn,{...extra,signal:abort.signal});
 const controls=options.controls||{};
 root.classList.add('client-diary-view');
 root.innerHTML=(!controls.days?'<div class="diary-period"><label>Дней в шкале <input type="number" data-scale value="50" min="1" max="100"></label><button data-all>Выделить всё</button><div class="header-range"><div class="header-days"></div></div></div>':'')+PANEL_MARKUP;
 const $=s=>root.querySelector(s),$$=s=>[...root.querySelectorAll(s)];
 const control=(name,selector)=>controls[name]||$(selector);
 const features=new Set(options.features||['quality','heat','daily','chart','comments']);
 for(const [name,id] of [['quality','quality'],['heat','heat-section'],['daily','daily-section'],['chart','chart-section']])if(!features.has(name))root.querySelector('[data-diary-section='+({quality:'quality','heat-section':'heat','daily-section':'daily','chart-section':'chart'}[id])+']').remove();
 if(!features.has('quality')&&!features.has('heat'))$('.nutrition-grid').remove();
 const editable=typeof options.saveTraining==='function';
 const initialDays=options.initialDays??30;
 if(!Number.isInteger(initialDays)||initialDays<1||initialDays>100)throw new TypeError('initialDays must be 1..100');
 const balanceMode=options.energyBalanceMode||'expense-minus-intake';
 if(!['expense-minus-intake','intake-minus-expense'].includes(balanceMode))throw new TypeError('Unknown energyBalanceMode');
 const energyLabel=balanceMode==='intake-minus-expense'?'Сальдо':'Дефицит';
 const iconHref=name=>{const href=options.iconHref?.(name)||'/assets/ui-icons/lucide.svg#'+name;if(typeof href!=='string'||! /^(?:#[\w-]+|https?:\/\/|\/)/.test(href))throw new TypeError('Invalid icon reference');return href;};
 let source=prepareData(options.data),{records,rules,date}=source;
 let dailyStart=source.tableFromIndex,edits=source.edits;
 const widthsKey=options.storageKey+':columns';
 const numericWidth=options.minNumericWidth??0;
 if(!Number.isFinite(numericWidth)||numericWidth<0)throw new TypeError('minNumericWidth must be nonnegative');
 const dayLabel=i=>date(i).getUTCDate()+' '+months[date(i).getUTCMonth()];
 const iso=i=>date(i).toISOString().slice(0,10),index=v=>Math.round((Date.parse(v)-date(0).getTime())/86400000);
 const escape=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const uiIcon=name=>'<svg viewBox="0 0 24 24" aria-hidden="true"><use href="'+escape(iconHref(name))+'"></use></svg>';
 let inlineEdit=null;
 let start=0,end=(options.initialDays??50)-1,scale=options.initialDays??50,heatCount=initialDays,dailyCount=initialDays,heatMode='portions';
 const toggles=Object.fromEntries(['bju','energy','workout'].map(key=>[key,options.initialToggles?.[key]===true]));let columns=[],rangeAnchor=null,rangeMoved=false,rangeActive=false,pending=null,cellSelection=null;
 $$('[data-toggle]').forEach(button=>button.setAttribute('aria-pressed',String(toggles[button.dataset.toggle])));
 ensure(Math.max(50,dailyStart+dailyCount));
 function ensure(n){while(records.length<n)records.push({p:null,scores:null,div:null,total:null,weight:null,steps:null,kcal:null,protein:null,fat:null,carbs:null,training:null,trainingName:'',note:'',base:null,fixed:null,stepRate:null,trainingKnown:false});}
 const weekend=i=>[0,6].includes(date(i).getUTCDay()),monday=i=>date(i).getUTCDay()===1;
 const dateCell=i=>'<span class="day-number">'+(i+1)+'</span><span class="date-divider">·</span><span class="day-date">'+dayLabel(i)+'</span>';
 const selected=i=>i>=start&&i<=end;
 function sma(key,i,n){if(i<n-1)return null;return avg(records.slice(i-n+1,i+1).map(r=>r[key]).filter(Number.isFinite));}
 function energy(r){const spent=expense(r);return spent!==null&&Number.isFinite(r.kcal)?(spent-r.kcal)*(balanceMode==='intake-minus-expense'?-1:1):null;}
 function expense(r){return [r.base,r.fixed,r.stepRate,r.steps,r.training].every(Number.isFinite)?r.base+r.fixed+r.steps*r.stepRate+r.training:null;}
 function setRange(a,b){if(!Number.isFinite(a)||!Number.isFinite(b))return;const lo=Math.max(0,Math.min(records.length-1,Math.min(a,b))),hi=Math.max(0,Math.min(records.length-1,Math.max(a,b)));if(start===lo&&end===hi)return;start=lo;end=hi;render();}
 function localControls(){const txt=dayLabel(start)+' — '+dayLabel(end);$$('[data-local-period]').forEach(e=>{e.textContent=txt;});}
 function renderRail(){const rail=$('.day-rail'),scroll=rail?.scrollTop||0;const items=Array.from({length:scale},(_,i)=>'<button data-range-day="'+i+'" aria-label="День '+(i+1)+', '+dayLabel(i)+'" aria-pressed="'+selected(i)+'" class="'+(weekend(i)?'weekend ':'')+(monday(i)?'week-start ':'')+(i===start||i===end?'edge':'')+'">'+dateCell(i)+'</button>').join('');if(rail){rail.innerHTML=items;rail.scrollTop=scroll;}control('days','.header-days').style.setProperty('--visible-days',scale);control('days','.header-days').innerHTML=items.replace(/<span class="date-divider">.*?<\/span><span class="day-date">.*?<\/span>/g,'');syncSticky();}
 function renderSummary(){if(!$('.summary'))return;const chosen=records.slice(start,end+1).filter(r=>r.p),means=rules.map((r,j)=>avg(chosen.map(d=>d.scores[j]))),ceiling=Math.max(1,...means.filter(Number.isFinite).map(Math.abs));
 const complete=chosen.filter(r=>r.scores.every(Number.isFinite)),plus=avg(complete.map(r=>r.scores.reduce((s,v)=>s+Math.max(0,v),0))),minus=avg(complete.map(r=>r.scores.reduce((s,v)=>s+Math.min(0,v),0)));
 $('[data-total]').textContent=f(avg(chosen.map(r=>r.total)));$('[data-plus]').textContent=plus===null?'':'+'+f(plus);$('[data-minus]').textContent=f(minus);$('[data-filled]').textContent=chosen.length+' / '+(end-start+1);

 $('.summary tbody').innerHTML=rules.map((r,j)=>{const portion=avg(chosen.map(d=>d.p[j])),points=means[j];return '<tr><td>'+escape(r[1])+' '+escape(r[2])+'</td><td>'+f(portion)+'</td><td>'+f(portion===null||!Number.isFinite(r[3])?null:portion*r[3])+'</td><td class="points">'+f(points)+'</td><td><div class="track"><div class="bar '+(points<0?'negative':'')+'" style="width:'+(points===null?0:Math.abs(points)/ceiling*100)+'%"></div></div></td></tr>';}).join('');sizeTable($('.summary'));}
 function mark(j,v){if(!Number.isFinite(v))return '';if(j<5||[8,9,10].includes(j))return v===0?'zero':v<=1.5?'low':'';if(j===6)return v===0?'zero':v>2?'high':'';return j>=11&&v>2.5?'high':'';}
 function renderHeat(){if(!$('.heat'))return;const head='<colgroup><col style="width:94px"><col style="width:43px"><col style="width:42px">'+rules.map(()=>'<col>').join('')+'</colgroup><thead><tr><th rowspan="2">№ · Дата</th><th rowspan="2">DQS</th><th rowspan="2" class="separator diversity-head" title="Разнообразие"><span class="vertical-label">Разн.</span></th><th colspan="3">Растительные</th><th colspan="2">Белковые</th><th colspan="3">Жиры</th><th colspan="4">Гарниры</th><th colspan="5">Ограничиваемые</th></tr><tr>'+rules.map(r=>'<th title="'+escape(r[2])+'"><button data-cat="'+escape(r[0])+'" aria-label="'+escape(r[2])+'">'+escape(r[1])+'</button></th>').join('')+'</tr></thead>';
 $('.heat').innerHTML=head+'<tbody>'+records.slice(0,heatCount).map((r,i)=>'<tr class="'+(monday(i)?'week-start ':'')+(selected(i)?'':'outside')+'"><th class="date-cell '+(selected(i)?'in-range ':'')+(weekend(i)?'weekend':'')+'" data-range-day="'+i+'">'+dateCell(i)+'</th><td>'+f(r.total)+'</td><td class="separator '+(r.div===0?'div-low':'')+'">'+f(r.div,0)+'</td>'+rules.map((c,j)=>'<td class="'+(r.p?mark(j,r.p[j]):'')+'" title="'+dayLabel(i)+' · '+escape(c[2])+'">'+f(r.p?(heatMode==='portions'?r.p[j]:r.scores[j]):null)+'</td>').join('')+'</tr>').join('')+'</tbody>';
 $('[data-more-heat]').textContent=heatCount===initialDays?'Ещё '+(Math.max(50,initialDays+20)-initialDays)+' дней':'Свернуть до '+initialDays;$$('[data-heat-mode]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.heatMode===heatMode)));sizeTable($('.heat'));}
 function getColumns(){const c=[{label:'№ · Дата',date:true},...(rules.length||records.some(r=>Number.isFinite(r.total))?[{label:'DQS',key:'total'}]:[]),{label:'Вес, кг',key:'weight',digits:2,split:true},{label:'SMA 7',value:(r,i)=>sma('weight',i,7),digits:2,soft:true},{label:'Δ SMA',value:(r,i)=>{const a=sma('weight',i,7),b=sma('weight',i-7,7);return a===null||b===null?null:a-b;},digits:2},{label:'Шаги',key:'steps',digits:0,split:true},{label:'Пн–Вс',weekly:true,digits:0},{label:'Ккал',key:'kcal',digits:0,split:true}];
 if(toggles.bju)c.push({label:'Б, г',key:'protein',digits:0,split:true},{label:'Ж, г',key:'fat',digits:0},{label:'У, г',key:'carbs',digits:0});
 if(toggles.energy)c.push({label:'База',key:'base',split:true,digits:0},{label:'Доп.',key:'fixed',digits:0},{label:'Шаги ⓚ',value:r=>Number.isFinite(r.stepRate)&&Number.isFinite(r.steps)?r.stepRate*r.steps:null,digits:0},{label:'Расход',value:expense,digits:0},{label:energyLabel,value:energy,digits:0});
 if(toggles.workout)c.push({label:'Тренировка',key:'trainingName',text:true,edit:editable,split:true},{label:'Трен. ⓚ',key:'training',digits:0,edit:editable});
 if(features.has('comments'))c.push({label:'Комментарий',key:'note',text:true,note:true,split:true});return c;}
 const value=(c,r,i)=>c.key?r[c.key]:c.value?c.value(r,i):null;
 function renderDaily(){if(inlineEdit||!$('.data-table'))return;columns=getColumns();const subset=records.slice(start,end+1);const widths=columns.map(c=>c.note?null:c.date?80:c.weekly?90:c.text?150:c.label.includes('Шаги')?88:c.label.includes('Вес')?82:c.label.includes('SMA')?70:78);let head='<colgroup>'+widths.map(w=>'<col'+(w?' style="width:'+w+'px"':'')+'>').join('')+'</colgroup><thead><tr>'+columns.map(c=>'<th class="'+(c.split?'split':c.soft?'soft':'')+'" title="'+(c.label==='Δ SMA'?'SMA веса сегодня минус SMA 7 дней назад':c.label==='Пн–Вс'?'Среднее шагов за календарную неделю, только записанные дни':c.label==='База'?'База из калькулятора с термическим эффектом пищи, ккал':c.key==='fixed'?'Фиксированная надбавка из калькулятора, ккал':c.label==='Шаги ⓚ'?'Расход на шаги по коэффициенту калькулятора, ккал':c.label==='Расход'?'Общий расход: база + надбавка + шаги + тренировки, ккал':c.label===energyLabel?(balanceMode==='intake-minus-expense'?'Съеденные калории минус общий расход, ккал':'Общий расход минус съеденные калории, ккал'):c.label==='Трен. ⓚ'?'Расход тренировки, ккал':c.label)+'">'+c.label+'</th>').join('')+'</tr><tr class="averages">'+columns.map(c=>{const values=c.date||c.text||c.weekly?[]:subset.map((r,j)=>value(c,r,start+j)).filter(Number.isFinite);return '<th title="'+values.length+' записей">'+(c.date?'Среднее →':c.weekly?'':f(avg(values),c.digits??1))+'</th>';}).join('')+'</tr></thead>';
 let body='';for(let i=dailyStart;i<dailyStart+dailyCount;i++){const r=records[i];body+='<tr class="'+(monday(i)?'week-start ':'')+(selected(i)?'':'outside')+'">';columns.forEach((c,j)=>{const cls=(c.split?'split ':c.soft?'soft ':'')+(c.note?'note ':'');if(c.date){body+='<th class="date-cell '+(selected(i)?'in-range ':'')+(weekend(i)?'weekend':'')+'" data-range-day="'+i+'">'+dateCell(i)+'</th>';return;}
 if(c.weekly){if(i!==dailyStart&&!monday(i))return;const stop=Math.min(dailyStart+dailyCount,i+(i===dailyStart?7-(date(i).getUTCDay()+6)%7:7)),weekMonday=i-(date(i).getUTCDay()+6)%7,from=Math.max(0,weekMonday),until=Math.min(records.length,weekMonday+7),known=records.slice(from,until).map(d=>d.steps).filter(Number.isFinite);body+='<td class="week-average" rowspan="'+(stop-i)+'" title="'+known.length+' заполненных дней · '+dayLabel(from)+' — '+dayLabel(until-1)+'">'+f(avg(known),0)+'</td>';return;}
 const v=value(c,r,i);body+='<td class="'+cls+(c.edit?'editing-cell':'')+'"'+(c.note?' tabindex="0" role="button" title="'+escape([r.note,r.source].filter(Boolean).join(' · '))+'"':'')+' data-row="'+i+'" data-col="'+j+'"'+(Number.isFinite(v)?' data-value="'+v+'"':'')+(c.note?' data-note-cell':'')+(c.edit?' data-edit="'+c.key+'" tabindex="0" role="button" aria-label="Изменить '+c.label+', '+dayLabel(i)+'"':'')+'>'+ (c.text?escape(c.key==='trainingName'&&r.trainingFact===0?'':v):c.key==='training'&&r.trainingFact===0&&v===0?'':c.key==='training'&&r.trainingEstimated&&Number.isFinite(v)?'≈ '+f(v,c.digits??1):c.key==='steps'&&r.stepsQualifier?escape(r.stepsQualifier)+' '+f(r.stepsLowerBound,0):f(v,c.digits??1))+(c.edit?'<button class="cell-history" data-cell-history="'+c.key+'" aria-label="История: '+c.label+', '+dayLabel(i)+'" title="История правок">'+uiIcon('undo-2')+'</button>':'')+'</td>';});body+='</tr>';}
 $('.data-table').style.minWidth=(widths.reduce((s,w)=>s+(w||145),0))+'px';$('.data-table').innerHTML=head+'<tbody>'+body+'</tbody>';sizeTable($('.data-table'));syncSticky();}
 control('scale','[data-scale]').value=scale;
 let savedWidths={};let resizing=null;
 try{const parsed=JSON.parse(localStorage.getItem(widthsKey)||'{}');if(parsed&&typeof parsed==='object'&&!Array.isArray(parsed))savedWidths=parsed;}catch{}
 function tableSpec(table){
  if(table.classList.contains('summary')){const available=Math.max(522,Math.min(800,$('[data-diary-section=quality]').clientWidth-24));return {id:'summary',keys:['category','portions','grams','score','bar'],defaults:[130,42,50,40,available-262],mins:[120,40,46,36,260],heads:[...table.tHead.rows[0].cells]};}
  if(table.classList.contains('heat'))return {id:'heat',fixed:true,keys:['date','DQS','div',...rules.map(r=>r[0])],defaults:[84,38,22,...rules.map(()=>27)],mins:[84,38,22,...rules.map(()=>27)],heads:[]};
  const width=c=>{const base=c.date?84:c.note?125:c.text?135:c.weekly?56:c.key==='total'?38:c.key==='weight'?55:c.label.includes('SMA')?54:c.key==='steps'?55:['protein','fat','carbs'].includes(c.key)?36:c.key==='training'?62:c.label==='Дефицит'?58:52;return c.date||c.text?base:Math.max(base,numericWidth);};
  return {id:'daily',keys:columns.map(c=>c.label),defaults:columns.map(width),mins:columns.map(width),heads:[...table.tHead.rows[0].cells]};
 }
 function sizeTable(table){if(!table.tHead)return;const spec=tableSpec(table);let total=0;[...table.querySelectorAll('col')].forEach((col,i)=>{const key=spec.id+':'+spec.keys[i],saved=savedWidths[key],width=!spec.fixed&&Number.isFinite(saved)?Math.min(1600,Math.max(spec.mins[i],saved)):spec.defaults[i];col.style.width=width+'px';total+=width;const th=spec.heads[i];if(th&&!th.querySelector('.col-resizer')){const handle=document.createElement('span');handle.className='col-resizer';handle.dataset.resizeCol=i;handle.tabIndex=0;handle.setAttribute('role','separator');handle.setAttribute('aria-orientation','vertical');handle.setAttribute('aria-label','Ширина: '+(th.textContent.trim()||spec.keys[i]));handle.title='Потяните границу · двойной щелчок — исходная ширина';th.append(handle);}if(th)th.querySelector('.col-resizer').setAttribute('aria-valuenow',String(width));});table.style.width=total+'px';table.style.minWidth=total+'px';if(spec.id==='heat')$('[data-diary-section=heat]').style.width=(total+22)+'px';syncSticky();}
 function saveColumnWidths(){try{localStorage.setItem(widthsKey,JSON.stringify(savedWidths));}catch{}}
 on(root,'pointerdown',e=>{const h=e.target.closest('.col-resizer');if(!h||e.button!==0)return;e.preventDefault();e.stopPropagation();const table=h.closest('table'),spec=tableSpec(table),i=Number(h.dataset.resizeCol);resizing={table,spec,i,startX:e.clientX,startWidth:parseFloat(table.querySelectorAll('col')[i].style.width)};h.setPointerCapture(e.pointerId);root.classList.add('resizing-columns');},{capture:true});
 on(document,'pointermove',e=>{if(!resizing)return;const r=resizing;savedWidths[r.spec.id+':'+r.spec.keys[r.i]]=Math.max(r.spec.mins[r.i],Math.min(1600,Math.round(r.startWidth+e.clientX-r.startX)));sizeTable(r.table);});
 on(document,'pointerup',()=>{if(resizing){saveColumnWidths();resizing=null;root.classList.remove('resizing-columns');}});
 on(document,'pointercancel',()=>{if(resizing){saveColumnWidths();resizing=null;root.classList.remove('resizing-columns');}});
 on(root,'dblclick',e=>{const h=e.target.closest('.col-resizer');if(!h)return;const t=h.closest('table'),spec=tableSpec(t),i=Number(h.dataset.resizeCol);delete savedWidths[spec.id+':'+spec.keys[i]];saveColumnWidths();sizeTable(t);});
 on(root,'keydown',e=>{const h=e.target.closest('.col-resizer');if(!h||!['ArrowLeft','ArrowRight'].includes(e.key))return;e.preventDefault();const t=h.closest('table'),spec=tableSpec(t),i=Number(h.dataset.resizeCol),w=parseFloat(t.querySelectorAll('col')[i].style.width);savedWidths[spec.id+':'+spec.keys[i]]=Math.max(spec.mins[i],Math.min(1600,w+(e.key==='ArrowRight'?8:-8)));sizeTable(t);saveColumnWidths();});
 let lastRange=null;
 function render(){if(destroyed)return;ensure(Math.max(scale,heatCount,dailyStart+dailyCount,50));
  for(const name of ['from','to']){const field=control(name,'[data-'+name+']');if(field){field.value=iso(name==='from'?start:end);field.min=iso(0);field.max=iso(records.length-1);}}
  const period=control('period','[data-period-label]');if(period)period.textContent=dayLabel(start)+' — '+dayLabel(end);
  localControls();renderSummary();renderRail();renderHeat();renderDaily();draw();$('.float-stat').hidden=true;
  const range={from:iso(start),to:iso(end)},changed=lastRange!==null&&(lastRange.from!==range.from||lastRange.to!==range.to);lastRange=range;if(changed)options.onRangeChange?.(range);
 }
 function syncDialog(){const d=$('[data-diary-detail]');if(!d.open)return;d.classList.remove('is-long');if(innerWidth<=700&&d.scrollHeight>innerHeight-32)d.classList.add('is-long');}
 let detailOpener=null;
 function dialog(title,html,opener=document.activeElement){const d=$('[data-diary-detail]');detailOpener=opener;$('.dialog-head h3').textContent=title;d.setAttribute('aria-label',title);$('[data-diary-detail] .dialog-body').innerHTML=html;d.showModal();syncDialog();}
 on($('[data-diary-detail]'),'close',()=>{if(detailOpener?.isConnected)detailOpener.focus({preventScroll:true});detailOpener=null;});
 on($('[data-diary-detail] [data-close]'),'click',()=>$('[data-diary-detail]').close());on($('[data-diary-detail]'),'click',e=>{if(e.target===$('[data-diary-detail]')){const b=e.target.getBoundingClientRect();if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)e.target.close();}});
 function syncSticky(){
  const days=control('days','.header-days'),rail=control('days','.header-days').parentElement,space=rail.clientWidth-16,gap=scale>70?0:1,width=Math.min(space,scale*22),cell=(width-gap*(scale-1))/scale;days.classList.remove('wrap-days');days.style.width=width+'px';days.style.setProperty('--day-gap',gap+'px');days.style.setProperty('--day-number-font',Math.min(11,cell/(String(scale).length*.7))+'px');
  const headerHeight=controls.header?Math.ceil(controls.header.getBoundingClientRect().height):0;
  root.style.setProperty('--app-header-height',headerHeight+'px');
  $$('.surface').forEach(section=>{const h=section.querySelector('.heading');if(!h)return;const full=section.classList.contains('fullscreen');section.style.setProperty('--section-table-top',(full?Math.ceil(h.getBoundingClientRect().height)-12:headerHeight+Math.ceil(h.getBoundingClientRect().height))+'px');});
 }
 on(window,'resize',()=>{if($('.summary'))sizeTable($('.summary'));syncSticky();syncDialog();});
 function history(day,key){return edits.filter(e=>e.day===day&&e.key===key).reverse().map(e=>'<div class="history-row"><b>'+escape(e.who)+'</b> · '+escape(e.before??'исходное')+' → '+escape(e.after??'пусто')+'<br><small>'+escape(new Date(e.at).toLocaleString('ru-RU'))+' · ручная правка</small></div>').join('')||'<p>Ручных правок пока нет.</p>';}
 function trainingDetails(r){return (r.trainingSessions||[]).map(s=>'<div class="history-row"><b>'+escape(s.start)+' · '+escape(s.type)+'</b><br>Чистое: '+f(s.moving_seconds/60,0)+' мин; общее: '+f(s.elapsed_seconds/60,0)+' мин<br>Калории: '+f(s.kcal_total)+' общие; '+(s.active_estimated?'≈ ':'')+f(s.kcal_active)+' активные'+(s.active_estimated?'<br>Оценка: общие − БМР '+f(s.basal_kcal_day)+' × '+(s.duration_basis==='moving'?'чистое':'общее')+' время / 24 ч':'')+(/^https?:\/\//.test(s.source_url||'')?'<br><a href="'+escape(s.source_url)+'" target="_blank" rel="noopener noreferrer">Источник тренировки</a>':'')+'</div>').join('');}
 function showTrainingHistory(day,key){dialog('История тренировки · '+dayLabel(day),'<div class="history-row"><b>Исходная запись</b> · '+escape(source.original[day]?.[key]??'пусто')+'</div>'+trainingDetails(records[day])+history(day,key));}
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
   try{await options.saveTraining(iso(day),key,after);if(destroyed)return;edits.push({day,key,before:r[key],after,who:'Тренер',at:new Date().toISOString()});r[key]=after;if(isNumber)r.trainingEstimated=false;r.trainingFact=r.training>0?1:r.trainingName?(/^(?:тренировка:\s*)?(?:нет|отдых|без тренировки)[.!\s]*$/i.test(r.trainingName)?0:1):r.training===0?0:r.sourceTrainingFact??null;inlineEdit=null;render();}
   catch(error){if(destroyed)return;state.saving=false;input.disabled=false;message.textContent=error.message;input.focus();}
  };
  on(input,'keydown',e=>{if(e.key==='Enter'){e.preventDefault();e.stopPropagation();commit();}if(e.key==='Escape'){e.preventDefault();e.stopPropagation();cancel();}});
  on(input,'blur',commit);input.focus();input.select();
 }
 on(root,'click',e=>{
  const all=e.target.closest('[data-all]');if(all){pending=null;setRange(0,records.length-1);return;}
  const h=e.target.closest('[data-cell-history]');if(h){showTrainingHistory(Number(h.closest('[data-row]').dataset.row),h.dataset.cellHistory);return;}
  const cell=e.target.closest('[data-edit]');if(cell&&!cellSelection?.moved&&!e.target.closest('input'))editor(cell);
  const note=e.target.closest('[data-note-cell]');if(note)dialog('Комментарий · '+dayLabel(Number(note.dataset.row)),'<p class="note-content">'+escape(records[Number(note.dataset.row)].note||'Комментария пока нет.')+'</p>',note);
  const cat=e.target.closest('[data-cat]');if(cat){const r=rules.find(r=>r[0]===cat.dataset.cat);dialog(escape(r[1])+' '+escape(r[2]),'<p>Порции и баллы за выбранный период. Приблизительно '+f(r[3],0)+' г / мл в порции.</p>');}
 });
 on(document,'keydown',e=>{if(e.key!=='Escape'&&!root.contains(e.target))return;
  const cell=e.target.closest('[data-edit],[data-note-cell]');if(cell&&!e.target.closest('input,button')&&(e.key==='Enter'||e.key===' ')){e.preventDefault();cell.click();}
  if(e.key==='Escape'){$('.float-stat').hidden=true;$$('.cell-selected').forEach(e=>e.classList.remove('cell-selected'));}
 });
 on(control('scale','[data-scale]'),'change',e=>{scale=Math.min(100,Math.max(Number(e.target.min)||1,Math.round(Number(e.target.value)||50)));e.target.value=scale;ensure(scale);render();});
 for(const attr of ['from','to'])on(control(attr,'[data-'+attr+']'),'change',()=>{const from=control('from','[data-from]'),to=control('to','[data-to]');if(from?.value&&to?.value)setRange(index(from.value),index(to.value));});
 on($('[data-more-heat]'),'click',()=>{heatCount=heatCount===initialDays?Math.max(50,initialDays+20):initialDays;ensure(heatCount);renderHeat();});
 on($('[data-add-days]'),'click',()=>{dailyCount+=15;ensure(dailyStart+dailyCount);render();});
 $$('[data-toggle]').forEach(b=>on(b,'click',()=>{toggles[b.dataset.toggle]=!toggles[b.dataset.toggle];b.setAttribute('aria-pressed',String(toggles[b.dataset.toggle]));renderDaily();}));
 $$('[data-heat-mode]').forEach(b=>on(b,'click',()=>{heatMode=b.dataset.heatMode;renderHeat();}));
 on($('[data-legend]'),'click',()=>dialog('Подсветка тепловой карты','<p>Фиолетовый: разнообразие не отмечено (0). Высокое разнообразие не подсвечивается.</p><p>Жёлтый: 0 порций фруктов, овощей, зелени, мяса, молочных продуктов, цельнозерновых, бобовых, картофеля или орехов. Зелёный: больше 0 и не больше 1,5 порции в этих категориях, кроме орехов.</p><p>Оранжевый: орехи больше 2 порций; другие гарниры, сладости, напитки, алкоголь, жареное или «Типа мясо» — больше 2,5 порции.</p><p>Белый: нет сигнала по этим порогам. Поэтому 0 в ограничиваемых категориях остаётся белым. Пустая ячейка — записи нет.</p>'));
 on(root,'pointerdown',e=>{const d=e.target.closest('[data-range-day]');if(!d||e.button!==0)return;rangeAnchor=Number(d.dataset.rangeDay);rangeActive=true;rangeMoved=false;e.preventDefault();});
 on(root,'pointerover',e=>{const d=e.target.closest('[data-range-day]');if(rangeActive&&d&&Number(d.dataset.rangeDay)!==rangeAnchor){rangeMoved=true;setRange(rangeAnchor,Number(d.dataset.rangeDay));}});
 on(root,'click',e=>{const d=e.target.closest('[data-range-day]');if(!d)return;const i=Number(d.dataset.rangeDay);if(rangeMoved){rangeMoved=false;pending=null;return;}if(e.shiftKey){setRange(start,i);pending=null;}else if(pending!==null){setRange(pending,i);pending=null;}else{pending=i;setRange(i,i);}});
 on(document,'pointerup',()=>{rangeActive=false;if(cellSelection)cellSelection.dragging=false;});
 const daily=$('.data-table');
 function selectCells(row,col){const s=cellSelection;if(!s)return;s.endRow=row;s.endCol=col;s.moved=s.moved||row!==s.row||col!==s.col;const r0=Math.min(s.row,row),r1=Math.max(s.row,row),c0=Math.min(s.col,col),c1=Math.max(s.col,col),sets=new Map(),rects=[];daily?.querySelectorAll('[data-row]').forEach(e=>{const r=Number(e.dataset.row),c=Number(e.dataset.col),on=r>=r0&&r<=r1&&c>=c0&&c<=c1;e.classList.toggle('cell-selected',on);if(on){rects.push(e.getBoundingClientRect());if(e.dataset.value!==undefined){if(!sets.has(c))sets.set(c,[]);sets.get(c).push(Number(e.dataset.value));}}});const tip=$('.float-stat');tip.textContent=[...sets].map(([c,a])=>columns[c].label+': '+f(avg(a),columns[c].digits??1)+' · '+a.length+' знач.').join('\n');tip.hidden=!sets.size;if(rects.length&&sets.size){const left=Math.min(...rects.map(r=>r.left)),right=Math.max(...rects.map(r=>r.right)),top=Math.min(...rects.map(r=>r.top)),bottom=Math.max(...rects.map(r=>r.bottom)),b=tip.getBoundingClientRect();let x=right+10,y=top;if(x+b.width>innerWidth-8){if(left-b.width-10>=8)x=left-b.width-10;else{x=Math.max(8,Math.min(left,innerWidth-b.width-8));y=top-b.height-10;if(y<8)y=bottom+10;}}tip.style.left=Math.max(8,x)+'px';tip.style.top=Math.max(8,Math.min(y,innerHeight-b.height-8))+'px';}}
 on(daily,'pointerdown',e=>{const c=e.target.closest('[data-row]');if(!c||e.button!==0||e.target.closest('input,button'))return;cellSelection={row:Number(c.dataset.row),col:Number(c.dataset.col),dragging:true,moved:false};if(!c.dataset.edit)e.preventDefault();selectCells(cellSelection.row,cellSelection.col);});on(daily,'pointerover',e=>{const c=e.target.closest('[data-row]');if(c&&cellSelection?.dragging)selectCells(Number(c.dataset.row),Number(c.dataset.col));});
 const chart=features.has('chart')?new ClientDiaryChart({root,storageKey:options.storageKey+':chart',iconHref,energyLabel,energy,records,avg,sma,expense,format:f,dayLabel,getRange:()=>({start,end}),setRange,isReadOnly:()=>destroyed}):null;
 function draw(){chart?.draw();}
 const observer=new ResizeObserver(syncSticky);if(controls.header)observer.observe(controls.header);
 const selectAll=()=>{pending=null;setRange(0,records.length-1);};on(control('all','[data-all]'),'click',selectAll);
 if(controls.days)on(controls.days,'pointerdown',e=>{const d=e.target.closest('[data-range-day]');if(d&&e.button===0){rangeAnchor=Number(d.dataset.rangeDay);rangeActive=true;rangeMoved=false;e.preventDefault();}});
 if(controls.days)on(controls.days,'pointerover',e=>{const d=e.target.closest('[data-range-day]');if(rangeActive&&d&&Number(d.dataset.rangeDay)!==rangeAnchor){rangeMoved=true;setRange(rangeAnchor,Number(d.dataset.rangeDay));}});
 if(controls.days)on(controls.days,'click',e=>{const d=e.target.closest('[data-range-day]');if(!d)return;const i=Number(d.dataset.rangeDay);if(rangeMoved){rangeMoved=false;pending=null;return;}if(e.shiftKey){setRange(start,i);pending=null;}else if(pending!==null){setRange(pending,i);pending=null;}else{pending=i;setRange(i,i);}});
 const controller={
  update(data){if(destroyed)throw new Error('View is destroyed');if(inlineEdit)throw new Error('Finish the current edit first');source=prepareData(data);({records,rules,date}=source);dailyStart=source.tableFromIndex;edits=source.edits;start=Math.min(start,records.length-1);end=Math.max(start,Math.min(end,records.length-1));if(chart)chart.records=records;render();},
  setRange(from,to){if(!destroyed)setRange(typeof from==='string'?index(from):from,typeof to==='string'?index(to):to);},
  canLeave:()=>!inlineEdit,
  destroy(){if(destroyed)return;destroyed=true;inlineEdit=null;abort.abort();observer.disconnect();chart?.destroy();root.classList.remove('resizing-columns','client-diary-view');root.replaceChildren();instances.delete(root);}
 };
 instances.set(root,controller);render();document.fonts.ready.then(()=>{if(!destroyed){syncSticky();draw();}});return controller;
}

/* Local chart: fixed daily metrics, automatic unit axes, fixed seven-day SMA. */
class ClientDiaryChart {
 constructor(options){
  Object.assign(this,options);this.canvas=this.root.querySelector('[data-diary-chart]');this.ctx=this.canvas.getContext('2d');this.drag=null;this.hover=null;this.hits=[];
  this.metrics={
   weight:{label:'Вес',unit:'кг',digits:2,color:'#246db8',smooth:'#df3e49',line:true,mode:'line',enabled:true,get:r=>r.weight},
   total:{label:'DQS',unit:'баллы',digits:1,color:'#7d44b5',smooth:'#c47b0b',line:true,mode:'line',enabled:false,get:r=>r.total},
   steps:{label:'Шаги',unit:'шаги',digits:0,color:'#168273',mode:'bars',enabled:true,get:r=>r.steps},
   stepKcal:{label:'Расход шагов',unit:'ккал',digits:0,color:'#df7225',mode:'bars',enabled:false,get:r=>Number.isFinite(r.steps)&&Number.isFinite(r.stepRate)?r.steps*r.stepRate:null},
   kcal:{label:'Калории питания',unit:'ккал',digits:0,color:'#ab8912',smooth:'#6b671b',line:true,mode:'bars',enabled:false,get:r=>r.kcal},
   presence:{label:'Факт тренировки',unit:'',digits:0,color:'#34465b',mode:'event',enabled:false,get:r=>r.trainingFact??(Number.isFinite(r.training)?(r.training>0?1:0):null)},
   training:{label:'Расход тренировки',unit:'ккал',digits:0,color:'#b34688',mode:'bars',enabled:false,get:r=>r.training},
   protein:{label:'Белки',unit:'г',digits:1,color:'#4b91b6',smooth:'#235d7e',line:true,mode:'bars',enabled:false,get:r=>r.protein},
   fat:{label:'Жиры',unit:'г',digits:1,color:'#a9744c',smooth:'#715033',line:true,mode:'bars',enabled:false,get:r=>r.fat},
   carbs:{label:'Углеводы',unit:'г',digits:1,color:'#648b38',smooth:'#3f6320',line:true,mode:'bars',enabled:false,get:r=>r.carbs},
   expense:{label:'Общий расход',unit:'ккал',digits:0,color:'#5669a3',smooth:'#354673',line:true,mode:'bars',enabled:false,get:r=>this.expense(r)},
   deficit:{label:this.energyLabel,unit:'ккал',digits:0,color:'#b74a36',smooth:'#813024',line:true,mode:'bars',enabled:false,get:r=>this.energy(r)}
  };
  this.abort=new AbortController();this.config=this.defaults();try{const saved=JSON.parse(localStorage.getItem(this.storageKey)||'null');if(saved&&typeof saved==='object'&&!Array.isArray(saved)){for(const key of Object.keys(this.metrics)){const c=saved[key];if(this.valid(key,c))this.config[key]={...this.config[key],...c};}}}catch{}
  this.renderControls();this.bind();this.resize=new ResizeObserver(()=>this.draw());this.resize.observe(this.canvas);
 }
 on(node,type,fn){node?.addEventListener(type,fn,{signal:this.abort.signal});}
 destroy(){this.abort.abort();this.resize.disconnect();this.drag=null;this.hover=null;}
 q(s){return this.root.querySelector(s);}
 defaults(){return Object.fromEntries(Object.entries(this.metrics).map(([key,m])=>[key,{enabled:m.enabled,mode:m.mode,color:m.color,smooth:m.smooth||m.color}]));}
 valid(key,c){const m=this.metrics[key];return c&&typeof c.enabled==='boolean'&&['line','bars','event'].includes(c.mode)&&(c.mode!=='line'||m.line)&&(c.mode!=='event'||key==='presence')&&(key!=='presence'||c.mode==='event')&&/^#[a-f\d]{6}$/i.test(c.color)&&/^#[a-f\d]{6}$/i.test(c.smooth);}
 save(){try{localStorage.setItem(this.storageKey,JSON.stringify(this.config));}catch{}}
 icon(name){return '<svg viewBox="0 0 24 24" aria-hidden="true"><use href="'+String(this.iconHref(name)).replace(/&/g,"&amp;").replace(/\"/g,"&quot;").replace(/</g,"&lt;")+'"></use></svg>';}
 renderControls(){
  const quick={weight:'Вес',total:'DQS',steps:'Шаги',stepKcal:'Шаги, ккал',kcal:'Питание, ккал',presence:'Факт тренировки',training:'Тренировки, ккал'};
  const bar=this.q('[data-chart-quick]');if(bar&&!bar.childElementCount)bar.innerHTML=Object.entries(quick).map(([key,label])=>'<label class="chart-chip"><input type="checkbox" data-chart-key="'+key+'">'+label+'</label>').join('')+'<button type="button" data-chart-settings aria-expanded="false">Настроить</button>';
  this.q('[data-chart-rows]').innerHTML='<table class="chart-settings metric-matrix"><thead><tr><th>Показатель</th><th>График</th><th>Столбцы</th><th>Цвет</th></tr></thead><tbody>'+Object.entries(this.metrics).map(([key,m])=>{
   const c=this.config[key],modeButton=(mode,icon,title,disabled=false)=>'<button type="button" class="plot-toggle" data-mode="'+mode+'" data-chart-key="'+key+'" aria-label="'+m.label+': '+title+'" aria-pressed="'+(c.enabled&&c.mode===mode)+'"'+(disabled?' disabled':'')+' title="'+(disabled?'Активность показывается столбцами':title)+'">'+this.icon(icon)+'</button>';
   return '<tr data-metric-row="'+key+'"><th scope="row"'+(key==='stepKcal'?' title="Шаги × коэффициент из калькулятора. Без коэффициента данные не вычисляются."':'')+'>'+m.label+(m.unit?' <small>'+m.unit+'</small>':'')+'</th>'+(key==='presence'?'<td colspan="2"><button type="button" class="plot-toggle event-toggle" data-mode="event" data-chart-key="presence" aria-label="Отмечать факт тренировки" aria-pressed="'+c.enabled+'">●</button></td>':'<td>'+modeButton('line','chart-no-axes-combined','Точки измерений и линия SMA 7 дней',!m.line)+'</td><td>'+modeButton('bars','chart-column','Дневные значения столбцами')+'</td>')+'<td><input type="color" data-chart-key="'+key+'" data-color="color" value="'+c.color+'" aria-label="Цвет: '+m.label+'">'+(m.line?'<input type="color" data-chart-key="'+key+'" data-color="smooth" value="'+c.smooth+'" aria-label="Цвет SMA 7: '+m.label+'">':'')+'</td></tr>';
  }).join('')+'</tbody></table>';
  this.syncQuick();
 }
 syncQuick(){this.root.querySelectorAll('[data-chart-quick] input[data-chart-key]').forEach(el=>{el.checked=this.config[el.dataset.chartKey].enabled;el.closest('label').classList.toggle('on',el.checked);});}
 bind(){
  this.on(this.q('[data-chart-quick]'),'change',e=>{const key=e.target.dataset.chartKey;if(!key)return;this.config[key].enabled=e.target.checked;this.renderControls();this.save();this.draw();});
  this.on(this.q('[data-chart-quick]'),'click',e=>{const button=e.target.closest('[data-chart-settings]');if(!button)return;const panel=this.q('.chart-config');panel.hidden=!panel.hidden;button.setAttribute('aria-expanded',String(!panel.hidden));button.textContent=panel.hidden?'Настроить':'Скрыть настройки';});
  this.on(this.q('[data-chart-rows]'),'click',e=>{const button=e.target.closest('[data-mode]');if(!button||button.disabled)return;const c=this.config[button.dataset.chartKey],mode=button.dataset.mode;c.enabled=!(c.enabled&&c.mode===mode);c.mode=mode;this.renderControls();this.save();this.draw();});
  this.on(this.q('[data-chart-rows]'),'change',e=>{const {chartKey,color}=e.target.dataset;if(!chartKey||!color)return;this.config[chartKey][color]=e.target.value;this.save();this.draw();});
  this.on(this.q('[data-chart-reset]'),'click',()=>{this.config=this.defaults();this.renderControls();this.save();this.draw();});
  this.on(this.canvas,'pointerdown',e=>{if(e.button!==0||this.isReadOnly()||!this.model)return;this.drag={first:this.dayAt(e),last:this.dayAt(e)};this.canvas.setPointerCapture(e.pointerId);});
  this.on(this.canvas,'pointermove',e=>{if(!this.model)return;const box=this.canvas.getBoundingClientRect();this.hover={x:e.clientX-box.left,y:e.clientY-box.top,day:this.dayAt(e)};if(this.drag)this.drag.last=this.hover.day;this.draw();});
  this.on(this.canvas,'pointerup',()=>{if(!this.drag)return;const {first,last}=this.drag;this.drag=null;this.setRange(first,last);this.draw();});
  this.on(this.canvas,'pointercancel',()=>{this.drag=null;this.draw();});
  this.on(this.canvas,'pointerleave',()=>{if(!this.drag){this.hover=null;this.draw();}});
 }
 series(){const rows=[];for(const [key,c] of Object.entries(this.config)){if(!c.enabled)continue;const m=this.metrics[key];rows.push({key,source:'raw',style:c.mode==='line'?'points':c.mode,zone:c.mode==='line'?'top':c.mode==='event'?'event':'bottom',color:c.color,label:m.label});if(c.mode==='line')rows.push({key,source:'sma',style:'line',zone:'top',color:c.smooth,label:m.label+' · SMA 7'});}return rows;}
 caption(){return this.series().map(s=>s.label+(this.metrics[s.key].unit?' ('+this.metrics[s.key].unit+')':'')).join('; ');}
 value(s,i){const m=this.metrics[s.key];if(s.source==='raw')return m.get(this.records[i]);if(i<6)return null;return this.avg(this.records.slice(i-6,i+1).map(m.get).filter(Number.isFinite));}
 dayAt(e){const {start,end}=this.getRange(),box=this.canvas.getBoundingClientRect(),fraction=(e.clientX-box.left-this.model.left)/(this.model.right-this.model.left);return Math.max(start,Math.min(end,start+Math.floor(fraction*(end-start+1))));}
 axisSide(zone,unit){if(zone==='bottom')return unit==='ккал'?'right':'left';return ['ккал','баллы'].includes(unit)?'right':'left';}
 draw(){
  const series=this.series(),{start,end}=this.getRange(),groups=new Map(),normal=series.filter(s=>s.zone!=='event');
  for(const s of normal){const m=this.metrics[s.key],id=s.zone+'|'+m.unit;if(!groups.has(id))groups.set(id,{id,zone:s.zone,unit:m.unit,side:this.axisSide(s.zone,m.unit),color:s.color,values:[],series:[]});const g=groups.get(id);g.series.push(s);for(let i=start;i<=end;i++){const value=this.value(s,i);if(Number.isFinite(value))g.values.push(value);}}
  const gs=[...groups.values()],zones=['top','bottom'].filter(z=>gs.some(g=>g.zone===z)),leftCount=Math.max(0,...zones.map(z=>gs.filter(g=>g.zone===z&&g.side==='left').length)),rightCount=Math.max(0,...zones.map(z=>gs.filter(g=>g.zone===z&&g.side==='right').length));
  this.canvas.style.minWidth=Math.max(640,190+52*(leftCount+rightCount))+'px';const bounds=this.canvas.getBoundingClientRect(),w=bounds.width,h=bounds.height;if(!w||!h)return;
  const ctx=this.ctx,dpr=Math.min(devicePixelRatio||1,2);this.canvas.width=w*dpr;this.canvas.height=h*dpr;ctx.scale(dpr,dpr);ctx.font='11px Manrope,Arial';
  const left=14+52*leftCount,right=w-14-52*rightCount,count=end-start+1,cell=(right-left)/count,x=i=>left+(i-start+.5)*cell,rotated=cell<ctx.measureText('28 ноя').width+8,top=24,bottom=h-(rotated?82:50),bands=new Map();
  zones.forEach((zone,j)=>bands.set(zone,zones.length===1?{a:top,b:bottom}:{a:j===0?top:top+(bottom-top)*.62+20,b:j===0?top+(bottom-top)*.62-15:bottom}));
  this.hits=[];let grid=false;
  for(const [zone,band] of bands){const sideSlots={left:0,right:0};grid=false;for(const g of gs.filter(g=>g.zone===zone)){
   let lo=g.values.length?Math.min(...g.values):0,hi=g.values.length?Math.max(...g.values):1;if(zone==='bottom'){lo=Math.min(lo,0);hi=Math.max(hi,0);}const pad=Math.max((hi-lo)*.12,g.unit==='кг'?.15:1);if(zone==='top')lo-=pad;hi+=pad;if(hi<=lo)hi=lo+1;
   g.y=v=>band.b-(v-lo)/(hi-lo)*(band.b-band.a);g.invert=y=>lo+(band.b-y)/(band.b-band.a)*(hi-lo);g.band=band;g.axisX=g.side==='left'?left-52*sideSlots.left++:right+52*sideSlots.right++;
   ctx.fillStyle=g.color;ctx.textAlign=g.side==='left'?'right':'left';const lx=g.axisX+(g.side==='left'?-6:6);ctx.fillText(g.unit,lx,band.a-8);
   if(!g.values.length){ctx.font='9px Manrope,Arial';ctx.fillText('нет данных',lx,band.a+8);ctx.font='11px Manrope,Arial';continue;}
   for(let t=0;t<3;t++){const v=lo+(hi-lo)*t/2,py=g.y(v);if(!grid){ctx.strokeStyle='#e3ebf2';ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(left,py);ctx.lineTo(right,py);ctx.stroke();}ctx.fillStyle=g.color;ctx.fillText(this.format(v,['кг','баллы'].includes(g.unit)?1:0),lx,py+4);}grid=true;
  }
   const zoneSeries=normal.filter(s=>s.zone===zone),barSeries=zoneSeries.filter(s=>s.style==='bars'),cluster=cell*.72,barWidth=Math.max(.5,Math.min(14,cluster/Math.max(1,barSeries.length)));
   ctx.save();ctx.beginPath();ctx.rect(left,band.a-3,right-left,band.b-band.a+6);ctx.clip();
   for(const s of zoneSeries){const g=groups.get(zone+'|'+this.metrics[s.key].unit);ctx.fillStyle=s.color;ctx.strokeStyle=s.color;ctx.lineWidth=s.source==='sma'?2.5:1.5;
    if(s.style==='bars'){const slot=barSeries.indexOf(s),offset=(slot-(barSeries.length-1)/2)*barWidth,base=g.y(0);ctx.globalAlpha=.85;for(let i=start;i<=end;i++){const value=this.value(s,i);if(!Number.isFinite(value))continue;const py=g.y(value),px=x(i)+offset;ctx.fillRect(px-barWidth*.44,Math.min(py,base),barWidth*.88,Math.max(1,Math.abs(py-base)));this.hits.push({x:px,y:py,width:barWidth*.88,base,day:i,value,s,g});}ctx.globalAlpha=1;}
    else if(s.style==='points'){for(let i=start;i<=end;i++){const value=this.value(s,i);if(!Number.isFinite(value))continue;const px=x(i),py=g.y(value);ctx.beginPath();ctx.arc(px,py,2.7,0,Math.PI*2);ctx.fill();this.hits.push({x:px,y:py,day:i,value,s,g});}}
    else{ctx.beginPath();let begun=false,segment=[];const singles=[],finish=()=>{if(segment.length===1)singles.push(segment[0]);segment=[];};for(let i=start;i<=end;i++){const value=this.value(s,i);if(!Number.isFinite(value)){finish();begun=false;continue;}const px=x(i),py=g.y(value);segment.push({x:px,y:py});if(!begun){ctx.moveTo(px,py);begun=true;}else ctx.lineTo(px,py);this.hits.push({x:px,y:py,day:i,value,s,g});}finish();ctx.stroke();for(const point of singles){ctx.beginPath();ctx.arc(point.x,point.y,2.7,0,Math.PI*2);ctx.fill();}}
   }ctx.restore();
  }
  const eventSeries=series.find(s=>s.zone==='event');if(eventSeries){ctx.fillStyle=eventSeries.color;for(let i=start;i<=end;i++){if(this.value(eventSeries,i)!==1)continue;const px=x(i),py=bottom+10;ctx.beginPath();ctx.arc(px,py,3.2,0,Math.PI*2);ctx.fill();this.hits.push({x:px,y:py,day:i,value:1,s:eventSeries,g:null});}}
  ctx.fillStyle='#688098';const tickStep=rotated?Math.max(1,Math.ceil(15/cell)):1;for(let i=start;i<=end;i+=tickStep){ctx.save();ctx.translate(x(i),bottom+23);if(rotated){ctx.rotate(-Math.PI/2);ctx.textAlign='right';ctx.fillText(this.dayLabel(i),0,3);}else{ctx.textAlign='center';ctx.fillText(this.dayLabel(i),0,3);}ctx.restore();}ctx.textAlign='left';
  if(this.drag){ctx.fillStyle='#0879b31c';ctx.fillRect(x(Math.min(this.drag.first,this.drag.last))-cell/2,top,(Math.abs(this.drag.last-this.drag.first)+1)*cell,bottom-top);}
  let hoverTarget=null;
  if(this.hover&&!this.isReadOnly()){
   const hx=this.hover.x,hy=this.hover.y;let distance=12;for(const hit of this.hits){const inside=hit.width&&Math.abs(hit.x-hx)<=hit.width/2&&hy>=Math.min(hit.y,hit.base)&&hy<=Math.max(hit.y,hit.base);const d=inside?0:Math.hypot(hit.x-hx,hit.y-hy);if(d<distance){distance=d;hoverTarget=hit;}}
   const px=hoverTarget?hoverTarget.x:x(this.hover.day),py=hoverTarget?hoverTarget.y:hy,day=hoverTarget?hoverTarget.day:this.hover.day;let group=hoverTarget?.g;
   if(!hoverTarget){const zone=[...bands].find(([,b])=>hy>=b.a&&hy<=b.b)?.[0],choices=gs.filter(g=>g.zone===zone&&g.values.length);group=choices.find(g=>g.side===(hx<(left+right)/2?'left':'right'))||choices[0];}
   if(hx>=left&&hx<=right&&hy>=top&&hy<=bottom+17){ctx.strokeStyle='#718da3';ctx.lineWidth=1;ctx.setLineDash([3,3]);ctx.beginPath();ctx.moveTo(px,top);ctx.lineTo(px,bottom+15);if(group){ctx.moveTo(left,py);ctx.lineTo(right,py);}ctx.stroke();ctx.setLineDash([]);
    this.tag(this.dayLabel(day),px,h-15,'center','#0879b3',w,h);
    if(group){const value=hoverTarget?hoverTarget.value:group.invert(py),metric=hoverTarget?this.metrics[hoverTarget.s.key]:null;const label=(hoverTarget?.s.source==='sma'?'SMA 7 · ':'')+this.format(value,metric?.digits??(group.unit==='кг'?2:0))+' '+group.unit;this.tag(label,group.axisX+(group.side==='left'?-4:4),py,group.side==='left'?'right':'left',hoverTarget?.s.color||group.color,w,h);}
    else if(hoverTarget?.s.zone==='event')this.tag(this.records[day].trainingName||'Была тренировка',right+4,py,'left',hoverTarget.s.color,w,h);
   }
  }
  if(!normal.length&&!eventSeries||!this.hits.length){ctx.fillStyle='#6d8193';ctx.font='12px Manrope,Arial';ctx.fillText(!series.length?'Выберите показатели':'Нет записей за выбранный период',left+12,(top+bottom)/2);}
  this.q('.chart-legend').innerHTML=series.map(s=>'<span class="series-key" data-style="'+s.style+'" style="--series-color:'+s.color+'"><i></i>'+s.label+(this.metrics[s.key].unit&&s.key!=='weight'&&s.key!=='total'?' · '+this.metrics[s.key].unit:'')+'</span>').join('');
  const description=hoverTarget?this.dayLabel(hoverTarget.day)+' · '+hoverTarget.s.label+' · '+this.format(hoverTarget.value,this.metrics[hoverTarget.s.key].digits):'';this.canvas.dataset.hover=description;this.canvas.dataset.dateOrientation=rotated?'vertical':'horizontal';this.canvas.setAttribute('aria-label','График: '+series.map(s=>s.label).join(', ')+(description?' · '+description:''));this.model={left,right,top,bottom,count,cell,bands,groups};
 }
 tag(text,x,y,align,color,w,h){const ctx=this.ctx;ctx.font='11px Manrope,Arial';const width=ctx.measureText(text).width+12,height=20;let left=align==='right'?x-width:align==='center'?x-width/2:x;left=Math.max(1,Math.min(w-width-1,left));const top=Math.max(1,Math.min(h-height-1,y-height/2));ctx.fillStyle='#fff';ctx.fillRect(left,top,width,height);ctx.strokeStyle=color;ctx.lineWidth=1;ctx.strokeRect(left,top,width,height);ctx.fillStyle=color;ctx.textAlign='left';ctx.fillText(text,left+6,top+14);}
}
