import assert from 'node:assert/strict';
import {readFile,mkdir,writeFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
import path from 'node:path';
const engine=process.env.QA_BROWSER||'chromium';
const {[engine]:bt}=await import(pathToFileURL(path.join(process.env.CODEX_NODE_MODULES,'playwright/index.mjs')).href);
const root=new URL('../../app/static/',import.meta.url),html=await readFile(new URL('apps/strength.html',root),'utf8');
const guides=JSON.parse(await readFile(new URL('../../app/strength_exercise_guides.json',import.meta.url),'utf8'));
const out=process.env.QA_OUT;assert(out);await mkdir(out,{recursive:true});
const ids=['bench-press','incline-seated-dumbbell-curl','leg-press','lateral-raise'];
function fixture(){
 const catalog=ids.map((id,i)=>{const g=guides.find(g=>g.code===id);return {exercise_id:id,exercise_name:g.name,full_name:g.full_name,short_name:g.short_name,source:'base',catalog_active:true,sort_order:i+1};});
 const sessions=[['old1',1,1,'2026-11-20'],['old2',2,2,'2026-11-20'],['empty',3,1,'2026-11-25'],['next1',4,1,''],['next2',5,2,''],['unrelated',6,2,'2026-11-24'],['phantom',7,1,'']].map(([session_id,session_number,workout_type,date])=>({session_id,session_number,workout_type,date}));
 const entries=[['old1',0,40,40,5],['old1',1,10,10,3],['old1',3,5,5,4],['old2',1,12,12,2],['empty',0,'','',3],['next1',0,45,'',3],['next1',1,14,'',2],['next2',1,0,'',4],['next2',2,30,'',3],['unrelated',2,55,55,3]];
 return {version:1,workout_types:[{workout_type:1,title:'Верх',sort_order:1,active:true},{workout_type:2,title:'Низ',sort_order:2,active:true}],exercise_catalog:catalog,sessions,
 session_exercises:entries.map(([sid,i],j)=>({session_id:sid,exercise_id:ids[i],exercise_name:catalog[i].exercise_name,sort_order:j+1})),
 sets:entries.flatMap(([sid,i,p,f,n])=>Array.from({length:n},(_,j)=>({session_id:sid,exercise_id:ids[i],set_number:j+1,role:j?'work':'warmup',plan_weight:p,plan_reps:p===''?'':10,fact_weight:f,fact_reps:f===''?'':10,rpe:'',completed:f!==''})))};
}
const results=[];
for(const width of (process.env.QA_WIDTHS||'360,430,541,700,701,768,1440').split(',').map(Number)){
 const browser=await bt.launch();try{
 const page=await browser.newPage({viewport:{width,height:950},hasTouch:width<=700}),state=fixture(),errors=[],writes=[];
 await page.clock.setFixedTime(new Date('2026-12-05T12:00:00Z'));
 let templateDelay=0,createdGate=null,releaseCreated,planFailure=null;
 async function saved(predicate){for(let i=0;i<80;i++){if(predicate())return;await page.waitForTimeout(50);}assert(predicate(),'expected save completed');}
 await page.addInitScript(()=>{if(!localStorage.getItem('edabalans-strength-scale'))localStorage.setItem('edabalans-strength-scale','60');});
 page.setDefaultTimeout(15000);page.on('pageerror',e=>errors.push(e.message));
 const catalogues={1:[ids[0],ids[1]],2:[ids[2],ids[1]]};
 await page.route('**/*',async route=>{
  const u=new URL(route.request().url());if(u.hostname!=='127.0.0.1')return route.abort();
  if(u.pathname==='/training')return route.fulfill({contentType:'text/html',body:'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{margin:0;background:#f5f5f7}</style><script>window.EdabalansIdentity={source:"native",email:"fixture@example.test"};window.EdabalansAppContext={};</script>'+html});
  if(u.pathname==='/api/apps/strength'){
   const data=route.request().method()==='POST'?JSON.parse(route.request().postData()):Object.fromEntries(u.searchParams);
   if(data.action==='messengerState')return route.fulfill({json:{ok:true,destination:null,linked:{},bot_links:{}}});
   if(route.request().method()==='POST'){
    writes.push(structuredClone(data));assert.equal(data.version,state.version,'writes serialize with current version');
    if(data.action==='saveSession'&&planFailure?.id===data.session.session_id){
     const gate=planFailure;planFailure=null;gate.started();
     await gate.release;
     return route.fulfill({status:503,json:{error:'Временная ошибка сохранения'}});
    }
    if(data.action==='saveWorkoutTypes'&&templateDelay)await new Promise(resolve=>setTimeout(resolve,templateDelay));
    const newSession=data.action==='saveSession'&&!state.sessions.some(s=>s.session_id===data.session.session_id);
    if(newSession&&createdGate)await createdGate;
    assert.equal(data.version,state.version,'delayed writes still serialize with current version');
    if(newSession)data.session.session_number=Math.max(0,...state.sessions.map(s=>s.session_number))+1;
    state.version++;
    if(data.action==='saveSession'){
     const s=data.session,sid=s.session_id;
     state.sessions=state.sessions.filter(v=>v.session_id!==sid);state.session_exercises=state.session_exercises.filter(v=>v.session_id!==sid);state.sets=state.sets.filter(v=>v.session_id!==sid);
     if(!s.deleted){state.sessions.push({...s,exercises:undefined,workout_type:data.workout_type});state.sessions.sort((a,b)=>a.session_number-b.session_number);
      s.exercises.forEach(e=>{state.session_exercises.push({...e,sets:undefined,session_id:sid});state.sets.push(...e.sets.map(set=>({...set,session_id:sid,exercise_id:e.exercise_id})));});}
    }
    if(data.action==='saveWorkoutTypes'){state.workout_types=data.workout_types;for(const t of data.template_exercises||[])catalogues[t.workout_type]=t.exercise_ids;}
    for(const {session_id,exercise_id,roles} of data.workout_exercise_additions||[]){
     if(state.session_exercises.some(e=>e.session_id===session_id&&e.exercise_id===exercise_id))continue;
     state.session_exercises.push({session_id,exercise_id,note:''});
     for(const [index,role] of roles.entries())state.sets.push({session_id,exercise_id,set_number:index+1,role,plan_weight:'',plan_reps:'',fact_weight:'',fact_reps:'',rpe:'',completed:false});
    }
    return route.fulfill({json:{ok:true,version:state.version,session:data.session}});
   }
   const type=data.initial==='1'?1:Number(data.type);
   return route.fulfill({json:{ok:true,user:{user_id:'fixture',email:'fixture@example.test',can_coach:true,can_calculate_progression:true},workout:{...state,selected_type:type,exercise_catalog:state.exercise_catalog.map(e=>({...e,active:(catalogues[type]||[]).includes(e.exercise_id),sort_order:(catalogues[type]||[]).indexOf(e.exercise_id)+1}))}}});
  }
  const file=new URL(u.pathname.replace(/^\/(?:assets\/)?/,''),root);if(!file.href.startsWith(root.href))return route.abort();
  try{return route.fulfill({contentType:({'.css':'text/css','.js':'text/javascript','.mjs':'text/javascript','.woff2':'font/woff2','.svg':'image/svg+xml','.png':'image/png'})[path.extname(file.pathname)]||'application/octet-stream',body:await readFile(file)});}catch{return route.abort();}
 });
 await page.goto('http://127.0.0.1:8823/training');await page.locator('[data-axis]').waitFor();await page.evaluate(()=>document.fonts.ready);
 assert.equal(await page.locator('.st-scale-button').isVisible(),false);
 assert.equal(await page.locator('.st-scale-button').inputValue(),'60','hiding the picker does not disable the saved canvas scale');
 await page.evaluate(()=>ST.setScale(100));
 const row=id=>page.locator('[data-row-exercise="'+id+'"]'),card=(index,id)=>page.locator('article[data-session-index="'+index+'"][data-exercise-id="'+id+'"]');
 const eye=()=>page.getByRole('button',{name:'Схлопнуть пустые клетки',exact:true});
 const dropdown=page.locator('.st-template-select');
 const templateTabs=page.locator('.st-template-row>.st-types');
 const headerWidth=await page.locator('#strength-app').evaluate(root=>({root:root.clientWidth,window:innerWidth,document:document.documentElement.clientWidth}));
 const mobile=Math.min(headerWidth.window,headerWidth.root+headerWidth.window-headerWidth.document)<820;
 assert.equal(await dropdown.isVisible(),mobile,`selector for viewport ${width} with layout ${JSON.stringify(headerWidth)}`);
 assert.equal(await templateTabs.isVisible(),!mobile);
 await page.locator('.st-session-toolbar').screenshot({path:out+'/'+engine+'-'+width+'-template-toolbar.png'});
 if(mobile){
  assert(await dropdown.locator('.st-template-chevron').evaluate(arrow=>{
   const box=arrow.getBoundingClientRect(),icon=arrow.firstElementChild.getBoundingClientRect();
   const field=arrow.parentElement.getBoundingClientRect();
   return Math.abs(box.left+box.width/2-icon.left-icon.width/2)<1
    &&Math.abs(box.top+box.height/2-icon.top-icon.height/2)<1
    &&Math.abs(box.top+box.height/2-field.top-field.height/2)<1;
  }),'the chevron is centered within its area and field');
 }
 const chooseTemplate=async name=>{
  assert.equal(await dropdown.isVisible(),mobile,'vertical scrolling does not switch the selector');
  if(mobile){
   await dropdown.locator('summary').click();
   await page.screenshot({path:out+'/'+engine+'-'+width+'-template-list.png'});
   await dropdown.getByRole('button',{name,exact:true}).click();
  }else await templateTabs.getByRole('button',{name,exact:true}).click();
 };
 const compact=async value=>{if((await eye().getAttribute('aria-pressed')==='true')!==value)await eye().click();};
 const indexOf=id=>state.sessions.findIndex(s=>s.session_id===id);
 const select=async id=>{await page.getByRole('button',{name:'Выбрать тренировку №'+state.sessions.find(s=>s.session_id===id).session_number,exact:true}).first().click();await page.getByRole('dialog',{name:/^Тренировка №/}).getByRole('button',{name:'Закрыть'}).click();};
 const dateButton=id=>page.getByRole('button',{name:'Календарь тренировки №'+state.sessions.find(s=>s.session_id===id).session_number,exact:true}).first();
 const actualCards=()=>page.locator('article[data-exercise-id]').evaluateAll(cs=>cs.map(c=>c.dataset.sessionIndex+'|'+c.dataset.exerciseId).sort());
 await chooseTemplate('Все');
 await row(ids[2]).waitFor();
 assert(await page.getByRole('button',{name:'Новая тренировка',exact:true}).isDisabled());
 await card(indexOf('next2'),ids[2]).getByRole('button',{name:'Удалить упражнение из тренировки №5',exact:true}).click();
 const allRemoval=page.getByRole('dialog',{name:'Удалить упражнение',exact:true});
 assert(await allRemoval.getByRole('button',{name:'Удалить из шаблона',exact:true}).isEnabled(),'All uses the selected workout template for removals');
 await allRemoval.getByRole('button',{name:'Закрыть',exact:true}).click();
 await allRemoval.waitFor({state:'hidden'});
 await chooseTemplate('Верх');
 assert.equal(writes.length,0,'opening all exercises and inspecting it does not save changes');
 assert(await page.locator('.st-top').evaluate((header,mobile)=>{
  const email=(header.parentElement.closest('.st-session-toolbar')||header).querySelector('.st-top-email'),tools=header.querySelector('.st-header-tools');
  const icons=[...tools.children].map(element=>element.getBoundingClientRect());
  return getComputedStyle(email).textOverflow==='ellipsis'&&icons.length===4
   &&icons.every(icon=>Math.abs(icon.width-icons[0].width)<1&&Math.abs(icon.top-icons[0].top)<1)
   &&(mobile?Math.abs(email.getBoundingClientRect().width-tools.getBoundingClientRect().width)<10
    :email.getBoundingClientRect().width>=130&&email.getBoundingClientRect().width<=196&&icons.every(icon=>Math.abs(icon.width-icon.height)<1));
 },mobile),'header fits four equal icons beside the truncated email');
 assert.equal(await page.locator('.st-session-toolbar>.st-top').count(),mobile?0:1);
 if(!mobile){
  const toolbar=page.locator('.st-session-toolbar');
  assert(await toolbar.evaluate(row=>{
   const els=[...row.children].map(el=>el.getBoundingClientRect());
   return els.length===5&&row.children[1].matches('.st-top-email')&&row.children[2].matches('.st-top')&&row.children[3].matches('.st-template-row')&&els.every(box=>Math.abs(box.top+box.height/2-els[0].top-els[0].height/2)<2)
    &&els.every((box,index)=>index===0||box.left>=els[index-1].right)&&els.at(-1).right<=innerWidth;
  }),'desktop header groups share one row in the requested order');
  const view=await toolbar.locator('.st-view-toggle').boundingBox(),add=await toolbar.locator('.st-toolbar-add').boundingBox();
  assert.equal(view.width,72);assert.equal(view.width,add.width);assert.equal(view.height,add.height);
  const emailMenu=toolbar.locator('.st-email-menu');
  await emailMenu.locator('summary').click();
  assert(await emailMenu.getByRole('link',{name:'Личный кабинет',exact:true}).isVisible());
  await page.screenshot({path:out+'/'+engine+'-'+width+'-desktop-email.png'});
  await page.keyboard.press('Escape');
  assert.equal(await emailMenu.evaluate(menu=>menu.open),false);
  if(width===1440){
   await page.setViewportSize({width,height:620});
   await page.evaluate(()=>window.scrollTo(0,200));
   await page.waitForFunction(()=>window.scrollY>100);
   const date=await page.locator('.st-date-viewport').boundingBox();
   assert(Math.abs((await toolbar.boundingBox()).y)<2&&date.y<0,'desktop toolbar stays fixed while dates scroll away');
   await page.screenshot({path:out+'/'+engine+'-'+width+'-desktop-sticky.png'});
   await page.evaluate(()=>window.scrollTo(0,0));
   await page.setViewportSize({width:700,height:950});
   await page.locator('.st-journal-account>.st-top').waitFor();
   assert(await dropdown.isVisible(),'narrowing the current window restores the mobile selector');
   await page.setViewportSize({width,height:950});
   await page.locator('.st-session-toolbar>.st-top').waitFor();
   assert(await templateTabs.isVisible(),'widening the current window restores the desktop row');
  }
 }
 const progression=page.locator('.st-progression-trigger').first();
 assert.equal(await progression.locator('.st-progression-short').isVisible(),mobile);
 if(mobile){
  assert.match(await progression.locator('.st-progression-short').innerText(),/Прогрессия.*→/);
  const step=page.locator('.st-set-actions button').first();
  assert((await step.boundingBox()).width>=33,'mobile set buttons are wider at standard scale');
 }
 assert.equal(await eye().getAttribute('aria-pressed'),'false');
 assert.deepEqual(await page.locator('.st-date-cell .st-session-number').allTextContents(),['№1','№2','№3','№4','№5']);
 assert.equal(await row(ids[0]).locator('.st-history-gap').count(),2,'foreign workout columns retain true gaps');
 assert.equal(await card(1,ids[1]).count(),1,'foreign-template history is visible in the filter');
 assert.equal(await card(2,ids[0]).count(),1,'saved blank card remains visible');
 assert.equal(await page.locator('[data-placeholder-session="6"]').count(),0,'empty No7 creates no phantom slots');
 assert.equal(await page.locator('.st-journal-date-text').count(),5,'date picker stays above each original workout column');
 assert.equal(await page.locator('.st-selected-workout,.st-workout-actions').count(),0,'no invented selected-workout row or ellipsis menu');
 assert.equal(await page.locator('article .st-journal-date-text').count(),0);
 assert.equal(await page.locator('.st-date-cell [data-strength-send-plan]').count(),5,'whole-workout send action stays above its column');
 assert.equal(await page.locator('.st-session-toolbar [data-strength-send-plan]').count(),0,'send belongs to the workout header');
 assert.equal(await page.getByRole('button',{name:'＋ Добавить упражнение · №5',exact:true}).count(),1,'exercise addition is a direct button');
 const initial=structuredClone(state),alignedCards=await actualCards();
 const planToggle=page.locator('.st-plan-visibility-toggle');
 assert.equal(await planToggle.isVisible(),false,'the plan button remains hidden');
 const factCard=card(0,ids[0]);
 const planFields=factCard.locator('[data-field^="plan"]');
 const factFields=factCard.locator('[data-field^="fact"]');
 const values=fields=>fields.evaluateAll(inputs=>inputs.map(input=>input.value));
 const plansBefore=await values(planFields),factsBefore=await values(factFields);
 const checkPlanHidden=async ()=>{
  assert.equal(await planToggle.getAttribute('aria-pressed'),'true');
  assert.equal(await page.locator('.st-grid-set [data-field^="plan"]:visible').count(),0);
  assert.equal(await page.locator('.st-grid-labels .st-plan-label:visible').count(),0);
  assert.equal(await page.locator('.st-grid-labels .st-clear-exercise-plan:visible').count(),0);
  assert(await factFields.first().isVisible());
  assert(await factFields.first().isEditable());
  assert(await factCard.locator('.st-rpe-button').first().isVisible());
  assert(await factCard.evaluate(card=>{
   const box=selector=>card.querySelector(selector).getBoundingClientRect();
   const close=(a,b)=>Math.abs(a-b)<1;
   const label=box('.st-fact-label'),weight=box('[data-field="factWeight"]');
   const reps=box('[data-field="factReps"]'),rpe=box('.st-rpe-button');
   const rpeLabel=box('.st-grid-labels > span:last-child');
   return close(label.left,weight.left) && close(label.right,reps.right)
    && close(rpeLabel.left,rpe.left) && close(rpe.right,box('.st-grid-set').right);
  }),'fact headers align with their fields and the remaining tracks fill the row');
  assert.deepEqual(await values(factFields),factsBefore);
  assert.deepEqual(await actualCards(),alignedCards);
  assert(await page.locator('.st-session-toolbar').evaluate(toolbar=>{
   const [undo,selector,eye]=['[aria-label="Отменить действие"]',toolbar.closest('#strength-app').dataset.journalHeader==='mobile'?'summary':'.st-types button','.st-view-toggle'].map(s=>toolbar.querySelector(s).getBoundingClientRect());
   return Math.abs(undo.top-eye.top)<2&&Math.abs(selector.top+selector.height/2-eye.top-eye.height/2)<2&&eye.right<innerWidth;
  }),'toolbar stays on one row');
 };
 await planToggle.evaluate(button=>ST.togglePlanVisibility(button));
 await checkPlanHidden();
 await page.screenshot({path:out+'/'+engine+'-'+width+'-aligned-fact-only.png'});
 await compact(true);
 await checkPlanHidden();
 await page.screenshot({path:out+'/'+engine+'-'+width+'-compact-fact-only.png'});
 await planToggle.evaluate(button=>ST.togglePlanVisibility(button));
 assert.equal(await planToggle.getAttribute('aria-pressed'),'false');
 assert(await planFields.first().isVisible());
 assert.deepEqual(await values(planFields),plansBefore);
 await compact(false);
 assert.equal(writes.length,0,'hiding and restoring plan columns never saves a workout');
 const metrics=await card(3,ids[0]).evaluate(e=>{const box=x=>{const r=x.getBoundingClientRect();return {width:r.width,height:r.height};};return {card:box(e),info:box(e.querySelector('.st-exercise-info')),remove:box(e.querySelector('.st-card-delete'))};});
 assert.deepEqual(metrics.info,metrics.remove);
 const expectedWidth=await page.locator('#strength-app').evaluate(()=>matchMedia('(max-width:700px)').matches?284:228);
 assert(Math.abs(metrics.card.width-expectedWidth)<1,'older days remain narrow');
 const sameDayWidths=()=>page.locator('article[data-session-index]').evaluateAll(cards=>cards.map(card=>card.getBoundingClientRect().width));
 assert((await sameDayWidths()).every(width=>Math.abs(width-expectedWidth)<1),'every visible day has the same width, including the last');
 const datesAlign=()=>page.locator('.st-date-cell').evaluateAll(dates=>dates.every(date=>{
  const column=document.querySelector('[data-row-exercise] > [data-session-index="'+date.dataset.sessionIndex+'"]');
  const a=date.getBoundingClientRect(),b=column.getBoundingClientRect();
  return Math.abs(a.left-b.left)<1&&Math.abs(a.width-b.width)<1;
 }));
 assert(await datesAlign(),'dates align with workout columns at the right edge');
 const journalAxis=page.locator('[data-axis=journal]');
 await journalAxis.evaluate(axis=>{axis.scrollLeft=0;});
 await page.waitForFunction(()=>document.querySelector('.st-date-viewport').scrollLeft===0);
 assert(await datesAlign(),'dates still align with workout columns at the left edge');
 await journalAxis.evaluate(axis=>{axis.scrollLeft=axis.scrollWidth;});
 await card(3,ids[0]).locator('.st-card-delete').hover();assert.equal(await card(3,ids[0]).evaluate(e=>getComputedStyle(e).outlineStyle),'none','delete hover never outlines the card');
 await page.mouse.move(0,0);await page.keyboard.press('Tab');await card(3,ids[0]).locator('.st-card-delete').focus();
 assert(await card(3,ids[0]).locator('.st-card-delete').evaluate(e=>e.matches(':focus-visible')),'keyboard deletion control is actually focus-visible');
 assert.equal(await card(3,ids[0]).evaluate(e=>getComputedStyle(e).outlineStyle),'none','keyboard focus never outlines the card');
 assert.equal(await page.locator('#st-save-state').evaluate(e=>getComputedStyle(e).fontSize),'14px');
 await page.screenshot({path:out+'/'+engine+'-'+width+'-aligned.png'});
 await page.getByRole('button',{name:'Отправить план №1',exact:true}).click();
 await page.getByRole('dialog',{name:'Отправка плана',exact:true}).waitFor();
 assert.equal(await page.locator('.st-modal-sub').textContent(),'Верх','column plane targets its workout rather than the selected foreign workout');
 assert.equal(await page.locator('.st-modal-title').textContent(),'План всей тренировки');
 await page.getByRole('button',{name:'Отменить',exact:true}).click();
 await compact(true);
 assert.deepEqual(await actualCards(),alignedCards,'eye changes gaps, never records');
 assert.equal(await page.locator('.st-date-viewport').count(),0);
 assert.equal(await row(ids[0]).locator('.st-history-gap').count(),0);
 assert.equal(await page.locator('article .st-history-date .st-journal-date-text').count(),alignedCards.length,'compact dates retain their original field and calendar');
 assert.equal(await page.locator('.st-session-toolbar [data-strength-send-plan]').count(),0);
 assert.equal(await page.locator('article [data-strength-send-plan]').count(),0,'no exercise-level send buttons');
 assert.equal(await page.locator('.st-selected-workout,.st-workout-actions').count(),0);
 assert.equal(writes.length,0);assert.deepEqual(state,initial,'switching views makes no API writes');
 assert((await sameDayWidths()).every(width=>Math.abs(width-expectedWidth)<1),'all visible days keep the same width with the orange eye');
 assert.deepEqual(await page.locator('[data-add-session-index]').evaluateAll(es=>es.map(e=>Number(e.dataset.addSessionIndex)).sort((a,b)=>a-b)),[0,1,2,3,4],'every visible day has exactly one add-exercise action');
 await page.screenshot({path:out+'/'+engine+'-'+width+'-compact.png'});
 await select('next1');await dateButton('next1').click();
 const dateDialog=page.getByRole('dialog',{name:'Дата тренировки',exact:true});
 await dateDialog.waitFor();
 const todayOutline=dateDialog.locator('[aria-current=date]');
 assert.equal(await todayOutline.evaluate(el=>getComputedStyle(el).borderTopColor),'rgb(206, 90, 44)');
 assert.equal(await todayOutline.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(255, 248, 241)');
 assert.equal(await dateDialog.getByRole('button',{name:'Выбрать сегодня',exact:true}).evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(190, 70, 31)');
 await dateDialog.screenshot({path:out+'/'+engine+'-'+width+'-date-calendar.png'});
 assert.equal(await dateDialog.locator('input[type=date]').count(),0,'dates use the application calendar');
 assert.equal(await dateDialog.getByRole('button',{name:'Сохранить',exact:true}).count(),0);
 if(width===360){
  await dateDialog.locator('#st-session-date-text').fill('12.12.2026');
  await page.goBack();
  await dateDialog.waitFor({state:'hidden'});
  await page.goForward();
  await dateDialog.waitFor();
  assert.equal(await dateDialog.locator('#st-session-date-text').inputValue(),'12.12.2026');
  await dateDialog.getByRole('button',{name:'Следующий месяц',exact:true}).click();
  await dateDialog.getByRole('button',{name:'01.01.2027',exact:true}).click();
  await dateDialog.waitFor({state:'hidden'});
  await saved(()=>state.sessions.find(s=>s.session_id==='next1').date==='2027-01-01');
  await dateButton('next1').click();
  await dateDialog.getByRole('button',{name:'Предыдущий месяц',exact:true}).click();
  const today=dateDialog.locator('[aria-current=date]');
  assert.equal(await today.getAttribute('data-workout-date'),'2026-12-05');
  await dateDialog.getByRole('button',{name:'Выбрать сегодня',exact:true}).click();
  await dateDialog.waitFor({state:'hidden'});
  await saved(()=>state.sessions.find(s=>s.session_id==='next1').date==='2026-12-05');
  await dateButton('next1').click();
 }
 await dateDialog.getByRole('button',{name:'10.12.2026',exact:true}).click();
 await dateDialog.waitFor({state:'hidden'});
 await saved(()=>state.sessions.find(s=>s.session_id==='next1').date==='2026-12-10');
 assert(await page.locator('article[data-session-index="'+indexOf('next1')+'"] .st-journal-date-text').evaluateAll(es=>es.length===2&&es.every(e=>e.value==='10.12.2026')),'one edit updates the whole workout date');
 await compact(false);assert(await page.locator('.st-date-cell[data-session-index="'+indexOf('next1')+'"] .st-journal-date-text').inputValue()==='10.12.2026');
 await chooseTemplate('Низ');
 assert.equal(await card(indexOf('next1'),ids[1]).count(),1);assert.equal(await card(indexOf('next2'),ids[1]).count(),1);
 await card(indexOf('next1'),ids[1]).locator('[data-field="planWeight"]').first().fill('99');await card(indexOf('next1'),ids[1]).locator('[data-field="planWeight"]').first().press('Tab');
 await saved(()=>state.sets.some(s=>s.session_id==='next1'&&s.exercise_id===ids[1]&&String(s.plan_weight)==='99'));
 assert.equal(await card(indexOf('next2'),ids[1]).locator('[data-field="planWeight"]').first().inputValue(),'0','separate future plans never overwrite each other');
 await compact(false);await card(indexOf('next2'),ids[1]).getByRole('button',{name:'Удалить упражнение из тренировки №5',exact:true}).click();
 const removal=page.getByRole('dialog',{name:'Удалить упражнение',exact:true});
 await removal.screenshot({path:out+'/'+engine+'-'+width+'-remove-exercise.png'});
 assert.equal(await removal.locator('.st-removal-options button').first().textContent(),'Удалить из тренировки');
 await removal.getByRole('button',{name:'Удалить из тренировки №5',exact:true}).click();
 await saved(()=>!state.session_exercises.some(e=>e.session_id==='next2'&&e.exercise_id===ids[1]));
 assert(state.session_exercises.some(e=>e.session_id==='next2'&&e.exercise_id===ids[2]));
 const emptyGap=()=>row(ids[1]).locator('.st-history-gap[data-session-index="'+indexOf('next2')+'"]');
 assert.equal(await emptyGap().count(),1,'normal view leaves an empty cell');
 assert.equal(await emptyGap().textContent(),'');
 await compact(true);
 assert.equal(await emptyGap().count(),1,'compact view also leaves an empty cell');
 assert.equal(await emptyGap().locator('button').count(),0);
 await page.screenshot({path:out+'/'+engine+'-'+width+'-empty-removed-cell.png'});
 await page.getByRole('button',{name:'＋ Добавить упражнение · №5',exact:true}).click();
 await page.getByRole('searchbox',{name:'Найти упражнение',exact:true}).fill('бицепс');
 await page.locator('.st-session-exercise-result[data-exercise-id="'+ids[1]+'"]').click();
 await saved(()=>state.session_exercises.some(e=>e.session_id==='next2'&&e.exercise_id===ids[1]));
 assert(await card(indexOf('next2'),ids[1]).locator('[data-field^="plan"]').evaluateAll(es=>es.every(e=>e.value==='')));
 await select('next2');await page.getByRole('button',{name:'＋ Добавить упражнение · №5',exact:true}).click();
 await page.getByRole('searchbox',{name:'Найти упражнение',exact:true}).fill('стороны');const extra=page.locator('.st-session-exercise-result[data-exercise-id="'+ids[3]+'"]');if(width<=700)await extra.tap();else await extra.click();
 await saved(()=>state.session_exercises.some(e=>e.session_id==='next2'&&e.exercise_id===ids[3]));
 assert(catalogues[2].includes(ids[3]),'addition also updates the template');
 await card(indexOf('next2'),ids[3]).getByRole('button',{name:'Удалить упражнение из тренировки №5',exact:true}).click();
 await page.getByRole('button',{name:'Удалить из шаблона',exact:true}).click();
 await saved(()=>!catalogues[2].includes(ids[3]));
 assert(state.session_exercises.some(e=>e.session_id==='next2'&&e.exercise_id===ids[3]),'removing from the template preserves the workout');

 await select('next2');await page.getByRole('textbox',{name:'Дата тренировки №5',exact:true}).first().click();await page.locator('#st-session-date-text').fill('31.11.2026');await page.locator('#st-session-date-text').press('Enter');assert(await page.locator('#st-session-date-error').isVisible());await page.locator('#st-session-date-text').fill('03.12.2026');await page.locator('#st-session-date-text').press('Enter');await saved(()=>state.sessions.find(s=>s.session_id==='next2').date==='2026-12-03');
 await page.getByRole('button',{name:'Статистика',exact:true}).click();await page.getByRole('button',{name:'Календарь',exact:true}).click();
 await page.locator('.st-calendar-day').filter({has:page.locator('.st-cal-entry',{hasText:'№5'})}).click();
 await page.locator('.st-user-card[data-session-id="next2"]').click();
 assert.deepEqual(await page.locator('[data-row-exercise]').evaluateAll(rs=>rs.map(r=>r.dataset.rowExercise)),[ids[2],ids[1],ids[3]],'calendar entry uses the saved workout composition');
 if(width===360){
  await card(indexOf('next2'),ids[3]).getByRole('button',{name:'Удалить упражнение из тренировки №5',exact:true}).click();
  await page.getByRole('button',{name:'Удалить из тренировки №5',exact:true}).click();
  await saved(()=>!state.session_exercises.some(e=>e.session_id==='next2'&&e.exercise_id===ids[3]));
  await page.getByRole('button',{name:'＋ Добавить упражнение · №5',exact:true}).click();
  await page.getByRole('searchbox',{name:'Найти упражнение',exact:true}).fill('стороны');
  await page.locator('.st-session-exercise-result[data-exercise-id="'+ids[3]+'"]').tap();
  await saved(()=>state.session_exercises.some(e=>e.session_id==='next2'&&e.exercise_id===ids[3]));
  assert(!catalogues[2].includes(ids[3]),'restoring a removed card only updates the chosen workout');
 }
 await compact(false);assert.equal(await page.locator('.st-journal-date-text').count(),await page.locator('.st-date-cell').count());
 await chooseTemplate('Низ');
 const preserved=structuredClone({sessions:state.sessions,session_exercises:state.session_exercises,sets:state.sets});
 await select('old2');await compact(false);
 const deleteWorkout=page.getByRole('button',{name:'Удалить тренировку №2',exact:true});
 const deleteDialog=page.getByRole('alertdialog',{name:'Удалить тренировку',exact:true});
 await deleteWorkout.click();
 await deleteDialog.screenshot({path:out+'/'+engine+'-'+width+'-remove-workout.png'});
 await page.keyboard.press('Shift+Tab');
 assert(await deleteDialog.getByRole('button',{name:'Удалить тренировку',exact:true}).evaluate(button=>document.activeElement===button));
 await deleteDialog.getByRole('button',{name:'Отмена',exact:true}).click();
 assert(state.sessions.some(s=>s.session_id==='old2'));
 await deleteWorkout.click();
 const deletePosition=await page.evaluate(()=>history.state.edStrengthScreen.position);
 await deleteDialog.getByRole('button',{name:'Удалить тренировку',exact:true}).click();
 await saved(()=>!state.sessions.some(s=>s.session_id==='old2'));
 if(width===360){
  await page.waitForFunction(position=>history.state.edStrengthScreen.position<position,deletePosition);
  await page.goForward();
  await deleteDialog.waitFor({state:'hidden'});
  assert.equal(await page.evaluate(()=>document.body.style.overflow),'','browser Forward after deletion must not lock the journal');
 }
 for(const [field,rows] of Object.entries(preserved))assert.deepEqual(state[field],rows.filter(r=>r.session_id!=='old2'),'whole-workout removal preserves other '+field);
 await page.getByRole('button',{name:'Новая тренировка',exact:true}).click();await saved(()=>state.sessions.some(s=>s.session_number===8));
 await page.getByRole('button',{name:'Новая тренировка',exact:true}).click();await saved(()=>state.sessions.some(s=>s.session_number===9));
 const drafts=state.sessions.filter(s=>s.session_number>=8);
 if(width===360){
  await page.getByRole('button',{name:'Удалить тренировку №9',exact:true}).click();
  assert.match(await deleteDialog.innerText(),/без даты.*упражнениями, планом и фактом/);
  await deleteDialog.getByRole('button',{name:'Отмена',exact:true}).click();
 }

 for(const draft of drafts){assert.deepEqual(state.session_exercises.filter(e=>e.session_id===draft.session_id).map(e=>e.exercise_id),catalogues[2]);assert(state.sets.filter(s=>s.session_id===draft.session_id).every(s=>s.plan_weight===''&&s.fact_weight===''));}
 let releasePlan,planStarted;
 if(width===360){
  planStarted=new Promise(started=>{
   planFailure={id:drafts[0].session_id,started,release:new Promise(resolve=>{releasePlan=resolve;})};
  });
 }
 await page.evaluate(([index,id])=>ST.changeField(index,id,0,'planWeight','23'),[indexOf(drafts[0].session_id),ids[1]]);
 if(planStarted)await planStarted;
 else await saved(()=>state.sets.some(set=>set.session_id===drafts[0].session_id&&Number(set.plan_weight)===23));
 const containsExercise=(session,id)=>state.session_exercises.some(e=>e.session_id===session&&e.exercise_id===id);
 const datedWorkout=structuredClone(state.session_exercises.filter(e=>e.session_id==='next2'));
 const datedSets=structuredClone(state.sets.filter(e=>e.session_id==='next2'));
 const unrelatedPlan=structuredClone(state.sets.filter(e=>e.session_id==='next1'));
 await page.getByRole('button',{name:'Управление шаблонами',exact:true}).click();
 const lowerBoard=page.locator('[data-board-column="2"]');
 await lowerBoard.getByRole('button',{name:'Добавить упражнение',exact:false}).click();
 await lowerBoard.locator('[data-board-search]').fill('стороны');
 await lowerBoard.locator('[data-board-add-id="'+ids[3]+'"]').click();
 if(releasePlan)releasePlan();
 await page.getByRole('button',{name:'Готово',exact:true}).click();
 await saved(()=>catalogues[2].includes(ids[3])&&drafts.every(d=>containsExercise(d.session_id,ids[3])));
 await saved(()=>state.sets.some(set=>set.session_id===drafts[0].session_id&&Number(set.plan_weight)===23));
 const filledDraftSets=structuredClone(state.sets.filter(set=>set.session_id===drafts[0].session_id&&set.exercise_id===ids[1]));
 assert.deepEqual(state.session_exercises.filter(e=>e.session_id==='next2'),datedWorkout);
 await page.getByRole('button',{name:'＋ Добавить упражнение · №8',exact:true}).click();
 await page.getByRole('searchbox',{name:'Найти упражнение',exact:true}).fill('штанги');
 const bench=page.locator('.st-session-exercise-result[data-exercise-id="'+ids[0]+'"]');
 if(width<=700)await bench.tap();else await bench.click();
 await saved(()=>catalogues[2].includes(ids[0])&&drafts.every(d=>containsExercise(d.session_id,ids[0])));
 for(const draft of drafts)assert(state.sets.filter(s=>s.session_id===draft.session_id&&[ids[0],ids[3]].includes(s.exercise_id)).every(s=>s.plan_weight===''&&s.fact_weight===''));
 assert.deepEqual(state.sets.filter(set=>set.session_id===drafts[0].session_id&&set.exercise_id===ids[1]),filledDraftSets);
 assert.deepEqual(state.session_exercises.filter(e=>e.session_id==='next2'),datedWorkout);
 assert.deepEqual(state.sets.filter(e=>e.session_id==='next2'),datedSets);
 assert.deepEqual(state.sets.filter(e=>e.session_id==='next1'),unrelatedPlan);
 await chooseTemplate('Верх');
 for(const draft of drafts)assert.equal(await card(indexOf(draft.session_id),ids[1]).count(),1,'new blank shared exercise is visible in the other template filter');
 await page.reload();await page.locator('[data-axis]').waitFor();
 for(const draft of drafts)assert.equal(await card(indexOf(draft.session_id),ids[1]).count(),1,'blank future cards survive reload');
 assert.equal(await page.locator('[data-placeholder-session="'+indexOf('phantom')+'"]').count(),0);
 await page.getByRole('button',{name:'Управление шаблонами',exact:true}).click();await page.locator('[data-board-column="1"]').waitFor();
 const beforeHide=structuredClone({sessions:state.sessions,session_exercises:state.session_exercises,sets:state.sets,catalogues});
 await page.getByRole('button',{name:'Скрыть шаблон 1',exact:true}).click();await saved(()=>state.workout_types.find(t=>t.workout_type===1).hidden===true);
 assert.deepEqual(await page.locator('[data-board-column]').evaluateAll(es=>es.map(e=>Number(e.dataset.boardColumn))),[2,1]);
 await page.getByRole('button',{name:'Отменить изменение шаблонов',exact:true}).click();await saved(()=>state.workout_types.find(t=>t.workout_type===1).hidden===false);
 await page.getByRole('button',{name:'Готово',exact:true}).click();await page.locator('.st-template-board').waitFor({state:'detached'});
 assert.deepEqual({sessions:state.sessions,session_exercises:state.session_exercises,sets:state.sets,catalogues},beforeHide);
 assert.equal(await page.locator('.st-selected-workout,.st-workout-actions').count(),0);
 await compact(true);
 const untouched=structuredClone(state.session_exercises.filter(e=>e.session_id!=='empty'));
 await page.getByRole('button',{name:'＋ Добавить упражнение · №3',exact:true}).click();
 await page.getByRole('searchbox',{name:'Найти упражнение',exact:true}).fill('бицепс');await page.locator('.st-session-exercise-result[data-exercise-id="'+ids[1]+'"]').click();
 await saved(()=>state.session_exercises.some(e=>e.session_id==='empty'&&e.exercise_id===ids[1]));
 assert.deepEqual(state.session_exercises.filter(e=>e.session_id!=='empty'),untouched,'adding to a historical day leaves every other workout unchanged');
 assert.equal(await card(indexOf('empty'),ids[1]).count(),1,'the exercise is added to the requested historical day');
 if(width===360){
  for(const id of [ids[0],ids[1]]){
   await card(indexOf('empty'),id).getByRole('button',{name:'Удалить упражнение из тренировки №3',exact:true}).click();
   await page.getByRole('button',{name:'Удалить из тренировки №3',exact:true}).click();
   await saved(()=>!containsExercise('empty',id));
  }
  assert.equal(state.sessions.find(s=>s.session_id==='empty').removed_exercise_ids.length,2);
  await page.reload();await page.locator('[data-axis]').waitFor();
  assert.equal(await row(ids[0]).locator('.st-history-gap[data-session-index="'+indexOf('empty')+'"]').count(),1);
  await page.getByRole('button',{name:'＋ Добавить упражнение · №3',exact:true}).click();
  await page.getByRole('searchbox',{name:'Найти упражнение',exact:true}).fill('штанги');
  await page.locator('.st-session-exercise-result[data-exercise-id="'+ids[0]+'"]').tap();
  await saved(()=>containsExercise('empty',ids[0]));
  assert.deepEqual(state.sessions.find(s=>s.session_id==='empty').removed_exercise_ids,[ids[1]]);
 }
 assert.deepEqual(errors,[]);results.push({width,metrics,writes:writes.length});
 }finally{await browser.close();}
}
await writeFile(out+'/results.json',JSON.stringify(results,null,2));console.log(engine+': template filter and arrangements PASS '+results.length+' widths');
