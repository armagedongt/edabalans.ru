
'use strict';
const svgPaths = {
  link:'<path d="m11 6 1.5-1.5a5 5 0 0 1 8.415 3.51A5 5 0 0 1 19.5 11.5L18 13"/><path d="m13 18-1.5 1.5a5 5 0 0 1-8.415-3.51A5 5 0 0 1 4.5 12.5L6 11"/><path d="m9 15 6-6"/>',
  grid:'<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  refresh:'<path d="M20 11a8 8 0 1 0-2 6m2-11v5h-5"/>',
  bell:'<path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9m-8 12a2 2 0 0 0 4 0"/>',
  search:'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/>',
  tg:'<path d="m3 11 17-7-3.5 16-5-4-3 3v-4l8-7-10 5Z"/>',
  max:'<path d="M20 11.6a8 8 0 0 1-8 8c-1.6 0-3-.4-4.2-1.1L4 20l.9-4.2A8 8 0 1 1 20 11.6Z"/><path d="M8.2 14v-4.6l3.8 3.3 3.8-3.3V14"/>',
  info:'<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-8h.01"/>',
  back:'<path d="m14 6-6 6 6 6m-6-6h12"/>',
  close:'<path d="m6 6 12 12M18 6 6 18"/>',
  plus:'<path d="M12 5v14M5 12h14"/>',
  pencil:'<path d="M12 20h9M16 4a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4Z"/>',
  check:'<path d="m5 12 4 4L19 6"/>',
  calendar:'<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M8 3v4m8-4v4M3 10h18"/>'
};
const icon = name => '<svg viewBox="0 0 24 24" aria-hidden="true">' + svgPaths[name] + '</svg>';
document.querySelectorAll('[data-icon]').forEach(n => { n.innerHTML=icon(n.dataset.icon); });
const base='/admin/client-board';
const names = {tg:'Telegram',max:'MAX'};
const tabs = {overview:'Обзор',journeys:'Воронки и переходы',course:'Курсы',access:'Доступы',payments:'Оплаты',materials:'Разборы и файлы',chat:'Чат с ботом'};
const q=s=>document.querySelector(s);
const escapeHTML = value => String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const nfmt = new Intl.NumberFormat('ru-RU');
const money = x => nfmt.format(x) + '\u00a0₽';
const total = a => a.total;
const dateFmt = new Intl.DateTimeFormat('ru-RU',{day:'numeric',month:'long',timeZone:'Europe/Moscow'});
const timeFmt = new Intl.DateTimeFormat('ru-RU',{hour:'2-digit',minute:'2-digit',timeZone:'Europe/Moscow'});
const dm = x => x ? dateFmt.format(new Date(x.length===10 ? x+'T12:00:00+03:00' : x)) : '—';
const stamp = x => x ? dm(x)+' · '+timeFmt.format(new Date(x)) : '—';
const boardParams=new URLSearchParams(location.search);
if(location.hash==='#course-access'&&/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(boardParams.get('user')||'')){
 boardParams.set('tab','access');
 history.replaceState(null,'',base+'/?'+boardParams);
}
const filters=['active','attention','archived','leads','lead-attention'];
let clients=[], details={}, today='', selected=boardParams.get('user')||'',tab=Object.hasOwn(tabs,boardParams.get('tab'))?boardParams.get('tab'):'overview';
let filter=filters.includes(boardParams.get('filter'))?boardParams.get('filter'):boardParams.get('view')==='leads'?'leads':'active';
let mode='',editId='',toastTimer,refreshing=null,paymentNotifications=[],rosterLoaded=false;
let browserErrors=[],browserErrorCount=0,browserErrorRefresh=null;
let editProfileId='', noteBefore='', dialogVersion=0;
const leadPageSize=25;
let leadRows=[],leadOffset=0,leadMore=false,leadController,leadTimer,leadState='idle';
let leadScope=['all','buyers'].includes(boardParams.get('buyer_kind'))?boardParams.get('buyer_kind'):'non_buyers';
let profileController, leadCount;
const generalProfiles = new Map();
const chatSection='<section class="card board-chat" data-board-chat aria-label="Чат с ботом"></section>';
function mountChat(pane,id){
 const host=pane.querySelector('[data-board-chat]');
 if(host)window.BoardChat?.mount(host,id);
}
q('#search').value=boardParams.get('view')==='registry'||boardParams.get('from')==='registry'?'':boardParams.get('q')||'';
const leadOptions=new URLSearchParams();
const leadOptionKeys=['product_code','tag_id','first_seen_from','first_seen_to','masterclass_access','accompaniment_status'];
for(const key of leadOptionKeys){
 if(boardParams.get(key))leadOptions.set(key,boardParams.get(key));
}
const peopleFilters=q('#board-people-filters');
const peopleForm=peopleFilters.querySelector('[data-people-form]');
const peopleStatus=peopleFilters.querySelector('[data-people-status]');
const peopleResults=peopleFilters.querySelector('[data-people-results]');
const peopleMore=peopleFilters.querySelector('[data-people-more]');
let peopleRequest, peopleQuery, peopleOffset=0, peopleRegistry=false;
let registryReturn=boardParams.get('from')==='registry'?(boardParams.get('q')||''):null;

function loadPeopleChoices(){
 if(peopleFilters.dataset.loaded)return;
 peopleFilters.dataset.loaded='1';
 const api=window.BoardReconciliation.fetchAdmin;
 Promise.all([api('/admin/api/payment-products'),api('/admin/api/tags?status=active')]).then(([products,tags])=>{
   for(const [key,items,id] of [['product_code',products,'code'],['tag_id',tags,'id']]){
     for(const row of items)peopleForm.elements[key].add(new Option(row.name,row[id]));
     peopleForm.elements[key].value=leadOptions.get(key)||'';
   }
 }).catch(error=>{
   delete peopleFilters.dataset.loaded;
   peopleStatus.textContent=error.message;
 });
}

async function searchPeople(offset=0){
 peopleRequest?.abort();
 const request=new AbortController();
 peopleRequest=request;
 peopleMore.hidden=true;
 if(!offset)peopleResults.replaceChildren();
 peopleStatus.textContent='Ищу…';
 const query=new URLSearchParams(peopleQuery);
 query.set('offset',offset);
 query.set('limit',leadPageSize+1);
 try{
   const url=peopleRegistry?'/admin/api/users':base+'/api/leads';
   if(peopleRegistry){query.set('compact','true');query.set('include_historical','true');}
   const rows=await window.BoardReconciliation.fetchAdmin(url+'?'+query,'GET',null,request.signal);
   if(request.signal.aborted)return;
   for(const person of rows.slice(0,leadPageSize)){
     const button=document.createElement('button');
     button.type='button';
     button.className='control board-people-result';
     button.textContent=person.display_name||person.email||person.telegram||'Без имени';
     if(person.email&&person.email!==button.textContent)button.textContent+=' · '+person.email;
     button.addEventListener('click',()=>{
       registryReturn=peopleRegistry?(peopleQuery.get('q')||''):null;
       peopleFilters.close();
       attempt(()=>openCard(person.id,false,peopleRegistry));
     });
     peopleResults.append(button);
   }
   peopleOffset=offset+Math.min(rows.length,leadPageSize);
   peopleMore.hidden=rows.length<=leadPageSize;
   peopleStatus.textContent=peopleOffset?'':'Люди не найдены';
 }catch(error){
   if(request.signal.aborted)return;
   peopleStatus.textContent=error.message;
   if(offset)peopleMore.hidden=false;
 }
}
q('#board-people-search').addEventListener('click',()=>{
 peopleForm.elements.q.value=q('#search').value;
 peopleFilters.showModal();
 loadPeopleChoices();
});
function submitPeopleSearch(){
 peopleQuery=new URLSearchParams(new FormData(peopleForm));
 peopleRegistry=peopleQuery.get('scope')==='registry';
 peopleQuery.delete('scope');
 for(const [key,value] of [...peopleQuery])if(!value.trim())peopleQuery.delete(key);
 attempt(searchPeople);
}
peopleForm.addEventListener('submit',event=>{
 event.preventDefault();
 submitPeopleSearch();
});
peopleMore.addEventListener('click',()=>attempt(()=>searchPeople(peopleOffset)));
peopleFilters.addEventListener('close',()=>{
 peopleRequest?.abort();
 const url=new URL(location.href);
 if(url.searchParams.get('view')==='registry'){
   url.searchParams.delete('view');url.searchParams.delete('q');
   history.replaceState(null,'',url);
 }
});

