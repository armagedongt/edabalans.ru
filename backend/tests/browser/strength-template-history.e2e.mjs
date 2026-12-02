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
 const sessions=[['old1',1,1,'2026-11-20'],['old2',2,2,'2026-11-20'],['empty',3,1,'2026-11-25'],['next1',4,1,''],['next2',5,2,'']].map(([session_id,session_number,workout_type,date])=>({session_id,session_number,workout_type,date}));
 const entries=[['old1',0,40,40,5],['old1',1,10,10,3],['old1',3,5,5,4],['old2',1,12,12,2],['empty',0,'','',3],['next1',0,45,'',3],['next1',1,14,'',2],['next2',1,0,'',4],['next2',2,30,'',3]];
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
 await page.addInitScript(()=>localStorage.setItem('edabalans-strength-scale','60'));
 page.setDefaultTimeout(15000);page.on('pageerror',e=>errors.push(e.message));
 const catalogues={1:[ids[0],ids[1]],2:[ids[2],ids[1]]};
 await page.route('**/*',async route=>{
  const u=new URL(route.request().url());if(u.hostname!=='127.0.0.1')return route.abort();
  if(u.pathname==='/training')return route.fulfill({contentType:'text/html',body:'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{margin:0;background:#f5f5f7}</style><script>window.EdabalansIdentity={source:"native",email:"fixture@example.test"};window.EdabalansAppContext={};</script>'+html});
  if(u.pathname==='/api/apps/strength'){
   const data=route.request().method()==='POST'?JSON.parse(route.request().postData()):Object.fromEntries(u.searchParams);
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
 assert.equal(await page.locator('.st-scale-button').isVisible(),false,'built-in scale picker is hidden');
 assert.equal(await page.locator('.st-scale-button').inputValue(),'100','hidden scale does not retain previous60%');
 const wheel=await page.locator('#strength-app').evaluate(e=>{const event=new WheelEvent('wheel',{ctrlKey:true,deltaY:-100,bubbles:true,cancelable:true});e.dispatchEvent(event);return event.defaultPrevented;});assert.equal(wheel,false,'Ctrlwheel remains available to browser zoom');
 const allButton=page.getByRole('button',{name:'Все',exact:true});
 const allInactiveColor=await allButton.evaluate(e=>getComputedStyle(e).backgroundColor);
 assert.notEqual(allInactiveColor,'rgb(255, 255, 255)');assert.notEqual(allInactiveColor,'rgba(0, 0, 0, 0)');
 const row=id=>page.locator('[data-row-exercise="'+id+'"]'),card=(index,id)=>page.locator('article[data-session-index="'+index+'"][data-exercise-id="'+id+'"]');
 assert.deepEqual(await page.locator('[data-row-exercise]').evaluateAll(rs=>rs.map(r=>r.dataset.rowExercise)),ids.slice(0,2));
 assert.equal(await card(2,ids[0]).count(),1,'old saved empty card persists');
 for(const name of ['Верх','Низ']){
  await page.getByRole('button',{name,exact:true}).click();
  assert.equal(await card(3,ids[1]).count(),1);assert.equal(await card(4,ids[1]).count(),1,'both undated future plans visible in both templates');
 }
 await card(3,ids[1]).locator('[data-field="planWeight"]').first().fill('99');await card(3,ids[1]).locator('[data-field="planWeight"]').first().press('Tab');await page.waitForTimeout(650);
 assert.equal(writes.at(-1).session.session_id,'next1');assert.equal(await card(4,ids[1]).locator('[data-field="planWeight"]').first().inputValue(),'0');
 await page.evaluate(id=>ST.clearExercisePlan(id,4),ids[1]);await page.waitForTimeout(650);assert.equal(await card(4,ids[1]).count(),1,'clearing entire plan does not hide an exercise');
 page.once('dialog',d=>d.accept());await card(4,ids[1]).getByRole('button',{name:'Удалить упражнение из тренировки №5',exact:true}).click();await page.waitForTimeout(650);
 assert.equal(await card(4,ids[1]).count(),0);assert.equal(writes.at(-1).session.exercises.length,1);assert(!writes.at(-1).session.deleted);
 await page.locator('[data-placeholder-session="4"][data-exercise-id="'+ids[1]+'"]').getByRole('button').click();await page.waitForTimeout(650);
 assert.equal(await card(4,ids[1]).count(),1);assert(await card(4,ids[1]).locator('[data-field^="plan"]').evaluateAll(fs=>fs.every(f=>f.value==='')));
 await page.reload();await page.locator('[data-axis]').waitFor();assert.equal(await card(4,ids[1]).count(),1,'empty restored card survives reload');
 await page.getByRole('button',{name:'Верх',exact:true}).click();await page.getByRole('button',{name:'Новая тренировка',exact:true}).click();await page.waitForTimeout(300);
 await page.getByRole('button',{name:'Низ',exact:true}).click();await page.getByRole('button',{name:'Новая тренировка',exact:true}).click();await page.waitForTimeout(300);
 assert.deepEqual(state.sessions.slice(-2).map(s=>[s.session_number,s.date]),[[6,''],[7,'']]);
 for(const name of ['Верх','Низ']){await page.getByRole('button',{name,exact:true}).click();assert.equal(await card(5,ids[1]).count(),1);assert.equal(await card(6,ids[1]).count(),1);}
 await page.getByRole('button',{name:'Все',exact:true}).click();await page.locator('.st-date-cell').first().waitFor();
 assert.equal(await page.locator('.st-date-cell').getByRole('button',{name:'Удалить тренировку №7',exact:true}).count(),1,'whole-workout delete remains in All header');
 assert.notEqual(await allButton.evaluate(e=>getComputedStyle(e).backgroundColor),allInactiveColor,'All visibly changes when selected');
 assert.equal(await page.locator('.st-date-cell').count(),7);assert.equal(await row(ids[0]).locator('.st-history-gap').count(),3,'All preserves genuine missing-exercise gaps');
 assert.deepEqual(await page.locator('.st-journal-group').allTextContents(),['Верх','Низ','Вне текущих шаблонов']);
 const sizes={};
 for(const scale of [100,60,150]){
  await page.evaluate(value=>ST.setScale(value),scale);await page.waitForTimeout(100);
  sizes[scale]=await page.evaluate(()=>{const axis=document.querySelector('[data-axis]'),c=document.querySelector('article'),r=c.getBoundingClientRect();return {width:r.width,height:r.height,capacity:axis.getBoundingClientRect().width/r.width,overflow:document.documentElement.scrollWidth>innerWidth};});
  if(scale===100){const expected=await page.locator('#strength-app').evaluate(e=>{const s=getComputedStyle(e);return matchMedia('(max-width:700px)').matches?Math.max(228,e.clientWidth-parseFloat(s.paddingLeft)-parseFloat(s.paddingRight)):228;});assert(Math.abs(sizes[100].width-expected)<1,'card widths stay at the previously agreed desktop/mobile sizes');}
  assert(!sizes[scale].overflow);assert(await page.locator('.st-date-cell').evaluateAll(hs=>hs.every(h=>{const cell=document.querySelector('[data-row-exercise] [data-session-index="'+h.dataset.sessionIndex+'"]');return Math.abs(h.getBoundingClientRect().left-cell.getBoundingClientRect().left)<2;})));
 }
 assert(sizes[60].capacity>sizes[100].capacity*1.6);assert(sizes[60].height<sizes[100].height*.65);
 await page.screenshot({path:out+'/'+engine+'-'+width+'-all.png'});
 await page.evaluate(()=>ST.resetScale());
 const infoMetrics=await page.locator('article .st-modern-tools .st-exercise-info').first().evaluate(e=>{const r=e.getBoundingClientRect();return {width:r.width,height:r.height};});
 const deleteMetrics=await page.locator('article .st-toolbar-delete').first().evaluate(e=>{const r=e.getBoundingClientRect();return {width:r.width,height:r.height};});
 assert.deepEqual(infoMetrics,deleteMetrics,'exercise information matches the neighbouring delete button size');
 const neutralCard=card(5,ids[0]);
 await page.mouse.move(0,0);
 assert.notEqual(await neutralCard.evaluate(e=>getComputedStyle(e).borderColor),'rgb(227, 201, 170)','no permanent reddish exercise frame');
 assert.equal(await neutralCard.evaluate(e=>getComputedStyle(e).outlineStyle),'none','no permanent deletion outline');
 const deleteExercise=neutralCard.getByRole('button',{name:'Удалить упражнение из тренировки №6',exact:true});
 await deleteExercise.hover();assert.equal(await neutralCard.evaluate(e=>getComputedStyle(e).outlineStyle),'solid','hover highlights only deletion target');
 await page.mouse.move(0,0);assert.equal(await neutralCard.evaluate(e=>getComputedStyle(e).outlineStyle),'none');
 await deleteExercise.focus();await page.keyboard.press('Tab');await page.keyboard.press('Shift+Tab');
 assert.equal(await neutralCard.evaluate(e=>getComputedStyle(e).outlineStyle),'solid','keyboard deletion focus highlights its target');
 await page.keyboard.press('Tab');assert.equal(await neutralCard.evaluate(e=>getComputedStyle(e).outlineStyle),'none');
 assert.equal(await page.locator('#st-save-state').evaluate(e=>getComputedStyle(e).fontSize),'14px','save-status text is visibly larger');
 await page.getByRole('button',{name:'Верх',exact:true}).click();await page.getByRole('button',{name:'Управление шаблонами',exact:true}).click();await page.locator('[data-board-list="1"]').waitFor();
 templateDelay=750;
 await page.evaluate(id=>ST.boardAdd(1,id),ids[3]);await page.evaluate(()=>ST.closeModal());await page.locator('.st-template-board').waitFor({state:'detached'});await saved(()=>state.session_exercises.some(e=>e.session_id===state.sessions[5].session_id&&e.exercise_id===ids[3]));
 assert(catalogues[1].includes(ids[3]));
 assert(state.session_exercises.some(e=>e.session_id===state.sessions[5].session_id&&e.exercise_id===ids[3]),'template addition goes to latest pending plan');
 assert(!state.session_exercises.some(e=>e.session_id==='next1'&&e.exercise_id===ids[3]),'earlier pending plan is unchanged');
 await page.getByRole('button',{name:'Добавить упражнение · №7',exact:false}).click();await page.getByRole('searchbox',{name:'Найти упражнение'}).fill('стороны');await page.locator('.st-session-exercise-result[data-exercise-id="'+ids[3]+'"]').click();await page.waitForTimeout(650);
 assert(!catalogues[2].includes(ids[3]),'one-off session addition does not change template');
 assert.equal(await page.locator('[data-strength-send-plan]').count(),1,'only one whole-workout send action');
 assert.equal(await page.locator('article [data-strength-send-plan]').count(),0);
 assert.equal(await page.locator('.st-upcoming-heading,.st-upcoming-exercise-tools').count(),0);
 await page.evaluate(()=>ST.resetScale());
 assert(await page.locator('.st-modern-title strong').evaluateAll(xs=>xs.every(x=>x.scrollWidth<=x.clientWidth+1&&x.scrollHeight<=x.clientHeight+1)),'full exercise titles wrap inside the unchanged card width');
 await page.screenshot({path:out+'/'+engine+'-'+width+'-template.png'});
 // No suitable plan: neither a past undelivered plan nor a completed newer workout may be rewritten.
 state.sessions.filter(s=>s.workout_type===2).forEach(s=>{s.date='2026-11-25';});
 const seventh=state.sessions.find(s=>s.session_number===7);const seventhSet=state.sets.find(s=>s.session_id===seventh.session_id);seventhSet.fact_weight=20;seventhSet.fact_reps=10;
 const preserved=structuredClone({sessions:state.sessions,session_exercises:state.session_exercises,sets:state.sets});
 await page.reload();await page.locator('[data-axis]').waitFor();await page.getByRole('button',{name:'Низ',exact:true}).click();await page.getByRole('button',{name:'Управление шаблонами',exact:true}).click();
 await page.locator('[data-board-list="2"]').waitFor();createdGate=new Promise(resolve=>{releaseCreated=resolve;});
 await page.evaluate(id=>ST.boardAdd(2,id),ids[0]);await page.evaluate(()=>ST.closeModal());await page.locator('.st-template-board').waitFor({state:'detached'});
 assert(await page.getByRole('button',{name:'Новая тренировка',exact:true}).isDisabled(),'manual create waits for automatic new draft to receive its server number');
 await page.evaluate(()=>ST.createNextSession());await saved(()=>writes.some(w=>w.action==='saveSession'&&w.session.session_number===8));
 assert.equal(await page.locator('[data-session-index="8"]').count(),0,'a second draft is not added ahead of the blocked automatic draft');
 releaseCreated();createdGate=null;await saved(()=>state.sessions.length===8);
 const originalSessionIds=new Set(preserved.sessions.map(s=>s.session_id));
 for(const [field,rows] of Object.entries(preserved))assert.deepEqual(state[field].filter(r=>originalSessionIds.has(r.session_id)),rows,'complete existing '+field+' remains unchanged, with no extra exercises or sets');
 await page.getByRole('button',{name:'Новая тренировка',exact:true}).click();await saved(()=>state.sessions.length===9);assert.deepEqual(state.sessions.slice(-2).map(s=>s.session_number),[8,9]);
 state.sessions.splice(1,0,{session_id:'empty-after-cleanup',session_number:10,workout_type:1,date:'2026-11-30'});
 state.session_exercises=state.session_exercises.filter(e=>e.session_id!=='empty');state.sets=state.sets.filter(s=>s.session_id!=='empty');
 await page.reload();await page.locator('[data-axis]').waitFor();await page.getByRole('button',{name:'Все',exact:true}).click();await page.locator('.st-date-cell').first().waitFor();
 assert.equal(await page.locator('.st-date-cell').count(),8,'stored workouts with zero exercises create no empty All columns');
 assert(!await page.locator('.st-date-cell').getByRole('button',{name:'Выбрать тренировку №10',exact:true}).count());
 assert(!await page.locator('.st-date-cell').getByRole('button',{name:'Выбрать тренировку №3',exact:true}).count());
 assert.equal(state.sessions.length,10,'hiding the empty column does not delete the stored workout');
 const deleteTarget=state.sessions.find(s=>s.session_number===7).session_id;
 const beforeWholeDelete=structuredClone({sessions:state.sessions,session_exercises:state.session_exercises,sets:state.sets});
 page.once('dialog',d=>d.accept());await page.locator('.st-date-cell').getByRole('button',{name:'Удалить тренировку №7',exact:true}).click();await saved(()=>state.sessions.length===9);
 assert(!state.sessions.some(s=>s.session_id===deleteTarget),'whole delete targets correct original session index after filtering a preceding empty record');
 for(const [field,rows] of Object.entries(beforeWholeDelete))assert.deepEqual(state[field],rows.filter(r=>r.session_id!==deleteTarget),'whole deletion preserves other '+field);
 // Hiding is metadata-only, persists across reload, and leaves hidden columns editable on the right.
 const beforeHide=structuredClone({sessions:state.sessions,session_exercises:state.session_exercises,sets:state.sets,catalogues});
 const historyColumnsBeforeHide=new Set(state.session_exercises.map(e=>e.session_id)).size;
 await page.getByRole('button',{name:'Верх',exact:true}).click();
 const sendBeforeHide=await page.locator('[data-strength-send-plan]').getAttribute('data-session-index');
 await page.getByRole('button',{name:'Управление шаблонами',exact:true}).click();await page.locator('[data-board-column="1"]').waitFor();
 await page.getByRole('button',{name:'Скрыть шаблон 1',exact:true}).click();await saved(()=>state.workout_types.find(t=>t.workout_type===1).hidden===true);
 await page.getByRole('button',{name:'Отменить изменение шаблонов',exact:true}).click();await saved(()=>state.workout_types.find(t=>t.workout_type===1).hidden!==true);
 assert.equal(writes.filter(w=>w.action==='saveWorkoutTypes').at(-1).workout_types.find(t=>t.workout_type===1).hidden,false,'undo explicitly reveals the template across the API omission-preservation contract');
 await page.evaluate(()=>ST.closeModal());await page.locator('.st-template-board').waitFor({state:'detached'});
 assert.equal(await page.getByRole('button',{name:'Верх',exact:true}).getAttribute('aria-pressed'),'true');
 assert.equal(await page.locator('[data-strength-send-plan]').getAttribute('data-session-index'),sendBeforeHide,'undo restores matching selected workout');
 await page.getByRole('button',{name:'Управление шаблонами',exact:true}).click();await page.locator('[data-board-column="1"]').waitFor();
 await page.getByRole('button',{name:'Скрыть шаблон 1',exact:true}).click();await saved(()=>state.workout_types.find(t=>t.workout_type===1).hidden===true);
 assert.deepEqual(await page.locator('[data-board-column]').evaluateAll(cs=>cs.map(c=>Number(c.dataset.boardColumn))),[2,1],'hidden template is the last editor column');
 assert.equal(await page.locator('[data-board-column="1"]').getAttribute('data-template-hidden'),'true');
 await page.locator('.st-template-board').evaluate(e=>{e.scrollLeft=e.scrollWidth;});await page.screenshot({path:out+'/'+engine+'-'+width+'-hidden-editor.png'});
 await page.evaluate(()=>ST.closeModal());await page.locator('.st-template-board').waitFor({state:'detached'});
 assert.equal(await page.getByRole('button',{name:'Низ',exact:true}).getAttribute('aria-pressed'),'true','hiding selected template chooses remaining visible template');
 await page.getByRole('button',{name:'Управление шаблонами',exact:true}).click();await page.locator('[data-board-column="2"]').waitFor();
 await page.getByRole('button',{name:'Скрыть шаблон 2',exact:true}).click();await saved(()=>state.workout_types.every(t=>t.hidden===true));
 await page.getByRole('button',{name:'Отменить изменение шаблонов',exact:true}).click();await saved(()=>state.workout_types.find(t=>t.workout_type===2).hidden!==true);
 await page.getByRole('button',{name:'Повторить изменение шаблонов',exact:true}).click();await saved(()=>state.workout_types.every(t=>t.hidden===true));
 await page.evaluate(()=>ST.closeModal());await page.locator('.st-template-board').waitFor({state:'detached'});
 assert.equal(await page.locator('.st-types .st-type').count(),1,'All remains usable after hiding every template');
 assert.equal(await page.locator('.st-date-cell').count(),historyColumnsBeforeHide,'hiding templates does not hide workout history');
 await page.reload();await page.locator('[data-axis]').waitFor();assert.equal(await page.locator('.st-types .st-type').count(),1,'hidden state survives reload');
 assert.equal(await page.locator('.st-date-cell').count(),historyColumnsBeforeHide);
 await page.getByRole('button',{name:'Управление шаблонами',exact:true}).click();await page.locator('[data-board-column="2"]').waitFor();
 await page.getByRole('button',{name:'Показать шаблон 2',exact:true}).click();await page.getByRole('button',{name:'Показать шаблон 1',exact:true}).click();await saved(()=>state.workout_types.every(t=>t.hidden===false));
 await page.evaluate(()=>ST.closeModal());await page.locator('.st-template-board').waitFor({state:'detached'});
 assert.deepEqual(await page.locator('.st-types .st-type').allTextContents(),['Все','Верх','Низ']);
 assert.deepEqual({sessions:state.sessions,session_exercises:state.session_exercises,sets:state.sets,catalogues},beforeHide,'hide/reveal changes neither membership nor saved workouts');
 await page.getByRole('button',{name:'Верх',exact:true}).click();
 const send=page.locator('[data-strength-send-plan]');assert.equal(await send.count(),1);
 assert.equal(await send.evaluate(e=>!!e.closest('.st-session-toolbar .st-toolbar-side')),true,'send shares the main toolbar');
 const sendBox=await send.boundingBox(),toolbarBox=await page.locator('.st-session-toolbar').boundingBox();assert(sendBox.y>=toolbarBox.y&&sendBox.y+sendBox.height<=toolbarBox.y+toolbarBox.height+1);
 if(await page.evaluate(()=>matchMedia('(max-width:700px)').matches)){assert.equal(await page.locator('.st-send-workout-label').isVisible(),false);assert.equal(await page.locator('.st-send-workout-icon').isVisible(),true);assert.equal(await page.evaluate(async()=>{const r=await fetch('/intensive/assets/roadmap/telegram-plane.svg');return r.status;}),200);}else{assert.equal(await page.locator('.st-send-workout-label').isVisible(),true);assert(await send.evaluate(e=>e.scrollWidth<=e.clientWidth),'send label fits its button');}
 await page.screenshot({path:out+'/'+engine+'-'+width+'-send-toolbar.png'});
 await page.evaluate(()=>ST.setScale(150));await page.evaluate(()=>{window.scrollTo(0,0);document.querySelector('[data-axis]').scrollLeft=0;});
 const box=await page.locator('[data-axis]').boundingBox();await page.mouse.move(width/2,box.y+75);await page.mouse.wheel(650,0);await page.waitForTimeout(120);
 assert(await page.locator('[data-axis]').evaluate(e=>e.scrollLeft>0),'horizontal scrolling works');
 if(width===360){
  await page.evaluate(()=>ST.resetScale());await page.getByRole('button',{name:'Управление шаблонами',exact:true}).click();await page.locator('[data-board-column="1"]').waitFor();
  await page.evaluate(()=>{ST.addTemplate();ST.addTemplate();});await saved(()=>state.workout_types.length===4);
  for(const id of [2,4]){await page.getByRole('button',{name:'Скрыть шаблон '+id,exact:true}).click();await saved(()=>state.workout_types.find(t=>t.workout_type===id).hidden===true);}
  const boardOrder=()=>page.locator('[data-board-column]').evaluateAll(cs=>cs.map(c=>Number(c.dataset.boardColumn)));
  assert.deepEqual(await boardOrder(),[1,3,2,4],'interleaved hidden templates are grouped on the right');
  await page.locator('[data-board-column="1"]').getByRole('button',{name:'Опустить шаблон',exact:true}).click();await saved(()=>state.workout_types.map(t=>t.workout_type).join()=== '3,2,1,4');
  assert.deepEqual(await boardOrder(),[3,1,2,4],'visible arrow skips intervening hidden template');
  await page.locator('[data-board-column="2"]').getByRole('button',{name:'Опустить шаблон',exact:true}).click();await saved(()=>state.workout_types.map(t=>t.workout_type).join()=== '3,4,1,2');
  assert.deepEqual(await boardOrder(),[3,1,4,2],'hidden arrow only changes hidden group order');
  for(const expected of ['3,2,1,4','1,2,3,4']){await page.getByRole('button',{name:'Отменить изменение шаблонов',exact:true}).click();await saved(()=>state.workout_types.map(t=>t.workout_type).join()===expected);}
  assert.deepEqual(await boardOrder(),[1,3,2,4],'undo restores both group orders');
  await page.evaluate(()=>ST.closeModal());await page.locator('.st-template-board').waitFor({state:'detached'});await page.getByRole('button',{name:'Верх',exact:true}).click();
  const selectedPlanLabel=await page.locator('[data-strength-send-plan]').getAttribute('aria-label');
  await page.getByRole('button',{name:'Управление шаблонами',exact:true}).click();await page.locator('[data-board-column="1"]').waitFor();
  await page.getByRole('button',{name:'Скрыть шаблон 1',exact:true}).click();await saved(()=>state.workout_types.find(t=>t.workout_type===1).hidden===true);
  await page.evaluate(()=>ST.closeModal());await page.locator('.st-template-board').waitFor({state:'detached'});await page.getByRole('button',{name:'Все',exact:true}).click();
  const countBeforeDelete=state.sessions.length;page.once('dialog',d=>d.accept());await page.locator('.st-date-cell').getByRole('button',{name:'Удалить тренировку №1',exact:true}).click();await saved(()=>state.sessions.length===countBeforeDelete-1);
  await page.getByRole('button',{name:'Управление шаблонами',exact:true}).click();await page.locator('[data-board-column="1"]').waitFor();
  await page.getByRole('button',{name:'Отменить изменение шаблонов',exact:true}).click();await saved(()=>state.workout_types.find(t=>t.workout_type===1).hidden===false);
  await page.evaluate(()=>ST.closeModal());await page.locator('.st-template-board').waitFor({state:'detached'});
  assert.equal(await page.getByRole('button',{name:'Верх',exact:true}).getAttribute('aria-pressed'),'true');
  assert.equal(await page.locator('[data-strength-send-plan]').getAttribute('aria-label'),selectedPlanLabel,'undo retains selected workout identity after an earlier workout was deleted');
 }
 assert.deepEqual(errors,[]);results.push({width,sizes,writes:writes.length});
 }finally{await browser.close();}
}
await writeFile(out+'/results.json',JSON.stringify(results,null,2));console.log(engine+': template/history split PASS '+results.length+' widths');
