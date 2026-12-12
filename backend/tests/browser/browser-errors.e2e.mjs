import assert from 'node:assert/strict';
import {randomUUID} from 'node:crypto';
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE_URL || 'playwright');
const origin = process.env.BROWSER_ERRORS_BASE_URL || 'http://127.0.0.1:8790';
const endpoint = origin + '/api/public/browser-errors';
const board = origin + '/admin/client-board';
const auth = 'Basic ' + Buffer.from('qa-owner:qa-password').toString('base64');
const fixtureScript = 'browser-error-fixture-' + randomUUID().replaceAll('-','') + '.js';
const browser = await chromium.launch({executablePath:process.env.CHROME_EXECUTABLE_PATH || undefined});

try {
  const context = await browser.newContext();
  await context.route('**/*', route =>
    new URL(route.request().url()).origin === origin ? route.continue() : route.abort(),
  );
  const page = await context.newPage();
  await page.route(origin+'/'+fixtureScript, route => route.fulfill({
    contentType:'text/javascript',
    body:`
      document.querySelector('#connect').onclick = () => {
        try { document.querySelector('#removed').after('private value'); }
        catch (error) {
          window.EdabalansBrowserErrors.report('messenger-open',error,{surface:'masterclass-course',day:1});
          alert('Не удалось сохранить действие');
        }
      };
      window.failAsync = () => setTimeout(() => { Promise.reject(new TypeError('private value')); },0);
      window.failScript = () => setTimeout(() => { throw new RangeError('private value'); },0);
      window.failOffline = () => window.EdabalansBrowserErrors.report('discussion-save',new TypeError('Failed to fetch'),{surface:'discussion'});
    `,
  }));
  await page.route(origin+'/browser-diagnostics-fixture?*', route => route.fulfill({
    contentType:'text/html; charset=utf-8',
    body:`<!doctype html><html><head><script src="/assets/browser-errors.js"></script></head><body>
      <button id="connect">Подключить мессенджер</button>
      <script src="/${fixtureScript}"></script>
    </body></html>`,
  }));

  const adminContext=await browser.newContext();
  await adminContext.route('**/*', route =>
    new URL(route.request().url()).origin === origin ? route.continue() : route.abort(),
  );
  const adminPage=await adminContext.newPage();
  await adminPage.route(origin+'/admin/**',async route=>{
    await route.continue({headers:{...route.request().headers(),Authorization:auth}});
  });
  const initialRead=adminPage.waitForResponse(response=>response.url()===board+'/api/browser-errors');
  await adminPage.goto(board+'/');
  const initialCount=(await (await initialRead).json()).count;

  const popups=[];
  page.on('dialog', async dialog=>{popups.push(dialog.message());await dialog.dismiss();});
  await page.goto(origin+'/browser-diagnostics-fixture?token=private-value');
  for(let attempt=0;attempt<2;attempt++){
    const sent=page.waitForResponse(response=>response.url()===endpoint);
    await page.getByRole('button',{name:'Подключить мессенджер'}).click();
    const response=await sent;
    assert.equal(response.status(),204);
    assert.equal(response.request().postDataJSON().code,'null-after');
    assert.doesNotMatch(response.request().postData(),/private/);
    assert.equal((await response.request().allHeaders()).referer,undefined);
  }
  assert.deepEqual(popups,Array(2).fill('Не удалось сохранить действие'));
  for (const [trigger, kind] of [['failAsync','async'],['failScript','script']]) {
    const sent=page.waitForResponse(response=>response.url()===endpoint);
    await page.evaluate(trigger=>{window[trigger]();},trigger);
    const response=await sent;
    assert.equal(response.status(),204);
    assert.equal(response.request().postDataJSON().action,kind);
    assert.doesNotMatch(response.request().postData(),/private/);
  }

  await context.setOffline(true);
  await page.waitForFunction(()=>!navigator.onLine);
  await page.evaluate(()=>window.failOffline());
  await context.addCookies([{name:'offline-test-session',value:'new-session',url:origin}]);
  const reconnected=page.waitForResponse(response=>response.url()===endpoint);
  await context.setOffline(false);
  const replay=await reconnected;
  assert.equal(replay.status(),204);
  assert.equal(replay.request().postDataJSON().code,'network');
  assert.doesNotMatch((await replay.request().allHeaders()).cookie||'',/offline-test-session/);

  const result=await page.request.get(board+'/api/browser-errors',{headers:{Authorization:auth}});
  assert.equal(result.status(),200);
  const reports=(await result.json()).reports.filter(report=>report.source===fixtureScript);
  const messenger=reports.find(report=>report.action==='Подключить мессенджер');
  assert.equal(messenger.occurrences,2);
  assert.equal(messenger.userId,null);
  assert(reports.some(report=>report.action==='Ошибка фонового действия'));
  assert(reports.some(report=>report.action==='Ошибка в браузере'));

  await adminPage.bringToFront();
  await adminPage.waitForFunction(initial=>Number(document.getElementById('notification-count')?.textContent)>initial,initialCount);
  const bell=adminPage.getByRole('button',{name:/Уведомления: [1-9]/});
  await bell.click();
  const area=adminPage.locator('#dialog-body [data-browser-errors]');
  const row=area.locator('.item').filter({hasText:fixtureScript}).filter({hasText:'Подключить мессенджер'});
  await row.getByText('Мастер-класс · День 1 · Подключить мессенджер',{exact:true}).waitFor();
  assert.match(await row.innerText(),/Срабатываний: 2/);
  await row.getByRole('button',{name:'Отметить просмотренным'}).click();
  await row.waitFor({state:'detached'});
  console.log('Browser incidents delivered, grouped in the CRM and marked as read');
} finally {
  await browser.close();
}
