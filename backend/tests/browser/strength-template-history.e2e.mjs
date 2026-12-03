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
 let templateDelay=0,createdGate=null,releaseCreated;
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
 assert.equal(await page.getByRole('button',{name:'Все',exact:true}).count(),0,'no separate All tab');
 const row=id=>page.locator('[data-row-exercise="'+id+'"]'),card=(index,id)=>page.locator('article[data-session-index="'+index+'"][data-exercise-id="'+id+'"]');
 const eye=()=>page.getByRole('button',{name:'Схлопнуть пустые клетки',exact:true});
 const compact=async value=>{if((await eye().getAttribute('aria-pressed')==='true')!==value)await eye().click();};
 const indexOf=id=>state.sessions.findIndex(s=>s.session_id===id);
 const select=async id=>{await page.getByRole('button',{name:'Выбрать тренировку №'+state.sessions.find(s=>s.session_id===id).session_number,exact:true}).first().click();};
 const dateButton=id=>page.getByRole('button',{name:'Календарь тренировки №'+state.sessions.find(s=>s.session_id===id).session_number,exact:true}).first();
 const actualCards=()=>page.locator('article[data-exercise-id]').evaluateAll(cs=>cs.map(c=>c.dataset.sessionIndex+'|'+c.dataset.exerciseId).sort());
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
 const planToggle=page.getByRole('button',{name:'Скрыть план',exact:true});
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
  const buttons=await page.locator('.st-session-toolbar .st-toolbar-side:last-child').evaluate(side=>{
   const eye=side.querySelector('.st-view-toggle').getBoundingClientRect();
   const plan=side.querySelector('.st-plan-visibility-toggle').getBoundingClientRect();
   const add=side.querySelector('.st-toolbar-add').getBoundingClientRect();
   return eye.right<=plan.left && plan.right<=add.left && add.right<=innerWidth;
  });
  assert(buttons,'the plan button sits between the eye and add buttons within the screen');
  assert(await page.locator('.st-types').evaluate(strip=>{
   const active=strip.querySelector('.st-type.active').getBoundingClientRect();
   const visible=strip.getBoundingClientRect();
   return active.left>=visible.left && active.right<=visible.right;
  }),'the active template label fits within the scroll strip');
 };
 await planToggle.focus();
 await page.keyboard.press('Space');
 await checkPlanHidden();
 assert(await planToggle.evaluate(button=>document.activeElement===button),'keyboard focus stays on the switch');
 await page.screenshot({path:out+'/'+engine+'-'+width+'-aligned-fact-only.png'});
 await compact(true);
 await checkPlanHidden();
 await page.screenshot({path:out+'/'+engine+'-'+width+'-compact-fact-only.png'});
 await planToggle.click();
 assert.equal(await planToggle.getAttribute('aria-pressed'),'false');
 assert(await planFields.first().isVisible());
 assert.deepEqual(await values(planFields),plansBefore);
 await compact(false);
 assert.equal(writes.length,0,'hiding and restoring plan columns never saves a workout');
 const metrics=await card(3,ids[0]).evaluate(e=>{const box=x=>{const r=x.getBoundingClientRect();return {width:r.width,height:r.height};};return {card:box(e),info:box(e.querySelector('.st-exercise-info')),remove:box(e.querySelector('.st-card-delete'))};});
 assert.deepEqual(metrics.info,metrics.remove);
 const expectedWidth=await page.locator('#strength-app').evaluate(()=>matchMedia('(max-width:700px)').matches?284:228);
 assert(Math.abs(metrics.card.width-expectedWidth)<1,'older days remain narrow');
 const latestWidth=await card(4,ids[1]).evaluate(e=>e.getBoundingClientRect().width);
 const expectedLatest=await page.locator('#strength-app').evaluate(e=>{const s=getComputedStyle(e);return matchMedia('(max-width:700px)').matches?Math.max(284,e.clientWidth-parseFloat(s.paddingLeft)-parseFloat(s.paddingRight)):228;});
 assert(Math.abs(latestWidth-expectedLatest)<1,'only the latest visible day fills the phone width');
 assert(await page.locator('.st-date-cell').evaluateAll(dates=>dates.every(date=>{const column=document.querySelector('[data-row-exercise] > [data-session-index="'+date.dataset.sessionIndex+'"]'),a=date.getBoundingClientRect(),b=column.getBoundingClientRect();return Math.abs(a.left-b.left)<1&&Math.abs(a.width-b.width)<1;})),'dates align with unequal workout columns');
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
 assert.equal(await page.locator('.st-session-toolbar [data-strength-send-plan]').count(),1);
 assert.equal(await page.locator('article [data-strength-send-plan]').count(),0,'no exercise-level send buttons');
 assert.equal(await page.locator('.st-selected-workout,.st-workout-actions').count(),0);
 assert.equal(writes.length,0);assert.deepEqual(state,initial,'switching views makes no API writes');
 assert(Math.abs((await card(3,ids[0]).boundingBox()).width-metrics.card.width)<1,'older columns keep their width with the orange eye');
 await page.waitForFunction(exerciseId=>{
  const app=document.querySelector('#strength-app'),style=getComputedStyle(app);
  const available=app.clientWidth-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight);
  const expected=matchMedia('(max-width:700px)').matches?Math.max(284,available):228;
  const latest=app.querySelector('article[data-session-index="4"][data-exercise-id="'+exerciseId+'"]');
  return Math.abs(latest.getBoundingClientRect().width-expected)<1;
 },ids[1]);
 assert.deepEqual(await page.locator('[data-add-session-index]').evaluateAll(es=>es.map(e=>Number(e.dataset.addSessionIndex)).sort((a,b)=>a-b)),[0,1,2,3,4],'every visible day has exactly one add-exercise action');
 await page.screenshot({path:out+'/'+engine+'-'+width+'-compact.png'});
 await select('next1');await dateButton('next1').click();
 await page.getByRole('dialog',{name:'Дата тренировки',exact:true}).waitFor();
 await page.locator('.st-session-date-calendar').fill('2026-12-10');assert.equal(await page.locator('#st-session-date-text').inputValue(),'10.12.2026');await page.getByRole('button',{name:'Сохранить',exact:true}).click();
 await saved(()=>state.sessions.find(s=>s.session_id==='next1').date==='2026-12-10');
 assert(await page.locator('article[data-session-index="'+indexOf('next1')+'"] .st-journal-date-text').evaluateAll(es=>es.length===2&&es.every(e=>e.value==='10.12.2026')),'one edit updates the whole workout date');
 await compact(false);assert(await page.locator('.st-date-cell[data-session-index="'+indexOf('next1')+'"] .st-journal-date-text').inputValue()==='10.12.2026');
 await page.getByRole('button',{name:'Низ',exact:true}).click();
 assert.equal(await card(indexOf('next1'),ids[1]).count(),1);assert.equal(await card(indexOf('next2'),ids[1]).count(),1);
 await card(indexOf('next1'),ids[1]).locator('[data-field="planWeight"]').first().fill('99');await card(indexOf('next1'),ids[1]).locator('[data-field="planWeight"]').first().press('Tab');
 await saved(()=>state.sets.some(s=>s.session_id==='next1'&&s.exercise_id===ids[1]&&String(s.plan_weight)==='99'));
 assert.equal(await card(indexOf('next2'),ids[1]).locator('[data-field="planWeight"]').first().inputValue(),'0','separate future plans never overwrite each other');
 await compact(false);page.once('dialog',d=>d.accept());await card(indexOf('next2'),ids[1]).getByRole('button',{name:'Удалить упражнение из тренировки №5',exact:true}).click();
 await saved(()=>!state.session_exercises.some(e=>e.session_id==='next2'&&e.exercise_id===ids[1]));
 assert(state.session_exercises.some(e=>e.session_id==='next2'&&e.exercise_id===ids[2]));
 assert.equal(await page.locator('[data-placeholder-session="'+indexOf('next2')+'"][data-exercise-id="'+ids[1]+'"]').count(),1,'normal view keeps an explicit restoration slot');
 await page.screenshot({path:out+'/'+engine+'-'+width+'-restore.png'});
 await compact(true);assert.equal(await page.locator('[data-placeholder-session="'+indexOf('next2')+'"][data-exercise-id="'+ids[1]+'"]').count(),1,'the same restoration is accessible compacted');
 await page.locator('[data-placeholder-session="'+indexOf('next2')+'"][data-exercise-id="'+ids[1]+'"]').getByRole('button',{name:'Вернуть упражнение в тренировку №5',exact:true}).click();
 await saved(()=>state.session_exercises.some(e=>e.session_id==='next2'&&e.exercise_id===ids[1]));
 assert(await card(indexOf('next2'),ids[1]).locator('[data-field^="plan"]').evaluateAll(es=>es.every(e=>e.value==='')));
 await select('next2');await page.getByRole('button',{name:'＋ Добавить упражнение · №5',exact:true}).click();
 await page.getByRole('searchbox',{name:'Найти упражнение',exact:true}).fill('стороны');await page.locator('.st-session-exercise-result[data-exercise-id="'+ids[3]+'"]').click();
 await saved(()=>state.session_exercises.some(e=>e.session_id==='next2'&&e.exercise_id===ids[3]));
 assert(!catalogues[2].includes(ids[3]),'one-off addition never changes the template');
 await select('next2');await page.getByRole('textbox',{name:'Дата тренировки №5',exact:true}).first().click();await page.locator('#st-session-date-text').fill('03.12.2026');await page.getByRole('button',{name:'Сохранить',exact:true}).click();await saved(()=>state.sessions.find(s=>s.session_id==='next2').date==='2026-12-03');
 await page.getByRole('button',{name:'Статистика',exact:true}).click();await page.getByRole('button',{name:'Календарь',exact:true}).click();
 await page.locator('.st-calendar-day').filter({has:page.locator('.st-cal-entry',{hasText:'№5'})}).click();
 await page.locator('.st-user-card[data-session-id="next2"]').click();
 assert.deepEqual(await page.locator('[data-row-exercise]').evaluateAll(rs=>rs.map(r=>r.dataset.rowExercise)),[ids[2],ids[1],ids[3]],'calendar entry uses the saved workout composition');
 await compact(false);assert.equal(await page.locator('.st-journal-date-text').count(),await page.locator('.st-date-cell').count());
 await page.getByRole('button',{name:'Низ',exact:true}).click();
 const preserved=structuredClone({sessions:state.sessions,session_exercises:state.session_exercises,sets:state.sets});
 await select('old2');await compact(false);page.once('dialog',d=>d.accept());await page.getByRole('button',{name:'Удалить тренировку №2',exact:true}).click();await saved(()=>!state.sessions.some(s=>s.session_id==='old2'));
 for(const [field,rows] of Object.entries(preserved))assert.deepEqual(state[field],rows.filter(r=>r.session_id!=='old2'),'whole-workout removal preserves other '+field);
 await page.getByRole('button',{name:'Новая тренировка',exact:true}).click();await saved(()=>state.sessions.some(s=>s.session_number===8));
 await page.getByRole('button',{name:'Новая тренировка',exact:true}).click();await saved(()=>state.sessions.some(s=>s.session_number===9));
 const drafts=state.sessions.filter(s=>s.session_number>=8);
 for(const draft of drafts){assert.deepEqual(state.session_exercises.filter(e=>e.session_id===draft.session_id).map(e=>e.exercise_id),catalogues[2]);assert(state.sets.filter(s=>s.session_id===draft.session_id).every(s=>s.plan_weight===''&&s.fact_weight===''));}
 await page.getByRole('button',{name:'Верх',exact:true}).click();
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
 assert.deepEqual(errors,[]);results.push({width,metrics,writes:writes.length});
 }finally{await browser.close();}
}
await writeFile(out+'/results.json',JSON.stringify(results,null,2));console.log(engine+': template filter and arrangements PASS '+results.length+' widths');
