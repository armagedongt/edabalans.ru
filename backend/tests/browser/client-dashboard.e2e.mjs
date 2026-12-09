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
const card={id,display_name:'Проверка дашборда',notes:[]};
const dqs={state:{data:{start_date:'2026-11-09',days:{1:{p:[1.5],d:[true],updated:123}}}}};
const diary={history_available:true,history_outdated:true,share_token:'a'.repeat(43),imported:{days:[
  {date:'2026-11-09',weight:60,steps:0,activity:'Тренировка: нет'},
  {date:'2026-11-10',training_sessions:[{start:'08:10',type:'Swim',moving_seconds:3600,elapsed_seconds:4500,kcal_total:600,kcal_active:530,active_estimated:true,basal_kcal_day:1344,duration_basis:'elapsed',source_url:'https://example.test/workout'}]}
],energy_summaries:[{start:'2026-11-01',end:'2026-11-07',active:500,resting:1500,total:2000}]},notes:[],training_corrections:[]};
const posted=[];
const server=createServer(async(req,res)=>{
  const url=new URL(req.url,'http://localhost');
  const json=data=>{res.setHeader('Content-Type','application/json');res.end(JSON.stringify(data));};
  if(url.pathname===`/admin/api/apps/metabolism/users/${id}/runtime`)return json({ok:true,version:1,activeVariant:1,variants:{}});
  if(url.pathname.includes('/admin/api/')){
    if(req.method==='POST'){
      let raw='';for await(const chunk of req)raw+=chunk;
      const body=JSON.parse(raw);posted.push({path:url.pathname,body});
      if(url.pathname.endsWith('/training'))diary.training_corrections.push({...body,who:'Coach',at:new Date().toISOString()});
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
  const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.goto(origin+'/admin/client-diary?view=apps&from=leads&user='+id);
  await page.locator('.heat tbody tr').first().waitFor();
  const crmLink=new URL(await page.locator('[data-crm-link]').getAttribute('href'),origin);
  assert.equal(crmLink.pathname,'/admin/client-board/');
  assert.equal(crmLink.searchParams.get('user'),id);
  assert.equal(crmLink.searchParams.get('filter'),'leads');
  assert.match(await page.locator('[data-apps]').innerText(),/Дашборд клиента/);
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
  assert.equal(await page.evaluate(()=>records[0].trainingFact),0);
  assert.equal(await page.evaluate(()=>records[0].kcal),null);
  assert.match(await page.locator('[data-client-links]').innerText(),/Неактуально/);
  assert.equal(await page.getByRole('link',{name:'Ссылка для клиента'}).getAttribute('href'),'https://похудение-это-есть.рф/client-diary-share#'+'a'.repeat(43));
  assert.match(await page.locator('#energy-summary-section tbody').innerText(),/500,0.*1[\s\u00a0]500,0.*2[\s\u00a0]000,0/s);
  await page.locator('[data-toggle=workout]').click();
  assert.match(await page.locator('[data-edit=training][data-row="1"]').innerText(),/≈.*530/);
  await page.locator('[data-edit=training][data-row="1"]').click();
  await page.locator('[data-history]').click();
  assert.match(await page.locator('[data-history-body]').innerText(),/600,0 общие.*530,0 активные.*БМР.*1[\s\u00a0]344,0/s);
  await page.keyboard.press('Escape');await page.waitForFunction(()=>!document.querySelector('#detail-dialog').open);
  await page.locator('[data-edit=training][data-row="0"]').click();
  await page.locator('#detail-dialog input').fill('240');
  await page.locator('#detail-dialog [type=submit]').click();
  await page.waitForFunction(()=>!document.querySelector('#detail-dialog').open);
  assert.equal(posted[0].body.date,'2026-11-09');assert.equal(posted[0].body.value,240);
  await page.reload();await page.locator('.heat tbody tr').first().waitFor();
  assert.equal(await page.evaluate(()=>records[0].training),240);
  await page.locator('[data-toggle=workout]').click();
  await page.locator('[data-edit=training][data-row="0"]').click();
  await page.locator('[data-history]').click();
  assert.match(await page.locator('[data-history-body]').innerText(),/Coach.*240/s);
  await page.keyboard.press('Escape');
  await page.waitForFunction(()=>!document.querySelector('#detail-dialog').open);
  await page.locator('#quality h3').click();
  await page.keyboard.press('Alt+q');assert.equal(await page.locator('[data-capture-exit]').isVisible(),true);
  await page.locator('[data-capture-exit]').click();
  assert.equal(await page.locator('#diary-three-tables').evaluate(e=>e.classList.contains('capture-mode')),false);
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
  const out=process.env.DASHBOARD_EVIDENCE;
  if(out)mkdirSync(out,{recursive:true});
  for(const width of [360,430,768,1440]){
    await page.setViewportSize({width,height:1000});await page.evaluate(()=>scrollTo(0,0));await page.evaluate(()=>document.fonts.ready);
    assert.equal(await page.evaluate(()=>document.fonts.check('14px Manrope')),true);
    if(out)await page.screenshot({path:path.join(out,width+'.png'),fullPage:true});
  }
  await page.evaluate(()=>{window.EdabalansAppContext={canSwitchClient:()=>false};});
  await page.locator('[data-apps]').click();assert.equal(await page.locator('.dashboard-apps').count(),0);
  await page.evaluate(()=>{window.EdabalansAppContext={canSwitchClient:()=>true};});
  assert.deepEqual(errors,[]);
  console.log('PASS production bundle: source join, blanks, training save/reload/history, capture, fonts and four widths');
}finally{await browser.close();await new Promise(resolve=>server.close(resolve));}
