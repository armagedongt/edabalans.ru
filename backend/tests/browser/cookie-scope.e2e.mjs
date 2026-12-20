import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE_URL || 'playwright');
const notice = readFileSync(new URL('../../app/static/site-cookie-notice.js', import.meta.url), 'utf8');
const journey = readFileSync(new URL('../../app/static/browser-journey.js', import.meta.url), 'utf8');
const primary = new URL('https://похудение-это-есть.рф').origin;
const browser = await chromium.launch({headless: true});
try {
  for (const origin of [primary, 'https://edabalans.ru']) {
    const context = await browser.newContext();
    const calls = [];
    const navigations = [];
    await context.route('**/*', async route => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.hostname === 'mc.yandex.ru') return route.fulfill({contentType:'application/javascript', body:''});
      if (url.pathname === '/fixture-session') return route.fulfill({contentType:'text/html', body:'Session fixture', headers:{'Set-Cookie':'edabalans_account_session=test-session; Path=/; Secure; HttpOnly; SameSite=Lax'}});
      if (url.pathname === '/cookie-notice.js') return route.fulfill({contentType:'application/javascript', body:notice});
      if (url.pathname === '/browser-journey.js') return route.fulfill({contentType:'application/javascript', body:journey});
      if (url.pathname === '/api/public/browser-journey') {
        const body = request.postDataJSON();
        calls.push(body);
        return route.fulfill({json:{context:'stable-browser', transfer:'signed-transfer'}});
      }
      navigations.push({path:url.pathname, cookies:await request.headerValue('cookie') || ''});
      const publicPage = !url.pathname.startsWith('/lk') && !url.pathname.startsWith('/apps/');
      return route.fulfill({contentType:'text/html', body:'<!doctype html><html><head><meta charset="utf-8">'+
        (publicPage ? '<script src="/cookie-notice.js" defer></script>' : '')+'</head><body>Fixture</body></html>'});
    });
    const page = await context.newPage();
    await page.goto(origin+'/fixture-session');
    await page.goto(origin+'/');
    await page.locator('[data-cookie-notice]:visible').waitFor();
    await page.waitForFunction(() => window.EdabalansBrowserJourney?.context());
    assert(calls.every(call => call.event === 'init' && !call.accepted));
    const acceptedPage = page.waitForResponse(response => response.url().endsWith('/api/public/browser-journey') && response.request().postDataJSON().event === 'page');
    await page.locator('[data-cookie-dismiss]').click();
    await page.waitForFunction(() => window.EdabalansCookieNotice.accepted());
    await acceptedPage;
    if (origin !== primary) assert.equal(await page.locator('script[src*="mc.yandex.ru"]').count(), 0);
    for (const path of ['/blog','/blog/example','/intensive','/lk','/apps/masterclass-course.html']) {
      await page.goto(origin+path);
      if (path.startsWith('/blog') || path === '/intensive') {
        await page.waitForFunction(() => window.EdabalansCookieNotice?.accepted() && window.EdabalansBrowserJourney?.context());
      }
      assert.equal(await page.locator('[data-cookie-notice]:visible').count(), 0, origin+path);
      assert((await context.cookies()).some(cookie => cookie.name === 'edabalans_cookie_notice'));
    }
    const cookies = await context.cookies(origin);
    const consent = cookies.filter(cookie => cookie.name === 'edabalans_cookie_notice');
    assert.equal(consent.length, 1);
    assert.equal(consent[0].path, '/');
    assert.equal(consent[0].secure, true);
    assert.equal(consent[0].sameSite, 'Lax');
    assert(consent[0].expires > Date.now()/1000 + 364*86400);
    assert.equal(cookies.filter(cookie => cookie.name === 'edabalans_visitor').length, 1);
    assert(calls.filter(call => call.page_url !== origin+'/').every(call => call.context === 'stable-browser' && call.accepted));
    assert(navigations.every(item => item.cookies.includes('edabalans_account_session=test-session')));
    assert(!await page.evaluate(() => document.cookie.includes('edabalans_account_session')));
    const opposite = origin === primary ? 'https://edabalans.ru' : primary;
    assert.equal((await context.cookies(opposite)).length, 0);
    const admin = new URL(origin); admin.hostname = 'admin.'+admin.hostname;
    await page.goto(admin.origin+'/lk');
    assert(!navigations.at(-1).cookies.includes('edabalans_account_session'));
    await context.close();
  }
  const metrika = await browser.newContext();
  await metrika.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.hostname === 'mc.yandex.ru') return route.fulfill({contentType:'application/javascript', body:''});
    if (url.pathname === '/cookie-notice.js') return route.fulfill({contentType:'application/javascript', body:notice});
    if (url.pathname === '/browser-journey.js') return route.fulfill({contentType:'application/javascript', body:journey});
    if (url.pathname === '/api/public/browser-journey') return route.fulfill({json:{context:'stable-browser', transfer:'signed-transfer'}});
    const ownerPanel = url.pathname === '/blog' && url.searchParams.get('page') === '2' ? '<section class="owner-panel">Drafts</section>' : '';
    return route.fulfill({contentType:'text/html', body:'<!doctype html><script src="/cookie-notice.js" defer></script><body>Fixture'+ownerPanel+'</body>'});
  });
  const landing = await metrika.newPage();
  await landing.goto(primary+'/?utm_source=max&utm_medium=messenger');
  await landing.locator('[data-cookie-notice]:visible').waitFor();
  assert.equal(await landing.locator('script[src*="mc.yandex.ru"]').count(), 0);
  await landing.locator('[data-cookie-dismiss]').click();
  await landing.waitForFunction(() => window.ym?.a?.length === 2);
  const events = await landing.evaluate(() => Array.from(window.ym.a, call => Array.from(call)));
  assert.equal(events[0][0], 97331502);
  assert.equal(events[0][1], 'init');
  assert.deepEqual(events[0][2], {defer:true, clickmap:false, trackLinks:false, accurateTrackBounce:true, webvisor:false});
  assert.equal(events[1][1], 'hit');
  assert.equal(events[1][2], primary+'/?utm_source=max&utm_medium=messenger');
  await landing.evaluate(() => { window.EdabalansCookieNotice.boot(document); window.EdabalansCookieNotice.accept(); });
  assert.equal(await landing.evaluate(() => window.ym.a.length), 2);
  for (const [path, referer, expected] of [
    ['/blog', primary+'/', true], ['/blog/example', 'https://www.google.com/', true], ['/blog/author/sergey-vorontsov', '', true],
    ['/blog/example?token=private', '', false], ['/blog?q=private', '', false], ['/blog?page=2', '', false],
    ['/blog/example', primary+'/lk?token=private', false], ['/intensive', '', false],
    ['/preview/homepage-release-candidate', '', false], ['/lk', '', false],
  ]) {
    const page = await metrika.newPage();
    await page.goto(primary+path, referer ? {referer} : {});
    await page.waitForFunction(() => window.EdabalansCookieNotice?.accepted());
    assert.equal(await page.locator('script[src*="mc.yandex.ru"]').count(), Number(expected), path);
    if (expected) {
      const hit = await page.evaluate(() => Array.from(window.ym.a[1]));
      assert.equal(hit[2], primary+path);
      assert.equal(hit[3].referer, referer);
    }
    await page.close();
  }
  await metrika.close();
  console.log('cookie scope: shared public consent/context, root paths, host-only account session and two-root isolation PASS');
} finally { await browser.close(); }