document.addEventListener('click',event=>{
 const dialog=event.target;
 if(!(dialog instanceof HTMLDialogElement)||!dialog.open||dialog.dataset.busy)return;
 const rect=dialog.getBoundingClientRect();
 if(event.clientX<rect.left||event.clientX>rect.right||event.clientY<rect.top||event.clientY>rect.bottom)dialog.close();
},true);
function profile(id){return {...clients.find(x=>x.id===id),...details[id]};}
async function request(path,body){
 const headers={'X-Client-Board-Request':'1'};
 if(body)headers['Content-Type']=body instanceof File?'application/octet-stream':'application/json';
 if(body instanceof File)headers['X-Client-Board-Filename']=encodeURIComponent(body.name);
 const response=await fetch(base+'/api'+path,body?{method:'POST',headers,body:body instanceof File?body:JSON.stringify(body)}:{cache:'no-store'});
 if(response.status===401){location.href='/admin?'+new URLSearchParams({next:base+'/'+location.search}); throw Error('Требуется вход администратора');}
 if(!response.ok){
   const data=await response.json().catch(()=>({}));
   const error=Error(typeof data.detail==='string'?data.detail:'Доска недоступна');
   error.status=response.status;
   throw error;
 }
 return response.json();
}
async function loadRoster(){
  const data=await request('');
  clients=data.clients; leadCount=data.leadCount; today=data.today;
  paymentNotifications=data.paymentNotifications||[];rosterLoaded=true;
  updateNotificationBadge();
}
function refresh(){
 if(refreshing)return refreshing;
 refreshing=(async()=>{
  await loadRoster();
  if(filter==='leads'){
    drawList();
    if(q('#detail .person-head')&&clients.some(person=>person.id===selected))await loadSelectedCard();
    return;
  }
  const requested=new URLSearchParams(location.search).get('user');
  if(!requested&&!clients.some(p=>p.id===selected&&matchesFilter(p)))selected=filter==='lead-attention'?'':clients.find(matchesFilter)?.id||'';
  drawList();
  if(selected&&requested)q('#workspace').classList.add('detail-open');
  if(selected&&(innerWidth>980||q('#workspace').classList.contains('detail-open')))await loadSelectedCard();
  else renderDetail();
 })().finally(()=>{refreshing=null;});
 return refreshing;
}
async function loadCard(id){
 const data=await request('/'+id);
 details[id]=data;
 if(selected===id){
   renderDetail();
   if(tab==='materials')await loadMaterials(id);
   if(tab==='access'||tab==='course')attempt(()=>loadAccessDraft(id,!document.body.dataset.preview));
   if((tab==='access'||tab==='overview')&&!generalProfiles.has(id))attempt(()=>loadGeneralProfile(id));
 }
}
async function loadSelectedCard(){
 const id=selected;
 profileController?.abort();
 if(!id){renderDetail();return;}
 if(clients.some(person=>person.id===id))return loadCard(id);
 renderDetail();
 await loadGeneralProfile(id);
}
async function loadGeneralProfile(id){
 profileController?.abort();
 const controller=new AbortController();
 profileController=controller;
 try{
   const user=await window.BoardReconciliation.loadPerson(id,controller.signal);
   if(controller.signal.aborted||id!==selected)return;
   generalProfiles.set(id,user);
   if(!clients.some(person=>person.id===id)){
     renderDetail();
     if(tab==='access')attempt(()=>loadAccessDraft(id));
   }else if(tab==='access'){
     const panel=q('#contacts-and-login');
     if(panel)panel.outerHTML=contactsPanel(profile(id),user);
   }else if(tab==='overview'){
     const tags=q('#board-client-tags');
     if(tags)tags.outerHTML=clientTagPanel(user);
     const fields=q('[data-additional-fields]');
     if(fields)fields.innerHTML=window.BoardReconciliation.additionalFields(user);
   }
   return user;
 }catch(error){
   if(controller.signal.aborted||id!==selected)return;
   const pane=q('#detail');
   if(clients.some(person=>person.id===id))throw error;
   pane.innerHTML='<button type="button" class="control back" data-action="back">К списку</button><p class="empty" role="alert">'+escapeHTML(error.message)+'</p><button type="button" class="control" data-open="'+escapeHTML(id)+'">Повторить</button>';
 }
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
  if(target?.url)return '<a class="messenger-icon" href="'+escapeHTML(target.url)+'" target="_blank" rel="noopener noreferrer" title="'+label+'" aria-label="'+label+'">'+image+'</a>';
  return '<button type="button" class="messenger-icon" data-chat="'+channel+'" data-id="'+escapeHTML(p.id)+'" title="'+label+'" aria-label="'+label+'" '+(target?'':'disabled')+'>'+image+'</button>';
}
function drawList(){
  const people=clients;
  const active=people.filter(p=>!p.archived);
  if(rosterLoaded){
    q('#active-count').textContent=active.length;
    q('#attention-count').textContent=active.filter(flagged).length;
    q('#archive-count').textContent=people.length-active.length;
    q('#lead-count').textContent=Number.isInteger(leadCount)?nfmt.format(leadCount):'';
  }
  document.querySelectorAll('[data-filter]').forEach(x=>x.setAttribute('aria-pressed',String(x.dataset.filter===filter)));
  if(filter==='lead-attention'){
    if(!q('#clients [data-lead-inbox]')){
      q('#clients').innerHTML=window.BoardLeadInbox.placeholder;
      window.BoardLeadInbox.mount(q('#clients'), id=>attempt(()=>openCard(id)));
      q('#clients [data-lead-inbox]').open=true;
    }
    return;
  }
  q('#search').placeholder=filter==='leads'?'Имя, почта, телефон или мессенджер':'Имя или почта';
  q('#search').setAttribute('aria-label',q('#search').placeholder);
  if(filter==='leads'){drawLeads();return;}
  const needle=q('#search').value.trim().toLowerCase();
  const shown=people.filter(p=>matchesFilter(p)&&((p.name||'')+' '+(p.email||'')).toLowerCase().includes(needle));
  q('#clients').innerHTML=shown.length?shown.map(p=>{
    const count=pending(p).length+p.signals.length+(p.milestones||[]).length;
    const day=p.coaching?'Сопровождение':p.day?'День '+p.day+'/20':p.course?'Ожидает старта':p.state;
    const badge=count?'<button type="button" class="badge" data-open="'+p.id+'" data-section="tasks" title="Открытые напоминания" aria-label="Напоминания: '+count+'">'+count+'</button>':'';
    return '<div class="client-row '+(p.id===selected?'selected':'') +' '+(p.phase||'')+'"><div class="identity"><div class="client-title"><button type="button" class="name" data-open="'+p.id+'" title="'+escapeHTML(p.name||p.email||'Без имени')+'">'+escapeHTML(p.name||p.email||'Без имени')+'</button>'+''+'</div></div><div class="row-alert">'+badge+'</div><div class="mini-chat">'+chatButton(p,'tg')+chatButton(p,'max')+'</div><div class="row-status"><span class="status '+((p.courseFinished||p.done>=20)?'done':p.tone)+'" aria-label="'+escapeHTML((p.courseFinished||p.done>=20)?'Мастер-класс завершён':day)+'">'+((p.courseFinished||p.done>=20)?icon('check'):'<span>'+escapeHTML(day)+'</span>')+'</span><div class="popover"><b>'+escapeHTML(p.state)+'</b><br>Завершено дней: '+p.done+' из 20<br>'+escapeHTML(p.signals.join(' · ') || (p.last?'Учебная активность: '+stamp(p.last):'Пока без учебных отметок'))+'</div></div><div class="row-total">'+nfmt.format(total(p))+'</div></div>';
  }).join(''):'<p class="empty">Клиенты не найдены</p>';
}
function matchesFilter(person){
 return filter==='archived'?person.archived:!person.archived&&(filter!=='attention'||flagged(person));
}
function boardUrl(includeUser=true){
 const url=new URL(location.href);
 if(['leads','registry'].includes(url.searchParams.get('view')))url.searchParams.delete('view');
 if(filter==='active')url.searchParams.delete('filter');
 else url.searchParams.set('filter',filter);
 if(filter==='leads'){
   const needle=q('#search').value.trim();
   if(needle)url.searchParams.set('q',needle);else url.searchParams.delete('q');
   if(leadScope!=='non_buyers')url.searchParams.set('buyer_kind',leadScope);else url.searchParams.delete('buyer_kind');
 }else{
   url.searchParams.delete('q');
   url.searchParams.delete('buyer_kind');
 }
 if(registryReturn!==null&&includeUser&&selected){
   url.searchParams.set('from','registry');
   if(registryReturn)url.searchParams.set('q',registryReturn);
   else url.searchParams.delete('q');
 }else if(url.searchParams.get('from')==='registry')url.searchParams.delete('from');
 for(const key of leadOptionKeys){
   if(filter==='leads'&&leadOptions.has(key))url.searchParams.set(key,leadOptions.get(key));
   else url.searchParams.delete(key);
 }
 if(includeUser&&selected)url.searchParams.set('user',selected);else url.searchParams.delete('user');
 if(tab==='overview')url.searchParams.delete('tab');else url.searchParams.set('tab',tab);
 history.replaceState(null,'',url);
}
function leadFacts(person){
 const start=person.first_bot_start;
 const days=start&&today?Math.max(0,Math.round((Date.parse(today)-Date.parse(start.slice(0,10)))/86400000)):null;
 const status={subscribed:'подписан',unsubscribed:'отписался',not_subscribed:'не подписан',unknown:'нет данных'};
 const subscriptions=Object.entries(person.subscriptions||{}).map(([platform,value])=>
   (platform==='telegram'?'Telegram':'MAX')+': '+(status[value]||value));
 return [start?'В боте с '+dm(start)+(days==null?'':' · '+days+' дн.'):'Старт в боте не зафиксирован',...subscriptions];
}
function drawLeads(){
 const list=q('#clients');
 if(leadState==='error'&&!leadRows.length){
   list.innerHTML='<p class="empty" role="alert">Список не загрузился. <button type="button" class="control" data-lead-page="0">Повторить</button></p>';
   return;
 }
 if(leadState==='loading'&&!leadRows.length){
   list.innerHTML='<p class="empty" role="status">Загружаю список…</p>';
   return;
 }
 list.innerHTML=leadRows.length?leadRows.map(person=>{
   const name=person.display_name||person.email||person.telegram||'Без имени';
   const client=clients.find(row=>row.id===person.id);
   const p={id:person.id,contacts:person.contacts||{}};
   const stage=client?(client.coaching?'Сопровождение':client.day?'День '+client.day+'/20':client.state):
     (person.buyer?(person.tariff||'Покупатель'):person.stage||'Этап не зафиксирован');
   const amount=client?total(client):person.total;
   const last=person.buyer?(amount==null?'—':nfmt.format(amount)):(person.first_source||'—');
   const title=person.buyer?stage:[stage,...leadFacts(person)].join(' · ');
   return '<div class="client-row board-lead-row'+(selected===p.id?' selected':'')+'">'+
     '<div class="identity"><div class="client-title"><button type="button" class="name" data-open="'+escapeHTML(p.id)+'" title="'+escapeHTML(name+' · '+title)+'" aria-description="'+escapeHTML(title)+'">'+escapeHTML(name)+'</button></div></div>'+
     '<div class="row-alert"></div><div class="mini-chat">'+chatButton(p,'tg')+chatButton(p,'max')+'</div>'+
     '<div class="row-status"><span class="status" title="'+escapeHTML(title)+'">'+escapeHTML(stage)+'</span></div><div class="row-total lead-source" title="'+escapeHTML(last)+'">'+escapeHTML(last)+'</div></div>';
 }).join(''):'<p class="empty">Люди не найдены</p>';
 if(leadState==='append-error'){
   list.insertAdjacentHTML('beforeend','<button type="button" class="control" data-lead-page="retry">Повторить загрузку</button>');
 }else if(leadMore&&leadState==='ready'){
   list.insertAdjacentHTML('beforeend','<div data-lead-tail aria-hidden="true"></div>');
   leadObserver.observe(list.lastElementChild);
 }
}
const leadObserver=new IntersectionObserver(entries=>{
 for(const entry of entries){
   if(!entry.isIntersecting||!entry.target.isConnected||filter!=='leads'||leadState!=='ready')continue;
   leadObserver.unobserve(entry.target);
   attempt(()=>loadLeads(leadRows.length));
 }
},{rootMargin:'0px 0px 120px'});
async function loadLeads(offset=0){
 leadObserver.disconnect();
 leadController?.abort();
 const controller=new AbortController();
 leadController=controller;
 if(!offset){leadRows=[];leadMore=false;}
 leadOffset=offset;
 leadState='loading';
 drawLeads();
 const query=new URLSearchParams(leadOptions);
 for(const [key,value] of Object.entries({buyer_kind:leadScope,
   q:q('#search').value.trim(),limit:leadPageSize+1,offset}))query.set(key,value);
 try{
   const response=await fetch(base+'/api/leads?'+query,{cache:'no-store',signal:controller.signal});
   if(response.status===401){location.href='/admin?'+new URLSearchParams({next:location.pathname+location.search});return;}
   if(!response.ok)throw Error('Список не загрузился');
   const rows=await response.json();
   if(controller.signal.aborted||filter!=='leads')return;
   leadMore=rows.length>leadPageSize;
   leadRows.push(...rows.slice(0,leadPageSize));
   leadState='ready';
   drawLeads();
 }catch(error){
   if(controller.signal.aborted||filter!=='leads')return;
   leadState=offset?'append-error':'error';
   drawLeads();
 }
}
function chooseFilter(next){
 if(next===filter)return;
 registryReturn=null;
 clearTimeout(leadTimer);leadController?.abort();
 filter=next;
 leadScope='non_buyers';
 for(const key of leadOptionKeys)leadOptions.delete(key);
 leadObserver.disconnect();
 selected=['leads','lead-attention'].includes(filter)?'':clients.find(matchesFilter)?.id||'';
 profileController?.abort();generalProfiles.clear();resetFunnelRequest();
 q('#workspace').classList.remove('detail-open');
 boardUrl(false);
 if(filter==='leads'){
   renderDetail();drawList();attempt(loadLeads);
 }else{
   renderDetail();drawList();
   if(!rosterLoaded)attempt(refresh);
   else if(selected&&innerWidth>980)attempt(loadSelectedCard);
 }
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
  return section('Разборы и файлы',list||'<p class="muted">'+(files?'В карточке пока нет файлов':'Загружаю каталог…')+'</p>');
}

