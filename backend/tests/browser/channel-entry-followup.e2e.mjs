import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE_URL || 'playwright');
const asset = path => readFileSync(new URL('../../app/static/'+path, import.meta.url),'utf8');
const browser = await chromium.launch({headless:true});
try {
  let destination = 'https://max.ru/id230409966750_biz';
  const page = await browser.newPage();
  const maxEvents=[];
  const assertNoSiteFooter = async () => {
    assert.equal(await page.locator('[data-edabalans-site-footer], [data-edabalans-footer], script[src="/site-footer.js"]').count(), 0);
  };
  await page.addInitScript(() => {
    const code = new URLSearchParams(location.search).get('testCode') ?? 'U-AbCd';
    window.WebApp = {initData:'signed-MAX-' + code, initDataUnsafe:{start_param:code},
      ready(){}, openMaxLink(url){
        if (new URLSearchParams(location.search).has('sdkFails')) throw new Error('SDK unavailable');
        window.openedMax=url;
      }};
  });
  await page.route('**/*', async route => {
    const path=new URL(route.request().url()).pathname;
    if(path==='/max-app') return route.fulfill({contentType:'text/html',body:asset('max-app.html')});
    if(path==='/apps/channel-bridge/max.js') return route.fulfill({contentType:'text/javascript',body:asset('channel-bridge/max.js')});
    if(path==='/apps/channel-bridge/card') return route.fulfill({contentType:'text/html',body:asset('channel-bridge/index.html')});
    if(path.endsWith('/max/verify')) {maxEvents.push(route.request().postDataJSON()); return route.fulfill({json:{destination,request_write_access:false}});}
    if(path.endsWith('/max/event')) {maxEvents.push(route.request().postDataJSON());return route.fulfill({status:204});}
    if(path==='/intensive') return route.fulfill({contentType:'text/html; charset=utf-8',body:'<h1>Статья</h1>'});
    return route.fulfill({body:''});
  });
  await page.goto('https://example.test/max-app');
  await page.waitForFunction(()=>window.openedMax);
  assert.equal(await page.evaluate(()=>window.openedMax),'https://max.ru/id230409966750_biz');
  assert.equal(await page.locator('h1').textContent(),'Сергей Воронцов');
  assert.equal(await page.locator('#open-post').getAttribute('href'),'https://max.ru/id230409966750_biz');
  await assertNoSiteFooter();
  assert(maxEvents.every(e=>e.init_data==='signed-MAX-U-AbCd'));
  for (const post of ['https://max.ru/c/-123456/AZpost_42', 'https://max.ru/id230409966750_biz/AZ-eRWTkUTs']) {
    destination = post;
    await page.reload();
    await page.waitForFunction(target=>window.openedMax===target,post);
    assert.equal(await page.locator('#open-post').getAttribute('href'),post);
  }
  for (const code of ['7k6m', '0001', 'egq2dp', 'pk']) {
    await page.goto('https://example.test/max-app?testCode=' + code);
    await page.waitForFunction(target => window.openedMax === target, destination, {timeout:3000});
    assert.equal(await page.locator('#open-post').getAttribute('href'), destination);
    assert(maxEvents.some(e => e.init_data === 'signed-MAX-' + code && !e.event));
  }
  destination = 'https://max.ru/id230409966750_bot?start=BEF88';
  const transition = () => page.waitForRequest(r => r.url().endsWith('/max/event') &&
    r.postDataJSON().event === 'channel_open_requested' && r.postDataJSON().init_data === 'signed-MAX-7k6m',
    {timeout:3000});
  const botEvent = transition();
  await page.goto('https://example.test/max-app?testCode=7k6m');
  await botEvent;
  await page.waitForFunction(url => window.openedMax === url, destination, {timeout:3000});
  assert.equal(await page.getByRole('link',{name:'Открыть бота'}).getAttribute('href'),destination);
  await page.goto('https://example.test/max-app?testCode=7k6m&sdkFails=1');
  await page.getByRole('status').filter({hasText:'Если переход'}).waitFor({timeout:3000});
  await assertNoSiteFooter();
  await page.getByRole('link',{name:'Открыть бота'}).click();
  await page.waitForURL(destination, {timeout:3000});
  destination = 'https://max.ru/other_bot?start=BEF88';
  await page.goto('https://example.test/max-app?testCode=7k6m');
  await page.getByRole('status').filter({hasText:'Если переход'}).waitFor({timeout:3000});
  assert.equal(await page.evaluate(() => window.openedMax),undefined);
  assert.equal(await page.locator('#open-post').getAttribute('href'),'https://max.ru/id230409966750_biz');
  destination = '/intensive?from=max&utm_source=pikabu&utm_medium=miniapp&utm_content=7k6m';
  const articleEvent = transition();
  await page.reload();
  await articleEvent;
  await page.waitForURL('https://example.test' + destination, {timeout:3000});
  assert.equal(await page.locator('h1').textContent(),'Статья');
  for (const code of ['', 'abcde', 'dqs']) {
    await page.goto('https://example.test/max-app?testCode=' + code);
    const selector = code === 'dqs' ? '[data-edabalans-app="dqs"]' : '.max-app-home';
    assert.equal(await page.locator(selector).count(), 1);
    await assertNoSiteFooter();
    assert.equal(await page.evaluate(() => window.openedMax), undefined);
    if (!code) {
      await page.locator('[data-max-app="account"]').click();
      await page.waitForSelector('[data-edabalans-app="account"]', {timeout:3000});
      assert.equal(await page.evaluate(() => window.openedMax), undefined);
    }
  }
  await page.close();

  const homepage=asset('homepage-preview/release-candidate.html');
  const start=homepage.indexOf("      const endpoint = '/api/public/homepage-analytics';");
  const end=homepage.indexOf('</script>',start);
  const tracker='(() => {\n'+homepage.slice(start,end);
  const observed=[];
  const home=await browser.newPage({viewport:{width:390,height:700}});
  await home.route('**/*', async route => {
    const path=new URL(route.request().url()).pathname;
    if(path==='/browser-journey.js') {await new Promise(r=>setTimeout(r,120));return route.fulfill({contentType:'text/javascript',body:asset('browser-journey.js')});}
    if(path==='/cookie-notice.js')return route.fulfill({contentType:'text/javascript',body:asset('site-cookie-notice.js')});
    if(path==='/api/public/browser-journey') return route.fulfill({json:{context:'verified-visitor',transfer:'signed-transfer',accepted:false}});
    if(path==='/api/public/homepage-analytics') {observed.push(route.request().postDataJSON());return route.fulfill({json:{ok:true}});}
    return route.fulfill({contentType:'text/html',body:'<!doctype html><script src="/cookie-notice.js" defer></script><section data-analytics-section="hero_intro" style="height:400px">Hero</section><section style="height:3500px">Middle</section><section data-analytics-section="pricing" style="height:2000px">Pricing</section><script>'+tracker+'</script>'});
  });
  await home.goto('https://похудение-это-есть.рф/');
  await home.waitForFunction(()=>window.EdabalansBrowserJourney?.context());
  await home.waitForTimeout(250);
  assert(observed.some(e=>e.event==='page_open'&&e.context==='verified-visitor'));
  assert(observed.some(e=>e.section_id==='hero_intro'&&e.context==='verified-visitor'));
  await home.evaluate(()=>window.scrollTo(0,document.documentElement.scrollHeight));
  await home.waitForTimeout(400);
  assert(observed.some(e=>e.event==='scroll_depth'&&e.scroll_percent===100));
  assert(observed.filter(e=>e.event==='section_seen').every(e=>['hero_intro','pricing'].includes(e.section_id)));
  console.log('MAX shared card/native SDK dispatch; fresh homepage observer context and bottom depth PASS');
} finally {await browser.close();}
