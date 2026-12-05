
'use strict';
const svgPaths = {
  link:'<path d="M10 13.5h4m-5 2H7a4 4 0 0 1 0-8h4m4 0h2a4 4 0 0 1 0 8h-4"/>',
  grid:'<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  refresh:'<path d="M20 11a8 8 0 1 0-2 6m2-11v5h-5"/>',
  search:'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/>',
  tg:'<path d="m3 11 17-7-3.5 16-5-4-3 3v-4l8-7-10 5Z"/>',
  max:'<path d="M20 11.6a8 8 0 0 1-8 8c-1.6 0-3-.4-4.2-1.1L4 20l.9-4.2A8 8 0 1 1 20 11.6Z"/><path d="M8.2 14v-4.6l3.8 3.3 3.8-3.3V14"/>',
  info:'<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-8h.01"/>',
  back:'<path d="m14 6-6 6 6 6m-6-6h12"/>',
  close:'<path d="m6 6 12 12M18 6 6 18"/>',
  plus:'<path d="M12 5v14M5 12h14"/>',
  check:'<path d="m5 12 4 4L19 6"/>',
  calendar:'<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M8 3v4m8-4v4M3 10h18"/>'
};
const icon = name => '<svg viewBox="0 0 24 24" aria-hidden="true">' + svgPaths[name] + '</svg>';
document.querySelectorAll('[data-icon]').forEach(n => { n.innerHTML=icon(n.dataset.icon); });
const base='/admin/client-board';
const names = {tg:'Telegram',max:'MAX'};
const tabs = {overview:'Обзор',course:'Курс',offers:'Предложения',history:'История',materials:'Материалы'};
const q=s=>document.querySelector(s);
const escapeHTML = value => String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const nfmt = new Intl.NumberFormat('ru-RU');
const money = x => nfmt.format(x) + ' ₽';
const total = a => a.total;
const dateFmt = new Intl.DateTimeFormat('ru-RU',{day:'numeric',month:'long',timeZone:'Europe/Moscow'});
const timeFmt = new Intl.DateTimeFormat('ru-RU',{hour:'2-digit',minute:'2-digit',timeZone:'Europe/Moscow'});
const dm = x => x ? dateFmt.format(new Date(x.length===10 ? x+'T12:00:00+03:00' : x)) : '—';
const stamp = x => x ? dm(x)+' · '+timeFmt.format(new Date(x)) : '—';
let clients=[], details={}, today='', selected=new URLSearchParams(location.search).get('user')||'',tab='overview',filter='active',chosenDay=0,mode='',editId='',toastTimer,refreshing=null,paymentNotifications=[];
function profile(id){return {...clients.find(x=>x.id===id),...details[id]};}
async function request(path,body){
 const headers={'X-Client-Board-Request':'1'};
 if(body)headers['Content-Type']=body instanceof File?'application/octet-stream':'application/json';
 if(body instanceof File)headers['X-Client-Board-Filename']=encodeURIComponent(body.name);
 const response=await fetch(base+'/api'+path,body?{method:'POST',headers,body:body instanceof File?body:JSON.stringify(body)}:{cache:'no-store'});
 if(response.status===401){location.href='/admin?'+new URLSearchParams({next:base+'/'+location.search}); throw Error('Требуется вход администратора');}
 if(!response.ok){const data=await response.json().catch(()=>({})); throw Error(typeof data.detail==='string'?data.detail:'Доска недоступна');}
 return response.json();
}
function refresh(){
 if(refreshing)return refreshing;
 refreshing=(async()=>{
  const data=await request(''); clients=data.clients; today=data.today; paymentNotifications=data.paymentNotifications||[];
  q('#today').textContent=dm(today);
  if(!clients.some(p=>p.id===selected)){selected=clients.find(p=>!p.archived)?.id||'';tab='overview';chosenDay=0;}
  if(selected&&new URLSearchParams(location.search).get('user'))q('#workspace').classList.add('detail-open');
  drawList();
  updateNotificationBadge();
  if(selected&&(innerWidth>980||q('#workspace').classList.contains('detail-open')))await loadCard(selected);
 })().finally(()=>{refreshing=null;});
 return refreshing;
}
async function loadCard(id){
 const data=await request('/'+id);
 details[id]=data;
 if(selected===id){renderDetail(); if(tab==='materials')await loadMaterials(id);}
}
async function mutate(payload){
 await request('/'+selected,payload);
 await refreshing?.catch(()=>{});
 await refresh();
}
function dueText(date){
  if(date===today)return 'Сегодня';
  const d=new Date(date+'T12:00:00');
  return new Intl.DateTimeFormat('ru-RU',{day:'numeric',month:'long'}).format(d);
}
const pending = person => person.tasks.filter(x=>!x.done);
const flagged = person => pending(person).length>0||person.signals.length>0||(person.milestones||[]).length>0;
const chip = (label,tone='green') => '<span class="chip '+tone+'">'+escapeHTML(label)+'</span>';
function chatButton(p,channel){
  const target=p.contacts[channel];
  const image='<img class="brand-icon" alt="" src="'+base+'/static/'+(channel==='tg'?'telegram-plane.svg':'max-logo.png')+'">';
  const label=names[channel]+(target?'':' · нет связи');
  if(target?.url)return '<a class="icon-btn" href="'+escapeHTML(target.url)+'" target="_blank" rel="noopener noreferrer" title="'+label+'" aria-label="'+label+'">'+image+'</a>';
  return '<button type="button" class="icon-btn" data-chat="'+channel+'" data-id="'+p.id+'" title="'+label+'" aria-label="'+label+'" '+(target?'':'disabled')+'>'+image+'</button>';
}
function drawList(){
  const people=clients;
  const active=people.filter(p=>!p.archived);
  q('#active-count').textContent=active.length;
  q('#attention-count').textContent=active.filter(flagged).length;
  const needle=q('#search').value.trim().toLowerCase();
  const shown=people.filter(p=>(filter==='archived'?p.archived:!p.archived&&(filter!=='attention'||flagged(p)))&&(p.name+' '+(p.email||'')).toLowerCase().includes(needle));
  q('#clients').innerHTML=shown.length?shown.map(p=>{
    const count=pending(p).length+p.signals.length+(p.milestones||[]).length;
    const day=p.day?'День '+p.day+'/20':p.course?'Ожидает старта':p.state;
    const badge=count?'<button type="button" class="badge" data-open="'+p.id+'" data-section="tasks" title="Открытые напоминания" aria-label="Напоминания: '+count+'">'+count+'</button>':'';
    return '<div class="client-row '+(p.id===selected?'selected':'') +' '+(p.phase||'')+'"><div class="identity"><div class="client-title"><button type="button" class="name" data-open="'+p.id+'" title="'+escapeHTML(p.name)+'">'+escapeHTML(p.name)+'</button>'+(p.email&&p.email!==p.name?'<small title="'+escapeHTML(p.email)+'">'+escapeHTML(p.email)+'</small>':'')+'</div></div><div class="row-alert">'+badge+'</div><div class="mini-chat">'+chatButton(p,'tg')+chatButton(p,'max')+'</div><div class="row-status"><button type="button" class="status '+((p.courseFinished||p.done>=20)?'done':p.tone)+'" data-action="status" aria-expanded="false" aria-label="'+escapeHTML((p.courseFinished||p.done>=20)?'Мастер-класс завершён':day)+'">'+((p.courseFinished||p.done>=20)?icon('check'):'<span>'+escapeHTML(day)+'</span>')+'</button><div class="popover"><b>'+escapeHTML(p.state)+'</b><br>Завершено дней: '+p.done+' из 20<br>'+escapeHTML(p.signals.join(' · ') || (p.last?'Учебная активность: '+stamp(p.last):'Пока без учебных отметок'))+'</div></div><div class="row-total">'+nfmt.format(total(p))+'</div></div>';
  }).join(''):'<p class="empty">Клиенты не найдены</p>';
  document.querySelectorAll('[data-filter]').forEach(x=>x.setAttribute('aria-pressed',String(x.dataset.filter===filter)));
}
function section(title,body,action='',id=''){
  return '<section class="card section-card"'+(id?' id="'+id+'"':'')+'><div class="section-head"><h3>'+title+'</h3>'+action+'</div>'+body+'</section>';
}
function item(title,small='',right=''){
  return '<div class="item"><div><b>'+escapeHTML(title)+'</b>'+(small?'<p class="muted note-text">'+escapeHTML(small)+'</p>':'')+'</div>'+right+'</div>';
}
function stat(label,value,note='',tone=''){
 return '<div class="stat '+tone+'"><div>'+label+'</div><b>'+value+'</b>'+(note?'<small>'+note+'</small>':'')+'</div>';
}

