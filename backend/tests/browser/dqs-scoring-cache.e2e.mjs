import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {readFileSync,mkdirSync} from 'node:fs';
import {createRequire} from 'node:module';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const require=createRequire(import.meta.url);
const {chromium}=process.env.CODEX_NODE_MODULES?require(path.join(process.env.CODEX_NODE_MODULES,'playwright')):await import('playwright');
const staticRoot=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../../app/static');
const read=name=>readFileSync(path.join(staticRoot,name),'utf8');
const legacyRules=read('apps/dqs-category-rules.js').replace(/,diversity:'(?:self|leader|child|none)'/g,'');
const startDate=new Date().toISOString().slice(0,10),day={v:2,p:[1.5,...Array(16).fill(0)],d:[true,false,false,false,false,null,null,null,false,null,null,null,null,null,null,null,null],updated:new Date().toISOString()};
let oldRequests=0,newRequests=0,saved=null,saveFailure=null,loadFailure=null;
const server=createServer((req,res)=>{
  const url=new URL(req.url,'http://fixture');
  if(url.pathname==='/warm'){res.setHeader('Content-Type','text/html');res.end('<script src="/apps/dqs-category-rules.js"></script>');return;}
  if(url.pathname==='/native'){res.setHeader('Content-Type','text/html');res.end('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><script>window.EdabalansIdentity={source:"native",email:"synthetic-dqs@example.test"};</script>'+read('apps/dqs.html'));return;}
  if(url.pathname==='/api/apps/dqs'){
    assert.equal(url.searchParams.get('callback'),null,'native uses the existing JSON response so HTTP status is available');
    assert.match(url.searchParams.get('_')||'',/^\d+$/,'cache-buster retained');
    const saving=url.searchParams.get('action')==='saveDay',failure=saving?saveFailure:loadFailure;
    if(failure==='transport'){req.socket.destroy();return;}
    if(failure==='timeout')return;
    res.setHeader('Content-Type','application/json');
    if(failure===401||failure===503){res.statusCode=failure;res.end(JSON.stringify({detail:failure===401?'Требуется вход в личный кабинет':'Server unavailable'}));return;}
    let payload;
    if(failure)payload={ok:false,error:failure};
    else if(saving){saved=JSON.parse(url.searchParams.get('data'));payload={ok:true,data:saved};}
    else payload={ok:true,email:'synthetic-dqs@example.test',startDate,needsStartDate:false,tutorialCompleted:true,days:[day],version:1};
    res.end(JSON.stringify(payload));return;
  }
  if(url.pathname==='/apps/dqs-category-rules.js'){
    res.setHeader('Content-Type','application/javascript');res.setHeader('Cache-Control','public,max-age=300');
    if(url.search){newRequests++;res.end(read('apps/dqs-category-rules.js'));}else{oldRequests++;res.end(legacyRules);}return;
  }
  if(url.pathname.startsWith('/assets/')||url.pathname.startsWith('/apps/')){
    const name=decodeURIComponent(url.pathname.replace(/^\/(?:assets\/)?/,'')),target=path.resolve(staticRoot,name);
    if(!target.startsWith(staticRoot+path.sep)){res.writeHead(404);res.end();return;}
    try{const mime={'.js':'application/javascript','.css':'text/css','.svg':'image/svg+xml','.woff2':'font/woff2'};res.setHeader('Content-Type',mime[path.extname(target)]||'application/octet-stream');res.end(readFileSync(target));return;}catch{}
  }
  res.writeHead(404);res.end();
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));const origin='http://127.0.0.1:'+server.address().port;
let browser;
try{
  browser=await chromium.launch();const context=await browser.newContext({viewport:{width:1440,height:1000},timezoneId:'UTC'}),page=await context.newPage();
  const reports=[];
  await page.addInitScript({path:path.join(staticRoot,'browser-errors.js')});
  async function expectReports(expected){
    for(let i=0;i<50&&reports.length<expected.length;i++)await page.waitForTimeout(20);
    assert.deepEqual(reports.map(event=>[event.action,event.code]),expected);
    assert.doesNotMatch(JSON.stringify(reports),/synthetic-dqs|unexpected internal detail|PORTION_MUST/);
  }
  await page.goto(origin+'/warm');await page.goto(origin+'/warm');assert.equal(oldRequests,1,'real browser reused the old HTTP cache');
  assert.equal(await page.evaluate(()=>window.EdabalansDqsCategoryRows[0].diversity),undefined);
  await page.goto(origin+'/native');await page.waitForSelector('.dqs-shell');
  assert.equal(newRequests,1,'native loader fetched the versioned metadata');assert.equal(oldRequests,1);
  await page.route('**/api/public/browser-errors',async route=>{
    const event=route.request().postDataJSON();if(event.surface==='dqs'&&event.action.startsWith('app-'))reports.push(event);
    await route.fulfill({status:204});
  });
  assert.equal(await page.evaluate(()=>calcDayTotal(getDayData(1))),4);
  await page.locator('.dqs-counter-btn').nth(1).click();
  for(let i=0;i<60&&!saved;i++)await new Promise(resolve=>setTimeout(resolve,100));
  assert(saved,'ordinary native edit saved its day');assert.equal(saved.p[0],2);assert.equal(saved.d[0],true);assert.equal(saved.d[4],false);assert.equal(saved.d[5],null);
  assert.equal(await page.evaluate(()=>calcDayTotal(getDayData(1))),5);
  await page.setViewportSize({width:390,height:900});
  saveFailure='transport';await page.locator('.dqs-counter-btn').nth(1).click();
  const status=page.locator('.dqs-save-status');const retry=page.getByRole('button',{name:'Повторить сохранение',exact:true});
  await retry.waitFor();assert.match(await status.innerText(),/VPN/);
  assert.ok(await status.evaluate(node=>node.scrollWidth<=node.clientWidth),'failure text and retry fit at mobile width');
  assert.equal(saved.p[0],2,'failed request must not claim persistence');
  await expectReports([['app-save','network']]);
  await page.evaluate(()=>saveDayToServer(currentDay));
  await expectReports([['app-save','network']]);
  const cached=await page.evaluate(()=>loadLocalDay(currentUser.email,currentDay));
  assert.equal(cached.p[0],2.5,'unsaved edit stays in the local day');
  saveFailure=null;await page.evaluate(()=>saveDayToServer(currentDay));await status.filter({hasText:'Сохранено'}).waitFor();
  assert.equal(saved.p[0],2.5,'internal retry succeeded without resetting the incident manually');
  saveFailure='transport';await page.locator('.dqs-counter-btn').nth(1).click();await retry.waitFor();
  await expectReports([['app-save','network'],['app-save','network']]);
  saveFailure=401;await retry.click();await status.filter({hasText:'Сессия входа закончилась'}).waitFor();
  saveFailure='PORTION_MUST_BE_HALF_STEP';await retry.click();await status.filter({hasText:'Порции должны'}).waitFor();
  assert.doesNotMatch(await status.innerText(),/VPN|PORTION_MUST/);
  saveFailure=503;await retry.click();await status.filter({hasText:'Не удалось получить ответ от сервера'}).waitFor();
  await expectReports([['app-save','network'],['app-save','network'],['app-save','server']]);
  saveFailure='unexpected internal detail';await retry.click();await status.filter({hasText:'Неизвестная ошибка. Напишите мне.'}).waitFor();
  assert.doesNotMatch(await status.innerText(),/VPN|unexpected internal detail/);
  await expectReports([['app-save','network'],['app-save','network'],['app-save','server'],['app-save','unknown']]);
  saveFailure='timeout';await retry.click();await status.filter({hasText:'Сервер не ответил вовремя'}).waitFor({timeout:20000});
  await expectReports([['app-save','network'],['app-save','network'],['app-save','server'],['app-save','unknown'],['app-save','timeout']]);
  saveFailure=null;await retry.click();await status.filter({hasText:'Сохранено'}).waitFor();
  assert.equal(saved.p[0],3,'retry saves the preserved pending day');
  await expectReports([['app-save','network'],['app-save','network'],['app-save','server'],['app-save','unknown'],['app-save','timeout']]);
  loadFailure='Для этого email нет доступа к приложению';await page.goto(origin+'/native');await page.getByText(loadFailure,{exact:true}).waitFor();
  loadFailure=401;await page.goto(origin+'/native');await page.getByText('Требуется вход в личный кабинет',{exact:true}).waitFor();
  loadFailure=503;await page.goto(origin+'/native');await page.getByText('Server unavailable',{exact:true}).waitFor();
  await expectReports([['app-save','network'],['app-save','network'],['app-save','server'],['app-save','unknown'],['app-save','timeout'],['app-load','server']]);
  loadFailure='transport';await page.goto(origin+'/native');await page.getByText('Ошибка связи с сервисом',{exact:true}).waitFor();
  await expectReports([['app-save','network'],['app-save','network'],['app-save','server'],['app-save','unknown'],['app-save','timeout'],['app-load','server'],['app-load','network']]);
  loadFailure=null;await page.goto(origin+'/native');await page.waitForSelector('.dqs-shell');
  // Saving must not replace the date, even with the calendar open.
  const feedback=await browser.newPage({viewport:{width:375,height:812},timezoneId:'UTC'});
  feedback.setDefaultTimeout(5000);
  await feedback.goto(origin+'/native');
  const dateButton=feedback.locator('.dqs-chip-date');
  const dayIndex=feedback.locator('.dqs-day-index');
  await dayIndex.waitFor();
  await feedback.evaluate(()=>document.fonts.ready);
  const initialDay=await dayIndex.boundingBox();
  assert.ok(initialDay);
  const responses=await feedback.evaluate(()=>{
    const row=document.querySelector('.dqs-table tbody tr');
    const plus=row.querySelectorAll('.dqs-counter-btn')[1];
    const points=row.querySelector('.dqs-total');
    const jump=()=>points.getAnimations({subtree:true}).some(a=>
      a.effect.getKeyframes().some(k=>k.transform?.includes('translateY')));
    plus.click();
    const changed=jump();
    for(let i=0;i<4;i++)plus.click(); // 4 fruit portions, fifth portion earns zero.
    const before=points.textContent.trim();
    for(const animation of points.getAnimations({subtree:true}))animation.cancel();
    plus.click();
    const same=jump();
    const after=points.textContent.trim();
    const toggle=document.querySelector('.dq-shared input');
    toggle.click();
    document.querySelector('.dqs-check').click();
    const flashing=[...document.querySelectorAll('.dqs-cat-pill')].some(n=>n.getAnimations().length);
    return {changed,same,before,after,flashing};
  });
  assert.deepEqual(await dayIndex.boundingBox(),initialDay,'pending save keeps day number in place');
  await dateButton.click();
  await feedback.locator('.dq-today').waitFor();
  await feedback.locator('.dqs-save-status[data-state=saved]').waitFor();
  assert.deepEqual(await dayIndex.boundingBox(),initialDay,'saved day stays visible');
  assert.equal(responses.before,'8,0');
  assert.equal(responses.after,responses.before);
  assert.ok(responses.changed && responses.same,'category score moves even when the portion earns zero');
  assert.equal(responses.flashing,false,'diversity does not flash category labels');
  await feedback.close();
  // Isolated client: changing the calendar must never redirect a pending write to the visible day.
  const phone=await browser.newPage({viewport:{width:390,height:780},timezoneId:'UTC',reducedMotion:'reduce'});
  phone.setDefaultTimeout(4500);
  const writes=[],yesterday=new Date(Date.now()-86400000).toISOString().slice(0,10);
  let scenario='offline',serverDay=day;
  const outgoing=[];
  await phone.route('**/api/apps/dqs*',async route=>{
    const params=new URL(route.request().url()).searchParams;
    if(params.get('action')==='openUser')return route.fulfill({json:{ok:true,email:'phone@example.test',startDate:yesterday,
      needsStartDate:false,tutorialCompleted:true,days:[serverDay],version:1}});
    assert.equal(params.get('email'),'phone@example.test');
    writes.push(params.get('day'));
    outgoing.push(JSON.parse(params.get('data')));
    if(scenario==='offline')return route.fulfill({status:503,json:{detail:'unavailable'}});
    if(scenario==='concurrent')return route.fulfill({json:{ok:false,error:'DQS_DAY_CHANGED',current:day}});
    return route.fulfill({json:{ok:true,data:JSON.parse(params.get('data'))}});
  });
  await phone.goto(origin+'/native');
  const controls=phone.locator('.dqs-counter-btn'),values=phone.locator('.dqs-counter-value');
  await controls.first().click();
  assert.equal(await phone.evaluate(()=>Boolean(dirtyDays[currentDay])),false);
  await phone.locator('.dqs-segment-btn').last().click();
  await phone.locator('.dqs-header-help').click();
  assert.match(await phone.locator('.dqs-chip-date').innerText(),/\d+ [а-я]{3}/);
  assert.equal(await phone.locator('.dq-demo-value').innerText(),'2');
  for(let i=0;i<3;i++)await phone.locator('.dqs-tutorial-next').click();
  assert.match(await phone.locator('.dqs-tutorial-title').innerText(),/DQS за день/);
  await phone.locator('.dqs-tutorial-next').click();
  await phone.locator('.dqs-tutorial-next').click();
  assert.match(await phone.locator('.dqs-tutorial-note').innerText(),/Первая неделя/);
  assert.ok(await phone.locator('.dq-open-stats').isVisible());
  await phone.locator('.dq-prev').click();
  assert.ok(await phone.locator('.dqs-table').isVisible());
  await phone.locator('.dqs-tutorial-close').click();
  await phone.locator('.dqs-score-cell').first().waitFor();
  await phone.locator('.dqs-score-cell').first().click();
  assert.equal(await phone.locator('#dqs-modal-overlay').count(),0);
  assert.equal(await phone.locator('.dqs-score-cell[role=button],.dqs-score-cell[onclick]').count(),0);
  await phone.locator('.dq-open-stats').click();
  const period=phone.locator('.dq-period'),weeks=phone.locator('.dq-weeks');
  assert.equal(await weeks.locator('button').count(),2);
  await period.click();
  await phone.keyboard.press('Escape');
  assert.ok(await weeks.isHidden());
  assert.equal(await period.getAttribute('aria-expanded'),'false');
  assert.equal(await phone.locator('.dq-chart [role=img]').count(),2,'tomorrow is editable but outside history');
  assert.match(await phone.locator('.dq-hint').innerText(),/1 из 2/);
  const mean=await phone.evaluate(()=>formatScore(calcDayTotal(appDays[0])));
  assert.equal(await phone.locator('.dq-average b').innerText(),mean);
  await period.click();
  await phone.keyboard.press('ArrowDown');
  await phone.keyboard.press('Enter');
  assert.match(await period.innerText(),/Неделя 1/);
  assert.ok(await weeks.isHidden());
  assert.equal(await phone.locator('.dq-average b').innerText(),mean);
  await phone.locator('#dqs-modal-ok').click();
  assert.deepEqual(writes,[]);
  await phone.locator('.dqs-segment-btn').first().click();
  await phone.emulateMedia({reducedMotion:'no-preference'});
  await phone.locator('.dqs-chip-date').click();
  assert.ok(await phone.locator('.dq-corner svg').isVisible());
  await phone.locator('.dq-corner').click();
  await phone.locator('.dqs-navbtn').first().click();
  await phone.locator('[data-dq-count]').first().waitFor();
  await phone.locator('[data-dq-count]').first().waitFor({state:'detached'});
  assert.equal(await values.first().innerText(),'1,5');
  await phone.locator('.dqs-chip-date').click();
  await phone.locator('.dq-today').click();
  assert.equal(await phone.evaluate(()=>currentDay),2);
  assert.deepEqual(writes,[]);
  await phone.locator('.dqs-header-help').click();
  const sample=phone.locator('.dq-demo-value');
  await phone.locator('.dq-outline').click();
  assert.ok(await sample.isVisible());
  await sample.filter({hasText:/^2$/}).waitFor();
  await phone.locator('.dq-replay').click();
  assert.equal(await sample.innerText(),'0');
  await sample.filter({hasText:/^0,5$/}).waitFor();
  await phone.mouse.click(15,735);
  await phone.locator('#dqs-tutorial-overlay').waitFor({state:'detached'});
  await phone.emulateMedia({reducedMotion:'reduce'});
  assert.deepEqual(writes,[]);
  assert.deepEqual(await phone.locator('.dq-shared').evaluateAll(nodes=>nodes.map(node=>node.rowSpan)),[2,3]);
  const positionBefore=await controls.last().boundingBox();
  await controls.nth(1).click();
  assert.deepEqual(await controls.last().boundingBox(),positionBefore);
  assert.equal(await controls.nth(1).evaluate(b=>b===document.activeElement),true);
  await phone.locator('.dqs-chip-date').click();
  await phone.locator('.dq-day[data-n="1"]').click();
  const statusPhone=phone.locator('.dqs-save-status');
  await statusPhone.filter({hasText:'День №2'}).waitFor();
  scenario='ok';
  await statusPhone.locator('button').click();
  await statusPhone.filter({hasText:'Сохранено'}).waitFor();
  assert.deepEqual(writes,['2','2']);
  assert.equal(await values.first().innerText(),'1,5');
  scenario='concurrent';
  await controls.nth(1).click();
  await statusPhone.getByText('Сравнить записи').click();
  await phone.locator('#dq-remote').click();
  assert.equal(await values.first().innerText(),'1,5');
  assert.deepEqual(writes,['2','2','1']);
  assert.deepEqual(outgoing.map(item=>item.baseUpdated),['','',day.updated]);
  scenario='offline';
  await controls.nth(1).click();
  await statusPhone.filter({hasText:'День №1'}).waitFor();
  scenario='ok';
  await phone.reload();
  await statusPhone.filter({hasText:'Сохранено'}).waitFor();
  assert.deepEqual(writes.slice(-2),['1','1']);
  assert.equal(outgoing.at(-1).baseUpdated,day.updated);
  scenario='offline';
  await controls.nth(1).click();
  await statusPhone.filter({hasText:'День №2'}).waitFor();
  serverDay={...day,updated:new Date(Date.now()+10000).toISOString()};
  const previousCount=writes.length;
  scenario='ok';
  await phone.route('**/api/apps/dqs*',async route=>{
    const params=new URL(route.request().url()).searchParams;
    if(params.get('action')!=='openUser')return route.fallback();
    return route.fulfill({json:{ok:true,email:'phone@example.test',startDate:yesterday,
      needsStartDate:false,tutorialCompleted:true,days:[day,serverDay],version:2}});
  });
  await phone.reload();
  await statusPhone.getByText('Сравнить записи').click();
  assert.equal(writes.length,previousCount);
  await phone.locator('#dq-local').click();
  await statusPhone.filter({hasText:'Сохранено'}).waitFor();
  assert.equal(outgoing.at(-1).baseUpdated,serverDay.updated);
  assert.equal(outgoing.at(-1).p[0],0.5);
  await phone.evaluate(()=>{Storage.prototype.setItem=()=>{throw new Error('storage unavailable');};});
  scenario='offline';
  await controls.nth(1).click();
  await statusPhone.filter({hasText:'Не закрывайте вкладку'}).locator('button').waitFor();
  assert.doesNotMatch(await statusPhone.innerText(),/осталась на устройстве/);
  await phone.close();
  // The shortened second week has a different mean from the first and from the full period.
  const history=await browser.newPage({viewport:{width:390,height:780},timezoneId:'UTC',reducedMotion:'reduce'});
  history.setDefaultTimeout(4500);
  const twoWeeks=Array.from({length:9},(_,i)=>({...day,p:[[0.5,1,1,1,1,1,2,2,3][i],...Array(16).fill(0)]}));
  await history.route('**/api/apps/dqs*',route=>{
    assert.equal(new URL(route.request().url()).searchParams.get('action'),'openUser');
    return route.fulfill({json:{ok:true,email:'stats@example.test',tutorialCompleted:true,version:1,
      startDate:new Date(Date.now()-8*86400000).toISOString().slice(0,10),needsStartDate:false,days:twoWeeks}});
  });
  await history.goto(origin+'/native');
  await history.locator('.dqs-segment-btn').last().click();
  await history.locator('.dq-open-stats').click();
  const avg=history.locator('.dq-average b'),bars=history.locator('.dq-chart [role=img]');
  const expectedMeans=await history.evaluate(days=>{
    const scores=days.map(calcDayTotal);
    const mean=list=>formatScore(list.reduce((sum,n)=>sum+n,0)/list.length);
    return [mean(scores),mean(scores.slice(0,7)),mean(scores.slice(7))];
  },twoWeeks);
  assert.equal(new Set(expectedMeans).size,3);
  assert.equal(await avg.innerText(),expectedMeans[0]);
  assert.equal(await bars.count(),9);
  for(const [index,length] of [[1,7],[2,2],[0,9]]){
    await history.locator('.dq-period').click();
    await history.locator('.dq-weeks button').nth(index).click();
    assert.equal(await bars.count(),length);
    assert.equal(await avg.innerText(),expectedMeans[index]);
  }
  await history.close();
  // The course can request its required tutorial before the diary and its start date are ready.
  const lesson=await browser.newPage({viewport:{width:390,height:780},timezoneId:'UTC',reducedMotion:'reduce'});
  lesson.setDefaultTimeout(5000);
  const courseActions=[];
  let releaseOpen;
  const gate=new Promise(resolve=>{releaseOpen=resolve;});
  await lesson.route('**/api/apps/dqs*',async route=>{
    const params=new URL(route.request().url()).searchParams;
    const action=params.get('action');
    courseActions.push(action);
    if(action==='openUser'){
      await gate;
      return route.fulfill({json:{ok:true,email:'lesson@example.test',startDate:'',needsStartDate:true,
        tutorialCompleted:false,days:[],version:1}});
    }
    if(action==='setStartDate')return route.fulfill({json:{ok:true,startDate:params.get('startDate')}});
    assert.equal(action,'completeTutorial');
    return route.fulfill({json:{ok:true,completed:true}});
  });
  await lesson.goto(origin+'/native',{waitUntil:'domcontentloaded'});
  await lesson.waitForFunction(()=>typeof window.EdabalansDqsOpenTutorial==='function');
  await lesson.evaluate(()=>{
    // A previous dismissal suppresses auto-open. Only the single course request should replay.
    localStorage.setItem(TUTORIAL_PREFIX+'lesson@example.test','1');
    window.completionCount=0;
    window.addEventListener('edabalans:app-completed',()=>window.completionCount++);
    window.EdabalansDqsOpenTutorial();
  });
  assert.equal(await lesson.locator('#dqs-tutorial-overlay').count(),0);
  releaseOpen();
  await lesson.locator('#dqs-start-date').waitFor();
  assert.equal(await lesson.evaluate(()=>tutorialWasSeen()),true);
  assert.equal(await lesson.locator('#dqs-tutorial-overlay').count(),0);
  assert.deepEqual(courseActions,['openUser']);
  await lesson.getByRole('button',{name:'Продолжить'}).click();
  await lesson.locator('.dq-demo-value').waitFor();
  for(let i=0;i<5;i++)await lesson.locator('.dqs-tutorial-next').click();
  await lesson.locator('.dq-open-stats').waitFor();
  assert.equal(await lesson.evaluate(()=>window.completionCount),0);
  await lesson.locator('.dqs-tutorial-next').click();
  await lesson.waitForFunction(()=>window.completionCount===1);
  assert.deepEqual(courseActions,['openUser','setStartDate','completeTutorial']);
  await lesson.locator('#dqs-tutorial-overlay').waitFor({state:'detached'});
  assert.equal(new URL(lesson.url()).pathname,'/native');
  await lesson.close();
  // An old openUser snapshot may still match the user's undo while a previous save is committing.
  const undo=await browser.newPage({timezoneId:'UTC',reducedMotion:'reduce'});
  undo.setDefaultTimeout(5000);
  const revisions=[];
  let finishSave;
  const lateCommit=new Promise(resolve=>{finishSave=resolve;});
  await undo.route('**/api/apps/dqs*',async route=>{
    const params=new URL(route.request().url()).searchParams;
    if(params.get('action')==='openUser')return route.fulfill({json:{ok:true,email:'undo@example.test',
      startDate,needsStartDate:false,tutorialCompleted:true,days:[day],version:1}});
    assert.equal(params.get('action'),'saveDay');
    revisions.push(JSON.parse(params.get('data')));
    if(revisions.length===1){
      await lateCommit;
      return route.abort().catch(()=>{});
    }
    const current={...day,p:[2,...day.p.slice(1)],updated:new Date(Date.parse(day.updated)+1000).toISOString()};
    if(revisions.length===2)return route.fulfill({json:{ok:false,error:'DQS_DAY_CHANGED',current}});
    assert.equal(revisions.at(-1).baseUpdated,current.updated);
    return route.fulfill({json:{ok:true,data:{...day,updated:new Date(Date.parse(day.updated)+2000).toISOString()}}});
  });
  await undo.goto(origin+'/native');
  const sent=undo.waitForRequest(r=>new URL(r.url()).searchParams.get('action')==='saveDay');
  await undo.locator('.dqs-counter-btn').nth(1).click();
  await sent;
  await undo.locator('.dqs-counter-btn').first().click();
  assert.equal(await undo.locator('.dqs-counter-value').first().innerText(),'1,5');
  await undo.reload();
  finishSave();
  await undo.getByText('Сравнить записи',{exact:true}).click();
  assert.deepEqual(revisions.map(x=>x.p[0]),[2,1.5]);
  await undo.locator('#dq-local').click();
  await undo.locator('.dqs-save-status').filter({hasText:'Сохранено'}).waitFor();
  assert.deepEqual(revisions.map(x=>x.p[0]),[2,1.5,1.5]);
  await undo.close();
  // Two tabs start from one version, then independently edit the same day offline.
  const pair=await browser.newContext({timezoneId:'UTC'}),tabs=await Promise.all([pair.newPage(),pair.newPage()]);
  saveFailure=503;
  for(const tab of tabs){
    tab.setDefaultTimeout(5000);
    await tab.goto(origin+'/native');
    await tab.locator('.dqs-shell').waitFor();
  }
  await tabs[0].locator('.dqs-counter-btn').nth(1).click();
  await tabs[1].locator('.dqs-counter-btn').nth(3).click();
  await tabs[1].locator('.dqs-save-status button').waitFor();
  const first=tabs[0];
  await first.reload();
  await first.locator('.dqs-save-status button').click();
  assert.equal(await first.locator('#dq-draft option').count(),2);
  const variants=await first.evaluate(()=>[getDayData(1),otherDrafts[1][0].data].map(d=>d.p.slice(0,2)));
  assert.deepEqual(variants.slice().sort(),[[1.5,0.5],[2,0]]);
  await first.locator('#dq-draft').selectOption('1');
  saveFailure=null;
  await first.locator('#dq-local').click();
  await first.locator('.dqs-save-status').filter({hasText:'Сохранено'}).waitFor();
  assert.deepEqual(saved.p.slice(0,2),variants[1]);
  await tabs[1].evaluate(()=>saveDayToServer(1));
  assert.match(await tabs[1].locator('.dqs-save-status').innerText(),/выбрана другая версия/);
  assert.deepEqual(saved.p.slice(0,2),variants[1]);
  await pair.close();
  if(process.env.QA_OUT){mkdirSync(process.env.QA_OUT,{recursive:true});for(const width of[390,1440]){await page.setViewportSize({width,height:1000});await page.screenshot({path:path.join(process.env.QA_OUT,'native-'+width+'.png'),fullPage:true});}}
  console.log('PASS: real old HTTP cache, versioned native metadata, diversity preserved through ordinary edit/save');
}finally{await browser?.close();await new Promise(resolve=>server.close(resolve));}