const accessDrafts=new Map();
const accessRequests=new Map();
const accessLoadFailures=new Map();
const accessWrites=new Set();
const appAccessNames={dqs:'DQS',strength:'Дневник силовых тренировок',metabolism:'Авторский калькулятор метаболизма'};
const accessColumns={right:'Право',start:'Открыт для старта',all:'Все уроки открыты',open:'Приложение открыто'};

function normalizeAccess(result){
 const courses=result.courses.map(item=>({key:item.resource_code,title:item.name,rank:item.all_lessons_open?3:item.start_open?2:item.entitled?1:0,available:item.available!==false}));
 const apps=Object.entries(appAccessNames).map(([key,title])=>{
   const item=result.apps[key]||{};
   return {key,title,isApp:true,rank:item.start_open?2:item.entitled?1:0,available:true,
     fixedRight:item.can_clear_right===false,fixedStart:item.can_clear_start===false};
 });
 return {courses,apps};
}
async function loadAccessDraft(id,force=false){
 if((accessDrafts.has(id)&&!force)||accessRequests.has(id)||accessWrites.has(id))return;
 const inflight=request('/'+id+'/accesses');
 accessRequests.set(id,inflight);
 try{
   accessDrafts.set(id,normalizeAccess(await inflight));
   accessLoadFailures.delete(id);
 }catch(error){
   accessLoadFailures.set(id,error.status??null);
   if(selected===id&&tab==='access')replaceAccessPanel();
   throw error;
 }finally{accessRequests.delete(id);}
 if(selected===id&&tab==='course')renderDetail();
 if(selected===id&&tab==='access'){
   replaceAccessPanel();
   if(location.hash==='#course-access-board')q('#course-access-board')?.scrollIntoView({block:'start'});
 }
}
function accessToggle(row,field,rank){
 const on=row.rank>=rank;
 const fixed=row.isApp&&on&&(rank===1?row.fixedRight:row.fixedStart);
 const label=accessColumns[field]+' · '+row.title;
 const tip=fixed?label+' · действует по покупке или правилам программы':label;
 return '<button class="access-toggle '+field+'" type="button" aria-pressed="'+on+'" title="'+escapeHTML(tip)+'" aria-label="'+escapeHTML(tip)+'" data-access-key="'+escapeHTML(row.key)+'" data-access-rank="'+rank+'" '+(row.available&&!fixed?'':'disabled')+'>'+
   (on?icon('check'):'<span aria-hidden="true">−</span>')+'</button>';
}
function focusAccess(key,rank){
 for(const control of document.querySelectorAll('#course-access-board [data-access-key]')){
   if(control.dataset.accessKey===key&&control.dataset.accessRank===String(rank)){
     control.focus({preventScroll:true});break;
   }
 }
}
async function toggleAccess(key,level){
 const id=selected;
 const draft=accessDrafts.get(id);
 const row=[...(draft?.courses||[]),...(draft?.apps||[])].find(item=>item.key===key);
 if(!row||!row.available||accessWrites.has(id)||accessRequests.has(id))return;
 const enabled=row.rank<level;
 if(document.body.dataset.preview){
   row.rank=enabled?level:level-1;
   replaceAccessPanel();focusAccess(key,level);return;
 }
 accessWrites.add(id);
 const section=q('#course-access-board');
 section?.setAttribute('aria-busy','true');
 let updated=false;
 try{
   accessDrafts.set(id,normalizeAccess(await request('/'+id+'/accesses',{code:key,level,enabled})));
   updated=true;
   if(selected===id&&tab==='access'){replaceAccessPanel();focusAccess(key,level);}
   if(selected===id)say('Доступ обновлён');
   if(clients.some(person=>person.id===id)){
     details[id]=await request('/'+id);
     if(selected===id&&tab==='course')renderDetail();
   }
 }finally{
   accessWrites.delete(id);section?.removeAttribute('aria-busy');
   if(updated&&selected===id&&tab==='access')mountManualApplications(q('#detail'),id);
 }
}
function accessPanel(p){
  const draft=accessDrafts.get(p.id);
  if(!draft){
    const status=accessLoadFailures.has(p.id)?'Матрица доступов Доски недоступна для этой карточки.':'Загружаю права…';
    let action='';
    if(accessLoadFailures.get(p.id)===404&&generalProfiles.has(p.id)){
      const back=new URLSearchParams(location.search);
      back.delete('view');back.set('filter',filter);back.set('user',p.id);back.set('tab','access');
      const target=base+'/?'+new URLSearchParams({view:'history',user:p.id,tab:'access',from:'card',back:back.toString()});
      action='<a class="control" href="'+escapeHTML(target)+'">Настроить курсы</a>';
    }
    return section('Курсы и доступы','<p class="muted" role="status">'+status+'</p>',action,'course-access-board');
  }
  const aliases={'рецепты':'система рецептов','курс о калориях':'калорийный курс'};
  const accessName=title=>aliases[title.toLowerCase()]||title.toLowerCase();
  const bought=p.bought||[];
  const related=title=>bought.find(record=>accessName(record.title)===accessName(title));
  const expiry=title=>related(title)?.expires?'<small>До '+dm(related(title).expires)+'</small>':'';
  const courses=draft.courses.map(row=>'<tr><th scope="row">'+escapeHTML(row.title)+expiry(row.title)+'</th>'+
    '<td>'+accessToggle(row,'right',1)+'</td><td>'+accessToggle(row,'start',2)+'</td><td>'+accessToggle(row,'all',3)+'</td></tr>').join('');
  const apps=draft.apps.map(row=>'<tr class="access-app"><th scope="row">'+escapeHTML(row.title)+
    expiry(row.title)+'</th><td>'+accessToggle(row,'right',1)+'</td><td></td><td>'+accessToggle(row,'open',2)+'</td></tr>').join('');
  const represented=new Set([...draft.courses,...draft.apps].map(row=>accessName(row.title)));
  const other=bought.filter(row=>!represented.has(accessName(row.title)));
  const previous=other.map(row=>'<tr><th scope="row">'+escapeHTML(row.title)+(row.expires?'<small>До '+dm(row.expires)+'</small>':'')+'</th><td><span class="access-toggle access-recorded" role="img" aria-label="Доступ зафиксирован">'+icon('check')+'</span></td><td>—</td><td>—</td></tr>').join('');
  return '<section class="card access-card" id="course-access-board">'+
    '<table class="client-access-grid"><colgroup><col><col><col><col></colgroup>'+
    '<thead><tr><th scope="col"><h3>Курсы и доступы</h3></th><th scope="col">Право</th><th scope="col">Старт</th><th scope="col" title="Все уроки курса или вход в приложение">Открыто</th></tr></thead>'+
    '<tbody>'+courses+'</tbody><tbody class="access-apps">'+apps+'</tbody></table>'+
    previous+'</section>';
}
function replaceAccessPanel(){
  const target=q('#course-access-board');
  if(target&&selected)target.outerHTML=accessPanel({...profile(selected),id:selected});
}
function manualApplicationPanel(p){
  if(document.body.dataset.preview)return '';
  return section('Ручное открытие приложений','<div data-manual-applications><p class="muted" role="status">Загружаю настройки…</p></div>','','manual-application-access');
}
const manualApplicationRequests=new WeakMap();
async function mountManualApplications(pane,id){
  const host=pane.querySelector('[data-manual-applications]');
  if(!host)return;
  manualApplicationRequests.get(host)?.abort();
  const controller=new AbortController();
  manualApplicationRequests.set(host,controller);
  host.innerHTML='<p class="muted" role="status">Загружаю настройки…</p>';
  const userPath='/admin/api/users/'+encodeURIComponent(id);
  try{
    const result=await window.BoardReconciliation.fetchAdmin(userPath+'/modules','GET',null,controller.signal);
    if(controller.signal.aborted||!host.isConnected||selected!==id)return;
    host.innerHTML=Object.entries(appAccessNames).map(([code,title])=>{
      const state=result.modules?.[code];
      if(!state)return item(title,'Настройка недоступна');
      const effective=state.start_open?'Доступно':'Закрыто';
      const origin=state.manual_start_open?'Вручную':state.start_open?'По правилу':'По программе';
      const label='<label class="control"><input type="checkbox" data-manual-app="'+code+'" aria-label="Открыть сейчас: '+escapeHTML(title)+'" '+(state.manual_start_open?'checked':'')+'> Открыть сейчас</label>';
      return item(title,effective+' · '+origin,label);
    }).join('')+'<p class="muted" data-manual-status role="status"></p>';
  }catch(error){
    if(controller.signal.aborted||!host.isConnected||selected!==id)return;
    host.innerHTML='<p role="alert">'+escapeHTML(error.message)+'</p><button class="control" type="button" data-manual-retry>Повторить</button>';
    host.querySelector('[data-manual-retry]').addEventListener('click',()=>mountManualApplications(pane,id),{once:true});
    return;
  }
  host.querySelectorAll('[data-manual-app]').forEach(input=>input.addEventListener('change',async()=>{
    const checked=input.checked;
    const status=host.querySelector('[data-manual-status]');
    if(!host.isConnected||selected!==id||accessWrites.has(id)||accessRequests.has(id)){
      input.checked=!checked;
      status.textContent='Дождитесь сохранения или загрузки доступов.';
      return;
    }
    const controls=[...host.querySelectorAll('[data-manual-app]')];
    controls.forEach(control=>{control.disabled=true;});
    accessWrites.add(id);
    let saved=false;
    try{
      await window.BoardReconciliation.fetchAdmin(userPath+'/app-accesses/'+input.dataset.manualApp,'PUT',{start_open:checked});
      saved=true;
    }catch(error){
      input.checked=!checked;
      status.textContent=error.message;
    }finally{
      accessWrites.delete(id);
      controls.forEach(control=>{control.disabled=false;});
    }
    if(!saved)return;
    const refreshMatrix=accessDrafts.has(id)||!accessLoadFailures.has(id);
    accessDrafts.delete(id);
    if(selected===id&&tab==='access'){
      renderDetail();
      if(refreshMatrix)attempt(()=>loadAccessDraft(id,true));
      if(clients.some(person=>person.id===id))attempt(async()=>{details[id]=await request('/'+id);});
    }
  }));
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
    for(const m of p.milestones||[])due.push({user:p.id,title:m.title,detail:m.reason+(m.question?'\n'+m.question:''),type:m.kind==='payment'?'Оплата':'Курс', key:m.id});
    for(const task of pending(p).filter(x=>x.date<=today))due.push({user:p.id,title:task.label,detail:dueText(task.date),type:'Напоминание', task:task.id});
    for(const x of (p.consultations||[]).filter(x=>!x.done&&x.date<=today))due.push({user:p.id,title:x.title,detail:dm(x.date)+(x.time?' · '+x.time:''),type:'Консультация'});
  }
  return due;
}
function updateNotificationBadge(){
  const count=dueNotifications().length+browserErrorCount;
  q('#notification-count').hidden=!count;
  q('#notification-count').textContent=count;
  q('.notification-trigger').setAttribute('aria-label',count?'Уведомления: '+count:'Уведомления');
}
function browserErrorsBody(){
  const rows=browserErrors.map(report=>{
    const title=[report.surface,report.day?'День '+report.day:'',report.action].filter(Boolean).join(' · ');
    const source=[report.source,report.line?'строка '+report.line:''].filter(Boolean).join(' · ');
    const detail=[report.error,source,stamp(report.lastSeen),'Срабатываний: '+report.occurrences].filter(Boolean).join('\n');
    const client=report.userId?'<button type="button" class="control" data-notification-client="'+escapeHTML(report.userId)+'">Карточка</button>':'';
    const read='<button type="button" class="icon-btn" data-browser-error-read="'+escapeHTML(report.id)+'" aria-label="Отметить просмотренным" title="Отметить просмотренным">'+icon('check')+'</button>';
    return item(title,detail,'<div class="task-actions">'+read+client+'</div>');
  }).join('');
  return '<section data-browser-errors><h3>Сбои на сайте</h3>'+(rows||'<p class="muted">Новых сбоев нет</p>')+'</section>';
}
function refreshBrowserErrors(){
  if(browserErrorRefresh)return browserErrorRefresh;
  browserErrorRefresh=request('/browser-errors').then(data=>{
    const reports=data.reports||[];
    const changed=JSON.stringify(browserErrors)!==JSON.stringify(reports);
    browserErrors=reports;
    browserErrorCount=data.count||0;
    updateNotificationBadge();
    const panel=q('#dialog-body [data-browser-errors]');
    if(changed&&panel&&q('#dialog').open&&mode==='notifications'){
      const focused=document.activeElement?.dataset.browserErrorRead;
      panel.outerHTML=browserErrorsBody();
      if(focused)q('#dialog-body [data-browser-error-read="'+CSS.escape(focused)+'"]')?.focus({preventScroll:true});
    }
  }).finally(()=>{browserErrorRefresh=null;});
  return browserErrorRefresh;
}
function notificationsBody(){
  const list=dueNotifications().map(x=>item(x.title,profile(x.user).name+' · '+x.type+'\n'+x.detail,
    '<div class="task-actions">'+(x.key||x.task?'<button type="button" class="icon-btn" data-handle-user="'+x.user+'" data-handle-key="'+escapeHTML(x.key||'')+'" data-handle-task="'+escapeHTML(x.task||'')+'" data-handle-title="'+escapeHTML(x.title)+'" aria-label="Отметить выполненным" title="Отметить выполненным">'+icon('check')+'</button>':'')+'<button type="button" class="control" data-notification-client="'+x.user+'">Карточка</button></div>')).join('');
  const payments=paymentNotifications.map(x=>item(x.title,profile(x.user).name+' · '+stamp(x.at)+(x.product?'\n'+x.product:'')+(x.amount==null?'':' · '+nfmt.format(x.amount)+' '+(x.currency==='RUB'?'₽':x.currency)),
    '<button type="button" class="control" data-notification-client="'+x.user+'">Карточка</button>')).join('');
  return '<div class="notification-block">'+browserErrorsBody()+'<h3>Кому написать</h3>'+(list||'<p class="muted">На сегодня уведомлений нет</p>')+
    '<h3>Оплаты</h3>'+(payments||'<p class="muted">Уведомлений об оплатах пока нет</p>')+'</div>';
}