const materialKinds={audio:'Голосовое',notes:'Заметки к консультации',consultation:'Итоги консультации',diary:'Дневник',calories:'Выгрузка калорий',messages:'Переписка',transcript:'Расшифровка'};
const materialCache={};
let selectedSource=null;
async function loadMaterials(id){
  materialCache[id]=await request('/'+id+'/materials');
  if(id===selected&&tab==='materials')renderDetail();
}
function materialPanel(p){
  const files=materialCache[p.id];
  const list=files?.map(x=>item(x.title, materialKinds[x.kind]+' · '+dm(x.meeting_date||x.created_at)+(x.summary?'\n'+x.summary:''),
    '<div class="app-links">'+(x.kind==='audio'
      ?'<a class="control" href="'+base+'/api/'+p.id+'/materials/'+x.id+'/audio">Скачать</a>'
      :'<button type="button" class="control" data-action="material-open" data-record="'+x.id+'">Оригинал</button>')+
    '<button type="button" class="control" data-action="material-summary" data-record="'+x.id+'">Саммари</button></div>')).join('');
  return section('Материалы клиента',list||'<p class="muted">'+(files?'Материалов пока нет':'Загружаю материалы…')+'</p>',
    '<div class="app-links"><button type="button" class="control" data-action="material-add">'+icon('plus')+'Текст</button>'+
    '<button type="button" class="control" data-action="audio-add">'+icon('plus')+'Голосовое</button></div>');
}
function consultationPanel(p){
  const rows=p.consultations||[];
  const items=rows.map(x=>item(x.title,dm(x.date)+(x.time?' · '+x.time:'')+(x.done?' · отмечена в таймдоске':''))).join('');
  return section('Консультации',items||'<p class="muted">Встречи не запланированы</p>',
    '<button type="button" class="control" data-action="schedule">'+icon('plus')+'Запланировать</button>');
}
function dueNotifications(){
  const due=[];
  for(const p of clients.filter(x=>!x.archived)){
    for(const m of p.milestones||[])due.push({user:p.id,title:m.title,detail:m.reason+(m.question?'\n'+m.question:''),type:'Курс'});
    for(const task of pending(p).filter(x=>x.date<=today))due.push({user:p.id,title:task.label,detail:dueText(task.date),type:'Напоминание'});
    for(const x of (p.consultations||[]).filter(x=>!x.done&&x.date<=today))due.push({user:p.id,title:x.title,detail:dm(x.date)+(x.time?' · '+x.time:''),type:'Консультация'});
  }
  return due;
}
function updateNotificationBadge(){
  const count=dueNotifications().length;
  q('#notification-count').hidden=!count;
  q('#notification-count').textContent=count;
}
function notificationsBody(){
  const list=dueNotifications().map(x=>item(x.title,profile(x.user).name+' · '+x.type+'\n'+x.detail,
    '<button type="button" class="control" data-notification-client="'+x.user+'">Карточка</button>')).join('');
  const payments=paymentNotifications.map(x=>item(x.title,profile(x.user).name+' · '+stamp(x.at)+(x.product?'\n'+x.product:'')+(x.amount==null?'':' · '+nfmt.format(x.amount)+' '+(x.currency==='RUB'?'₽':x.currency)),
    '<button type="button" class="control" data-notification-client="'+x.user+'">Карточка</button>')).join('');
  return '<div class="notification-block"><h3>Кому написать</h3>'+(list||'<p class="muted">На сегодня уведомлений нет</p>')+
    '<h3>Оплаты</h3>'+(payments||'<p class="muted">Уведомлений об оплатах пока нет</p>')+'</div>';
}

