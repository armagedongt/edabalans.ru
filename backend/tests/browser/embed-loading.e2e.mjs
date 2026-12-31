import assert from 'node:assert/strict'
import { readFile, mkdir, writeFile } from 'node:fs/promises'

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE_URL || 'playwright')
const embed = await readFile(new URL('../../app/static/embed.js', import.meta.url), 'utf8')
const portalHtml = await readFile(new URL('../../app/static/account-portal.html', import.meta.url), 'utf8')
const accountHtml = await readFile(new URL('../../app/static/apps/account.html', import.meta.url), 'utf8')
const courseHtml = await readFile(new URL('../../app/static/masterclass-first-days-preview.html', import.meta.url), 'utf8')
const messengerConnection = await readFile(new URL('../../app/static/messenger-connection.mjs', import.meta.url), 'utf8')
const questionnaireJs = await readFile(new URL('../../app/static/masterclass.js', import.meta.url), 'utf8')
const feedbackJs = await readFile(new URL('../../app/static/masterclass-feedback.js', import.meta.url), 'utf8')
const feedbackCss = await readFile(new URL('../../app/static/masterclass-feedback.css', import.meta.url), 'utf8')
const tariffCardsJs = await readFile(new URL('../../app/static/homepage-tariff-cards.js',import.meta.url),'utf8')
const tariffTemplate = await readFile(new URL('../../app/static/homepage-preview/release-candidate.html',import.meta.url),'utf8')
const tariffCardsHtml = tariffTemplate.split('<!-- library:tariff-card-markup:start -->')[1].split('<!-- library:tariff-card-markup:end -->')[0]
  + tariffTemplate.split('<!-- library:tariff-card-icons:start -->')[1].split('<!-- library:tariff-card-icons:end -->')[0]
const discussionJs = await readFile(new URL('../../app/static/masterclass-discussion.js', import.meta.url), 'utf8')
const discussionCss = await readFile(new URL('../../app/static/masterclass-discussion.css', import.meta.url), 'utf8')
const footerJs = await readFile(new URL('../../app/static/site-footer.js', import.meta.url), 'utf8')
const personJs = await readFile(new URL('../../app/static/questionnaire-person.js', import.meta.url), 'utf8')
const personCss = await readFile(new URL('../../app/static/questionnaire-person.css', import.meta.url), 'utf8')
const standaloneCss = await readFile(new URL('../../app/static/masterclass.css', import.meta.url), 'utf8')
const personFields=[{key:'gender',code:'person_gender',title:'Пол',options:['Женщина','Мужчина']},{key:'age',code:'person_age',title:'Возраст, лет',min:1,max:120,step:1},{key:'height',code:'person_height',title:'Рост, см',min:50,max:250,step:0.1},{key:'weight',code:'person_weight',title:'Вес, кг',min:10,max:500,step:0.1}]
const personParameters={gender:'Женщина',age:35,height:170,weight:80}
const manifest = JSON.parse(await readFile(new URL('../../../content/masterclass/course/course.json', import.meta.url), 'utf8'))
const visualCss = await readFile(new URL('../../app/static/course-visual.css', import.meta.url), 'utf8')
const readingPositionJs = await readFile(new URL('../../app/static/reading-position.js', import.meta.url), 'utf8')
const readingPositionCss = await readFile(new URL('../../app/static/reading-position.css', import.meta.url), 'utf8')
const galleryJs = await readFile(new URL('../../app/static/content-gallery.js', import.meta.url), 'utf8')
const sliderJs = await readFile(new URL('../../../content/masterclass/components/dqs-image-slider/slider.js', import.meta.url), 'utf8')
const homepageLoader = await readFile(new URL('../../app/static/homepage.js', import.meta.url), 'utf8')
const intensiveLoader = await readFile(new URL('../../app/static/intensive/tilda-loader.js', import.meta.url), 'utf8')
const dqsHtml = await readFile(new URL('../../app/static/apps/dqs.html', import.meta.url), 'utf8')
const strengthHtml = await readFile(new URL('../../app/static/apps/strength.html', import.meta.url), 'utf8')
const strengthJournalCss = await readFile(new URL('../../app/static/strength-journal.css', import.meta.url), 'utf8')
const strengthJournalModel = await readFile(new URL('../../app/static/strength-journal-model.js', import.meta.url), 'utf8')
const dqsRules = await readFile(new URL('../../app/static/apps/dqs-category-rules.js', import.meta.url), 'utf8')
const dqsScoring = await readFile(new URL('../../app/static/apps/dqs-scoring.js', import.meta.url), 'utf8')
const accountVisual = await readFile(new URL('../../app/static/account-visual.css', import.meta.url), 'utf8')
const accountTheme = await readFile(new URL('../../app/static/account-theme.css', import.meta.url), 'utf8')
const accountThemeJs = await readFile(new URL('../../app/static/account-theme.js', import.meta.url), 'utf8')
const clientPickerJs = await readFile(new URL('../../app/static/app-client-picker.mjs', import.meta.url), 'utf8')
const articleTypography = await readFile(new URL('../../../content/article-components/typography.css', import.meta.url), 'utf8')
const articleNote = await readFile(new URL('../../../content/article-components/note.css', import.meta.url), 'utf8')
const typographyCss = await readFile(new URL('../../app/static/site-typography.css', import.meta.url), 'utf8')
const appShellCss = await readFile(new URL('../../app/static/app-shell.css', import.meta.url), 'utf8')
async function waitUntil(predicate){const deadline=Date.now()+15000;while(!predicate()){if(Date.now()>deadline)throw Error('Timed out waiting for background request');await new Promise(resolve=>setTimeout(resolve,20))}}
async function capture(page, name, currentViewportOnly=false) {
  if (!process.env.QA_OUT) return
  await mkdir(process.env.QA_OUT, {recursive:true})
  const previous=page.viewportSize()
  for(const width of currentViewportOnly?[previous.width]:[360,430,768,1440]) {
    await page.setViewportSize({width,height:1000})
    await page.screenshot({path:process.env.QA_OUT+'/'+name+'-'+width+'.png'})
  }
  await page.setViewportSize(previous)
}
async function captureSnapshot(page,name){
  if(!process.env.QA_OUT)return
  const html=await page.evaluate(()=>{
    const copy=document.documentElement.cloneNode(true)
    copy.querySelectorAll('script').forEach(node=>node.remove())
    copy.querySelectorAll('link[href]').forEach(node=>{
      if(node.href.includes('fonts.googleapis.com'))node.remove()
      else node.href=node.href.replace('http://127.0.0.1:18995','http://127.0.0.1:8790')
    })
    return '<!doctype html>'+copy.outerHTML
  })
  await writeFile(process.env.QA_OUT+'/'+name+'.html',html)
}
async function waitForReveal(page){
  await page.waitForFunction(()=>!document.querySelector('.ed-loading-screen'))
  // Visibility inherited by nested mounts is asserted after Chromium has painted it.
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))))
}
async function currentStyle(page, selector, property, pseudo=null){
  // The menu is replaced every second; select and read in one browser task.
  return page.evaluate(({selector,property,pseudo})=>getComputedStyle(document.querySelector(selector),pseudo)[property],{selector,property,pseudo})
}
const origin = 'http://127.0.0.1:18995'
const browser = await chromium.launch({headless: true,args:['--disable-gpu','--in-process-gpu']})
const html = '<div id="account-app"><h1>Готовый кабинет</h1><iframe src="/slow-video"></iframe></div><link rel="stylesheet" href="/visual.css"><script>EdabalansEmbed.waitUntilReady(document.getElementById("account-app"),fetch("/api/test-data").then(r=>{if(!r.ok)throw Error("Ошибка данных");return r.json()}))</script>'

function barrier() {
  let release
  const promise = new Promise(resolve => { release = resolve })
  return {promise, release}
}

