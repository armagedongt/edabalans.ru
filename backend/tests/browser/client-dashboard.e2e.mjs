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
const dqs={state:{data:{start_date:'2026-11-09',days:{1:{p:[1.5],d:[true],updated:123}}}}};
const diary={history_available:true,history_outdated:true,share_token:'a'.repeat(43),imported:{days:[
  {date:'2026-11-09',weight:60.125,steps:12345,kcal:1987.7,protein:123.6,fat:69.3,carbs:199.5,activity:'Тренировка: нет'},
  {date:'2026-11-10',training_sessions:[{start:'08:10',type:'Swim',moving_seconds:3600,elapsed_seconds:4500,kcal_total:600,kcal_active:530,active_estimated:true,basal_kcal_day:1344,duration_basis:'elapsed',source_url:'https://example.test/workout'}]}
],energy_summaries:[{start:'2026-11-01',end:'2026-11-07',active:500,resting:1500,total:2000}]},notes:[{body:'2026-11-09: '+('Заметка консультации\n'.repeat(90)),created_at:'2026-11-09T12:00:00Z',author:'Coach'}],training_corrections:[]};
const posted=[];let holdTraining=false,releaseTraining;
const server=createServer(async(req,res)=>{
  const url=new URL(req.url,'http://localhost');
  const json=data=>{res.setHeader('Content-Type','application/json');res.end(JSON.stringify(data));};
  if(url.pathname===`/admin/api/apps/metabolism/users/${id}/runtime`)return json({ok:true,version:1,activeVariant:1,variants:{}});
  if(url.pathname.includes('/admin/api/')){
    if(req.method==='POST'){
      let raw='';for await(const chunk of req)raw+=chunk;
      const body=JSON.parse(raw);if(holdTraining&&url.pathname.endsWith('/training'))await new Promise(resolve=>{releaseTraining=resolve;});posted.push({path:url.pathname,body});
      if(url.pathname.endsWith('/training'))diary.training_corrections.push({...body,who:'Coach',at:new Date().toISOString()});
      if(url.pathname.endsWith('/notes'))diary.notes.unshift({body:body.body,created_at:'2026-11-10T12:00:00Z',author:'Coach'});
      return json({status:'saved'});
    }
    return json(url.pathname.endsWith('/diary')?diary:url.pathname.includes('/apps/dqs/')?dqs:url.pathname.includes('/apps/strength/')?{state:null}:url.pathname.endsWith('/notes')?diary.notes:url.pathname.includes('/apps/client-')?{users:[],more:false}:card);
  }
  let name=url.pathname==='/admin/client-diary'?'client-dashboard.html':url.pathname.replace(/^\/(?:admin\/static|assets)\//,'').replace(/^\//,'');
  if(name==='dqs-category-rules.js')name='apps/'+name;
  if(name==='brain-logo.png')name='homepage-preview/favicon-no-outline.png';
  try{
    const file=readFileSync(path.join(staticRoot,name));
    res.setHeader('Content-Type',/\.(m?js)$/.test(name)?'text/javascript':name.endsWith('.css')?'text/css':name.endsWith('.html')?'text/html':name.endsWith('.woff2')?'font/woff2':name.endsWith('.svg')?'image/svg+xml':'image/png');
    res.end(file);
  }catch{res.writeHead(404).end();}
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const origin=`http://127.0.0.1:${server.address().port}`,browser=await chromium.launch();
try{
  const out=process.env.DASHBOARD_EVIDENCE;if(out)mkdirSync(out,{recursive:true});
  const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const clickHeader=async selector=>{const target=page.locator(selector);if(!await target.isVisible())await page.locator('.admin-header-menu>summary').click();await target.click();};
  await page.goto(origin+'/admin/client-diary?view=apps&from=leads&user='+id);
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
  const viewSlot=page.locator('.app-header [data-metabolism-view-slot]');
  await viewSlot.getByRole('button',{name:'Вид телефона',exact:true}).click();
  assert.equal(await page.locator('#metabolism-app .workspace').evaluate(e=>e.classList.contains('phone')),true);
  await viewSlot.getByRole('button',{name:'Вид ПК',exact:true}).click();
  assert.equal(await page.locator('#metabolism-app .workspace').evaluate(e=>e.classList.contains('phone')),false);
  assert.equal(posted.length,0,'Opening the dashboard and switching view is read-only');
  assert.equal(await page.locator('[data-total]').textContent(),'4,0');
  assert.equal(await page.locator('.heat tbody tr').count(),30);
  assert.equal(await page.locator('.data-table tbody tr').count(),30);

  assert.equal(await page.locator('.data-table [data-row="1"][data-col="7"]').textContent(),'');
  assert.equal(await page.getByRole('link',{name:/Исторический дневник/}).count(),0);
  assert.equal(await page.getByRole('link',{name:'Ссылка для клиента'}).getAttribute('href'),'https://похудение-это-есть.рф/client-diary-share#'+'a'.repeat(43));
  assert.match(await page.locator('#energy-summary-section tbody').innerText(),/500,0.*1[\s\u00a0]500,0.*2[\s\u00a0]000,0/s);
  assert.equal(await page.locator('[data-all]').count(),1);
  await page.locator('[data-range-toggle]').click();assert.equal(await page.locator('.header-days').isVisible(),false);
  await page.locator('[data-range-toggle]').click();assert.equal(await page.locator('.header-days').isVisible(),true);
  await page.locator('[data-header-toggle]').click();assert.equal(await page.locator('.app-header').isVisible(),false);
  assert.equal(await page.locator('[data-header-restore]').isVisible(),true);
  await page.keyboard.press('Escape');assert.equal(await page.locator('.app-header').isVisible(),true);
  await page.keyboard.press('Alt+q');await page.locator('[data-header-restore]').click();
  assert.equal(await page.locator('.app-header').isVisible(),true);
  assert.equal(await page.locator('.heat .col-resizer').count(),0);
  const heatBox=await page.locator('[data-diary-section=heat]').boundingBox(),qualityBox=await page.locator('[data-diary-section=quality]').boundingBox();
  assert.ok(qualityBox.x>heatBox.x+heatBox.width-1);assert.ok(Math.abs(qualityBox.y-heatBox.y)<2);
  for(const name of ['bju','energy','workout'])await page.locator('[data-toggle='+name+']').click();
  assert.equal(await page.locator('[data-edit=trainingName][data-row="0"]').evaluate(e=>e.childNodes[0]?.nodeType===Node.TEXT_NODE?e.childNodes[0].textContent:''),'');
  assert.equal(await page.locator('[data-edit=training][data-row="0"]').evaluate(e=>e.childNodes[0]?.nodeType===Node.TEXT_NODE?e.childNodes[0].textContent:''),'');
  assert.match(await page.locator('[data-edit=trainingName][data-row="1"]').innerText(),/Swim/);
  assert.match(await page.locator('[data-edit=training][data-row="1"]').innerText(),/≈\s*530/);
  const tableBox=await page.locator('.data-table').boundingBox();assert.ok(tableBox.x+tableBox.width<1440,'All numeric columns fit on desktop');
  if(out)await page.locator('[data-diary-section=daily]').screenshot({path:path.join(out,'expanded-daily.png')});
  assert.equal(await page.locator('.data-table [data-row="0"][data-col="8"]').innerText(),'124');
  assert.equal(await page.locator('.data-table [data-row="0"][data-col="7"]').innerText(),'1 988'.replace(' ',String.fromCharCode(160)));
  await page.locator('[data-edit=training][data-row="1"]').click();
  assert.equal(await page.locator('[data-diary-detail]').evaluate(e=>e.open),false);
  await page.locator('[data-edit=training][data-row="1"] input').fill('999');
  await page.keyboard.press('Escape');assert.equal(posted.length,0);
  await page.locator('[data-row="1"] [data-cell-history=training]').click();
  assert.match(await page.locator('[data-diary-detail] .dialog-body').innerText(),/600,0 общие.*530,0 активные.*БМР.*1[\s\u00a0]344,0/s);
  await page.keyboard.press('Escape');await page.waitForFunction(()=>!document.querySelector('[data-diary-detail]').open);
  await page.locator('[data-edit=training][data-row="0"]').click();
  await page.locator('[data-edit=training][data-row="0"] input').fill('240');
  await page.keyboard.press('Enter');
  await page.waitForFunction(()=>!document.querySelector('[data-edit] input'));
  assert.equal(posted[0].body.date,'2026-11-09');assert.equal(posted[0].body.value,240);
  await page.reload();await page.locator('.heat tbody tr').first().waitFor();

  await page.locator('[data-toggle=workout]').click();
  await page.locator('[data-row="0"] [data-cell-history=training]').click();
  assert.match(await page.locator('[data-diary-detail] .dialog-body').innerText(),/Coach.*240/s);
  await page.keyboard.press('Escape');await page.waitForFunction(()=>!document.querySelector('[data-diary-detail]').open);
  await page.locator('[data-edit=trainingName][data-row="0"]').click();
  await page.locator('[data-edit=trainingName][data-row="0"] input').fill('Ходьба');
  await page.locator('[data-diary-section=daily] h3').click();
  await page.waitForFunction(()=>!document.querySelector('[data-edit] input'));
  assert.equal(posted[1].body.key,'trainingName');assert.equal(posted[1].body.value,'Ходьба');
  assert.match(await page.locator('[data-edit=trainingName][data-row="0"]').innerText(),/Ходьба/);
  assert.match(await page.locator('[data-edit=training][data-row="0"]').innerText(),/240/);
  await clickHeader('[data-notes-open]');
  assert.equal(await page.locator('#notes-drawer').evaluate(e=>e.open),true);
  assert.match(await page.locator('#notes-drawer [data-notes]').innerText(),/Coach/);
  if(out)await page.screenshot({path:path.join(out,'notes-drawer.png')});
  await page.locator('[data-note-form] textarea').fill('Следующая консультация');
  await page.locator('[data-note-form] button').click();
  await page.getByText('Сохранено в CRM.',{exact:true}).waitFor();
  await page.locator('[data-notes] summary').first().click();assert.match(await page.locator('[data-notes]').innerText(),/Следующая консультация/);
  await page.keyboard.press('Escape');await page.waitForFunction(()=>!document.querySelector('#notes-drawer').open);
  assert.equal(await page.locator('[data-note-form]').count(),1);
  await page.locator('[data-diary-view] > #client-notes').waitFor({state:'attached'});
  await clickHeader('[data-notes-open]');await page.mouse.click(10,300);
  await page.waitForFunction(()=>!document.querySelector('#notes-drawer').open);
  await page.locator('[data-chart-settings]').click();
  assert.equal((await page.request.get(origin+'/assets/ui-icons/lucide.svg')).status(),200);
  assert.equal(await page.locator('[data-metric-row=weight] [data-mode=line] use').getAttribute('href'),'/assets/ui-icons/lucide.svg#chart-no-axes-combined');
  await page.locator('[data-metric-row=weight] [data-mode=bars]').click();
  assert.equal(await page.locator('[data-metric-row=weight] [data-mode=bars]').getAttribute('aria-pressed'),'true');
  await page.locator('[data-chart-settings]').click();
  diary.imported.table_from='2026-11-10';
  await page.reload();await page.locator('.heat tbody tr').first().waitFor();
  assert.match(await page.locator('.data-table tbody tr').first().innerText(),/10 ноя/);
  assert.match(await page.locator('.heat tbody tr').first().innerText(),/9 ноя/);
  delete diary.imported.table_from;
  await page.reload();await page.locator('.heat tbody tr').first().waitFor();

  for(const width of [360,390,430,680,681,768,850,851,1024,1050,1051,1056,1200,1201,1440]){
    await page.setViewportSize({width,height:1000});await page.evaluate(()=>scrollTo(0,0));await page.evaluate(()=>document.fonts.ready);
    assert.equal(await page.evaluate(()=>document.fonts.check('14px Manrope')),true);
    assert.equal(await page.locator('.header-days button').first().evaluate(e=>{const c=getComputedStyle(e);return parseFloat(c.paddingLeft)===0&&parseFloat(c.minHeight)<=24;}),true,'Shared chrome preserves compact day-scale cells');
    {const boxes=await page.locator('.dashboard-brand,.dashboard-app-title,[data-client],.dashboard-actions').evaluateAll(nodes=>nodes.filter(e=>e.getClientRects().length).map(e=>{const b=e.getBoundingClientRect();return {control:e.className,center:b.top+b.height/2,right:b.right};}));assert.ok(Math.max(...boxes.map(b=>b.center))-Math.min(...boxes.map(b=>b.center))<2,'Desktop header keeps one row');assert.ok(Math.max(...boxes.map(b=>b.right))<=width,'Header actions fit viewport at '+width+'px '+JSON.stringify(boxes));}
    if(width<=1050){await page.locator('.admin-header-menu>summary').click();const svg=page.locator('.admin-header-more [data-crm-link] svg');assert.ok((await svg.boundingBox()).width<=20,'Moved toolbar icons preserve compact size');if(out)await page.screenshot({path:path.join(out,width+'-menu.png')});await page.keyboard.press('Escape');}
    if(out)await page.screenshot({path:path.join(out,width+'.png'),fullPage:true});
    if([360,430,768,851,1051,1440].includes(width)){
      await page.locator('[data-header-toggle]').click();
      const content=await page.locator('[data-dashboard-content]').boundingBox(),restore=await page.locator('[data-header-restore]').boundingBox();
      assert.equal(await page.locator('#diary-three-tables').evaluate(e=>getComputedStyle(e).overflowY),'visible','Collapsed view keeps ordinary page scrolling');
      if(width>=851){assert.ok(content.x+content.width<=restore.x-8,'Desktop tables leave a small restore gutter');const summary=await page.locator('.summary').boundingBox();assert.ok(summary.x+summary.width<=restore.x-8,'Quality table uses the narrower desktop card');}
      if(width===1440){for(const selector of ['.summary','.data-table','.heat']){const box=await page.locator(selector).boundingBox();assert.ok(box.x+box.width<=restore.x-8,'Fitting desktop tables end before restore button');}}
      assert.equal(restore.width,29);assert.equal(restore.height,29);
      if(out)await page.screenshot({path:path.join(out,width+'-collapsed.png')});
      await page.locator('[data-header-restore]').click();
    }
    if(width===360||width===430){
      const noteCell=page.locator('[data-note-cell][data-row="0"]');await noteCell.click();
      const detail=page.locator('[data-diary-detail]');assert.equal(await detail.getAttribute('aria-label'),'Комментарий · 9 ноя');
      const detailBox=await detail.boundingBox();assert.ok(detailBox.width>=width-2);assert.ok(detailBox.height>=998);
      if(out)await page.screenshot({path:path.join(out,width+'-long-comment.png')});
      await detail.locator('.dialog-body').click();assert.equal(await detail.evaluate(e=>e.open),true);
      await detail.locator('[data-close]').click();await page.waitForFunction(()=>!document.querySelector('[data-diary-detail]').open);assert.equal(await noteCell.evaluate(e=>e===document.activeElement),true);
      await page.locator('[data-cat]').first().click();
      const shortBox=await detail.boundingBox();assert.ok(shortBox.height<500,'Short mobile dialog stays compact after a long dialog');assert.ok(shortBox.width<width);
      if(out)await page.screenshot({path:path.join(out,width+'-short-category.png')});
      await page.mouse.click(0,0);await page.waitForFunction(()=>!document.querySelector('[data-diary-detail]').open);
      await page.evaluate(()=>scrollTo(0,0));
      await clickHeader('[data-notes-open]');
      const box=await page.locator('#notes-drawer').boundingBox();assert.ok(box.width>=width-20);
    if(out)await page.screenshot({path:path.join(out,width+'-notes.png')});
      await page.keyboard.press('Escape');await page.waitForFunction(()=>!document.querySelector('#notes-drawer').open);
      await page.mouse.wheel(250,0);await page.waitForTimeout(100);
      assert.ok(await page.evaluate(()=>scrollX)>0,'Page can scroll horizontally to table columns');
      await page.mouse.wheel(-500,0);await page.waitForTimeout(100);
    }
  }
  await page.locator('[data-header-toggle]').click();
  if(out)await page.screenshot({path:path.join(out,'header-hidden.png')});
  await page.evaluate(()=>scrollTo(0,180));
  const collapsedY=await page.evaluate(()=>scrollY);
  await page.locator('[data-header-restore]').click();
  assert.equal(await page.evaluate(()=>scrollY),collapsedY,'Restoring header keeps ordinary page position');
  await page.keyboard.press('Alt+q');
  assert.equal(await page.evaluate(()=>scrollY),collapsedY,'Collapsing header keeps ordinary page position');
  await page.keyboard.press('Escape');
  await page.locator('[data-toggle=workout]').click();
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
  delete diary.share_token;await page.reload();await page.locator('.heat tbody tr').first().waitFor();assert.equal(await page.locator('[data-client-share]').isVisible(),false,'No client link without a valid prepared share token');
  console.log('PASS dashboard: inline corrections/history, shared CRM notes drawer, header toggles, compact tables and four widths');
}finally{await browser.close();await new Promise(resolve=>server.close(resolve));}