function tasksPanel(p){
  const rows=pending(p);
  const signals=(p.milestones||[]).map(x=>item(x.title,x.reason+(x.question?'\n'+x.question:''),
    '<button type="button" class="icon-btn" data-action="ack" data-key="'+escapeHTML(x.id)+'" data-label="'+escapeHTML(x.title)+'" aria-label="Отметить подсказку выполненной" title="Отметить выполненным">'+icon('check')+'</button>')).join('')
    +p.signals.map(s=>item(s,'Требует внимания',chip('Проверить','red'))).join('');
  const processed=[...p.tasks.filter(t=>t.done).map(t=>({title:t.label,date:t.date})),...(p.handledMilestones||[])];
  const history=processed.length?'<details class="collapsible"><summary>Обработанные · '+processed.length+'</summary>'+processed.map(t=>item(t.title,t.date?dm(t.date):'')).join('')+'</details>':'';
  return section('Уведомления',signals+(rows.length?rows.map(t=>{
    const status=t.date<today?'Просрочено':dueText(t.date);
    const actions='<div class="task-actions"><button type="button" class="icon-btn" data-action="reschedule" data-task="'+t.id+'" aria-label="Перенести напоминание" title="Перенести">'+icon('calendar')+'</button><button type="button" class="icon-btn" data-action="done" data-task="'+t.id+'" aria-label="Выполнено" title="Выполнено">'+icon('check')+'</button></div>';
    return '<div class="item"><div class="task-start"><span class="dot"></span><div><b>'+escapeHTML(t.label)+'</b><p class="muted">'+status+(t.date<today?' · '+dueText(t.date):'')+'</p></div></div>'+actions+'</div>';
  }).join(''):(signals?'':'<p class="muted">Открытых уведомлений нет</p>'))+history,'<button type="button" class="control" data-action="remind">'+icon('plus')+'Добавить</button>','tasks');
}

const progressStates={error:'Ошибка доставки',complete:'Завершён',started:'В работе',late:'В работе больше 48 часов',
 open:'Доступен к открытию',locked:'Закрыт',unknown:'Статус не зафиксирован'};
