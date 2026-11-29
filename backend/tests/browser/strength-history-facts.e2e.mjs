import assert from 'node:assert/strict';
import {readFile,mkdir,writeFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
import path from 'node:path';
const engine=process.env.QA_BROWSER||'chromium';
const {[engine]:browserType}=await import(pathToFileURL(path.join(process.env.CODEX_NODE_MODULES,'playwright/index.mjs')).href);
const root=new URL('../../app/static/',import.meta.url),html=await readFile(new URL('apps/strength.html',root),'utf8');
const guides=JSON.parse(await readFile(new URL('../../app/strength_exercise_guides.json',import.meta.url),'utf8'));
const curl='incline-seated-dumbbell-curl',bench='bench-press',removed='reverse-fly',personal='custom-history';
const out=process.env.QA_OUT;assert(out);await mkdir(out,{recursive:true});
const browser=await browserType.launch(),results=[];
function fixture(){
 const sessions=[{session_id:'archive',session_number:1,workout_type:4,date:'2026-10-01'},
  {session_id:'old-composition',session_number:2,workout_type:1,date:'2026-10-02'},
  {session_id:'empty',session_number:3,workout_type:1,date:'2026-10-03'},
  {session_id:'cleared',session_number:4,workout_type:1,date:'2026-10-04'},
  {session_id:'chest-20',session_number:24,workout_type:1,date:'2026-11-20'},
  {session_id:'shared-plan',session_number:25,workout_type:2,date:''},
  {session_id:'back-20',session_number:26,workout_type:2,date:'2026-11-20'},
  {session_id:'chest-27',session_number:27,workout_type:1,date:'2026-11-27'},
  {session_id:'back-27',session_number:28,workout_type:2,date:'2026-11-27'},
  {session_id:'old-plan',session_number:29,workout_type:1,date:''},
  {session_id:'next',session_number:30,workout_type:1,date:''}];
 const session_exercises=[],sets=[];
 function exercise(sid,id,fact,count=3,cleared=false){session_exercises.push({session_id:sid,exercise_id:id,exercise_name:id===personal?'Личное <b>название</b>':guides.find(g=>g.code===id).full_name,sort_order:id===bench?1:2,plan_cleared:cleared});for(let n=1;n<=count;n++)sets.push({session_id:sid,exercise_id:id,set_number:n,role:n===1?'warmup':'work',plan_weight:cleared?'':15,plan_reps:cleared?'':12,fact_weight:fact?15:'',fact_reps:fact?14:'',rpe:fact?8:''});}
 exercise('archive',personal,true);exercise('old-composition',removed,true);exercise('cleared',curl,false,3,true);
 exercise('empty',curl,false);
 sets.filter(set=>set.session_id==='empty').forEach(set=>{set.plan_weight='';set.plan_reps='';});
 exercise('chest-20',bench,true);exercise('back-20',curl,true,5);exercise('chest-27',bench,true);exercise('back-27',curl,true,4);
 exercise('shared-plan',curl,false,2);exercise('old-plan',curl,false,8);exercise('next',bench,false,3);exercise('next',curl,false,6);
 return {version:1,selected_type:1,workout_types:[{workout_type:1,title:'Грудь и плечи',active:true},{workout_type:2,title:'Спина и бицепс',active:true},{workout_type:4,title:'Архив',active:false}],sessions,session_exercises,sets,
 exercise_catalog:[bench,curl,removed].map((id,i)=>{const g=guides.find(g=>g.code===id);return {exercise_id:id,exercise_name:g.full_name,full_name:g.full_name,source:'base',active:i<2,catalog_active:true,sort_order:i+1};})};
}
async function open(width,managed,persist=false){
 const context=await browser.newContext({viewport:{width,height:1000},isMobile:width<700,hasTouch:width<700}),page=await context.newPage(),state=fixture(),writes=[],errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{
  const url=new URL(route.request().url());if(url.hostname!=='127.0.0.1')return route.abort();
  if(url.pathname==='/facts-fixture')return route.fulfill({contentType:'text/html',body:'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{margin:0;background:#f4f4f6}</style><script>window.EdabalansIdentity={source:"native",email:"history@example.test"};window.EdabalansAppContext='+JSON.stringify(managed?{mode:'admin',targetUserId:'fixture',accountUrl:'/lk'}:{accountUrl:'/lk'})+';</script>'+html});
  if(url.pathname==='/api/apps/strength'){
   const data=route.request().method()==='POST'?JSON.parse(route.request().postData()):Object.fromEntries(url.searchParams);
   if(data.action==='getWorkout'){const workout=structuredClone(state);workout.selected_type=Number(data.type)||1;if(data.type==='2')workout.exercise_catalog.forEach(e=>e.active=e.exercise_id===curl);if(data.catalog_only==='1'){workout.sessions=[];workout.session_exercises=[];workout.sets=[];}return route.fulfill({json:{ok:true,version:state.version,user:{user_id:'fixture',email:'history@example.test',can_coach:managed,can_calculate_progression:managed},workout}});}
   if(route.request().method()==='POST'){
    assert.equal(data.action,'saveSession');assert.equal(data.version,state.version);writes.push(structuredClone(data));
    if(persist){
     const {exercises,...session}=structuredClone(data.session),sid=session.session_id;
     state.sessions=state.sessions.filter(s=>s.session_id!==sid);state.sessions.push(session);
     state.session_exercises=state.session_exercises.filter(e=>e.session_id!==sid);
     state.sets=state.sets.filter(s=>s.session_id!==sid);
     for(const {sets,...exercise} of exercises){
      state.session_exercises.push({...exercise,session_id:sid});
      state.sets.push(...sets.map(set=>({...set,session_id:sid,exercise_id:exercise.exercise_id})));
     }
    }
    return route.fulfill({json:{ok:true,version:++state.version,session:data.session}});
   }
   return route.fulfill({json:{ok:true,user:{user_id:'fixture',email:'history@example.test',can_coach:managed}}});
  }
  const file=new URL(url.pathname.replace(/^\/assets\//,''),root);if(!file.href.startsWith(root.href))return route.abort();
  try{return route.fulfill({contentType:({'.css':'text/css','.js':'text/javascript','.mjs':'text/javascript','.woff2':'font/woff2','.svg':'image/svg+xml','.png':'image/png','.webp':'image/webp'})[path.extname(file.pathname)]||'application/octet-stream',body:await readFile(file)});}catch{return route.abort();}
 });
 await page.goto('http://127.0.0.1:8823/facts-fixture');await page.locator('.st-view-toggle').waitFor();await page.evaluate(()=>document.fonts.ready);return {context,page,state,writes,errors};
}
const card=(page,id,number)=>page.locator('article[data-exercise-id="'+id+'"]').filter({has:page.locator('.st-session-number',{hasText:'№'+number})});
const numbers=(page,id)=>page.locator('article[data-exercise-id="'+id+'"] .st-session-number').allTextContents();
try{
 for(const width of [360,430,700,701,768,1440])for(const managed of (width===430||width===1440?[false,true]:[false])){
  const t=await open(width,managed),{page}=t,before=structuredClone(t.state);
  assert.equal(await page.locator('.st-view-toggle').getAttribute('aria-pressed'),'true','packed history is the real initial view');
  assert.deepEqual(await numbers(page,curl),['№25','№26','№28','№29','№30'],'all written plans and facts remain visible across template boundaries; empty/cleared cards do not create gaps');
  assert.equal(await page.locator('article[data-exercise-id="'+removed+'"]').count(),0,'current template determines working rows');
  assert.equal(await card(page,curl,30).locator('.st-grid-set').count(),6,'current plan keeps its own sets');
  assert.equal(await card(page,curl,28).locator('.st-grid-set').count(),4,'fact keeps its own set count');
  assert.deepEqual(t.writes,[],'opening and reading history cannot write data');
  await page.screenshot({path:out+'/'+engine+'-'+width+'-'+managed+'-packed.png'});
  await page.getByRole('button',{name:'Все',exact:true}).click();
  assert.deepEqual(await numbers(page,curl),['№26','№28'],'All contains actual facts, without the pending plan');
  assert.equal(await page.locator('article[data-exercise-id="'+personal+'"] strong').innerText(),'Личное <b>название</b>');assert.equal(await page.locator('article strong b').count(),0,'historical names remain escaped');
  assert.equal(await page.locator('article[data-exercise-id="'+removed+'"]').count(),1,'removed exercise remains accessible through All');
  assert(await page.getByRole('button',{name:'Новая тренировка',exact:true}).isDisabled());
  await page.evaluate(()=>ST.createNextSession());assert.equal(t.writes.length,0,'All cannot create a workout against a hidden template');
  await page.screenshot({path:out+'/'+engine+'-'+width+'-'+managed+'-all.png'});
  await page.getByRole('button',{name:'Грудь и плечи',exact:true}).click();assert.deepEqual(await numbers(page,curl),['№25','№26','№28','№29','№30']);
  await page.locator('.st-view-toggle').click();
  const indexById=Object.fromEntries(t.state.sessions.map((s,i)=>[s.session_id,i]));
  assert.equal(await page.locator('article[data-exercise-id="'+curl+'"][data-session-index="'+indexById['chest-20']+'"]').count(),0);
  assert.equal(await page.locator('article[data-exercise-id="'+curl+'"][data-session-index="'+indexById['chest-27']+'"]').count(),0,'whole view never constructs biceps for chest history');
  assert.equal(await page.locator('article[data-exercise-id="'+removed+'"]').count(),1,'whole view retains an exercise removed from the current template');
  assert.equal(await page.locator('.st-date-cell').count(),t.state.sessions.filter(s=>s.workout_type===1).length,'empty workouts keep their date and delete action');
  await page.screenshot({path:out+'/'+engine+'-'+width+'-'+managed+'-whole.png'});
  await page.getByRole('button',{name:'Выбрать тренировку №29',exact:true}).click();await page.locator('.st-view-toggle').click();
  assert.deepEqual(await numbers(page,curl),['№25','№26','№28','№29','№30'],'selecting an earlier plan does not hide the other written plans');
  await page.locator('.st-view-toggle').click();await page.getByRole('button',{name:'Выбрать тренировку №30',exact:true}).click();await page.locator('.st-view-toggle').click();
  assert.deepEqual(await numbers(page,curl),['№25','№26','№28','№29','№30']);
  const axis=page.locator('[data-axis]');assert(await axis.evaluate(e=>Math.abs(e.scrollWidth-e.clientWidth-e.scrollLeft)<2),'view switch opens the latest history');
  if(width<700&&engine==='chromium'){
   const cdp=await contextCDP(t.context,page),box=await axis.boundingBox(),start=await axis.evaluate(e=>e.scrollLeft),y=Math.min(box.y+70,700);
   await cdp.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x:35,y}]});for(const x of [70,110,160,220,280]){await cdp.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x,y}]});await page.waitForTimeout(20);}await cdp.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});await page.waitForTimeout(100);assert(await axis.evaluate(e=>e.scrollLeft)<start,'horizontal touch swipe reaches previous facts');await cdp.detach();
  }
  await card(page,curl,28).getByRole('button',{name:'Скопировать факт',exact:true}).click();await card(page,curl,30).getByRole('button',{name:'Вставить',exact:true}).click();await page.waitForTimeout(550);
  const pasted=t.writes.at(-1).session;assert.equal(pasted.session_id,'next');assert.equal(pasted.exercises.find(e=>e.exercise_id===curl).sets[0].plan_reps,14,'actual fact from another template copies into the pending plan');
  assert(pasted.exercises.find(e=>e.exercise_id===curl).sets.every(s=>s.fact_weight===''&&s.fact_reps===''),'copying never fills facts');
  const plan=card(page,curl,30).locator('[data-field=planWeight]').first();await plan.fill('17.5');await plan.press('Tab');await page.waitForTimeout(550);
  const saved=t.writes.at(-1).session;assert.equal(saved.session_id,'next');assert.equal(saved.exercises.find(e=>e.exercise_id===curl).sets[0].plan_weight,17.5);assert(!saved.exercises.some(e=>e.exercise_id===removed));
  await card(page,curl,30).locator('.st-clear-exercise-plan').click();await page.waitForTimeout(550);assert.deepEqual(await numbers(page,curl),['№25','№26','№28','№29'],'clearing one pending plan leaves all other written plans visible');
  assert.equal(t.writes.at(-1).session.exercises.find(e=>e.exercise_id===curl).plan_cleared,true);
  await card(page,curl,28).locator('.st-clear-exercise-plan').click();await page.waitForTimeout(550);
  const clearedFact=t.writes.at(-1).session;assert.equal(clearedFact.session_id,'back-27');assert(clearedFact.exercises.find(e=>e.exercise_id===curl).sets.every(set=>set.fact_weight===15&&set.fact_reps===14));
  assert.deepEqual(await numbers(page,curl),['№25','№26','№28','№29'],'clearing a performed plan keeps its actual fact in packed history');
  await page.getByRole('button',{name:'Все',exact:true}).click();assert.deepEqual(await numbers(page,curl),['№26','№28'],'All retains a performed exercise with its plan cleared');

  assert.deepEqual(t.state.sessions,before.sessions);assert.deepEqual(t.state.session_exercises,before.session_exercises);assert.deepEqual(t.state.sets,before.sets,'rendering and template navigation cannot rewrite existing source history');
  assert.deepEqual(t.errors,[]);results.push({width,managed,pass:true});await t.context.close();
 }
 for(const width of [430,1440])for(const managed of [false,true]){
  const t=await open(width,managed,true),{page}=t;
  const saved=()=>page.waitForFunction(()=>document.querySelector('.st-saving')?.textContent.includes('Сохранено'));
  await page.getByRole('button',{name:'Новая тренировка',exact:true}).click();await saved();
  assert.equal(await card(page,curl,31).count(),1,'new empty draft is available for plan entry');
  const first=card(page,curl,31).locator('[data-field=planWeight]').first();
  await first.fill('0');await first.press('Tab');await page.waitForTimeout(550);await saved();
  await page.getByRole('button',{name:'Новая тренировка',exact:true}).click();await saved();
  assert.deepEqual(await numbers(page,curl),['№25','№26','№28','№29','№30','№31','№32'],'a partial zero-weight plan survives adding another empty draft');
  assert.equal(await card(page,bench,31).count(),0,'older untouched empty card cannot create a gap');
  assert.equal(await card(page,bench,32).count(),1,'selected empty card stays editable');
  await page.locator('.st-view-toggle').click();await page.locator('.st-view-toggle').click();
  assert.equal(await card(page,curl,31).count(),1);assert.equal(await card(page,curl,32).count(),1,'view switching retains the new draft');
  const second=card(page,curl,32).locator('[data-field=planReps]').first();
  await second.fill('12');await second.press('Tab');await page.waitForTimeout(550);await saved();
  await page.reload();await page.locator('.st-view-toggle').waitFor();
  assert.deepEqual(await numbers(page,curl),['№25','№26','№28','№29','№30','№31','№32'],'multiple partial plans survive reloading saved state');
  assert.equal(await card(page,curl,31).locator('[data-field=planWeight]').first().inputValue(),'0');
  assert.equal(await card(page,curl,32).locator('[data-field=planReps]').first().inputValue(),'12');
  await card(page,curl,31).locator('.st-clear-exercise-plan').click();await page.waitForTimeout(550);await saved();
  assert.equal(await card(page,curl,31).count(),0,'explicitly cleared older plan disappears');
  assert.equal(await card(page,curl,32).count(),1,'clearing another plan does not hide this plan');
  assert(t.writes.every(w=>w.session.exercises.every(e=>e.sets.every(s=>s.fact_weight===''&&s.fact_reps===''&&s.rpe===''))),'planning never fabricates facts or RPE');
  await page.screenshot({path:out+'/'+engine+'-'+width+'-'+managed+'-multiple-plans.png'});
  assert.deepEqual(t.errors,[]);results.push({width,managed,multiplePlans:true,pass:true});await t.context.close();
 }
 await writeFile(out+'/report.json',JSON.stringify(results,null,2));console.log('PASS: all written plans, cross-template facts, drafts, reload, clearing and touch scrolling');
}finally{await browser.close();}
async function contextCDP(context,page){return context.newCDPSession(page);}
