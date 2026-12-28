import {createServer} from 'node:http';
import {readFile,mkdir} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import assert from 'node:assert/strict';

const staticRoot=fileURLToPath(new URL('../../app/static/',import.meta.url));
const buyer='00000000-0000-4000-8000-000000000101';
const lead='00000000-0000-4000-8000-000000000102';
const today='2026-12-12';
const registryPerson='00000000-0000-4000-8000-000000000104';
const registrySearches=[];
const manualWrites=[];
let rejectManualWrite=false;
const manualInitial=()=>({
 dqs:{entitled:true,start_open:true,manual_start_open:false},
 strength:{entitled:false,start_open:false,manual_start_open:false},
 metabolism:{entitled:true,start_open:false,manual_start_open:false},
});
const manualState=new Map();
const courseReads=[];
const courseWrites=[];
let registryCourse;
const people={
 [buyer]:{id:buyer,display_name:'Анна, пример клиента',email:'anna@example.test',purchase_count:1},
 [lead]:{id:lead,display_name:'Иван, пример лида',email:'lead@example.test',purchase_count:0},
 [registryPerson]:{id:registryPerson,display_name:'Общий реестр, пример',email:'registry@example.test',purchase_count:0}
};
const courseDays=Array.from({length:20},(_,i)=>({number:i+1,title:'Проверка прогресса',unlocked:i<7,opened:i<6,done:i<5,items:[]}));
const roster={...people[buyer],name:people[buyer].display_name,day:7,done:5,state:'Сопровождение',coaching:true,total:1500,archived:false,contacts:{},tasks:[{id:'sample-task',label:'Проверка уведомления',date:today}],milestones:[],consultations:[],signals:[]};
const access={courses:[{resource_code:'ACCESS_MASTERCLASS',name:'Мастер-класс',entitled:true,start_open:true}],apps:{}};
const salesRequests=[];
let loyaltyAssigned=false;
const lettersRequested=[];
const archivedLetter='00000000-0000-4000-8000-000000000103';
let loyaltyLifetime=false;
const preview=process.env.CRM_BOARD_PREVIEW_PORT;
const server=createServer(async(req,res)=>{
 const url=new URL(req.url,'http://localhost'), board='/admin/client-board/';
 const reply=(body,type='application/json',code=200)=>{
  res.writeHead(code,{'Content-Type':type+'; charset=utf-8','Cache-Control':'no-store'});
  res.end(type==='application/json'?JSON.stringify(body):body);
 };
 if(req.method==='POST'&&url.pathname===board+'api/'+buyer+'/personal-loyalty'){assert.equal(req.headers['x-client-board-request'],'1');const parts=[];for await(const part of req)parts.push(part);loyaltyLifetime=JSON.parse(Buffer.concat(parts).toString()).discussion_lifetime;assert.equal(typeof loyaltyLifetime,'boolean');loyaltyAssigned=true;return reply({personal_loyalty:{status:'pending',expires_at:null,discussion_lifetime:loyaltyLifetime}})}
 const manualMatch=url.pathname.match(/^\/admin\/api\/users\/([^/]+)\/app-accesses\/(dqs|strength|metabolism)$/);
 if(req.method==='PUT'&&manualMatch){
  const [,id,code]=manualMatch;
  assert(manualState.has(id));
  const chunks=[];for await(const chunk of req)chunks.push(chunk);
  const body=JSON.parse(Buffer.concat(chunks).toString());
  assert.deepEqual(Object.keys(body),['start_open']);assert.equal(typeof body.start_open,'boolean');
  manualWrites.push({id,code,open:body.start_open});
  if(rejectManualWrite){rejectManualWrite=false;return reply({detail:'Не удалось сохранить настройку'},'application/json',409);}
  const state=manualState.get(id)[code];
  state.entitled=state.entitled||body.start_open;
  state.manual_start_open=body.start_open;
  state.start_open=code==='dqs'||body.start_open;
  return reply({entitled:state.entitled,start_open:state.start_open});
 }
 if(url.pathname===`/admin/api/users/${registryPerson}/course-accesses/ACCESS_MASTERCLASS`&&req.method==='PUT'){
  const chunks=[];for await(const chunk of req)chunks.push(chunk);
  const body=JSON.parse(Buffer.concat(chunks).toString());
  courseWrites.push({id:registryPerson,body});
  registryCourse={...registryCourse,...body};
  return reply({courses:[registryCourse]});
 }
 if(req.method!=='GET')return reply({detail:'Просмотр без записи'},'application/json',405);
 if(url.pathname===`/admin/api/users/${registryPerson}/course-accesses`){courseReads.push(registryPerson);return reply({courses:[registryCourse]});}
 if(url.pathname===board+'api')return reply({clients:[roster],leadCount:1,today,paymentNotifications:[]});
 if(url.pathname===board+'api/leads')return reply([{...people[lead],first_source:'Telegram-канал · Органические упоминания',first_bot_start:'2026-09-27T11:37:44Z',subscriptions:{telegram:'subscribed'}}]);
 if(url.pathname==='/admin/api/users'){
  registrySearches.push(Object.fromEntries(url.searchParams));
  return reply(url.searchParams.get('offset')==='0' ? Array.from({length:26},(_,index)=>({id:`synthetic-${index}`,display_name:`Запись ${index+1}`})) : [people[registryPerson]]);
 }
 if(url.pathname===board+'api/'+buyer+'/current-offers')return reply({
  stage:loyaltyAssigned?'Персональное предложение':'Итоговые цены',final:!loyaltyAssigned,can_assign_loyalty:!loyaltyAssigned,personal_loyalty:loyaltyAssigned?{status:'pending',expires_at:null,discussion_lifetime:loyaltyLifetime}:null,offers:[{title:'Пакет рецептов',amount:loyaltyAssigned?2499:4000,items:['Система рецептов','Обсуждения'],package:true,expires:null}],
 });
 if(url.pathname===board+'api/'+buyer)return reply({payments:[],bought:[],days:courseDays,openCourseCodes:['ACCESS_MASTERCLASS'],support:true,offers:[],notes:[]});
 if(url.pathname.endsWith('/course-progress'))return reply({user_id:url.pathname.split('/').at(-2),courses:[]});
 if(url.pathname===board+'api/'+registryPerson)return reply({detail:'Карточка вне рабочей Доски'},'application/json',404);
 if(url.pathname===board+'api/'+registryPerson+'/accesses')return reply({detail:'Матрица не найдена'},'application/json',404);
 if(url.pathname.endsWith('/accesses')){
  const id=url.pathname.split('/').at(-2);
  return reply({...access,apps:manualState.get(id)||{}});
 }
 const modulesMatch=url.pathname.match(/^\/admin\/api\/users\/([^/]+)\/modules$/);
 if(modulesMatch)return reply({modules:manualState.get(modulesMatch[1])||{}});
 if(url.pathname.startsWith('/bot-api/users/'))return reply({user_id:url.pathname.split('/').at(-2),runs:[]});
 if(url.pathname.startsWith('/admin/api/crm/reconciliation'))return reply({items:[],state_counts:{open:9,deferred:0,closed:0},category_counts:{}});
 if(url.pathname===`/admin/api/users/${buyer}/tilda-transfer-letters/${archivedLetter}`){
  lettersRequested.push(archivedLetter);
  return reply({recipient:'anna@example.test',subject:'Перенос кабинета',text:'Исходный <b>текст</b> письма',audit:[{action:'launch_tilda_letter',at:'2026-10-21T09:00:00Z',actor:'fixture-owner'}]});
 }
 if(url.pathname==='/admin/api/personal-access-links')return reply({links:[{id:'global-fixture',email:'offer@example.test',mode:'paid',status:'active',final_amount:100,expires_at:'2026-12-30'}]});
 if(url.pathname.startsWith('/admin/api/users/')){
  const id=url.pathname.split('/')[4];
  return reply({...people[id],emails:[{email:people[id]?.email,primary:true}],messengers:[],phones:[],notes:[],accesses:[],payments:[],tilda_transfer_letters:id===buyer?[{id:archivedLetter,status:'sent',sent_at:'2026-10-21T10:00:00Z'}]:[],
   observed_contacts:id===buyer?[{user_id:lead,platform:'telegram',username:'related_fixture'},{user_id:'unknown-fixture',platform:'max',username:'unlinked_fixture'}]:[],
   browser_journey:id===buyer?[
     {event_type:'browser_page',raw_query:{utm_medium:'bot',utm_content:'W5',alias:'hidden-fixture'}},
     {event_type:'campaign_family_sent',post_code:'W6N'},
     {event_type:'campaign_direct_sent',post_code:'W3'},
     {event_type:'campaign_skipped',family:'diary'},
     {event_type:'campaign_opportunity',family:'finished_subscribed'},
     {event_type:'start_maintenance',channel_post:'259',raw_query:{utm_content:'ad71'}},
     {event_type:'page_view',page_url:'https://example.test/fixture?other=hidden-fixture#fragment',raw_query:{utm_source:'fixture'}}]:[],
   marketing_observations:id===lead?{channel_entry:{at:'2026-12-10T09:00:00Z',source:'yandex',messenger:'max',campaign:'rsya_article_202612',ad:'123456'},
     article_observed_at:'2026-12-10T09:30:00Z',article_viewed_percent:64,homepage_observed_at:'2026-12-10T10:00:00Z',homepage_scroll_percent:35}:null});
 }
 if(url.pathname==='/admin/api/payments'){
  salesRequests.push(Object.fromEntries(url.searchParams));
  const offset=Number(url.searchParams.get('offset'))||0;
  return reply(Array.from({length:offset||url.searchParams.get('q')?1:51},(_,index)=>({
   user_id:buyer,display_name:'Покупка '+(offset+index+1),status:'paid',snapshot_at:'2026-12-12T10:00:00Z',amount:1500,currency:'RUB'
  })));
 }
 if(url.pathname.endsWith('/payment-products')||url.pathname.endsWith('/resources'))return reply([]);
 if(url.pathname==='/admin/api/crm/journeys'){
  const personal=url.searchParams.get('user_id');
  const feed=url.searchParams.get('feed');
  const data=[
    {id:'fixture',occurred_at:'2026-12-27T06:10:20Z',direction:'page',platform:'tg',
     post_title:'Пост <тест>',target_url:'/blog?i=private-fixture',active_seconds:30,depth_percent:50,
     source:'Telegram',lead_source:'Органические упоминания',click_count:1},
    {id:'two',occurred_at:'2026-12-26T14:10:10Z',direction:'out',platform:'max',post_number:258,
     post_title:'Как хотеть сладкого чуть меньше',target_url:'/',active_seconds:65,depth_percent:44,click_count:3,
     pages:[{target_url:'/',active_seconds:45,depth_percent:40},{target_url:'/blog',active_seconds:20,depth_percent:55}]},
    {id:'three',occurred_at:'2026-12-26T10:00:00Z',direction:'in',event_type:'start_first',platform:'tg',
     post_number:259,post_title:'Сделайте похудение проще',target_url:'https://t.me/Fitness_Talks_bot'}
  ];
  const platform=url.searchParams.get('platform');
  const items=data.filter(row=>(!platform||row.platform===platform)&&(feed!=='site'||row.direction!=='in'))
    .map((row,i)=>({...row,...personal||i?{user_id:personal||buyer,user_name:people[personal||buyer].display_name}:{visitor_status:'returning'}}));
  return reply({items,next_cursor:null});
 }
 if(url.pathname.endsWith('/funnels')){
  const id=url.pathname.split('/').at(-2);
  const names=['Навигация','Кружок','Приглашение к статье','Дневник питания','Два типа людей','Не надо всё и сразу!','Второй живот в подарок','Пирамида похудения','12 действий'];
  const steps=names.map((title,i)=>({title,code:'W'+(i<3?i+1:i+2),stage:i<3?'entry':i<7?'day1':i===7?'day2':'day3',
    status:i===3?'reminder':i===4||i===5?'skipped':i>6?'pending':'sent',
    skip_confirmed:i===4||i===5,reason:i===4||i===5?'Статья открыта':null,
    occurred_at:i<4||i===6?'2026-12-27T06:10:20Z':null,
    links:i===0||i===2?[{url:'/blog?i=private-fixture',clicked:true}]:[]}));
  return reply({user_id:id,runs:[
    {title:'Основная воронка',version:8,platform:'tg',opened:true,steps:[...steps,...Array.from({length:11},()=>({status:'empty'}))]},
    {title:'Первые четыре дня',archived:true,version:7,platform:'tg',steps:steps.slice(0,3)}
  ]});
 }
 if(url.pathname==='/admin/api/navigation')return reply({modules:[{admin_catalog:[{category:'clients',order:10,url:board,label:'Доска клиентов',hub_label:'CRM',icon:'☷'}]}]});
 if(url.pathname.startsWith('/admin/api/')||url.pathname.startsWith(board+'api/'))return reply([]);
 const fonts={'manrope-cyrillic.woff2':'fonts/manrope-cyrillic-v1.woff2','manrope-latin.woff2':'fonts/manrope-latin-v1.woff2'};
 const relative=url.pathname.endsWith('/telegram-plane.svg')?'intensive/assets/roadmap/telegram-plane.svg':url.pathname.endsWith('/max-logo.png')?'max-logo.png':url.pathname===board?'client-board/index.html':url.pathname==='/assets/brain-logo.png'?'homepage-preview/favicon-no-outline.png':
  fonts[path.basename(url.pathname)]||url.pathname.replace(/^\/(?:admin\/client-board\/static\/|admin\/static\/|assets\/)/,url.pathname.startsWith(board+'static/')?'client-board/':'');
 const mime={'.html':'text/html','.js':'text/javascript','.css':'text/css','.mjs':'text/javascript','.svg':'image/svg+xml','.png':'image/png','.woff2':'font/woff2'};
 try{reply(await readFile(path.join(staticRoot,relative)),mime[path.extname(relative)]||'application/octet-stream');}
 catch{reply({},'application/json',404);}
});
await new Promise(resolve=>server.listen(Number(preview)||0,'127.0.0.1',resolve));
const url='http://127.0.0.1:'+server.address().port+'/admin/client-board/';
if(preview){console.log(url+'?user='+buyer+'&tab=journeys');await new Promise(()=>{});}
const {chromium,webkit}=await import(process.env.PLAYWRIGHT_MODULE_URL||'playwright');
const output=process.env.QA_OUT;
if(output)await mkdir(output,{recursive:true});
try {
 for(const engine of [chromium,webkit]){
  const browser=await engine.launch();
  try{
   for(const width of [320,390,768,981,1024,1440,1920]){
    loyaltyAssigned=false;loyaltyLifetime=false;
    manualState.set(buyer,manualInitial());manualState.set(registryPerson,manualInitial());rejectManualWrite=false;
    registryCourse={resource_code:'ACCESS_MASTERCLASS',name:'Мастер-класс',entitled:true,start_open:false,all_lessons_open:false,available:true};
    const page=await browser.newPage({viewport:{width,height:900}});
    page.setDefaultTimeout(7500);
    const errors=[];
    page.on('pageerror',error=>errors.push(error.message));
    if(width===1440){
     const saved=new URLSearchParams({view:'registry',q:'Общий реестр'});
     await page.goto(url+'?'+saved);
     const registry=page.getByRole('dialog',{name:'Расширенный поиск'});
     await registry.waitFor();
     assert.equal(await registry.getByLabel('Область поиска').inputValue(),'registry');
     assert.equal(await registry.getByLabel('Имя, почта, телефон или мессенджер').inputValue(),'Общий реестр');
     await registry.getByRole('button',{name:'Показать ещё'}).click();
     await registry.getByText(people[registryPerson].display_name,{exact:false}).click();
     await page.waitForURL(target=>target.searchParams.get('user')===registryPerson&&target.searchParams.get('from')==='registry'&&target.searchParams.get('q')==='Общий реестр');
     await page.locator('#detail').getByText(people[registryPerson].display_name,{exact:true}).waitFor();
    }
    await page.goto(url+'?user='+buyer);
    const head=page.locator('header.bar');
    await head.getByRole('link',{name:'Непонятки: 9'}).waitFor();
    await head.getByRole('button',{name:'Уведомления: 1'}).waitFor();
    const add=head.getByRole('link',{name:'Добавить человека'});
    await add.waitFor();
    assert.equal(await add.getAttribute('href'),'/admin/client-board/?view=create');
    await head.getByRole('button',{name:'Обновить'}).waitFor();
    const nav=page.getByRole('navigation',{name:'Разделы карточки'});
    await nav.waitFor();
    await nav.getByRole('button',{name:'Разборы',exact:true}).waitFor();
    await nav.getByRole('button',{name:'Воронки',exact:true}).waitFor();
    const list=await page.locator('.list-card').evaluate(el=>{
     const style=getComputedStyle(el);
     return [style.borderTopWidth,style.paddingTop,style.backgroundColor];
    });
    assert.deepEqual(list,['0px','0px','rgba(0, 0, 0, 0)']);
    if(width>=1000){
     const sizes=await page.evaluate(()=>['[data-admin-brand]','[data-admin-identity] h1','.person-title h2'].map(selector=>getComputedStyle(document.querySelector(selector)).fontSize));
     assert.deepEqual(sizes,['11px','16px','16px']);
    }
    if(width===390||width===1440){
     await head.getByRole('button',{name:'Переходы',exact:true}).click();
     const feed=page.locator('#board-journeys');
     await feed.getByText('Повторный визит · человек не определён').waitFor();
     assert.match(await feed.innerText(),/09:10:20/);
     assert.equal(await feed.locator('.journey-row a').first().getAttribute('href'),new URL('/blog',url).href);
     assert.equal(await feed.locator('.journey-row a').first().innerText(),'/blog');
     assert.ok(await feed.locator('.journey-cell').evaluateAll(cells=>cells.every(cell=>
       cell.title && getComputedStyle(cell).whiteSpace==='nowrap')));
     await feed.getByRole('button',{name:'Каналы'}).click();
     await feed.locator('.journey-row').first().waitFor();
     await feed.getByRole('button',{name:'MAX',exact:true}).click();
     await feed.getByText('Как хотеть сладкого чуть меньше').waitFor();
     await page.goBack();
     await nav.getByRole('button',{name:'Воронки'}).click();
     const card=page.locator('#detail [data-journeys]');
     await card.locator('[data-progress-step="1"]').first().click();
     assert.equal(await card.locator('[data-runs] section.card .progress-step').count(),20);
     assert.equal(await card.locator('input[type=search]').count(),0);
     assert.match(await card.locator('.journey-summary').first().innerText(),/Статья открыта/);
     assert.match(await card.locator('.progress-tip').first().innerText(),/Переход подтверждён/);
     await nav.getByRole('button',{name:'Обзор'}).click();
    }
    if(width===1440){
     const count=lettersRequested.length;
     const leadCount=await page.locator('#lead-count').textContent();
     const searches=registrySearches.length;
     await page.getByRole('button',{name:'Расширенный поиск'}).click();
     const search=page.getByRole('dialog',{name:'Расширенный поиск'});
     await search.getByRole('button',{name:'Найти'}).click();
     await search.getByText(people[lead].display_name,{exact:false}).waitFor();
     assert.equal(registrySearches.length,searches);
     await search.getByLabel('Область поиска').selectOption('registry');
     await search.getByLabel('Имя, почта, телефон или мессенджер').fill('Общий реестр');
     await search.getByRole('button',{name:'Найти'}).click();
     await search.getByRole('button',{name:'Показать ещё'}).click();
     await search.getByText(people[registryPerson].display_name,{exact:false}).click();
     assert.equal(registrySearches.length,searches+2);
     assert.equal(registrySearches.at(-2).offset,'0');
     assert.equal(registrySearches.at(-1).offset,'25');
     assert.equal(registrySearches.at(-1).include_historical,'true');
     assert.equal(registrySearches.at(-1).compact,'true');
     assert.equal(registrySearches.at(-1).q,'Общий реестр');
     assert.equal(await page.locator('#lead-count').textContent(),leadCount);
     await page.waitForURL(target=>target.searchParams.get('user')===registryPerson);
     await page.locator('#detail').getByText(people[registryPerson].display_name,{exact:true}).waitFor();
     await nav.getByRole('button',{name:'Доступы',exact:true}).click();
     await page.getByText('Матрица доступов Доски недоступна для этой карточки.',{exact:true}).waitFor();
     assert.equal(await page.locator('#course-access-board table').count(),0);
     await page.getByRole('checkbox',{name:'Открыть сейчас: DQS'}).waitFor();
     const nativeCourses=page.getByRole('link',{name:'Настроить курсы'});
     const readsBefore=courseReads.length,writesBefore=courseWrites.length;
     await nativeCourses.click();
     await page.waitForURL(target=>target.searchParams.get('view')==='history'&&target.searchParams.get('user')===registryPerson&&target.searchParams.get('tab')==='access');
     const editor=page.locator('[data-profile-courses]');
     const course=editor.locator('[data-course="ACCESS_MASTERCLASS"]');
     await course.waitFor();assert.equal(await editor.getAttribute('open'),'');
     assert.equal(courseReads.length,readsBefore+1);assert.equal(courseReads.at(-1),registryPerson);
     assert.equal(await course.getByLabel('Право на курс').isChecked(),true);
     assert.equal(await course.getByLabel('Открыть старт').isChecked(),false);
     await course.getByLabel('Открыть старт').check();
     await course.getByRole('button',{name:'Сохранить'}).click();
     await course.getByRole('status').getByText('Сохранено').waitFor();
     assert.equal(courseWrites.length,writesBefore+1);
     assert.deepEqual(courseWrites.at(-1),{id:registryPerson,body:{entitled:true,start_open:true,all_lessons_open:false}});
     await page.getByRole('link',{name:'Назад',exact:true}).click();
     await page.waitForURL(target=>target.searchParams.get('user')===registryPerson&&target.searchParams.get('tab')==='access'&&target.searchParams.get('view')!=='history');
     await page.getByRole('checkbox',{name:'Открыть сейчас: DQS'}).waitFor();
     assert.equal(await page.locator('[data-filter=active]').getAttribute('aria-pressed'),'true');
     await page.route('**/admin/api/resources', route=>route.fulfill({json:[{code:'ACCESS_MASTERCLASS',name:'Мастер-класс'}]}));
     let accountLinkPayload;
     const accountLinkPath=`**/admin/api/users/${registryPerson}/personal-access-links`;
     await page.route(accountLinkPath, route=>{
       accountLinkPayload=route.request().postDataJSON();
       return route.fulfill({json:{ok:true,url:'/personal-access?access_token=synthetic',telegram_text:'Готовая ссылка'}});
     });
     await page.getByRole('button',{name:'Персональное предложение'}).click();
     const dialog=page.getByRole('dialog',{name:'Персональное предложение'});
     const submit=dialog.getByRole('button',{name:'Сформировать ссылку'});
     await submit.waitFor();await page.waitForFunction(()=>!document.querySelector('[data-offer-submit]').disabled);
     assert.equal(await dialog.locator('[name=delivery]').inputValue(),'account');
     assert.equal(await dialog.locator('[name=delivery]').isDisabled(),true);
     await dialog.locator('[data-code="ACCESS_MASTERCLASS"][data-rank="1"]').click();
     await dialog.locator('[name=final_amount]').fill('0');
     await submit.click();
     await dialog.locator('[data-offer-output]').waitFor();
     assert.equal(accountLinkPayload.email,people[registryPerson].email);
     assert.deepEqual(accountLinkPayload.resource_codes,['ACCESS_MASTERCLASS']);
     await dialog.getByRole('button',{name:'Закрыть'}).click();
     await page.unroute(accountLinkPath);await page.unroute('**/admin/api/resources');
     await page.goto(url+'?user='+registryPerson+'&from=registry&q='+encodeURIComponent('Общий реестр')+'#course-access');
     await page.waitForURL(target=>target.searchParams.get('tab')==='access');
     await page.getByRole('link',{name:'Настроить курсы'}).waitFor();
     await page.getByRole('button',{name:'К списку'}).click();
     await page.waitForURL(target=>target.searchParams.get('view')==='registry'&&target.searchParams.get('q')==='Общий реестр');
     const restoredSearch=page.getByRole('dialog',{name:'Расширенный поиск'});
     await restoredSearch.waitFor();
     await restoredSearch.getByRole('button',{name:'Показать ещё'}).click();
     await restoredSearch.getByText(people[registryPerson].display_name,{exact:false}).click();
     await page.waitForURL(target=>target.searchParams.get('user')===registryPerson&&target.searchParams.get('from')==='registry');
     await page.locator('#detail').getByRole('button',{name:'К списку'}).click();
     await page.waitForURL(target=>target.searchParams.get('view')==='registry'&&target.searchParams.get('q')==='Общий реестр');
     await page.goto(url+'?user='+registryPerson+'&from=registry&q=previous');
     await nav.waitFor();
     await page.locator('[data-filter=leads]').click();
     await page.locator('#clients').getByText(people[lead].display_name,{exact:true}).click();
     await page.waitForURL(target=>target.searchParams.get('user')===lead);
     await page.getByText('В боте',{exact:true}).first().waitFor();
     assert.equal(new URL(page.url()).searchParams.has('from'),false);
     assert.notEqual(new URL(page.url()).searchParams.get('q'),'previous');
     await page.goto(url+'?user='+buyer+'&from=registry&q=ordinary#course-access');
     await page.waitForURL(target=>target.searchParams.get('tab')==='access');
     await nav.waitFor();
     await page.route('**/admin/api/resources', route=>route.fulfill({json:[{code:'ACCESS_CALORIES',name:'Калорийный курс'}]}));
     let checkoutPayload;
     await page.route('**/admin/api/personal-access-links', route=>{
       checkoutPayload=route.request().postDataJSON();
       return route.fulfill({json:{ok:true,url:'/access-links/synthetic'}});
     });
     await page.getByRole('button',{name:'Персональное предложение'}).click();
     const checkout=page.getByRole('dialog',{name:'Персональное предложение'});
     await page.waitForFunction(()=>!document.querySelector('[data-offer-submit]').disabled);
     assert.equal(await checkout.locator('[name=delivery]').isDisabled(),false);
     assert.equal(await checkout.locator('[name=delivery]').inputValue(),'checkout');
     await checkout.locator('[data-code="ACCESS_CALORIES"][data-rank="1"]').click();
     await checkout.locator('[name=final_amount]').fill('500');
     await checkout.getByRole('button',{name:'Сформировать ссылку'}).click();
     await checkout.locator('[data-offer-output]').waitFor();
     assert.deepEqual(checkoutPayload.resource_codes,['ACCESS_CALORIES']);
     await checkout.getByRole('button',{name:'Закрыть'}).click();
     await page.unroute('**/admin/api/personal-access-links');await page.unroute('**/admin/api/resources');
     const native=page.locator('#manual-application-access');
     const strength=native.getByRole('checkbox',{name:'Открыть сейчас: Дневник силовых тренировок'});
     const dqs=native.getByRole('checkbox',{name:'Открыть сейчас: DQS'});
     const strengthOpen=page.locator('#course-access-board [data-access-key="strength"][data-access-rank="2"]');
     const strengthRight=page.locator('#course-access-board [data-access-key="strength"][data-access-rank="1"]');
     const dqsOpen=page.locator('#course-access-board [data-access-key="dqs"][data-access-rank="2"]');
     await strength.waitFor();await strengthOpen.waitFor();
     assert.equal(await strength.isChecked(),false);assert.equal(await strengthRight.getAttribute('aria-pressed'),'false');
     const countWrites=manualWrites.length;
     await strength.check();
     await page.waitForFunction(()=>document.querySelector('#course-access-board [data-access-key="strength"][data-access-rank="2"]')?.getAttribute('aria-pressed')==='true');
     await strength.waitFor();assert.equal(await strength.isChecked(),true);
     assert.equal(await strengthRight.getAttribute('aria-pressed'),'true');
     assert.deepEqual(manualWrites.at(-1),{id:buyer,code:'strength',open:true});
     await strength.check();assert.equal(manualWrites.length,countWrites+1);
     await strength.uncheck();
     await page.waitForFunction(()=>document.querySelector('#course-access-board [data-access-key="strength"][data-access-rank="2"]')?.getAttribute('aria-pressed')==='false');
     await strength.waitFor();assert.equal(await strength.isChecked(),false);
     assert.equal(await strengthRight.getAttribute('aria-pressed'),'true');
     rejectManualWrite=true;
     await strength.click();await native.getByText('Не удалось сохранить настройку',{exact:true}).waitFor();
     assert.equal(await strength.isChecked(),false);assert.equal(await strengthOpen.getAttribute('aria-pressed'),'false');
     await strength.check();
     await page.waitForFunction(()=>document.querySelector('#course-access-board [data-access-key="strength"][data-access-rank="2"]')?.getAttribute('aria-pressed')==='true');
     await dqs.waitFor();assert.equal(await dqs.isChecked(),false);assert.equal(await dqsOpen.getAttribute('aria-pressed'),'true');
     await dqs.check();
     await native.locator('.item',{hasText:'DQS'}).getByText('Доступно · Вручную',{exact:true}).waitFor();
     await dqs.waitFor();assert.equal(await dqs.isChecked(),true);
     await dqs.uncheck();
     await native.getByText('Доступно · По правилу',{exact:true}).waitFor();
     assert.equal(await dqs.isChecked(),false);assert.equal(await dqsOpen.getAttribute('aria-pressed'),'true');
     await page.goto(url+'?user='+buyer);
     await nav.waitFor();
     const additional=page.locator('[data-additional]');
     await additional.getByText('Дополнительно',{exact:true}).click();
     const history=additional.locator('[data-transfer-letter]');
     await history.getByText(/Отправлено/).click();
     assert.equal(lettersRequested.length,count,'Archived body requires a separate click');
     await history.getByRole('button',{name:'Показать сохранённое письмо'}).click();
     await history.getByText(/Исходный <b>текст<\/b> письма/).waitFor();
     assert.equal(await history.locator('[data-letter-text] b').count(),0);
     assert.match(await history.locator('[data-letter-text]').textContent(),/Запущено · fixture-owner/);
     assert.equal(lettersRequested.length,count+1);
     const contactLink=additional.getByRole('link',{name:'Карточка контакта и его путь',exact:true});
     assert.equal(await contactLink.count(),1);
     assert.match(await additional.textContent(), /related_fixture/);
     assert.match(await additional.textContent(), /unlinked_fixture/);
     assert.match(await additional.textContent(), /https:\/\/example\.test\/fixture/);
     const journey = await additional.textContent();
     assert.doesNotMatch(journey, /hidden-fixture|#fragment/);
     assert.match(journey, /Ссылка из сообщения W5.*Сообщение W6N.*Сообщение W3.*Пропуск · Дневник питания.*Условие продолжения · Статья дочитана, есть подписка.*Пост канала №259.*Метка ad71/s);
     await contactLink.click();
     await page.waitForURL(target=>target.searchParams.get('user')===lead);
     await page.locator('#detail').getByText(people[lead].display_name,{exact:true}).waitFor();
     await page.goto(url+'?user='+buyer);
     await nav.waitFor();
     await head.getByRole('button',{name:'Персональная ссылка'}).click();
     const offerDialog=page.getByRole('dialog',{name:'Персональное предложение'});
     await offerDialog.getByRole('link',{name:'Все персональные предложения'}).click();
     await page.waitForURL(url+'?view=offers');
     await page.getByRole('heading',{name:'Персональные предложения'}).waitFor();
     await page.getByText('offer@example.test',{exact:true}).waitFor();
     await page.getByRole('link',{name:'К клиентам'}).click();
     await page.waitForURL(url);
     await nav.waitFor();
    }
    if(width===390){
     await nav.getByRole('button',{name:'Доступы',exact:true}).click();
     const native=page.locator('#manual-application-access');
     await native.getByRole('checkbox',{name:'Открыть сейчас: Дневник силовых тренировок'}).waitFor();
     assert(await native.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
     assert.equal(await native.getByRole('link',{name:'Прежняя CRM'}).count(),0);
     await page.goto(url+'?user='+buyer);
     await nav.waitFor();
     await head.getByRole('button',{name:'Персональная ссылка'}).click();
     await page.getByRole('dialog',{name:'Персональное предложение'}).getByRole('link',{name:'Все персональные предложения'}).click();
     await page.waitForURL(url+'?view=offers');
     await page.getByText('offer@example.test',{exact:true}).waitFor();
     await page.goto(url+'?user='+buyer);
     await nav.waitFor();
    }
    const headerFits=await head.evaluate(el=>{
     const box=el.getBoundingClientRect();
     return [...el.querySelectorAll('button,a,summary')].filter(e=>e.getClientRects().length)
      .every(e=>e.getBoundingClientRect().right<=box.right+1);
    });
    assert(headerFits,'Header tools fit at '+width);
    await page.evaluate(()=>document.fonts.ready);
    const segments=await page.locator('#workspace').evaluate(el=>['.filters','.person-tabs'].flatMap(selector=>{
     const group=el.querySelector(selector);
     const parent=group.getBoundingClientRect();
     if(!parent.width)return [];
     return [[...group.querySelectorAll('button')].map(button=>{
      const rect=button.getBoundingClientRect();
      const text=document.createRange();
      text.selectNodeContents(button);
      const labelFits=[...text.getClientRects()].every(part=>part.left>=rect.left-1&&part.right<=rect.right+1&&part.top>=rect.top-1&&part.bottom<=rect.bottom+1);
      return {label:button.textContent.trim(),width:rect.width,labelFits,contained:rect.top>=parent.top-1&&rect.bottom<=parent.bottom+1};
     })];
    }));
    for(const group of segments){
     assert(group.every(button=>Math.abs(button.width-group[0].width)<1&&button.contained&&button.labelFits),JSON.stringify({width,group}));
    }
    if(width>=981){
     const rows=await page.locator('#workspace').evaluate(el=>['.filters','.person-row','.search','.person-tabs'].map(selector=>{
      const r=el.querySelector(selector).getBoundingClientRect();
      return {y:r.y,h:r.height};
     }));
     assert(rows.every(row=>Math.abs(row.h-36)<1),JSON.stringify(rows));
     assert(Math.abs(rows[0].y-rows[1].y)<1&&Math.abs(rows[2].y-rows[3].y)<1,JSON.stringify(rows));
     const edges=await page.locator('#workspace').evaluate(el=>{
      const rect=selector=>el.querySelector(selector).getBoundingClientRect();
      return [
       [rect('.filters'),rect('.search'),rect('.list-card')],
       [rect('.person-row'),rect('.person-tabs'),rect('.stats')],
      ].map(column=>column.map(({left,right,top})=>({left,right,top})));
     });
     for(const column of edges){
      assert(column.every(row=>Math.abs(row.left-column[2].left)<1&&Math.abs(row.right-column[2].right)<1),JSON.stringify(edges));
     }
     assert(Math.abs(edges[0][2].top-edges[1][2].top)<1,JSON.stringify(edges));
     assert(Math.abs(edges[1][0].left-edges[0][0].right-8)<1,JSON.stringify(edges));
     assert(await page.locator('.client-row .row-status .status').first().evaluate(el=>el.scrollWidth<=el.clientWidth+1), `Client status fits at ${width}`);
     assert(await page.locator('.person-title h2').evaluate(el=>el.offsetWidth>=Math.min(el.scrollWidth,90)),`Client name fits at ${width}`);
    }
    if([390,1440].includes(width)){
     await nav.getByRole('button',{name:'Доступы',exact:true}).click();
     const current=page.locator('[data-current-offers]');
     await current.getByText('Пакет рецептов',{exact:true}).waitFor();
     assert.match(await current.textContent(), /Пакет .*Система рецептов.*Обсуждения.*Финальная цена.*4\s000/);
     assert.equal(await page.getByRole('button',{name:'Персональное предложение'}).getAttribute('data-action'),'offer-client');
     if(width===390)await current.getByRole('checkbox',{name:'Бессрочные Обсуждения при покупке'}).check();
     page.once('dialog',dialog=>dialog.accept());
     await current.getByRole('button',{name:'Акция для прежнего покупателя · 72 часа'}).click();
     await current.getByText('Акция назначена · ожидает первого входа',{exact:true}).waitFor();
     assert.equal(loyaltyLifetime,width===390);
     assert.equal(await current.getByText('Обсуждения при покупке — бессрочно',{exact:true}).count(),width===390?1:0);
     assert.equal(await current.getByRole('button',{name:'Акция для прежнего покупателя · 72 часа'}).count(),0);
     if(output)await page.screenshot({path:output+'/'+engine.name()+'-offers-'+width+'.png'});
    }
    await nav.getByRole('button',{name:'Курсы',exact:true}).click();
    const days=page.getByRole('group',{name:'Дни Мастер-класса'});
    await days.waitFor();
    assert.equal(await days.getByRole('button').count(),20);
    assert(await days.evaluate(el=>el.scrollWidth===el.clientWidth));
    assert.equal(await days.locator('.progress-number:visible').count(),width<600?0:20);
    await days.getByRole('button',{name:/^День 20/}).click();
    assert.equal(await days.getByRole('button',{name:/^День 20/}).getAttribute('aria-expanded'),'true');
    if(output&&[390,1440].includes(width))await page.screenshot({path:output+'/'+engine.name()+'-course-'+width+'.png'});
    const boardUrl=page.url();
    const sales=head.getByRole('link',{name:'Продажи'});
    await sales.click();
    const salesDialog=page.getByRole('dialog',{name:'Продажи'});
    await salesDialog.getByText('Покупка 1',{exact:true}).waitFor();
    assert.equal(page.url(),boardUrl);
    await salesDialog.getByRole('link',{name:'Дальше'}).click();
    await salesDialog.getByText('Покупка 51',{exact:true}).waitFor();
    assert.equal(salesRequests.at(-1).snapshot_at,'2026-12-12T10:00:00Z');
    await salesDialog.getByRole('searchbox').fill('контроль');
    await salesDialog.getByRole('button',{name:'Показать'}).click();
    await salesDialog.getByText('Покупка 1',{exact:true}).waitFor();
    assert.equal(salesRequests.at(-1).q,'контроль');
    assert.equal(salesRequests.at(-1).offset,'0');
    if(output&&[390,1440].includes(width))await page.screenshot({path:output+'/'+engine.name()+'-sales-'+width+'.png'});
    await page.keyboard.press('Escape');
    await salesDialog.waitFor({state:'hidden'});
    assert(await sales.evaluate(e=>document.activeElement===e));
    assert(await days.isVisible());
    assert.equal(page.url(),boardUrl);
    await head.getByRole('button',{name:'Персональная ссылка'}).click();
    const offer=page.locator('.board-offer-dialog[open]');
    await offer.waitFor();
    await page.keyboard.press('Escape');
    await offer.waitFor({state:'hidden'});
    if(width===1440){
     const switcher=head.locator('.admin-workspaces summary');
     await switcher.click();
     await head.getByRole('link',{name:'Мои тренировки'}).waitFor();
     await page.keyboard.press('Escape');
     await page.setViewportSize({width,height:230});
     await page.evaluate(()=>window.scrollTo(0,16));
     await page.waitForFunction(()=>window.scrollY>0);
     const listTop=await page.locator('.list-pane').evaluate(el=>el.getBoundingClientRect().top);
     const headerBottom=await head.evaluate(el=>el.getBoundingClientRect().bottom);
     assert(Math.abs(listTop-headerBottom)<1);
     await page.setViewportSize({width,height:900});
     await page.goto(url+'?filter=leads&user='+lead);
     await page.getByText('В боте',{exact:true}).first().waitFor();
     assert.equal(await page.locator('.board-funnels').count(),0);
     await page.getByText('Просмотрено до 64% текста',{exact:false}).waitFor();
     await page.getByText('Прокрутка до 35%',{exact:false}).waitFor();
     assert.ok(await page.getByText('Объявление: 123456',{exact:false}).isVisible());
     assert.equal(await page.getByRole('link',{name:'Путь в маркетинге'}).getAttribute('href'),'/admin/marketing?user='+lead);
     await page.goto(url+'?view=sales');
     await page.locator('header.bar').getByRole('button',{name:'Уведомления: 1'}).click();
     const notifications=page.getByRole('dialog',{name:'Уведомления'});
     await notifications.getByText('Проверка уведомления',{exact:true}).waitFor();
     await notifications.getByRole('button',{name:'Карточка',exact:true}).click();
     await page.waitForURL(url+'?user='+buyer);
     await page.getByRole('navigation',{name:'Разделы карточки'}).waitFor();
     await page.locator('[data-additional] [data-transfer-letter]').waitFor({state:'attached'});
     await page.goto(url+'?view=sales');
     await page.getByRole('link',{name:'К клиентам'}).click();
     await page.waitForURL(url);
     await page.locator('[data-additional] [data-transfer-letter]').waitFor({state:'attached'});
     await page.goto(url+'?view=history&user='+buyer+'&from=sales');
     const archive=page.locator('#board-reconciliation [data-transfer-letter]');
     await archive.getByText(/Отправлено/).click();
     await archive.getByRole('button',{name:'Показать сохранённое письмо'}).click();
     await archive.getByText(/Запущено · fixture-owner/).waitFor();
    }
    assert.deepEqual(errors,[]);
    await page.close();
    console.log(engine.name(),width,'CRM header, progress and sales PASS');
   }
  }finally{await browser.close();}
 }
}finally{server.closeAllConnections();await new Promise(resolve=>server.close(resolve));}
