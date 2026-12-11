(async () => {
 'use strict';
 const root=document.getElementById('diary-three-tables'),$=s=>root.querySelector(s),source=root.dashboardSource;
 const {mountClientDiaryView}=await import('/admin/static/client-dashboard-view.mjs');
 const {positionClientPopup}=await import('/assets/app-client-picker.mjs?v=20261211-favorite-stars');
 root.classList.add('client-diary-view');
 for(const [oldKey,newKey] of [['client-dashboard-column-widths-v3','client-dashboard:columns'],['client-dashboard-chart-v2','client-dashboard:chart']]){
  try{if(localStorage.getItem(newKey)===null&&localStorage.getItem(oldKey)!==null)localStorage.setItem(newKey,localStorage.getItem(oldKey));}catch{}
 }
 const view=mountClientDiaryView($('[data-diary-view]'),{
  storageKey:'client-dashboard',
  data:{startDate:source.date(0).toISOString().slice(0,10),days:source.records.map((r,i)=>({...r,date:source.date(i).toISOString().slice(0,10)})),categories:source.rules.map(r=>({id:r[0],icon:r[1],label:r[2],grams:r[3],scores:r[4]})),original:source.original,edits:source.edits,tableFrom:source.date(source.tableFromIndex).toISOString().slice(0,10)},
  controls:{header:$('.app-header'),days:$('.header-days'),scale:$('[data-scale]'),all:$('[data-all]'),from:$('[data-from]'),to:$('[data-to]'),period:$('[data-period-label]')},
  saveTraining:source.saveTraining
 });
 const chart=$('[data-diary-section=chart]');
 for(const id of ['meal-section','energy-summary-section','metabolism-section','client-notes']){
  const section=$('#'+id);if(section)chart.before(section);
 }
 window.dispatchEvent(new Event('resize'));
 delete root.dashboardSource;root.dashboardCanLeave=view.canLeave;root.dashboardView=view;
 const abort=new AbortController(),on=(node,type,fn)=>node.addEventListener(type,fn,{signal:abort.signal});
 const icon=name=>'<svg viewBox="0 0 24 24" aria-hidden="true"><use href="/assets/ui-icons/lucide.svg#'+name+'"></use></svg>';
 for(const button of root.querySelectorAll('[data-toolbar-icon]'))button.insertAdjacentHTML('afterbegin',icon(button.dataset.toolbarIcon));
 $('[data-range-toggle]').innerHTML=icon('layout-grid');
 $('[data-header-toggle]').innerHTML=$('[data-header-restore]').innerHTML=icon('chevron-down');
 $('[data-header-toggle] svg').style.transform='rotate(180deg)';
 let headerHidden=false;
 function syncOwner(){
  const height=Math.ceil($('.app-header').getBoundingClientRect().height);
  root.style.setProperty('--app-header-height',height+'px');
  for(const section of root.querySelectorAll('[data-dashboard-content] > .surface')){
   const h=section.querySelector('.heading');if(h)section.style.setProperty('--section-table-top',(height+Math.ceil(h.getBoundingClientRect().height))+'px');
  }
 }
 function setHeaderHidden(on){
  if(on&&!headerHidden){
   const {left,top,width,height}=$('[data-header-toggle]').getBoundingClientRect();
   const restore=$('[data-header-restore]');
   Object.assign(restore.style,{left:'calc(100vw - '+(innerWidth-left)+'px)',right:'auto',top:top+'px',width:width+'px',height:height+'px'});
  }
  headerHidden=on;root.classList.toggle('header-hidden',on);
  $('[data-header-toggle]').setAttribute('aria-pressed',String(on));$('[data-header-restore]').hidden=!on;syncOwner();
  window.dispatchEvent(new Event('resize'));
  (on?$('[data-header-restore]'):$('[data-header-toggle]')).focus({preventScroll:true});
 }
 on($('[data-header-toggle]'),'click',()=>setHeaderHidden(true));
 on($('[data-header-restore]'),'click',()=>setHeaderHidden(false));
 on($('[data-range-toggle]'),'click',e=>{const hidden=!$('.header-range').hidden;$('.header-range').hidden=hidden;e.currentTarget.setAttribute('aria-expanded',String(!hidden));e.currentTarget.setAttribute('aria-label',hidden?'Показать шкалу дней':'Скрыть шкалу дней');e.currentTarget.title=hidden?'Показать шкалу дней':'Скрыть шкалу дней';});
 const notes=$('#client-notes'),notesAnchor=document.createComment('consultation-notes'),drawer=$('#notes-drawer');
 notes.before(notesAnchor);
 const notesButton=$('[data-notes-open]');
 const positionNotes=()=>{if(drawer.open)positionClientPopup(drawer,notesButton);};
 on(notesButton,'click',()=>{drawer.append(notes);$('[data-notes-close]').hidden=false;drawer.showModal();positionNotes();});
 on(window,'resize',positionNotes);
 on($('[data-notes-close]'),'click',()=>drawer.close());
 on(drawer,'close',()=>{notesAnchor.after(notes);$('[data-notes-close]').hidden=true;$('[data-notes-open]').focus({preventScroll:true});});
 on(drawer,'click',e=>{if(e.target===drawer){const r=drawer.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)drawer.close();}});
 on(document,'keydown',e=>{
  if(e.altKey&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&e.code==='KeyQ'&&!e.repeat&&!e.target.closest('input,textarea,select,[contenteditable=true]')&&!root.querySelector('dialog[open]')){e.preventDefault();setHeaderHidden(!headerHidden);}
  else if(e.key==='Escape'&&headerHidden&&!root.querySelector('dialog[open]'))setHeaderHidden(false);
 });
 const observer=new ResizeObserver(syncOwner);observer.observe($('.app-header'));syncOwner();
 const destroy=view.destroy;
 view.destroy=()=>{abort.abort();observer.disconnect();destroy();root.classList.remove('client-diary-view');delete root.dashboardCanLeave;delete root.dashboardView;};
})().catch(error=>{
 const status=document.querySelector('[data-load-status]');status.hidden=false;status.textContent='Не удалось открыть дашборд. Обновите страницу.';console.error(error);
});