try {
  // Canonical recipe links stay inside the open course, preserving its cache.
  const recipeLinks = await browser.newPage()
  await recipeLinks.route(origin+'/**', route=>route.fulfill({contentType:'text/html',body:'<article id="article"></article>'}))
  await recipeLinks.goto(origin)
  const linkedRecipeSource = courseHtml.slice(courseHtml.indexOf('function linkedRecipeStep('), courseHtml.indexOf('function bindSourceCourseLinks('))
  const bindingSource = linkedRecipeSource + courseHtml.slice(courseHtml.indexOf('function bindSourceCourseLinks('), courseHtml.indexOf('function renderMaterialMenu('))
  for (const sourceCourse of [null,'masterclass-21']) {
    await recipeLinks.evaluate(({source,sourceCourse})=>{
      const article=document.querySelector('#article')
      article.innerHTML='<a id="catalog" href="/lk?open=masterclass-21:day-15-recipes-part-2">Каталог</a><a id="recipe" href="/lk?open=masterclass-21:day-15-recipe-caesar">Цезарь</a><a id="next" href="/lk?open=masterclass-21:day-15-recipe-white-sauce">Следующий</a><a id="closed" href="/lk?open=masterclass-21:day-16-closed">Закрытый</a><a id="unopened" href="/lk?open=masterclass-21:day-16-unopened">Ещё не открыт</a><a id="prerequisite" href="/lk?open=masterclass-21:day-15-prerequisite">Предыдущий шаг</a><a id="foreign" href="https://example.org/lk?open=masterclass-21:day-15-recipe-caesar">Внешний</a><a id="other" href="/lk?open=calories:day-15-recipe-caesar">Другой курс</a>'
      const courseManifest={courseCode:sourceCourse?'recipes':'masterclass-21',sourceCourse}
      const days=[{number:15,steps:[{id:'day-15-recipes-part-2'},{id:'day-15-recipe-caesar',nested:true},{id:'day-15-recipe-white-sauce',nested:true},{id:'day-15-prerequisite'}]},{number:16,steps:[{id:'day-16-closed',locked:true},{id:'day-16-unopened'}]}]
      window.recipeTransitions=[];window.recipeEntryModes=[]
      const bind=new Function('courseManifest','days','stepIndexById','stepNavigable','unlocked','stepUnlocked','openLinearMaterial','openMenuMaterial',source+';return bindSourceCourseLinks')(
        courseManifest,days,(d,id)=>d.steps.findIndex(s=>s.id===id),(d,i)=>!d.steps[i].locked,
        n=>n===15,(d,i)=>d.steps[i].id!=='day-15-prerequisite',target=>{window.recipeEntryModes.push('linear');window.recipeTransitions.push(target.day.steps[target.index].id)},button=>{window.recipeEntryModes.push('menu');const d=days.find(d=>d.number===Number(button.dataset.day));window.recipeTransitions.push(d.steps[Number(button.dataset.materialIndex)].id)} )
      bind(article)
    }, {source:bindingSource,sourceCourse})
    const expectedCode=sourceCourse?'recipes':'masterclass-21'
    assert.equal(await recipeLinks.locator('#recipe').getAttribute('href'),'/lk?open='+expectedCode+':day-15-recipe-caesar')
    for(const id of ['catalog','recipe','next'])await recipeLinks.locator('#'+id).click()
    assert.deepEqual(await recipeLinks.evaluate(()=>window.recipeTransitions),['day-15-recipes-part-2','day-15-recipe-caesar','day-15-recipe-white-sauce'])
    assert.deepEqual(await recipeLinks.evaluate(()=>window.recipeEntryModes),Array(3).fill(sourceCourse?'linear':'menu'))
    assert.equal(new URL(recipeLinks.url()).pathname,'/')
    assert.deepEqual(await recipeLinks.evaluate(()=>['closed','foreign','other'].map(id=>document.getElementById(id).onclick)),[null,null,null])
    if(!sourceCourse)assert.deepEqual(await recipeLinks.evaluate(()=>['unopened','prerequisite'].map(id=>document.getElementById(id).onclick)),[null,null])
    assert.equal(await recipeLinks.evaluate(()=>document.getElementById('recipe').dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,ctrlKey:true}))),true)
    assert.equal(await recipeLinks.evaluate(()=>window.recipeTransitions.length),3)
  }
  const menuSource=linkedRecipeSource+courseHtml.slice(courseHtml.indexOf('function openMenuMaterial('),courseHtml.indexOf('function mountMaterialAssignment('))
  for(const alreadyOpened of [false,true]){
    const events=[],localState={},day={number:15,steps:[{id:'day-15-recipe-caesar'}]},localDays=Array(15).fill(null);localDays[14]=day
    const openMenu=new Function('unlocked','serverDay','SERVER_MODE','api','courseActionBody','applyCourse','state','save','closeMenu','resetRouteOverlays','openCourseStep','days','showActionError',menuSource+';return openMenuMaterial')(
      ()=>true,()=>({opened:alreadyOpened,can_open:true}),true,(url,options)=>{events.push([url,options.method]);return Promise.resolve({opened:true})},()=> '{}',()=>events.push('applied'),localState,()=>{},()=>{},()=>{},(d,i)=>events.push(d.steps[i].id),localDays,error=>{throw error})
    openMenu({disabled:false,dataset:{day:'15',materialIndex:'0'}})
    await new Promise(resolve=>setTimeout(resolve,0))
    assert.deepEqual(events,alreadyOpened?['day-15-recipe-caesar']:[['/api/masterclass/course/days/15/open','POST'],'applied','day-15-recipe-caesar'])
    assert.equal(localState.day,15)
  }
  const recipeNavSource=courseHtml.slice(courseHtml.indexOf('function recipeArticleNavigation('),courseHtml.indexOf('function openArticle('))
  const recipeOpenSource=courseHtml.slice(courseHtml.indexOf('function openArticle('),courseHtml.indexOf('function openDqsMaterial('))
  const recipeHandlers=['prev','next','article-outline'].map(id=>courseHtml.split('\n').find(line=>line.includes("document.querySelector('#"+id+"').onclick=")))
  const recipeNavChecks=await recipeLinks.evaluate(({source,handlers,openSource})=>{
    document.body.innerHTML='<button id="prev"></button><button id="article-outline"></button><button id="next"></button>'+['article','article-view','day','inline-app-view','questionnaire','messenger-popup','count'].map(id=>'<div id="'+id+'"></div>').join('')
    const d={number:15,steps:[{id:'kitchen'},{id:'day-15-recipes-part-2'},
      {id:'caesar',nested:true,parentStepId:'day-15-recipes-part-2'},
      {id:'closed',nested:true,parentStepId:'day-15-recipes-part-2',hidden:true},
      {id:'tuna',nested:true,parentStepId:'day-15-recipes-part-2'},
      {id:'vinaigrette',nested:true,parentStepId:'day-15-recipes-part-2'}]}
    d.topics=d.steps.map(step=>({stepId:step.id,title:step.id,contentLoaded:true}));const days=Array(15).fill(null);days[14]=d
    const courseManifest={courseCode:'masterclass-21'},state={day:15},calls=[]
    const run=new Function('courseManifest','stepIndexById','stepNavigable','stepUnlocked','days','state','openCourseStep','previousVisibleStep','linearNeighbor','openLinearMaterial','advanceCourseStep','returnToDay','openMenu','writeCourseRoute','materialMenu','materialMetaHtml','materialButtonText','renderMenu','renderArticleTopic',
      'var currentStep,current,readingPosition=null;function openedDay(){return true};'+source+openSource+handlers.join('\n')+';return function(i){openArticle(i)}')(
        courseManifest,(day,id)=>day.steps.findIndex(s=>s.id===id),(day,i)=>!day.steps[i].hidden&&!day.steps[i].locked,()=>true,days,state,
        (day,i)=>calls.push(day.steps[i].id),()=>0,()=>null,()=>{},()=>calls.push('advance'),()=>calls.push('day'),()=>calls.push('menu'),()=>{},()=>false,()=>'',()=> 'Далее',()=>{},()=>{})
    const result=[]
    for(const index of [2,4,5]){
      run(index);const prev=document.querySelector('#prev'),next=document.querySelector('#next'),outline=document.querySelector('#article-outline')
      const start=calls.length;prev.click();outline.click();next.click()
      result.push({previousDisabled:prev.disabled,nextDisabled:next.disabled,outline:outline.textContent,calls:calls.slice(start)})
    }
    run(0);document.querySelector('#article-outline').click()
    result.push({outline:document.querySelector('#article-outline').textContent,nextDisabled:document.querySelector('#next').disabled,calls:calls.slice(-2)})
    return result
  },{source:recipeNavSource,handlers:recipeHandlers,openSource:recipeOpenSource})
  assert.deepEqual(recipeNavChecks,[
    {previousDisabled:true,nextDisabled:false,outline:'Полный каталог',calls:['day-15-recipes-part-2','tuna']},
    {previousDisabled:false,nextDisabled:false,outline:'Полный каталог',calls:['caesar','day-15-recipes-part-2','vinaigrette']},
    {previousDisabled:false,nextDisabled:true,outline:'Полный каталог',calls:['tuna','day-15-recipes-part-2']},
    {outline:'Оглавление',nextDisabled:false,calls:['day','menu']}
  ])
  await recipeLinks.close()
  // The boundary is the real embed + browser DOM/CSS lifecycle, not a mocked loader.
  const page = await browser.newPage()
  const css = barrier(), data = barrier(), dataStarted = barrier()
  const counts = {session: 0, html: 0, css: 0}
  const errors = []
  page.on('pageerror', error => errors.push(String(error)))
  await page.route(origin + '/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/') return route.fulfill({contentType:'text/html; charset=utf-8',body:'<meta charset="utf-8"><div data-edabalans-app="account"></div><script src="/embed.js"></script>'})
    if (path === '/embed.js') return route.fulfill({contentType:'application/javascript',body:embed})
    if (path === '/api/account-auth/session') { counts.session++; return route.fulfill({json:{authenticated:true,email:'reader@example.test'}}) }
    if (path === '/apps/account.html') { counts.html++; return route.fulfill({contentType:'text/html',body:html}) }
    if (path === '/visual.css') { counts.css++; await css.promise; return route.fulfill({contentType:'text/css',body:'#account-app h1{color:rgb(17,142,216)}'}) }
    if (path === '/api/test-data') { dataStarted.release(); await data.promise; return route.fulfill({json:{ok:true}}) }
    if (path === '/slow-video') return route.abort()
    return route.fulfill({contentType:'application/javascript',body:''})
  })
  await page.goto(origin, {waitUntil:'domcontentloaded'})
  await page.locator('#account-app h1').waitFor({state:'attached'})
  assert.equal(await page.locator('.ed-loading-stage').textContent(), 'Загрузка страницы')
  assert.equal(await page.locator('#account-app h1').isVisible(), false)
  const before = await page.locator('.ed-loading-stage').boundingBox()
  await capture(page, 'loader-styles')
  css.release()
  await dataStarted.promise
  assert.equal(await page.locator('.ed-loading-stage').textContent(), 'Загрузка страницы', 'Cosmetic sub-stages must not cycle through extra captions')
  assert.equal(await page.locator('#account-app h1').isVisible(), false)
  const after = await page.locator('.ed-loading-stage').boundingBox()
  assert.equal(before.y, after.y, 'Changing the stage must not move the loader')
  data.release()
  await waitForReveal(page)
  assert.equal(await page.locator('#account-app h1').isVisible(), true)
  assert.equal(await page.locator('#account-app h1').evaluate(el=>getComputedStyle(el).color), 'rgb(17, 142, 216)')
  assert.deepEqual(counts, {session:1,html:1,css:1}, 'Prefetch and load share one request')
  await page.evaluate(() => EdabalansEmbed.load(document.getElementById('account-app')))
  assert.deepEqual(counts, {session:1,html:2,css:1}, 'Internal reload checks access to the fragment again and reuses shared CSS')
  assert.equal(await page.locator('#account-app h1').isVisible(), true)
  assert.deepEqual(errors, [])
  await page.close()

  // A failed stylesheet must not reveal unstyled content or poison the retry cache.
  const retry = await browser.newPage()
  let cssAttempts = 0, cssFailed = true
  await retry.route(origin + '/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/') return route.fulfill({contentType:'text/html; charset=utf-8',body:'<meta charset="utf-8"><div data-edabalans-app="account"></div><script src="/embed.js"></script>'})
    if (path === '/embed.js') return route.fulfill({contentType:'application/javascript',body:embed})
    if (path === '/api/account-auth/session') return route.fulfill({json:{authenticated:true,email:'reader@example.test'}})
    if (path === '/apps/account.html') return route.fulfill({contentType:'text/html',body:html})
    if (path === '/visual.css') { cssAttempts++; return route.fulfill({status:cssFailed?500:200,contentType:'text/css',body:'#account-app{color:blue}'}) }
    if (path === '/api/test-data') return route.fulfill({json:{ok:true}})
    return route.fulfill({contentType:'application/javascript',body:''})
  })
  await retry.goto(origin, {waitUntil:'domcontentloaded'})
  await retry.locator('.ed-loading-retry').waitFor()
  await capture(retry, 'loader-error')
  assert.equal(await retry.locator('#account-app h1').isVisible(), false)
  assert.equal(await retry.locator('.ed-loading-dots').count(), 0)
  const failedAttempts = cssAttempts
  cssFailed = false
  await retry.locator('.ed-loading-retry').click()
  await waitForReveal(retry)
  assert.equal(cssAttempts, failedAttempts + 1)
  assert.equal(await retry.locator('#account-app h1').isVisible(), true)
  await retry.close()

  // DQS legal acceptance remains actionable while its preflight is pending.
  const legal = await browser.newPage()
  await legal.route(origin + '/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/') return route.fulfill({contentType:'text/html; charset=utf-8',body:'<meta charset="utf-8"><div data-edabalans-app="dqs"></div><script src="/embed.js"></script>'})
    if (path === '/embed.js') return route.fulfill({contentType:'application/javascript',body:embed})
    if (path === '/api/account-auth/session') return route.fulfill({json:{authenticated:true,email:'reader@example.test'}})
    if (path === '/api/apps/dqs/access') return route.fulfill({json:{legal:{required:true,documents:[{code:'disclaimer',title:'Документ',summary:'Подтверждение',url:'/legal/disclaimer.html'}]}}})
    if (path === '/api/account/legal-acceptances') return route.fulfill({json:{legal:{required:false}}})
    if (path === '/apps/dqs.html') return route.fulfill({contentType:'text/html',body:'<div id="dqs-app"><h1>Приложение DQS</h1></div>'})
    return route.fulfill({contentType:'application/javascript',body:''})
  })
  await legal.goto(origin, {waitUntil:'domcontentloaded'})
  await legal.locator('[data-edabalans-dqs-legal]').check()
  await legal.locator('.edabalans-dqs-legal-action').click()
  await legal.locator('#dqs-app h1').waitFor({state:'visible'})
  await waitForReveal(legal)
  assert.equal(await legal.locator('#dqs-app h1').isVisible(), true)
  await legal.close()

  // Shared fragments retain their maintenance layout after root.innerHTML mounting.
  for(const app of ['calories-course','recipes','recipes-part-1','recipes-part-2']){
    const fragment=process.env.MAINTENANCE_ORIGIN
      ? await fetch(process.env.MAINTENANCE_ORIGIN+'/apps/'+app+'.html').then(response=>{assert.equal(response.status,200);return response.text()})
      : '<link rel="stylesheet" href="/assets/app-shell.css"><section id="'+app+'-app"><div class="ed-app-maintenance"><h1>На ремонте</h1><a class="ed-app-account-link ed-app-maintenance-account" href="/lk">Личный кабинет</a></div></section>'
    const paused=await browser.newPage({viewport:{width:360,height:1000}})
    const standaloneRecipes=app==='recipes'
    await paused.route(origin+'/**',async route=>{
      const path=new URL(route.request().url()).pathname
      if(path==='/'||path==='/recipes')return route.fulfill({contentType:'text/html; charset=utf-8',body:'<meta charset="utf-8"><main data-edabalans-app="'+app+'"'+(standaloneRecipes?' data-edabalans-maintenance':'')+'></main><script src="/embed.js"></script>'})
      if(path==='/embed.js')return route.fulfill({contentType:'application/javascript',body:embed})
      if(path==='/api/account-auth/session')return route.fulfill({json:standaloneRecipes?{authenticated:false}:{authenticated:true,email:'reader@example.test'}})
      if(path==='/apps/'+app+'.html')return route.fulfill({contentType:'text/html; charset=utf-8',body:fragment})
      if(path==='/assets/app-shell.css')return route.fulfill({contentType:'text/css',body:appShellCss})
      return route.fulfill({contentType:'application/javascript',body:''})
    })
    await paused.goto(origin+(standaloneRecipes?'/recipes':''),{waitUntil:'domcontentloaded'})
    await paused.waitForFunction(()=>!document.querySelector('.ed-loading-screen')&&document.querySelector('.ed-app-maintenance'))
    assert.equal(await paused.locator('.ed-app-maintenance').evaluate(el=>getComputedStyle(el).display),'grid')
    assert.equal(await paused.getByRole('heading',{name:'На ремонте'}).evaluate(el=>getComputedStyle(el).fontSize),'28px')
    assert.equal(await paused.getByRole('link',{name:'Личный кабинет'}).isVisible(),true)
    if(app==='calories-course')await capture(paused,'maintenance-mounted')
    await paused.close()
  }

  // The real native portal and account app must propagate readiness, not just our fixture.
  const account = {email:'reader@example.test',state:'ready',courses:[{app:'masterclass-course',code:'masterclass',product_code:'masterclass',owned:true,ready:true,title:'Мастер-класс'},{code:'calories',product_code:'calories',owned:false,ready:true,title:'Калорийный курс'}],applications:[]}
  const progress = {current_day:2,server_now:new Date().toISOString(),days:manifest.days.map(d=>({number:d.number,opened:d.number<=5,can_open:d.number<=5,completed:false,completed_steps:d.steps.map((_,i)=>i),checkmarks:{},first_opened_at:new Date().toISOString()}))}
  async function nativePage(query, delays) {
    const native = await browser.newPage({viewport:{width:delays.width||1440,height:1000},reducedMotion:'reduce'})
    const requests = {account:0,session:0,step:0,corpus:0,answers:[],submitted:0,completed:0}
    const checkoutRequests=[]
    const discussionAssetRequests=[]
    let discussionPushStatusRequests=0
    let discussionStatusRequests=0
    const accountSelections=[]
    const completedSteps=new Set((delays.progress||progress).days[0].completed_steps)
    const questionnaireStepIndex=(delays.manifest||manifest).days[0].steps.findIndex(step=>step.kind==='questionnaire')
    const faults = []
    let preferredMessenger='telegram'
    let feedbackAccepted=false
    await native.addInitScript(()=>{
      window.loaderCounts=[]
      window.reportedBrowserErrors=[]
      window.reportedBrowserErrorDetails=[]
      window.EdabalansBrowserErrors={report(action,error,context){window.reportedBrowserErrors.push({action,message:error.message,...context});window.reportedBrowserErrorDetails.push({action,context,network:!!error.noResponse,status:error.status||null})}}
      new MutationObserver(()=>loaderCounts.push(document.querySelectorAll('.ed-loading-screen,.ed-loading-inline').length)).observe(document,{childList:true,subtree:true})
    })
    if(delays.bodyReadFailure)await native.addInitScript(kind=>{
      const original=Response.prototype.json;let failed=false
      Response.prototype.json=function(){if(!failed&&this.url.endsWith('/answer')){failed=true;return Promise.reject(kind==='transport'?new TypeError('Body stream interrupted'):new SyntaxError('Malformed JSON'))}return original.call(this)}
    },delays.bodyReadFailure)
    native.on('pageerror',e=>faults.push(String(e)))
    native.on('console',message=>{if(message.type()==='warning')console.error(message.text())})
    await native.route('**/*', async route => {
      const url = new URL(route.request().url()), path = url.pathname
      if(path==='/lk'||(delays.path&&path===delays.path)){
        const body=delays.discussionFooter?portalHtml.replace('<script src="/site-footer.js" defer></script>',''):portalHtml
        return route.fulfill({contentType:'text/html; charset=utf-8',body})
      }
      if(path==='/embed.js')return route.fulfill({contentType:'application/javascript; charset=utf-8',body:embed})
      if(path==='/apps/account.html'){if(delays.html)delays.html.release();return route.fulfill({contentType:'text/html; charset=utf-8',body:accountHtml})}
      if(path==='/apps/masterclass-course.html')return route.fulfill({contentType:'text/html; charset=utf-8',body:courseHtml})
      if(path==='/apps/dqs.html')return route.fulfill({contentType:'text/html; charset=utf-8',body:dqsHtml})
      if(path==='/apps/strength.html')return route.fulfill({contentType:'text/html; charset=utf-8',body:strengthHtml})
      if(path==='/assets/strength-journal.css')return route.fulfill({contentType:'text/css',body:strengthJournalCss})
      if(path==='/assets/strength-journal-model.js')return route.fulfill({contentType:'application/javascript',body:strengthJournalModel})
      if(path==='/apps/dqs-category-rules.js')return route.fulfill({contentType:'application/javascript; charset=utf-8',body:dqsRules})
      if(path==='/apps/dqs-scoring.js')return route.fulfill({contentType:'application/javascript; charset=utf-8',body:dqsScoring})
      if(path==='/apps/masterclass-offers.html'){if(delays.special)await delays.special.promise;return route.fulfill({contentType:'text/html; charset=utf-8',body:delays.publicTariffPanel
        ? '<div id="masterclass-offers-app"></div><script src="/assets/masterclass.js"></script>'
        : '<div id="masterclass-offers-app">Готовые предложения</div>' })}
      if(path==='/assets/course-visual.css')return route.fulfill({contentType:'text/css',body:visualCss})
      if(path==='/assets/reading-position.css')return route.fulfill({contentType:'text/css',body:readingPositionCss})
      if(path==='/assets/reading-position.js')return route.fulfill({contentType:'application/javascript',body:readingPositionJs})
      if(path==='/api/account/reading-position')return route.fulfill({json:{version:0,position:null,saved_at:0}})
      if(path==='/assets/account-theme.css')return route.fulfill({contentType:'text/css',body:accountTheme})
      if(path==='/assets/account-theme.js')return route.fulfill({contentType:'application/javascript',body:accountThemeJs})
      if(path==='/assets/app-client-picker.mjs')return route.fulfill({contentType:'application/javascript',body:clientPickerJs})
      if(path==='/assets/masterclass.js')return route.fulfill({contentType:'application/javascript',body:questionnaireJs})
      if(delays.feedback&&path==='/assets/masterclass-feedback.js')return route.fulfill({contentType:'application/javascript',body:feedbackJs})
      if(delays.feedback&&path==='/assets/masterclass-feedback.css')return route.fulfill({contentType:'text/css',body:feedbackCss})
      if(path==='/assets/homepage-tariff-cards.js')return route.fulfill({contentType:'application/javascript',body:tariffCardsJs})
      if(path==='/assets/homepage-tariff-cards.html')return route.fulfill({contentType:'text/html; charset=utf-8',body:tariffCardsHtml})
      if(path==='/api/pricing/site')return route.fulfill({json:{tariffs:[{code:'site.masterclass.basic',name:'Минимальный',sale_amount:7800,benefits:[{icon:'book',text:'Основная программа Мастер-класса'}]}]}})
      if(delays.discussionAssets&&['/assets/masterclass-discussion.js','/assets/masterclass-discussion.css'].includes(path)){
        discussionAssetRequests.push(path)
        const gate=path.endsWith('.css')&&delays.discussionCssAssets?delays.discussionCssAssets:delays.discussionAssets
        await gate.promise
        if(delays.failDiscussionAsset===path&&discussionAssetRequests.filter(item=>item===path).length===1)return route.abort()
        const script=path.endsWith('.js')
        return route.fulfill({contentType:script?'application/javascript':'text/css',body:script?discussionJs:discussionCss})
      }
      if(delays.discussionAssets&&path==='/api/masterclass/discussion/day-01/push/status'){discussionPushStatusRequests++;return route.fulfill({json:{ok:true}})}
      if(delays.discussionAssets&&path==='/api/masterclass/discussion/day-01/thread')return route.fulfill({json:{profile:{name:'Тестовый профиль',about:'',avatar:null}}})
      if((delays.discussionOffer||delays.discussionExpired)&&path==='/assets/masterclass-discussion.js')return route.fulfill({contentType:'application/javascript',body:discussionJs})
      if(delays.discussionExpired&&path==='/site-footer.js'){
        if(delays.discussionFooter)await delays.discussionFooter.promise
        return route.fulfill({contentType:'application/javascript',body:footerJs})
      }
      if(delays.discussionExpired&&path==='/api/masterclass/discussion/day-01/status'){
        const mode=discussionStatusRequests++===0&&delays.discussionExpired==='after-mount'?'member':'expired'
        return route.fulfill({json:{mode,total:0,unread:0}})
      }
      if(delays.discussionExpired&&path==='/api/masterclass/discussion/day-01/thread')return route.fulfill({status:403,json:{detail:'Доступ к обсуждениям закончился.'}})
      if(delays.discussionOffer&&path==='/api/masterclass/discussion/day-01/status')return route.fulfill({json:{mode:'offer',description:'Доступ на 30 дней'}})
      if(delays.discussionOffer&&path==='/api/masterclass/account-offers'&&url.searchParams.get('focus_product_code')==='discussion'){
        return route.fulfill({json:{product_presentations:{discussion:{name:'Обсуждения',canonical_html:'<p>Полное описание обсуждений</p>'}},
          product_offer_actions:{discussion:[{composition:'single',offer_code:'single:discussion',title:'Обсуждения',price:2900}]}}})
      }
      if(path==='/assets/messenger-connection.mjs')return route.fulfill({contentType:'application/javascript',body:messengerConnection})
      if(path==='/assets/masterclass.css')return route.fulfill({contentType:'text/css',body:standaloneCss})
      if(path==='/assets/article-typography.css')return route.fulfill({contentType:'text/css',body:articleTypography})
      if(path==='/assets/article-note.css')return route.fulfill({contentType:'text/css',body:articleNote})
      if(url.hostname==='fonts.googleapis.com'){if(delays.fontCss)await delays.fontCss.promise;return route.fulfill({contentType:'text/css',body:''})}
      if(path==='/assets/account-visual.css'&&delays.fontFile)return route.fulfill({contentType:'text/css',body:'@font-face{font-family:Manrope;src:url(/slow-font.woff2)} .account-shell{font-family:Manrope,Arial}'})
      if(path==='/assets/account-visual.css')return route.fulfill({contentType:'text/css',body:accountVisual})
      if(path==='/assets/app-shell.css')return route.fulfill({contentType:'text/css',body:appShellCss})
      if(path==='/slow-font.woff2'){await delays.fontFile.promise;return route.abort()}
      if(path==='/assets/content-gallery.js')return route.fulfill({contentType:'application/javascript',body:galleryJs})
      if(path==='/assets/questionnaire-person.js')return route.fulfill({contentType:'application/javascript',body:personJs})
      if(path==='/assets/questionnaire-person.css')return route.fulfill({contentType:'text/css',body:personCss})
      if(path==='/course-assets/masterclass/article-components.js')return route.fulfill({contentType:'application/javascript',body:sliderJs})
      if(delays.appPalette){
        if(path==='/assets/site-typography.css')return route.fulfill({contentType:'text/css',body:typographyCss})
        if(/^\/assets\/fonts\/[\w-]+\.woff2$/.test(path)){
          const font=new URL('../../app/static/fonts/'+path.split('/').pop(),import.meta.url)
          return route.fulfill({contentType:'font/woff2',body:await readFile(font)})
        }
      }
      if(path.endsWith('.css'))return route.fulfill({contentType:'text/css',body:''})
      if(path==='/api/account-auth/session'){requests.session++;return route.fulfill({json:{authenticated:true,email:account.email}})}
      if(path==='/api/account-auth/account'){
        requests.account++
        const selected=route.request().headers()['x-edabalans-account-user']||''
        accountSelections.push(selected)
        if(delays.auth)await delays.auth.promise
        if(delays.loginRequired&&requests.account===1)return route.fulfill({status:401,json:{detail:'Требуется вход'}})
        if(delays.accountManager)return route.fulfill({json:{...account,email:selected?'client@example.test':account.email,account_manager:{can_manage:true,actor:{user_id:'00000000-0000-0000-0000-000000000001',email:account.email,display_name:'Владелец'},selected:selected?{user_id:selected,email:'client@example.test',display_name:'Анна Клиент'}:null}}})
        return route.fulfill({json:delays.account||account})
      }
      if(path==='/api/apps/manager/users')return route.fulfill({json:{ok:true,more:false,users:[{user_id:'00000000-0000-0000-0000-000000000002',email:'client@example.test',display_name:'Анна Клиент'}]}})
      if(path==='/api/account-auth/login')return route.fulfill({json:{ok:true,email:account.email,expires_at:'2026-10-19T00:00:00Z'}})
      if(path==='/api/payments/robokassa/account-offers/checkout'){checkoutRequests.push(route.request().postDataJSON());return route.fulfill({status:409,json:{detail:'Предложение изменилось'}})}
      if(path==='/api/apps/dqs'){
        const payload={ok:true,email:account.email,startDate:'2026-09-01',needsStartDate:false,days:[]},callback=url.searchParams.get('callback')
        return callback?route.fulfill({contentType:'application/javascript; charset=utf-8',body:callback+'('+JSON.stringify(payload)+')'}):route.fulfill({json:payload})
      }
      if(path==='/api/apps/strength')return route.fulfill({json:{ok:true,user:{user_id:'preview',email:account.email,display_name:'Предпросмотр'},workout:{workout_types:[],exercise_catalog:[],sessions:[],session_exercises:[],sets:[]}}})
      if(path==='/api/masterclass/messengers'||path==='/api/masterclass/messengers/preferred'){
        if(delays.failMessenger)return route.fulfill({status:503,json:{detail:'Тестовый сбой подключения'}})
        if(path.endsWith('/preferred'))preferredMessenger=route.request().postDataJSON().platform
        return route.fulfill({json:delays.messengers||{preferred_platform:preferredMessenger,linked:{telegram:{linked:true,preferred:preferredMessenger==='telegram'},max:{linked:true,preferred:preferredMessenger==='max'}}}})
      }
      if(path==='/api/masterclass/messenger-links'){
        const {platform}=route.request().postDataJSON()
        return route.fulfill({json:{platform,deep_link:origin+'/test-connect/'+platform}})
      }
      if(path==='/api/masterclass/account-offers'){if(delays.offers)await delays.offers.promise;return route.fulfill({json:{focusable_product_codes:['calories'],product_presentations:{calories:{name:'Калорийный курс',description:'Программа курса',features:[],program:[]}},product_offer_actions:{calories:[{composition:'single',offer_code:'single:calories',title:'Калорийный курс',price:2900}]}}})}
      if(path==='/api/masterclass/course/manifest')return route.fulfill({json:delays.manifest||manifest})
      if(path==='/api/masterclass/course'){
        requests.progressReads=(requests.progressReads||0)+1
        const payload=structuredClone(delays.progress||progress)
        if(delays.feedback){payload.feedback_pulse=feedbackAccepted?null:delays.feedback;if(feedbackAccepted)payload.days[4].completed=true}
        return route.fulfill({json:payload})
      }
      if(delays.feedback&&path==='/api/masterclass/course/feedback/5'){
        requests.feedback=(requests.feedback||0)+1
        if(requests.feedback===1){feedbackAccepted=Boolean(delays.feedbackCommitted);return route.abort('timedout')}
        if(delays.feedbackRetryRejected&&requests.feedback===2)return route.fulfill({status:422,json:{detail:'Invalid feedback answers'}})
        feedbackAccepted=true
        const payload=structuredClone(delays.progress||progress);payload.days[4].completed=true;payload.feedback_pulse=null
        return route.fulfill({json:payload})
      }
      if(/\/steps\/\d+\/complete$/.test(path)){
        const index=Number(path.match(/\/steps\/(\d+)\/complete$/)[1])
        requests.completeAttempts=(requests.completeAttempts||0)+1
        if(delays.failFirstCompletion&&requests.completeAttempts===1)return route.abort('timedout')
        if(path.includes('/days/1/')&&index>questionnaireStepIndex&&!completedSteps.has(questionnaireStepIndex))return route.fulfill({status:409,json:{detail:{reason:'previous_step_not_completed'}}})
        completedSteps.add(index);requests.completed++;
        const updated=structuredClone(delays.progress||progress)
        const day=Number(path.match(/\/days\/(\d+)\//)[1]);updated.days[day-1].completed_steps=day===1?[...completedSteps]:[...new Set([...updated.days[day-1].completed_steps,index])]
        return route.fulfill({json:updated})
      }
      if(delays.failDayOpen&&path==='/api/masterclass/course/days/2/open'){
        requests.dayOpen=(requests.dayOpen||0)+1
        if(requests.dayOpen===1)return delays.failDayOpen==='network'?route.abort('timedout'):route.fulfill({status:500,json:{detail:'Internal day-open failure'}})
        const updated=structuredClone(delays.progress||progress);updated.days[1].opened=true;updated.current_day=2
        // Subsequent task-open/progress reads must see the committed day-open response.
        delays.progress=updated
        return route.fulfill({json:updated})
      }
      if(path.endsWith('/task/open')){
        requests.taskOpened=(requests.taskOpened||0)+1
        if(!completedSteps.has(questionnaireStepIndex))return route.fulfill({status:409,json:{detail:{reason:'materials_not_completed'}}})
        const updated=structuredClone(delays.progress||progress)
        updated.days[0].completed_steps=[...completedSteps]
        updated.days[0].task_opened=true
        return route.fulfill({json:updated})
      }
      if(path==='/api/masterclass/course/materials'){
        const id=url.searchParams.get('step_id')
        if(id){requests.step++;if(delays.article)await delays.article.promise;if(delays.failArticle&&requests.step===1)return route.fulfill({status:404,json:{detail:'Synthetic article failure'}});return route.fulfill({json:{materials:id==='day-04-dqs'?{}:{[id]:{html:'<p>Готовое содержимое выбранной статьи.</p><img class="article-inline-image" src="https://cdn.example.test/diagram.svg" alt="Проверка обычного изображения">',word_count:5,version:1}}}})}
        requests.corpus++;if(delays.corpus)await delays.corpus.promise;return route.fulfill({json:{materials:{}}})
      }
      if(path.includes('/questionnaires/')){
        if(path.endsWith('/answer')){
          requests.answers.push(route.request().postDataJSON())
          if(delays.answerSave&&requests.answers.length===1)await delays.answerSave.promise
          if(delays.abortFirstAnswer&&requests.answers.length===1)return route.abort('timedout')
          return route.fulfill({status:delays.failAnswer?500:200,json:delays.failAnswer?{detail:'Save failed'}:{ok:true}})
        }
        if(path.endsWith('/submit')){
          requests.submitted++
          if(delays.questionnaireSubmit)await delays.questionnaireSubmit.promise
          const courseStepCompleted=delays.questionnaireCourseStepCompleted!==false
          if(courseStepCompleted)completedSteps.add(questionnaireStepIndex)
          return route.fulfill({json:{ok:true,messenger_link_status:'queued',course_step_completed:courseStepCompleted}})
        }
        if(delays.questionnaire)await delays.questionnaire.promise
        return route.fulfill({json:{questions:delays.questions||[],answers:[],copy:delays.questionnaireCopy,personFields:delays.personFields||[],personParameters:delays.personParameters||{}}})
      }
      if(path.includes('/course/content/')){if(delays.asset)await delays.asset.promise;return route.fulfill({contentType:'text/plain; charset=utf-8',body:'## Инструкция DQS\n\nГотовое описание приложения.'})}
      if(path==='/diagram.svg')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="600"><rect width="1200" height="600" fill="#eaf8ff"/><rect x="50" y="50" width="1100" height="500" fill="#27aff5"/></svg>'})
      if(path.startsWith('/api/'))return route.fulfill({json:{ok:true}})
      return route.fulfill({contentType:'application/javascript',body:''})
    })
    await native.goto(origin+(delays.path||'/lk')+query,{waitUntil:'domcontentloaded'})
    return {native,requests,faults,checkoutRequests,accountSelections,discussionAssetRequests,discussionPushStatusRequests:()=>discussionPushStatusRequests}
  }
  // Discussion assets belong to Settings, so they cannot delay the cabinet dashboard.
  for(const width of [390,1440]){
    const discussionAssets=barrier(),discussionCssAssets=barrier(),started=Date.now()
    const cabinet=await nativePage('',{discussionAssets,discussionCssAssets,width})
    await waitForReveal(cabinet.native)
    console.log(`Discussion critical path ${width}: ${Date.now()-started} ms; ${cabinet.discussionAssetRequests.length} requests before dashboard`)
    assert.equal(cabinet.discussionAssetRequests.length,0,'Dashboard must not prefetch discussion assets')
    assert(await cabinet.native.locator('[data-app="masterclass-course"]').isEnabled())
    await cabinet.native.getByRole('button',{name:'Настройки',exact:true}).click()
    await waitUntil(()=>cabinet.discussionAssetRequests.length===2)
    discussionAssets.release()
    const settings=cabinet.native.getByRole('dialog',{name:'Настройки',exact:true})
    await cabinet.native.waitForFunction(()=>window.EdabalansMasterclassDiscussion)
    assert.equal(await settings.getByRole('switch',{name:'Уведомления на этом устройстве'}).count(),0,'Notification controls must wait for their stylesheet')
    discussionCssAssets.release()
    await settings.getByRole('switch',{name:'Уведомления на этом устройстве'}).waitFor()
    assert.equal(cabinet.discussionPushStatusRequests(),1)
    await settings.getByRole('button',{name:'Закрыть',exact:true}).click()
    await settings.waitFor({state:'hidden'})
    await cabinet.native.getByRole('button',{name:'Настройки',exact:true}).click()
    await settings.getByRole('switch',{name:'Уведомления на этом устройстве'}).waitFor()
    assert.equal(cabinet.discussionAssetRequests.length,2)
    assert.equal(cabinet.discussionPushStatusRequests(),1)
    assert.deepEqual(cabinet.faults,[])
    await cabinet.native.close()
  }

  // A direct settings deep link can retry the failed assets without reloading the account.
  for(const failDiscussionAsset of ['/assets/masterclass-discussion.css','/assets/masterclass-discussion.js']){
    const failedDiscussionAssets=barrier()
    failedDiscussionAssets.release()
    const directSettings=await nativePage('?account_settings=profile',{discussionAssets:failedDiscussionAssets,failDiscussionAsset})
    await waitForReveal(directSettings.native)
    const directDialog=directSettings.native.getByRole('dialog',{name:'Настройки',exact:true})
    await directDialog.getByRole('button',{name:'Повторить',exact:true}).waitFor()
    await directDialog.locator('[name="name"]').waitFor()
    assert.equal(await directDialog.locator('[name="name"]').inputValue(),'Тестовый профиль')
    const initialDocument=await directSettings.native.evaluate(()=>performance.timeOrigin)
    await directDialog.getByRole('button',{name:'Повторить',exact:true}).click()
    await directDialog.getByRole('switch',{name:'Уведомления на этом устройстве'}).waitFor()
    assert.equal(directSettings.discussionAssetRequests.length,3,'Only the failed asset must be requested again')
    assert.equal(directSettings.discussionPushStatusRequests(),1)
    assert.equal(await directSettings.native.evaluate(()=>performance.timeOrigin),initialDocument,'Retry must retain the current document')
    assert.equal(await directSettings.native.locator('.ed-loading-screen').count(),0)
    assert.deepEqual(directSettings.faults,[])
    await directSettings.native.close()
  }

  const unusedDiscussionAssets=barrier()
  for(const [query,options,ready] of [
    ['',{loginRequired:true},'#login-form'],
    ['',{account:{...account,legal:{required:true,documents:[{code:'disclaimer',title:'Документ',accepted:false}]}}},'#accept-legal'],
    ['?account_settings=install',{},'.account-settings-dialog[open] iframe:not([hidden])'],
  ]){
    const cabinet=await nativePage(query,{...options,discussionAssets:unusedDiscussionAssets})
    await waitForReveal(cabinet.native)
    await cabinet.native.locator(ready).waitFor()
    assert.equal(cabinet.discussionAssetRequests.length,0)
    await cabinet.native.close()
  }
  unusedDiscussionAssets.release()

  // Density is presentation only: preserve cards/actions, the existing theme and messenger editor.
  const compact=await nativePage('?layout=rows',{})
  await waitForReveal(compact.native)
  assert.equal(await compact.native.locator('#account-app').getAttribute('data-account-layout'),'compact')
  const initialCards=await compact.native.locator('.account-card').count()
  const settings=compact.native.getByRole('dialog',{name:'Настройки',exact:true})
  const openSettings=compact.native.getByRole('button',{name:'Настройки',exact:true})
  const selectedMessenger=settings.locator('.account-messenger-row')
    .filter({has:compact.native.getByText('MAX',{exact:true})})
    .locator('.messenger-state.connected').filter({hasText:'Основной'})
  await openSettings.click()
  await settings.locator('[data-account-preferred="max"]').click()
  await selectedMessenger.waitFor()
  await settings.getByRole('button',{name:'Закрыть',exact:true}).click()
  await settings.waitFor({state:'hidden'})
  for(const mode of ['full','compact']){
    await compact.native.locator('button[data-account-layout]').click()
    assert.equal(await compact.native.locator('#account-app').getAttribute('data-account-layout'),mode)
    assert.equal(await compact.native.locator('.account-card').count(),initialCards,'Density must retain the product set')
    assert.equal(await compact.native.locator('.account-theme-toggle').count(),1,'Reuse the single existing theme control')
    await openSettings.click()
    await selectedMessenger.waitFor()
    await settings.getByRole('button',{name:'Закрыть',exact:true}).click()
    await settings.waitFor({state:'hidden'})
  }
  await compact.native.locator('button[data-account-layout]').click()
  await compact.native.goto(origin+'/lk')
  await waitForReveal(compact.native)
  assert.equal(await compact.native.locator('#account-app').getAttribute('data-account-layout'),'full','Remember the selected density')
  assert.deepEqual(compact.faults,[])
  await compact.native.close()

  const accountPicker=await nativePage('',{accountManager:true})
  await waitForReveal(accountPicker.native)
  await accountPicker.native.getByRole('button',{name:'Выбрать приложение'}).waitFor()
  await accountPicker.native.locator('[data-account-profile]').click()
  await accountPicker.native.locator('.ed-client-popup[open]').waitFor()
  await accountPicker.native.getByRole('searchbox',{name:'Имя, фамилия или email'}).fill('Клиент')
  await accountPicker.native.locator('.ed-client-row').filter({hasText:'client@example.test'}).click()
  await accountPicker.native.waitForURL('**/lk?account_user=00000000-0000-0000-0000-000000000002')
  await waitForReveal(accountPicker.native)
  assert.equal(await accountPicker.native.locator('.account-session-email').textContent(),'client@example.test')
  assert.equal(accountPicker.accountSelections.at(-1),'00000000-0000-0000-0000-000000000002')
  const chooseApp=accountPicker.native.getByRole('button',{name:'Выбрать приложение'})
  await chooseApp.click()
  const accountApps=accountPicker.native.getByRole('navigation',{name:'Приложения',exact:true})
  const strengthLink=accountApps.getByRole('link',{name:'Силовые',exact:true})
  assert.equal(new URL(await strengthLink.getAttribute('href')).searchParams.get('app_user'),'00000000-0000-0000-0000-000000000002')
  await accountPicker.native.keyboard.press('Escape')
  await accountApps.waitFor({state:'hidden'})
  await accountPicker.native.locator('[data-app="masterclass-course"]').click()
  await accountPicker.native.locator('#day .topic').first().waitFor()
  assert.equal(new URL(accountPicker.native.url()).searchParams.get('account_user'),'00000000-0000-0000-0000-000000000002')
  await accountPicker.native.goBack()
  await accountPicker.native.locator('.account-grid').waitFor()
  await accountPicker.native.getByRole('button',{name:'Выбрать приложение'}).waitFor()
  await accountPicker.native.locator('[data-account-profile]').click()
  await accountPicker.native.getByRole('button',{name:'Мой кабинет',exact:true}).click()
  await accountPicker.native.waitForURL(origin+'/lk')
  await waitForReveal(accountPicker.native)
  assert.equal(await accountPicker.native.locator('.account-session-email').textContent(),account.email)
  assert.equal(accountPicker.accountSelections.at(-1),'')
  assert.deepEqual(accountPicker.faults,[])
  await accountPicker.native.close()

  // A cabinet embedded from another app must still own a canonical /lk history entry.
  const historyFlow=await nativePage('',{path:'/training'})
  await waitForReveal(historyFlow.native)
  assert.equal(new URL(historyFlow.native.url()).pathname,'/lk')
  await historyFlow.native.locator('[data-app="masterclass-course"]').click()
  await historyFlow.native.locator('#day .topic').first().waitFor({state:'visible'})
  await historyFlow.native.locator('#day .topic').first().click()
  await historyFlow.native.locator('#article-view:not([hidden]) #article h1').waitFor()
  assert.equal(new URL(historyFlow.native.url()).searchParams.has('course_material'),true)
  assert.equal(await historyFlow.native.locator('#back').textContent(),'← Назад')
  await historyFlow.native.goBack()
  await historyFlow.native.locator('#day:not([hidden]) .hero').waitFor()
  await historyFlow.native.goBack()
  await historyFlow.native.locator('.account-grid').waitFor()
  assert.equal(new URL(historyFlow.native.url()).pathname,'/lk')
  assert.equal(new URL(historyFlow.native.url()).searchParams.has('account_app'),false)
  await historyFlow.native.goForward()
  await historyFlow.native.locator('#day .topic').first().waitFor({state:'visible'})
  await historyFlow.native.goForward()
  await historyFlow.native.locator('#article-view:not([hidden]) #article h1').waitFor()
  assert.equal(historyFlow.requests.account,1,'In-cabinet history must not repeat frontend login')
  assert.deepEqual(historyFlow.faults,[])
  await historyFlow.native.close()

  const loginFlow=await nativePage('',{loginRequired:true})
  await loginFlow.native.locator('#login-form').waitFor({state:'visible'})
  await loginFlow.native.locator('[name="email"]').fill(account.email)
  await loginFlow.native.locator('[name="password"]').fill('correct-horse-battery-staple')
  await loginFlow.native.getByRole('button',{name:'Войти'}).click()
  await loginFlow.native.locator('.account-card').first().waitFor({state:'visible'})
  assert.equal(loginFlow.requests.account,2,'Login must reload the complete account payload before rendering the dashboard')
  assert.equal(await loginFlow.native.locator('[data-course-code=masterclass]').getByRole('button',{name:'Открыть Мастер-класс',exact:true}).isVisible(),true)
  assert.deepEqual(loginFlow.faults,[])
  await loginFlow.native.close()

  const auth=barrier(), offers=barrier(), prefetched=barrier(), fontCss=barrier(), fontFile=barrier()
  const dashboard=await nativePage('',{auth,offers,html:prefetched,fontCss,fontFile})
  await dashboard.native.locator('.ed-loading-screen').waitFor()
  assert.equal(await dashboard.native.locator('.ed-loading-stage').textContent(),'Проверка авторизации')
  await prefetched.promise
  assert.equal(await dashboard.native.locator('#account-app').count(),0,'Prefetch must not execute the app before authorization')
  auth.release()
  await waitForReveal(dashboard.native)
  assert.equal(await dashboard.native.locator('.account-card').first().isVisible(),true,'Offers and fonts must not delay the first useful screen')
  await dashboard.native.waitForFunction(()=>document.fonts.status==='loading')
  assert.equal(await dashboard.native.locator('[data-product-sale="calories"]').isEnabled(),true,'Course description must not wait for background prices')
  offers.release()
  await dashboard.native.locator('[data-offer-product="calories"]').waitFor()
  assert.equal(await dashboard.native.locator('[data-offer-product="calories"]').isEnabled(),true,'Background offer must remain purchasable')
  assert.equal(await dashboard.native.evaluate(()=>Math.max(...loaderCounts)),1,'Native portal and app share one loader')
  assert.deepEqual(dashboard.requests,{account:1,session:0,step:0,corpus:0,answers:[],submitted:0,completed:0})
  assert.deepEqual(dashboard.faults,[])
  fontCss.release();fontFile.release()
  await dashboard.native.locator('[data-course-code="calories"] h3').click()
  await dashboard.native.locator('.mc-sale-dialog--product').waitFor({state:'visible'})
  assert.equal(await dashboard.native.locator('.mc-sale-dialog--product .mc-sale-header h1').textContent(),'Калорийный курс')
  assert.equal(await dashboard.native.locator('[data-course-code="calories"] .account-course-state-icon').count(),0)
  assert.equal(await dashboard.native.locator('.account-grid').count(),1,'Sales popup must preserve the cabinet behind it')
  await dashboard.native.locator('[data-product-buy="single:calories"]').click()
  await dashboard.native.locator('.mc-native-checkout__dialog').waitFor({state:'visible'})
  assert.equal(await dashboard.native.locator('.mc-sale-dialog--product').count(),0)
  await dashboard.native.locator('.mc-native-checkout__submit').click()
  assert.equal(dashboard.checkoutRequests.length,0,'Payment requires consent')
  await dashboard.native.locator('.mc-native-checkout [name="accept_offer"]').check()
  await dashboard.native.locator('.mc-native-checkout [name="data_consent"]').check()
  await dashboard.native.locator('.mc-native-checkout__submit').click()
  await dashboard.native.locator('.mc-native-checkout__error').filter({hasText:'Предложение изменилось'}).waitFor()
  assert.deepEqual(dashboard.checkoutRequests,[{offer_code:'single:calories',focus_product_code:'calories',accept_offer:true,data_consent:true}])
  await dashboard.native.locator('.mc-native-checkout__close').click()
  assert.equal(await dashboard.native.locator('.account-grid').isVisible(),true)
  assert.deepEqual(dashboard.faults,[])
  await dashboard.native.close()

  const discussionSale=await nativePage('?course_day=1',{discussionOffer:true})
  const discussionEntry=discussionSale.native.getByRole('region',{name:'Обсуждение дня'})
  await discussionEntry.getByRole('button',{name:'Открыть обсуждение',exact:true}).click()
  await discussionSale.native.getByRole('dialog',{name:'Обсуждения'}).getByText('Полное описание обсуждений',{exact:true}).waitFor()
  await discussionSale.native.locator('[data-product-buy="single:discussion"]').click()
  await discussionSale.native.locator('.mc-native-checkout__dialog').waitFor({state:'visible'})
  assert.equal(discussionSale.checkoutRequests.length,0)
  await discussionSale.native.locator('.mc-native-checkout [name="accept_offer"]').check()
  await discussionSale.native.locator('.mc-native-checkout [name="data_consent"]').check()
  await discussionSale.native.locator('.mc-native-checkout__submit').click()
  await discussionSale.native.locator('.mc-native-checkout__error').filter({hasText:'Предложение изменилось'}).waitFor()
  assert.deepEqual(discussionSale.checkoutRequests,[{offer_code:'single:discussion',focus_product_code:'discussion',accept_offer:true,data_consent:true}])
  await discussionSale.native.close()

  for(const discussionExpired of ['already-expired','after-mount']){
    const discussionFooter=barrier()
    const expiredPage=await nativePage('?course_day=1',{discussionExpired,discussionFooter,width:360})
    const action=expiredPage.native.getByRole('region',{name:'Обсуждение дня'}).locator('button.next-button')
    await action.waitFor()
    const closeOutline=expiredPage.native.locator('#sidebar.open #close')
    if(await closeOutline.isVisible())await closeOutline.click()
    await action.click()
    const contacts=expiredPage.native.getByRole('dialog',{name:'Продолжить общение'})
    await contacts.getByText('Загружаем контакты…',{exact:true}).waitFor()
    discussionFooter.release()
    await contacts.getByText('Напишите мне в личные сообщения.',{exact:true}).waitFor()
    assert.equal(await contacts.getByRole('link',{name:'Telegram',exact:true}).getAttribute('href'),'https://t.me/FitnessSergey')
    assert.equal(await contacts.getByRole('link',{name:'MAX',exact:true}).getAttribute('href'),'https://max.ru/u/f9LHodD0cOJjmbADdxMaO0UzEfR_55NRvOSwSuS3C6mWE5T27DPcpczbvEw')
    await contacts.getByRole('button',{name:'Закрыть',exact:true}).click()
    await contacts.waitFor({state:'detached'})
    assert.equal(await action.evaluate(element=>element===document.activeElement),true)
    await action.click()
    await contacts.getByRole('link',{name:'Telegram',exact:true}).waitFor()
    await expiredPage.native.close()
  }

  const publicEntry=await nativePage('',{publicTariffPanel:true,account:{...account,courses:[{...account.courses[1],purchase_mode:'public_masterclass_tariffs'}],
    applications:['dqs','strength','recipes','metabolism'].map(code=>({code,title:code,ready:true,owned:false}))}})
  await waitForReveal(publicEntry.native)
  assert.equal(await publicEntry.native.locator('[data-product-sale]').count(),0)
  assert.equal(await publicEntry.native.locator('.application-grid [data-public-masterclass="true"]').count(),1)
  await publicEntry.native.locator('[data-application-code=dqs] [data-public-masterclass="true"]').click()
  const tariffPanel=publicEntry.native.getByRole('dialog',{name:'Тарифы Мастер-класса'})
  await tariffPanel.getByText('Основная программа Мастер-класса',{exact:true}).waitFor()
  assert.equal(await tariffPanel.getByRole('link',{name:'Перейти на главную',exact:true}).count(),2)
  assert.equal(await tariffPanel.getByRole('link',{name:'на главной странице моего сайта',exact:true}).getAttribute('href'),origin+'/')
  await tariffPanel.getByText('Мастер-класс длится 21 день.',{exact:true}).waitFor()
  await tariffPanel.getByRole('button',{name:'Начать прямо сейчас!',exact:true}).waitFor()
  const tariffIcons = await tariffPanel.locator('use[href^="#edb-icon-"]').evaluateAll(icons =>
    icons.map(icon => Boolean(document.getElementById(icon.getAttribute('href').slice(1)))))
  assert(tariffIcons.length > 0 && tariffIcons.every(Boolean), 'Every shared tariff icon resolves in the account dialog')
  await tariffPanel.getByRole('button',{name:'Закрыть',exact:true}).click()
  assert.equal(await tariffPanel.count(),0)
  assert.equal(await publicEntry.native.locator('[data-application-code=dqs] [data-public-masterclass="true"]').evaluate(el=>el===document.activeElement),true)
  assert.equal(new URL(publicEntry.native.url()).pathname,'/lk')
  await publicEntry.native.close()

  const legacyEntry=await nativePage('',{account:{...account,legacy_portal:{available:true}}})
  await waitForReveal(legacyEntry.native)
  await legacyEntry.native.waitForFunction(()=>window.__accountOfferContext?.focusable_product_codes)
  assert.equal(await legacyEntry.native.locator('[data-product-sale]').count(),0,'Legacy accounts retain their existing upgrade/purchase route')
  await legacyEntry.native.locator('[data-offer-product="calories"]').click()
  await legacyEntry.native.locator('#masterclass-offers-app[data-edabalans-account-offer="true"]').waitFor()
  await legacyEntry.native.close()

  const maintenanceAccount={...account,courses:[account.courses[0],
    {code:'calories',product_code:'calories',title:'Калорийный курс',owned:false,ready:false,maintenance:true},
    {code:'recipes',product_code:'recipes',title:'Система рецептов',owned:true,ready:false,maintenance:true},
    {code:'strength',product_code:'training',title:'Курс по тренировкам',owned:false,ready:false}],
    applications:[{code:'recipes',title:'Калькулятор и каталог рецептов',owned:true,ready:false,maintenance:true}]}
  const maintenance=await nativePage('?calories_stage=1&layout=full',{account:maintenanceAccount})
  await maintenance.native.locator('.account-card').first().waitFor({state:'visible'})
  for(const title of ['Калорийный курс','Система рецептов']){
    const card=maintenance.native.locator('.account-card').filter({has:maintenance.native.getByRole('heading',{name:title,exact:true})})
    assert.equal(await card.getByRole('button',{name:'На ремонте',exact:true}).isDisabled(),true)
    assert.equal(await card.locator('[data-app],[data-offer-product]').count(),0)
  }
  const trainingCard=maintenance.native.locator('[data-course-code="strength"]')
  const comingSoon=trainingCard.getByRole('button',{name:'Скоро',exact:true})
  await comingSoon.click()
  const explanation=maintenance.native.getByRole('dialog',{name:'Мини-курс «Тренировки»'})
  await explanation.getByText('Точная дата открытия пока не объявлена.',{exact:false}).waitFor()
  await explanation.getByRole('button',{name:'Закрыть',exact:true}).click()
  await explanation.waitFor({state:'detached'})
  async function checkRecipesMaintenanceDialog(){
    const recipesButton=maintenance.native.locator('[data-application-code="recipes"]').getByRole('button',{name:'Скоро',exact:true})
    const background=button=>button.evaluate(element=>getComputedStyle(element).backgroundColor)
    assert.equal(await background(recipesButton),await background(comingSoon))
    await recipesButton.click()
    const report=maintenance.native.getByRole('dialog',{name:'Калькулятор и каталог рецептов'})
    await report.getByText('На ремонте',{exact:true}).waitFor()
    await report.getByRole('button',{name:'Закрыть',exact:true}).click()
    await report.waitFor({state:'detached'})
  }
  await checkRecipesMaintenanceDialog()
  assert.equal(await maintenance.native.locator('[data-app="masterclass-course"]').isEnabled(),true)
  await maintenance.native.waitForFunction(()=>window.__accountOfferContext?.focusable_product_codes)
  assert.equal(await maintenance.native.locator('[data-offer-product="calories"]').count(),0,'Late offers must not enable maintenance purchases')
  await maintenance.native.locator('button[data-account-layout]').click()
  await checkRecipesMaintenanceDialog()
  const compactTrainingAction=trainingCard.getByRole('button',{name:'Скоро',exact:true})
  assert.equal(await compactTrainingAction.getAttribute('data-offer-product'),null)
  await compactTrainingAction.click()
  await explanation.getByText('Точная дата открытия пока не объявлена.',{exact:false}).waitFor()
  await explanation.getByRole('button',{name:'Закрыть',exact:true}).click()
  await explanation.waitFor({state:'detached'})
  for(const title of ['Калорийный курс','Система рецептов']){
    const card=maintenance.native.locator('.account-card').filter({has:maintenance.native.getByRole('heading',{name:title,exact:true})})
    assert.equal(await card.getByRole('button',{name:'На ремонте',exact:true}).isDisabled(),true,'Compact view must preserve maintenance locks')
  }
  await capture(maintenance.native,'account-maintenance')
  await captureSnapshot(maintenance.native,'account-maintenance')
  assert.deepEqual(maintenance.faults,[])
  await maintenance.native.close()

  const navigation=await nativePage('',{appPalette:true,account:{...account,applications:[
    {code:'dqs',title:'DQS',owned:true,ready:true,app:'dqs'},
    {code:'strength',title:'Силовые тренировки',owned:true,ready:true,app:'strength'}]}})
  await navigation.native.evaluate(()=>localStorage.setItem('dqs_tutorial_seen_reader@example.test','1'))
  for(const app of ['dqs','strength']){
    await navigation.native.locator('[data-application-code="'+app+'"] h3').click()
    const header = navigation.native.locator('#'+app+'-app')
    const switcher = header.getByRole('button',{name:'Выбрать приложение',exact:true})
    await switcher.waitFor()
    if(app==='strength'){
      assert.equal(await header.getByRole('dialog',{name:'Начать новую тренировку?'}).count(),0)
      const intro=navigation.native.getByRole('dialog',{name:'Как вести журнал',exact:true})
      await intro.getByRole('button',{name:'Закрыть обучение',exact:true}).click()
      await intro.waitFor({state:'detached'})
      assert.equal(await header.evaluate(el=>el.inert),false)
    }
    for(const width of [360,430,768,1440]){
      await navigation.native.setViewportSize({width,height:1000})
      const box=await switcher.boundingBox()
      assert(box&&box.width>0&&box.x>=0&&box.x+box.width<=width)
    }
    if(app==='dqs'){
      const dqsPage=navigation.native
      await dqsPage.setViewportSize({width:397,height:720})
      const date=dqsPage.locator('.dqs-chip-date')
      assert(await date.evaluate(el=>el.scrollWidth<=el.clientWidth+1),'A long date and its day number fit in the compact header')
      const previous=dqsPage.getByRole('button',{name:'Предыдущий день'})
      const next=dqsPage.getByRole('button',{name:'Следующий день'})
      for(const [arrow,direction] of [[previous,-1],[next,1]]){
        assert(await arrow.locator('svg').isVisible())
        assert(await arrow.evaluate(el=>{
          const style=getComputedStyle(el)
          const value=style.getPropertyValue('--ed-app-direction').trim()
          const swatch=document.createElement('span')
          swatch.style.backgroundColor=value
          return !!value && style.color===swatch.style.backgroundColor && style.backgroundColor==='rgb(255, 255, 255)'
        }),'Day navigation uses the directional accent on white')
        assert.equal(await arrow.locator('svg').evaluate(svg=>{
          const tip=[...svg.querySelectorAll('path')].find(p=>p.getBBox().height>0)
          return Math.sign(tip.getPointAtLength(tip.getTotalLength()/2).x-12)
        }),direction,'Arrow points in the direction of the day change')
      }
      const [dateBox,previousBox,nextBox,segmentBox]=await Promise.all(
        [date,previous,next,dqsPage.getByRole('group',{name:'Вид дневника'})].map(node=>node.boundingBox())
      )
      assert(previousBox.y>dateBox.y&&nextBox.y===previousBox.y)
      const upper=await dqsPage.locator('.dqs-date-field').boundingBox()
      assert.equal(upper.height,segmentBox.height)
      assert(previousBox.x+previousBox.width<segmentBox.x && segmentBox.x+segmentBox.width<nextBox.x)
      assert.equal(await dqsPage.locator('.dqs-date-field').evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(255, 255, 255)')
      assert(previousBox.x<segmentBox.x&&nextBox.x>segmentBox.x)
      const dayNumber=async()=>Number((await dqsPage.locator('.dqs-day-index').innerText()).split('№')[1])
      const currentDay=await dayNumber()
      const point=await date.boundingBox()
      const x=Math.ceil(point.x + point.width/2),y=Math.ceil(point.y + point.height/2)
      const touch=await dqsPage.context().newCDPSession(dqsPage)
      await touch.send('Emulation.setTouchEmulationEnabled',{enabled:true})
      await touch.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x,y}]})
      await touch.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x:x+65,y}]})
      await touch.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]})
      await touch.detach()
      assert.equal(await dayNumber(),currentDay,'A swipe leaves the selected day in place')
      await previous.click()
      assert.equal(await dayNumber(),currentDay-1,'The previous-day button opens the preceding diary day')
      await date.focus()
      await dqsPage.keyboard.press('ArrowRight')
      assert.equal(await dayNumber(),currentDay)
      await dqsPage.keyboard.press('ArrowRight')
      const confirm=dqsPage.locator('#dqs-modal-ok')
      await confirm.waitFor({state:'visible'})
      assert(await confirm.evaluate(button=>button===document.activeElement),'The end-of-range dialog takes focus')
      for(const key of ['Tab','Shift+Tab']){
        await dqsPage.keyboard.press(key)
        assert(await confirm.evaluate(button=>button.closest('[role="dialog"]').contains(document.activeElement)),
          'Keyboard focus stays in the end-of-range dialog')
      }
      await confirm.click()
    }
    await capture(navigation.native,'navigation-'+app)
    await captureSnapshot(navigation.native,'navigation-'+app)
    await switcher.click()
    const menu=navigation.native.getByRole('navigation',{name:'Приложения',exact:true})
    const back=menu.getByRole('link',{name:'Личный кабинет',exact:true})
    assert.equal(await menu.getByRole('link').first().getAttribute('href'),origin+'/lk')
    await back.click()
    await navigation.native.locator('.account-card').first().waitFor({state:'visible'})
  }
  assert.deepEqual(navigation.faults,[])
  await navigation.native.close()

  const managedStrength=await nativePage('',{account:{...account,
    account_manager:{can_manage:true,actor:{user_id:'00000000-0000-0000-0000-000000000001',email:account.email}},
    applications:[{code:'strength',title:'Силовые тренировки',owned:true,ready:true,app:'strength'}]}})
  await managedStrength.native.setViewportSize({width:1440,height:1000})
  await managedStrength.native.locator('[data-app="strength"]').click()
  const wideToolbar=managedStrength.native.locator('.st-session-toolbar');
  await wideToolbar.getByRole('button',{name:'Выбрать приложение',exact:true}).click()
  assert.equal(await managedStrength.native.locator('#st-walk').count(),0,'The manager can switch apps without the client intro')
  const strengthApps=managedStrength.native.getByRole('navigation',{name:'Приложения',exact:true});
  await strengthApps.getByRole('link',{name:'Силовые',exact:true}).waitFor();
  assert.equal(await managedStrength.native.getByRole('dialog',{name:'Приложения',exact:true}).count(),0);
  await managedStrength.native.keyboard.press('Escape');
  await strengthApps.waitFor({state:'hidden'});
  await wideToolbar.getByRole('button',{name:'Выбрать клиента',exact:true}).click()
  await managedStrength.native.getByRole('searchbox',{name:'Имя, фамилия или email'}).waitFor()
  assert.deepEqual(managedStrength.faults,[])
  await managedStrength.native.close()

  // Selection and completion are independent: revisiting a completed day keeps
  // the active card, gold number and completion checkmark at the same time.
  const completedSelectedProgress=structuredClone(progress)
  completedSelectedProgress.current_day=2
  completedSelectedProgress.days[0].completed=true
  completedSelectedProgress.days[0].completed_at=new Date().toISOString()
  const completedSelected=await nativePage('?course_day=2&theme=light',{progress:completedSelectedProgress})
  await completedSelected.native.waitForFunction(()=>!document.querySelector('.ed-loading-screen')&&document.querySelector('#days .day-button[data-day="2"]')?.classList.contains('active'))
  await waitForReveal(completedSelected.native)
  const completedSelectedDay=completedSelected.native.locator('#days .day-button[data-day="1"]')
  assert.equal(await completedSelectedDay.evaluate(element=>element.classList.contains('done')),true,'The earlier day is already completed before revisiting it')
  assert.equal(await completedSelectedDay.evaluate(element=>element.classList.contains('active')),false,'A completed day is not active before the user selects it')
  assert.equal(await completedSelected.native.locator('#days .day-button.active').count(),1,'Only the currently selected day is active before revisiting')
  const activeUnfinishedDay=completedSelected.native.locator('#days .day-button[data-day="2"]')
  assert.equal(await activeUnfinishedDay.evaluate(element=>element.classList.contains('done')),false,'The current ordinary day starts unfinished')
  assert.doesNotMatch(await currentStyle(completedSelected.native,'#days .day-button[data-day="2"]','boxShadow'),/rgb\(255, 194, 90\)/,'An active unfinished ordinary day does not acquire the recipe marker')
  await completedSelectedDay.click()
  await completedSelected.native.mouse.move(1200,500)
  for(const width of [360,430,768,1440]){
    await completedSelected.native.setViewportSize({width,height:1000})
    if(width<=900&&!await completedSelected.native.locator('#sidebar').evaluate(element=>element.classList.contains('open')))await completedSelected.native.locator('#menu').click()
    assert.equal(await completedSelected.native.locator('#days .day-button.active').count(),1,'Exactly one day remains active at '+width+'px')
    assert.equal(await completedSelectedDay.evaluate(element=>element.classList.contains('active')),true,'A revisited completed day remains selected at '+width+'px')
    assert.equal(await completedSelectedDay.evaluate(element=>element.classList.contains('done')),true,'The selected day retains its completed state at '+width+'px')
    assert.match(await currentStyle(completedSelected.native,'#days .day-button[data-day="1"]','backgroundColor'),/^rgba\(17, 142, 216, 0\.(27|32)\)$/,'The selected completed day keeps the active or active-hover card background at '+width+'px')
    const selectedNumberBackground=await currentStyle(completedSelected.native,'#days .day-button[data-day="1"] .day-number','backgroundImage')
    assert.match(selectedNumberBackground,/linear-gradient\(/,'The selected completed day keeps a gradient number at '+width+'px')
    assert.match(selectedNumberBackground,/rgb\(255, 194, 90\)/,'The selected completed day keeps the agreed gold start color at '+width+'px')
    assert.match(selectedNumberBackground,/rgb\(243, 154, 47\)/,'The selected completed day keeps the agreed gold end color at '+width+'px')
    assert.doesNotMatch(await currentStyle(completedSelected.native,'#days .day-button[data-day="1"]','boxShadow'),/rgb\(255, 194, 90\)/,'A selected ordinary day does not acquire the recipe marker at '+width+'px')
    const recipeDay=completedSelected.native.locator('#days .day-button.recipe').first()
    assert.equal(await recipeDay.count()>0,true,'The course exposes a recipe day at '+width+'px')
    assert.equal(await recipeDay.evaluate(element=>element.classList.contains('active')),false,'The recipe day starts non-selected at '+width+'px')
    await completedSelected.native.waitForFunction(()=>{
      const recipe=document.querySelector('#days .day-button.recipe:not(.active)')
      return recipe?.isConnected&&getComputedStyle(recipe).boxShadow.includes('rgb(255, 194, 90)')
    })
    assert.match(await currentStyle(completedSelected.native,'#days .day-button.recipe','boxShadow'),/rgb\(255, 194, 90\)/,'A recipe day keeps its permanent gold marker at '+width+'px')
    assert.equal(await currentStyle(completedSelected.native,'#days .day-button[data-day="1"] .day-state','content','::after'),'"✓"','The selected completed day keeps its checkmark at '+width+'px')
    if(process.env.QA_OUT){
      await mkdir(process.env.QA_OUT,{recursive:true})
      await completedSelected.native.screenshot({path:process.env.QA_OUT+'/course-completed-selected-day-'+width+'.png'})
    }
  }
  await completedSelected.native.setViewportSize({width:1440,height:1000})
  await completedSelected.native.locator('#days .day-button[data-day="1"]').hover()
  assert.doesNotMatch(await currentStyle(completedSelected.native,'#days .day-button[data-day="1"]','boxShadow'),/rgb\(255, 194, 90\)/,'Hover does not add the recipe marker to an ordinary selected day')
  await completedSelected.native.locator('#days .day-button.recipe').first().hover()
  await completedSelected.native.waitForFunction(()=>{
    const recipe=document.querySelector('#days .day-button.recipe:hover')
    return recipe?.isConnected&&getComputedStyle(recipe).boxShadow.includes('rgb(255, 194, 90)')
  })
  assert.deepEqual(completedSelected.faults,[])
  await completedSelected.native.close()

  const ordinaryMaterial=await nativePage('?course_day=1&course_material=day-01-article-02&theme=light',{progress})
  await ordinaryMaterial.native.waitForFunction(()=>!document.querySelector('.ed-loading-screen')&&document.querySelector('#days .day-button[data-day="1"]')?.classList.contains('current-material'))
  const ordinaryMaterialDay=ordinaryMaterial.native.locator('#days .day-button[data-day="1"]')
  assert.equal(await ordinaryMaterialDay.evaluate(element=>element.classList.contains('recipe')),false,'The open ordinary material remains non-recipe')
  assert.doesNotMatch(await currentStyle(ordinaryMaterial.native,'#days .day-button[data-day="1"]','boxShadow'),/rgb\(255, 194, 90\)/,'An open material does not add the recipe marker to an ordinary day')
  assert.deepEqual(ordinaryMaterial.faults,[])
  await ordinaryMaterial.native.close()

  const messengerIndex=manifest.days[0].steps.findIndex(step=>step.id==='day-01-messenger-link')
  const messengerProgress=structuredClone(progress)
  messengerProgress.current_day=1
  messengerProgress.days[0].completed_steps=[0,1]

  const failedMessenger=await nativePage('?course_day=1',{progress:messengerProgress,messengers:null,failMessenger:true})
  const messengerAlert=failedMessenger.native.waitForEvent('dialog')
  const dismissed=messengerAlert.then(async dialog=>{
    assert.match(dialog.message(),/Не удалось сохранить действие/)
    await dialog.dismiss()
  })
  await failedMessenger.native.locator('#day [data-step="'+messengerIndex+'"]').click()
  await dismissed
  assert.deepEqual(await failedMessenger.native.evaluate(()=>window.reportedBrowserErrors),[
    {action:'messenger-open',message:'Тестовый сбой подключения',surface:'masterclass-course',day:1},
  ])
  await failedMessenger.native.close()

  for(const linked of [true,false]){
    const messengers={
      preferred_platform:linked?'telegram':null,
      require_link:!linked,
      require_preferred:false,
      linked:{telegram:{linked,preferred:linked},max:{linked,preferred:false}},
    }
    const {native,requests,faults}=await nativePage('?course_day=1',{progress:messengerProgress,messengers})
    const dialogs=[]
    native.on('dialog',async dialog=>{dialogs.push(dialog.message());await dialog.dismiss()})
    if(!linked){
      await native.locator('#day [data-step="'+messengerIndex+'"]').waitFor()
      await native.clock.install()
    }
    await native.locator('#day [data-step="'+messengerIndex+'"]').click()
    const panel=native.locator('#messenger-popup')
    await panel.waitFor()
    const next=panel.getByRole('button',{name:'Продолжить →',exact:true})
    if(linked){
      await native.waitForFunction(()=>!document.querySelector('#messenger-close').disabled)
      assert.equal(requests.completed,1,'An existing connection completes the course step')
      await next.click()
      await native.locator('#article-view').waitFor()
    }else{
      await panel.getByRole('link',{name:'Подключить Telegram',exact:true}).waitFor()
      await panel.getByRole('link',{name:'Подключить MAX',exact:true}).waitFor()
      assert.equal(await next.isDisabled(),true)
      assert.equal(requests.completed,0,'The course step stays incomplete until an account is linked')
      await native.clock.fastForward(60001)
      const recheck=panel.getByRole('button',{name:'Проверить ещё раз',exact:true})
      await recheck.waitFor()
      messengers.require_link=false
      messengers.preferred_platform='telegram'
      messengers.linked.telegram={linked:true,preferred:true}
      await recheck.click()
      await native.waitForFunction(()=>!document.querySelector('#messenger-close').disabled)
      assert.equal(requests.completed,1,'Rechecking a new connection completes the course step')
    }
    assert.deepEqual(dialogs,[])
    assert.deepEqual(faults,[])
    await native.close()
  }

  const messengerRetry=await nativePage('?course_day=1',{progress:messengerProgress,failFirstCompletion:true,messengers:{preferred_platform:'telegram',require_link:false,require_preferred:false,linked:{telegram:{linked:true,preferred:true},max:{linked:false,preferred:false}}}})
  const messengerErrors=[]
  messengerRetry.native.on('dialog',async dialog=>{messengerErrors.push(dialog.message());await dialog.dismiss()})
  await messengerRetry.native.locator('#day [data-step="'+messengerIndex+'"]').click()
  await messengerRetry.native.locator('#messenger-recheck').waitFor({state:'visible'})
  assert.match(messengerErrors[0],/VPN.*Проверить ещё раз/)
  assert.equal(await messengerRetry.native.locator('#messenger-close').isDisabled(),true)
  await messengerRetry.native.locator('#messenger-recheck').click()
  await messengerRetry.native.waitForFunction(()=>!document.querySelector('#messenger-close').disabled)
  assert.equal(messengerRetry.requests.completeAttempts,2)
  assert.equal(messengerRetry.requests.completed,1)
  await messengerRetry.native.close()

  for(const failure of ['network','server']){
    const dayOpenProgress=structuredClone(progress);dayOpenProgress.current_day=1;dayOpenProgress.days[1].opened=false
    const dayOpen=await nativePage('?course_day=1',{progress:dayOpenProgress,failDayOpen:failure})
    const messages=[];dayOpen.native.on('dialog',async dialog=>{messages.push(dialog.message());await dialog.dismiss()})
    const dayButton=dayOpen.native.locator('#days .day-button[data-day="2"]')
    await dayButton.click()
    await waitUntil(()=>messages.length===1)
    if(failure==='network')assert.match(messages[0],/VPN.*Оглавление.*день 2/)
    else assert.equal(messages[0],'Неизвестная ошибка. Напишите мне.')
    assert.equal(await dayOpen.native.locator('#days .day-button[data-day="1"]').evaluate(el=>el.classList.contains('active')),true)
    await dayButton.click()
    await dayOpen.native.waitForFunction(()=>document.querySelector('#days .day-button[data-day="2"]').classList.contains('active'))
    assert.equal(dayOpen.requests.dayOpen,2)
    await dayOpen.native.close()
  }

  const readyProgress=structuredClone(progress)
  readyProgress.current_day=1
  Object.assign(readyProgress.days[0],{completed:true,task_opened:true,next_day_unlock_at:new Date(Date.now()-60000).toISOString()})
  readyProgress.days[1].opened=false
  const next=await nativePage('?course_day=1',{progress:readyProgress,failDayOpen:'server'})
  await waitForReveal(next.native)
  await next.native.locator('#next-button').click()
  await next.native.locator('#gate.visible').waitFor()
  assert.deepEqual(await next.native.evaluate(()=>window.reportedBrowserErrorDetails),[
    {action:'course-save',context:{surface:'masterclass-course',day:1},network:false,status:500},
  ])
  await next.native.locator('#next-button').click()
  await next.native.waitForFunction(()=>document.querySelector('#days .day-button[data-day="2"]').classList.contains('active'))
  assert.equal(await next.native.evaluate(()=>window.reportedBrowserErrorDetails.length),1)
  await next.native.close()

  const recipeIncompleteProgress=structuredClone(progress)
  Object.assign(recipeIncompleteProgress.days[5],{opened:true,can_open:true,completed:false,completed_at:null})
  const recipeIncomplete=await nativePage('?course_day=6&theme=light',{progress:recipeIncompleteProgress})
  await recipeIncomplete.native.waitForFunction(()=>!document.querySelector('.ed-loading-screen')&&document.querySelector('#days .day-button[data-day="6"]')?.classList.contains('active'))
  await waitForReveal(recipeIncomplete.native)
  const activeRecipeDay=recipeIncomplete.native.locator('#days .day-button[data-day="6"]')
  assert.equal(await activeRecipeDay.evaluate(element=>element.classList.contains('recipe')),true,'The selected recipe day retains its type')
  assert.equal(await activeRecipeDay.evaluate(element=>element.classList.contains('done')),false,'The selected recipe day can be unfinished')
  assert.equal(await activeRecipeDay.evaluate(element=>element.classList.contains('locked')),false,'The selected recipe day is genuinely available')
  assert.match(await currentStyle(recipeIncomplete.native,'#days .day-button[data-day="6"]','boxShadow'),/rgb\(255, 194, 90\)/,'An active unfinished recipe day keeps its marker')
  await recipeIncomplete.native.locator('#day .topic-list [data-step="0"]').click()
  await recipeIncomplete.native.waitForFunction(()=>document.querySelector('#days .day-button[data-day="6"]')?.classList.contains('current-material'))
  assert.match(await currentStyle(recipeIncomplete.native,'#days .day-button[data-day="6"]','boxShadow'),/rgb\(255, 194, 90\)/,'A recipe day keeps its marker while a material is open')
  assert.deepEqual(recipeIncomplete.faults,[])
  await recipeIncomplete.native.close()

  const recipeCompletedProgress=structuredClone(recipeIncompleteProgress)
  Object.assign(recipeCompletedProgress.days[5],{completed:true,completed_at:new Date().toISOString()})
  const recipeCompleted=await nativePage('?course_day=6&theme=light',{progress:recipeCompletedProgress})
  await recipeCompleted.native.waitForFunction(()=>!document.querySelector('.ed-loading-screen')&&document.querySelector('#days .day-button[data-day="6"]')?.classList.contains('active'))
  await waitForReveal(recipeCompleted.native)
  const completedRecipeDay=recipeCompleted.native.locator('#days .day-button[data-day="6"]')
  assert.equal(await completedRecipeDay.evaluate(element=>element.classList.contains('done')),true,'The selected recipe day is genuinely completed')
  assert.match(await currentStyle(recipeCompleted.native,'#days .day-button[data-day="6"]','boxShadow'),/rgb\(255, 194, 90\)/,'A selected completed recipe day keeps its marker')
  await recipeCompleted.native.locator('#days .day-button[data-day="5"]').click()
  await recipeCompleted.native.waitForFunction(()=>document.querySelector('#days .day-button[data-day="5"]')?.classList.contains('active'))
  await recipeCompleted.native.waitForFunction(()=>{
    const recipe=document.querySelector('#days .day-button[data-day="6"]')
    return recipe?.isConnected&&recipe.classList.contains('recipe')&&getComputedStyle(recipe).boxShadow.includes('rgb(255, 194, 90)')
  })
  assert.equal(await completedRecipeDay.evaluate(element=>element.classList.contains('active')),false,'The completed recipe day becomes non-selected after navigation')
  assert.match(await currentStyle(recipeCompleted.native,'#days .day-button[data-day="6"]','boxShadow'),/rgb\(255, 194, 90\)/,'A non-selected completed recipe day keeps its marker')
  assert.deepEqual(await recipeCompleted.native.locator('#days .day-button.recipe').evaluateAll(elements=>elements.map(element=>Number(element.dataset.day))),[6,7,8,15],'Only the four canonical days retain the recipe marker')
  assert.deepEqual(recipeCompleted.faults,[])
  await recipeCompleted.native.close()

  // Day totals count article reading time and a real displayed video only.
  // Intro copy and zero-minute service steps stay outside the estimate.
  for(const [dayNumber,expectedMinutes] of [[1,28],[2,23],[3,64],[4,64]]){
    const durationPage=await nativePage('?course_day='+dayNumber,{progress:{...progress,current_day:dayNumber}})
    await durationPage.native.waitForFunction(()=>!document.querySelector('.ed-loading-screen')&&document.querySelector('#day .hero h1'))
    await waitForReveal(durationPage.native)
    assert.match(
      await durationPage.native.locator('#day .eyebrow-time').textContent(),
      new RegExp('≈ '+expectedMinutes+' минут'),
      'Day '+dayNumber+' must show its article and displayed-video total',
    )
    const sourceDay=manifest.days[dayNumber-1]
    for(const step of sourceDay.steps.filter(item=>!item.hidden&&item.durationMinutes===0)){
      const index=sourceDay.steps.findIndex(item=>item.id===step.id)
      assert.equal(
        await durationPage.native.locator('#day [data-step="'+index+'"] .topic-meta').count(),
        0,
        step.id+' must not show a zero-minute label',
      )
    }
    assert.deepEqual(durationPage.faults,[])
    await durationPage.native.close()
  }

  const oneMinuteManifest=structuredClone(manifest)
  oneMinuteManifest.days[1].steps[0].durationMinutes=1
  const oneMinutePage=await nativePage('?course_day=2',{manifest:oneMinuteManifest,progress:{...progress,current_day:2}})
  await oneMinutePage.native.waitForFunction(()=>!document.querySelector('.ed-loading-screen')&&document.querySelector('#day .hero h1'))
  await waitForReveal(oneMinutePage.native)
  assert.equal(await oneMinutePage.native.locator('#day [data-step="0"] .topic-meta').textContent(),'≈ 1 минута')
  assert.deepEqual(oneMinutePage.faults,[])
  await oneMinutePage.native.close()

  const displayedVideoManifest=structuredClone(manifest)
  displayedVideoManifest.days[0].media='none'
  displayedVideoManifest.days[0].videoId='https://cdn.example.test/day-one.mp4'
  displayedVideoManifest.days[0].video=7
  const displayedVideoPage=await nativePage('?course_day=1',{manifest:displayedVideoManifest,progress:{...progress,current_day:1}})
  await displayedVideoPage.native.waitForFunction(()=>!document.querySelector('.ed-loading-screen')&&document.querySelector('#day .media.video'))
  await waitForReveal(displayedVideoPage.native)
  assert.match(await displayedVideoPage.native.locator('#day .eyebrow-time').textContent(),/≈ 35 минут/)
  assert.deepEqual(displayedVideoPage.faults,[])
  await displayedVideoPage.native.close()

  // A deep link prefetches the course before mounting it; dashboard entry mounts it
  // before the first course fetch. Both must expose exactly the same visual system.
  const courseSkin = native => native.evaluate(() => {
    const selectors=['.sidebar','.sidebar-account','.course-name','.content','.hero h1','.hero .day-label',
      '.day-button[data-day="2"] .day-number','.day-button[data-day="3"] .day-number',
      '.topic','.topic-index','.assignment','.next-day'];
    const properties=['backgroundColor','backgroundImage','color','fontFamily','fontSize','fontWeight',
      'borderColor','borderRadius','padding','width','maxWidth'];
    return Object.fromEntries(selectors.map(selector=>{
      const element=document.querySelector(selector);
      if(!element) return [selector,null];
      const css=getComputedStyle(element);
      return [selector,Object.fromEntries(properties.map(property=>[property,css[property]]))];
    }));
  });
  for(const theme of ['light','dark'])for(const width of [360,430,619,620,621,768,900,901,1440,1920]){
    const entry={width,progress:{...progress,current_day:3}};
    const deep=await nativePage('?course_day=3&theme='+theme,entry);
    await deep.native.waitForFunction(()=>!document.querySelector('.ed-loading-screen')&&document.querySelector('#day .hero h1'));
    await waitForReveal(deep.native);
    const expected=await courseSkin(deep.native);
    assert(expected['.sidebar']&&expected['.hero h1']&&expected['.topic'],'Compare rendered course blocks, not missing nodes');
    assert.equal(expected['.content'].fontWeight,'400','Course body text must not inherit dashboard font weight');
    assert(expected['.hero .day-label'],'The day designation must be rendered');
    assert.match(expected['.hero .day-label'].backgroundImage,/linear-gradient\(/,'Transparent day text must retain its visible gold gradient');
    assert.match(expected['.hero .day-label'].backgroundImage,/rgb\(255, 194, 90\)/,'Preserve the agreed gold start color');
    assert.match(expected['.hero .day-label'].backgroundImage,/rgb\(243, 154, 47\)/,'Preserve the agreed gold end color');
    const fromDashboard=await nativePage('?theme='+theme,entry);
    await fromDashboard.native.locator('[data-app="masterclass-course"]').waitFor({state:'visible'});
    await fromDashboard.native.locator('[data-app="masterclass-course"]').click();
    await fromDashboard.native.waitForFunction(()=>!document.querySelector('.ed-loading-screen')&&document.querySelector('#day .hero h1'));
    await fromDashboard.native.waitForFunction(()=>document.querySelector('#days .day-button[data-day="3"]')?.classList.contains('active'));
    await waitForReveal(fromDashboard.native);
    assert.deepEqual(await courseSkin(fromDashboard.native),expected,'Direct and dashboard course skin must match at '+theme+' '+width);
    assert.equal(await deep.native.locator('link[href*="/assets/course-visual.css"]').count(),1,'Course has one canonical stylesheet');
    assert.deepEqual(deep.faults,[]);assert.deepEqual(fromDashboard.faults,[]);
    if(process.env.QA_OUT&&[360,430,768,901,1440,1920].includes(width)){
      await deep.native.screenshot({path:process.env.QA_OUT+'/parity-direct-'+theme+'-'+width+'.png'});
      await fromDashboard.native.screenshot({path:process.env.QA_OUT+'/parity-dashboard-'+theme+'-'+width+'.png'});
    }
    await deep.native.close();await fromDashboard.native.close();
  }

  const article=barrier(), corpus=barrier()
  const direct=await nativePage('?course_day=2&course_material=day-02-article-01',{article,corpus})
  await direct.native.waitForFunction(()=>document.querySelector('#article p')?.textContent.includes('Загрузка материала'))
  assert.equal(await direct.native.locator('#masterclass-course-app').isVisible(),false)
  assert.equal(await direct.native.locator('.ed-loading-screen').count(),1,'Portal, account and course must share one loader')
  assert.equal(await direct.native.locator('.ed-loading-screen .ed-loading-stage').count(),1)
  assert.equal(await direct.native.locator('.ed-loading-screen .ed-loading-stage').textContent(),'Загрузка страницы','Nested loading must replace authorization without cycling cosmetic captions')
  article.release()
  await waitForReveal(direct.native)
  assert.equal(await direct.native.locator('#article').isVisible(),true)
  assert.match(await direct.native.locator('#article').textContent(),/Готовое содержимое/)
  assert.equal(direct.requests.step,1)
  assert.equal(direct.requests.corpus,0,'Opening one article must not request the whole corpus')
  assert.deepEqual(direct.faults,[])
  assert.equal(await direct.native.evaluate(()=>Math.max(...loaderCounts)),1)
  await capture(direct.native,'native-material')
  if(process.env.QA_OUT) {
    const snapshot=await direct.native.evaluate(()=>{const copy=document.documentElement.cloneNode(true);copy.querySelectorAll('script').forEach(e=>e.remove());copy.querySelectorAll('link[href]').forEach(e=>{e.href=e.href.replace('http://127.0.0.1:18995','http://127.0.0.1:8796')});copy.querySelector('.article-inline-image').src='data:image/svg+xml,%3Csvg xmlns="http://www.w3.org/2000/svg" width="1200" height="600"%3E%3Crect width="1200" height="600" fill="%2327aff5"/%3E%3C/svg%3E';const base=document.createElement('base');base.href='http://127.0.0.1:8796/';copy.querySelector('head').prepend(base);return '<!doctype html>'+copy.outerHTML})
    await writeFile(process.env.QA_OUT+'/ready-material.html',snapshot)
  }
  for(const width of [360,430]) {
    await direct.native.setViewportSize({width,height:1000})
    await direct.native.waitForFunction(expectedWidth=>innerWidth===expectedWidth&&matchMedia('(max-width:620px)').matches,width)
    await direct.native.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))))
    const box=await direct.native.locator('.article-inline-image').boundingBox()
    assert(box.x>=-1&&box.x+box.width<=width+1,'Ordinary image preserves mobile edge-to-edge bounds: '+JSON.stringify({width,box}))
  }
  corpus.release()
  await direct.native.close()

  const mdCopy={title:'Название из программы',leadHtml:'<p>Подводка из MD</p>',button:'Кнопка из MD',noteHtml:'<p>После формы из MD</p>',questions:[{code:'parameters',promptHtml:'<p><strong>Подсказка из MD</strong></p>'}]}
  const mdManifest=structuredClone(manifest)
  const mdStep=mdManifest.days[0].steps.find(step=>step.id==='day-01-questionnaire')
  mdStep.title=mdCopy.title;mdStep.label=mdCopy.title;mdStep.editorialHtml=mdCopy.leadHtml
  const mdQuestions=[{code:'parameters',title:'Вопрос из MD',prompt:'Подсказка из MD',answer:'Прежний ответ'}]
  const mdForm=await nativePage('?course_day=1&course_material=day-01-questionnaire',{manifest:mdManifest,questions:mdQuestions,questionnaireCopy:mdCopy,personFields,personParameters})
  await mdForm.native.locator('#q-fields textarea').waitFor()
  assert.equal(await mdForm.native.locator('#questionnaire-title').textContent(),mdCopy.title)
  assert.equal(await mdForm.native.locator('#q-submit').textContent(),mdCopy.button)
  assert.equal(await mdForm.native.locator('#q-fields strong').textContent(),'Подсказка из MD')
  assert.equal(await mdForm.native.locator('#q-fields textarea').inputValue(),'Прежний ответ')
  assert.equal(await mdForm.native.locator('#q-note').textContent(),'После формы из MD')
  for(const width of [360,430,720,721,768,999,1000,1440,1920]){await mdForm.native.setViewportSize({width,height:900});await capture(mdForm.native,'questionnaire-person-course-'+width,true)}
  await mdForm.native.close()
  mdStep.editorialHtml=''
  const emptyMdForm=await nativePage('?course_day=1&course_material=day-01-questionnaire',{manifest:mdManifest,questions:mdQuestions,questionnaireCopy:{...mdCopy,leadHtml:''}})
  await emptyMdForm.native.locator('#q-fields textarea').waitFor()
  assert.equal(await emptyMdForm.native.locator('#questionnaire-lead').isVisible(),false,'Deleting MD prelude must not resurrect legacy prose')
  await emptyMdForm.native.close()
  const standalone=await browser.newPage()
  await standalone.addInitScript(()=>{
    window.reportedBrowserErrorDetails=[]
    window.EdabalansBrowserErrors={report(action,error,context){window.reportedBrowserErrorDetails.push({action,context,network:!!error.noResponse,status:error.status||null})}}
  })
  let standaloneCopy=mdCopy, standaloneAnswers=[], standaloneSubmissions=0
  await standalone.route(origin+'/**',route=>{
    const path=new URL(route.request().url()).pathname
    if(path==='/')return route.fulfill({contentType:'text/html; charset=utf-8',body:'<link rel="stylesheet" href="/masterclass.css"><link rel="stylesheet" href="/person.css"><div id="onboarding-questionnaire-app"></div><script>window.EdabalansAppContext={app:"onboarding-questionnaire"};window.EdabalansIdentity={email:"reader@example.test"}</script><script src="/person.js"></script><script src="/questionnaire.js"></script>'})
    if(path==='/person.js')return route.fulfill({contentType:'application/javascript',body:personJs})
    if(path==='/person.css')return route.fulfill({contentType:'text/css',body:personCss})
    if(path==='/masterclass.css')return route.fulfill({contentType:'text/css',body:standaloneCss})
    if(path==='/questionnaire.js')return route.fulfill({contentType:'application/javascript',body:questionnaireJs})
    if(path==='/api/masterclass/questionnaires/onboarding')return route.fulfill({json:{questions:mdQuestions,copy:standaloneCopy,personFields,personParameters}})
    if(path==='/api/masterclass/questionnaires/onboarding/answer'){
      standaloneAnswers.push(route.request().postDataJSON())
      return standaloneAnswers.length===1?route.abort('timedout'):route.fulfill({json:{ok:true}})
    }
    if(path==='/api/masterclass/questionnaires/onboarding/submit'){
      standaloneSubmissions++
      return standaloneSubmissions===1?route.fulfill({status:500,json:{detail:'Save failed'}}):route.fulfill({json:{messenger_link_status:'queued'}})
    }
    return route.fulfill({contentType:'text/css',body:''})
  })
  await standalone.goto(origin,{waitUntil:'domcontentloaded'})
  await standalone.locator('#mc-submit').waitFor()
  assert.equal(await standalone.locator('h1').textContent(),mdCopy.title)
  assert.equal(await standalone.locator('#mc-submit').textContent(),mdCopy.button)
  assert.equal(await standalone.locator('.mc-question strong').textContent(),'Подсказка из MD')
  assert.equal(await standalone.locator('textarea').inputValue(),'Прежний ответ')
  for(const width of [360,430,720,721,768,999,1000,1440,1920]){await standalone.setViewportSize({width,height:900});await capture(standalone,'questionnaire-person-standalone-'+width,true)}
  standaloneCopy={...mdCopy,leadHtml:''}
  await standalone.reload({waitUntil:'domcontentloaded'})
  await standalone.locator('#mc-submit').waitFor()
  assert.equal(await standalone.locator('.lead').isVisible(),false)
  await standalone.locator('textarea').fill('Новый ответ')
  await standalone.locator('#mc-status').getByRole('button',{name:'Повторить'}).waitFor()
  assert.match(await standalone.locator('#mc-status').innerText(),/VPN/)
  await standalone.locator('#mc-status').getByRole('button',{name:'Повторить'}).click()
  await standalone.waitForFunction(()=>document.querySelector('#mc-status').textContent==='Ответы сохранены')
  assert.deepEqual(standaloneAnswers.map(item=>item.answer_text),['Новый ответ','Новый ответ'])
  assert.equal(standaloneSubmissions,0)
  await standalone.locator('#mc-submit').click()
  await standalone.waitForFunction(()=>document.querySelector('#mc-status').textContent==='Неизвестная ошибка. Напишите мне.')
  assert.equal(await standalone.locator('textarea').inputValue(),'Новый ответ')
  await standalone.locator('#mc-submit').click()
  await standalone.getByRole('heading',{name:'Анкета отправлена'}).waitFor()
  assert.equal(standaloneSubmissions,2)
  assert.deepEqual(await standalone.evaluate(()=>window.reportedBrowserErrorDetails),[
    {action:'app-save',context:{surface:'masterclass-course'},network:true,status:null},
    {action:'app-save',context:{surface:'masterclass-course'},network:false,status:500},
  ])
  await standalone.close()
  const questionnaire=barrier()
  const form=await nativePage('?course_day=1&course_material=day-01-questionnaire',{questionnaire})
  await form.native.waitForFunction(()=>document.querySelector('#q-fields')?.textContent.includes('Загружаю вопросы'))
  assert.equal(await form.native.locator('#masterclass-course-app').isVisible(),false)
  questionnaire.release()
  await waitForReveal(form.native)
  assert.equal(await form.native.locator('#questionnaire').isVisible(),true)
  assert.doesNotMatch(await form.native.locator('#q-fields').textContent(),/Загружаю вопросы/)
  assert.deepEqual(form.faults,[])
  await form.native.close()

  // The explicit continuation waits for the atomic questionnaire transaction; final answers win over old autosaves.
  const answerSave=barrier()
  const unanswered=structuredClone(progress)
  const questionnaireIndex=manifest.days[0].steps.findIndex(step=>step.kind==='questionnaire')
  unanswered.days[0].completed_steps=Array.from({length:questionnaireIndex},(_,index)=>index)
  const fastForm=await nativePage('?course_day=1&course_material=day-01-questionnaire',{
    answerSave,progress:unanswered,questions:[{code:'main_request',title:'Главный запрос',prompt:'',answer:''}],
    personFields:[{key:'weight',code:'person_weight',title:'Вес, кг',min:10,max:500,step:0.1}],personParameters:{weight:80},
  })
  await waitForReveal(fastForm.native)
  assert.equal(await fastForm.native.locator('#q-submit').evaluate(el=>getComputedStyle(el).cursor),'pointer')
  await fastForm.native.locator('#q-submit').hover()
  assert.notEqual(await fastForm.native.locator('#q-submit').evaluate(el=>getComputedStyle(el).filter),'none')
  await capture(fastForm.native,'questionnaire-submit-hover')
  await fastForm.native.locator('textarea').fill('Старый ответ')
  await waitUntil(()=>fastForm.requests.answers.length===1)
  await fastForm.native.locator('textarea').evaluate(el=>{window.firstAutosave=el.saveRequest})
  await fastForm.native.locator('textarea').fill('Промежуточный ответ')
  await fastForm.native.waitForFunction(()=>document.querySelector('textarea').saveRequest!==window.firstAutosave)
  await fastForm.native.locator('textarea').fill('Последний ответ')
  assert.equal(await fastForm.native.locator('[data-person-field=weight]').inputValue(),'80')
  await fastForm.native.locator('[data-person-field=weight]').fill('81.5')
  await fastForm.native.locator('#q-submit').click()
  assert.equal(await fastForm.native.locator('#questionnaire').isVisible(),true)
  assert.equal(await fastForm.native.locator('#questionnaire-continue').isDisabled(),true)
  assert.equal(fastForm.requests.submitted,0)
  assert.equal(fastForm.requests.completed,0)
  assert.equal(fastForm.requests.taskOpened||0,0,'Checklist opening must wait for the questionnaire transaction')
  assert.equal(fastForm.requests.answers.filter(item=>item.question_code==='main_request').length,1,'Final snapshot of each field waits until its own old autosave completes')
  answerSave.release()
  await waitUntil(()=>fastForm.requests.submitted===1)
  await fastForm.native.waitForFunction(()=>!document.querySelector('#questionnaire-continue').disabled)
  assert.match(await fastForm.native.locator('#q-status').textContent(),/Можно продолжить/)
  await fastForm.native.locator('#questionnaire-continue').click()
  await fastForm.native.waitForURL('**/*course_material=day-01-offer')
  assert.equal(await fastForm.native.locator('#questionnaire').isVisible(),false)
  assert.equal(await fastForm.native.locator('#inline-app-view').isVisible(),true)
  await fastForm.native.locator('#inline-app-next').click()
  await waitUntil(()=>(fastForm.requests.taskOpened||0)===1)
  await fastForm.native.waitForFunction(()=>!document.querySelector('[data-check]').disabled)
  assert.equal(await fastForm.native.locator('[data-check]').first().isEnabled(),true)
  assert.equal(fastForm.requests.completed,1,'Atomic questionnaire submit must not send a second step-completion request')
  assert.deepEqual(fastForm.requests.answers.filter(item=>item.question_code==='main_request').map(item=>item.answer_text),['Старый ответ','Промежуточный ответ','Последний ответ'])
  assert.equal(fastForm.requests.answers.filter(item=>item.question_code==='person_weight').at(-1).answer_text,'81.5','Submit flushes the latest structured field even with an old answer save in flight')
  assert.equal(fastForm.requests.submitted,1)
  assert.deepEqual(fastForm.faults,[])
  await fastForm.native.close()

  const conflictDialogs=[]
  const conflictForm=await nativePage('?course_day=1&course_material=day-01-questionnaire',{
    progress:unanswered,questionnaireCourseStepCompleted:false,
    questions:[{code:'main_request',title:'Главный запрос',prompt:'',answer:'Ответ'}],
  })
  conflictForm.native.on('dialog',async dialog=>{conflictDialogs.push(dialog.message());await dialog.dismiss()})
  await waitForReveal(conflictForm.native)
  await conflictForm.native.locator('#q-submit').click()
  await conflictForm.native.locator('#day').waitFor({state:'visible'})
  await conflictForm.native.waitForFunction(()=>!location.search.includes('course_material='))
  assert.equal(conflictForm.requests.submitted,1)
  assert.equal(conflictForm.requests.completed,0,'A rejected questionnaire step must cancel optimistic completion of following materials')
  assert.equal(conflictForm.requests.taskOpened||0,0)
  assert.deepEqual(conflictDialogs,[],'Progress conflicts must not expose internal reason codes')
  assert.deepEqual(conflictForm.faults,[])
  assert.deepEqual(await conflictForm.native.evaluate(()=>window.reportedBrowserErrorDetails),[])
  await conflictForm.native.close()

  const failedSave=barrier(),saveErrors=[]
  const failedForm=await nativePage('?course_day=1&course_material=day-01-questionnaire',{
    answerSave:failedSave,failAnswer:true,progress:unanswered,questions:[{code:'main_request',title:'Главный запрос',prompt:'',answer:'Ответ'}],
  })
  failedForm.native.on('dialog',async dialog=>{saveErrors.push(dialog.message());await dialog.dismiss()})
  await waitForReveal(failedForm.native)
  await failedForm.native.locator('#q-submit').click()
  assert.equal(await failedForm.native.locator('#questionnaire').isVisible(),true)
  assert.equal(await failedForm.native.locator('#questionnaire-continue').isDisabled(),true)
  failedSave.release()
  await waitUntil(()=>saveErrors.length===1)
  assert.equal(saveErrors[0],'Неизвестная ошибка. Напишите мне.')
  assert.equal(await failedForm.native.locator('textarea').inputValue(),'Ответ')
  assert.equal(await failedForm.native.locator('#q-submit').isEnabled(),true)
  assert.equal(failedForm.requests.submitted,0)
  assert.equal(failedForm.requests.completed,0)
  assert.deepEqual(await failedForm.native.evaluate(()=>window.reportedBrowserErrorDetails),[
    {action:'course-save',context:{surface:'masterclass-course',day:1},network:false,status:500},
  ])
  await failedForm.native.close()

  const retryForm=await nativePage('?course_day=1&course_material=day-01-questionnaire',{
    abortFirstAnswer:true,progress:unanswered,questions:[{code:'main_request',title:'Главный запрос',prompt:'',answer:''}],
  })
  await retryForm.native.locator('textarea').fill('Черновик ответа')
  const answerRetry=retryForm.native.locator('#q-status').getByRole('button',{name:'Повторить'})
  await answerRetry.waitFor()
  assert.match(await retryForm.native.locator('#q-status').innerText(),/VPN/)
  assert.equal(await retryForm.native.locator('textarea').inputValue(),'Черновик ответа')
  await answerRetry.click()
  await retryForm.native.waitForFunction(()=>document.querySelector('#q-status').textContent==='Ответы сохранены')
  assert.deepEqual(retryForm.requests.answers.map(item=>item.answer_text),['Черновик ответа','Черновик ответа'])
  assert.equal(retryForm.requests.submitted,0,'Retry must only save the answer, not send the questionnaire')
  assert.deepEqual(await retryForm.native.evaluate(()=>window.reportedBrowserErrorDetails),[
    {action:'course-save',context:{surface:'masterclass-course',day:1},network:true,status:null},
  ])
  await retryForm.native.close()

  for(const failure of ['transport','malformed']){
    const bodyForm=await nativePage('?course_day=1&course_material=day-01-questionnaire',{bodyReadFailure:failure,progress:unanswered,questions:[{code:'main_request',title:'Главный запрос',prompt:'',answer:''}]})
    await bodyForm.native.locator('textarea').fill('Новый черновик')
    const retry=bodyForm.native.locator('#q-status').getByRole('button',{name:'Повторить'})
    await retry.waitFor()
    const message=await bodyForm.native.locator('#q-status').innerText()
    if(failure==='transport')assert.match(message,/VPN/)
    else{assert.match(message,/Неизвестная ошибка\. Напишите мне\./);assert.doesNotMatch(message,/VPN|Malformed JSON/)}
    await retry.click()
    await bodyForm.native.waitForFunction(()=>document.querySelector('#q-status').textContent==='Ответы сохранены')
    assert.equal(bodyForm.requests.submitted,0)
    await bodyForm.native.close()
  }

  for(const committed of [false,true]){
    const feedbackForm=await nativePage('?course_day=5',{
      feedbackCommitted:committed,feedbackRetryRejected:!committed,feedback:{day:5,title:'Опрос',intro:'Ответьте',comment:'Комментарий',questions:[{code:'answer',type:'choice',title:'Вопрос',options:['Да','Нет']}]},
    })
    await feedbackForm.native.locator('.mc-feedback').waitFor({state:'visible'})
    await feedbackForm.native.getByRole('radio',{name:'Да'}).click()
    await feedbackForm.native.locator('#mc-feedback-comment').fill('Черновик комментария')
    const feedbackSubmit=feedbackForm.native.getByRole('button',{name:'Отправить и продолжить'})
    await feedbackSubmit.click()
    await feedbackForm.native.locator('.mc-feedback-error').waitFor({state:'visible'})
    assert.match(await feedbackForm.native.locator('.mc-feedback-error').innerText(),/VPN/)
    const comment=feedbackForm.native.locator('#mc-feedback-comment')
    assert.equal(await comment.inputValue(),'Черновик комментария')
    assert.equal(await comment.isDisabled(),true,'An uncertain feedback result freezes the submitted draft')
    assert.equal(await feedbackForm.native.getByRole('radio',{name:'Нет'}).isDisabled(),true)
    await assert.rejects(comment.fill('Новая правка',{timeout:300}))
    assert.equal(await comment.inputValue(),'Черновик комментария','An attempted edit cannot silently be discarded after progress reconciliation')
    const readsBeforeRetry=feedbackForm.requests.progressReads
    await feedbackSubmit.click()
    if(!committed){
      await feedbackForm.native.waitForFunction(()=>!document.querySelector('#mc-feedback-comment').disabled)
      assert.equal(feedbackForm.requests.feedback,2)
      assert.equal(await comment.inputValue(),'Черновик комментария')
      await comment.fill('Исправленный комментарий')
      await feedbackSubmit.click()
    }
    await feedbackForm.native.locator('.mc-feedback').waitFor({state:'hidden'})
    assert.equal(feedbackForm.requests.progressReads,readsBeforeRetry+1,'Retry first verifies saved course progress')
    assert.equal(feedbackForm.requests.feedback,committed?1:3,'An already accepted feedback must never be resubmitted')
    assert.deepEqual(await feedbackForm.native.evaluate(()=>window.reportedBrowserErrorDetails),[
      {action:'course-save',context:{surface:'masterclass-course',day:5},network:true,status:null},
    ])
    await feedbackForm.native.close()
  }

  const articleFailure=barrier()
  const failedArticle=await nativePage('?course_day=1',{failArticle:true,article:articleFailure})
  await waitForReveal(failedArticle.native)
  await failedArticle.native.locator('#day [data-step="1"]').click()
  await waitUntil(()=>failedArticle.requests.step===1)
  // Reopening the article while its first fetch is pending shares the same request.
  await failedArticle.native.locator('#article-outline').click()
  await failedArticle.native.locator('#days .day-button[data-day="1"]').click()
  await failedArticle.native.locator('#day [data-step="1"]').click()
  assert.equal(failedArticle.requests.step,1)
  articleFailure.release()
  await failedArticle.native.locator('#retry-material').waitFor()
  assert.deepEqual(await failedArticle.native.evaluate(()=>window.reportedBrowserErrorDetails),[
    {action:'app-load',context:{surface:'masterclass-course',day:1},network:false,status:404},
  ])
  await failedArticle.native.locator('#retry-material').click()
  await failedArticle.native.locator('#article .article-inline-image').waitFor()
  assert.equal(await failedArticle.native.evaluate(()=>window.reportedBrowserErrorDetails.length),1)
  await failedArticle.native.close()

  const firstArticle=barrier()
  const tutorial=await nativePage('?course_day=1&course_material=day-01-article-tutorial',{article:firstArticle})
  await tutorial.native.waitForFunction(()=>document.querySelector('#article p')?.textContent.includes('Загрузка материала'))
  assert.equal(await tutorial.native.locator('#masterclass-course-app').isVisible(),false)
  firstArticle.release()
  await waitForReveal(tutorial.native)
  assert.match(await tutorial.native.locator('#article').textContent(),/Готовое содержимое/)
  assert.equal(tutorial.requests.step,1,'Published text without contentAsset must still load')
  assert.equal(tutorial.requests.corpus,0)
  assert.deepEqual(tutorial.faults,[])
  await tutorial.native.close()

  const asset=barrier()
  const dqs=await nativePage('?course_day=4&course_material=day-04-dqs',{asset})
  await dqs.native.waitForFunction(()=>document.querySelector('#masterclass-course-app'))
  assert.equal(await dqs.native.locator('#masterclass-course-app').isVisible(),false)
  asset.release()
  await waitForReveal(dqs.native)
  assert.match(await dqs.native.locator('#article').textContent(),/Готовое описание приложения/)
  assert.equal(await dqs.native.locator('#count .material-meta-time').count(),0,'A zero-minute application must not show time in the open material header')
  assert.deepEqual(dqs.faults,[])
  await dqs.native.close()

  const dqsRetryProgress=structuredClone(progress)
  const dqsIndex=manifest.days[3].steps.findIndex(step=>step.id==='day-04-dqs')
  dqsRetryProgress.days[3].completed_steps=Array.from({length:dqsIndex},(_,index)=>index)
  const dqsRetry=await nativePage('?course_day=4&course_material=day-04-dqs',{progress:dqsRetryProgress,failFirstCompletion:true})
  await dqsRetry.native.locator('#dqs-open-app').click()
  await dqsRetry.native.locator('#dqs-panel').waitFor({state:'visible'})
  await dqsRetry.native.evaluate(()=>window.dispatchEvent(new CustomEvent('edabalans:app-completed',{detail:{app:'dqs',completion:'tutorial'}})))
  const retryDqs=dqsRetry.native.locator('#dqs-completion-status').getByRole('button',{name:'Повторить'})
  await retryDqs.waitFor()
  assert.match(await dqsRetry.native.locator('#dqs-completion-status').innerText(),/VPN/)
  await retryDqs.click()
  await dqsRetry.native.locator('#dqs-completion-status').waitFor({state:'hidden'})
  assert.equal(dqsRetry.requests.completeAttempts,2,'Retry saves the one existing DQS tutorial event without requesting a second tutorial')
  assert.equal(dqsRetry.requests.completed,1)
  await dqsRetry.native.close()

  const special=barrier()
  const offer=await nativePage('?course_day=1&course_material=day-01-offer',{special})
  await offer.native.waitForFunction(()=>document.querySelector('#inline-app-frame'))
  assert.equal(await offer.native.locator('.ed-loading-screen').count(),1)
  assert.equal(await offer.native.locator('.ed-loading-inline').count(),0,'Nested inline app reuses the active fullscreen loader')
  assert.equal(await offer.native.locator('#masterclass-course-app').isVisible(),false)
  special.release()
  await waitForReveal(offer.native)
  // Route restoration resolves before the nested offer mount has painted on
  // some Chromium runs. Wait for the user-visible app, not only its parent
  // loader, before checking the final state.
  await offer.native.locator('#masterclass-offers-app').waitFor({state:'visible'})
  assert.equal(await offer.native.locator('#masterclass-offers-app').isVisible(),true)
  assert.deepEqual(offer.faults,[])
  await offer.native.close()

  // An inline loader stays inside its frame and restores positioning and visibility.
  const inline=await browser.newPage({reducedMotion:'reduce'})
  await inline.route(origin+'/**',async route=>{
    const path=new URL(route.request().url()).pathname
    return route.fulfill({contentType:path.endsWith('.js')?'application/javascript; charset=utf-8':'text/html; charset=utf-8',body:path==='/embed.js'?embed:'<meta charset="utf-8"><nav>Оглавление</nav><div id="inline-app-frame" style="height:400px"><div id="inline-root">Приложение</div></div><script src="/embed.js"></script>'})
  })
  await inline.goto(origin,{waitUntil:'domcontentloaded'})
  await inline.evaluate(()=>EdabalansEmbed.beginLoading(document.getElementById('inline-root'),'Загрузка материалов'))
  assert.equal(await inline.locator('.ed-loading-screen').count(),0)
  assert.equal(await inline.locator('.ed-loading-inline').count(),1)
  assert.equal(await inline.locator('nav').isVisible(),true)
  assert.equal(await inline.locator('.ed-loading-dots i').first().evaluate(e=>getComputedStyle(e).animationName),'none')
  await capture(inline,'loader-inline')
  await inline.evaluate(()=>EdabalansEmbed.finishLoading(document.getElementById('inline-root')))
  assert.equal(await inline.locator('#inline-root').isVisible(),true)
  assert.equal(await inline.locator('#inline-app-frame').evaluate(e=>e.style.position),'')
  await inline.close()

  // A transient session failure must remain a retryable error, not silently redirect to login.
  const sessionRetry=await browser.newPage()
  let attempts=0
  await sessionRetry.route(origin+'/**',async route=>{
    const path=new URL(route.request().url()).pathname
    if(path==='/')return route.fulfill({contentType:'text/html; charset=utf-8',body:'<meta charset="utf-8"><div data-edabalans-app="account"></div><script src="/embed.js"></script>'})
    if(path==='/embed.js')return route.fulfill({contentType:'application/javascript; charset=utf-8',body:embed})
    if(path==='/api/account-auth/session'){attempts++;return route.fulfill({status:attempts===1?503:200,json:{authenticated:true,email:account.email}})}
    if(path==='/apps/account.html')return route.fulfill({contentType:'text/html',body:'<div id="account-app">Готово</div>'})
    return route.fulfill({contentType:'application/javascript',body:''})
  })
  await sessionRetry.goto(origin,{waitUntil:'domcontentloaded'})
  await sessionRetry.locator('.ed-loading-retry').waitFor()
  assert.equal(sessionRetry.url(),origin+'/')
  assert.equal(await sessionRetry.locator('.ed-loading-dots').count(),0)
  await sessionRetry.locator('.ed-loading-retry').click()
  await waitForReveal(sessionRetry)
  assert.equal(attempts,2)
  assert.equal(await sessionRetry.locator('#account-app').isVisible(),true)
  await sessionRetry.close()

  // Every registered app uses the same loader, including direct standalone entry.
  const appRoots={account:'account-app','masterclass-course':'masterclass-course-app','calories-course':'calories-course-app','recipes-course':'recipes-course-app','masterclass-sales':'masterclass-sales-app',dqs:'dqs-app',strength:'strength-app',metabolism:'metabolism-app','onboarding-questionnaire':'onboarding-questionnaire-app','masterclass-offers':'masterclass-offers-app','recipes-part-1':'recipes-part-1-app','recipes-part-2':'recipes-part-2-app',recipes:'recipes-app','closing-review':'closing-review-app','personal-access':'personal-access-app'}
  for(const [code,id] of Object.entries(appRoots)) {
    console.log('Checking shared loader: '+code)
    const app=await browser.newPage()
    const pending=barrier()
    const activity=[]
    await app.route(origin+'/**',async route=>{
      const path=new URL(route.request().url()).pathname
      if(path==='/')return route.fulfill({contentType:'text/html; charset=utf-8',body:'<div data-edabalans-app="'+code+'"></div><script src="/embed.js"></script>'})
      if(path==='/embed.js')return route.fulfill({contentType:'application/javascript',body:embed})
      if(path==='/api/account-auth/session')return route.fulfill({json:{authenticated:true,email:account.email}})
      if(path==='/api/apps/dqs/access')return route.fulfill({json:{legal:{required:false}}})
      if(path==='/apps/'+code+'.html')return route.fulfill({contentType:'text/html',body:'<div id="'+id+'">Готово</div><script>EdabalansEmbed.waitUntilReady(document.getElementById("'+id+'"),fetch("/api/first-screen"))</script>'})
      if(path==='/api/first-screen'){await pending.promise;return route.fulfill({json:{ok:true}})}
      if(path==='/api/apps/activity'){activity.push(route.request().postDataJSON());return route.fulfill({json:{ok:true,recorded:true}})}
      return route.fulfill({contentType:'text/css',body:''})
    })
    await app.goto(origin,{waitUntil:'domcontentloaded'})
    await app.waitForFunction(()=>document.querySelector('.ed-loading-stage')?.textContent==='Загрузка страницы').catch(async error=>{
      console.error(code,await app.locator('body').innerHTML())
      throw error
    })
    assert.equal(await app.locator('.ed-loading-screen').count(),1,code)
    assert.equal(await app.locator('#'+id).isVisible(),false,code)
    assert.equal(activity.length,0,code+' must wait for first screen')
    const activityReady=['account','dqs','strength','metabolism','recipes'].includes(code)
      ? app.waitForResponse(response=>response.url().endsWith('/api/apps/activity')) : null
    pending.release()
    await waitForReveal(app)
    assert.equal(await app.locator('#'+id).isVisible(),true,code)
    if(['account','dqs','strength','metabolism','recipes'].includes(code)) {
      await activityReady
      assert.deepEqual(activity,[{app_code:code}],code+' records its own opening')
    } else assert.equal(activity.length,0,code)
    await app.close()
  }

  // A nested failure survives its parent finishing; retry reveals the child.
  const nested=await browser.newPage()
  let broken=true
  await nested.route(origin+'/**',async route=>{
    const path=new URL(route.request().url()).pathname
    if(path==='/')return route.fulfill({contentType:'text/html; charset=utf-8',body:'<div data-edabalans-app="account"></div><script src="/embed.js"></script>'})
    if(path==='/embed.js')return route.fulfill({contentType:'application/javascript',body:embed})
    if(path==='/api/account-auth/session')return route.fulfill({json:{authenticated:true,email:account.email}})
    if(path==='/apps/account.html')return route.fulfill({contentType:'text/html',body:'<div id="account-app"><div data-edabalans-app="masterclass-offers"></div></div><script>var parent=document.getElementById("account-app");EdabalansEmbed.waitUntilReady(parent,EdabalansEmbed.load(parent.firstElementChild))</script>'})
    if(path==='/apps/masterclass-offers.html')return route.fulfill({contentType:'text/html',body:'<div id="masterclass-offers-app">Предложения</div><link rel="stylesheet" href="/nested.css">'})
    if(path==='/nested.css')return route.fulfill({status:broken?500:200,contentType:'text/css',body:''})
    return route.fulfill({contentType:'text/css',body:''})
  })
  await nested.goto(origin,{waitUntil:'domcontentloaded'})
  await nested.locator('.ed-loading-retry').waitFor()
  assert.equal(await nested.locator('.ed-loading-screen').count(),1)
  assert.equal(await nested.locator('#masterclass-offers-app').isVisible(),false)
  await capture(nested,'nested-error')
  broken=false
  await nested.locator('.ed-loading-retry').click()
  await waitForReveal(nested)
  assert.equal(await nested.locator('#masterclass-offers-app').isVisible(),true)
  await nested.close()

  for(const kind of ['homepage','intensive']) {
    const publicPage=await browser.newPage()
    const documentReady=barrier(),analytics=barrier(),pricing=barrier(),pageRequested=barrier()
    const loaderPath=kind==='homepage'?'/homepage.js':'/intensive/tilda-loader.js'
    const sourcePath=kind==='homepage'?'/preview/homepage-release-candidate':'/intensive/archive'
    let authCalls=0
    await publicPage.route('**/*',async route=>{
      const url=new URL(route.request().url()),path=url.pathname
      if(url.origin!==origin)return route.abort()
      if(path==='/')return route.fulfill({contentType:'text/html; charset=utf-8',body:'<div data-edabalans-'+kind+'></div><script src="'+loaderPath+'"></script>'})
      if(path===loaderPath)return route.fulfill({contentType:'application/javascript',body:kind==='homepage'?homepageLoader:intensiveLoader})
      if(path==='/embed.js')return route.fulfill({contentType:'application/javascript',body:embed})
      if(path.startsWith('/api/account-auth/')){authCalls++;return route.fulfill({status:401,json:{}})}
      if(path===sourcePath){pageRequested.release();await documentReady.promise;return route.fulfill({contentType:'text/html',body:kind==='homepage'?'<html><body><h1>Готовая главная</h1><script src="/slow-analytics.js"></script></body></html>':'<html><body><main class="intensive-page"><section data-view="menu"><h1>Готовый интенсив</h1></section></main></body></html>'})}
      if(path==='/api/pricing/site'){await pricing.promise;return route.fulfill({json:{intensive_offer:{expires_at:'2099-01-01T00:00:00Z'}}})}
      if(path==='/slow-analytics.js'||path==='/site-header.js'){await analytics.promise;return route.fulfill({contentType:'application/javascript',body:''})}
      return route.fulfill({contentType:'application/javascript',body:''})
    })
    await publicPage.goto(origin+(kind==='homepage'?'/?source_context=test-source&intensive_offer=test-offer':''),{waitUntil:'domcontentloaded'})
    await publicPage.locator('.ed-loading-screen').waitFor()
    assert.equal(await publicPage.locator('.ed-loading-screen').count(),1)
    assert.equal(await publicPage.locator('.ed-loading-stage').textContent(),'Загрузка страницы')
    await capture(publicPage,'public-'+kind)
    await pageRequested.promise
    if(kind==='homepage') {
      assert.equal(await publicPage.evaluate(()=>window.EdabalansCheckoutSourceContext),'test-source','Shared loading must preserve the accepted commerce source context')
      assert.equal(await publicPage.evaluate(()=>sessionStorage.getItem('edabalans_checkout_source_v1')),'test-source')
    }
    pricing.release()
    documentReady.release()
    await publicPage.waitForFunction(()=>!document.querySelector('.ed-loading-screen')&&document.querySelector('h1'))
    await waitForReveal(publicPage)
    assert.equal(await publicPage.locator('h1').isVisible(),true,'Public content must not wait for analytics/header/footer')
    assert.equal(authCalls,0,'Public loaders must not start authorization')
    analytics.release()
    await publicPage.close()

    // A failed document may arrive before the shared component; no late overlay.
    const late=await browser.newPage(),library=barrier()
    await late.route(origin+'/**',async route=>{
      const path=new URL(route.request().url()).pathname
      if(path==='/')return route.fulfill({contentType:'text/html; charset=utf-8',body:'<div data-edabalans-'+kind+'></div><script src="'+loaderPath+'"></script>'})
      if(path===loaderPath)return route.fulfill({contentType:'application/javascript',body:kind==='homepage'?homepageLoader:intensiveLoader})
      if(path==='/embed.js'){await library.promise;return route.fulfill({contentType:'application/javascript',body:embed})}
      if(path===sourcePath)return route.fulfill({status:503,body:''})
      return route.fulfill({contentType:'application/javascript',body:''})
    })
    await late.goto(origin,{waitUntil:'domcontentloaded'})
    await late.waitForFunction(()=>document.querySelector('[data-edabalans-homepage],[data-edabalans-intensive]')?.textContent.includes('Не удалось'))
    library.release()
    await late.waitForFunction(()=>window.EdabalansEmbed)
    assert.equal(await late.locator('.ed-loading-screen').count(),0,'A late shared script must not cover an already displayed error')
    await late.close()
  }
  // Direct browser entry must not wait for messenger hosts. Mini apps wait only for their own SDK.
  const standaloneTemplate=await readFile(new URL('../../app/static/standalone-app.html',import.meta.url),'utf8')
  for(const platform of ['native','telegram','max']){
    const direct=await browser.newPage({viewport:{width:390,height:844}}),bridge=barrier()
    let external=0,sessionCalls=0,miniCalls=0
    await direct.route('**/*',async route=>{
      const url=new URL(route.request().url())
      if(url.origin!==origin){
        external++;await bridge.promise
        return route.fulfill({contentType:'application/javascript',body:platform==='telegram'?'window.Telegram={WebApp:{initData:"signed-fixture",ready(){},expand(){}}};':'window.WebApp={initData:"signed-fixture",ready(){},expand(){}};'})
      }
      if(url.pathname==='/training')return route.fulfill({contentType:'text/html',body:standaloneTemplate.replaceAll('{{APP_CODE}}','strength').replaceAll('{{APP_TITLE}}','Силовые').replaceAll('{{APP_FAVICON}}','/favicon.ico')})
      if(url.pathname==='/embed.js')return route.fulfill({contentType:'application/javascript',body:embed})
      if(url.pathname==='/api/account-auth/session'){sessionCalls++;return route.fulfill({json:{authenticated:true,email:'fixture@example.test'}})}
      if(url.pathname.includes('-miniapp')){miniCalls++;assert.equal(JSON.parse(route.request().postData()).init_data,'signed-fixture');return route.fulfill({json:{email:'fixture@example.test'}})}
      if(url.pathname==='/apps/strength.html')return route.fulfill({contentType:'text/html',body:'<div id="strength-app">Рабочий журнал</div>'})
      return route.fulfill({contentType:url.pathname.endsWith('.css')?'text/css':'application/javascript',body:''})
    })
    await direct.goto(origin+'/training'+(platform==='telegram'?'#tgWebAppData=fixture':platform==='max'?'#WebAppData=fixture':''),{waitUntil:'domcontentloaded'})
    if(platform==='native'){
      await direct.locator('#strength-app').waitFor();assert.equal(external,0);assert.equal(sessionCalls,1)
    }else{
      assert.equal(await direct.locator('#strength-app').count(),0,'no premature native fallback while miniapp SDK loads')
      bridge.release();await direct.locator('#strength-app').waitFor();assert.equal(external,1);assert.equal(miniCalls,1);assert.equal(sessionCalls,0)
    }
    assert.equal(await direct.locator('[data-edabalans-footer]').count(),platform==='native'?1:0,platform)
    await direct.close()
  }
  for(const failure of ['network','timeout']){
    const broken=await browser.newPage();let loads=0,sessionCalls=0
    await broken.clock.install()
    await broken.route('**/*',async route=>{
      const url=new URL(route.request().url())
      if(url.origin!==origin){loads++;if(loads===1){if(failure==='network')return route.abort('failed');return;}return route.fulfill({contentType:'application/javascript',body:'window.Telegram={WebApp:{initData:"signed-fixture",ready(){},expand(){}}};'})}
      if(url.pathname==='/training')return route.fulfill({contentType:'text/html',body:standaloneTemplate.replaceAll('{{APP_CODE}}','strength').replaceAll('{{APP_TITLE}}','Силовые').replaceAll('{{APP_FAVICON}}','/favicon.ico')})
      if(url.pathname==='/embed.js')return route.fulfill({contentType:'application/javascript',body:embed})
      if(url.pathname==='/api/account-auth/telegram-miniapp'){sessionCalls++;return route.fulfill({json:{email:'fixture@example.test'}})}
      if(url.pathname==='/apps/strength.html')return route.fulfill({contentType:'text/html',body:'<div id="strength-app">Рабочий журнал</div>'})
      return route.fulfill({contentType:url.pathname.endsWith('.css')?'text/css':'application/javascript',body:''})
    })
    await broken.goto(origin+'/training#tgWebAppData=fixture',{waitUntil:'domcontentloaded'})
    if(failure==='timeout')await broken.clock.fastForward(8001)
    await broken.locator('.ed-loading-error').waitFor();assert.equal(sessionCalls,0)
    await broken.getByRole('button',{name:'Повторить',exact:true}).click()
    await broken.locator('#strength-app').waitFor();assert.equal(loads,2);assert.equal(sessionCalls,1)
    await broken.close()
  }
  console.log('PASS: real portal/course readiness, per-article firstscreen, inline/reduced motion, auth retry, resources and legal gate')
} finally {
  await browser.close()
}

await import('./footer-layout.e2e.mjs')
