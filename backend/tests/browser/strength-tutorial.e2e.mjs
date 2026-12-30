import assert from 'node:assert/strict';
import {readFile, mkdir, writeFile} from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const {chromium} = await import(process.env.PLAYWRIGHT_MODULE_URL ||
  pathToFileURL(path.join(process.env.CODEX_NODE_MODULES, 'playwright/index.mjs')).href);
const staticRoot = new URL('../../app/static/', import.meta.url);
const appHtml = await readFile(new URL('apps/strength.html', staticRoot), 'utf8');
const guide = JSON.parse(await readFile(new URL('../../app/strength_exercise_guides.json', import.meta.url), 'utf8'))[0];
const content = JSON.parse(await readFile(new URL('strength-tutorial/content.json', staticRoot), 'utf8'));
const expectedImageCounts = [1,2,1,2,2,1];
const output = process.env.QA_OUT;
assert(output, 'Set QA_OUT for browser evidence');
await mkdir(output, {recursive:true});
const base = 'http://127.0.0.1:8838';
const workout = {
  version:1, selected_type:1,
  workout_types:[{workout_type:1, title:'Верх', active:true, sort_order:1}],
  exercise_catalog:[{exercise_id:guide.code, exercise_name:guide.name, short_name:guide.short_name,
    full_name:guide.full_name, source:'base', active:true, sort_order:1}],
  sessions:[{session_id:'tutorial-test', workout_type:1, session_number:1, date:'2026-10-22'}],
  session_exercises:[{session_id:'tutorial-test', exercise_id:guide.code, exercise_name:guide.name, sort_order:1}],
  sets:[{session_id:'tutorial-test', exercise_id:guide.code, set_number:1, role:'work',
    plan_weight:20, plan_reps:10, fact_weight:20, fact_reps:10, rpe:8}]
};
const types = {'.svg':'image/svg+xml','.html':'text/html; charset=utf-8', '.css':'text/css', '.js':'text/javascript',
  '.json':'application/json', '.png':'image/png', '.woff2':'font/woff2'};
