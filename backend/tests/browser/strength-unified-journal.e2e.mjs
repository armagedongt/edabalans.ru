import assert from 'node:assert/strict';
import {readFile,mkdir,writeFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
import path from 'node:path';
const engine=process.env.QA_BROWSER||'chromium';
const {[engine]:browserType}=await import(pathToFileURL(path.join(process.env.CODEX_NODE_MODULES,'playwright/index.mjs')).href);
const root=new URL('../../app/static/',import.meta.url),html=await readFile(new URL('apps/strength.html',root),'utf8');
const guides=JSON.parse(await readFile(new URL('../../app/strength_exercise_guides.json',import.meta.url),'utf8'));
const out=process.env.QA_OUT;assert(out);await mkdir(out,{recursive:true});
const browser=await browserType.launch(),results=[];
function fixture(){
 const ids=['bench-press','incline-seated-dumbbell-curl','leg-press','lateral-raise'];
 const catalog=ids.map((id,i)=>{const g=guides.find(g=>g.code===id);assert(g,id);return {exercise_id:id,exercise_name:g.name,full_name:g.full_name,short_name:g.short_name,source:'base',active:true,sort_order:i+1,guide:g.guide};});
 const sessions=[['past-upper',1,1,'2026-11-20'],['past-other',2,2,'2026-11-23'],['empty-old',3,1,'2026-11-25'],['next-upper',4,1,'2026-12-03'],['next-other',5,2,'2026-12-06']].map(([session_id,session_number,workout_type,date])=>({session_id,session_number,workout_type,date}));
 const entries=[['past-upper',0,40,40,5],['past-upper',1,10,10,3],['past-upper',3,5,5,4],['past-other',1,12,12,2],['empty-old',0,'','',3],['next-upper',0,45,'',3],['next-upper',1,14,'',2],['next-other',1,0,'',4],['next-other',2,30,'',3]];
 const session_exercises=entries.map(([sid,i],order)=>({session_id:sid,exercise_id:ids[i],exercise_name:catalog[i].exercise_name,sort_order:order+1}));
 const sets=entries.flatMap(([sid,i,p,f,n])=>Array.from({length:n},(_,j)=>({session_id:sid,exercise_id:ids[i],set_number:j+1,plan_weight:p,plan_reps:p===''?'':10,fact_weight:f,fact_reps:f===''?'':10,rpe:'',completed:f!==''})));
 sets.filter(s=>s.session_id==='next-other').forEach(s=>{if(s.exercise_id===ids[1])s.plan_reps='';else s.plan_weight='';});
 return {version:1,selected_type:1,workout_types:[{workout_type:1,title:'Грудь и плечи',sort_order:1,active:true},{workout_type:2,title:'Спина и бицепс — длинное название для телефона',sort_order:2,active:true}],exercise_catalog:catalog,sessions,session_exercises,sets};
}
try{
for(const width of [360,430,700,701,768,1440]){
 const page=await browser.newPage({viewport:{width,height:950},hasTouch:width<=700}),state=fixture(),writes=[],errors=[];
 let releaseCatalogue,failCatalogue=true;const heldCatalogue=new Promise(resolve=>{releaseCatalogue=resolve;});
 page.setDefaultTimeout(10000);page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{
  const u=new URL(route.request().url());if(u.hostname!=='127.0.0.1')return route.abort();
  if(u.pathname==='/training')return route.fulfill({contentType:'text/html',body:'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{margin:0;background:#f5f5f7}</style><script>window.EdabalansIdentity={source:"native",email:"journal@example.test"};window.EdabalansAppContext={};</script>'+html});
  if(u.pathname==='/api/apps/strength'){
   const data=route.request().method()==='POST'?JSON.parse(route.request().postData()):Object.fromEntries(u.searchParams);
   if(route.request().method()==='POST'){writes.push(data);return route.fulfill({json:{ok:true,version:++state.version,session:data.session}});}
   const type=data.initial==='1'?1:Number(data.type),catalog=state.exercise_catalog.map(e=>({...e,active:type===1?['bench-press','incline-seated-dumbbell-curl'].includes(e.exercise_id):['leg-press','incline-seated-dumbbell-curl'].includes(e.exercise_id),sort_order:type===2&&e.exercise_id==='leg-press'?0:e.sort_order}));
   if(type===2&&failCatalogue){await heldCatalogue;failCatalogue=false;return route.fulfill({status:503,json:{ok:false,error:'CATALOG_TEMPORARY_ERROR'}});}
   return route.fulfill({json:{ok:true,user:{user_id:'fixture',email:'journal@example.test',can_coach:true,can_calculate_progression:true},workout:{...state,selected_type:type,exercise_catalog:catalog}}});
  }
  if(u.pathname==='/intensive/assets/roadmap/telegram-plane.svg')return route.fulfill({contentType:'image/svg+xml',body:await readFile(new URL('intensive/assets/roadmap/telegram-plane.svg',root))});
  const file=new URL(u.pathname.replace(/^\/assets\//,''),root);if(!file.href.startsWith(root.href))return route.abort();
  try{return route.fulfill({contentType:({'.css':'text/css','.js':'text/javascript','.mjs':'text/javascript','.woff2':'font/woff2','.svg':'image/svg+xml','.png':'image/png'})[path.extname(file.pathname)]||'application/octet-stream',body:await readFile(file)});}catch{return route.abort();}
 });
 await page.goto('http://127.0.0.1:8823/training');await page.locator('[data-axis="journal"]').waitFor();await page.evaluate(()=>document.fonts.ready);
 assert.equal(await page.getByRole('switch').count(),0,'one view has no mode switch');
 await page.getByRole('button',{name:'Все',exact:true}).click();
 assert((await page.locator('.st-template-loading').textContent()).includes('Загружаю'));
 releaseCatalogue();await page.locator('.st-template-loading').getByRole('button',{name:'Повторить',exact:true}).click();
 await page.locator('[data-row-exercise="leg-press"]').waitFor();
 await page.getByRole('button',{name:'Грудь и плечи',exact:true}).click();
 const row=id=>page.locator('[data-row-exercise="'+id+'"]');
 assert.equal(await row('incline-seated-dumbbell-curl').locator('.st-journal-past article').count(),2,'history crosses template boundaries without empty dates');
 assert.equal(await row('bench-press').locator('.st-journal-past article').count(),1,'empty old workout creates no history card');
 assert.equal(await page.locator('.st-upcoming-heading').count(),2,'two independent plans remain in separate future columns');
 assert.equal(await page.locator('.st-upcoming-heading[data-session-index="4"] .st-upcoming-title').textContent(),state.workout_types[1].title);
 async function geometry(){return page.evaluate(()=>{
  const axis=document.querySelector('[data-axis="journal"]'),r=axis.getBoundingClientRect();
  const heads=[...document.querySelectorAll('.st-upcoming-heading')];
  const row=document.querySelector('[data-row-exercise="incline-seated-dumbbell-curl"]');
  return {overflow:document.documentElement.scrollWidth>innerWidth,scroll:axis.scrollLeft,right:Math.abs(axis.scrollWidth-axis.clientWidth-axis.scrollLeft)<2,
   aligned:heads.every(h=>{const c=row.querySelector('article[data-session-index="'+h.dataset.sessionIndex+'"]');return c&&Math.abs(c.getBoundingClientRect().left-h.getBoundingClientRect().left)<2;}),
   capacity:r.width/row.querySelector('article').getBoundingClientRect().width};
 });}
 const sizes={};
 for(const scale of [100,60,150,100]){
  await page.locator('.st-scale-button').selectOption(String(scale));await page.waitForTimeout(100);sizes[scale]=await geometry();
  assert(sizes[scale].aligned,'unscaled future headings follow scaled cards '+width+'/'+scale+': '+JSON.stringify(sizes[scale]));
  assert(!sizes[scale].overflow);assert(sizes[scale].right);
 }
 assert(sizes[60].capacity>sizes[100].capacity*1.6);
 const curl=row('incline-seated-dumbbell-curl').locator('article[data-session-index="3"]');
 await curl.scrollIntoViewIfNeeded();await page.waitForTimeout(100);
 const before=await curl.boundingBox();await curl.locator('[data-field="factWeight"]').first().fill('14');await curl.locator('[data-field="factWeight"]').first().press('Tab');
 await page.waitForTimeout(650);
 assert.equal(writes.at(-1).session.session_id,'next-upper');
 await curl.locator('.st-rpe-button').first().click();await page.getByRole('button',{name:'RPE 8',exact:true}).click();
 const after=await curl.boundingBox();assert(Math.abs(before.x-after.x)<1,'entering fact does not move the workout out of its column');
 assert.equal(await row('incline-seated-dumbbell-curl').locator('.st-journal-past article').count(),2);
 assert.equal(await row('incline-seated-dumbbell-curl').locator('article[data-session-index="4"] [data-field="planWeight"]').first().inputValue(),'0','editing one plan does not overwrite the other');
 await page.getByRole('button',{name:'Все',exact:true}).click();await page.locator('[data-row-exercise="leg-press"]').waitFor();
 assert.deepEqual(await page.locator('[data-row-exercise]').evaluateAll(rs=>rs.map(r=>r.dataset.rowExercise)),['bench-press','incline-seated-dumbbell-curl','leg-press','lateral-raise']);
 assert.deepEqual(await page.locator('.st-journal-group').allTextContents(),['Грудь и плечи',state.workout_types[1].title,'Вне текущих шаблонов']);
 await page.screenshot({path:out+'/'+engine+'-'+width+'-all.png'});
 await page.evaluate(()=>ST.jumpToSession('past-other'));
 assert.deepEqual(await page.locator('[data-row-exercise]').evaluateAll(rs=>rs.map(r=>r.dataset.rowExercise)),['incline-seated-dumbbell-curl'],'calendar reconstructs saved composition rather than current template');
 await page.getByRole('button',{name:'Грудь и плечи',exact:true}).click();
 await page.getByRole('button',{name:'Новая тренировка',exact:true}).click();await page.waitForTimeout(250);
 const fresh=page.locator('.st-upcoming-heading').last();assert.equal(await fresh.locator('.st-session-number').textContent(),'№6');
 assert.equal(await page.locator('article[data-session-index="5"]').count(),2,'new draft has both current template exercises');
 const newPress=page.locator('article[data-session-index="5"][data-exercise-id="bench-press"]');
 await newPress.locator('[data-field="planWeight"]').first().fill('50');await newPress.locator('[data-field="planWeight"]').first().press('Tab');await page.waitForTimeout(650);
 page.once('dialog',d=>d.accept());await newPress.getByRole('button',{name:'Удалить упражнение из тренировки №6',exact:true}).click();await page.waitForTimeout(650);
 assert.equal(writes.at(-1).session.session_id,writes.find(w=>w.session?.session_number===6).session.session_id);
 assert.equal(writes.at(-1).session.exercises.length,1);assert(!writes.at(-1).session.deleted);
 await page.getByRole('button',{name:'Отменить действие',exact:true}).click();await page.waitForTimeout(650);
 assert.equal(await page.locator('article[data-session-index="5"]').count(),2);
 await page.locator('.st-scale-button').selectOption('60');await page.screenshot({path:out+'/'+engine+'-'+width+'-template.png'});
 // Reach both ends, including on touch-sized layouts; the date track must follow.
 await page.locator('.st-scale-button').selectOption('150');await page.evaluate(()=>window.scrollTo(0,0));
 await page.locator('[data-axis]').evaluate(axis=>{axis.scrollLeft=0;});await page.waitForTimeout(60);assert((await geometry()).aligned);
 const axisBox=await page.locator('[data-axis]').boundingBox();
 await page.mouse.move(width/2,Math.max(100,axisBox.y+70));await page.mouse.wheel(600,0);await page.waitForTimeout(150);
 assert((await geometry()).scroll>5,'horizontal wheel reaches earlier/later cards');
 if(engine==='chromium'&&width<=700){
  await page.locator('[data-axis]').evaluate(axis=>{axis.scrollLeft=0;});
  const cdp=await page.context().newCDPSession(page),y=Math.max(100,axisBox.y+75);
  await cdp.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x:width-30,y}]});
  for(let n=1;n<=8;n++){await cdp.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x:width-30-n*(width-60)/8,y}]});await page.waitForTimeout(20);}
  await cdp.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});await page.waitForTimeout(200);
  assert((await geometry()).scroll>5,'touch swipe scrolls workout cards');await cdp.detach();
 }
 await page.locator('[data-axis]').evaluate(axis=>{axis.scrollLeft=axis.scrollWidth;});await page.waitForTimeout(60);assert((await geometry()).aligned);
 assert.deepEqual(errors,[]);results.push({width,sizes,writes:writes.length});await page.close();
}
await writeFile(out+'/results.json',JSON.stringify(results,null,2));console.log(engine+': unified journal PASS '+results.length+' mobile/desktop widths');
}finally{await browser.close();}
