(async () => {
 'use strict';
 const root=document.getElementById('diary-three-tables'),$=s=>root.querySelector(s),source=root.dashboardSource;
 const {mountClientDiaryView}=await import('/admin/static/client-dashboard-view.mjs');
 root.classList.add('client-diary-view');
 for(const [oldKey,newKey] of [['client-dashboard-column-widths-v3','client-dashboard:columns'],['client-dashboard-chart-v2','client-dashboard:chart']]){
  try{if(localStorage.getItem(newKey)===null&&localStorage.getItem(oldKey)!==null)localStorage.setItem(newKey,localStorage.getItem(oldKey));}catch{}
 }
 const view=mountClientDiaryView($('[data-diary-view]'),{
  storageKey:'client-dashboard',
  data:{startDate:source.date(0).toISOString().slice(0,10),days:source.records.map((r,i)=>({...r,date:source.date(i).toISOString().slice(0,10)})),categories:source.rules.map(r=>({id:r[0],icon:r[1],label:r[2],grams:r[3],scores:r[4]})),original:source.original,edits:source.edits,tableFrom:source.date(source.tableFromIndex).toISOString().slice(0,10)},
  controls:{header:$('.app-header'),days:$('.header-days'),scale:$('[data-scale]'),all:$('[data-all]'),from:$('[data-from]'),to:$('[data-to]'),period:$('[data-period-label]')},
  saveTraining:source.saveTraining,
  recalculateTraining:ClientDashboardData.refreshTrainingFact,
  calculateDayEnergy:r=>$('[data-diary-metabolism]').calculateDiaryDay?.(r)??null
 });
 const share=$('[data-client-share]');share.hidden=false;share.removeAttribute('href');share.setAttribute('role','button');share.tabIndex=0;share.title='Подготовить клиентскую ссылку';
 const publish=async e=>{e.preventDefault();if(share.getAttribute('aria-busy')==='true'||!view.canLeave())return;share.setAttribute('aria-busy','true');
  try{const id=new URLSearchParams(location.search).get('user');const response=await fetch('/admin/api/users/'+encodeURIComponent(id)+'/diary/share',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(view.exportClientData())});if(!response.ok)throw new Error('Не удалось подготовить ссылку');const result=await response.json();const dialog=document.createElement('dialog'),title=document.createElement('h3'),link=document.createElement('a'),close=document.createElement('button'),info=document.createElement('p');dialog.dataset.clientShareDialog='';title.textContent='Клиентская ссылка';const url=new URL(result.url,location.origin);url.hostname=url.hostname.replace(/^admin\./,'');link.href=url.href;link.textContent=url.href;link.target='_blank';link.rel='noopener noreferrer';info.textContent='Только просмотр. '+(result.requires_login?'Клиент входит в свой кабинет. ':'')+'Изменения данных здесь недоступны.';close.textContent='Закрыть';close.onclick=()=>dialog.close();const copy=document.createElement('button');copy.type='button';copy.textContent='Скопировать ссылку';copy.onclick=async()=>{try{await navigator.clipboard.writeText(url.href);copy.textContent='Скопировано';}catch{const selection=getSelection(),range=document.createRange();range.selectNodeContents(link);selection.removeAllRanges();selection.addRange(range);copy.textContent='Нажмите Ctrl C';}};dialog.append(title,info,link,copy,close);dialog.addEventListener('close',()=>{dialog.remove();share.focus();});dialog.addEventListener('click',event=>{if(event.target===dialog){const b=dialog.getBoundingClientRect();if(event.clientX<b.left||event.clientX>b.right||event.clientY<b.top||event.clientY>b.bottom)dialog.close();}});root.append(dialog);dialog.showModal();}catch(error){alert(error.message);}finally{share.removeAttribute('aria-busy');}};
 share.addEventListener('click',publish);share.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();publish(e);}});
 const chart=$('[data-diary-section=chart]');
 for(const id of ['meal-section','energy-summary-section','metabolism-section','client-notes']){
  const section=$('#'+id);if(section)chart.before(section);
 }
 window.dispatchEvent(new Event('resize'));
 delete root.dashboardSource;root.dashboardCanLeave=view.canLeave;root.dashboardView=view;
 const abort=new AbortController(),on=(node,type,fn,options={})=>node.addEventListener(type,fn,{...options,signal:abort.signal});
 const icon=name=>'<svg viewBox="0 0 24 24" aria-hidden="true"><use href="/assets/ui-icons/lucide.svg#'+name+'"></use></svg>';
 // A dashboard opened before deployment may request this script after its data arrives.
 for(const button of root.querySelectorAll('[data-toolbar-icon]'))if(!button.querySelector('svg'))button.insertAdjacentHTML('afterbegin',icon(button.dataset.toolbarIcon));
 for(const [selector,name] of [['[data-range-toggle]','eye'],['[data-header-toggle]','chevron-down']]){
  const button=$(selector);if(!button.querySelector('svg'))button.innerHTML=icon(name);
 }

 const blocksMenu=$('[data-blocks-menu]'),blockOptions=blocksMenu.querySelector('.dashboard-block-options');
 const blockDefinitions=[['heat','DQS по дням'],['quality','Качество питания'],['daily','Показатели по дням'],['meal-section','Приёмы пищи'],['energy-summary-section','Расход по Garmin'],['metabolism-section','Расчёт метаболизма'],['client-notes','Заметки'],['chart','Динамика']];
 const blocks=new Map();
 function showBlock(key,visible){
  const block=blocks.get(key);if(!block)return;
  block.section.hidden=!visible;block.checkbox.checked=visible;
  window.dispatchEvent(new Event('resize'));
 }
 for(const [key,label] of blockDefinitions){
  const section=$('[data-diary-section="'+key+'"]')||$('#'+key);if(!section||section.hidden)continue;
  const initiallyVisible=!['meal-section','client-notes'].includes(key);section.hidden=!initiallyVisible;
  section.dataset.dashboardBlock=key;
  const row=document.createElement('label'),checkbox=document.createElement('input');checkbox.type='checkbox';checkbox.checked=initiallyVisible;checkbox.dataset.blockVisibility=key;
  row.append(checkbox,document.createTextNode(label));blockOptions.append(row);blocks.set(key,{section,checkbox});
  on(checkbox,'change',()=>showBlock(key,checkbox.checked));
  const close=document.createElement('button');close.type='button';close.className='dashboard-block-close';close.dataset.hideBlock=key;close.setAttribute('aria-label','Скрыть '+label);close.title='Скрыть блок';close.innerHTML=icon('x');
  const heading=section.querySelector(':scope > .heading');if(heading&&key!=='chart')heading.append(close);else{section.classList.add('dashboard-block-plain');section.prepend(close);}
  on(close,'click',()=>{showBlock(key,false);const focus=[blocksMenu.querySelector('summary'),$('[data-header-toggle]')].find(node=>node?.getClientRects().length);focus?.focus({preventScroll:true});});
 }
 const quality=$('[data-diary-section=quality]'),qualityHeading=quality.querySelector(':scope > .heading'),qualityCell=quality.querySelector('.summary th:first-child');
 const qualityClose=qualityHeading.querySelector('[data-hide-block]');qualityCell.replaceChildren(qualityHeading);
 const summaryTools=document.createElement('div');summaryTools.className='summary-header-tools';const stats=quality.querySelector('.inline-stats');summaryTools.append(stats.querySelector('.scores'),qualityClose);stats.prepend(summaryTools);
 const heat=$('[data-diary-section=heat]'),heatHeading=heat.querySelector(':scope > .heading'),heatTable=heat.querySelector('.heat'),heatLayout=document.createElement('div');heatLayout.className='heat-layout';
 const heatControls=document.createElement('aside');heatControls.className='heat-side-controls';heatControls.setAttribute('aria-label','Режим тепловой карты');heatHeading.className='heat-controls';heatHeading.querySelector('h3').remove();heatHeading.querySelector('[data-local-period]').remove();
 for(const [mode,label,name] of [['portions','Порции','soup'],['scores','Баллы','calculator']]){const button=heatHeading.querySelector('[data-heat-mode='+mode+']');button.setAttribute('aria-label',label);button.title=label;button.innerHTML=icon(name);}
 heatControls.append(heatHeading);heatTable.before(heatLayout);heatLayout.append(heatTable,heatControls);heat.style.width=(parseFloat(heat.style.width)+28)+'px';
 window.dispatchEvent(new Event('resize'));
 on(document,'pointerdown',event=>{if(blocksMenu.open&&!blocksMenu.contains(event.target))blocksMenu.open=false;});
 on(document,'keydown',event=>{if(event.key==='Escape'&&blocksMenu.open&&!root.querySelector('dialog[open]')){event.preventDefault();event.stopImmediatePropagation();blocksMenu.open=false;blocksMenu.querySelector('summary').focus();}},{capture:true});
 let headerHidden=false;
 function syncOwner(){
  const grid=$('.nutrition-grid'),heat=$('[data-diary-section=heat]'),quality=$('[data-diary-section=quality]');
  if(grid&&heat&&quality){const alongside=!heat.hidden&&!quality.hidden&&grid.clientWidth>=heat.clientWidth+558;if(grid.classList.contains('alongside')!==alongside){grid.classList.toggle('alongside',alongside);window.dispatchEvent(new Event('resize'));}}
  const height=Math.ceil($('.app-header').getBoundingClientRect().height);
  root.style.setProperty('--app-header-height',height+'px');
  for(const section of root.querySelectorAll('[data-dashboard-content] > .surface')){
   const h=section.querySelector('.heading');if(h)section.style.setProperty('--section-table-top',(height+Math.ceil(h.getBoundingClientRect().height))+'px');
  }
 }
 function setHeaderHidden(on){
  headerHidden=on;root.classList.toggle('header-hidden',on);
  $('[data-header-toggle]').setAttribute('aria-pressed',String(on));$('[data-header-toggle]').setAttribute('aria-label',on?'Показать шапку':'Скрыть шапку');$('[data-header-toggle]').title=(on?'Показать':'Скрыть')+' шапку · Alt Q / Alt Й';syncOwner();
  window.dispatchEvent(new Event('resize'));
  $('[data-header-toggle]').focus({preventScroll:true});
 }
 on($('[data-header-toggle]'),'click',()=>setHeaderHidden(!headerHidden));
 on($('[data-range-toggle]'),'click',e=>{const hidden=!$('.header-range').hidden;$('.header-range').hidden=hidden;e.currentTarget.setAttribute('aria-expanded',String(!hidden));e.currentTarget.setAttribute('aria-label',hidden?'Показать шкалу дней':'Скрыть шкалу дней');e.currentTarget.title=hidden?'Показать шкалу дней':'Скрыть шкалу дней';});
 const notes=$('#client-notes'),notesAnchor=document.createComment('consultation-notes'),drawer=$('#notes-dialog');
 notes.before(notesAnchor);let notesWasHidden=true;
 const notesButton=$('[data-notes-open]');
 on(notesButton,'click',()=>{notesWasHidden=notes.hidden;notes.hidden=false;drawer.append(notes);$('[data-notes-close]').hidden=false;drawer.showModal();});
 notesButton.disabled=false;
 on($('[data-notes-close]'),'click',()=>drawer.close());
 on(drawer,'close',()=>{notesAnchor.after(notes);notes.hidden=notesWasHidden;$('[data-notes-close]').hidden=true;$('[data-notes-open]').focus({preventScroll:true});});
 on(drawer,'click',e=>{if(e.target===drawer){const r=drawer.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)drawer.close();}});
 on(document,'keydown',e=>{
  if(e.altKey&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&e.code==='KeyQ'&&!e.repeat&&!e.target.closest('input,textarea,select,[contenteditable=true]')&&!root.querySelector('dialog[open]')){e.preventDefault();setHeaderHidden(!headerHidden);}
  else if(e.key==='Escape'&&headerHidden&&!root.querySelector('dialog[open]'))setHeaderHidden(false);
 });
 const observer=new ResizeObserver(syncOwner);observer.observe($('.app-header'));observer.observe(root);syncOwner();
 const calculator=$('[data-diary-metabolism]');
 const syncEnergy=()=>view.setEnergyProfile(calculator.metabolismDiaryProfile);
 on(calculator,'edabalans:metabolism-change',syncEnergy);syncEnergy();
 const destroy=view.destroy;
 view.destroy=()=>{abort.abort();observer.disconnect();destroy();root.classList.remove('client-diary-view');delete root.dashboardCanLeave;delete root.dashboardView;};
})().catch(error=>{
 const status=document.querySelector('[data-load-status]');status.hidden=false;status.textContent='Не удалось открыть дашборд. Обновите страницу.';console.error(error);
});