const browser = await chromium.launch(), evidence = [];
try {
  for (const width of [360,380,381,430,768,1440]) {
    const height = width <= 381 ? 780 : 900;
    const page = await browser.newPage({viewport:{width,height}}), errors = [], writes = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route(base + '/**', async route => {
      const url = new URL(route.request().url());
      if (url.pathname === '/tutorial-app') return route.fulfill({contentType:'text/html; charset=utf-8',
        body:'<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><script>window.EdabalansIdentity={source:"native",email:"synthetic@example.test"};' +
          'window.EdabalansAppContext={app:"strength",accountUrl:"/lk"};</script>' + appHtml});
      if (url.pathname === '/api/apps/strength') {
        const request = route.request();
        const data = request.method() === 'POST' ? request.postDataJSON() : Object.fromEntries(url.searchParams);
        if (request.method() === 'POST') writes.push(data.action);
        return route.fulfill({json:{ok:true, version:1, user:{user_id:'synthetic', email:'synthetic@example.test'},
          ...(data.action === 'getWorkout' ? {workout} : {})}});
      }
      if (url.pathname.startsWith('/assets/')) {
        const relative = url.pathname.slice('/assets/'.length);
        if (relative.split('/').includes('..')) return route.fulfill({status:400});
        try { return route.fulfill({body:await readFile(new URL(relative, staticRoot)),
          contentType:types[path.extname(relative)] || 'application/octet-stream'}); }
        catch { return route.fulfill({status:404}); }
      }
      return route.fulfill({status:404});
    });
    await page.goto(base + '/tutorial-app');
    await page.locator('article').first().waitFor();
    const before = await page.locator('article [data-field="planWeight"]').first().inputValue();
    await page.getByRole('button',{name:'Как пользоваться',exact:true}).click();
    const tour=page.locator('#st-walk');
    const advance=tour.locator('.ed-primary-action');
    for(let i=1;i<=7;i++){
      await page.waitForTimeout(210);
      assert.equal(await tour.locator('output').innerText(),i+' из 7');
      const box=await advance.boundingBox();
      assert(box&&box.x>=0&&box.x+box.width<=width+1&&box.y+box.height<=page.viewportSize().height+1,'Next inside viewport at '+width+' step '+i);
      if(i===1){
        await page.mouse.click(4,4);
        assert(await page.locator('.st-template-select').evaluate(e=>e.open));
        assert(await page.locator('.st-template-options').isVisible());
        await page.evaluate(()=>{
          window.historyClicks=0;
          document.querySelectorAll('button[onclick="ST.undo()"],button[onclick="ST.redo()"]').forEach(button=>{
            button.addEventListener('click',()=>window.historyClicks++);
          });
        });
        await page.keyboard.press('Control+z');
        await page.keyboard.press('Control+y');
        assert.equal(await page.evaluate(()=>window.historyClicks),0);
      }
      if(i===4){
        assert((await tour.locator('p').textContent()).includes('Выбранная кнопка станет жёлтой'));
        assert((await tour.locator('p').textContent()).includes('«Вставить»'));
      }
      if(i===5)assert(!(await tour.locator('.view-sample').isVisible()));
      if(i===6){
        const preview=tour.locator('.view-sample');
        assert(await preview.isVisible());
        assert.deepEqual(await preview.locator('section>header>b').allTextContents(),['По шаблону','По тренировкам']);
        assert.deepEqual(await preview.locator('.visit>header').allTextContents(),[
          'Верх · 1 дек','Верх · 3 дек','Верх · 5 дек','Верх · 7 дек',
          'Верх · 5 дек','Низ · 6 дек','Верх · 7 дек','Низ · 8 дек'
        ]);
        const columns=await preview.locator('.visit').evaluateAll(nodes=>nodes.map(el=>
          [...el.querySelectorAll('.visit-row')].map(row=>({
            y:Math.round(row.offsetTop),name:row.firstElementChild.textContent,
            sets:row.querySelectorAll('.sets i').length,
            fits:parseFloat(getComputedStyle(row.firstElementChild).fontSize)<parseFloat(getComputedStyle(el.firstElementChild).fontSize)
              &&row.scrollHeight<=row.clientHeight+1&&row.scrollWidth<=row.clientWidth+1&&el.scrollWidth<=el.clientWidth+1
          }))));
        assert.equal(columns.length,8);
        for(const [index,rows] of columns.entries()){
          const counts=[[4,3,3],[3,4,3],[3,3,3],[4,3,3],[3,3,3],[4,4,3],[4,3,3],[4,4,3]];
          assert.deepEqual(rows.map(row=>row.sets),counts[index]);
          assert(rows.every(row=>row.fits));
        }
        assert.deepEqual(columns[0],columns[3]);
        for(const column of columns.slice(1,4)){
          assert.deepEqual(column.map(row=>row.y),columns[0].map(row=>row.y),'Template exercise rows stay aligned with different set counts');
        }
        for(const [a,b] of [[2,4],[3,6]]){
          assert.deepEqual(columns[a].map(({name,sets})=>[name,sets]),columns[b].map(({name,sets})=>[name,sets]));
        }
        assert(columns[6][1].y>columns[4][1].y,'Chronological columns have independent heights');
        assert.deepEqual(columns[5],columns[7]);
        assert(columns[5][2].y-columns[4][2].y>=13);
      }
      await page.screenshot({path:path.join(output,'tour-'+width+'-'+i+'.png')});
      if(i<7)await advance.click();
    }
    await tour.locator('.full-help').click();
    const iframe = page.frameLocator('.st-tutorial-frame iframe');
    await iframe.locator('#lesson-title').filter({hasText:content.screens[0].title}).waitFor();
    assert.equal(await iframe.locator('select').count(), 0);
    assert.equal(await iframe.locator('#next').evaluate(button=>getComputedStyle(button).backgroundColor),
      'rgb(38, 175, 255)', 'Tutorial uses the bright primary action after all styles load');
    assert(await iframe.locator('#close-tutorial').isVisible());
    assert.equal(await iframe.locator('#close-tutorial').evaluate(el => getComputedStyle(el).color),
      'rgb(172, 53, 73)', 'Tutorial close uses the standard dialog close color');
    for (let index = 0; index < content.screens.length; index++) {
      assert.equal(await iframe.locator('#counter').textContent(), `${index + 1} / ${content.screens.length}`);
      assert.equal(await iframe.locator('h1').textContent(), content.screens[index].title);
      assert.equal(await iframe.locator('#previous-top').isDisabled(), index === 0);
      assert.equal(await iframe.locator('#previous').isDisabled(), index === 0);
      assert.equal(await iframe.locator('#next-top').isDisabled(), index === content.screens.length - 1);
      assert.equal(await iframe.locator('#next').isDisabled(), index === content.screens.length - 1);
      assert.equal(await iframe.locator('#screenshots img').count(), expectedImageCounts[index]);
      await iframe.locator('#screenshots img').evaluateAll(images => Promise.all(images.map(image => image.decode())));
      if (index === 0 || index === 1) assert(await iframe.locator('#lesson-lead').isVisible());
      if (index === 1) assert.equal(await iframe.locator('[data-shot=editor-entry] svg ellipse.annotation-target').count(), 1);
      if (index === 1) assert.match(await iframe.locator('#lesson-text li').last().textContent(), /другой шаблон/);
      if (index === 5) assert.match(await iframe.locator('#lesson-after').textContent(), /Сохранено.*Повторить/);
      const metrics = await iframe.locator('html').evaluate(el => ({width:innerWidth, height:innerHeight,
        scrollWidth:el.scrollWidth, scrollHeight:el.scrollHeight,
        minDpr:Math.min(...[...document.querySelectorAll('#screenshots img')].map(img => img.naturalWidth / img.width))}));
      assert(metrics.scrollWidth <= metrics.width, 'No horizontal overflow');
      assert(metrics.minDpr >= 1);
      await page.screenshot({path:path.join(output, `${width}-${index + 1}.png`)});
      if (metrics.scrollHeight > metrics.height) {
        const header = iframe.locator('.tutorial-header');
        const before = await header.evaluate(el => el.getBoundingClientRect().top + scrollY);
        await iframe.locator('body').evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
        assert(await header.evaluate((el, offset) =>
          Math.abs(el.getBoundingClientRect().top - Math.max(0, offset - scrollY)) < 2, before),
        'Lesson navigation reaches the top when content can scroll that far');
        await page.screenshot({path:path.join(output, `${width}-${index + 1}-bottom.png`)});
      }
      evidence.push({width, index:index + 1, ...metrics});
      if (index < content.screens.length - 1) {
        await iframe.locator(index % 2 ? '#next' : '#next-top').click();
      }
    }
    for (let index = content.screens.length - 2; index >= 0; index--) {
      await iframe.locator(index % 2 ? '#previous-top' : '#previous').click();
      assert.equal(await iframe.locator('h1').textContent(), content.screens[index].title);
    }
    await iframe.locator('#close-tutorial').click();
    await page.locator('.st-tutorial-frame').waitFor({state:'detached'});
    assert.equal(await page.locator('article [data-field="planWeight"]').first().inputValue(), before);
    await page.waitForFunction(() => document.activeElement?.matches('.st-help'));
    assert(await page.getByRole('button', {name:'Как пользоваться', exact:true}).evaluate(el => el === document.activeElement));
    await page.evaluate(()=>ST.openTutorial());
    await page.locator('.st-tutorial-frame').waitFor();
    await page.keyboard.press('Escape');
    await page.locator('.st-tutorial-frame').waitFor({state:'detached'});
    await page.evaluate(()=>ST.openTutorial());
    await iframe.locator('#next-top').click();
    await page.keyboard.press('Escape');
    await page.locator('.st-tutorial-frame').waitFor({state:'detached'});
    await page.evaluate(()=>ST.openTutorial());
    await iframe.locator('#next-top').click();
    await page.goBack();
    await page.locator('.st-tutorial-frame').waitFor({state:'detached'});
    if (width === 430) {
      await page.route(base + '/assets/strength-tutorial/content.json*', route => route.fulfill({status:503}));
      await page.evaluate(()=>ST.openTutorial());
      await iframe.locator('#tutorial-error').filter({hasText:'Не удалось загрузить'}).waitFor();
      assert(await iframe.locator('#next-top').isDisabled());
      await iframe.locator('#close-tutorial').click();
      await page.locator('.st-tutorial-frame').waitFor({state:'detached'});
    }
    await page.locator('.st-session-number').last().click();
    await page.locator('.st-overview-header .learn').click();
    assert.equal(await tour.locator('strong').innerText(),'Дата и время');
    assert(!(await tour.locator('.arr').isVisible()));
    await advance.click();await advance.click();
    assert.match(await tour.locator('p').innerText(),/два — поставьте 8.*9.*10/);
    await page.waitForTimeout(250);
    await page.screenshot({path:path.join(output,'rpe-help-'+width+'.png')});
    await page.keyboard.press('Escape');
    await tour.waitFor({state:'detached'});
    assert(await page.locator('.st-overview-body').isVisible());
    await page.locator('.st-overview-header .st-modal-close').click();
    await page.locator('.st-overview-body').waitFor({state:'detached'});
    assert.equal(await page.evaluate(() => document.body.style.overflow), '');
    assert.deepEqual(writes, [], 'Reading help never writes workouts or sends messages');
    assert.deepEqual(errors, []);
    if(width===360){
      await page.route(base+'/api/apps/strength*',route=>{
        const url=new URL(route.request().url());
        if(route.request().method()==='POST')writes.push('unexpected');
        return route.fulfill({json:{ok:true,version:1,user:{user_id:'empty',email:'synthetic@example.test'},
          ...(url.searchParams.get('action')==='getWorkout'?{workout:{...workout,sessions:[],session_exercises:[],sets:[]}}:{})}});
      });
      await page.reload();await tour.waitFor();
      assert.equal(await tour.locator('output').innerText(),'1 из 6');
      // A late manager context must dismiss only the automatic introduction.
      await page.locator('#strength-app').dispatchEvent('edabalans:client-picker-mounted');
      await tour.waitFor({state:'detached'});
      assert.equal(await page.locator('#strength-app').evaluate(el=>el.inert),false);
      await page.reload();await tour.waitFor();
      assert.equal(await tour.locator('output').innerText(),'1 из 6');
      for(let index=0;index<5;index++){
        const title=await tour.locator('strong').innerText();
        assert(!['Что я делал в прошлый раз?','План и результат'].includes(title));
        await advance.click();
      }
      await tour.locator('.x').click();
      await page.reload();await page.locator('.st-session-toolbar').waitFor();
      await page.waitForTimeout(150);assert.equal(await tour.count(),0);
      assert.deepEqual(writes,[]);assert.deepEqual(errors,[]);
    }
    await page.close();
  }
  await writeFile(path.join(output, 'report.json'), JSON.stringify(evidence, null, 2));
  console.log(JSON.stringify({cases:evidence.length, widths:6, writes:0}));
} finally { await browser.close(); }
