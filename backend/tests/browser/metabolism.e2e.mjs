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
const seed = {gender:'Женщина',age:35,height:170,weight:80,fat_percent:30,protein:100,steps:6000,active_steps_percent:50,train_week:0,deficit:300,time:30}
let state, coachState, puts, conflict = false, putDelay = 0
function reset(variants = {'1': {...seed}, '2': {...seed,steps:10000}, '3': {...seed,steps:10000,train_week:1400}}) {
  state = {ok:true,version:1,activeVariant:1,variants,name:'Тестовый аккаунт',email:'client@example.test',personParameters:{gender:'Мужчина',age:40,height:180,weight:90}}
  coachState=structuredClone(state);coachState.variants['1']={...coachState.variants['1'],steps:777}
  puts = []; conflict = false; putDelay = 0
}
reset()
const server = http.createServer(async (req,res) => {
  if (req.url === '/api/apps/metabolism' || req.url.startsWith('/admin/api/apps/metabolism/users/')) {
    res.setHeader('Content-Type','application/json')
    const coach=req.headers['x-test-coach']==='1'&&!req.url.startsWith('/admin/');const current=coach?coachState:state
    if(req.method === 'GET') return res.end(JSON.stringify(current))
    let raw = ''; for await (const chunk of req) raw += chunk
    const body = JSON.parse(raw); puts.push(body)
    await new Promise(resolve => setTimeout(resolve, putDelay))
    if(conflict || body.version !== current.version) {res.statusCode=409;return res.end(JSON.stringify({ok:false,error:'Конфликт версий'}))}
    const next={...current,...body,variants:{...current.variants,...body.variants},version:current.version+1};if(coach)coachState=next;else state=next
    return res.end(JSON.stringify(next))
  }
  if(req.url.startsWith('/assets/')){try{const name=req.url.split('?')[0].slice(8);const data=await readFile(path.join(staticRoot,name));res.setHeader('Content-Type',name.endsWith('.mjs')?'text/javascript':name.endsWith('.css')?'text/css':name.endsWith('.svg')?'image/svg+xml':'font/woff2');return res.end(data)}catch{res.writeHead(404);return res.end()}}
  res.setHeader('Content-Type','text/html; charset=utf-8'); res.end(req.url==='/metabolism-old'?oldHtml:html)
})
await new Promise(resolve => server.listen(0,'127.0.0.1',resolve))
const url = `http://127.0.0.1:${server.address().port}/metabolism`
const browser = await chromium.launch({headless:true})
const page = await browser.newPage({viewport:{width:1920,height:837}})
const errors=[]; page.on('pageerror', error=>errors.push(error.message))
async function load(){await page.goto(url);await page.getByText('Данные загружены',{exact:true}).waitFor()}
async function saved(){await page.getByText('Изменения сохранены',{exact:true}).waitFor()}
async function capture(name){if(process.env.QA_OUT){await mkdir(process.env.QA_OUT,{recursive:true});await page.screenshot({path:`${process.env.QA_OUT}/${name}.png`,fullPage:true})}}
try {
  await load()
  assert.equal(await page.locator('[data-person=weight]').inputValue(),'80', 'saved variant wins over questionnaire')
  assert.equal(await page.locator('#personal').evaluate(node=>node.open),false)
  assert.equal(await page.getByRole('button',{name:/скриншот/i}).count(),0)
  assert.equal(await page.locator('.bar span').count(),3)
  const widths = await page.locator('.bar span').evaluateAll(nodes=>nodes.map(node=>parseFloat(node.style.width)))
  assert.ok(Math.abs(widths.reduce((a,b)=>a+b,0)-100)<0.001)
  assert.match(await page.locator('#balance').innerText(),/1\s*833/)
  assert.equal(await page.locator('#comparison tbody tr').count(),10)
  assert.equal(await page.locator('#comparison tbody tr').first().locator('td').count(),3)
  await page.locator('#unit').selectOption('percent')
  await page.locator('#deficit').fill('10')
  await page.locator('#protein').fill('')
  await page.setViewportSize({width:1440,height:837})
  assert.equal(await page.locator('#deficit').inputValue(),'10','incomplete calculation still displays the selected percentage')
  await page.locator('#protein').fill('100')
  assert.match(await page.locator('#deficit-result').innerText(),/183 ккал · 10,0%/)
  await saved(); await load()
  assert.equal(await page.locator('#unit').inputValue(),'percent')
  assert.equal(await page.locator('#deficit').inputValue(),'10')
  assert.match(await page.locator('#eat').innerText(),/1\s*650/)
  await page.locator('#steps').fill('12000'); await saved()
  assert.ok(Math.abs(state.variants['1'].deficit-207.026805)<0.001,'percentage saves current equivalent kcal after expenditure changes')
  const archived=await browser.newPage()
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
  await archiveInFlight;await archived.close();await load()
  assert.equal(await page.locator('#unit').inputValue(),'kcal')
  assert.equal(await page.locator('#deficit').inputValue(),'500')
  await page.locator('#personal').evaluate(node=>node.open=true)
  await page.locator('[data-person=weight]').fill('81');await page.locator('#personal-form [type=submit]').click();await saved()
  assert.ok(Object.values(state.variants).every(v=>v.weight===81),'personal edit propagates to all three persisted variants')
  await page.locator('#personal').evaluate(node=>node.open=false)
  await page.locator('#unit').selectOption('kcal');await saved()
  await page.locator('#goal').fill('2');await saved()
  await page.locator('#deficit').fill('300');await saved();assert.equal(state.variants['1'].time,50,'changing deficit recalculates duration for a given goal')
  await page.locator('#time').fill('25');await saved()
  assert.equal(state.variants['1'].deficit,600,'goal and duration share the agreed 7500 model')
  const balanceBefore=Number((await page.locator('#balance').innerText()).replace(/\s/g,''))
  await page.locator('#basal-adjustment').fill('100');await saved()
  const balanceAfter=Number((await page.locator('#balance').innerText()).replace(/\s/g,''))
  assert.ok(Math.abs(balanceAfter-balanceBefore-103)<=1,'manual BMR change also changes base TEF')
  await load();assert.equal(await page.locator('#goal').inputValue(),'2');assert.equal(await page.locator('#basal-adjustment').inputValue(),'100')


  await page.locator('#edit-variants').click()
  await page.locator('#variants-editor input').nth(2).fill('Третий план')
  await page.locator('[data-grip="2"]').focus();await page.keyboard.press('ArrowUp')
  await page.locator('#variants-dialog [data-close]').click(); await saved()
  assert.equal(state.variants['3']._position,1)
  await page.locator('[data-variant="2"]').click(); await saved()
  await load()
  assert.equal(state.activeVariant,3)
  assert.equal(await page.locator('[data-variant="2"]').innerText(),'Третий план')
  assert.equal(await page.locator('#training').inputValue(),'1400')

  putDelay=750
  await page.locator('#steps').fill('11000')
  await page.waitForFunction(()=>document.querySelector('[data-status]').textContent.includes('Сохраняю'))
  while(puts.at(-1)?.variants?.['3']?.steps!==11000) await page.waitForTimeout(30)
  await page.locator('#steps').fill('12000'); await saved()
  assert.equal(state.variants['3'].steps,12000,'edit during in-flight save survives')
  assert.equal(puts.at(-1).version,state.version-1)
  putDelay=0; conflict=true
  const prior=state.variants['3'].steps
  await page.locator('#steps').fill('13000')
  await page.getByText(/Данные изменены в другом окне/).waitFor()
  assert.equal(state.variants['3'].steps,prior,'409 never overwrites other window')
  const count=puts.length
  await page.locator('#steps').fill('14000'); await page.waitForTimeout(600)
  assert.equal(puts.length,count,'blocked save does not loop')

  reset({}); await load()
  assert.equal(await page.locator('[data-person=weight]').inputValue(),'90','own questionnaire prefills empty field')
  assert.equal(await page.locator('#steps').inputValue(),'','no client demo data')
  assert.equal(await page.locator('.bar span').count(),0)
  assert.equal(await page.locator('#person-summary').innerText(),'Нет данных')
  assert.equal(puts.length,0,'loading profile does not silently write variants')
  for(const width of [360,390,430,758,760,768,879,880,1440]){await page.setViewportSize({width,height:900});await capture(`missing-person-${width}`)}

  reset(); await load()
  for(const width of [360,390,430,758,760,768,879,880,1440]) {
    await page.setViewportSize({width,height:900})
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`overflow at ${width}`)
    await page.locator('[data-help="balance"]').first().click()
    assert.equal(await page.locator('#help').evaluate(node=>node.open),true)
    await capture(`help-${width}`)
    await page.keyboard.press('Escape')
    if(width<=720) {
      await page.locator('[data-tab=compare]').click()
      assert.ok(await page.locator('#compare').isVisible())
      assert.equal(await page.locator('#comparison tbody tr').first().locator('th').evaluate(e=>getComputedStyle(e).position),'sticky')
      await page.locator('.calculation-details').evaluate(node=>node.open=true)
      await capture(`comparison-technical-${width}`)
      await page.locator('[data-tab=calculate]').click()
    }
    await page.locator('#personal').evaluate(node=>node.open=true)
    await page.locator('.nutrition').evaluate(node=>node.open=true)
    await page.locator('.calculation-details').evaluate(node=>node.open=true)
    await capture(`expanded-${width}`)
    await page.locator('#personal').evaluate(node=>node.open=false)
    await page.locator('.nutrition').evaluate(node=>node.open=false)
    await page.locator('.calculation-details').evaluate(node=>node.open=false)
    await page.locator('#edit-variants').click()
    await capture(`variant-editor-${width}`)
    await page.locator('#variants-dialog [data-close]').click()
  }

  const managed=await browser.newPage();await managed.setExtraHTTPHeaders({'x-test-coach':'1'})
  const managedId='00000000-0000-4000-8000-000000000001'
  await managed.addInitScript(id=>{window.EdabalansAppContext={mode:'admin',targetUserId:id,previewEmptyMetabolism:true}},managedId)
  const managedRequests=[];managed.on('request',req=>{if(req.url().includes('/runtime'))managedRequests.push(req.url())})
  await managed.goto(url);await managed.getByText('Данные загружены',{exact:true}).waitFor()
  await managed.locator('#steps').fill('15000');await managed.getByText('Изменения сохранены',{exact:true}).waitFor()
  await load();assert.equal(await page.locator('#steps').inputValue(),'15000')
  await page.locator('#steps').fill('16000');await saved();await managed.reload();await managed.getByText('Данные загружены',{exact:true}).waitFor()
  assert.equal(await managed.locator('#steps').inputValue(),'16000')
  assert.ok(managedRequests.length>=3);assert.equal(coachState.variants['1'].steps,777)
  assert.ok(managedRequests.every(url=>url.includes('/users/'+managedId+'/runtime')))
  if(process.env.QA_OUT)await managed.screenshot({path:process.env.QA_OUT+'/managed.png',fullPage:true})
  await managed.close()

  await page.locator('.nutrition').evaluate(e=>e.open=true)
  const energy=Number((await page.locator('#eat').innerText()).replace(/\s/g,''))
  await page.locator('[name=firstValue]').fill('100');await page.locator('[name=secondValue]').fill('50')
  await page.locator('#food-constraints [type=submit]').click()
  const rows=await page.locator('#food-values>div').allTextContents()
  const ranges=rows.map(text=>text.match(/(\d[\d\s]*,\d)–(\d[\d\s]*,\d)/)).map(m=>m&&m.slice(1).map(v=>Number(v.replace(/\s/g,'').replace(',','.'))))
  assert.equal(rows.length,4);assert.ok(Math.abs(ranges[0][0]-100)<0.2);assert.ok(Math.abs(ranges[1][1]-50)<0.2)
  assert.ok(Math.abs(ranges[0][1]-energy/4)<0.3);assert.ok(ranges[3][1]<=ranges[2][1])
  await page.locator('[name=firstValue]').fill(String(energy));await page.locator('#food-constraints [type=submit]').click()
  assert.equal(await page.locator('#food-values>div').count(),0);assert.match(await page.locator('#food-note').innerText(),/не помещаются/)

  await page.locator('[name=firstValue]').fill('100');await page.locator('[name=secondValue]').fill('');await page.locator('#food-constraints [type=submit]').click()
  const oneFat=(await page.locator('#food-values>div').nth(1).innerText()).match(/(\d[\d\s]*,\d)–(\d[\d\s]*,\d)/)
  assert.ok(Math.abs(Number(oneFat[2].replace(/\s/g,'').replace(',','.'))-(energy-400)/9)<0.3,'optional second constraint is omitted')
  await page.locator('[name=first]').selectOption('sugar:max');await page.locator('[name=firstValue]').fill('5')
  await page.locator('[name=second]').selectOption('protein:min');await page.locator('[name=secondValue]').fill('100');await page.locator('#food-constraints [type=submit]').click()
  const sugarRange=(await page.locator('#food-values>div').nth(3).innerText()).match(/(\d[\d\s]*,\d)–(\d[\d\s]*,\d)/)
  assert.ok(Math.abs(Number(sugarRange[2].replace(/\s/g,'').replace(',','.'))-energy*.05/4)<0.3,'sugar percentage is part of carbohydrate energy')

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
  assert.deepEqual(errors,[])
  console.log('Metabolism browser checks passed: layout, 3 variants, autosave, conflict, prefill, help and typed fields')
} finally {await browser.close();await new Promise(resolve=>server.close(resolve))}
