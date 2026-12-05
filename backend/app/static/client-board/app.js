
'use strict';
const svgPaths = {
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
const tabs = {overview:'Обзор',course:'Курс',offers:'Предложения',history:'История'};
const q=s=>document.querySelector(s);
const escapeHTML = value => String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const nfmt = new Intl.NumberFormat('ru-RU');
const money = x => nfmt.format(x) + ' ₽';
const total = a => a.total;
const dateFmt = new Intl.DateTimeFormat('ru-RU',{day:'numeric',month:'long',timeZone:'Europe/Moscow'});
const timeFmt = new Intl.DateTimeFormat('ru-RU',{hour:'2-digit',minute:'2-digit',timeZone:'Europe/Moscow'});
const dm = x => x ? dateFmt.format(new Date(x.length===10 ? x+'T12:00:00+03:00' : x)) : '—';
const stamp = x => x ? dm(x)+' · '+timeFmt.format(new Date(x)) : '—';
let clients=[], details={}, today='', selected='',tab='overview',filter='active',chosenDay=0,mode='',editId='',toastTimer,refreshing=null;
function profile(id){return {...clients.find(x=>x.id===id),...details[id]};}
async function request(path,body){
 const response=await fetch(base+'/api'+path,body?{method:'POST',headers:{'Content-Type':'application/json','X-Client-Board-Request':'1'},body:JSON.stringify(body)}:{cache:'no-store'});
 if(response.status===401){location.href='/admin?next=/admin/client-board/'; throw Error('Требуется вход администратора');}
 if(!response.ok){const data=await response.json().catch(()=>({})); throw Error(typeof data.detail==='string'?data.detail:'Доска недоступна');}
 return response.json();
}
function refresh(){
 if(refreshing)return refreshing;
 refreshing=(async()=>{
  const data=await request(''); clients=data.clients; today=data.today;
  q('#today').textContent=dm(today);
  if(!clients.some(p=>p.id===selected)){selected=clients.find(p=>!p.archived)?.id||'';tab='overview';chosenDay=0;}
  drawList();
  if(selected&&(innerWidth>790||q('#workspace').classList.contains('detail-open')))await loadCard(selected);
 })().finally(()=>{refreshing=null;});
 return refreshing;
}
async function loadCard(id){
 const data=await request('/'+id);
 details[id]=data;
 if(selected===id)renderDetail();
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
const flagged = person => pending(person).length>0||person.signals.length>0;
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
  const shown=people.filter(p=>(filter==='archived'?p.archived:!p.archived&&(filter!=='attention'||flagged(p)))&&p.name.toLowerCase().includes(needle));
  q('#clients').innerHTML=shown.length?shown.map(p=>{
    const count=pending(p).length+p.signals.length;
    const day=p.day?'День '+p.day+'/20':p.course?'Ожидает старта':p.state;
    const badge=count?'<button type="button" class="badge" data-open="'+p.id+'" data-section="tasks" title="Открытые напоминания" aria-label="Напоминания: '+count+'">'+count+'</button>':'';
    return '<div class="client-row '+(p.id===selected?'selected':'')+'"><div class="identity"><div class="client-title"><button type="button" class="name" data-open="'+p.id+'">'+escapeHTML(p.name)+'</button>'+badge+'</div><div class="mini-chat">'+chatButton(p,'tg')+chatButton(p,'max')+'</div></div><div class="row-status"><button type="button" class="status '+p.tone+'" data-action="status" aria-expanded="false">'+day+icon('info')+'</button><div class="popover"><b>'+escapeHTML(p.state)+'</b><br>Завершено дней: '+p.done+' из 20<br>'+escapeHTML(p.signals.join(' · ') || (p.last?'Учебная активность: '+stamp(p.last):'Пока без учебных отметок'))+'</div></div><div class="row-total">'+nfmt.format(total(p))+'</div></div>';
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
function tasksPanel(p){
  const rows=pending(p);
  const signals=p.signals.map(s=>item(s,'Сигнал доски',chip('Проверить','red'))).join('');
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
 const head='<button type="button" class="control back" data-action="back">'+icon('back')+'К списку</button><div class="card person-head"><div class="person-row"><div class="person-title"><span class="avatar">'+escapeHTML(initials)+'</span><div><h2>'+escapeHTML(p.name)+'</h2><p class="person-sub">'+escapeHTML(p.state)+'</p></div></div><div class="person-actions">'+chatButton(p,'tg')+chatButton(p,'max')+'</div></div><nav class="tabs person-tabs" aria-label="Разделы карточки">'+Object.entries(tabs).map(([k,v])=>'<button type="button" data-tab="'+k+'" aria-pressed="'+(k===tab)+'">'+v+'</button>').join('')+'</nav></div>';
 const finance='<div class="stats">'+stat('Оплачено всего',money(total(p)),p.payments.length+' · платежи')+stat('Ближайшая оплата',p.next?dm(p.next):'Нет даты',p.next?money(p.nextAmount)+' · сопровождение':'','gold')+stat('Сопровождение',p.support?'Активно':'Нет',p.support?'До '+dm(p.supportUntil):'','green')+'</div>';
 const bought=section('Куплено и открыто',p.bought.map(x=>item(x.title,x.expires?'До '+dm(x.expires):'',chip('Доступ'))).join('')||'<p class="muted">Нет активных доступов</p>');
 const archive='<button type="button" class="control" data-action="'+(p.archived?'restore':'archive')+'">'+(p.archived?'Вернуть из архива':'В архив')+'</button>';
 const paid=section('Оплаты',p.payments.map(x=>item(x.title,dm(x.date),'<strong class="row-total">'+nfmt.format(x.amount)+' '+escapeHTML(x.currency==='RUB'?'₽':x.currency)+'</strong>')).join(''));
 const closeout=p.canClose&&!p.archived&&!pending(p).length?section('Можно завершить','<p class="muted">Все дни пройдены. Можно убрать карточку из активных.</p>',archive):'';
 const modules={overview:()=>finance+closeout+tasksPanel(p)+(p.course?coursePanel(p):'')+bought+offerPanel(p)+notesPanel(p),
 course:()=>coursePanel(p,true),offers:()=>offerPanel(p,true),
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
 selected=id;tab='overview';chosenDay=0;
 q('#workspace').classList.add('detail-open');drawList();renderDetail();
 if(innerWidth<=790)window.scrollTo(0,0);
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
  if(d.tab){tab=d.tab;renderDetail();return;}
  if(d.day){chosenDay=Number(d.day);tab='course';renderDetail();q('.day[aria-pressed=true]')?.focus();return;}
  if(d.action==='status'){
    const wrap=b.closest('.row-status');
    const on=wrap.classList.toggle('open');
    b.setAttribute('aria-expanded',String(on));
    if(!on)b.blur();
  }
  if(d.action==='back'){q('#workspace').classList.remove('detail-open'); window.scrollTo(0,0);}
  if(d.action==='close')q('#dialog').close();
  if(d.action==='note')showModal('note','Заметка о контакте','<label>Тема<input name="title" required maxlength="80"></label><label>Что обсудили<textarea name="body" required maxlength="600"></textarea></label>');
  if(d.action==='remind')showModal('remind','Новое напоминание','<label>Что сделать<input name="label" required maxlength="100"></label><label>Дата<input name="date" type="date" value="'+today+'" required></label>');
  if(d.action==='reschedule'){
    editId=d.task;
    const entry=profile(selected).tasks.find(x=>x.id===editId);
    showModal('reschedule','Перенести напоминание','<p class="subtitle">'+escapeHTML(entry.label)+'</p><label>Новая дата<input name="date" type="date" required value="'+entry.date+'"></label>');
  }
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
 if(mode==='note'){payload.label=data.get('title').trim();payload.body=data.get('body').trim();if(!payload.label||!payload.body)return;}
 attempt(async()=>{
  q('#dialog-save').disabled=true;
  try{await mutate(payload);q('#dialog').close();say('Сохранено');}finally{q('#dialog-save').disabled=false;}
 });
});
attempt(refresh);
setInterval(()=>{if(!document.hidden&&!q('#dialog').open)attempt(refresh);},60000);