function tasksPanel(p){
  const rows=pending(p);
  const signals=(p.milestones||[]).map(x=>item(x.title,x.reason+(x.question?'\n'+x.question:''),
    '<button type="button" class="icon-btn" data-action="ack" data-key="'+escapeHTML(x.id)+'" aria-label="Отметить сигнал выполненным" title="Выполнено">'+icon('check')+'</button>')).join('')
    +p.signals.map(s=>item(s,'Сигнал доски',chip('Проверить','red'))).join('');
  return section('Напоминания',signals+(rows.length?rows.map(t=>{
    const status=t.date<today?'Просрочено':dueText(t.date);
    const actions='<div class="task-actions"><button type="button" class="icon-btn" data-action="reschedule" data-task="'+t.id+'" aria-label="Перенести напоминание" title="Перенести">'+icon('calendar')+'</button><button type="button" class="icon-btn" data-action="done" data-task="'+t.id+'" aria-label="Выполнено" title="Выполнено">'+icon('check')+'</button></div>';
    return '<div class="item"><div class="task-start"><span class="dot"></span><div><b>'+escapeHTML(t.label)+'</b><p class="muted">'+status+(t.date<today?' · '+dueText(t.date):'')+'</p></div></div>'+actions+'</div>';
  }).join(''):(signals?'':'<p class="muted">Открытых напоминаний нет</p>')),'<button type="button" class="control" data-action="remind">'+icon('plus')+'Добавить</button>','tasks');
}
function coursePanel(p,expanded=false){
 const current=p.days.find(x=>x.number===(chosenDay||p.day));
 const caption=current?'День '+current.number+' из '+p.days.length+' · '+current.title:'Первый день пока не открыт';
 const days=p.days.length?'<div class="days" aria-label="Дни Мастер-класса">'+p.days.map(x=>'<button type="button" class="day '+(x.done?'done':x.opened?'current':'')+'" data-day="'+x.number+'" aria-label="День '+x.number+' · '+escapeHTML(x.title)+'" aria-pressed="'+(current?.number===x.number)+'">'+x.number+'</button>').join('')+'</div>':'';
 const materials=expanded&&current?current.items.map(x=>item(x.title,'',chip(x.done?'Пройден':'Без отметки',x.done?'green':'purple'))).join(''):'';
 return section('Мастер-класс','<div class="course-meta"><b>'+escapeHTML(caption)+'</b></div>'+days+materials+
  (expanded?item('Активность в ЛК',p.activity?stamp(p.activity):'Пока не отмечена'):'')+
  '<p class="subtitle">DQS · '+(p.dqsLast?p.dqsWeek+' дн. за неделю · последняя запись '+dm(p.dqsLast):'Сохранённых записей пока нет')+'</p>',
  expanded?'':'<button type="button" class="control" data-tab="course">Подробнее</button>');
}
function offerPanel(p,full=false){
 const price=o=>'<strong class="row-total">'+money(o.amount)+'</strong>';
 const active=p.offers.map(o=>item(o.title,o.expires?'До '+stamp(o.expires):'Личный кабинет',price(o))).join('');
 return section('Доступные предложения',active||'<p class="muted">'+escapeHTML(p.offerState)+'</p>',full?'':'<button type="button" class="control" data-tab="offers">Все</button>')+
 (full?section('Выставленные счета',p.seen.map(o=>item(o.title,stamp(o.date)+' · '+({paid:'оплачен',pending:'ожидает оплаты',expired:'истёк'}[o.note]||'зафиксирован'),price(o))).join('')||'<p class="muted">Счетов по этим предложениям пока нет</p>'):'');
}
function notesPanel(p,full=false){
 const notes=full?p.notes:p.notes.slice(0,1);
 return section('Заметки',notes.map(o=>item(dm(o.date),o.body)).join('')||'<p class="muted">Заметок пока нет</p>','<button type="button" class="control" data-action="note">'+icon('plus')+'Добавить</button>');
}
function renderDetail(){
 const pane=q('#detail');
 if(!selected){pane.innerHTML='<p class="card empty">Пока нет клиентов</p>';return;}
 if(!details[selected]){pane.innerHTML='<p class="card empty">Загружаю карточку…</p>';return;}
 const p=profile(selected);
 const initials=p.name.split(' ').map(x=>x[0]).slice(0,2).join('').toUpperCase();
 const head='<button type="button" class="control back" data-action="back">'+icon('back')+'К списку</button><div class="card person-head"><div class="person-row"><div class="person-title"><span class="avatar">'+escapeHTML(initials)+'</span><div><h2>'+escapeHTML(p.name)+'</h2><p class="person-sub">'+escapeHTML(p.state)+'</p></div></div><div class="person-actions">'+chatButton(p,'tg')+chatButton(p,'max')+'<button type="button" class="icon-btn" data-action="copy-link" aria-label="Скопировать ссылку на карточку" title="Скопировать ссылку на карточку">'+icon('link')+'</button></div></div><nav class="tabs person-tabs" aria-label="Разделы карточки">'+Object.entries(tabs).map(([k,v])=>'<button type="button" data-tab="'+k+'" aria-pressed="'+(k===tab)+'">'+v+'</button>').join('')+'</nav></div>';
 const finance='<div class="stats">'+stat('Оплачено всего',money(total(p)),p.payments.length+' · платежи')+stat('Ближайшая оплата',p.next?dm(p.next):'Нет даты',p.next?money(p.nextAmount)+' · сопровождение':'','gold')+stat('Сопровождение',p.support?'Активно':'Нет',p.support?'До '+dm(p.supportUntil):'','green')+'</div>';
 const userQuery=encodeURIComponent(p.id);
 const apps=section('Приложения','<div class="app-links"><a class="control" href="/admin/client-diary?view=apps&amp;user='+userQuery+'" target="_blank" rel="noopener">Дашборд</a>'+
   '<a class="control" href="/training?app_user='+userQuery+'" target="_blank" rel="noopener">Силовые</a>'+
   '<a class="control" href="/metabolism?app_user='+userQuery+'" target="_blank" rel="noopener">Метаболизм</a></div>');
 const manage='<a class="control" href="/crm?user='+userQuery+'#course-access" target="_blank" rel="noopener">Управлять</a>';
 const bought=section('Куплено и открыто',p.bought.map(x=>item(x.title,x.expires?'До '+dm(x.expires):'',chip('Доступ'))).join('')||'<p class="muted">Нет активных доступов</p>',manage);
 const archive='<button type="button" class="control" data-action="'+(p.archived?'restore':'archive')+'">'+(p.archived?'Вернуть из архива':'В архив')+'</button>';
 const paid=section('Оплаты',p.payments.map(x=>item(x.title,dm(x.date),'<strong class="row-total">'+nfmt.format(x.amount)+' '+escapeHTML(x.currency==='RUB'?'₽':x.currency)+'</strong>')).join(''));
 const closeout=p.canClose&&!p.archived&&!pending(p).length?section('Можно завершить','<p class="muted">Все дни пройдены. Можно убрать карточку из активных.</p>',archive):'';
 const modules={overview:()=>finance+apps+closeout+tasksPanel(p)+consultationPanel(p)+(p.course?coursePanel(p):'')+bought+offerPanel(p)+notesPanel(p),
 course:()=>coursePanel(p,true),offers:()=>offerPanel(p,true),materials:()=>materialPanel(p),
 history:()=>finance+paid+notesPanel(p,true)+section('Карточка клиента','<a class="control" href="/crm?user='+encodeURIComponent(p.id)+'">Открыть в CRM</a>',archive)};
 pane.innerHTML=head+modules[tab]();
}
function say(text){
  q('#toast').hidden=false;
  q('#toast').textContent=text;
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>{q('#toast').hidden=true;},2300);
}
async function openCard(id,focusTasks){
 const changed=selected!==id;
 selected=id;tab='overview';chosenDay=0;
 const url=new URL(location.href);
 url.searchParams.set('user',id);
 history.replaceState(null,'',url);
 if(changed)q('#detail').scrollTop=0;
 q('#workspace').classList.add('detail-open');drawList();renderDetail();
 if(innerWidth<=980)window.scrollTo(0,0);
 await loadCard(id);
 if(focusTasks&&selected===id)q('#tasks')?.scrollIntoView({block:'nearest'});
}
function showModal(next,title,body,withSave=true){
  mode=next;
  q('#modal-title').textContent=title;
  q('#dialog-body').innerHTML=body;
  q('#dialog-save').hidden=!withSave;
  q('#dialog').showModal();
}
function attempt(action){Promise.resolve().then(action).catch(error=>say(error.message));}
document.addEventListener('click',event=>{
  const b=event.target.closest('button');
  if(!b)return;
  const d=b.dataset;
  if(d.filter){filter=d.filter;drawList();return;}
  if(d.open){attempt(()=>openCard(d.open,d.section==='tasks'));return;}
  if(d.chat){const p=profile(d.id);showModal('contact',names[d.chat],'<p class="subtitle">'+escapeHTML(p.name)+' · ID '+escapeHTML(p.contacts[d.chat].id||'не указан')+'</p><p><a class="control" href="/crm?user='+encodeURIComponent(p.id)+'">Открыть контакты в CRM</a></p>',false);return;}
  if(d.tab){tab=d.tab;renderDetail();if(tab==='materials')attempt(()=>loadMaterials(selected));return;}
  if(d.day){chosenDay=Number(d.day);tab='course';renderDetail();q('.day[aria-pressed=true]')?.focus();return;}
  if(d.action==='status'){
    const wrap=b.closest('.row-status');
    const on=wrap.classList.toggle('open');
    b.setAttribute('aria-expanded',String(on));
    if(!on)b.blur();
  }
  if(d.action==='back'){q('#workspace').classList.remove('detail-open'); const url=new URL(location.href); url.searchParams.delete('user'); history.replaceState(null,'',url); window.scrollTo(0,0);}
  if(d.action==='close')q('#dialog').close();
  if(d.action==='note')showModal('note','Заметка о контакте','<label>Тема<input name="title" required maxlength="80"></label><label>Что обсудили<textarea name="body" required maxlength="600"></textarea></label>');
  if(d.action==='remind')showModal('remind','Новое напоминание','<label>Что сделать<input name="label" required maxlength="100"></label><label>Дата<input name="date" type="date" value="'+today+'" required></label>');
  if(d.action==='reschedule'){
    editId=d.task;
    const entry=profile(selected).tasks.find(x=>x.id===editId);
    showModal('reschedule','Перенести напоминание','<p class="subtitle">'+escapeHTML(entry.label)+'</p><label>Новая дата<input name="date" type="date" required value="'+entry.date+'"></label>');
  }
  if(d.notificationClient){q('#dialog').close();attempt(()=>openCard(d.notificationClient,true));return;}
  if(d.action==='notifications')showModal('notifications','Уведомления',notificationsBody(),false);
  if(d.action==='copy-link')attempt(async()=>{
    await navigator.clipboard.writeText(location.origin+base+'/?user='+encodeURIComponent(selected));
    say('Ссылка скопирована');
  });
  if(d.action==='ack')attempt(async()=>{await mutate({action:'ack',key:d.key});say('Сигнал отмечен');});
  if(d.action==='schedule')showModal('schedule','Запланировать консультацию',
    '<label>Дата<input name="date" type="date" value="'+today+'" required></label><label>Время<input name="time" type="time"></label><label>Минут<input name="duration" type="number" min="1" max="1440" value="60"></label>');
  if(d.action==='audio-add')showModal('audio','Добавить голосовое',
    '<label>Аудиофайл<input name="audio" type="file" accept=".ogg,.opus,.mp3,.m4a,.wav,.aac,.amr,.flac,.webm" required></label>'+
    '<p class="muted">До 20 МБ. Расшифровку можно добавить отдельно, когда она будет готова.</p>');
  if(d.action==='material-add'){
    selectedSource=null;
    showModal('material','Добавить материал','<label>Вид<select name="kind">'+Object.entries(materialKinds).filter(([k])=>k!=='audio').map(([k,v])=>'<option value="'+k+'">'+v+'</option>').join('')+'</select></label>'+
      '<label>Название<input name="title" maxlength="140" required></label><label>Дата консультации<input name="meeting_date" type="date"></label>'+
      '<label>Текстовый файл<input name="file" type="file" accept=".txt,.md,.csv,.tsv,.json,.log"></label>'+
      '<label>Оригинал<textarea name="body" required></textarea></label><label>Саммари<textarea name="summary"></textarea></label>');
    const input=q('input[name=file]');
    const preview=q('textarea[name=body]');
    preview.addEventListener('input',()=>{selectedSource=null;});
    input.addEventListener('change',event=>{
      selectedSource=null;
      const file=event.target.files[0];
      if(!file)return;
      if(file.size>1024*1024){say('Текстовый файл должен быть до 1 МБ');return;}
      attempt(async()=>{
        const bytes=await file.arrayBuffer();
        if(input.files[0]!==file||!preview.isConnected)return;
        try{
          selectedSource=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(bytes);
          preview.value=selectedSource;
        }catch{
          say('Для загрузки нужен текстовый файл в UTF-8');
        }
      });
    });
  }
  if(d.action==='material-summary'){
    editId=d.record;
    const source=materialCache[selected]?.find(x=>x.id===editId);
    if(source){
      showModal('material-summary',source.title,'<label>Саммари<textarea name="summary"></textarea></label>');
      q('textarea[name=summary]').value=source.summary||'';
    }
  }
  if(d.action==='material-open')attempt(async()=>{
    const source=await request('/'+selected+'/materials/'+d.record);
    showModal('material-read',source.title,'<pre class="original-text"></pre>',false);
    q('.original-text').textContent=source.body;
  });
  if(d.action==='done')attempt(async()=>{await mutate({action:'done',id:d.task});say('Напоминание выполнено');});
  if(d.action==='archive'||d.action==='restore')showModal(d.action,d.action==='archive'?'Архивировать клиента':'Вернуть клиента', '<p class="subtitle">История платежей и заметок сохраняется.</p>');
  if(b.id==='refresh')attempt(async()=>{await refresh();say('Данные обновлены');});
});
q('#search').addEventListener('input',drawList);
q('#dialog-form').addEventListener('submit',event=>{
 event.preventDefault();
 const data=new FormData(event.currentTarget);
 const payload={action:mode};
 if(mode==='remind'){payload.label=data.get('label').trim();payload.date=data.get('date');if(!payload.label)return;}
 if(mode==='reschedule'){payload.id=editId;payload.date=data.get('date');}
 if(mode==='schedule'){payload.date=data.get('date');payload.time=data.get('time')||null;payload.duration=data.get('duration')?Number(data.get('duration')):null;}
 if(mode==='note'){payload.label=data.get('title').trim();payload.body=data.get('body').trim();if(!payload.label||!payload.body)return;}
 attempt(async()=>{
  q('#dialog-save').disabled=true;
  try{
   if(mode==='audio'){
    const file=data.get('audio');
    if(!file?.size||file.size>20*1024*1024)throw Error('Выберите аудиофайл до 20 МБ');
    await request('/'+selected+'/materials/audio',file);
    await loadMaterials(selected);
   }else if(mode==='material'){
    const id=selected;
    await request('/'+id+'/materials',{
     kind:data.get('kind'),title:data.get('title'),body:selectedSource??data.get('body'),
     summary:data.get('summary')||'',meeting_date:data.get('meeting_date')||null,
    });
    await refreshing?.catch(()=>{});
    await refresh();
   }else if(mode==='material-summary'){
    await request('/'+selected+'/materials/'+editId+'/summary',{summary:data.get('summary')});
    await loadMaterials(selected);
   }else await mutate(payload);
   q('#dialog').close();say('Сохранено');
  }finally{q('#dialog-save').disabled=false;}
 });
});
attempt(refresh);
setInterval(()=>{if(!document.hidden&&!q('#dialog').open)attempt(refresh);},60000);
