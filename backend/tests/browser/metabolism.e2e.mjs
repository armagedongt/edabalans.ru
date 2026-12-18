import assert from 'node:assert/strict'
import http from 'node:http'
import path from 'node:path'
import {fileURLToPath} from 'node:url'
const staticRoot=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../../app/static')
import { readFile, mkdir } from 'node:fs/promises'

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE_URL || 'playwright')
const html = await readFile(new URL('../../app/static/apps/metabolism.html', import.meta.url), 'utf8')
const oldHtml = await readFile(new URL('../../app/static/apps/metabolism-old.html', import.meta.url), 'utf8')
const personJs = await readFile(new URL('../../app/static/questionnaire-person.js', import.meta.url), 'utf8')
const seed = {gender:'Женщина',age:35,height:170,weight:80,fat_percent:30,protein:100,steps:6000,active_steps_percent:50,train_week:0,deficit:300}
let state, coachState, puts, conflict = false, putDelay = 0, saveFailure = null, archivedLoadFailure = false, accessRefusal = false
function reset(variants = {'1': {...seed}, '2': {...seed,steps:10000}, '3': {...seed,steps:10000,train_week:1400,_name:'Тренировки +'}}) {
  state = {ok:true,version:1,activeVariant:1,variants,name:'Тестовый аккаунт',email:'client@example.test',personParameters:{gender:'Мужчина',age:40,height:180,weight:90}}
  coachState=structuredClone(state);coachState.variants['1']={...coachState.variants['1'],steps:777}
  puts = []; conflict = false; putDelay = 0; saveFailure = null
}
reset()
const server = http.createServer(async (req,res) => {
  if (req.url === '/api/apps/metabolism' || req.url.startsWith('/admin/api/apps/metabolism/users/')) {
    res.setHeader('Content-Type','application/json')
    const coach=req.headers['x-test-coach']==='1'&&!req.url.startsWith('/admin/');const current=coach?coachState:state
    if(req.method === 'GET'){if(archivedLoadFailure){res.statusCode=503;return res.end('unavailable')}if(accessRefusal)return res.end(JSON.stringify({ok:false,error:'Калькулятор откроется после нужного этапа курса'}));return res.end(JSON.stringify(current))}
    let raw = ''; for await (const chunk of req) raw += chunk
    const body = JSON.parse(raw); puts.push(body)
    await new Promise(resolve => setTimeout(resolve, putDelay))
    if(saveFailure){res.statusCode=saveFailure.status;return res.end(saveFailure.body)}
    if(conflict || body.version !== current.version) {res.statusCode=409;return res.end(JSON.stringify({ok:false,error:'Конфликт версий'}))}
    const next={...current,...body,variants:{...current.variants,...body.variants},version:current.version+1};if(coach)coachState=next;else state=next
    return res.end(JSON.stringify(next))
  }
  if(req.url==='/metabolism-embedded'){res.setHeader('Content-Type','text/html; charset=utf-8');return res.end('<!doctype html><meta charset="utf-8"><div data-edabalans-app="metabolism"></div><script src="/embed.js"></script>')}
  if(req.url.split('?')[0]==='/apps/metabolism.html'){res.setHeader('Content-Type','text/html; charset=utf-8');return res.end(html)}
  if(req.url.split('?')[0]==='/embed.js'){res.setHeader('Content-Type','text/javascript');return res.end(await readFile(path.join(staticRoot,'embed.js')))}
  if(req.url==='/api/account-auth/session'){res.setHeader('Content-Type','application/json');return res.end(JSON.stringify({authenticated:true,email:'client@example.test'}))}
  if(req.url==='/api/apps/manager/context'){res.setHeader('Content-Type','application/json');return res.end(JSON.stringify({ok:true,can_manage:false}))}
  if(req.url.startsWith('/assets/')){try{const name=req.url.split('?')[0].slice(8);const data=await readFile(path.join(staticRoot,name));res.setHeader('Content-Type',/\.m?js$/.test(name)?'text/javascript':name.endsWith('.css')?'text/css':name.endsWith('.svg')?'image/svg+xml':'font/woff2');return res.end(data)}catch{res.writeHead(404);return res.end()}}
  res.setHeader('Content-Type','text/html; charset=utf-8'); res.end(req.url==='/metabolism-old'?oldHtml:html)
})
await new Promise(resolve => server.listen(0,'127.0.0.1',resolve))
const url = `http://127.0.0.1:${server.address().port}/metabolism`
const browser = await chromium.launch({headless:true})
const page = await browser.newPage({viewport:{width:1920,height:837}})
const errors=[]; page.on('pageerror', error=>errors.push(error.message))
async function recordReports(target){
  const reports=[];
  await target.addInitScript({path:path.join(staticRoot,'browser-errors.js')});
  await target.route('**/api/public/browser-errors',async route=>{
    const event=route.request().postDataJSON();if(event.surface==='metabolism'&&(event.action.startsWith('app-')||event.action==='mount'))reports.push(event);
    await route.fulfill({status:204});
  });
  return async expected=>{
    for(let i=0;i<50&&reports.length<expected.length;i++)await target.waitForTimeout(20);
    assert.deepEqual(reports.map(event=>[event.action,event.code]),expected);
    assert.doesNotMatch(JSON.stringify(reports),/client@example|private internal detail|unexpected internal detail/);
  };
}
const expectReports=await recordReports(page);
async function waitForWrites(count){
  const deadline=Date.now()+10000;
  while(puts.length<count){if(Date.now()>deadline)throw Error('Expected save request did not arrive');await page.waitForTimeout(20)}
}
async function load(){await page.goto(url);await page.locator('[data-metabolism-ready]').waitFor()}
async function saved(){await page.locator('.calc-save-status').waitFor({state:'hidden'})}
async function enterCardio(manualMax){
  await page.locator('.training-fold summary').click()
  for(const [field,value] of Object.entries({pulse:'140',rest:'60',minutes:'40',vo2:'42'})){
    await page.locator('#cardio-'+field).fill(value)
  }
  assert.equal(await page.locator('#cardio-hour').innerText(),'—')
  if(manualMax)await page.locator('#cardio-max').fill(manualMax)
  else await page.locator('#cardio-estimate-max').click()
}
async function capture(name){if(process.env.QA_OUT){await mkdir(process.env.QA_OUT,{recursive:true});await page.screenshot({path:`${process.env.QA_OUT}/${name}.png`,fullPage:true})}}
try {
  await load()
  assert.equal(await page.getByRole('link',{name:'Личный кабинет'}).getAttribute('href'),'/lk')
  assert.equal(await page.getByRole('button',{name:'Вид телефона',exact:true}).count(),0)
  assert.equal(await page.locator('[data-person=weight]').inputValue(),'80', 'saved variant wins over questionnaire')
  assert.equal(await page.locator('#personal').evaluate(node=>node.open),true)
  await page.locator('#personal summary').click()
  assert.equal(await page.locator('#personal').evaluate(node=>node.open),false)
  await page.locator('#personal summary').click()
  assert.equal(await page.locator('#personal').evaluate(node=>node.open),true)
  const weeklyBeforeCardio=await page.locator('#training').inputValue()
  await enterCardio('195')
  assert.equal(await page.locator('#cardio-hour').innerText(),'560 ккал/ч')
  await page.locator('#cardio-estimate-max').click()
  assert.equal(await page.locator('#cardio-max').inputValue(),'183.5')
  assert.equal(await page.locator('#cardio-result').innerText(),'408 ккал')
  assert.equal(await page.locator('#cardio-hour').innerText(),'612 ккал/ч')
  assert.equal(await page.locator('#cardio-total').innerText(),'408 ккал')
  await page.locator('#cardio-max').fill('195')
  assert.equal(await page.locator('#cardio-hour').innerText(),'560 ккал/ч')
  await page.locator('#cardio-max').fill('59')
  assert.match(await page.locator('#cardio-error').innerText(),/выше пульса в покое/)
  assert.equal(await page.locator('#cardio-hour').innerText(),'—')
  await page.locator('#cardio-max').fill('130')
  assert.match(await page.locator('#cardio-error').innerText(),/максимальным \(130 уд\/мин\)/)
  assert.equal(await page.locator('#cardio-hour').innerText(),'—')
  await page.locator('#cardio-estimate-max').click()
  await page.locator('#cardio-minutes').fill('')
  assert.equal(await page.locator('#cardio-hour').innerText(),'612 ккал/ч')
  assert.equal(await page.locator('#cardio-result').innerText(),'—')
  await page.locator('#cardio-minutes').fill('40')
  assert.equal(await page.locator('#training').inputValue(),weeklyBeforeCardio)
  await page.locator('#cardio-pulse').fill('59')
  assert.equal(await page.locator('#cardio-result').innerText(),'—')
  assert.match(await page.locator('#cardio-error').innerText(),/между пульсом в покое/)
  await page.locator('.training-fold summary').click()
  assert.equal(await page.locator('#cardio-result').innerText(),'—')
  assert.equal(await page.getByRole('button',{name:/скриншот/i}).count(),0)
  assert.deepEqual(await page.locator('.bar [data-energy-part]').evaluateAll(segments=>segments.map(segment=>segment.dataset.energyPart)),['bmrRaw','neat','tef'])
  assert.equal(await page.locator('#basal-parts tr').last().locator('i').count(),0)
  assert.match(await page.locator('#energy-parts tr').filter({hasText:'Тренировки'}).innerText(),/0 ккал\s+0%/)
  assert.equal(await page.locator('#time').inputValue(),'25')
  const widths = await page.locator('.bar span').evaluateAll(nodes=>nodes.map(node=>parseFloat(node.style.width)))
  assert.ok(Math.abs(widths.reduce((a,b)=>a+b,0)-100)<0.001)
  assert.ok(widths[0]>75 && widths[1]>0 && widths[1]<20, 'bar uses relative energy instead of equal color blocks')
  const segmentColors=await page.locator('.bar span').evaluateAll(nodes=>nodes.map(node=>getComputedStyle(node).backgroundColor))
  assert.equal(new Set(segmentColors).size,segmentColors.length)
  assert.ok(segmentColors.every(color=>color!=='rgba(0, 0, 0, 0)'))
  assert.match(await page.locator('#balance').innerText(),/1\s*833/)
  assert.match(await page.locator('#basal-parts').innerText(),/Поправка на жир\s+-15 ккал\s+-1%/)
  assert.match(await page.locator('#basal-parts tr').first().innerText(),/1\s*527 ккал/)
  assert.equal(await page.locator('.energy-table thead').count(),0)
  await page.locator('#deficit').fill('')
  assert.match(await page.locator('#balance').innerText(),/1\s*833/,'energy composition does not depend on entering a deficit')
  await page.locator('#deficit').fill('300')
  await page.getByRole('button',{name:'Инструкция',exact:true}).click()
  assert.match(await page.locator('#help-text').innerText(),/пока не загружена/)
  await page.keyboard.press('Escape')
  assert.equal(await page.locator('#comparison tbody tr').count(),10)
  assert.equal(await page.locator('#comparison tbody tr').first().locator('td').count(),3)
  await saved()
  state.variants['1']={...state.variants['1'],deficit:183.32,_unit:'percent',_percent:10}
  await load()
  assert.equal(await page.locator('#deficit').inputValue(),'183.32','legacy variant uses previously saved kcal')
  assert.match(await page.locator('#deficit-result').innerText(),/\(10,0%\)/)
  await page.locator('#steps').fill('12000');await saved()
  assert.equal(state.variants['1'].deficit,183.32,'activity does not change a fixed deficit')
  const archived=await browser.newPage()
  const expectArchivedReports=await recordReports(archived)
  await archived.addInitScript(()=>{window.EdabalansIdentity={source:'native',email:'client@example.test'}})
  let archiveInFlight=Promise.resolve();await archived.route(url.replace('/metabolism','/api/apps/metabolism'),route=>{archiveInFlight=(async()=>{
    const response=await route.fetch({url:url.replace('/metabolism','/api/apps/metabolism')})
    await route.fulfill({response})
  })();return archiveInFlight;})
  await archived.goto(url+'-old')
  await archived.waitForFunction(()=>document.querySelector('#metabolism-old-app input')!==null)
  await archived.evaluate(()=>window.META.setNumber('deficit','500'))
  const deadline=Date.now()+10000
  while(state.variants['1'].deficit!==500){if(Date.now()>deadline)throw Error('Archived save did not arrive');await page.waitForTimeout(30)}
  assert.equal(state.variants['1']._unit,'kcal','actual archived editor resets saved percentage metadata')
  assert.ok(state.variants['3'],'archived save preserves third variant')
  await archiveInFlight
  const archivedDeficit=archived.locator('input[onchange*="deficit"]')
  const archivedStatus=archived.locator('.mc-save-feedback [role=status]')
  const archivedRetry=archived.getByRole('button',{name:'Повторить сохранение',exact:true})
  const archivedReload=archived.getByRole('button',{name:'Загрузить актуальное',exact:true})
  saveFailure={status:503,body:'service temporarily unavailable'};putDelay=1000
  const archivedFailedWrites=puts.length
  await archived.evaluate(()=>window.META.setNumber('deficit','518'))
  await waitForWrites(archivedFailedWrites+1)
  await archived.evaluate(()=>window.META.setNumber('deficit','520'))
  await waitForWrites(archivedFailedWrites+2)
  await archivedRetry.waitFor();assert.match(await archivedStatus.innerText(),/VPN.*Повторить сохранение/)
  putDelay=0
  assert.equal(await archivedDeficit.inputValue(),'520');assert.equal(state.variants['1'].deficit,500)
  await expectArchivedReports([['app-save','server']])
  saveFailure=null;await archived.evaluate(()=>window.META.setNumber('deficit','521'));await archived.locator('.mc-save-feedback').waitFor({state:'hidden'})
  assert.equal(state.variants['1'].deficit,521,'automatic save recovered the previous incident')
  saveFailure={status:500,body:JSON.stringify({error:'private internal detail'})}
  await archived.evaluate(()=>window.META.setNumber('deficit','520'));await archivedStatus.filter({hasText:'Неизвестная ошибка. Напишите мне.'}).waitFor()
  assert.doesNotMatch(await archivedStatus.innerText(),/private internal detail|VPN/)
  await expectArchivedReports([['app-save','server'],['app-save','server']])
  saveFailure=null;await archivedRetry.click();await archived.locator('.mc-save-feedback').waitFor({state:'hidden'})
  assert.equal(state.variants['1'].deficit,520,'archived retry persists the kept values')
  putDelay=1000;const archiveWrites=puts.length
  await archived.evaluate(()=>window.META.setNumber('deficit','522'))
  const started=Date.now()+10000
  while(puts.length===archiveWrites){if(Date.now()>started)throw Error('Archived pending save did not start');await archived.waitForTimeout(30)}
  await archived.evaluate(()=>window.META.setNumber('deficit','524'))
  const persisted=Date.now()+10000
  while(state.variants['1'].deficit!==524){if(Date.now()>persisted)throw Error('Archived newer edit did not save');await archived.waitForTimeout(30)}
  await archiveInFlight;putDelay=0
  assert.equal(puts.length,archiveWrites+2);assert.equal(puts.at(-1).version,puts.at(-2).version+1,'newer edit uses confirmed server version')
  state.version++;state.variants['1'].deficit=500;const previousSecond=state.variants['2'];delete state.variants['2']
  await archived.evaluate(()=>window.META.setNumber('deficit','530'))
  await archivedReload.waitFor();assert.equal(await archivedDeficit.inputValue(),'530')
  assert.equal(state.variants['1'].deficit,500);assert.equal(await archivedRetry.isVisible(),false)
  archived.once('dialog',dialog=>dialog.dismiss());await archivedReload.click()
  assert.equal(await archivedDeficit.inputValue(),'530','cancel reload preserves legacy draft')
  const blockedWrites=puts.length
  await archived.evaluate(()=>window.META.setNumber('deficit','535'));await archived.waitForTimeout(800)
  assert.equal(puts.length,blockedWrites,'stale archived version cannot retry')
  archivedLoadFailure=true;archived.once('dialog',dialog=>dialog.accept());await archivedReload.click()
  await archivedReload.waitFor();assert.match(await archivedStatus.innerText(),/VPN.*Загрузить актуальное/)
  assert.equal(await archivedDeficit.inputValue(),'535','unsuccessful reload retains the draft')
  await expectArchivedReports([['app-save','server'],['app-save','server'],['app-load','server']])
  archivedLoadFailure=false;archived.once('dialog',dialog=>dialog.accept());await archivedReload.click()
  await archived.locator('.mc-save-feedback').waitFor({state:'hidden'});assert.equal(await archivedDeficit.inputValue(),'500','confirmed reload reads actual server data')
  const restoredSecond=await archived.evaluate(()=>JSON.parse(localStorage.getItem('metabolism_calc_v3')).variants['2'])
  assert.equal(restoredSecond.deficit,'','confirmed reload discards draft for missing legacy variant')
  assert.equal(puts.length,blockedWrites,'refresh only reads authoritative data')
  state.variants['2']=previousSecond
  await archiveInFlight;await archived.close();await load()
  assert.equal(await page.locator('#deficit').inputValue(),'500')
  await page.locator('#personal').evaluate(node=>node.open=true)
  await page.locator('[data-person=weight]').fill('81');await page.locator('#personal-form [type=submit]').click();await saved()
  assert.ok(Object.values(state.variants).every(v=>v.weight===81),'personal edit propagates to all three persisted variants')
  assert.equal(await page.locator('#personal').evaluate(node=>node.open),true,'desktop keeps personal form open after save')
  await page.locator('#deficit').fill('300');await saved()
  const speedBefore=await page.locator('.speed-values').innerText()
  assert.deepEqual(await page.locator('.speed-values output').allTextContents(),['40','280','1,2'])
  const activityBefore=await page.locator('#activity-energy').innerText()
  const thermicCalories=page.locator('#energy-parts tr').filter({hasText:'Термический эффект пищи'}).locator('td').first()
  await page.locator('#protein').fill('')
  assert.equal(await thermicCalories.innerText(),'46 ккал')
  assert.equal(await page.locator('.speed-values').innerText(),speedBefore)
  assert.equal(await page.locator('#activity-energy').innerText(),activityBefore)
  await page.locator('#protein').fill('25')
  assert.equal(await thermicCalories.innerText(),'31 ккал')
  await page.locator('#protein').fill('45')
  assert.equal(await thermicCalories.innerText(),'46 ккал')
  await page.locator('#protein').fill('100')
  assert.equal(await thermicCalories.innerText(),'85 ккал')
  const eatBefore=await page.locator('#eat').innerText()
  await page.locator('#time').fill('50');await saved()
  assert.equal(state.variants['1'].deficit,300)
  assert.equal(await page.locator('.speed-values').innerText(),speedBefore)
  assert.equal(await page.locator('#eat').innerText(),eatBefore)
  assert.equal(await page.locator('#forecast').innerText(),'2,0 кг')
  await page.locator('#time').fill('');await saved()
  await page.locator('#forecast-line').waitFor({state:'visible'})
  assert.equal(await page.locator('#forecast').innerText(),'—')
  await page.locator('#time').fill('25');await saved()
  const balanceBefore=Number((await page.locator('#balance').innerText()).replace(/\s/g,''))
  await page.locator('#basal-adjustment').fill('100');await saved()
  const balanceAfter=Number((await page.locator('#balance').innerText()).replace(/\s/g,''))
  assert.ok(Math.abs(balanceAfter-balanceBefore-103)<=1,'manual BMR change also changes base TEF')
  assert.equal(await page.locator('.manual-value').getAttribute('data-positive'),'')
  assert.equal(await page.locator('#manual-share').innerText(),'+7%')
  assert.equal(await page.locator('.bar [data-energy-part=manual]:not([data-negative])').count(),1)
  const manualColor=await page.locator('.bar [data-energy-part=manual]').evaluate(segment=>getComputedStyle(segment).backgroundColor)
  assert.ok(!segmentColors.includes(manualColor) && manualColor!=='rgba(0, 0, 0, 0)')
  assert.ok((await page.locator('.bar [data-energy-part=manual]').boundingBox()).width>1)
  await page.locator('#basal-adjustment').fill('-100');await saved()
  assert.equal(await page.locator('#manual-share').innerText(),'-7%')
  assert.equal(await page.locator('.bar [data-energy-part=manual][data-negative]').count(),1)
  const balanceReduced=Number((await page.locator('#balance').innerText()).replace(/\s/g,''))
  assert.ok(Math.abs(balanceReduced-balanceBefore+103)<=1,'negative manual correction also decreases base TEF')
  await load();assert.equal(await page.locator('#time').inputValue(),'25');assert.equal(await page.locator('#basal-adjustment').inputValue(),'-100')
  await page.locator('#personal').evaluate(node=>node.open=true)
  await page.locator('[data-person=weight]').fill('83')


  await page.locator('#compare').waitFor({state:'visible'})
  assert.equal(await page.locator('#compare-toggle').isVisible(),false)
  assert.deepEqual((await page.locator('#comparison tbody th').allTextContents()).slice(0,3),['Энергобаланс','Дефицит','Рацион'])
  assert.equal(await page.locator('#comparison thead button[data-select-variant]').allTextContents().then(names=>names.join(', ')), 'База, #2, #3')
  await page.locator('#comparison [data-select-variant="1"]').first().click()
  assert.equal(await page.locator('.calc-save-status').isVisible(),false,'selecting a variant does not show a saving notice')
  assert.equal(await page.locator('[data-variant="1"]').getAttribute('aria-pressed'),'true')
  assert.equal(await page.locator('#comparison th.selected button[data-select-variant]').innerText(),'#2')
  assert.equal(await page.locator('#comparison td.selected[data-select-variant="1"]').count(),10)
  assert.equal(await page.locator('[data-rename-variant],#variants-dialog').count(),0)
  await Promise.all([
    page.waitForResponse(response=>response.request().method()==='PUT'&&response.request().postDataJSON().activeVariant===3&&response.ok()),
    page.locator('#comparison thead [data-select-variant="2"]').click()
  ])
  assert.equal(await page.locator('#comparison thead button[aria-pressed=true]').innerText(),'#3')
  assert.equal(await page.locator('[data-person=weight]').inputValue(),'83','comparison selection preserves draft anthropometry')
  await load()
  assert.equal(state.activeVariant,3)
  assert.equal(state.variants['3']._name,'Тренировки +','saving changes preserves the historical name in stored data')
  assert.equal(await page.locator('[data-variant="2"]').innerText(),'#3')
  await page.setViewportSize({width:360,height:900})
  assert.ok(await page.locator('[data-variant="2"] .variant-label').evaluate(label=>
    label.scrollWidth<=label.clientWidth && getComputedStyle(label).whiteSpace==='nowrap'))
  await page.setViewportSize({width:1440,height:900})
  assert.equal(await page.locator('#training').inputValue(),'1400')
  await page.locator('#energy-parts').getByRole('rowheader',{name:/Тренировки/}).waitFor()
  await page.locator('.bar [data-energy-part=train]').waitFor()
  assert.match(await page.locator('#energy-parts tr').filter({hasText:'Тренировки'}).innerText(),/200 ккал/)
  const energyNumber=async selector=>Number((await page.locator(selector).innerText()).replace(/[^\d]/g,''))
  const balanceWithTraining=await energyNumber('#balance')
  const activityWithTraining=await energyNumber('#activity-energy')
  await page.locator('#training').fill('700');await saved()
  assert.match(await page.locator('#energy-parts tr').filter({hasText:'Тренировки'}).innerText(),/100 ккал/)
  assert.equal(await energyNumber('#balance'),balanceWithTraining-100)
  assert.equal(await energyNumber('#activity-energy'),activityWithTraining-100)

  putDelay=750
  await page.locator('#steps').fill('11000')
  await page.waitForFunction(()=>document.querySelector('[data-status]').textContent.includes('Сохраняю'))
  const saveDeadline=Date.now()+10000
  while(puts.at(-1)?.variants?.['3']?.steps!==11000){
    if(Date.now()>saveDeadline)throw Error('Saving 11000 steps never reached the server: '+await page.locator('[data-status]').textContent())
    await page.waitForTimeout(30)
  }
  await page.locator('#steps').fill('12000'); await saved()
  assert.equal(state.variants['3'].steps,12000,'edit during in-flight save survives')
  assert.equal(puts.at(-1).version,state.version-1)
  putDelay=0;
  const retry=page.getByRole('button',{name:'Повторить сохранение',exact:true});
  const saveStatus=page.locator('[data-status]');
  saveFailure={status:503,body:'service temporarily unavailable'};putDelay=1000;
  const failedWrites=puts.length;
  await page.locator('#steps').fill('12490');
  await waitForWrites(failedWrites+1);
  await page.locator('#steps').fill('12500');
  await waitForWrites(failedWrites+2);
  await retry.waitFor();putDelay=0;
  assert.match(await saveStatus.innerText(),/VPN/);assert.equal(state.variants['3'].steps,12000);
  assert.equal(await page.locator('#steps').inputValue(),'12500');
  await expectReports([['app-save','server']]);
  saveFailure=null;await page.locator('#steps').fill('12510');await saved();
  assert.equal(state.variants['3'].steps,12510,'automatic save recovered the previous incident');
  saveFailure={status:400,body:JSON.stringify({error:'INVALID_METABOLISM_PARAMETER'})};
  await page.locator('#steps').fill('12505');await saveStatus.filter({hasText:'Сервер отклонил параметры цели'}).waitFor();
  assert.doesNotMatch(await saveStatus.innerText(),/INVALID_METABOLISM_PARAMETER|VPN/);
  saveFailure={status:500,body:JSON.stringify({error:'unexpected internal detail'})};
  await page.locator('#steps').fill('12500');await saveStatus.filter({hasText:'Неизвестная ошибка. Напишите мне.'}).waitFor();
  assert.doesNotMatch(await saveStatus.innerText(),/unexpected internal detail|VPN/);
  await expectReports([['app-save','server'],['app-save','server']]);
  saveFailure=null;await retry.click();await saved();
  assert.equal(state.variants['3'].steps,12500,'retry persists the retained form value');
  putDelay=0; conflict=true
  const prior=state.variants['3'].steps
  await page.locator('#steps').fill('13000')
  await page.getByText(/Данные изменены в другом окне/).waitFor()
  assert.equal(state.variants['3'].steps,prior,'409 never overwrites other window')
  assert.equal(await page.locator('#steps').inputValue(),'13000','conflict leaves local edits on screen')
  assert.equal(await retry.isVisible(),false,'stale version cannot be retried')
  const count=puts.length
  await page.locator('#steps').fill('14000'); await page.waitForTimeout(600)
  assert.equal(puts.length,count,'blocked save does not loop')
  page.once('dialog',dialog=>dialog.dismiss())
  await page.getByRole('button',{name:'Загрузить актуальное'}).click()
  assert.equal(await page.locator('#steps').inputValue(),'14000','cancelling reload preserves the local edit')
  await expectReports([['app-save','server'],['app-save','server']]);
  page.once('dialog',dialog=>dialog.accept())
  await page.getByRole('button',{name:'Загрузить актуальное'}).click()
  await page.locator('[data-metabolism-ready]').waitFor()
  assert.equal(await page.locator('#steps').inputValue(),String(prior),'confirmed reload reads the current server version')

  reset({}); await load()
  assert.equal(await page.locator('[data-person=weight]').inputValue(),'90','own questionnaire prefills empty field')
  assert.equal(await page.locator('#steps').inputValue(),'','no client demo data')
  assert.equal(await page.locator('.bar span').count(),0)
  assert.equal(await page.locator('#person-summary').innerText(),'Нет данных')
  await page.locator('.training-fold summary').click()
  await page.locator('#cardio-estimate-max').click()
  assert.equal(await page.locator('#cardio-max').inputValue(),'180.0')
  await page.locator('.training-fold summary').click()
  assert.equal(puts.length,0,'loading profile does not silently write variants')
  for(const width of [360,390,430,758,760,768,879,880,1440]){await page.setViewportSize({width,height:900});await capture(`missing-person-${width}`)}
  await page.locator('[data-person=age]').fill('42')
  await page.locator('[data-person=fat_percent]').selectOption('25')
  await page.locator('#personal-form button[type=submit]').click();await saved()
  assert.equal(await page.locator('#cardio-max').inputValue(),'178.6')

  reset({'1':{...seed,fat_percent:50}}); await load()
  assert.equal(await page.locator('.bar [data-energy-part=bmrFat][data-negative]').count(),1)
  assert.equal(await page.locator('#basal-parts tr').last().locator('i').count(),1)
  await enterCardio()
  assert.equal(await page.locator('#cardio-result').innerText(),'409 ккал')

  reset(); await load()
  for(const width of [320,350,351,360,390,430,600,601,760,768,1440]) {
    await page.setViewportSize({width,height:900})
    await page.waitForFunction(desktop=>document.querySelector('#metabolism-app').hasAttribute('data-desktop-layout')===desktop,width===1440)
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`overflow at ${width}`)
    assert.ok(await page.locator('.top').evaluate(header=>{
      const controls=[...[...header.querySelectorAll('.variant,.toolbar-help,.toolbar-cabinet,#compare-toggle')].filter(el=>el.offsetWidth)];
      const centers=controls.map(control=>{const box=control.getBoundingClientRect();return box.top+box.height/2});
      return header.closest('#metabolism-app').hasAttribute('data-desktop-layout')
        ? Math.max(...centers)-Math.min(...centers)<1 : new Set(centers.map(Math.round)).size<=2;
    }), 'compact header at '+width)
    await page.locator('[data-help="balance"]').first().click()
    assert.equal(await page.locator('#help').evaluate(node=>node.open),true)
    await capture(`help-${width}`)
    await page.keyboard.press('Escape')
    const mobileComparison=width<850
    if(mobileComparison)await page.locator('#compare-toggle').click()
    await page.locator('#comparison').waitFor()
    if(!mobileComparison){
      assert.equal(await page.locator('#calculate').isVisible(),true)
      const [personal,activity,energy,intake,details,training,nutrition,compare]=await Promise.all(
        ['#personal','.form','.tile-energy','.tile-intake','.calculation-details','.training-fold','.nutrition','#compare'].map(selector=>page.locator(selector).boundingBox())
      )
      assert.ok(personal.x<energy.x && energy.x===intake.x && intake.y>=energy.y+energy.height)
      assert.ok(training.x===activity.x && training.y>=activity.y+activity.height)
      assert.ok(nutrition.x===compare.x && Math.abs(nutrition.width-compare.width)<1)
      assert.ok(compare.y>=nutrition.y+nutrition.height && details.y>=compare.y+compare.height)
      assert.equal(await page.locator('.tile-intake #deficit').count(),1)
      assert.equal(await page.locator('.top #reset-calculation').count(),1)
    }else{
      assert.equal(await page.locator('.energy-heading #reset-calculation').count(),1)
    }
    assert.ok(await page.locator('#compare').evaluate(e=>e.scrollWidth<=e.clientWidth), 'comparison fits at '+width)
    assert.ok(await page.locator('#comparison tbody th').evaluateAll(cells=>cells.every(cell=>cell.scrollWidth<=cell.clientWidth+1)))
    assert.ok(await page.locator('#comparison :is(th,td)').evaluateAll(cells=>cells.every(cell=>getComputedStyle(cell).whiteSpace==='nowrap')))
    const controls=await page.locator('.top .variant').evaluateAll(variants=>variants.map(variant=>({
      width:variant.getBoundingClientRect().width, clipping:getComputedStyle(variant.firstElementChild).textOverflow
    })))
    assert.ok(Math.max(...controls.map(control=>control.width))-Math.min(...controls.map(control=>control.width))<1)
    assert.ok(controls.every(control=>control.clipping==='clip'))
    await capture('comparison-'+width)
    assert.deepEqual(await page.locator('.top .variant').allTextContents(),['База','#2','#3'])
    if(width===390){
      await Promise.all([
        page.waitForResponse(response=>response.request().method()==='PUT'&&response.request().postDataJSON().activeVariant===2&&response.ok()),
        page.locator('#comparison thead [data-select-variant="1"]').click()
      ])
      assert.equal(await page.locator('#comparison thead button[aria-pressed=true]').innerText(),'#2')
    }
    if(mobileComparison)await page.locator('#compare-toggle').click()
    await page.locator('#personal').evaluate(node=>node.open=true)
    const columns=await page.locator('.person-fields label').evaluateAll(fields=>fields.map(field=>field.getBoundingClientRect().left))
    const genders=await page.locator('.gender label').evaluateAll(labels=>labels.map(label=>label.getBoundingClientRect().left))
    assert.deepEqual(genders,columns.slice(0,2),'gender buttons sit below age and height')
    const saveButton=page.locator('#personal-form [type=submit]')
    const savePosition=await saveButton.boundingBox()
    await page.locator('[data-person=age]').fill('46')
    assert.deepEqual(await saveButton.boundingBox(),savePosition,'save button stays in its cell after editing')
    await page.locator('.nutrition').evaluate(node=>node.open=true)
    await page.locator('.calculation-details').evaluate(node=>node.open=true)
    if(!mobileComparison){
      const [foodInputs,foodResults,detailA,detailB]=await Promise.all(
        ['#food-inputs','#food-values','#intermediate > div:nth-child(1)','#intermediate > div:nth-child(2)'].map(selector=>page.locator(selector).boundingBox())
      )
      assert.ok(foodResults.x>=foodInputs.x+foodInputs.width && foodInputs.y===foodResults.y)
      assert.ok(detailB.x>=detailA.x+detailA.width && detailA.y===detailB.y)
    }
    await capture(`expanded-${width}`)
    await page.locator('#personal').evaluate(node=>node.open=false)
    await page.locator('.nutrition').evaluate(node=>node.open=false)
    await page.locator('.calculation-details').evaluate(node=>node.open=false)
  }

  const managed=await browser.newPage();await managed.setExtraHTTPHeaders({'x-test-coach':'1'})
  const managedId='00000000-0000-4000-8000-000000000001'
  await managed.addInitScript(id=>{window.EdabalansAppContext={mode:'admin',targetUserId:id,previewEmptyMetabolism:true}},managedId)
  const managedRequests=[];managed.on('request',req=>{if(req.url().includes('/runtime'))managedRequests.push(req.url())})
  await managed.goto(url);await managed.locator('[data-metabolism-ready]').waitFor()
  await managed.locator('#steps').fill('15000');await managed.locator('.calc-save-status').waitFor({state:'hidden'})
  await load();assert.equal(await page.locator('#steps').inputValue(),'15000')
  await page.locator('#steps').fill('16000');await saved();await managed.reload();await managed.locator('[data-metabolism-ready]').waitFor()
  assert.equal(await managed.locator('#steps').inputValue(),'16000')
  assert.ok(managedRequests.length>=3);assert.equal(coachState.variants['1'].steps,777)
  assert.ok(managedRequests.every(url=>url.includes('/users/'+managedId+'/runtime')))
  if(process.env.QA_OUT)await managed.screenshot({path:process.env.QA_OUT+'/managed.png',fullPage:true})
  await managed.close()

  await page.locator('.nutrition').evaluate(e=>e.open=true)
  const energy=Number((await page.locator('#eat').innerText()).replace(/\s/g,''))
  const proteinLimit=page.locator('[data-food=proteinGrams]')
  const fatLimit=page.locator('[data-food=fatGrams]')
  const carbsLimit=page.locator('[data-food=carbsGrams]')
  const sugarShare=page.locator('#food-sugar')
  const nutritionRows=page.locator('#food-values dd')
  const nutritionWeight=state.variants['1'].weight
  assert.equal(Number(await proteinLimit.inputValue()),nutritionWeight*1.25)
  assert.equal(Number(await fatLimit.inputValue()),nutritionWeight*.75)
  const savedDeficit=await page.locator('#deficit').inputValue()
  await page.locator('#protein').fill('160')
  await page.locator('#deficit').fill('-900')
  const baselineEnergy=Number((await page.locator('#eat').innerText()).replace(/\s/g,''))
  const amounts=async()=>(await nutritionRows.allTextContents()).map(text=>Number(text.replace(/[^\d,]/g,'').replace(',','.')))
  const [baseProtein,baseFat,baseCarbs]=await amounts()
  assert.ok(Math.abs(baseProtein-baselineEnergy*.25/4)<.2)
  assert.ok(Math.abs(baseFat-baselineEnergy*.25/9)<.2)
  assert.ok(Math.abs(baseCarbs-baselineEnergy*.50/4)<.2)
  const highProtein=nutritionWeight*3
  await proteinLimit.fill(String(highProtein))
  const [restrictedProtein,restrictedFat,restrictedCarbs]=await amounts()
  assert.equal(restrictedProtein,highProtein)
  assert.ok(Math.abs(restrictedFat*9*2-restrictedCarbs*4)<2,'unconstrained macros retain their ratio')
  await proteinLimit.fill('110')
  await page.locator('[name=protein-mode][value=max]').check()
  await carbsLimit.fill('65')
  assert.match(await page.locator('#food-note').innerText(),/Остаётся/,'fat cannot absorb the entire remainder above 2 g/kg')
  await carbsLimit.fill('')
  await proteinLimit.fill('')
  await page.locator('[name=protein-mode][value=min]').check()
  await page.locator('#protein').fill('100')
  await page.locator('#deficit').fill(savedDeficit)
  await page.locator('[name=protein-mode][value=max]').check()
  await proteinLimit.fill('')
  await page.locator('[name=protein-mode][value=min]').check()
  assert.equal(Number(await proteinLimit.inputValue()),nutritionWeight*1.25)
  await page.locator('[data-help=macros]').click()
  assert.match(await page.locator('#help-text').innerText(),/1,25 г\/кг/)
  assert.match(await page.locator('#help-text').innerText(),/100 г/)
  await page.keyboard.press('Escape')
  await proteinLimit.fill('95')
  assert.equal(await proteinLimit.getAttribute('aria-invalid'),'true')
  assert.match(await page.locator('#food-note').innerText(),/Белок/)
  await page.locator('#time').fill('26');await saved()
  assert.notEqual(state.variants['1']._food?.proteinGrams,95,'invalid protein is never saved by another input')
  await proteinLimit.fill('105')
  await fatLimit.fill(String(nutritionWeight*2+1))
  assert.equal(await fatLimit.getAttribute('aria-invalid'),'true')
  await fatLimit.fill('70')
  await carbsLimit.fill('10')
  await sugarShare.click()
  await page.locator('#sugar-dialog').waitFor({state:'visible'})
  assert.match(await page.locator('[data-sugar-share="10"]').innerText(),/10%.*г/s)
  assert.match(await page.locator('[data-sugar-share="0"]').innerText(),/Что ты такое/)
  await page.locator('[data-sugar-share="10"]').click()
  assert.equal(await sugarShare.innerText(),'10%')
  assert.match(await page.locator('#food-note').innerText(),/предел углеводов/)
  await carbsLimit.fill('200')
  assert.equal(await page.locator('#food-note').isVisible(),false)
  await proteinLimit.fill(String(energy))
  assert.match(await page.locator('#food-note').innerText(),/Не хватает/)
  await proteinLimit.fill('105')
  const grams=(await nutritionRows.allTextContents()).map(text=>Number(text.replace(/[^\d,]/g,'').replace(',','.')))
  assert.ok(grams[0]>=105 && grams[1]>=70 && grams[2]<=200 && grams[3]<=grams[2])
  assert.ok(Math.abs(grams[0]*4+grams[1]*9+grams[2]*4-energy)<2)
  assert.ok(Math.abs(grams[3]-energy*.1/4)<.2)
  await page.locator('[name=protein-mode][value=max]').check()
  await page.locator('[name=fat-mode][value=max]').check()
  await carbsLimit.fill('65')
  assert.match(await page.locator('#food-note').innerText(),/Остаётся/)
  await page.locator('[name=fat-mode][value=min]').check()
  assert.equal(await page.locator('#food-note').isVisible(),false)
  await saved();await load()
  assert.equal(await page.locator('#food-sugar').textContent(),'10%')
  assert.equal(await page.locator('[name=protein-mode][value=max]').isChecked(),true)

  const person=Object.fromEntries(['gender','age','height','weight','fat_percent'].map(key=>[key,seed[key]]))
  reset({
    '1':{...seed,basal_adjustment:120,goal:3,_name:'Названный',_food:{proteinGrams:150,sugarShare:20}},
    '2':{...seed,steps:9000,train_week:800},
    '3':{...seed,deficit:400,time:60},
  })
  await load()
  await enterCardio()
  await page.locator('#reset-calculation').click()
  await page.keyboard.press('Escape')
  assert.equal(await page.locator('#steps').inputValue(),'6000')
  assert.equal(await page.locator('#cardio-result').innerText(),'408 ккал')
  assert.equal(puts.length,0)
  await page.locator('#reset-calculation').click()
  await page.locator('#confirm-reset').click();await saved()
  assert.deepEqual(await page.locator('.training-fold input').evaluateAll(inputs=>inputs.map(input=>input.value)),['','','','',''])
  assert.deepEqual(Object.values(state.variants).map(v=>Object.fromEntries(Object.keys(person).map(key=>[key,v[key]]))),[person,person,person])
  assert.ok(Object.values(state.variants).every(v=>v.steps===''&&v.active_steps_percent===''&&v.train_week===''&&v.protein===''&&v.deficit===''&&v.time===25&&v.basal_adjustment===0))
  assert.deepEqual(Object.values(state.variants).map(v=>v._name),['База','#2','#3'])
  assert.equal(state.variants['1'].goal,'')
  assert.equal(state.variants['1']._food.proteinGrams,undefined)
  assert.equal(state.variants['1']._food.sugarShare,5)
  await load()
  assert.match(await page.locator('#balance').innerText(),/1\s*557/)
  assert.equal(await page.locator('#eat').innerText(),await page.locator('#balance').innerText())
  await page.locator('.nutrition').evaluate(n=>n.open=true)
  assert.match(await page.locator('#food-energy').innerText(),/1\s*557 ккал/)
  await page.locator('#time').fill('')
  assert.match(await page.locator('#balance').innerText(),/1\s*557/)
  assert.equal(await page.locator('#eat').innerText(),await page.locator('#balance').innerText())
  await page.locator('#deficit').fill('300');await saved()
  assert.match(await page.locator('#eat').innerText(),/1\s*257/)
  assert.equal(await page.locator('#forecast').innerText(),'—')

  // Shared renderer uses typed controls and stable answer codes, not HTML from answers.
  await page.evaluate(()=>document.body.innerHTML='<div id="fields"></div>')
  await page.addScriptTag({content:personJs})
  await page.evaluate(()=>window.EdabalansQuestionnairePerson.render(document.querySelector('#fields'),{
    personFields:[{key:'gender',code:'person_gender',title:'Пол',options:['Женщина','Мужчина']},{key:'weight',code:'person_weight',title:'Вес',min:10,max:500,step:0.1}],
    personParameters:{gender:'Женщина',weight:80.5}
  }))
  assert.equal(await page.locator('[data-code=person_gender]').inputValue(),'Женщина')
  assert.equal(await page.locator('[data-code=person_weight]').inputValue(),'80.5')
  assert.equal(await page.locator('[data-code=person_weight]').getAttribute('step'),'0.1')
  const refused=await browser.newPage();const expectRefusedReports=await recordReports(refused);
  await refused.addInitScript(()=>{window.EdabalansIdentity={source:'native',email:'client@example.test'}})
  accessRefusal=true;
  await refused.goto(url);await refused.getByText('Калькулятор откроется после нужного этапа курса',{exact:true}).waitFor()
  await refused.goto(url+'-old');await refused.getByText('Калькулятор откроется после нужного этапа курса',{exact:true}).waitFor()
  accessRefusal=false;archivedLoadFailure=true;
  await refused.goto(url);await refused.getByText('Не удалось загрузить данные',{exact:true}).waitFor()
  await expectRefusedReports([['app-load','server']]);
  await refused.goto(url+'-embedded');await refused.getByText('Не удалось загрузить страницу',{exact:true}).waitFor()
  await expectRefusedReports([['app-load','server'],['mount','server']]);
  archivedLoadFailure=false;await refused.getByRole('button',{name:'Повторить',exact:true}).click();await refused.locator('[data-metabolism-ready]').waitFor()
  await expectRefusedReports([['app-load','server'],['mount','server']]);await refused.close()
  assert.deepEqual(errors,[])
  console.log('Metabolism browser checks passed: layout, 3 variants, autosave, conflict, prefill, help and typed fields')
} finally {await browser.close();await new Promise(resolve=>server.close(resolve))}