const progressDate=new Intl.DateTimeFormat('ru-RU',{dateStyle:'medium',timeStyle:'short',timeZone:'Europe/Moscow'});
function progressStrip(id,label,steps){
 if(!steps.length)return '';
 const buttons=steps.map(step=>{
   const state=Object.hasOwn(progressStates,step.state)?step.state:'unknown';
   const description=id+'-step-'+step.number;
   return '<button type="button" class="progress-step progress-'+state+'" data-progress-step="'+escapeHTML(step.number)+
     '" aria-label="'+escapeHTML(step.title)+'" aria-describedby="'+escapeHTML(description)+'" aria-expanded="false">'+
     '<span class="progress-number" aria-hidden="true">'+escapeHTML(step.number)+'</span></button><span class="progress-description" id="'+escapeHTML(description)+'">'+
     escapeHTML([step.title,step.status||progressStates[state],...step.facts].join(' · '))+'</span>'+
     (step.materials?'<template>'+step.materials+'</template>':'');
 }).join('');
 return '<div class="progress-strip"><div class="progress-scroll" role="group" aria-label="'+escapeHTML(label)+'">'+
   '<div class="progress-track" style="--step-count:'+steps.length+'">'+buttons+'</div></div>'+
   '<div class="progress-tip" role="region" aria-label="Подробности шага" hidden></div></div>';
}
function courseStep(day){
 const available=day.unlocked??day.opened;
 const state=day.stage||(day.done?'complete':day.opened?'started':available?'open':'locked');
 const facts=[];
 if(day.opened_at)facts.push('Открыт '+progressDate.format(new Date(day.opened_at)));
 else if(day.opened||day.done)facts.push('Дата открытия не зафиксирована');
 if(day.completed_at)facts.push('Завершён '+progressDate.format(new Date(day.completed_at)));
 else if(day.done)facts.push('Дата завершения не зафиксирована');
 const materials=available?day.items.map(material=>item(material.title,'',
   chip(material.done?'Пройден':'Без отметки',material.done?'green':state==='late'?'gold':state==='started'?'pending':'neutral'))).join('')||
   '<p class="muted">Материалы не найдены</p>':'<p class="muted">День пока закрыт</p>';
 return {number:day.number,title:'День '+day.number+' · '+day.title,state,facts,materials};
}
function showProgressStep(step){
 const strip=step.closest('.progress-scroll');
 const tip=strip.nextElementSibling;
 const bounds=strip.getBoundingClientRect();
 const cell=step.getBoundingClientRect();
 const center=cell.left+cell.width/2;
 if(center<bounds.left||center>bounds.right){tip.hidden=true;return;}
 const description=step.nextElementSibling;
 const pinned=step.getAttribute('aria-expanded')==='true';
 const template=description.nextElementSibling;
 tip.textContent=description.textContent;
 tip.classList.toggle('has-materials',pinned&&template?.tagName==='TEMPLATE');
 if(pinned&&template?.tagName==='TEMPLATE')tip.append(template.content.cloneNode(true));
 tip.hidden=false;
 const offset=center-strip.parentElement.getBoundingClientRect().left-tip.offsetWidth/2;
 tip.style.left=Math.max(0,Math.min(offset,strip.clientWidth-tip.offsetWidth))+'px';
}
function closeProgressStrip(strip){
 strip.querySelector('[aria-expanded=true]')?.setAttribute('aria-expanded','false');
 strip.nextElementSibling.hidden=true;
}
function bindProgressStrips(pane, previous){
 for(const strip of pane.querySelectorAll('.progress-scroll')){
   const pinned=()=>strip.querySelector('[aria-expanded=true]');
   for(const step of strip.querySelectorAll('[data-progress-step]')){
     const preview=()=>showProgressStep(pinned()||step);
     const restore=()=>{
       if(pinned())showProgressStep(pinned());
       else strip.nextElementSibling.hidden=true;
     };
     step.addEventListener('pointerenter',event=>{if(event.pointerType!=='touch')preview();});
     step.addEventListener('pointerleave',restore);
     step.addEventListener('focus',preview);
     step.addEventListener('blur',restore);
     step.addEventListener('click',()=>{
       const wasPinned=pinned()===step;
       closeProgressStrip(strip);
       if(wasPinned)return;
       step.setAttribute('aria-expanded','true');
       showProgressStep(step);
     });
   }
   if(previous?.label!==strip.getAttribute('aria-label'))continue;
   const step=strip.querySelector('[data-progress-step="'+previous.number+'"]');
   if(!step)continue;
   if(previous.focused)step.focus({preventScroll:true});
   step.setAttribute('aria-expanded','true');
   showProgressStep(step);
 }
}
const deliveryStates={
 sent:['complete','Отправлено ботом'],failed:['late','Ошибка отправки'],retrying:['started','Повторяется отправка'],
 undeliverable:['late','Доставка недоступна'],pending:['open','Ожидает отправки'],
 skipped:['unknown','В квитанции отмечен пропуск'],
};
const runStates={
 active:'Активен',waiting:'Ожидает',paused:'На паузе',completed:'Завершён',stopped:'Остановлен',
 error:'Ошибка',branch_pending:'Ожидает перехода в другую цепочку',
};
const liveRunStates=new Set(['active','waiting','paused','branch_pending']);
const botPlatforms={telegram:'Telegram',tg:'Telegram',max:'MAX'};
let funnelRequest;
function resetFunnelRequest(){
 funnelRequest?.controller.abort();
 funnelRequest=null;
}
function funnelStep(step,run,index){
 const recordedStep=run.current_step_key===step.step_key;
 const current=recordedStep&&liveRunStates.has(run.status);
 const delivery=step.deliveries.at(-1);
 let state='unknown';
 let status=step.enabled?'Квитанции нет':'Отключён в версии';
 if(delivery){
   [state,status]=Object.hasOwn(deliveryStates,delivery.status)
     ? deliveryStates[delivery.status] : ['unknown','Есть квитанция'];
 }else if(current&&step.enabled){
   state='open';
   status='Текущий шаг';
 }
 const facts=[];
 if(current&&status!=='Текущий шаг')facts.push('Текущий шаг');
 if(recordedStep&&!current)facts.push('Последний указанный шаг запуска');
 if(!delivery&&status!=='Квитанции нет')facts.push('Квитанции нет');
 for(const receipt of step.deliveries){
   const platform=Object.hasOwn(botPlatforms,receipt.target_platform)?botPlatforms[receipt.target_platform]:'';
   if(receipt.sent_at)facts.push('Отправка '+progressDate.format(new Date(receipt.sent_at))+(platform?' · '+platform:''));
   if(receipt.status!=='sent'&&receipt.error_code)facts.push('Код ошибки '+receipt.error_code);
 }
 if(step.observed_clicks===null)facts.push('Точной привязки переходов нет');
 return {number:index+1,title:step.label||step.step_key,state,status,facts};
}
function funnelPanel(pane,id,openByDefault){
 const last=pane.querySelector('[data-funnels]');
 const open=last?.dataset.person===id?last.open:openByDefault;
 return '<details class="card section-card board-funnels" data-funnels data-person="'+escapeHTML(id)+'"'+(open?' open':'')+
   '><summary>Воронки</summary><div data-funnel-content aria-live="polite"></div></details>';
}
async function requestFunnelRuns(id,signal){
 const response=await fetch('/bot-api/users/'+encodeURIComponent(id)+'/runs',{cache:'no-store',signal});
 if(response.status===401){
   location.assign('/admin?'+new URLSearchParams({next:location.pathname+location.search}));
   throw Error('Требуется вход администратора');
 }
 if(!response.ok)throw Error('Не удалось загрузить воронки');
 const data=await response.json();
 if(data.user_id!==id||!Array.isArray(data.runs))throw Error('Не удалось загрузить воронки');
 return data.runs;
}
function bindFunnelPanel(pane,id){
 const panel=pane.querySelector('[data-funnels]');
 if(!panel)return;
 const content=panel.querySelector('[data-funnel-content]');
 let loaded=false;
 async function load(){
   if(!panel.open||!panel.isConnected||loaded)return;
   loaded=true;
   content.innerHTML='<p class="muted" role="status">Загружаю воронки…</p>';
   if(funnelRequest?.id!==id){
     resetFunnelRequest();
     const controller=new AbortController();
     funnelRequest={id,controller,promise:requestFunnelRuns(id,controller.signal)};
   }
   const request=funnelRequest;
   try{
     const runs=await request.promise;
     if(!panel.isConnected||request.controller.signal.aborted)return;
     content.innerHTML=runs.length?runs.map((run,index)=>{
       const title=run.sequence_name||run.sequence_code||'Цепочка';
       const status=Object.hasOwn(runStates,run.status)?runStates[run.status]:run.status;
       const platform=Object.hasOwn(botPlatforms,run.platform)?botPlatforms[run.platform]:'';
       const info=[platform,run.sequence_version!=null?'Версия '+run.sequence_version:'',status,
         run.started_at?'Старт '+progressDate.format(new Date(run.started_at)):'',run.finished_at?'Окончание '+progressDate.format(new Date(run.finished_at)):''].filter(Boolean).join(' · ');
       const steps=run.steps.map((step,i)=>funnelStep(step,run,i));
       return '<section class="board-funnel-run"><h4>'+escapeHTML(title)+'</h4><p class="muted">'+escapeHTML(info)+'</p>'+
         (progressStrip('bot-run-'+index,title,steps)||'<p class="muted">Шаги этой версии не найдены</p>')+'</section>';
     }).join(''):'<p class="muted">Запусков воронок пока нет</p>';
     bindProgressStrips(content);
   }catch(error){
     if(request.controller.signal.aborted||!panel.isConnected)return;
     if(funnelRequest===request)funnelRequest=null;
     loaded=false;
     content.innerHTML='<p class="muted" role="alert">'+escapeHTML(error.message)+'</p><button class="control" type="button">Повторить</button>';
     content.querySelector('button').addEventListener('click',load);
   }
 }
 panel.addEventListener('toggle',load);
 if(panel.open)load();
}
function coursesPanel(p){
 const draft=accessDrafts.get(p.id);
 if(!draft)return section('Открытые курсы','<p class="muted">Загружаю список курсов…</p>');
 const allowed=draft.courses.filter(x=>p.openCourseCodes?p.openCourseCodes.includes(x.key):x.rank>=2);
 if(!allowed.length)return section('Открытые курсы','<p class="muted">Открытых курсов пока нет</p>');
 const master=allowed.find(row=>row.key==='ACCESS_MASTERCLASS');
 const current=p.days.find(x=>x.number===p.day);
 let program='';
 if(master){
  const caption=current?'День '+current.number+' из '+p.days.length+' · '+current.title:'Первый день пока не открыт';
  const count=p.done?'Пройдено '+p.done+' из '+p.days.length+' дней':'';
  program=section(escapeHTML(master.title),'<div class="course-meta"><b>'+escapeHTML(caption)+'</b><small>'+escapeHTML(count)+'</small></div>'+
    progressStrip('master-class','Дни Мастер-класса',p.days.map(courseStep)));
 }
 const others=allowed.filter(row=>row!==master&&!window.BoardCourseProgress?.handles(row.key)).map(row=>{
   const progress=p.courseProgress?.[row.key];
   return section(escapeHTML(row.title),progress
     ?item(progress.label,progress.detail||'',chip('Открыт'))
     :item('Доступ открыт','Нет данных о прохождении'));
 }).join('');
 return program+others;
}
function profileContacts(user,platform){
 return (user?.messengers||[]).filter(row=>row.platform===platform)
   .map(row=>[row.username,row.platform_user_id].filter(Boolean).join(' · ')).filter(Boolean);
}
function contactsPanel(p,user){
 const line=(name,value,action='')=>'<div class="contact-line"><b>'+name+'</b><span title="'+escapeHTML(value)+'">'+escapeHTML(value)+'</span>'+(action?'<div class="contact-actions">'+action+'</div>':'')+'</div>';
 const action=(key,label)=>'<button class="control" type="button" data-action="'+key+'">'+label+'</button>';
 const tg=p.contacts.tg, max=p.contacts.max;
 const emails=(user?.emails||[]).map(row=>row.email).filter(Boolean);
 const telegram=profileContacts(user,'telegram');
 const maxAccounts=profileContacts(user,'max');
 const phones=(user?.phones||[]).map(row=>row.phone).filter(Boolean);
 return section('Контакты и вход','<div class="contact-grid">'+
   line('Почта',emails.join(', ')||p.email||'—',p.email?action('copy-email','Копировать')+action('client-email','Написать'):'')+
   line('Telegram',telegram.join(', ')||tg?.url?.replace(/^https:\/\/t.me\//,'@')||tg?.id||'—')+
   line('MAX',maxAccounts.join(', ')||max?.id||'—')+
   (phones.length?line('Телефон',phones.join(', ')):'')+
   line('Пароль','',p.email?action('credential-copy','Копировать')+action('credential-set','Задать новый'):'')+'</div>','','contacts-and-login');
}
function clientTagPanel(user){
 const tags=(user?.tags||[]).map(tag=>item(tag.name,tag.category)).join('');
 return section('Теги',tags||'<p class="muted">Тегов пока нет</p>',
  '<button class="control" type="button" data-action="client-tag">Добавить тег</button>','board-client-tags');
}
function offerPanel(p){
 const history='<a class="control" href="/admin/client-board/?view=offers&amp;user='+encodeURIComponent(p.id)+'">История предложений</a>';
 return section('Текущие предложения','<div data-current-offers aria-live="polite">Загружаю предложения…</div>',
   '<div class="board-offer-heading-actions">'+history+'<button type="button" class="control" data-action="offer-client" '+(p.email?'':'disabled')+'>Персональное предложение</button></div>');
}
async function mountCurrentOffers(pane,id){
 const panel=pane.querySelector('[data-current-offers]');
 if(!panel)return;
 try{
   const data=await window.BoardReconciliation.fetchAdmin(base+'/api/'+encodeURIComponent(id)+'/current-offers');
   if(!panel.isConnected)return;
   const cards=data.offers.map(offer=>{
     const composition=[offer.package?'Пакет':'Отдельно',...offer.items].join(' · ');
     const minutes = Math.ceil((Date.parse(offer.expires) - Date.now()) / 60000);
     const duration = minutes >= 1440 ? Math.floor(minutes / 1440)+' д. '+Math.floor(minutes % 1440 / 60)+' ч.'
       : minutes >= 60 ? Math.floor(minutes / 60)+' ч. '+minutes % 60+' мин.' : minutes+' мин.';
     const term = offer.expires ? (minutes > 0 ? 'Осталось '+duration+' · до '+stamp(offer.expires) : 'Срок истёк')
       : (offer.final || data.final) ? 'Финальная цена' : data.confirmed ? 'Без срока окончания' : 'Срок пока не задан';
     return item(offer.title,composition+' · '+term,'<strong class="row-total">'+money(offer.amount)+'</strong>');
   }).join('');
   const loyalty=data.personal_loyalty;
   const status=loyalty?.status==='pending'?'Акция назначена · ожидает первого входа':loyalty?.status==='active'?'Персональная акция до '+stamp(loyalty.expires_at):loyalty?'Персональная акция завершена':'';
   panel.innerHTML=[data.stage,data.reason,status,loyalty?.discussion_lifetime&&loyalty.status!=='expired'?'Обсуждения при покупке — бессрочно':''].filter(Boolean).map(text=>'<p class="muted">'+escapeHTML(text)+'</p>').join('')+cards+(data.can_assign_loyalty?'<div class="board-offer-heading-actions board-loyalty-actions"><button type="button" class="control" data-assign-loyalty>Акция для прежнего покупателя · 72 часа</button><label><input type="checkbox" data-loyalty-discussion-lifetime> Бессрочные Обсуждения при покупке</label></div>':'');
   const assign=panel.querySelector('[data-assign-loyalty]');
   if(assign)assign.onclick=async()=>{
     const discussionLifetime=panel.querySelector('[data-loyalty-discussion-lifetime]').checked;
     if(!window.confirm('Назначить персональные цены на 72 часа с первого входа клиента в ЛК?'+(discussionLifetime?' Обсуждения при покупке будут бессрочными.':'')))return;
     assign.disabled=true;
     try{await window.BoardReconciliation.fetchAdmin(base+'/api/'+encodeURIComponent(id)+'/personal-loyalty','POST',{discussion_lifetime:discussionLifetime});await mountCurrentOffers(pane,id)}
     catch(error){assign.disabled=false;window.alert(error.message)}
   };
 }catch{
   panel.textContent='Не удалось загрузить предложения. Обновите карточку.';
 }
}
function notesFor(id){
 if(clients.some(person=>person.id===id))return profile(id).notes||[];
 return generalProfiles.get(id)?.notes||[];
}
function notesPanel(id){
 const notes=notesFor(id);
 const row=o=>item(dm(o.date||o.created_at),o.body,o.editable&&o.id
   ?'<button type="button" class="control" data-action="note-edit" data-note="'+escapeHTML(o.id)+'">Изменить</button>':'');
 const more=notes.length>1?'<details><summary>Все заметки ('+notes.length+')</summary>'+notes.slice(1).map(row).join('')+'</details>':'';
 return section('Заметки',(notes.length?row(notes[0])+more:'<p class="muted">Заметок пока нет</p>'),
   '<button type="button" class="control" data-action="note">'+icon('plus')+'Добавить</button>');
}
function personHeader(p, showProgramApps=true){
 const userQuery=encodeURIComponent(p.id);
 const dashboardLink=document.body.dataset.preview?'dashboard-existing.html':'/admin/client-diary?view=apps&amp;user='+userQuery+(showProgramApps?'':'&amp;from=leads');
 const apps='<nav class="app-links person-apps" aria-label="Приложения клиента"><a class="control" href="'+dashboardLink+'" target="_blank" rel="noopener" aria-label="Дашборд" title="Дашборд">📈<span class="app-link-label"> Дашборд</span></a>'+
   (showProgramApps?'<a class="control" href="/admin/dqs?user='+userQuery+'" target="_blank" rel="noopener" aria-label="DQS" title="DQS">🥑<span class="app-link-label"> DQS</span></a>'+
   '<a class="control" href="/training?app_user='+userQuery+'" target="_blank" rel="noopener" aria-label="Силовые" title="Силовые">💪<span class="app-link-label"> Силовые</span></a>'+
   '<a class="control" href="/metabolism?app_user='+userQuery+'" target="_blank" rel="noopener" aria-label="Метаболизм" title="Метаболизм">🔥<span class="app-link-label"> Метаболизм</span></a>':'')+'</nav>';
 return '<button type="button" class="control back'+(registryReturn!==null?' registry-back':'')+'" data-action="back">'+icon('back')+'К списку</button><div class="card person-head"><div class="person-row">'+
   '<div class="person-title"><h2 title="'+escapeHTML(p.name||p.email||'Без имени')+'">'+escapeHTML(p.name||p.email||'Без имени')+'</h2>'+
   '<button type="button" class="icon-btn person-edit" data-action="profile-edit" aria-label="Редактировать карточку">'+icon('pencil')+'</button></div>'+
   apps+'<div class="person-actions">'+chatButton(p,'tg')+chatButton(p,'max')+
   '<button type="button" class="icon-btn copy-link" data-action="copy-link" aria-label="Скопировать ссылку на карточку" title="Скопировать ссылку на карточку">'+icon('link')+'</button>'+
   '</div></div><nav class="tabs person-tabs" aria-label="Разделы карточки">'+Object.entries(tabs).map(([k,v])=>'<button type="button" data-tab="'+k+'" aria-pressed="'+(k===tab)+'">'+v+'</button>').join('')+'</nav></div>';
}
function generalPerson(user){
 const contact=(platform)=>{
   const account=user.messengers?.find(item=>item.platform===platform);
   if(!account)return null;
   const id=account.platform_user_id;
   const handle=String(account.username||'').replace(/^@/,'');
   const url=platform==='telegram'&&/^[a-zA-Z0-9_]{5,32}$/.test(handle)?'https://t.me/'+handle:'';
   return {id,url};
 };
 return {id:user.id,name:user.display_name,email:user.emails?.find(x=>x.primary)?.email||user.emails?.[0]?.email,
   contacts:{tg:contact('telegram'),max:contact('max')}};
}
function supplementaryPanel(user, used=[]){
 const values=user?window.BoardReconciliation.additionalFields(user,used):'<p class="muted" role="status">Загружаю сведения…</p>';
 return '<details class="card section-card board-additional" data-additional><summary>Дополнительно</summary><div data-additional-fields>'+values+'</div></details>';
}
function renderGeneralDetail(pane,user,previous){
 const profileUI=window.BoardReconciliation;
 const p=generalPerson(user);
 const sections=profileUI.profileSections({
   ...user,product_progress:user.product_progress?.filter(row=>!window.BoardCourseProgress?.handles(row.code)),
 });
 const row=leadRows.find(person=>person.id===user.id);
 const buyer=row?.buyer||user.purchase_count>0||user.historical_purchase===true;
 const messengers=user.messengers||[];
 const recordedStart=messengers.map(account=>account.main_scenario_seen_at).filter(Boolean).sort()[0];
 const facts={
   first_bot_start:row?.first_bot_start||recordedStart,
   subscriptions:row?.subscriptions||Object.fromEntries(messengers
     .filter(account=>account.platform==='telegram'||account.platform==='max')
     .map(account=>[account.platform,account.subscription_status])),
 };
 const leadInfo=section('В боте',leadFacts(facts).map(fact=>item(fact)).join(''),
   '<a class="control" href="/admin/marketing?user='+encodeURIComponent(user.id)+'">Путь в маркетинге</a>');
 const used=['first_seen_at','product_progress'];
 const groups={
   overview:(buyer?sections.source+leadInfo+funnelPanel(pane,p.id,false):
     funnelPanel(pane,p.id,true)+leadInfo+sections.source)+clientTagPanel(user)+notesPanel(p.id)+supplementaryPanel(user,used),
   journeys:'<section data-journeys></section>',
   course:sections.courses,
   access:accessPanel(p)+manualApplicationPanel(p)+offerPanel(p)+contactsPanel(p,user),
   payments:sections.payments,
   materials:section('Разборы и файлы','<p class="muted">Материалы в этой карточке пока не доступны.</p>'),
   chat:chatSection,
 };
 pane.innerHTML=personHeader(p,false)+groups[tab];
 if(tab==='course')window.BoardCourseProgress?.mount(pane,p.id,previous);
 mountChat(pane,p.id);
 mountManualApplications(pane,p.id);
 mountCurrentOffers(pane,p.id);
 bindFunnelPanel(pane,p.id);
 if(tab==='journeys')window.BoardJourneys.mount(pane.querySelector('[data-journeys]'),p.id);
}
function renderDetail(){
 const pane=q('#detail');
 if(tab!=='course'||pane.dataset.progressPerson!==selected)window.BoardCourseProgress?.reset();
 const chat=pane.querySelector('[data-board-chat]');
 if(tab==='chat'&&pane.dataset.progressPerson===selected&&window.BoardChat?.isMounted(chat))return;
 window.BoardChat?.close();
 const previousStep=tab==='course'&&pane.dataset.progressPerson===selected
   ?pane.querySelector('[data-progress-step][aria-expanded=true]'):null;
 const previous=previousStep?{
   number:previousStep.dataset.progressStep,
   label:previousStep.closest('.progress-scroll').getAttribute('aria-label'),
   focused:previousStep===document.activeElement,
 }:null;
 pane.dataset.progressPerson=selected;
 if(!selected){pane.innerHTML='<p class="card empty">'+(['leads','lead-attention'].includes(filter)?'Выберите человека слева':'Пока нет клиентов')+'</p>';return;}
 const rosterPerson=clients.some(person=>person.id===selected);
 const user=generalProfiles.get(selected);
 if(!rosterPerson&&user){renderGeneralDetail(pane,user,previous);return;}
 if(!details[selected]){pane.innerHTML='<p class="card empty" role="status">Загружаю карточку…</p>';return;}
 const p=profile(selected);
 const head=personHeader(p);
 const finance='<div class="stats">'+stat('Оплачено',money(total(p)))+stat('Ближайшая оплата',p.next?dm(p.next)+' · '+money(p.nextAmount):'Нет даты','','gold')+stat('Тариф',p.coaching?'Сопровождение':escapeHTML(p.state),p.supportUntil?'До '+dm(p.supportUntil):'',p.coaching?'green':'')+'</div>';
 const archive='<button type="button" class="control" data-action="'+(p.archived?'restore':'archive')+'">'+(p.archived?'Вернуть из архива':'В архив')+'</button>';
 const paid=section('История оплат',p.payments.map(x=>item(x.title,dm(x.date),'<strong class="row-total">'+nfmt.format(x.amount)+' '+escapeHTML(x.currency==='RUB'?'₽':x.currency)+'</strong>')).join(''));
 const closeout=p.archived?section('В архиве','',archive):p.canClose&&!pending(p).length?section('Можно завершить','<p class="muted">Все дни пройдены. Можно убрать карточку из активных.</p>',archive):'';
 const modules={
   overview:()=>finance+closeout+tasksPanel(p)+funnelPanel(pane,p.id,false)+notesPanel(p.id)+consultationPanel(p)+
     clientTagPanel(user)+supplementaryPanel(user)+(p.archived||closeout?'':'<div class="archive-action">'+archive+'</div>'),
   journeys:()=>'<section data-journeys></section>',
   course:()=>coursesPanel(p),
   access:()=>accessPanel(p)+manualApplicationPanel(p)+offerPanel(p)+contactsPanel(p,user),
   payments:()=>paid+(p.historicalSources?.length && window.BoardReconciliation
       ? section('История из источников',window.BoardReconciliation.records(p.historicalSources)) : ''),
   materials:()=>materialPanel(p),
   chat:()=>chatSection,
 };
 pane.innerHTML=head+modules[tab]();
 if(tab==='course'){
   bindProgressStrips(pane,previous);
   window.BoardCourseProgress?.mount(pane,p.id,previous);
 }
 mountChat(pane,p.id);
 mountManualApplications(pane,p.id);
 mountCurrentOffers(pane,p.id);
 bindFunnelPanel(pane,p.id);
 if(tab==='journeys')window.BoardJourneys.mount(pane.querySelector('[data-journeys]'),p.id);
}
function say(text){
  q('#toast').hidden=false;
  q('#toast').textContent=text;
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>{q('#toast').hidden=true;},2300);
}
async function openCard(id,focusTasks,fromRegistry=false){
 const changed=selected!==id;
 if(changed){
   if(!fromRegistry)registryReturn=null;
   generalProfiles.clear();resetFunnelRequest();
 }
 selected=id;
 if(focusTasks)tab='overview';
 boardUrl();
 if(changed)q('#detail').scrollTop=0;
 q('#workspace').classList.add('detail-open');drawList();
 if(clients.some(person=>person.id===id))renderDetail();
 if(innerWidth<=980)window.scrollTo(0,0);
 if(!rosterLoaded&&leadRows.some(person=>person.id===id&&person.buyer)){
   q('#detail').innerHTML='<p class="empty" role="status">Загружаю карточку…</p>';
   await refresh().catch(()=>{});
   if(selected!==id)return;
 }
 await loadSelectedCard();
 if(focusTasks&&selected===id)q('#tasks')?.scrollIntoView({block:'nearest'});
}
function showModal(next,title,body,withSave=true){
  dialogVersion++;
  mode=next;
  q('#modal-title').textContent=title;
  q('#dialog-body').innerHTML=body;
  if(next==='notifications'&&window.BoardLeadInbox){
    q('#dialog-body').insertAdjacentHTML('beforeend',window.BoardLeadInbox.placeholder);
    window.BoardLeadInbox.mount(q('#dialog-body'));
  }
  q('#dialog-save').hidden=!withSave;
  q('#dialog-save').textContent=next==='client-email'?'Отправить':'Сохранить';
  q('#dialog-save').disabled=false;
  q('#dialog').showModal();
}
async function openProfileEditor(id){
 const user=await window.BoardReconciliation.loadPerson(id);
 if(selected!==id||q('#dialog').open)return;
 editProfileId=id;
 const emails=(user.emails||[]).map(row=>row.email).filter(Boolean);
 const phones=(user.phones||[]).map(row=>row.phone).filter(Boolean);
 const contacts=(title,values)=>'<div class="profile-contact"><b>'+title+'</b><div>'+
   values.map(value=>'<div>'+escapeHTML(value)+'</div>').join('')+(values.length?'':'—')+'</div></div>';
 showModal('profile','Редактировать карточку',
   '<label>Имя<input name="display_name" maxlength="255" value="'+escapeHTML(user.display_name||'')+'"></label>'+
   contacts('Привязанная почта',emails)+(phones.length?contacts('Телефон',phones):'')+
   '<label>Добавить почту<input type="email" name="email" maxlength="320" placeholder="name@example.com"></label>'+
   '<button type="button" class="control" data-action="profile-email">Привязать почту</button>'+
   contacts('Telegram',profileContacts(user,'telegram'))+
   '<button type="button" class="control" data-messenger-link="telegram">Ссылка для Telegram</button>'+
   contacts('MAX',profileContacts(user,'max'))+
   '<button type="button" class="control" data-messenger-link="max">Ссылка для MAX</button>'+
   '<label data-messenger-result hidden>Ссылка для клиента<input readonly></label>'+
   '<p class="muted" role="status" data-editor-status></p>');
}
async function prepareMessengerLink(button){
 const result=q('[data-messenger-result]');
 const status=q('[data-editor-status]');
 const path='/admin/api/users/'+encodeURIComponent(editProfileId)+'/messenger-link/'+button.dataset.messengerLink;
 const controls=q('#dialog-form').querySelectorAll('[data-messenger-link]');
 controls.forEach(control=>control.disabled=true);
 result.hidden=true;
 status.textContent='';
 try{
   const data=await window.BoardReconciliation.fetchAdmin(path,'POST',{});
   if(!result.isConnected||!q('#dialog').open)return;
   const input=result.querySelector('input');
   input.value=data.deep_link;
   result.hidden=false;
   input.focus();
   input.select();
   status.textContent='Одноразовая ссылка действует до '+timeFmt.format(new Date(data.expires_at))+
     '. Передайте её этому клиенту лично.';
 }catch(error){status.textContent=error.message;}
 finally{controls.forEach(control=>control.disabled=false);}
}
async function saveProfileEditor(data,action){
 const id=editProfileId;
 const path='/admin/api/users/'+encodeURIComponent(id);
 const api=window.BoardReconciliation.fetchAdmin;
 const email=data.get('email').trim();
 if(action==='email'){
   if(!email)throw Error('Введите почту для привязки');
   await api(path+'/email','POST',{email});
 }else{
   if(email)throw Error('Чтобы сохранить новую почту, нажмите «Привязать почту»');
   await api(path,'PATCH',{display_name:data.get('display_name').trim()});
 }
 await reloadEditedCard(id);
}
async function linkProfileEmail(button){
 const form=q('#dialog-form');
 const status=q('[data-editor-status]');
 if(!form.reportValidity())return;
 const save=q('#dialog-save');
 const version=dialogVersion;
 button.disabled=true;
 save.disabled=true;
 try{
   const id=editProfileId;
   await saveProfileEditor(new FormData(form),'email');
   if(dialogVersion===version&&q('#dialog').open&&editProfileId===id){
     const name=form.elements.display_name.value;
     q('#dialog').close();
     await openProfileEditor(id);
     if(q('#dialog').open&&editProfileId===id)form.elements.display_name.value=name;
   }
   say('Почта привязана');
 }catch(error){status.textContent=error.message;}
 finally{button.disabled=false;if(dialogVersion===version)save.disabled=false;}
}
async function reloadEditedCard(id){
 if(selected!==id)return;
 if(clients.some(person=>person.id===id)){
   generalProfiles.delete(id);
   await refreshing?.catch(()=>{});
   await refresh();
 }else{
   await loadGeneralProfile(id);
   if(filter==='leads')await loadLeads();
 }
}
async function credentialRequest(action,id=selected){
 const response=await fetch('/admin/api/users/'+encodeURIComponent(id)+'/credential/'+action,{
   method:'POST',headers:{'X-Client-Board-Request':'1'},cache:'no-store',
 });
 const data=await response.json();
 if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:'Не удалось получить пароль');
 return data;
}
async function prepareClientLoginMessage(button){
 const userId=editProfileId;
 const version=dialogVersion;
 const api=window.BoardReconciliation.fetchAdmin;
 const path='/admin/api/users/'+encodeURIComponent(userId);
 const status=q('[data-editor-status]');
 button.disabled=true;
 try{
   const [user,credential,access,apps]=await Promise.all([
     window.BoardReconciliation.loadPerson(userId),credentialRequest('reveal',userId),
     api(path+'/course-accesses'),api(path+'/modules'),
   ]);
   if(dialogVersion!==version||!q('#dialog').open)return;
   const email=(user.emails||[]).find(row=>row.primary)?.email||user.emails?.[0]?.email;
   if(!email)throw Error('Для этой карточки нет почты для входа');
   const courses=access.courses.filter(course=>course.entitled).map(course=>
     '• '+course.name+' — '+(!course.start_open?'начало по условиям программы':
       course.all_lessons_open?'материалы открыты сразу':'можно начать, материалы открываются последовательно'));
   const applications=[['dqs','DQS'],['strength','Силовые тренировки'],['metabolism','Метаболизм и калории']]
     .filter(([code])=>apps.modules[code]?.has_access).map(([code,label])=>
       '• '+label+' — '+(apps.modules[code].start_open?'доступно':'откроется по условиям программы'));
   q('#dialog-form').elements.text.value=[
     'Ваш личный кабинет готов.', '', 'Вход: https://похудение-это-есть.рф/lk',
     'Логин: '+email, 'Пароль: '+credential.password, '',
     'Ваши доступы:', ...(courses.length||applications.length?[...courses,...applications]:['Доступы к программам пока не выданы.']),
   ].join('\n');
   status.textContent='Сообщение подготовлено. Проверьте текст перед отправкой.';
 }catch(error){if(status.isConnected)status.textContent=error.message;}
 finally{if(button.isConnected)button.disabled=false;}
}
function attempt(action){Promise.resolve().then(action).catch(error=>say(error.message));}
q('#detail').addEventListener('toggle',event=>{
 const block=event.target;
 if(!block.matches('details[data-additional]')||!block.open||generalProfiles.has(selected))return;
 const id=selected;
 const fields=block.querySelector('[data-additional-fields]');
 loadGeneralProfile(id).catch(error=>{
   if(fields.isConnected)fields.textContent=error.message;
 });
},true);
document.addEventListener('click',event=>{
  if(!event.target.closest('#refresh')){
    for(const strip of q('#detail').querySelectorAll('.progress-scroll')){
      if(!strip.parentElement.contains(event.target))closeProgressStrip(strip);
    }
  }
  const b=event.target.closest('button');
  if(!b)return;
  const d=b.dataset;
  if(d.action==='client-prepare-login'&&mode==='client-email'){attempt(()=>prepareClientLoginMessage(b));return;}
  if(d.action==='client-copy-chat'&&mode==='client-email'){
    const target=editProfileId;
    const version=dialogVersion;
    attempt(async()=>{
      const text=q('#dialog-form').elements.text.value.trim();
      if(!text)throw Error('Сначала подготовьте сообщение');
      await navigator.clipboard.writeText(text);
      if(selected!==target||dialogVersion!==version||!q('#dialog').open)return;
      q('#dialog').close();
      tab='chat';
      boardUrl(q('#workspace').classList.contains('detail-open'));
      renderDetail();
      say('Сообщение скопировано. Выберите мессенджер и вставьте текст.');
    });
    return;
  }
  if(d.action==='client-tag'||d.action==='client-email'){
    editProfileId=selected;
    const form={
      'client-tag':['Добавить тег','<label>Название<input name="name" maxlength="255" required></label>'],
      'client-email':['Сообщение клиенту','<button class="control" type="button" data-action="client-prepare-login">Подготовить данные для входа</button><label>Сообщение<textarea name="text" maxlength="10000" required></textarea></label><button class="control" type="button" data-action="client-copy-chat">Копировать и открыть чат</button>'],
    }[d.action];
    showModal(d.action,form[0],form[1]+'<p data-editor-status role="status"></p>');
    return;
  }
  if(d.messengerLink&&mode==='profile'){attempt(()=>prepareMessengerLink(b));return;}
  if(d.action==='profile-email'&&mode==='profile'){attempt(()=>linkProfileEmail(b));return;}
  if(d.accessKey){attempt(()=>toggleAccess(d.accessKey,Number(d.accessRank)));return;}
  if(d.filter){chooseFilter(d.filter);return;}
  if(d.leadPage){attempt(()=>loadLeads(d.leadPage==='retry'?leadOffset:0));return;}
  if(d.open){attempt(()=>openCard(d.open,d.section==='tasks'));return;}
  if(d.chat){
    const raw=generalProfiles.get(d.id);
    const lead=leadRows.find(row=>row.id===d.id);
    const p=clients.some(person=>person.id===d.id)?profile(d.id):raw?generalPerson(raw):
      {id:d.id,name:lead?.display_name,email:lead?.email,contacts:lead?.contacts||{}};
    if(!p.contacts?.[d.chat])return;
    showModal('contact',names[d.chat],'<p class="subtitle">'+escapeHTML(p.name||p.email||'Без имени')+' · ID '+escapeHTML(p.contacts[d.chat].id||'не указан')+'</p><p><a class="control" href="'+base+'/?view=history&amp;user='+encodeURIComponent(p.id)+'">Открыть контакты</a></p>',false);return;}
  if(d.tab){
   tab=d.tab;boardUrl(q('#workspace').classList.contains('detail-open'));renderDetail();
   if(clients.some(person=>person.id===selected)){
     if(tab==='materials')attempt(()=>loadMaterials(selected));
     if(tab==='access'||tab==='course')attempt(()=>loadAccessDraft(selected));
     if((tab==='access'||tab==='overview')&&!generalProfiles.has(selected))attempt(()=>loadGeneralProfile(selected));
   }else if(tab==='access'&&selected)attempt(()=>loadAccessDraft(selected));
   return;
 }
  if(d.action==='status'){
    const wrap=b.closest('.row-status');
    const on=wrap.classList.toggle('open');
    b.setAttribute('aria-expanded',String(on));
    if(!on)b.blur();
  }
  if(d.action==='back'){
    window.BoardChat?.close();
    if(registryReturn!==null){
      const search=new URLSearchParams({view:'registry'});
      if(registryReturn)search.set('q',registryReturn);
      location.assign(base+'/?'+search);
      return;
    }
    q('#workspace').classList.remove('detail-open'); boardUrl(false); window.scrollTo(0,0);
  }
  if(d.action==='close')q('#dialog').close();
  if(d.action==='profile-edit')attempt(()=>openProfileEditor(selected));
  if(d.action==='note'||d.action==='note-edit'){
    const note=d.note?notesFor(selected).find(row=>row.id===d.note&&row.editable):null;
    if(d.action==='note-edit'&&!note)return;
    editProfileId=selected;
    editId=note?.id||'';
    noteBefore=note?.body||'';
    showModal('note',note?'Изменить заметку':'Добавить заметку',
      '<label>Заметка<textarea name="body" required maxlength="10000"></textarea></label>'+
      '<p class="muted" role="status" data-editor-status></p>');
    q('#dialog textarea[name=body]').value=noteBefore;
  }
  if(d.action==='remind')showModal('remind','Новое напоминание','<label>Что сделать<input name="label" required maxlength="100"></label><label>Дата<input name="date" type="date" value="'+today+'" required></label>');
  if(d.action==='reschedule'){
    editId=d.task;
    const entry=profile(selected).tasks.find(x=>x.id===editId);
    showModal('reschedule','Перенести напоминание','<p class="subtitle">'+escapeHTML(entry.label)+'</p><label>Новая дата<input name="date" type="date" required value="'+entry.date+'"></label>');
  }
  if(d.handleUser){
    b.disabled=true;
    attempt(async()=>{
      try{
        const change=d.handleTask?{action:'done',id:d.handleTask}:{action:'ack',key:d.handleKey,label:d.handleTitle};
        await request('/'+d.handleUser,change);
        await refreshing?.catch(()=>{});
        await refresh();
        if(q('#dialog').open&&mode==='notifications')q('#dialog-body > .notification-block').outerHTML=notificationsBody();
        say('В обработанных');
      }finally{b.disabled=false;}
    });
    return;
  }
  if(d.browserErrorRead){
    const report=browserErrors.find(item=>item.id===d.browserErrorRead);
    if(!report)return;
    b.disabled=true;
    attempt(async()=>{
      try{
        await request('/browser-errors/'+report.id+'/read',{occurrences:report.occurrences});
        await browserErrorRefresh?.catch(()=>{});
        await refreshBrowserErrors();
      }finally{b.disabled=false;}
    });
    return;
  }
  if(d.notificationClient){
    q('#dialog').close();
    if(window.BoardRegister?.active||window.BoardReconciliation?.active){
      location.assign(base+'/?'+new URLSearchParams({user:d.notificationClient}));
    }else attempt(()=>openCard(d.notificationClient,true));
    return;
  }
  if(d.action==='notifications'){
    void refreshBrowserErrors().catch(()=>{});
    if(filter==='leads'||window.BoardRegister?.active||window.BoardReconciliation?.active){
      attempt(async()=>{await loadRoster();showModal('notifications','Уведомления',notificationsBody(),false);});
    }else showModal('notifications','Уведомления',notificationsBody(),false);
  }
  if(d.action==='offer-new'||d.action==='offer-client'){
    const preview=Boolean(document.body.dataset.preview);
    const email=d.action==='offer-client'?(profile(selected).email||
      generalProfiles.get(selected)?.emails?.find(row=>row.primary)?.email||
      generalProfiles.get(selected)?.emails?.[0]?.email||''):'';
    const userId=d.action==='offer-client'?selected:null;
    if(preview&&userId)attempt(async()=>{
      const snapshot=await request('/'+userId+'/accesses');
      window.ClientBoardOffer.open({email,preview,userId,existingCourses:snapshot.courses,openCourseCodes:profile(userId).openCourseCodes||[]});
    });
    else window.ClientBoardOffer.open({email,preview,userId});
    return;
  }
  if(d.action==='copy-email')attempt(async()=>{
    const user=generalProfiles.get(selected);
    const email=profile(selected).email||(user?generalPerson(user).email:'');
    if(email){await navigator.clipboard.writeText(email);say('Почта скопирована');}
  });
  if(d.action==='credential-copy'||d.action==='credential-set'){
    const action=d.action==='credential-copy'?'Копировать пароль':'Задать новый пароль';
    if(document.body.dataset.preview){
      if(d.action==='credential-copy')say('В демо пароль не хранится');
      else showModal('credential-preview',action,'<p class="muted">Образец действия. В рабочей версии здесь откроется редактор пароля CRM.</p>',false);
    }else if(d.action==='credential-copy'){
      attempt(async()=>{
        const target=selected;
        const result=await credentialRequest('reveal',target);
        if(selected!==target)return;
        await navigator.clipboard.writeText(result.password);
        say('Пароль скопирован');
      });
    }else showModal('credential-reset',action,'<p class="muted">Прежний пароль перестанет работать, а все действующие сеансы клиента завершатся. Сохраните новый пароль, чтобы передать его клиенту.</p>');
    return;
  }
  if(d.action==='credential-copy-result')attempt(async()=>{await navigator.clipboard.writeText(q('input[name=new-password]').value);say('Пароль скопирован');});
  if(d.action==='copy-link')attempt(async()=>{
    const target=new URL(document.body.dataset.preview?location.href:base+'/',location.href);
    target.searchParams.set('user',selected);
    await navigator.clipboard.writeText(target.href);
    say('Ссылка скопирована');
  });
  if(d.action==='ack')attempt(async()=>{await mutate({action:'ack',key:d.key,label:d.label});say('В обработанных');});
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
  if(d.action==='done')attempt(async()=>{await mutate({action:'done',id:d.task});say('В обработанных');});
  if(d.action==='archive'||d.action==='restore')showModal(d.action,d.action==='archive'?'Архивировать клиента':'Вернуть клиента', '<p class="subtitle">История платежей и заметок сохраняется.</p>');
  if(b.id==='refresh'){
    window.BoardCourseProgress?.reset();
    resetFunnelRequest();
    if(window.BoardReconciliation?.active||window.BoardRegister?.active)location.reload();
    else if(filter==='leads')attempt(async()=>{
      const id=selected;
      const cardRefresh=refresh().then(()=>{
        if(id&&id===selected&&!clients.some(person=>person.id===id))return loadGeneralProfile(id);
      });
      await Promise.all([loadLeads(),cardRefresh]);
    });
    else attempt(async()=>{await refresh();say('Данные обновлены');});
  }
});
q('#detail').addEventListener('keydown',event=>{
 if(event.key!=='Escape')return;
 for(const strip of q('#detail').querySelectorAll('.progress-scroll'))closeProgressStrip(strip);
});
q('#search').addEventListener('input',()=>{
 if(filter!=='leads'){drawList();return;}
 boardUrl(Boolean(new URLSearchParams(location.search).get('user')));
 clearTimeout(leadTimer);leadController?.abort();leadObserver.disconnect();
 leadTimer=setTimeout(()=>attempt(loadLeads),280);
});

