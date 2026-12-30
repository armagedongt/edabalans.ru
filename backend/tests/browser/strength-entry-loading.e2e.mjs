import assert from 'node:assert/strict';
import {readFile,mkdir,writeFile} from 'node:fs/promises';
import path from 'node:path';
const {[process.env.QA_BROWSER||'chromium']:chromium}=await import(process.env.PLAYWRIGHT_MODULE_URL || 'playwright');
const root=new URL('../../app/static/',import.meta.url),out=process.env.QA_OUT;assert(out);await mkdir(out,{recursive:true});
const standalone=await readFile(new URL('standalone-app.html',root),'utf8');
const fragment=await readFile(new URL('apps/strength.html',root),'utf8'),journalCss=fragment.match(/href="([^"]*strength-journal\.css[^"]*)"/)[1];
const [guide,alternateGuide]=JSON.parse(await readFile(new URL('../../app/strength_exercise_guides.json',import.meta.url),'utf8'));
const browser=await chromium.launch();const results=[];
async function selectJournalMode(page,mode){
 const root=page.locator('#strength-app');
 if(await root.getAttribute('data-journal-mode')===mode)return;
 const tapMode=root.locator('.st-admin-mobile-modes:visible [data-mobile-journal-mode="'+mode+'"]');
 if(await tapMode.count()){
  await tapMode.click();
  assert.equal(await tapMode.getAttribute('aria-pressed'),'true');
  assert.equal(await root.getAttribute('data-journal-mode'),mode);
  return;
 }
 const eye=root.locator('.st-journal-mode-mobile summary');
 if(!(await root.locator('[data-journal-mode-choice="'+mode+'"]:visible').count())&&await eye.isVisible())await eye.click();
 await root.locator('[data-journal-mode-choice="'+mode+'"]:visible').click();
 assert.equal(await root.getAttribute('data-journal-mode'),mode,'the selected journal view must be shown');
 assert(await root.locator('[data-journal-mode-choice="'+mode+'"][aria-pressed=true]').count()>0);
 assert.equal(await root.locator('[data-journal-mode-choice][aria-pressed=true]:not([data-journal-mode-choice="'+mode+'"])').count(),0);
}
async function assertEqualExerciseTools(page){
 const card=page.locator('.st-journal-canvas article').last();
 const tools=await card.locator('.st-modern-tools :is(.st-exercise-info,.st-card-delete)').evaluateAll(buttons=>
  buttons.map(button=>[button.getBoundingClientRect().width,button.getBoundingClientRect().height]));
 assert.deepEqual(tools,[tools[0],tools[0]],'Exercise info and remove buttons have equal bounds');
}
const managedClient='00000000-0000-4000-8000-000000000001';
const cases=[...[360,430,768,1440].flatMap(width=>['direct','cabinet'].map(mode=>[width,mode,''])),...[360,430,768,1440,1919].map(width=>[width,'prefetched','']),...[ 'initial-network','initial-timeout','session-timeout','catalog-failure'].map(failure=>[430,'direct',failure]),[360,'manager',''],[390,'manager',''],[390,'own-manager',''],[768,'manager',''],[1440,'manager',''],[768,'window','']];
for(const [width,mode,failure] of cases){
 const manager=mode==='manager'||mode==='own-manager';
 console.log('Strength entry case:',JSON.stringify({width,mode,failure}));
 const context=await browser.newContext({viewport:{width,height:900},hasTouch:width<=700,isMobile:width<=700,colorScheme:mode==='prefetched'&&width===360?'dark':'light'}),page=await context.newPage();let releaseInitial,releaseCatalog,timeoutIntercepted;
 let failedOnce=false,catalogFailures=1,mixedHistory=false,reloadFailure=false;
 const initialGate=new Promise(r=>{releaseInitial=r;}),catalogGate=new Promise(r=>{releaseCatalog=r;}),timeoutPhase=new Promise(r=>{timeoutIntercepted=r;});const reads=[],errors=[],exerciseMedia=[];
 await page.addInitScript(()=>{
  window.strengthReports=[];
  window.EdabalansBrowserErrors={report(action,error,context){
   window.strengthReports.push({action,surface:context.surface,status:error?.status,timeout:error?.timeout===true,noResponse:error?.noResponse===true});
  }};
 });
 page.on('pageerror',e=>errors.push(e.message));
 page.on('request',request=>{if(new URL(request.url()).pathname.startsWith('/assets/strength-exercises/'))exerciseMedia.push(request.url());});
 await page.route('**/*',async route=>{
  const u=new URL(route.request().url());if(u.hostname!=='127.0.0.1')return route.abort();
  if(['/training','/lk'].includes(u.pathname)){
   const shell=mode==='prefetched'?standalone.replace('</head>','<link rel="stylesheet" href="'+journalCss+'"></head>'):standalone;
   const body=mode!=='cabinet'?shell.replaceAll('{{APP_CODE}}','strength').replaceAll('{{APP_TITLE}}','Силовые тренировки').replaceAll('{{APP_FAVICON}}','/assets/strength-favicon.svg').replace('{{PWA_HEAD}}','<meta name="color-scheme" content="only light">'):'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><div data-edabalans-app="account" data-edabalans-manual="true"><div data-edabalans-app="strength" data-edabalans-manual="true"></div></div><script src="/embed.js" data-edabalans-loader-only="true"></script><script>window.EdabalansIdentity={source:"native",email:"example@example.test"};window.EdabalansEmbed.load(document.querySelector(\'[data-edabalans-app="strength"]\'));</script>';
   return route.fulfill({contentType:'text/html',body});
  }
  if(u.pathname==='/api/account-auth/session'){if(failure==='session-timeout'&&!failedOnce){failedOnce=true;timeoutIntercepted();return;}return route.fulfill({json:{authenticated:true,email:'example@example.test'}});}
  if(u.pathname==='/api/apps/manager/context'&&manager)return route.fulfill({json:{
   ok:true,can_manage:true,selected:mode==='manager'?{user_id:managedClient,email:'client.long.address@example.test'}:null,
   actor:{user_id:'owner',email:'owner@example.test'},applications:[],
  }});
  if(u.pathname==='/api/apps/strength'){
   assert.equal(route.request().method(),'GET','entry performs no writes');const action=u.searchParams.get('action');reads.push(Object.fromEntries(u.searchParams));
   const user={user_id:'fixture',email:'example@example.test',can_coach:manager,can_calculate_progression:manager};
   if(action==='openUser')return route.fulfill({json:{ok:true,user}});
   if(action==='getWorkoutEnergy')return route.fulfill({json:{ok:true,version:1,
    rules:{categories:{light:{seconds:2.5,rest:120,met_points:0}},setup:5,transition:120,preparation:60,finish:60,
     warmup_rest:60,warmup_weight:.5,warmup_work_rpe:8,slowdown:{},met_base:5,recovery_percent:10,rounding_kcal:5},
    basal_profile:{gender:'Мужчина',weight:75,height:180,age:40,fat_percent:20}
   }});
   if(reloadFailure&&u.searchParams.has('initial'))return route.fulfill({status:503,json:{ok:false,error:'Временно недоступно'}});
   if(u.searchParams.has('catalog_only')){if(failure==='catalog-failure'&&catalogFailures>0){catalogFailures--;failedOnce=true;return route.fulfill({status:503,json:{ok:false,error:'Временно не удалось загрузить каталог'}});}await catalogGate;}else{if((failure==='initial-network'||failure==='initial-timeout')&&!failedOnce){failedOnce=true;if(failure==='initial-network')return route.abort('failed');timeoutIntercepted();return;}await initialGate;}
   const type=u.searchParams.has('initial')?2:Number(u.searchParams.get('type'));
   if(mode==='prefetched'||mode==='window'){
    const history=Array.from({length:mode==='window'?72:12},(_,i)=>({session_id:'scale-'+i,session_number:i+1,workout_type:2,date:mode==='window'?new Date(Date.UTC(2026,7,1+i)).toISOString().slice(0,10):'2026-10-'+String(i+1).padStart(2,'0')}));
    const workout={selected_type:type,version:1,workout_types:[{workout_type:1,title:manager?'Длинное название шаблона':'Верх',active:true},{workout_type:2,title:'Низ',active:true}],exercise_catalog:[{exercise_id:guide.code,exercise_name:guide.full_name,source:'base',active:true,sort_order:1,energy_category:'light',energy_unit:'reps'}],sessions:u.searchParams.has('catalog_only')?[]:history,session_exercises:history.map(session=>({session_id:session.session_id,exercise_id:guide.code,exercise_name:guide.full_name,sort_order:1})),sets:history.flatMap((session,i)=>Array.from({length:4},(_,n)=>({session_id:session.session_id,exercise_id:guide.code,set_number:n+1,plan_weight:i===0?100.25:60,plan_reps:i===0?100:10,fact_weight:i<11?(i===0?100.25:60):'',fact_reps:i<11?(i===0?100:10):'',rpe:i<11?8:''})))};
    if(mode==='window'&&mixedHistory){
     history.splice(47);
     history.slice(0,23).forEach(session=>session.workout_type=1);
     workout.session_exercises=workout.session_exercises.slice(0,47);
     workout.sets=workout.sets.slice(0,47*4);
    }else if(mixedHistory){
     history[0].date='2026-12-09';
     history[10].date='2026-12-10';
     history[10].workout_type=1;
     workout.exercise_catalog.push({exercise_id:alternateGuide.code,exercise_name:alternateGuide.name,source:'base',active:true,sort_order:2,energy_category:'light',energy_unit:'reps'});
     workout.workout_types.push(...Array.from({length:8},(_,index)=>({workout_type:index+3,title:'Длинное название шаблона '+index,active:true})));
     const sparseIds=new Set(history.filter((_,index)=>index%3===1).map(session=>session.session_id));
     for(const row of [...workout.session_exercises,...workout.sets]){
      if(sparseIds.has(row.session_id)){row.exercise_id=alternateGuide.code;row.exercise_name=alternateGuide.name;}
     }
    }
    return route.fulfill({json:{ok:true,user,workout}});
   }
   return route.fulfill({json:{ok:true,user,workout:{selected_type:type,version:1,workout_types:[{workout_type:1,title:manager?'Длинное название шаблона':'Верх',active:true},{workout_type:2,title:'Низ',active:true}],exercise_catalog:[{exercise_id:guide.code,exercise_name:guide.name,short_name:guide.short_name,source:'base',active:true,sort_order:1,guide:guide.guide,media_url:guide.media_url}],sessions:u.searchParams.has('catalog_only')?[]:[{session_id:'last',session_number:7,workout_type:2,date:'2026-10-21'}],session_exercises:[{session_id:'last',exercise_id:guide.code,exercise_name:guide.name,note:'Текст клиента',coach_note:'Ответ тренера',sort_order:1}],sets:[{session_id:'last',exercise_id:guide.code,set_number:1,plan_weight:60,plan_reps:10}]}}});
  }
  const pathname=u.pathname.replace(/^\/(assets\/)?/,'');const asset=new URL(pathname==='brain-logo.png'?'homepage-preview/favicon-no-outline.png':pathname,root);if(!asset.href.startsWith(root.href))return route.abort();
  try{
   const body=pathname==='apps/strength.html'&&(mode==='prefetched'||mode==='window')
    ? '<script>window.EdabalansAppContext.nativeManager=true;</script>'+fragment
    : await readFile(asset);
   return route.fulfill({contentType:({'.css':'text/css','.js':'text/javascript','.mjs':'text/javascript','.html':'text/html','.png':'image/png','.svg':'image/svg+xml','.woff2':'font/woff2'})[path.extname(pathname)]||'application/octet-stream',body});
  }catch{return route.abort();}
 });
 if(failure.includes('timeout'))await page.clock.install();
 if(mode==='prefetched'&&width===360&&(process.env.QA_BROWSER||'chromium')==='chromium'){
  const dark=await context.newCDPSession(page);await dark.send('Emulation.setAutoDarkModeOverride',{enabled:true});
 }
 await page.goto('http://127.0.0.1:8823'+(mode==='cabinet'?'/lk':'/training')+(mode==='manager'?'?app_user='+managedClient:mode==='window'?'?journal_window=1':''));await page.waitForFunction(()=>document.querySelector('[aria-busy=true]'));
 if(failure&&failure!=='catalog-failure'){
  if(failure.includes('timeout')){
   // The visible loader can precede this request on a slow runner.
   let timer;try{await Promise.race([timeoutPhase,new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error('Simulated timeout request did not start: '+failure)),30000);})]);}finally{clearTimeout(timer);}
   await page.clock.fastForward(15001);
  }
  await page.locator('.ed-loading-retry').waitFor();
  assert((await page.locator('.ed-loading-error').textContent()).length>0);
  releaseInitial();await page.locator('.ed-loading-retry').click();
 }
 if(!failure||failure==='catalog-failure'){
 assert.equal(await page.locator('.ed-loading-screen').count(),1);
 assert(await page.locator('.ed-loading-screen').isVisible());
 assert.equal(await page.locator('.ed-loading-dots i').count(),3);
 assert.equal(await page.locator('#strength-app').evaluate(el=>getComputedStyle(el).visibility),'hidden');
 assert.equal(await page.locator('.standalone-loading').count(),0);
 if(width===430&&!failure)await page.screenshot({path:`${out}/${mode}-shared-loader.png`});
 }
 releaseInitial();
 if(mode==='window'){
  releaseCatalog();
  const axis=page.locator('[data-axis]');
  const cards=axis.locator('article');
  const dates=axis.locator('.st-date-track [data-workout-header]');
  const oldest=axis.locator('article[data-session-index="0"] [data-field="planWeight"]').first();
  const width=()=>axis.evaluate(node=>node.scrollWidth);
  await cards.first().waitFor();
  assert.equal(await dates.count(),72,'every date is available before its card mounts');
  assert.equal(await dates.last().locator('.st-journal-date-text').inputValue(),'11 окт / Вс');
  assert.equal(await dates.last().locator('.st-workout-number-label').evaluate(el=>getComputedStyle(el).color),'rgb(0, 0, 0)');
  assert(await cards.count()<await dates.count(),'the full journal has not been built');
  assert.equal(await oldest.count(),0,'distant exercise is deferred');
  const initialWidth=await width();
  const readsBeforeScroll=reads.length;
  await page.locator('.st-history-bottom-bar').evaluate(node=>{node.scrollLeft=0;});
  await oldest.waitFor();
  assert.equal(Number((await oldest.inputValue()).replace(',','.')),100.25);
  assert.equal(await width(),initialWidth,'loading old cards keeps the horizontal extent');
  assert.equal(await axis.evaluate(node=>node.scrollLeft),0,'loading old cards keeps the scroll position');
  assert.equal(reads.length,readsBeforeScroll,'scrolling does not request strength data');
  await page.goto('http://127.0.0.1:8823/training');
  await cards.first().waitFor();
  assert(await cards.count()<await dates.count(),'long history uses the window by default');
  assert.equal(await width(),initialWidth);
  await page.goto('http://127.0.0.1:8823/training?journal_window=0');
  await cards.last().waitFor();
  assert.equal(await cards.count(),72,'the explicit switch restores the full render');
  assert.equal(await width(),initialWidth,'both modes reserve the same horizontal space');
  mixedHistory=true;
  await page.goto('http://127.0.0.1:8823/training');
  await cards.first().waitFor();
  assert.equal(await dates.count(),24);
  assert(await cards.count()<24,'the selected template uses progressive rendering at 24 workouts');
  await page.locator('.st-template-select > summary').click();
  await page.locator('.st-template-options').getByRole('button',{name:'Верх',exact:true}).click();
  await page.waitForFunction(()=>document.querySelectorAll('.st-date-track [data-workout-header]').length===23);
  assert.equal(await cards.count(),23,'all 23 workouts of the shorter template render immediately');
  await selectJournalMode(page,'workouts');
  assert.equal(await dates.count(),47);
  assert(await cards.count()<47,'the combined view checks its own length');
  await page.route('**/api/apps/strength**',async route=>{
   if(route.request().method()!=='POST')return route.fallback();
   const {session}=route.request().postDataJSON();
   return route.fulfill({json:{ok:true,version:2,session}});
  });
  const field=(index,name)=>axis.locator('article[data-session-index="'+index+'"] [data-field="'+name+'"]').first();
  await axis.evaluate(node=>{node.scrollLeft=0;});
  const fact=field(11,'factWeight');
  await fact.waitFor();
  assert.equal(await field(30,'planWeight').count(),0,'the distant card is still deferred');
  await fact.fill('50');
  await fact.press('Tab');
  assert(await field(12,'planWeight').evaluate(input=>input.classList.contains('plan-up')));
  await axis.locator('[data-journal-slot][data-session-index="30"]').scrollIntoViewIfNeeded();
  await field(30,'planWeight').waitFor({timeout:5000});
  assert(await field(30,'planWeight').evaluate(input=>input.classList.contains('plan-up')),
   'a deferred plan compares against the newly entered previous fact');
  assert.deepEqual(errors,[]);
  await context.close();
  continue;
 }
 try{
  await page.locator('.st-session-toolbar :is(.st-mode-tool,.st-journal-mode-mobile summary):visible').first().waitFor();
  await page.locator('.st-journal-canvas').waitFor({state:'attached'});
  assert.equal(await page.locator('#strength-app [role=dialog]').count(),0,'the journal opens without a start dialog');
  assert(!reads.some(r=>r.catalog_only==='1'),'opening the journal does not fetch another template catalogue');
  const toolbar=page.locator('.st-session-toolbar');
  assert.deepEqual(exerciseMedia,[],'opening the journal does not download exercise demonstrations');
  if(manager&&width<=700){
   const account=page.locator('.st-journal-account .ed-client-button');
   await account.waitFor();
   const client=await account.boundingBox(),navigation=await toolbar.boundingBox();
   const dates=await page.locator('.st-date-viewport').boundingBox();
   assert(navigation.x+navigation.width<=width&&client.x+client.width<=width);
   assert(client.y+client.height<=navigation.y+1&&navigation.y+navigation.height<dates.y);
   const compact=await page.locator('.st-journal-account [data-mobile-journal-mode="workouts"]').boundingBox();
   assert(Math.abs(client.x-navigation.x)<8&&Math.abs(compact.x+compact.width-navigation.x-navigation.width)<12);
   assert(client.x+client.width<=compact.x&&Math.abs(client.y-compact.y)<8);
   await page.screenshot({path:out+'/manager-mobile.png'});
  }
  assert(await toolbar.locator('.st-journal-mode-mobile summary').isVisible());
  if(width>700){
   assert.equal(await toolbar.locator('[data-journal-mode-choice]:visible').count(),(mode==='prefetched'||manager)?3:2);
   const play=toolbar.locator('.st-guided-entry');
   const box=await play.boundingBox();
   assert(box.height>=33&&box.height===box.width);
   assert.equal(await play.locator('span').isVisible(),false);
   assert.equal(await toolbar.locator('.st-template-select > summary:visible').count(),1);
   assert.equal(await toolbar.locator('.st-types').count(),0);
   assert.equal(await toolbar.locator('.st-desktop-zoom button:visible').count(),2);
   assert(await toolbar.evaluate(node=>node.scrollWidth<=node.clientWidth+1),'desktop controls fit the available toolbar');
   if(manager){
    const calc=toolbar.locator('.st-progression-toggle');
    assert(await calc.isVisible());
    await calc.click();
    assert.equal(await calc.getAttribute('aria-pressed'),'true');
    assert.equal(await calc.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(255, 220, 173)');
    await calc.click();
    assert((await toolbar.locator('.st-top-email').boundingBox()).width<=208);
    await toolbar.locator('.st-template-select > summary').click();
    await page.screenshot({path:out+'/admin-picker-'+width+'.png',clip:{x:0,y:0,width,height:250}});
    await toolbar.locator('.st-template-select > summary').click();
   }
   await toolbar.screenshot({path:out+'/header-'+mode+'-'+width+'.png'});
  }
  if(mode==='prefetched'){
   assert.equal(await page.locator('.st-date-track .st-journal-date-text').last().inputValue(),'12 окт / Пн');
   await selectJournalMode(page,'workouts');
   await page.waitForFunction(()=>['[data-axis="workouts"]','.st-history-bottom-bar'].every(selector=>{
    const node=document.querySelector(selector);
    return node&&Math.abs(node.scrollWidth-node.clientWidth-node.scrollLeft)<2;
   }));
   const days=page.locator('.st-date-cell [data-workout-id]');
   assert.deepEqual(await days.evaluateAll(nodes=>nodes.map(node=>node.dataset.workoutId)),
    Array.from({length:12},(_,i)=>'scale-'+i),'Workouts and unfinished plans run oldest to newest');
   assert.deepEqual(
    await page.locator('.st-workout-stack > article:first-child').evaluateAll(cards=>cards.map(card=>card.dataset.sessionIndex)),
    await days.evaluateAll(nodes=>nodes.map(node=>node.closest('.st-date-cell').dataset.sessionIndex)),
    'Exercise columns match the order of the shared date strip'
   );
   await assertEqualExerciseTools(page);
   if(width===360||width===1440){
    const cards=page.locator('.st-workout-stack > article:first-child');
    const source=cards.nth(-2),target=cards.last();
    const plan=source.locator('.st-plan-label button'),fact=source.locator('.st-fact-label button');
    const offer=target.getByRole('button',{name:'Вставить',exact:true});
    const canvas=await page.locator('.st-journal-canvas').elementHandle();
    for(const [active,idle] of [[plan,fact],[fact,plan]]){
     await active.click();
     assert.equal(await active.getAttribute('aria-pressed'),'true');
     assert.equal(await idle.getAttribute('aria-pressed'),'false');
     assert.equal(await active.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(255, 237, 187)');
     assert(await plan.evaluate(el=>!el.parentElement.title||el.title.includes(el.parentElement.title)));
     assert(await offer.isVisible());
     assert.equal(await offer.evaluate(el=>el.scrollWidth<=el.clientWidth+1),true);
     assert(await canvas.evaluate(node=>node.isConnected));
    }
    await fact.click();
    assert.equal(await offer.count(),0);
    assert.equal(await fact.getAttribute('aria-pressed'),'false');
   }
   await days.first().locator('.st-workout-calories').waitFor({state:'attached'});
   if([360,1440].includes(width))await page.screenshot({path:out+'/workouts-newest-right-'+width+'.png'});
  }
  await selectJournalMode(page,'training');await page.locator('.st-history-row').waitFor();
 }
 catch(error){
  const snapshot=await page.evaluate(()=>({body:document.body.innerText.slice(0,1500),visibility:document.querySelector('#strength-app')?getComputedStyle(document.querySelector('#strength-app')).visibility:null})).catch(()=>null);
  console.error('Strength entry readiness failure:',JSON.stringify({width,mode,failure,errors,reads,snapshot}));throw error;
 }
 await page.locator('.ed-loading-screen').waitFor({state:'detached'});
 assert.equal(await page.locator('.st-template-select summary:visible').textContent(),'Низ');assert(await page.locator('[data-field=planWeight]').first().isVisible());
 assert.equal(reads.filter(r=>r.initial==='1').length,(failure==='initial-network'||failure==='initial-timeout')?2:1);assert.equal(reads.filter(r=>r.type==='2'&&!r.initial).length,0);
 assert.equal(await page.locator('#strength-app').evaluate(el=>getComputedStyle(el).visibility),'visible');
 if(failure==='catalog-failure'){
  await page.locator('.st-template-select summary').click();
  await page.locator('.st-template-options').getByRole('button',{name:'Верх',exact:true}).click();
  await page.getByRole('button',{name:'Повторить',exact:true}).click();
 }
 releaseCatalog();await page.waitForTimeout(80);
 if(failure==='catalog-failure'){
  await page.locator('.st-template-loading').waitFor({state:'detached'});
  assert.deepEqual(await page.evaluate(()=>window.strengthReports.filter(item=>item.action==='app-load')),[{action:'app-load',surface:'strength',status:503,timeout:false,noResponse:false}]);
 }else{
  assert.equal(await page.evaluate(()=>window.strengthReports.filter(item=>item.action==='app-load').length),0);
 }
 if(!failure&&((mode==='manager'&&width===1440)||(mode==='direct'&&width===360))){
  await page.emulateMedia({reducedMotion:'no-preference'});
  const canvas=await page.locator('.st-journal-canvas').elementHandle();
  const opener=page.locator('article .st-modern-comment').first();
  const readNote=async()=>{
   const inputs=page.locator('.st-note-modal textarea');
   await inputs.first().waitFor();
   assert.deepEqual(await inputs.evaluateAll(nodes=>nodes.map(n=>[n.value,n.readOnly])),
    manager?[['Текст клиента',true],['Ответ тренера',false]]:[['Ответ тренера',true],['Текст клиента',false]]);
   assert((await inputs.first().boundingBox()).y<(await inputs.last().boundingBox()).y);
   const backgrounds=()=>inputs.evaluateAll(nodes=>nodes.map(el=>getComputedStyle(el).backgroundColor));
   const initial=await backgrounds();
   assert(initial.every(color=>color!=='rgb(255, 255, 255)'));
   assert.notEqual(initial[0],initial[1]);
   await inputs.last().fill('  ');
   await page.waitForFunction(()=>!document.querySelector('.st-note-body textarea:not([readonly])').hasAttribute('data-filled'));
   assert.deepEqual(await backgrounds(),[initial[0],'rgb(255, 255, 255)']);
   const h=(await inputs.last().boundingBox()).height;
   await inputs.last().fill('Строка\n'.repeat(7));
   await page.waitForFunction(old=>document.querySelector('.st-note-modal textarea:not([readonly])').offsetHeight>old,h);
   assert.deepEqual(await backgrounds(),initial);
  };
  await opener.click();await readNote();
  // Inspect the exit frame while the journal is still dimmed.
  await page.evaluate(()=>{
   const root=document.querySelector('#strength-app');
   const observer=new MutationObserver(()=>{
    const layer=root.querySelector('.st-motion-host > .st-note-overlay');
    if(!layer)return;
    observer.disconnect();
    const host=layer.parentElement;
    const fade=host.getAnimations({subtree:true}).find(a=>a.effect.getKeyframes().some(k=>k.opacity==='0'));
    if(!fade)return;
    fade.currentTime=fade.effect.getTiming().duration/2;
    // Temporarily allow hit testing to check the paint order.
    host.inert=false;
    layer.style.setProperty('pointer-events','auto','important');
    window.noteExitFrame=['.st-session-toolbar','.st-journal-canvas .st-modern-number'].map(selector=>{
     const r=root.querySelector(selector).getBoundingClientRect();
     return layer.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2));
    });
    host.inert=true;
    layer.style.setProperty('pointer-events','none');
   });
   observer.observe(root,{childList:true});
  });
  await page.getByRole('button',{name:'Закрыть окно примечания'}).click();
  await page.locator('#st-note-title').waitFor({state:'detached'});
  assert.deepEqual(await page.evaluate(()=>window.noteExitFrame),[true,true],
   'the fading note must stay above both the toolbar and the set numbers');
  assert(await canvas.evaluate(node=>node.isConnected),'closing a note must preserve the whole journal');
  await opener.click();await readNote();
  await page.goBack();
  await page.locator('#st-note-title').waitFor({state:'detached'});
  assert(await canvas.evaluate(node=>node.isConnected),'browser Back must preserve the journal');
  await page.route('**/api/apps/strength**',route=>{
   if(route.request().method()!=='POST')return route.fallback();
   return route.fulfill({json:{ok:true,version:2,session:route.request().postDataJSON().session}});
  });
  await opener.click();
  const reply=page.locator('.st-note-modal textarea:not([readonly])');
  await reply.fill('Новый ответ');
  const sent=page.waitForRequest(r=>r.method()==='POST'&&r.url().includes('/api/apps/strength'));
  await page.locator('.st-note-modal').getByRole('button',{name:'Сохранить',exact:true}).click();
  const row=(await sent).postDataJSON().session.exercises[0];
  assert.equal(row.note,manager?'Текст клиента':'Новый ответ');
  assert.equal(row.coach_note,manager?'Новый ответ':'Ответ тренера');
  assert(await canvas.evaluate(node=>node.isConnected),'saving a note must preserve the journal');
  assert((await opener.textContent()).includes('Новый ответ'));
 }
 if(mode==='prefetched'){
  let mobileLayout=null;
  if(width===360){
   const button=page.locator('.st-admin-mobile-modes [data-mobile-journal-mode="exercise"]');
   await button.press('Enter');
   assert(await button.evaluate(element=>document.activeElement===element),
    'Changing the view keeps focus on its upper-row button');
   await page.addStyleTag({content:'html{color-scheme:dark}'});
   assert.equal(await page.locator('html').evaluate(e=>getComputedStyle(e).colorScheme),'dark','host theme stays independent');
   assert(await page.locator('#strength-app').evaluate(e=>{const s=getComputedStyle(e);return s.colorScheme.includes('light')&&!s.colorScheme.includes('dark');}),'workouts explicitly stay light in a dark host');
  }
  for(const view of ['exercise','training']){
   await selectJournalMode(page,view);
   await assertEqualExerciseTools(page);
   if(view==='exercise')assert.equal(await page.locator('.st-date-viewport').count(),0);
   const metrics={};
   for(const scale of [100,60,50]){
    await page.evaluate(value=>ST.setScale(value),scale);await page.waitForTimeout(100);
    metrics[scale]=await page.locator('#strength-app').evaluate(root=>{const box=root.getBoundingClientRect(),parent=root.parentElement.getBoundingClientRect(),axis=root.querySelector('[data-axis]'),frame=axis.getBoundingClientRect(),cards=[...axis.querySelectorAll('article')],card=cards.at(-1).getBoundingClientRect();return {width:box.width,left:box.left,parentWidth:parent.width,parentLeft:parent.left,cardWidth:card.width,cardHeight:card.height,capacity:frame.width/card.width,intersections:cards.map(c=>{const r=c.getBoundingClientRect();return Math.max(0,Math.min(r.right,frame.right)-Math.max(r.left,frame.left));}).filter(w=>w>0),visible:cards.filter(c=>{const r=c.getBoundingClientRect();return r.right>frame.left&&r.left<frame.right;}).length,overflow:document.documentElement.scrollWidth>innerWidth};});
    const m=metrics[scale];assert(Math.abs(m.width-m.parentWidth)<2&&Math.abs(m.left-m.parentLeft)<2,'zoom keeps the full available workspace after stylesheet prefetch');assert.equal(m.overflow,false,JSON.stringify({width,view,scale,m}));
    if(scale===100&&width<=700){
     const fields=await page.locator('.st-history-row article').evaluateAll(cards=>{
      const historical=cards[0],latest=cards.at(-1),ctx=document.createElement('canvas').getContext('2d');
      return [historical,latest].map(card=>({width:card.getBoundingClientRect().width,grid:getComputedStyle(card.querySelector('.st-grid-set')).gridTemplateColumns,
       fields:[...card.querySelector('.st-grid-set').querySelectorAll('input')].map(e=>{const s=getComputedStyle(e);ctx.font=s.font;return {value:e.value,font:s.font,text:ctx.measureText(e.value).width,available:parseFloat(s.width)-parseFloat(s.paddingLeft)-parseFloat(s.paddingRight)-parseFloat(s.borderLeftWidth)-parseFloat(s.borderRightWidth)};})}));
     });
     assert(Math.abs(fields[0].width-284)<1,'historical days keep readable narrow cards');
     const rpe=await page.locator('.st-history-row article .st-rpe-button').first().boundingBox();
     assert(Math.abs(rpe.width-30)<0.5,'phone RPE has a 30px target at 100%');
     assert(Math.abs(fields[1].width-fields[0].width)<1,'latest and historical days share the same width on the phone');
     for(const card of fields)for(const field of card.fields)assert(field.available>=field.text,'weight/repetitions fit without clipping: '+JSON.stringify(field));
     if(mobileLayout)assert.deepEqual(fields,mobileLayout,'eye changes gaps, not field proportions or fonts');else mobileLayout=fields;
     if(width===360){
      await page.locator('[data-axis]').evaluate(e=>{e.scrollLeft=0;});await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
      await page.screenshot({path:out+'/historical-values-'+view+'-'+width+'.png'});
      await page.locator('[data-axis]').evaluate(e=>{e.scrollLeft=e.scrollWidth;});await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
     }
    }
    if(scale===100||scale===60)await page.screenshot({path:out+'/prefetched-'+view+'-'+width+'-'+scale+'.png'});
   }
   assert(metrics[60].capacity>metrics[100].capacity*1.6,'zooming out exposes more columns');assert(metrics[60].visible>metrics[100].visible,'additional real workout cards become visible '+JSON.stringify({width,view,metrics}));assert(metrics[60].cardHeight<metrics[100].cardHeight*.65,'zooming out also exposes more exercises vertically');
   results.push({width,mode,view,metrics});
  }
  if(width===360&&(process.env.QA_BROWSER||'chromium')==='chromium'){
   const cdp=await context.newCDPSession(page);
   for(const view of ['exercise','training']){
    await selectJournalMode(page,view);
    await page.evaluate(()=>{ST.setScale(100);window.scrollTo(0,0);});
    const measure=()=>page.evaluate(()=>{
     const card=document.querySelector('[data-axis] article').getBoundingClientRect();
     const dates=document.querySelector('.st-date-track');
     const dateControls=dates&&['.st-date-cell','.st-session-number','.st-journal-date-text','.st-date-picker svg','.st-toolbar-delete'].filter(selector=>dates.querySelector(selector)).map(selector=>{
      const {width,height}=dates.querySelector(selector).getBoundingClientRect();return {width,height};
     });
     return {width:card.width,height:card.height,dateControls,pageScale:visualViewport.scale,
      headers:[...document.querySelectorAll('.st-top,.st-session-toolbar')].map(e=>{const r=e.getBoundingClientRect();return {width:r.width,height:r.height};})};
    });
    const before=await measure();
    assert(Math.abs(before.width-284)<1,'historical mobile cards keep their readable width in both views');
    const bounds=await page.locator('[data-axis]').boundingBox(),x=width/2,y=bounds.y+90;
    await page.locator('#strength-app .st-journal-mode-mobile summary').click();
    for(let i=0;i<8;i++)await page.getByRole('button',{name:'Уменьшить масштаб'}).click();
    assert.equal(await page.locator('.st-scale-button').inputValue(),'60');
    await page.locator('#strength-app .st-journal-mode-mobile summary').click();
    const after=await measure();
    assert(Math.abs(after.width-before.width*.6)<2&&Math.abs(after.height-before.height*.6)<4,'menu controls scale the workout card in both dimensions');
    assert.deepEqual(after.headers,before.headers,'scaling workouts leaves the account and control headers at their original size');
    if(before.dateControls){
     assert(Math.abs(before.dateControls[0].width-before.width)<2,'date column matches the exercise column');
     assert(Math.abs(after.dateControls[0].width-after.width)<2,'the date column stays aligned at 60%');
     after.dateControls.forEach((rect,index)=>{
      assert(Math.abs(rect.height-before.dateControls[index].height*.6)<2,JSON.stringify({rect,before,index}));
     });
     await page.evaluate(()=>ST.setScale(150));
     const enlarged=await measure();
     assert(Math.abs(enlarged.dateControls[0].width-enlarged.width)<2,'the date column stays aligned at 150%');
     assert.deepEqual(enlarged.headers,before.headers);
     enlarged.dateControls.forEach((rect,index)=>{
      assert(Math.abs(rect.height-before.dateControls[index].height*1.5)<2,JSON.stringify({rect,before,index}));
     });
     await page.evaluate(()=>ST.setScale(60));
    }
    assert.equal(after.pageScale,1,'the workout component zooms without zooming the page');
    assert.equal(await page.locator('.st-scale-button').isVisible(),false,'the old scale picker stays hidden');
    await page.screenshot({path:out+'/pinch-'+view+'-'+width+'.png'});
    const axis=page.locator('[data-axis]'),scrollBefore=await axis.evaluate(e=>e.scrollLeft);
    await cdp.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x:80,y,id:0}]});
    for(const fingerX of [110,150,200,250])await cdp.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x:fingerX,y,id:0}]});
    await cdp.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
    await page.waitForFunction(previous=>document.querySelector('[data-axis]').scrollLeft<previous-20,scrollBefore);
    results.push({width,mode,view,pinch:{before,after},singleFingerSwipe:true});
   }
   const savedScale=await page.locator('.st-scale-button').inputValue();
   await page.reload();await page.locator('.st-session-toolbar :is(.st-mode-tool,.st-journal-mode-mobile summary):visible').first().waitFor();
   assert.equal(await page.locator('.st-scale-button').inputValue(),savedScale,'journal scale survives reopening the standalone shell');
  }
  if(width===1440){
   await page.evaluate(()=>ST.setScale(100));
   const geometry=await page.evaluate(()=>{
    const card=document.querySelector('[data-axis] article:has(.st-grid-set)');
    const rpe=card.querySelector('.st-grid-set .st-rpe-button');
    const date=document.querySelector('.st-date-track .st-journal-date-text');
    const bounds=card.getBoundingClientRect();
    const rpeWidth=rpe.getBoundingClientRect().width;
    const rightGap=bounds.right-rpe.getBoundingClientRect().right;
    ST.setScale(140);
    const wideDate=document.querySelector('.st-date-track .st-journal-date-text');
    const fontSize=parseFloat(getComputedStyle(wideDate).fontSize);
    const wideCard=document.querySelector('[data-axis] article:has(.st-grid-set)');
    const wideGap=wideCard.getBoundingClientRect().right-wideCard.querySelector('.st-rpe-button').getBoundingClientRect().right;
    ST.setScale(100);
    return {width:bounds.width,rpeWidth,rightGap,fontSize,wideGap,hasDate:!!date.value};
   });
   assert(Math.abs(geometry.width-228)<1,'desktop journal keeps its original column width');
   assert(Math.abs(geometry.rpeWidth-29)<0.5,'desktop RPE has a 29px target at 100%');
   assert(geometry.rightGap<=8&&geometry.wideGap<=12,'RPE ends at the card padding at both scales');
   assert(geometry.hasDate&&geometry.fontSize>=15,'the date uses the available space on desktop');
   const header=await page.locator('.st-top').boundingBox();
   await page.locator('#strength-app .st-journal-mode-mobile summary').click();
   await page.locator('.st-journal-mode-mobile').getByRole('button',{name:'Увеличить масштаб'}).click();
   assert.equal(await page.locator('.st-scale-button').inputValue(),'105');
   await page.locator('#strength-app .st-journal-mode-mobile summary').click();
   await page.locator('.st-desktop-zoom [data-journal-zoom="-5"]').click();
   assert.equal(await page.locator('.st-scale-button').inputValue(),'100');
   assert.equal(await page.locator('.st-journal-mode-mobile').getAttribute('open'),null);
   await page.locator('.st-desktop-zoom [data-journal-zoom="5"]').click();
   assert.equal(await page.locator('.st-scale-button').inputValue(),'105');
   assert.deepEqual(await page.locator('.st-top').boundingBox(),header,'the scale menu changes the journal without resizing the account header');
   assert.equal(await page.locator('.st-scale-button').isVisible(),false);

   mixedHistory=true;
   await page.reload();
   await page.locator('.st-session-toolbar .st-template-select > summary').waitFor();
   assert.equal(await page.locator('#strength-app').getAttribute('data-journal-mode'),'training');
   await selectJournalMode(page,'workouts');
   const axis=page.locator('[data-axis]'),dates=page.locator('.st-date-viewport'),bar=page.locator('.st-history-bottom-bar');
   const latest=dates.locator('[data-workout-id]').last();
   assert.equal(await latest.getAttribute('data-workout-id'),'scale-10','The latest dated workout is rightmost even in another template');
   await page.waitForFunction(()=>[...document.querySelectorAll('[data-axis="workouts"],.st-history-bottom-bar')].every(node=>
    Math.abs(node.scrollWidth-node.clientWidth-node.scrollLeft)<2));
   const latestBounds=await latest.boundingBox(),dateBounds=await axis.boundingBox();
   assert(latestBounds.x>=dateBounds.x-1&&latestBounds.x+latestBounds.width<=dateBounds.x+dateBounds.width+1,
    'The latest completed workout from another template is in view on first open');
   const otherTemplateIndex=await latest.locator('..').getAttribute('data-session-index');
   const otherTemplateCard=page.locator('.st-workout-stack > article[data-session-index="'+otherTemplateIndex+'"]');
   const noteButton=otherTemplateCard.locator('.st-modern-comment');
   await noteButton.scrollIntoViewIfNeeded();
   const position=()=>axis.evaluate(el=>[el.scrollLeft,el.scrollTop]);
   const beforeNote=await position();
   assert(beforeNote[0]>0);
   await noteButton.click();
   await page.getByRole('button',{name:'Закрыть окно примечания'}).click();
   await page.locator('#st-note-title').waitFor({state:'detached'});
   assert.deepEqual(await position(),beforeNote,'closing notes preserves the journal position');
   await otherTemplateCard.locator('.st-card-delete').click();
   const removal=page.getByRole('dialog',{name:'Удалить упражнение'});
   await removal.getByRole('button',{name:'Удалить из тренировки'}).waitFor();
   assert.equal(await removal.getByRole('button',{name:'Удалить из шаблона'}).count(),0);
   assert(!reads.some(query=>query.catalog_only==='1'&&query.type==='1'),'removing a workout exercise does not fetch another template');
   await removal.getByRole('button',{name:'Закрыть',exact:true}).click();
   const plannedIndex=await dates.locator('[data-workout-id="scale-11"]').locator('..').getAttribute('data-session-index');
   const planned=page.locator('.st-workout-stack > article[data-session-index="'+plannedIndex+'"]');
   assert.equal(await planned.locator('[data-field="factReps"]').first().inputValue(),'');
   assert.equal(await planned.locator('[data-field="planReps"]').first().inputValue(),'10');
   await planned.locator('.st-card-delete').click();
   await removal.getByRole('button',{name:'Удалить из тренировки'}).waitFor();
   await removal.getByRole('button',{name:'Закрыть',exact:true}).click();
   async function expectOrangeMode(mode){
    const active=page.locator('.st-journal-mode-buttons .st-mode-tool[aria-pressed=true]');
    assert.equal(await active.getAttribute('data-journal-mode-choice'),mode);
    assert.equal(await active.evaluate(button=>getComputedStyle(button).backgroundColor),'rgb(255, 220, 173)');
   }
   await expectOrangeMode('workouts');
   await selectJournalMode(page,'training');
   await expectOrangeMode('training');
   assert.equal(await dates.locator('[data-workout-id]').last().getAttribute('data-workout-id'),'scale-0',
    'The latest calendar date is rightmost despite its earlier saved number');
   assert.equal(await page.locator('.st-types:visible').count(),0,'Overflowing templates use a dropdown');
   assert.equal(await page.getByRole('button',{name:'Показать или скрыть план'}).count(),0);
   await page.locator('.st-template-select > summary').click();
   assert(await page.locator('.st-template-options .st-template-add-plan').first().isVisible());
   await page.locator('.st-template-select > summary').click();
   const scrollToFraction=(scroller,position)=>scroller.evaluate((node,p)=>{node.scrollLeft=(node.scrollWidth-node.clientWidth)*p;},position);
   async function expectFraction(position,withDates=true){
    await page.waitForFunction(p=>['[data-axis]','.st-history-bottom-bar'].every(selector=>{
     const node=document.querySelector(selector);
     return node&&Math.abs(node.scrollLeft/(node.scrollWidth-node.clientWidth)-p)<0.02;
    }),position);
    if(withDates)assert(await dates.evaluate(node=>Boolean(node.closest('[data-axis]'))));
   }
   await expectFraction(1);
   await scrollToFraction(axis,0.2);
   await expectFraction(0.2);
   const headingValues=await dates.locator('[data-workout-header]').evaluateAll(headings=>headings.map(heading=>[
    heading.dataset.sessionIndex,
    heading.querySelector('.st-session-number').dataset.workoutId,
    heading.querySelector('.st-journal-date-text').value
   ]));
   const headingByIndex=new Map(headingValues.map(([index,id,date])=>[index,[id,date]]));
   const rowWithDates=await page.locator('.st-history-row').first().boundingBox();
   await selectJournalMode(page,'exercise');
   assert.equal(await dates.count(),0,'The compact view has no global date strip');
   assert((await page.locator('.st-history-row').first().boundingBox()).y<rowWithDates.y-20,
    'Compact cards move into the space of the removed date strip');
   await expectOrangeMode('exercise');
   const identities=await page.locator('.st-history-row article').evaluateAll(cards=>cards.map(card=>({
    index:card.dataset.sessionIndex,
    id:card.firstElementChild.querySelector('.st-session-number').dataset.workoutId,
    date:card.firstElementChild.querySelector('.st-journal-date-text').value,
    hasDelete:!!card.firstElementChild.querySelector('.st-toolbar-delete'),
    hasMetrics:!!card.firstElementChild.querySelector('.st-workout-summary')
   })));
   assert(identities.some(({id})=>id==='scale-10'),'Compact history includes workouts from other templates');
   assert(identities.some(({id})=>id==='scale-0'),'Compact history includes the most recent date, even with an older number');
   const compactDates=await page.locator('.st-history-row').evaluateAll(rows=>rows.map(row=>
    [...row.querySelectorAll('article [data-workout-date]')].map(head=>head.dataset.workoutDate || '9999-12-31')));
   assert(compactDates.some(dates=>dates.length>2),'The fixture contains dated cards to compare');
   for(const dates of compactDates)assert.deepEqual(dates, dates.slice().sort(), 'Each exercise is ordered by calendar date');
   for(const {index,id,date,hasDelete,hasMetrics} of identities){
    if(headingByIndex.has(index))assert.deepEqual([id,date],headingByIndex.get(index),'The top of each compact card identifies its own workout');
    assert.equal(hasDelete,false,'Only the exercise delete button is available in the compact card');
    assert.equal(hasMetrics,false,'The compact card shows its number and date without extra metrics');
   }
   await scrollToFraction(bar,0.55);
   await expectFraction(0.55,false);
   await scrollToFraction(axis,0.7);
   await expectFraction(0.7,false);
   await selectJournalMode(page,'training');
   await expectFraction(0.2);
   await page.locator('[data-journal-mode-choice="training"]:visible').click();
   await expectFraction(0.2);
   await selectJournalMode(page,'exercise');
   await expectFraction(0.7,false);
   await page.screenshot({path:out+'/compact-synchronized-'+width+'.png'});
   const oldWorkout=page.locator('.st-card-session [data-workout-id="scale-1"]');
   await oldWorkout.click();
   const overview=page.locator('.st-workout-overview');
   await overview.getByRole('button',{name:'Следующая тренировка'}).click();
   await overview.getByRole('button',{name:'Закрыть',exact:true}).click();
   await page.waitForFunction(()=>document.activeElement?.dataset.workoutId==='scale-2');
   await page.setViewportSize({width:1440,height:380});
   await page.evaluate(()=>ST.setScale(120));
   for(const view of ['training','workouts','exercise']){
    await selectJournalMode(page,view);
    await page.locator('[data-edabalans-footer-mounted="private-app-inline"]').waitFor();
    const dimensions=await axis.evaluate(node=>{
     const footer=document.querySelector('[data-edabalans-footer="private"]');
     const bottomBar=document.querySelector('.st-history-bottom-bar');
     return {outerHeight:document.documentElement.scrollHeight,viewport:innerHeight,bodyWidth:document.body.clientWidth,windowWidth:innerWidth,
      axisHeight:node.clientHeight,axisContent:node.scrollHeight,footerTop:footer.getBoundingClientRect().top,axisBottom:node.getBoundingClientRect().bottom,barTop:bottomBar.getBoundingClientRect().top};
    });
    assert(dimensions.outerHeight<=dimensions.viewport+1,'the journal does not scroll the outer page: '+JSON.stringify(dimensions));
    assert.equal(dimensions.bodyWidth,dimensions.windowWidth,'the journal uses the full viewport width');
    assert(dimensions.axisContent>dimensions.axisHeight,'the journal fixture has vertical content to scroll');
    assert(dimensions.footerTop>=dimensions.axisBottom-1,'the footer starts below the visible journal');
    assert(dimensions.axisBottom<=dimensions.barTop+1,'the horizontal scrollbar stays in the viewport');
    await axis.evaluate(node=>{node.scrollTop=0;});
    await axis.hover({position:{x:20,y:90}});
    await page.mouse.wheel(0,200);
    await page.waitForFunction(()=>document.querySelector('[data-axis]').scrollTop>0);
    assert.equal(await page.evaluate(()=>window.scrollY),0,'wheel scrolls the journal, not the page');
    await axis.evaluate(node=>{node.scrollTop=node.scrollHeight;});
    const footer=axis.locator('[data-edabalans-footer="private"]');
    await footer.waitFor();
    assert(await footer.evaluate(el=>el.getBoundingClientRect().bottom<=el.parentElement.getBoundingClientRect().bottom+1),
     'the footer is reachable after the last row');
    if(view!=='exercise'){
     assert(await axis.evaluate(node=>Math.abs(node.querySelector('.st-date-viewport').getBoundingClientRect().top-node.getBoundingClientRect().top)<1),'dates remain fixed while the journal scrolls');
     assert(await axis.evaluate(node=>Math.abs(node.getBoundingClientRect().top-document.querySelector('.st-session-sticky').getBoundingClientRect().bottom-4)<1),'desktop gap between navigation and dates stays compact');
    }
   }
  }
 }
 if(manager&&width>700){
  const picker=page.locator('.st-template-select > summary');
  const initial=await picker.boundingBox();
  assert.equal(await picker.textContent(),'Низ');
  await picker.click();
  const title=page.locator('.st-template-options').getByRole('button',{name:'Длинное название шаблона',exact:true});
  await title.click();
  await page.waitForFunction(()=>document.querySelector('.st-template-select summary')?.textContent==='Длинное название шаблона');
  // The title changes before the catalogue finishes loading and redraws the toolbar.
  await page.locator('.st-template-loading').waitFor({state:'detached'});
  await picker.waitFor({state:'visible'});
  assert.deepEqual(await picker.boundingBox(),initial,'template selection keeps the same position and size');
 }
 if(failure==='catalog-failure')assert.equal(reads.filter(r=>r.catalog_only==='1'&&r.type==='1').length,2);
 assert.deepEqual(errors,[]);
 if(width===430&&mode==='direct'&&!failure){
  reloadFailure=true;
  await page.evaluate(()=>ST.reloadCurrent());
  await page.locator('.st-error').filter({hasText:'Ошибка приложения'}).waitFor();
  assert.deepEqual(await page.evaluate(()=>window.strengthReports.filter(item=>item.action==='app-load')),[{action:'app-load',surface:'strength',status:503,timeout:false,noResponse:false}]);
 }
 results.push({width,mode,failure,initialTemplates:reads.filter(r=>r.initial).length,requestedCatalogues:reads.filter(r=>r.catalog_only).length});
 await context.close();
}
await writeFile(out+'/report.json',JSON.stringify(results,null,2));await browser.close();console.log('PASS: direct/cabinet loader waits for first journal; template catalogues are loaded on demand');
