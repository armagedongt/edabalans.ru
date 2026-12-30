import {cardRequest, recommend, planApplication} from '../fixtures/strength-progression-model.mjs';
import assert from 'node:assert/strict';
import {readFile,mkdir,writeFile} from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
const {chromium}=await import(pathToFileURL(path.join(process.env.CODEX_NODE_MODULES,'playwright/index.mjs')).href);
const staticRoot=new URL('../../app/static/',import.meta.url),html=await readFile(new URL('apps/strength.html',staticRoot),'utf8');
const guides=JSON.parse(await readFile(new URL('../../app/strength_exercise_guides.json',import.meta.url),'utf8'));
const output=process.env.QA_OUT;assert(output);await mkdir(output,{recursive:true});
const browser=await chromium.launch(),evidence=[];
async function enableProgression(page){
 const toggle=page.locator('.st-progression-toggle');
 await toggle.waitFor({state:'attached'});
 if(await toggle.getAttribute('aria-pressed')==='false')await toggle.evaluate(button=>button.click());
}
async function undo(page){
 const button=page.locator('button[aria-label="Отменить действие"]:visible');
 if(!await button.isVisible())await page.locator('.st-journal-mode-mobile summary').click();
 await button.click();
}
try{
for(const width of (process.env.QA_FOCUS==='server'?[390,1440]:[360,430,700,701,768,1440]))for(const role of (['server','repeat'].includes(process.env.QA_FOCUS)?['user','owner','managed']:width===430?['user','owner','managed','deleted','stale-messenger']:['user','owner','managed'])){
 const admin=role!=='user',managed=role==='managed'||role==='deleted'||role==='stale-messenger';
 const page=await browser.newPage({viewport:{width,height:900}}),errors=[],writes=[],calculations=[];page.on('pageerror',error=>errors.push(error.message));
 let linkedPlatform=null,failState=false,deliveryCount=0,linkRequests=0,reads=0,oldRelease;
 const oldGate=new Promise(resolve=>{oldRelease=resolve;});
 let version=1,moduleHold=null,moduleRelease,failModule=false,saveHold=null,saveRelease,failSave=false;const state={sessions:[1,2,3].map(n=>({session_id:'s'+n,session_number:n,workout_type:1,date:'2026-10-'+String(n*7).padStart(2,'0')})),
  workout_types:[{workout_type:1,title:'Верх',sort_order:1,active:true}],
  exercise_catalog:guides.map((g,i)=>({exercise_id:g.code,exercise_name:g.name,short_name:g.short_name,full_name:g.full_name,source:'base',active:i<2,sort_order:i+1,media_url:g.media_url,guide:g.guide,training:g.training})),
  session_exercises:[1,2,3].map(n=>({session_id:'s'+n,exercise_id:'bench-press',exercise_name:'Жим штанги лёжа',sort_order:1})),
  sets:[1,2,3].flatMap(n=>(n===1?[1,2,3,4,5,6]:[1,2,3,4]).map(j=>({session_id:'s'+n,exercise_id:'bench-press',set_number:j,role:j===1?'warmup':'work',plan_weight:n===3?'':j===1?20:60,plan_reps:n===3?'':10,
    fact_weight:n===3?(j===1?25:j===2?999:''):j===1?20:60,fact_reps:n===3?(j===1?20:j===2?8:''):10,rpe:n===3?(j===1?7:j===2?9:''):8})))};
 await page.route('http://127.0.0.1:8828/**',async route=>{
  const url=new URL(route.request().url());
  if(url.pathname==='/strength-progression-local')return route.fulfill({contentType:'text/html; charset=utf-8',body:'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{margin:0;background:#f5f5f7}</style><script>window.EdabalansIdentity={source:"native",email:"synthetic@example.test"};window.EdabalansAppContext='+JSON.stringify(managed?{mode:'admin',targetUserId:'demo',accountUrl:'/lk'}:{accountUrl:'/lk',nativeManager:admin})+';</script>'+html});
  if(url.pathname==='/api/apps/strength'){
   const request=route.request(),data=request.method()==='POST'?JSON.parse(request.postData()):Object.fromEntries(url.searchParams);
   const response={ok:true,version,user:{user_id:'demo',email:'synthetic@example.test',can_coach:admin,can_calculate_progression:admin}};
   if(data.action==='messengerState' && role==='stale-messenger' && ++reads===1){await oldGate;return route.fulfill({json:{ok:false,error:'Ошибка закрытого окна'}});}
   if(data.action==='messengerState')return route.fulfill({json:failState?{ok:false,error:'Проверка недоступна'}:{ok:true,destination:linkedPlatform,recipient:{name:'Клиент Тест',username:'client_fixture',platform_user_id:'123'},require_link:!linkedPlatform,require_preferred:false,linked:{telegram:{linked:linkedPlatform==='telegram'},max:{linked:linkedPlatform==='max'}},bot_links:{telegram:'https://t.me/test_bot',max:'https://max.ru/test_bot'}}});
   if(data.action==='createMessengerLink'){linkRequests++;return route.fulfill({json:{ok:true,deep_link:'https://'+(data.platform==='telegram'?'t.me':'max.ru')+'/test_bot?start=synthetic',expires_at:new Date(Date.now()+900000).toISOString()}});}
   if(data.action==='calculateProgression'){
    calculations.push({version:data.version,storedVersion:version,writes:writes.length});
    if(failModule)return route.abort();
    const sessions=state.sessions.map(day=>({...day,number:day.session_number,exercises:state.session_exercises
      .filter(ex=>ex.session_id===day.session_id).map(ex=>({id:ex.exercise_id,progressionEvidence:ex.progression_evidence,
        sets:state.sets.filter(row=>row.session_id===day.session_id&&row.exercise_id===ex.exercise_id)
          .map(row=>({...row,planWeight:row.plan_weight,planReps:row.plan_reps,factWeight:row.fact_weight,factReps:row.fact_reps}))}))}));
    const request=cardRequest(sessions,sessions.findIndex(day=>day.session_id===data.session_id),data.exercise_id,data.settings);
    const result=recommend(request.input);
    if(moduleHold)await moduleHold;
    return route.fulfill({json:{ok:true,version:data.version,plans:{[data.exercise_id]:{request,result,application:planApplication(request,result)}}}});
   }
   if(data.action==='getWorkout')response.workout={...structuredClone(state),selected_type:1,version};
   if(data.action==='saveSession'){
    if(saveHold)await saveHold;
    if(failSave){failSave=false;return route.fulfill({json:{ok:false,error:'SYNTHETIC_SAVE_ERROR'}});}
    writes.push(structuredClone(data));version++;response.version=version;response.session=data.session;
    state.sets=state.sets.filter(row=>row.session_id!==data.session.session_id);
    if(data.session.deleted)state.sessions=state.sessions.filter(row=>row.session_id!==data.session.session_id);
    for(const ex of (data.session.exercises||[])){
     const stored=state.session_exercises.find(row=>row.session_id===data.session.session_id&&row.exercise_id===ex.exercise_id);
     if(stored)Object.assign(stored,{plan_cleared:ex.plan_cleared,progression_evidence:ex.progression_evidence});
     for(const row of ex.sets)state.sets.push({...row,session_id:data.session.session_id,exercise_id:ex.exercise_id});
    }
   }
   return route.fulfill({json:response});
  }
  if(url.pathname==='/api/apps/strength/send-plan'){deliveryCount++;return route.fulfill({json:{ok:true,platform:linkedPlatform,message_ids:['synthetic']}});}
  if(url.pathname==='/assets/strength-progression-model.mjs')throw new Error('The model must stay on the server');
  const asset=new URL(url.pathname.replace(/^\/assets\//,''),staticRoot);
  if(!asset.href.startsWith(staticRoot.href))return route.abort();
  try{return route.fulfill({contentType:({'.css':'text/css','.js':'text/javascript','.mjs':'text/javascript','.woff2':'font/woff2','.svg':'image/svg+xml','.gif':'image/gif','.png':'image/png'})[path.extname(asset.pathname)]||'application/octet-stream',body:await readFile(asset)});}catch{return route.abort();}
 });
 if(process.env.QA_FOCUS==='repeat'){
  for(const row of state.sets){
   if(row.session_id==='s1'){row.fact_weight=row.role==='warmup'?0:45;row.fact_reps=row.role==='warmup'?12:9;row.rpe=10;}
   if(row.session_id==='s2'){row.plan_weight=180;row.plan_reps=20;row.fact_weight=row.fact_reps=row.rpe='';}
  }
 }
 await page.goto('http://127.0.0.1:8828/strength-progression-local');
 const card=()=>page.locator('article[data-session-index="2"][data-exercise-id="bench-press"]');await card().waitFor();
 if(process.env.QA_FOCUS==='server'){
  if(!admin){
   await page.evaluate(()=>ST.calculateProgression(2,'bench-press'));
   assert.equal(writes.length,0);
   assert.equal(calculations.length,0);
   await page.close();continue;
  }
  if(await page.locator('.st-progression-toggle').first().getAttribute('aria-pressed')==='false')
   await page.evaluate(()=>ST.toggleProgression(document.querySelector('.st-progression-toggle')));
  const trigger=card().locator('.st-progression-trigger');
  const fact=card().locator('[data-field=factWeight]').nth(1);
  const initial=await fact.inputValue();
  const previous=page.locator('article[data-session-index="1"][data-exercise-id="bench-press"] [data-field=factReps]').nth(1);
  await previous.fill('11');
  await previous.dispatchEvent('input');
  await trigger.click();
  await page.waitForFunction(()=>document.querySelector('.st-progression-info')&&!document.body.innerText.includes('Рассчитываю…'));
  await page.waitForTimeout(1000);
  assert.deepEqual(calculations,[{version:2,storedVersion:2,writes:1}]);
  assert.equal(writes.length,2);
  assert.equal(await fact.inputValue(),initial);
  const plan=writes[1].session.exercises[0];
  assert.equal(plan.sets[1].plan_reps,12);
  assert.equal(plan.sets[1].fact_weight,999);
  assert.deepEqual(errors,[]);
  evidence.push({width,role,server:true});await page.close();continue;
 }
 if(process.env.QA_FOCUS==='repeat'){
  if(!admin){await page.evaluate(()=>ST.calculateProgression(2,'bench-press'));assert.equal(writes.length,0);await page.close();continue;}
  for(const view of (admin?['training','exercise']:['training'])){
   if(await page.locator('#strength-app').getAttribute('data-journal-mode')!==view)await page.evaluate(()=>ST.setJournalView(document.querySelector('#strength-app').dataset.journalMode==='exercise'?'training':'exercise',false));
   const before=writes.length;
   await card().getByRole('button',{name:'Рассчитать прогрессию',exact:true}).click();
   await page.waitForFunction(()=>document.querySelector('.st-progression-info')&&!document.body.innerText.includes('Рассчитываю…'));
   await page.waitForTimeout(900);
   assert.equal(await page.getByRole('dialog').count(),0,'a valid repeat does not open a failure dialog');
   assert.equal(writes.length,before+1);
   const rows=writes.at(-1).session.exercises[0].sets;
   assert.equal(rows.length,4);assert.deepEqual(rows.map(r=>[r.plan_weight,r.plan_reps]),[[0,12],[45,9],[45,9],[45,9]]);
   assert.equal(rows[0].role,'warmup');assert.equal(rows[0].fact_weight,25);assert.equal(rows[0].fact_reps,20);assert.equal(rows[1].fact_weight,999);assert.equal(rows[1].rpe,9);
   await card().getByRole('button',{name:'Рассчитать прогрессию',exact:true}).click();await page.waitForTimeout(900);
   assert.equal(writes.length,before+1,'an already matching repeat does not save or add an undo entry');
   assert.equal(await page.getByRole('dialog').count(),0);
   await card().getByRole('button',{name:'Информация о расчёте прогрессии',exact:true}).click();
   await page.getByRole('columnheader',{name:'Сохранено в плане'}).waitFor();
   assert((await page.getByRole('dialog').innerText()).includes('Все рабочие подходы RPE9–10'));
   await page.screenshot({path:path.join(output,`${width}-${role}-${view}-repeat.png`)});
   await page.getByRole('button',{name:'Закрыть',exact:true}).click();
   await undo(page);await page.waitForTimeout(900);
   assert(writes.at(-1).session.exercises[0].sets.every(row=>row.plan_weight===''&&row.plan_reps===''));
  }
  if(role==='owner' && [430,1440].includes(width)){
   await page.evaluate(()=>ST.progressionSetting(2,'bench-press','hold',true));
   await card().getByRole('button',{name:'Рассчитать прогрессию',exact:true}).click();
   const review=page.getByRole('dialog');await review.getByRole('columnheader',{name:'Результат',exact:true}).waitFor();
   await page.waitForTimeout(900);
   assert((await review.innerText()).includes('решение тренера'));
   const held=writes.at(-1).session.exercises[0].sets;
   assert.deepEqual([held[0].plan_weight,held[0].plan_reps],[0,12]);
   assert(held.slice(1).every(row=>row.plan_weight===''&&row.plan_reps===''));
   assert((await review.getByRole('row').nth(2).innerText()).includes('Не записано'));
   await page.getByRole('button',{name:'Закрыть',exact:true}).click();
   await undo(page);await page.waitForTimeout(900);
   state.sets.filter(row=>row.session_id==='s1'&&row.role!=='warmup').forEach(row=>{row.fact_weight=row.fact_reps=row.rpe='';});
   await page.reload();await card().getByRole('button',{name:'Рассчитать прогрессию',exact:true}).click();
   await review.getByRole('columnheader',{name:'Результат',exact:true}).waitFor();await page.waitForTimeout(900);
   assert((await review.getByRole('row').nth(1).innerText()).includes('Сохранено в плане'));
   assert((await review.getByRole('row').nth(2).innerText()).includes('Не записано'));
   assert.equal(await card().locator('[data-field="planReps"]').nth(1).inputValue(),'');
   await page.screenshot({path:path.join(output,`${width}-owner-partial-draft.png`)});
  }
  assert.deepEqual(errors,[]);assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  evidence.push({width,role,repeat:true});await page.close();continue;
 }
 if(role==='user'){
  for(const view of (admin?['training','exercise']:['training'])){
   if(await page.locator('#strength-app').getAttribute('data-journal-mode')!==view)await page.evaluate(()=>ST.setJournalView(document.querySelector('#strength-app').dataset.journalMode==='exercise'?'training':'exercise',false));
   const row=await card().locator('.st-exercise-action-row').boundingBox();
   const add=await card().getByRole('button',{name:'Добавить подход',exact:true}).boundingBox();
   const remove=await card().getByRole('button',{name:'Убрать подход',exact:true}).boundingBox();
   const note=await card().locator('.st-modern-comment').boundingBox();
   assert.equal(note.x,row.x);
   assert(Math.abs(remove.x+remove.width-row.x-row.width)<1,'comment and set controls span the row');
   assert.equal(add.y,remove.y);
   assert(Math.abs(note.y-add.y)<1);
   await card().screenshot({path:path.join(output,`${width}-user-${view}-actions.png`)});
  }
  await page.evaluate(()=>ST.setJournalView(document.querySelector('#strength-app').dataset.journalMode==='exercise'?'training':'exercise',false));
 }
 if(role==='owner'){
  const toggle=page.locator('.st-progression-toggle');
  if(await toggle.getAttribute('aria-pressed')==='false')await toggle.evaluate(button=>button.click());
  await toggle.evaluate(button=>button.click());
  assert.equal(await card().getByRole('button',{name:'Рассчитать прогрессию',exact:true}).isVisible(),false);
  assert(await card().getByRole('button',{name:'Добавить подход',exact:true}).isVisible());
  await page.reload();
  await toggle.waitFor({state:"attached"});
  assert.equal(await toggle.getAttribute('aria-pressed'),'false');
  await toggle.evaluate(button=>button.click());
  await card().getByRole('button',{name:'Рассчитать прогрессию',exact:true}).waitFor();
  for(const view of (admin?['training','exercise']:['training'])){
   if(await page.locator('#strength-app').getAttribute('data-journal-mode')!==view)await page.evaluate(()=>ST.setJournalView(document.querySelector('#strength-app').dataset.journalMode==='exercise'?'training':'exercise',false));
   const sizes=[];
   for(const scale of [50,100,150]){
    await page.evaluate(scale=>ST.setScale(scale),scale);
    const trigger=card().getByRole('button',{name:'Рассчитать прогрессию',exact:true});
    sizes.push(await trigger.evaluate(el=>{const r=el.getBoundingClientRect(),root=el.closest('#strength-app');return {width:r.width,height:r.height,font:parseFloat(getComputedStyle(el).fontSize)*Number(root.style.getPropertyValue('--st-canvas-zoom')||1),clipped:el.scrollWidth>el.clientWidth};}));
    assert.equal(sizes.at(-1).clipped,false,'progression label fits at '+scale+'% in '+view);
    const calculate=await trigger.boundingBox();
    const add=await card().getByRole('button',{name:'Добавить подход',exact:true}).boundingBox();
    const note=await card().locator('.st-modern-comment').boundingBox();
    assert(calculate.y+calculate.height<=add.y&&Math.abs(note.y-add.y)<1,'progression is above comment and set controls');
    await card().screenshot({path:path.join(output,`${width}-scale-${view}-${scale}.png`)});
    await card().locator('.st-exercise-actions').screenshot({path:path.join(output,`${width}-actions-${view}-${scale}.png`)});
   }
   assert(sizes[0].height<sizes[1].height&&sizes[1].height<sizes[2].height,'progression button height follows '+view+' scale');
   assert(sizes[0].font<sizes[1].font&&sizes[1].font<sizes[2].font,'progression label follows '+view+' scale');
     for(const [index,factor] of [[0,.5],[2,1.5]])for(const dimension of ['height','font','width'])assert(Math.abs(sizes[index][dimension]-sizes[1][dimension]*factor)<=Math.max(2,dimension==='width'?sizes[1].width*.01:0),view+' progression '+dimension+' scales once');
  }
  await page.evaluate(()=>ST.setJournalView(document.querySelector('#strength-app').dataset.journalMode==='exercise'?'training':'exercise',false));await page.evaluate(()=>ST.setScale(100));
 }
 if(admin)assert.equal(await page.locator('article[data-session-index="2"][data-exercise-id="'+guides[1].code+'"] .st-progression-trigger:enabled').count(),0,'virtual historical exercise does not offer a silent no-op calculation');

 if(role==='deleted'){
  await enableProgression(page);
  moduleHold=new Promise(resolve=>{moduleRelease=resolve;});
  await card().getByRole('button',{name:'Рассчитать прогрессию',exact:true}).click();
  await page.evaluate(()=>ST.deleteSession(2));
  await page.getByRole('alertdialog',{name:'Удалить тренировку',exact:true}).getByRole('button',{name:'Удалить тренировку',exact:true}).click();
  await page.waitForTimeout(900);moduleRelease();await page.waitForTimeout(400);
  assert.equal(await page.locator('.st-modal-bg').count(),0);
  assert.equal(await page.evaluate(()=>document.body.style.overflow),'');
  assert.equal(await card().count(),0);
  evidence.push({width,role});await page.close();continue;
 }
 if(role==='stale-messenger'){
  linkedPlatform='telegram';await page.evaluate(()=>ST.sendTelegram(0,''));
  while(reads===0)await page.waitForTimeout(10);
  await page.evaluate(()=>ST.closeModal());await page.locator('.st-modal-bg').waitFor({state:'detached'});
  await page.evaluate(()=>ST.sendTelegram(1,''));
  await page.getByRole('button',{name:'Отправить',exact:true}).waitFor();
  oldRelease();await page.waitForTimeout(300);
  assert.equal(await page.getByRole('button',{name:'Отправить',exact:true}).isVisible(),true);
  assert((await page.locator('#st-delivery-messenger').innerText()).includes('Получатель в Telegram: Клиент Тест · @client_fixture'));
  evidence.push({width,role});await page.close();continue;
 }
 await card().getByRole('button',{name:'Информация об упражнении',exact:true}).click();
 const dialog=page.getByRole('dialog');await dialog.waitFor();
 await assert.equal(await dialog.locator('.st-guide-training dd').first().textContent(),'6–15 повторений');
 assert((await dialog.locator('.st-guide-training').innerText()).includes('2,5 кг'));
 assert(await dialog.locator('.st-guide-demo').evaluate(el=>el.nextElementSibling.matches('.st-guide-training')));
 assert.equal(await dialog.locator('.st-guide-training p').count(),0);
 await page.screenshot({path:path.join(output,`${width}-${role}-guide.png`)});
 assert.equal(await dialog.locator('.st-guide-body').evaluate(el=>el.scrollWidth>el.clientWidth),false);
 await dialog.getByRole('button',{name:'Закрыть информацию об упражнении'}).click();
 if(width===430&&!admin){
  for(const [id,expected] of [
   ['plank',['20–45 секунд','5 с']],
   ['incline-dumbbell-press',['6–15 повторений','1 кг']],
   ['assisted-pull-up',['8–15 повторений','Одна ступень уменьшения помощи']],
   ['one-arm-dumbbell-row',['8–15 повторений']]
  ]){
   await page.evaluate(value=>window.ST.openExerciseInfo(value),id);
   await dialog.waitFor();const text=await dialog.locator('.st-guide-training').innerText();
   for(const value of expected)assert(text.includes(value),id+': '+value);
   await page.screenshot({path:path.join(output,`430-user-guide-${id}.png`)});
   await dialog.getByRole('button',{name:'Закрыть информацию об упражнении'}).click();
  }
 }
 if(!admin){
  assert.equal(await page.locator('.st-progression-trigger').count(),0);
  await page.evaluate(()=>{window.ST.calculateProgression(2,'bench-press');window.ST.applyProgression(2,'bench-press');});
  assert.equal(writes.length,0);
 }else{
  await enableProgression(page);
  if(width===430){
   moduleHold=new Promise(resolve=>{moduleRelease=resolve;});
   await card().getByRole('button',{name:'Рассчитать прогрессию',exact:true}).click();
   const input=card().locator('[data-field="planReps"]').nth(1);await input.fill('12');await input.dispatchEvent('input');await input.blur();await page.waitForTimeout(850);
   const before=writes.length;moduleRelease();
   await dialog.getByRole('status').filter({hasText:'данные изменились'}).waitFor();
   assert.equal(await dialog.locator('.st-progression-error').count(),0);
   await page.waitForTimeout(850);assert.equal(writes.length,before,'editing while the module loads prevents automatic overwrite');
   await dialog.locator('.st-modal-close').click();
   await undo(page);await page.waitForTimeout(850);
  }
  for(const view of ['training','exercise']){
   if(view==='exercise')await page.evaluate(()=>ST.setJournalView(document.querySelector('#strength-app').dataset.journalMode==='exercise'?'training':'exercise',false));
   const checkSaveStatus=width===430&&role==='owner'&&view==='training';
   if(checkSaveStatus)saveHold=new Promise(resolve=>{saveRelease=resolve;});
   const control=card().getByRole('button',{name:/Рассчитать прогрессию|Пересчитать прогрессию/});
   const before=writes.length;await control.click();
   await card().locator('.st-progression-info').waitFor();
   if(checkSaveStatus){
    await card().getByRole('button',{name:'Информация о расчёте прогрессии',exact:true}).click();
    await dialog.getByRole('columnheader',{name:'В плане, сохраняется'}).waitFor();
    assert.equal(writes.length,before);
    failSave=true;saveRelease();saveHold=null;
    await dialog.getByRole('columnheader',{name:'В плане, сохранение не подтверждено'}).waitFor();
    await dialog.getByRole('columnheader',{name:'Сохранено в плане'}).waitFor();
    await dialog.locator('.st-modal-close').click();
   }else await page.waitForTimeout(850);
   assert.equal(writes.length,before+1,'one calculation click fills and saves the plan');
   if(width===701&&role==='owner'&&view==='training'){
    await page.evaluate(()=>ST.setScale(150));
    assert.equal(await control.evaluate(el=>{
      const label=document.createRange();
      label.selectNodeContents(el);
      return label.getClientRects().length===1&&el.scrollWidth<=el.clientWidth;
    }),true,'progression text fits on one line with the result info button');
    await card().locator('.st-exercise-actions').screenshot({path:path.join(output,'701-owner-training-result-150.png')});
    await page.evaluate(()=>ST.setScale(100));
   }
   assert.equal(await card().getByRole('button',{name:/Применить в план/}).count(),0);
   const saved=writes.at(-1).session.exercises[0].sets;
   assert.equal(saved[1].plan_reps,11);assert.equal(saved[1].fact_weight,999);assert.equal(saved[1].fact_reps,8);assert.equal(saved[1].rpe,9);assert.equal(saved[0].role,'warmup');
   assert.equal(saved[0].plan_weight,20);assert.equal(saved[0].plan_reps,10);assert.equal(saved[0].fact_weight,25);assert.equal(saved[0].fact_reps,20);assert.equal(saved[0].rpe,7);
   const box=await control.boundingBox(),last=await card().locator('.st-grid-set').last().boundingBox();assert(box.y>=last.y+last.height,'calculation stays below the last set without overlap');
   const noteBox=await card().getByRole('button',{name:'Примечание к упражнению'}).boundingBox(),cardBox=await card().boundingBox();
   assert(noteBox.y>=box.y+box.height && noteBox.y-box.y-box.height<=8,'calculation touches the note area');assert(cardBox.y+cardBox.height-noteBox.y-noteBox.height<=8,'note is at the card bottom');
   await page.screenshot({path:path.join(output,`${width}-${role}-${view}-calculated.png`)});
   if(view==='training'){
    await undo(page);await page.waitForTimeout(850);
    const undone=writes.at(-1).session.exercises[0].sets;
    assert(undone.every(row=>row.plan_weight===''&&row.plan_reps===''),'undo restores the destination plan before calculation');
    assert.equal(undone[1].fact_weight,999);assert.equal(undone[1].fact_reps,8);assert.equal(undone[1].rpe,9);
    assert.equal(await card().locator('[data-field="planReps"]').nth(1).inputValue(),'');
   }else{
    await card().getByRole('button',{name:'Информация о расчёте прогрессии',exact:true}).click();
    assert.equal(await card().locator('.st-progression-details').count(),0,'details do not expand the exercise card');
    const step=dialog.locator('[data-calc-field="load_step"]');await step.fill('0');await dialog.getByRole('button',{name:'Рассчитать прогрессию',exact:true}).click();
    await dialog.getByRole('columnheader',{name:'Сохранено в плане'}).waitFor();
    assert.equal(await dialog.locator('.st-progression-error').count(),0);
    assert((await dialog.locator('.st-progression-result').innerText()).includes('уже рассчитан'));
    assert(await dialog.getByRole('table').isVisible());
    await page.screenshot({path:path.join(output,`${width}-${role}-error.png`)});
    const afterFailure=writes.length;await page.waitForTimeout(850);assert.equal(writes.length,afterFailure);
    await step.fill('2.5');await dialog.getByRole('button',{name:'Рассчитать прогрессию',exact:true}).click();await page.waitForTimeout(850);
    await dialog.locator('.st-modal-close').click();
   }
  }
 }

 if(width===430&&role==='owner'){
  await page.reload();
  await enableProgression(page);
  const control=card().getByRole('button',{name:'Рассчитать прогрессию',exact:true});
  const beforeRepeat=writes.length;
  await control.click();
  await page.waitForTimeout(900);
  assert.equal(await page.getByRole('dialog').count(),0);
  await card().getByRole('button',{name:'Информация о расчёте прогрессии',exact:true}).click();
  await dialog.getByText(/уже рассчитан/).waitFor();
  assert(await dialog.getByRole('columnheader',{name:'Сохранено в плане'}).isVisible());
  assert.equal(writes.length,beforeRepeat);
  await dialog.locator('.st-modal-close').click();
  const clearPlan=card().getByRole('button',{name:'Очистить план упражнения'});
  const clearBox=await clearPlan.boundingBox();
  const setNumber=await card().locator('.st-modern-number').first().boundingBox();
  assert(Math.abs(clearBox.x+clearBox.width/2-setNumber.x-setNumber.width/2)<1,'clear button aligns with set numbers');
  assert(clearBox.y+clearBox.height<=setNumber.y,'clear button sits above the set numbers');
  await clearPlan.click();
  await page.waitForTimeout(850);
  const cleared=writes.at(-1).session.exercises[0];
  assert.equal(cleared.plan_cleared,true);
  assert(cleared.sets.every(row=>row.plan_weight===''&&row.plan_reps===''));
  assert.equal(cleared.sets[1].fact_weight,999);
  assert.equal(cleared.sets[1].rpe,9);
  await undo(page);
  await page.waitForTimeout(850);
  const restored=writes.at(-1).session.exercises[0];
  assert.equal(restored.plan_cleared,false);
  assert.equal(restored.sets[1].plan_reps,11);
  await page.reload();
  assert.equal(await card().locator('[data-field="planReps"]').nth(1).inputValue(),'11');
  const clearable=page.locator('article[data-session-index="0"][data-exercise-id="bench-press"]');
  // Simulate an unperformed older exercise with a plan.
  state.sets.filter(row=>row.session_id==='s1').forEach(row=>{row.fact_weight=row.fact_reps=row.rpe='';row.completed=false;});
  await page.reload();
  if(await page.locator('#strength-app').getAttribute('data-journal-mode')!=='training')await page.evaluate(()=>ST.setJournalView(document.querySelector('#strength-app').dataset.journalMode==='exercise'?'training':'exercise',false));
  await clearable.getByRole('button',{name:'Очистить план упражнения'}).click();
  await page.waitForTimeout(850);
  assert(await clearable.isVisible());
  await clearable.locator('.st-ex-tools, [data-field="planReps"]').first().scrollIntoViewIfNeeded();
  await page.screenshot({path:path.join(output,'430-owner-cleared-training.png')});
  await page.evaluate(()=>ST.setJournalView(document.querySelector('#strength-app').dataset.journalMode==='exercise'?'training':'exercise',false));
  assert.equal(await clearable.count(),1,'a cleared exercise still belongs to the selected template');
  assert.equal(await clearable.locator('[data-field="planReps"]').first().inputValue(),'');
  assert.equal(await clearable.locator('[data-field="planWeight"]').first().inputValue(),'');
  await page.screenshot({path:path.join(output,'430-owner-cleared-exercise.png')});
  state.session_exercises.find(row=>row.session_id==='s3').progression_evidence='';
  const missing=state.sets.find(row=>row.session_id==='s2'&&row.set_number===4);
  missing.fact_reps=missing.plan_reps='';
  for(const row of state.sets.filter(row=>row.session_id==='s3'))row.plan_weight=row.plan_reps='';
  await page.reload();
  await enableProgression(page);
  const before=writes.length;
  await card().getByRole('button',{name:'Рассчитать прогрессию',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('article[data-session-index="2"][data-exercise-id="bench-press"] .st-progression-info'));
  await page.waitForTimeout(850);
  assert.equal(writes.length,before+1,'partial fact writes a useful plan');
  const partialPlan=writes.at(-1).session.exercises[0].sets;
  assert.equal(partialPlan.filter(row=>row.plan_reps===11).length,1);
  assert.equal(partialPlan[3].plan_weight,'','incomplete pair is not written');
  assert.equal(partialPlan[3].plan_reps,'','missing repetition is not invented');
  failModule=true;
  await page.reload();
  await enableProgression(page);
  await card().getByRole('button',{name:'Рассчитать прогрессию',exact:true}).click();
  await dialog.locator('.st-progression-error').getByText(/Не удалось выполнить расчёт/).waitFor();
  await dialog.locator('.st-modal-close').click();
 }

 if(role==='user'){
  await page.evaluate(()=>ST.sendTelegram(0,''));
  await page.getByRole('link',{name:'Подключить Telegram',exact:true}).waitFor();
  assert.equal(await page.getByRole('button',{name:'Отправить',exact:true}).isVisible(),false);
  assert.equal(deliveryCount,0);
  await page.getByRole('button',{name:'Проверить подключение',exact:true}).click();
  await page.getByRole('link',{name:'Подключить Telegram',exact:true}).waitFor();
  assert.equal(linkRequests,2,'checking status preserves valid one-time links instead of invalidating them');
  await page.screenshot({path:path.join(output,`${width}-messenger-unlinked.png`)});
  for(const platform of ['telegram','max']){
   const connected=!!linkedPlatform;
   linkedPlatform=platform;
   if(connected)await page.evaluate(()=>window.dispatchEvent(new Event('focus')));
   else await page.getByRole('button',{name:'Проверить подключение',exact:true}).click();
   await page.locator('#st-delivery-messenger').getByText('Получатель в '+(platform==='telegram'?'Telegram':'MAX'),{exact:false}).waitFor();
   assert((await page.locator('#st-delivery-messenger').innerText()).includes('Клиент Тест · @client_fixture'));
   assert(!(await page.locator('#st-delivery-messenger').innerText()).includes('Бот-отправитель:'));
   assert.equal(await page.getByRole('button',{name:'Отправить',exact:true}).isEnabled(),true);
  }
  await page.screenshot({path:path.join(output,`${width}-messenger-linked.png`)});
  await page.getByRole('button',{name:'Отправить',exact:true}).click();
  await page.waitForFunction(()=>document.body.innerText.includes('отправлен в MAX'));
  assert.equal(deliveryCount,1);
  await page.evaluate(()=>ST.sendTelegram(0,''));
  await page.locator('#st-delivery-messenger').getByText('Получатель в MAX',{exact:false}).waitFor();
  failState=true;await page.evaluate(()=>window.dispatchEvent(new Event('focus')));
  await page.waitForFunction(()=>document.querySelector('#st-delivery-messenger').textContent.includes('Проверка недоступна'));
  assert.equal(await page.getByRole('button',{name:'Отправить',exact:true}).isVisible(),false);
  await page.getByRole('dialog').getByRole('button',{name:'Закрыть',exact:true}).click();
 }
 await card().getByRole('button',{name:'Примечание к упражнению'}).click();
 assert.equal(await page.locator('#st-coach-note-text').evaluate(el=>el.readOnly),!admin);
 assert((await page.locator('.st-note-body textarea:not([readonly])').boundingBox()).height<=82);
 const ownNote=admin?'#st-coach-note-text':'#st-note-text';
 assert.equal(await page.locator('#st-note-text').evaluate(el=>el.readOnly),admin);
 await page.locator(ownNote).fill(Array(8).fill('Комментарий').join('\n'));
 await page.waitForFunction(sel=>document.querySelector(sel).offsetHeight>82,ownNote);
 await page.screenshot({path:path.join(output,`${width}-${role}-comments.png`)});
 await page.getByRole('button',{name:'Закрыть',exact:true}).click();
 if(!['messenger','progression'].includes(process.env.QA_FOCUS)){
 for(const action of [()=>page.evaluate(()=>ST.setJournalView('workouts',false)),()=>page.evaluate(()=>ST.setScale(110)),async()=>{await page.evaluate(()=>ST.openTemplates());await page.getByRole('button',{name:'Готово',exact:true}).click();}]){
  await page.locator('[data-axis]').evaluate(el=>{el.scrollLeft=0;});await action();
  assert(await page.locator('[data-axis]').evaluate(el=>Math.abs(el.scrollWidth-el.clientWidth-el.scrollLeft)<2),'interaction returns to latest workout');
 }
 }
 assert.deepEqual(errors,[]);assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 evidence.push({width,role,writes:writes.length});await page.close();
}
await writeFile(path.join(output,'evidence.json'),JSON.stringify(evidence,null,2));console.log(process.env.QA_FOCUS==='server'?'Strength server request: 2 widths, 3 roles PASS':'Strength controls PASS');
}finally{await browser.close();}