q('#dialog').addEventListener('close',()=>{
 if(q('#dialog').open)return;
 const password=q('input[name=new-password]');
 if(password)password.value='';
 if(mode==='client-email')q('#dialog-form').elements.text.value='';
});
q('#dialog-form').addEventListener('submit',event=>{
 event.preventDefault();
 const data=new FormData(event.currentTarget);
 const payload={action:mode};
 if(mode==='remind'){payload.label=data.get('label').trim();payload.date=data.get('date');if(!payload.label)return;}
 if(mode==='reschedule'){payload.id=editId;payload.date=data.get('date');}
 if(mode==='schedule'){payload.date=data.get('date');payload.time=data.get('time')||null;payload.duration=data.get('duration')?Number(data.get('duration')):null;}
 const saveMode=mode;
 const version=dialogVersion;
 attempt(async()=>{
  const buttons=q('#dialog-form').querySelectorAll('button[type=submit]');
  buttons.forEach(button=>button.disabled=true);
  const status=q('[data-editor-status]');
  if(status)status.textContent='';
  try{
   if(saveMode==='profile'){
    await saveProfileEditor(data,'name');
   }else if(saveMode==='client-tag'||saveMode==='client-email'){
    const target=editProfileId;
    const path='/admin/api/users/'+encodeURIComponent(target);
    const api=window.BoardReconciliation.fetchAdmin;
    if(saveMode==='client-tag'){
     const name=data.get('name').trim();
     if(!name)throw Error('Введите название тега');
     await api(path+'/tags','POST',{name});
     await reloadEditedCard(target);
    }else if(saveMode==='client-email'){
     const text=data.get('text').trim();
     if(!text)throw Error('Введите сообщение');
     await api(path+'/messages/email','POST',{text});
     if(dialogVersion===version)q('#dialog').close();
     say('Письмо поставлено в очередь отправки');
     return;
    }
   }else if(saveMode==='note'){
    const body=data.get('body').trim();
    if(!body)throw Error('Введите текст заметки');
    if(document.body.dataset.preview){
     await request('/'+editProfileId,{action:'note',label:'Заметка',body});
     await reloadEditedCard(editProfileId);
    }else{
     const api=window.BoardReconciliation.fetchAdmin;
     const id=editProfileId;
     const path='/admin/api/users/'+encodeURIComponent(id)+'/notes';
     if(editId)await api(path+'/'+encodeURIComponent(editId),'PATCH',{body,previous_body:noteBefore});
     else await api(path,'POST',{body});
     await reloadEditedCard(id);
    }
   }else if(mode==='credential-reset'){
    const target=selected;
    const result=await credentialRequest('reset',target);
    if(selected!==target||dialogVersion!==version||!q('#dialog').open){say('Пароль обновлён');return;}
    q('#dialog').close();
    showModal('credential-result','Новый пароль','<label>Пароль<input name="new-password" readonly></label><button type="button" class="control" data-action="credential-copy-result">Копировать пароль</button>',false);
    q('input[name=new-password]').value=result.password;
    return;
   }else if(mode==='audio'){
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
   if(dialogVersion===version&&q('#dialog').open)q('#dialog').close();
   say('Сохранено');
  }catch(error){
   if(status?.isConnected)status.textContent=error.message;
   else throw error;
  }finally{if(dialogVersion===version)buttons.forEach(button=>button.disabled=false);}
 });
});
if(!window.BoardReconciliation?.active && !window.BoardRegister?.active){
 if(boardParams.get('view')==='registry'){
   peopleForm.elements.scope.value='registry';
   peopleForm.elements.q.value=boardParams.get('q')||'';
   peopleFilters.showModal();loadPeopleChoices();submitPeopleSearch();
 }
 const boardHeader=q('header.bar');
 if(boardHeader&&window.ResizeObserver)new ResizeObserver(()=>{
   document.body.style.setProperty('--board-header-height',boardHeader.getBoundingClientRect().height+'px');
 }).observe(boardHeader);
 if(filter==='leads'){
   drawList();attempt(loadLeads);
   if(selected){
     const requested=selected;
     q('#workspace').classList.add('detail-open');
     attempt(async()=>{
       await refresh().catch(()=>{});
       if(selected===requested)await loadSelectedCard();
     });
   } else {
     renderDetail();
     attempt(refresh);
   }
 }else attempt(refresh);
 setInterval(()=>{if(filter!=='leads'&&!document.hidden&&!q('#dialog').open)attempt(refresh);},60000);
} else attempt(loadRoster);
if(!document.body.dataset.preview){
  const refreshErrors=()=>{if(!document.hidden)void refreshBrowserErrors().catch(()=>{});};
  refreshErrors();
  document.addEventListener('visibilitychange',refreshErrors);
  setInterval(refreshErrors,15000);
}
