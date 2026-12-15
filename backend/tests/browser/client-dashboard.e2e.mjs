import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {readFileSync,mkdirSync} from 'node:fs';
import {createRequire} from 'node:module';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const require=createRequire(import.meta.url);
const {chromium}=process.env.CODEX_NODE_MODULES?require(path.join(process.env.CODEX_NODE_MODULES,'playwright')):await import('playwright');
const staticRoot=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../../app/static');
const id='00000000-0000-0000-0000-000000000001';
const card={id,display_name:'Проверка дашборда',emails:[{email:'extra@example.test',primary:false},{email:'coach.client@example.test',primary:true}],notes:[]};
const dqs={state:{data:{start_date:'2026-11-09',days:{1:{p:Array.from({length:17},(_,i)=>i===0?1.5:0),d:Array.from({length:17},(_,i)=>i===0),updated:123}}}}};
const diary={history_available:true,history_outdated:true,share_token:'a'.repeat(43),imported:{days:[
  {date:'2026-11-09',weight:60.125,steps:12345,kcal:1987.7,protein:123.6,fat:69.3,carbs:199.5,activity:'Тренировка: нет',meals:{breakfast:120.4,lunch:650.2,dinner:1100.1,snacks:117,reported_total:1987.7,count:4}},
  {date:'2026-11-10',training_sessions:[{start:'08:10',type:'Swim',moving_seconds:3600,elapsed_seconds:4500,kcal_total:600,kcal_active:530.5,active_estimated:true,basal_kcal_day:1344,duration_basis:'elapsed',source_url:'https://example.test/workout'}]}
],energy_summaries:[{start:'2026-11-01',end:'2026-11-07',active:500,resting:1500,total:2000}]},notes:[{body:'2026-11-09: '+('Заметка консультации\n'.repeat(90)),created_at:'2026-11-09T12:00:00Z',author:'Coach'}],training_corrections:[]};
const strengthRules={categories:{light:{seconds:2.5,rest:120,met_points:0},medium:{seconds:3,rest:120,met_points:1},heavy:{seconds:3.5,rest:150,met_points:2}},setup:5,transition:120,preparation:60,finish:60,warmup_rest:60,warmup_weight:.5,warmup_work_rpe:8,slowdown:{rpe8:{reps:3,seconds:.5},rpe9:{reps:3,seconds:.75},rpe10:{reps:4,seconds:1}},met_base:5,recovery_percent:10,rounding_kcal:5};
const strength={state:{data:{workouts:[{session_id:'strength-1',date:'2026-11-11',status:'filled',exercises:[{exercise_id:'bench',exercise_name:'Жим',sets:[{fact_reps:10,rpe:8,role:'work'}]}]}]}}};
diary.imported.days.push({date:'2026-11-11',steps:5000,kcal:2000,protein:0,training_sessions:[{strength_session_id:'strength-1',type:'Силовая',start:'10:00',kcal_active:200,source_url:'https://example.test/strength'},{type:'Велосипед',start:'18:00',kcal_active:100,source_url:'https://example.test/bike'}]});
const posted=[];let oldRulesServed=false,holdTraining=false,releaseTraining;
const server=createServer(async(req,res)=>{
  const url=new URL(req.url,'http://localhost');
  const json=data=>{res.setHeader('Content-Type','application/json');res.end(JSON.stringify(data));};
  if(url.pathname==='/admin/api/navigation')return json({modules:[{admin_catalog:[{
    url:'/admin/client-diary?view=apps',label:'Дашборд клиента',
    wiki_url:'/admin/knowledge-base?view=documents#docs%2FCLIENT_DASHBOARD.md'
  }]}]});
  if(url.pathname==='/api/apps/strength'){assert.equal(url.searchParams.get('target_user_id'),id);return json(url.searchParams.get('action')==='getWorkoutEnergy'?{ok:true,version:1,rules:strengthRules,basal_profile:{gender:'Женщина',age:40,height:170,weight:70,fat_percent:25}}:{ok:true,workout:{exercise_catalog:[{exercise_id:'bench',energy_category:'medium',energy_unit:'reps'}]}});}
  if(url.pathname==='/fixture/old-dqs-rules'){res.setHeader('Content-Type','text/html');return res.end('<script src="/apps/dqs-category-rules.js"></script>');}
  if(url.pathname===`/admin/api/apps/metabolism/users/${id}/runtime`)return json({ok:true,version:1,activeVariant:1,variants:{'1':{gender:'Женщина',age:40,height:170,weight:70,fat_percent:25,protein:100,steps:5000,active_steps_percent:0,train_week:700,basal_adjustment:0,_name:'Исходный'},'2':{_name:'Больше шагов'},'3':{_name:'С тренировками'}}});
  if(url.pathname.includes('/admin/api/')){
    if(req.method==='POST'){
      let raw='';for await(const chunk of req)raw+=chunk;
      const body=JSON.parse(raw);if(holdTraining&&url.pathname.endsWith('/training'))await new Promise(resolve=>{releaseTraining=resolve;});posted.push({path:url.pathname,body});
      if(url.pathname.endsWith('/training'))diary.training_corrections.push({...body,who:'Coach',at:new Date().toISOString()});
      if(url.pathname.endsWith('/notes'))diary.notes.unshift({body:body.body,created_at:'2026-11-10T12:00:00Z',author:'Coach'});
      if(url.pathname.endsWith('/diary/share'))return json({url:'/client-diary-share#'+'b'.repeat(43),requires_login:true});
      return json({status:'saved'});
    }
    return json(url.pathname.endsWith('/diary')?diary:url.pathname.includes('/apps/dqs/')?dqs:url.pathname.includes('/apps/strength/')?strength:url.pathname.endsWith('/notes')?diary.notes:url.pathname.includes('/apps/client-')?{users:[],more:false}:card);
  }
  let name=url.pathname==='/admin/client-diary'?'client-dashboard.html':url.pathname.replace(/^\/(?:admin\/static|assets)\//,'').replace(/^\//,'');
  if(name==='dqs-category-rules.js')name='apps/'+name;
  if(name==='brain-logo.png')name='homepage-preview/favicon-no-outline.png';
  try{
    let file=readFileSync(path.join(staticRoot,name));
    if(name==='apps/dqs-category-rules.js'){
      res.setHeader('Cache-Control','public,max-age=300');
      if(!url.searchParams.has('v')&&!oldRulesServed){oldRulesServed=true;file=Buffer.from(file.toString('utf8').replace(/,diversity:'[^']*'/g,''));}
    }
    res.setHeader('Content-Type',/\.(m?js)$/.test(name)?'text/javascript':name.endsWith('.css')?'text/css':name.endsWith('.html')?'text/html':name.endsWith('.woff2')?'font/woff2':name.endsWith('.svg')?'image/svg+xml':'image/png');
    res.end(file);
  }catch{res.writeHead(404).end();}
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const origin=`http://127.0.0.1:${server.address().port}`,browser=await chromium.launch();
try{
  const out=process.env.DASHBOARD_EVIDENCE;if(out)mkdirSync(out,{recursive:true});
  const page=await browser.newPage({viewport:{width:1440,height:1000},hasTouch:true}),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const clickHeader=async selector=>{await page.locator(selector).click();};
  const openTrainingHistory=async row=>{await page.locator('[data-training-cell][data-row="'+row+'"]').click({position:{x:1,y:1}});await page.locator('[data-training-history]').click();};
  await page.goto(origin+'/fixture/old-dqs-rules');
  await page.waitForFunction(()=>window.EdabalansDqsCategoryRows?.length===17);
  assert.equal(await page.evaluate(()=>window.EdabalansDqsCategoryRows[0].diversity),undefined,'Old public rules are cached before updating the dashboard');
  await page.goto(origin+'/admin/client-diary?user='+id);
  const wiki=page.getByRole('link',{name:'Документация: Дашборд клиента'});
  assert.equal(await wiki.getAttribute('href'),'/admin/knowledge-base?view=documents#docs%2FCLIENT_DASHBOARD.md');
  await page.goto(origin+'/admin/client-diary?view=apps&from=leads&user='+id);
  assert.equal(await wiki.getAttribute('href'),'/admin/knowledge-base?view=documents#docs%2FCLIENT_DASHBOARD.md');
  await page.locator('.heat tbody tr').first().waitFor();
  const crmLink=new URL(await page.locator('[data-crm-link]').getAttribute('href'),origin);
  assert.equal(crmLink.pathname,'/admin/client-board/');
  assert.equal(crmLink.searchParams.get('user'),id);
  assert.equal(crmLink.searchParams.get('filter'),'leads');
  assert.match(await page.locator('[data-apps]').innerText(),/Дашборд/);
  assert.equal(await page.locator('[data-client]').innerText(),'coach.client@example.test');
  assert.equal(await page.locator('[data-apps]>.ed-switch-icon').count(),0,'Dashboard title has no account icon');
  assert.equal(await page.locator('.dashboard-actions> :first-child').getAttribute('data-notes-open'),'');
  assert.equal(await page.locator('.scale-control').innerText(),'');
  assert.equal(await page.locator('.app-header [data-client-share]').count(),1);
  assert.equal(await page.locator('[data-scale]').evaluate(e=>getComputedStyle(e).appearance),'textfield');
  const sectionOrder=()=>page.locator('[data-diary-view]>.surface,[data-diary-view]>#metabolism-section').evaluateAll(nodes=>nodes.map(e=>e.id||e.dataset.diarySection));
  assert.deepEqual(await sectionOrder(),['daily','meal-section','energy-summary-section','metabolism-section','client-notes','chart']);
  assert.equal(await page.locator('[data-diary-section=chart]>.heading').isVisible(),false,'Chart has no heading bar');
  for(const selector of ['.heat thead','.data-table thead','.summary thead','#meal-section thead'])assert.equal(await page.locator(selector).evaluate(e=>getComputedStyle(e).position),'sticky','Table headers stay fixed');

  await page.locator('[data-apps]').click();
  const appMenu=page.getByRole('navigation',{name:'Приложения',exact:true});
  await appMenu.waitFor();
  assert.equal(await appMenu.getByRole('link',{name:'Дашборд клиента',exact:true}).getAttribute('aria-current'),'page');
  const strengthLink=new URL(await appMenu.getByRole('link',{name:'Силовые',exact:true}).getAttribute('href'));
  assert.equal(strengthLink.pathname,'/admin/strength');
  assert.equal(strengthLink.searchParams.get('user'),id);
  await page.keyboard.press('Escape');
  await appMenu.waitFor({state:'detached'});
  await page.waitForFunction(()=>document.querySelector('#metabolism-app')?.dataset.metabolismReady==='true');
  assert.equal(await page.locator('#metabolism-app').evaluate(e=>e.hasAttribute('data-desktop-layout')),true,'Current calculator uses two columns on desktop');
  assert.equal(await page.locator('#metabolism-app > .top').isVisible(),false,'Embedded header uses only local variant controls');
  assert.equal(await page.locator('[data-metabolism-actions-slot] #variants').count(),1);
  assert.equal(posted.length,0,'Opening the dashboard is read-only');
  await page.locator('[data-toggle=energy]').click();
  const dailyValue=label=>page.locator('.data-table').evaluate((table,label)=>{const index=[...table.tHead.rows[0].cells].findIndex(c=>c.textContent.trim()===label);return table.tBodies[0].rows[0].cells[index].textContent;},label);
  assert.equal(await page.locator('.data-table thead').getByText('База',{exact:true}).count(),0);
  assert.equal(await page.locator('.data-table thead').getByText('TEF',{exact:true}).count(),1);assert.equal(await page.locator('.data-table .cell-history').count(),0,'No history glyph uses numeric cell width');
  assert.equal((await dailyValue('Расход')).replace(/\s/g,''),'1842','No weekly average workout is added to a recorded rest day');
  assert.equal(await dailyValue('Дефицит'),'-146');
  const rowValue=(label,row)=>page.locator('.data-table').evaluate((table,{label,row})=>{const i=[...table.tHead.rows[0].cells].findIndex(c=>c.textContent.trim()===label);return table.querySelector('[data-row="'+row+'"][data-col="'+i+'"]')?.textContent;},{label,row});
  assert.equal(await rowValue('Трен.',2),'115','Native strength estimate15 and distinct diary100 add, duplicate strength200 is not added');
  assert.equal(await rowValue('TEF',2),'10','Known zero protein overrides the profile');assert.equal(await rowValue('TEF',1),'82','Missing daily protein uses profile100');
  await page.locator('#metabolism-app [data-field=protein]').fill('');await page.locator('#metabolism-app [data-field=protein]').dispatchEvent('change');assert.equal(await rowValue('TEF',1),'42','No protein in either source keeps canonical3%');
  await page.locator('#metabolism-app [data-field=protein]').fill('120');await page.locator('#metabolism-app [data-field=protein]').dispatchEvent('change');
  assert.equal((await dailyValue('Расход')).replace(/\s/g,''),'1842','Day protein takes precedence over profile changes');assert.equal(await rowValue('TEF',1),'96');
  await page.locator('#variants button').nth(1).click();
  assert.equal(await dailyValue('Расход'),'');assert.equal(await dailyValue('Дефицит'),'','Incomplete calculator does not become zero expenditure');
  await page.locator('#variants button').first().click();assert.equal((await dailyValue('Расход')).replace(/\s/g,''),'1842');
  await page.locator('[data-toggle=energy]').click();
  assert.equal(await page.locator('[data-total]').textContent(),'4,0','New scoring loads diversity metadata despite cached old rules');
  assert.equal(await page.evaluate(()=>window.EdabalansDqsCategoryRows[0].diversity),'self');
  assert.equal(await page.locator('.heat thead tr').count(),1,'Only column labels occupy the table header');
  {const gridTop=await page.locator('[data-diary-section=heat]').evaluate(s=>s.querySelector('.heat').getBoundingClientRect().top-s.getBoundingClientRect().top);assert.ok(gridTop<12,'No toolbar stripe or blank space above the column labels: '+gridTop);}
  assert.equal(await page.locator('.heat caption, [data-diary-section=heat] > .heading').count(),0,'No separate heading stripe');
  assert.equal(await page.locator('.heat-side-controls [data-heat-mode]').count(),2,'Both mode buttons are beside the grid');
  assert.equal(await page.locator('.heat-controls h3').count(),0,'No duplicate DQS title');assert.equal(await page.locator('.heat thead .date-cell [data-local-period]').count(),1,'Period stays above number and date');assert.equal(await page.getByRole('button',{name:'Порции',exact:true}).locator('svg').count(),1,'Mode uses an accessible icon');
  await page.locator('[data-heat-mode=scores]').click();assert.equal(await page.locator('[data-heat-mode=scores]').getAttribute('aria-pressed'),'true');assert.equal(await page.locator('.heat-side-controls [data-heat-mode]').count(),2,'Side controls survive score rerender');await page.locator('[data-heat-mode=portions]').click();
  assert.equal(await page.locator('.heat thead [rowspan]').count(),0,'No orphaned spans after compacting the header');
  assert.equal(await page.locator('.heat tbody tr').count(),30);assert.equal(await page.locator('[data-toggle=energy]').innerText(),'Состав расхода');assert.equal(await page.locator('.data-table .date-cell').first().innerText().then(s=>s.includes('·')),false);
  await page.locator('[data-toggle=meals]').click();
  const mealValue=label=>page.locator('.data-table').evaluate((table,label)=>{const index=[...table.tHead.rows[0].cells].findIndex(c=>c.textContent.trim()===label);return table.tBodies[0].rows[0].cells[index].textContent;},label);
  assert.equal(await mealValue('Завтрак'),'120');assert.equal(await mealValue('Перекусы'),'117');
  await page.locator('[data-hide-block=daily]').click();await page.locator('[data-blocks-menu]>summary').click();await page.locator('[data-block-visibility=daily]').check();await page.keyboard.press('Escape');
  assert.equal(await page.locator('[data-toggle=meals]').getAttribute('aria-pressed'),'true');assert.equal(await mealValue('Завтрак'),'120');

  assert.equal(await page.locator('#meal-section').isVisible(),false);
  assert.match(await page.locator('#meal-section tbody tr').first().innerText(),/120.*650.*1[\s\u00a0]100.*117.*1[\s\u00a0]988/);
  await page.locator('[data-toggle=meals]').click();assert.equal(await page.locator('.data-table thead').getByText('Завтрак',{exact:true}).count(),0);
  await page.locator('[data-training-cell][data-row="2"]').hover({position:{x:1,y:1}});await page.locator('[data-training-popover]').waitFor({state:'visible'});assert.match(await page.locator('[data-training-popover]').innerText(),/Из приложения силовых.*15.*Дневник \/ вручную.*Велосипед.*100/s);if(out)await page.screenshot({path:path.join(out,'training-sources.png')});await page.locator('[data-training-popover] textarea').fill('Силовая и велосипед');await page.locator('[data-training-form] button[type=submit]').click();await page.waitForFunction(()=>document.querySelector('[data-training-popover]').hidden);assert.equal(diary.training_corrections.some(e=>e.key==='diaryTraining'),false,'Description-only change does not freeze imported calories');await page.locator('[data-training-cell][data-row="2"]').click({position:{x:1,y:1}});await page.locator('[data-training-history]').click();assert.match(await page.locator('[data-diary-detail] .dialog-body').innerText(),/(?=.*Силовая и велосипед)(?=.*Тренер)/s);await page.keyboard.press('Escape');
  const blocksSummary=page.locator('[data-blocks-menu]>summary');
  await page.locator('[data-hide-block=quality]').click();assert.equal(await page.locator('[data-diary-section=quality]').isVisible(),false);
  await blocksSummary.click();await page.locator('[data-block-visibility=quality]').check();assert.equal(await page.locator('[data-diary-section=quality]').isVisible(),true);await page.keyboard.press('Escape');
  await page.locator('[data-hide-block=chart]').click();assert.equal(await page.locator('[data-diary-section=chart]').isVisible(),false);
  await blocksSummary.click();await page.locator('[data-block-visibility=chart]').check();await page.keyboard.press('Escape');
  assert.equal(await page.locator('[data-diary-section=chart]').isVisible(),true);
  assert.equal(await page.locator('#client-notes').isVisible(),false);await blocksSummary.click();await page.locator('[data-block-visibility=client-notes]').check();await page.keyboard.press('Escape');
  await page.locator('[data-note-form] textarea').fill('Незавершённая заметка');await page.locator('[data-hide-block=client-notes]').click();
  await blocksSummary.click();await page.locator('[data-block-visibility=client-notes]').check();await page.keyboard.press('Escape');
  assert.equal(await page.locator('[data-note-form] textarea').inputValue(),'Незавершённая заметка');await page.locator('[data-note-form] textarea').fill('');


  assert.equal(await page.locator('.data-table tbody tr').count(),30);

  assert.equal(await page.locator('.data-table [data-row="1"][data-col="7"]').textContent(),'');
  assert.equal(await page.getByRole('link',{name:/Исторический дневник/}).count(),0);
  await page.locator('[data-client-share]').click();await page.getByRole('heading',{name:'Клиентская ссылка',exact:true}).waitFor();assert.ok(posted.some(p=>p.path.endsWith('/diary/share')&&!JSON.stringify(p.body).includes('Заметка консультации')));await page.getByRole('button',{name:'Закрыть',exact:true}).click();
  assert.match(await page.locator('#energy-summary-section tbody').innerText(),/500,0.*1[\s\u00a0]500,0.*2[\s\u00a0]000,0/s);
  assert.equal(await page.locator('[data-all]').count(),1);
  await page.locator('[data-range-toggle]').click();assert.equal(await page.locator('.header-days').isVisible(),false);
  await page.locator('[data-range-toggle]').click();assert.equal(await page.locator('.header-days').isVisible(),true);
  await page.locator('[data-header-toggle]').click();assert.equal(await page.locator('.app-header').isVisible(),false);
  assert.equal(await page.locator('[data-header-toggle]').isVisible(),true);
  await page.keyboard.press('Escape');assert.equal(await page.locator('.app-header').isVisible(),true);
  await page.keyboard.press('Alt+q');await page.locator('[data-header-toggle]').click();
  assert.equal(await page.locator('.app-header').isVisible(),true);
  assert.equal(await page.locator('.heat .col-resizer').count(),0);
  const heatBox=await page.locator('[data-diary-section=heat]').boundingBox(),qualityBox=await page.locator('[data-diary-section=quality]').boundingBox();
  assert.ok(qualityBox.x>heatBox.x+heatBox.width-1);assert.ok(Math.abs(qualityBox.y-heatBox.y)<2);
  for(const name of ['bju','energy'])await page.locator('[data-toggle='+name+']').click();
  assert.equal(await page.locator('[data-training-cell][data-row="0"]').textContent(),'');
  assert.equal(await page.locator('[data-edit=training][data-row="0"]').evaluate(e=>e.childNodes[0]?.nodeType===Node.TEXT_NODE?e.childNodes[0].textContent:''),'');
  assert.match(await page.locator('[data-training-cell][data-row="1"]').innerText(),/Плавание/);
  assert.match(await page.locator('[data-edit=training][data-row="1"]').innerText(),/≈\s*531/);
  const tableBox=await page.locator('.data-table').boundingBox();assert.ok(tableBox.x+tableBox.width<1440,'All numeric columns fit on desktop');
  if(out)await page.locator('[data-diary-section=daily]').screenshot({path:path.join(out,'expanded-daily.png')});
  assert.equal(await page.locator('.data-table [data-row="0"][data-col="8"]').innerText(),'124');
  assert.equal(await page.locator('.data-table [data-row="0"][data-col="7"]').innerText(),'1 988'.replace(' ',String.fromCharCode(160)));
  await page.locator('[data-edit=training][data-row="1"]').click();
  assert.equal(await page.locator('[data-diary-detail]').evaluate(e=>e.open),false);
  const writesBeforeCancel=posted.length;await page.locator('[data-edit=training][data-row="1"] input').fill('999');
  await page.keyboard.press('Escape');assert.equal(posted.length,writesBeforeCancel);
  await openTrainingHistory(1);
  assert.match(await page.locator('[data-diary-detail] .dialog-body').innerText(),/600,0 общие.*530,5 активные.*БМР.*1[\s\u00a0]344,0/s);
  await page.keyboard.press('Escape');await page.waitForFunction(()=>!document.querySelector('[data-diary-detail]').open);
  await page.locator('[data-edit=training][data-row="0"]').click();
  await page.locator('[data-edit=training][data-row="0"] input').fill('240');
  await page.keyboard.press('Enter');
  await page.waitForFunction(()=>!document.querySelector('[data-edit] input'));
  assert.equal(posted.find(p=>p.body.key==='training').body.date,'2026-11-09');assert.equal(posted.find(p=>p.body.key==='training').body.value,240);
  await page.reload();await page.locator('.heat tbody tr').first().waitFor();

  if(await page.locator('[data-toggle=energy]').getAttribute('aria-pressed')==='false')await page.locator('[data-toggle=energy]').click();
  await openTrainingHistory(0);
  assert.match(await page.locator('[data-diary-detail] .dialog-body').innerText(),/Coach.*240/s);
  await page.keyboard.press('Escape');await page.waitForFunction(()=>!document.querySelector('[data-diary-detail]').open);
  await page.locator('[data-training-cell][data-row="0"]').click({position:{x:1,y:1}});
  await page.locator('[data-training-popover] textarea').fill('Тренировка: Ходьба');
  await page.locator('[data-training-form] button[type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('[data-training-popover]').hidden);
  assert.equal(posted.find(p=>p.body.value==='Тренировка: Ходьба').body.key,'diaryTrainingName');
  assert.equal(await page.locator('[data-training-cell][data-row="0"]').innerText(),'Ходьба');
  assert.match(await page.locator('[data-edit=training][data-row="0"]').innerText(),/240/);
  await blocksSummary.click();await page.locator('[data-block-visibility=client-notes]').uncheck();await page.keyboard.press('Escape');
  await clickHeader('[data-notes-open]');
  assert.equal(await page.locator('#notes-dialog').evaluate(e=>e.open),true);
  assert.match(await page.locator('#notes-dialog [data-notes]').innerText(),/Coach/);
  {const box=await page.locator('#notes-dialog').boundingBox(),viewport=await page.evaluate(()=>document.documentElement.clientWidth);assert.ok(Math.abs(box.x+box.width/2-viewport/2)<=8,'Popup stays centered allowing half a native scrollbar gutter');assert.ok(box.height<600,'Short notes form stays a compact popup');}
  if(out)await page.screenshot({path:path.join(out,'notes-popup.png')});
  await page.locator('[data-note-form] textarea').fill('Следующая консультация');
  await page.locator('[data-note-form] button').click();
  await page.getByText('Сохранено в CRM.',{exact:true}).waitFor();
  await page.locator('[data-notes] summary').first().click();assert.match(await page.locator('[data-notes]').innerText(),/Следующая консультация/);
  await page.keyboard.press('Escape');await page.waitForFunction(()=>!document.querySelector('#notes-dialog').open);
  assert.equal(await page.locator('[data-note-form]').count(),1);assert.equal(await page.locator('#client-notes').isVisible(),false);assert.equal(await page.locator('[data-block-visibility=client-notes]').isChecked(),false);
  await page.locator('[data-diary-view] > #client-notes').waitFor({state:'attached'});
  await clickHeader('[data-notes-open]');await page.mouse.click(10,300);
  await page.waitForFunction(()=>!document.querySelector('#notes-dialog').open);
  await page.locator('[data-chart-settings]').click();
  assert.equal((await page.request.get(origin+'/assets/ui-icons/lucide.svg')).status(),200);
  assert.equal(await page.locator('.chart-color-grid > table').count(),2);
  if(process.env.CHART_SETTINGS_EVIDENCE){mkdirSync(process.env.CHART_SETTINGS_EVIDENCE,{recursive:true});for(const width of [1440,430]){await page.setViewportSize({width,height:1000});await page.locator('.chart-config').screenshot({path:path.join(process.env.CHART_SETTINGS_EVIDENCE,'settings-'+width+'.png')});}await page.setViewportSize({width:1440,height:1000});}

  for(const view of ['points','rawLine','sma'])assert.equal(await page.locator('[data-metric-row=weight-'+view+'] input[type=color]').count(),1);
  assert.equal(await page.locator('[data-metric-row=protein],[data-metric-row=tef],[data-metric-row=deficit]').count(),0);
  await page.locator('[data-chart-settings]').click();
  diary.imported.table_from='2026-11-10';
  await page.reload();await page.locator('.heat tbody tr').first().waitFor();
  assert.match(await page.locator('.data-table tbody tr').first().innerText(),/10 ноя/);
  assert.match(await page.locator('.heat tbody tr').first().innerText(),/9 ноя/);
  delete diary.imported.table_from;
  await page.reload();await page.locator('.heat tbody tr').first().waitFor();

  await page.addStyleTag({content:'[data-admin-header] [data-admin-identity]{display:block}'});
  for(const width of [360,390,430,680,681,700,701,768,850,851,1024,1050,1051,1056,1200,1201,1440,1920]){
    await page.setViewportSize({width,height:1000});await page.evaluate(()=>scrollTo(0,0));await page.evaluate(async()=>{await document.fonts.load('14px Manrope');await document.fonts.ready;});
    assert.equal(await page.evaluate(()=>document.fonts.check('14px Manrope')),true);
    assert.equal(await page.locator('.header-days button').first().evaluate(e=>{const c=getComputedStyle(e);return parseFloat(c.paddingLeft)===0&&parseFloat(c.minHeight)<=24;}),true,'Shared chrome preserves compact day-scale cells');
    {const boxes=await page.locator('[data-admin-brand],.dashboard-app-title,[data-client],.dashboard-actions').evaluateAll(nodes=>nodes.map(e=>{const b=e.getBoundingClientRect();return {center:b.top+b.height/2,right:b.right};}));if(width>=1051)assert.ok(Math.max(...boxes.map(b=>b.center))-Math.min(...boxes.map(b=>b.center))<2,'Desktop header keeps one row');assert.ok(Math.max(...boxes.map(b=>b.right))<=width-40,'Header actions leave room for fixed toggle');}
    {const b=await page.locator('.heat-layout').evaluate(e=>{const t=e.querySelector('.heat').getBoundingClientRect(),s=e.querySelector('.heat-side-controls').getBoundingClientRect();return {tableLeft:t.left,tableRight:t.right,sideLeft:s.left,sideRight:s.right};});assert.ok(width<=700?b.tableLeft>=b.sideRight+3:b.sideLeft>=b.tableRight+3,'Side controls do not overlap data');}
    {const statsFit=await page.locator('.summary-header-tools').evaluate(e=>{const values=['20,2','+25,3','-5,1','22 / 50'],numbers=[...e.querySelectorAll('.scores b')],original=numbers.map(n=>n.textContent);numbers.forEach((n,i)=>n.textContent=values[i]);const spans=[...e.querySelectorAll('.scores>span')],close=e.querySelector('.dashboard-block-close').getBoundingClientRect();const fit=spans.every((n,i)=>n.scrollWidth<=n.clientWidth+1&&n.getBoundingClientRect().right<=(i===spans.length-1?close.left:spans[i+1].getBoundingClientRect().left));numbers.forEach((n,i)=>n.textContent=original[i]);return fit;});assert.ok(statsFit,'Populated DQS statistics fit before the close button at '+width);}
    {const edges=await page.locator('[data-diary-section=daily]').evaluate(e=>({card:e.getBoundingClientRect().right,table:e.querySelector('table').getBoundingClientRect().right}));assert.ok(edges.card-edges.table>=8&&edges.card-edges.table<=14,'Daily surface follows actual table width');}
    {const settings=await page.locator('[data-chart-settings]').boundingBox(),close=await page.locator('[data-hide-block=chart]').boundingBox();assert.ok(settings.x+settings.width<=close.x-4||settings.y>=close.y+close.height+4,'Chart settings and close remain separate at '+width);}
    if(width<=1050){const heat=await page.locator('[data-diary-section=heat]').boundingBox(),quality=await page.locator('[data-diary-section=quality]').boundingBox();assert.ok(quality.y<heat.y,'Stacked quality comes before heatmap');}
    assert.equal(await page.locator('.admin-header-menu').count(),0,'No overflow menu hides actions');
    if(width>=1201){const quality=await page.locator('[data-diary-section=quality]').boundingBox(),summary=await page.locator('.summary').boundingBox();assert.ok(summary.x+summary.width<=quality.x+quality.width-8,'Summary recalculates width after switching to side-by-side');}
    if([360,430,768,1440].includes(width)){const cell=page.locator('[data-training-cell][data-row="2"]');await cell.locator('[data-edit-workout-day]').click();await page.locator('[data-training-popover]').waitFor({state:'visible'});if(out)await page.screenshot({path:path.join(out,width+'-training.png')});if(process.env.TRAINING_EVIDENCE&&[360,1440].includes(width)){mkdirSync(process.env.TRAINING_EVIDENCE,{recursive:true});await page.screenshot({path:path.join(process.env.TRAINING_EVIDENCE,'training-editor-'+width+'.png')});}await page.locator('[data-training-close]').click();await page.evaluate(()=>scrollTo(0,0));}
    if(out){await page.locator('.metabolism-calculator-header').screenshot({path:path.join(out,width+'-metabolism-header.png')});await page.locator('#comparison').screenshot({path:path.join(out,width+'-comparison.png')});await page.locator('.nutrition-grid').screenshot({path:path.join(out,width+'-dqs-tables.png')});await page.evaluate(()=>scrollTo(0,0));}
    if(out)await page.screenshot({path:path.join(out,width+'.png'),fullPage:true});
    if([360,430,768,851,1051,1440].includes(width)){
      const expandedToggle=await page.locator('[data-header-toggle]').boundingBox();
      await page.locator('[data-header-toggle]').click();
      const content=await page.locator('[data-dashboard-content]').boundingBox(),restore=await page.locator('[data-header-toggle]').boundingBox();
      assert.equal(await page.locator('#diary-three-tables').evaluate(e=>getComputedStyle(e).overflowY),'visible','Collapsed view keeps ordinary page scrolling');
      if(width>=851){assert.ok(content.x+content.width<=restore.x-8,'Desktop tables leave a small restore gutter');const summary=await page.locator('.summary').boundingBox();assert.ok(summary.x+summary.width<=restore.x-8,'Quality table uses the narrower desktop card');}
      if(width===1440){for(const selector of ['.summary','.data-table','.heat']){const box=await page.locator(selector).boundingBox();assert.ok(box.x+box.width<=restore.x-8,'Fitting desktop tables end before restore button');}}
      assert.deepEqual(restore,expandedToggle,'Same header toggle keeps its geometry while collapsed');assert.equal(restore.width,29);assert.equal(restore.height,29);
      if(out)await page.screenshot({path:path.join(out,width+'-collapsed.png')});
      await page.locator('[data-header-toggle]').click();
    }
    if(width===360||width===430){
      await blocksSummary.click();
      await page.locator('[data-block-visibility=meal-section]').check();await page.locator('[data-block-visibility=meal-section]').uncheck();assert.equal(await page.locator('#meal-section').isVisible(),false);
      await page.locator('[data-block-visibility=meal-section]').check();assert.equal(await page.locator('#meal-section').isVisible(),true);
      if(out)await page.screenshot({path:path.join(out,width+'-blocks.png')});
      await page.keyboard.press('Escape');assert.equal(await page.locator('[data-blocks-menu]').evaluate(e=>e.open),false);

      const noteCell=page.locator('[data-note-cell][data-row="0"]');await noteCell.click();
      const detail=page.locator('[data-diary-detail]');assert.equal(await detail.getAttribute('aria-label'),'Комментарий · 9 ноя');
      const detailBox=await detail.boundingBox();assert.ok(detailBox.width>=width-2);assert.ok(detailBox.height>=998);
      if(out)await page.screenshot({path:path.join(out,width+'-long-comment.png')});
      await detail.locator('.dialog-body').click();assert.equal(await detail.evaluate(e=>e.open),true);
      await page.evaluate(()=>document.querySelector('[data-diary-metabolism]').dispatchEvent(new CustomEvent('edabalans:metabolism-change')));
      await detail.locator('[data-close]').click();await page.waitForFunction(()=>!document.querySelector('[data-diary-detail]').open&&document.activeElement?.matches('[data-note-cell][data-row="0"]'));assert.equal(await noteCell.evaluate(e=>e===document.activeElement),true);
      await page.locator('[data-cat]').first().click();
      const shortBox=await detail.boundingBox();assert.ok(shortBox.height<500,'Short mobile dialog stays compact after a long dialog');assert.ok(shortBox.width<width);
      if(out)await page.screenshot({path:path.join(out,width+'-short-category.png')});
      await page.mouse.click(0,0);await page.waitForFunction(()=>!document.querySelector('[data-diary-detail]').open);
      await page.evaluate(()=>scrollTo(0,0));
      await clickHeader('[data-notes-open]');
      const box=await page.locator('#notes-dialog').boundingBox();assert.ok(box.width>=width-20);
    if(out)await page.screenshot({path:path.join(out,width+'-notes.png')});
      await page.keyboard.press('Escape');await page.waitForFunction(()=>!document.querySelector('#notes-dialog').open);
      await page.mouse.wheel(250,0);await page.waitForTimeout(100);
      assert.ok(await page.evaluate(()=>scrollX)>0,'Page can scroll horizontally to table columns');
      await page.mouse.wheel(-500,0);await page.waitForTimeout(100);
    }
  }
  await page.locator('[data-header-toggle]').click();
  if(out)await page.screenshot({path:path.join(out,'header-hidden.png')});
  await page.evaluate(()=>scrollTo(0,180));
  const collapsedY=await page.evaluate(()=>scrollY);
  await page.locator('[data-header-toggle]').click();
  assert.equal(await page.evaluate(()=>scrollY),collapsedY,'Restoring header keeps ordinary page position');
  await page.keyboard.press('Alt+q');
  assert.equal(await page.evaluate(()=>scrollY),collapsedY,'Collapsing header keeps ordinary page position');
  await page.keyboard.press('Escape');
  if(await page.locator('[data-toggle=energy]').getAttribute('aria-pressed')==='false')await page.locator('[data-toggle=energy]').click();
  holdTraining=true;
  await page.locator('[data-edit=training][data-row="0"]').click();
  await page.locator('[data-edit=training][data-row="0"] input').fill('241');
  await page.locator('[data-apps]').click();
  await appMenu.getByRole('link',{name:'Силовые',exact:true}).click();assert.equal(new URL(page.url()).pathname,'/admin/client-diary','Navigation is blocked during inline saving');assert.match(await page.locator('.ed-app-switch-inline [role=status]').innerText(),/сохраните|сохранения/);
  await page.waitForFunction(()=>document.querySelector('[data-edit] input')?.disabled===true);
  while(!releaseTraining)await page.waitForTimeout(10);
  holdTraining=false;releaseTraining();
  await page.waitForFunction(()=>!document.querySelector('[data-edit] input'));await page.keyboard.press('Escape');
  await page.evaluate(()=>{window.EdabalansAppContext={canSwitchClient:()=>false};});
  await page.locator('[data-apps]').click();await appMenu.getByRole('link',{name:'Силовые',exact:true}).click();assert.equal(new URL(page.url()).pathname,'/admin/client-diary');assert.match(await page.locator('.ed-app-switch-inline [role=status]').innerText(),/сохраните|сохранения/);await page.keyboard.press('Escape');
  await page.evaluate(()=>{window.EdabalansAppContext={canSwitchClient:()=>true};});
  assert.deepEqual(errors,[]);
  assert.equal((await sectionOrder()).at(-1),'chart','Closing notes keeps chart last');
  await page.locator('[data-training-cell][data-row="1"]').click({position:{x:1,y:1}});
  assert.equal(await page.locator('[data-training-popover] input[name=calories]').inputValue(),'530.5');
  assert.equal(await page.locator('[data-training-form]').evaluate(form=>form.checkValidity()),true,'Fractional import does not block editing');
  await page.locator('[data-training-popover] textarea').fill('Плавание — уточнение');await page.locator('[data-training-form] button[type=submit]').click();await page.waitForFunction(()=>document.querySelector('[data-training-popover]').hidden);
  assert.equal(diary.training_corrections.some(e=>e.date==='2026-11-10'&&e.key==='diaryTraining'),false);
  await page.locator('[data-edit=training][data-row="2"]').click();await page.locator('[data-edit=training][data-row="2"] input').fill('250');await page.keyboard.press('Enter');await page.waitForFunction(()=>!document.querySelector('[data-edit] input'));
  await page.locator('[data-training-cell][data-row="2"]').click({position:{x:1,y:1}});await page.locator('[data-training-source-reset]').click();await page.waitForFunction(()=>document.querySelector('[data-training-popover]').hidden);
  await openTrainingHistory(2);assert.match(await page.locator('[data-diary-detail] .dialog-body').innerText(),/250.*По источникам/s);await page.keyboard.press('Escape');
  delete diary.share_token;await page.reload();await page.locator('.heat tbody tr').first().waitFor();assert.equal(await page.locator('[data-client-share]').isVisible(),true,'Snapshot creation is available even before first publication');
  console.log('PASS dashboard: inline corrections/history, shared CRM notes drawer, header toggles, compact tables and four widths');
}finally{await browser.close();await new Promise(resolve=>server.close(resolve));}
