import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE_URL || 'playwright');
const staticRoot = new URL('../../app/static/', import.meta.url);
const read = name => readFile(new URL(name, staticRoot), 'utf8');
const [collector, payment, manual, fixed, masterclass, personal] = await Promise.all([
  'browser-errors.js', 'payment-page.js', 'manual-payment.html', 'fixed-payment.html',
  'masterclass.js', 'apps/personal-access.html',
].map(read));

const browser = await chromium.launch({executablePath: process.env.CHROME_EXECUTABLE_PATH || undefined});
const origin = 'http://localhost:8765';
const privateMarker = 'synthetic-private-marker';
const reports = [];
let outcomes = [];
let requests = [];
let documentBody = '';
let tariffMarkupStatus = 200;
const page = await browser.newPage();
await page.route('**/*', async route => {
  const request = route.request();
  const url = new URL(request.url());
  assert.equal(url.origin, origin);
  const path = url.pathname;
  if (path === '/fixture') return route.fulfill({contentType:'text/html', body:documentBody});
  if (path === '/collector.js') return route.fulfill({contentType:'text/javascript', body:collector});
  if (path === '/assets/payment-page.js') return route.fulfill({contentType:'text/javascript', body:payment});
  if (path === '/assets/homepage-tariff-cards.html') return route.fulfill({status:tariffMarkupStatus,body:''});
  if (path === '/masterclass.js') return route.fulfill({contentType:'text/javascript', body:masterclass});
  if (path === '/api/public/browser-errors') {
    reports.push(request.postDataJSON());
    return route.fulfill({status:200,json:{ok:true}});
  }
  if (path === '/api/account-auth/session') return route.fulfill({json:{authenticated:false}});
  if (path.startsWith('/api/')) {
    requests.push({path,body:request.method()==='POST'?request.postDataJSON():null});
    const result = outcomes.shift();
    assert(result, 'Unplanned API request');
    if (result.abort) return route.abort('failed');
    return route.fulfill(result);
  }
  return route.fulfill({body:'',status:200});
});
const open = async body => {
  reports.length = 0;
  requests.length = 0;
  documentBody = '<!doctype html><meta charset="utf-8"><script src="/collector.js"></script>' + body;
  await page.goto(origin+'/fixture');
};
const result = (status, detail=privateMarker) => ({status,json:{detail}});
async function expectReports(expected) {
  // Collector queue normally sends immediately. Wait for the expected count and then
  // allow a second browser task turn to detect an accidental extra send.
  if (expected.length) {
    await new Promise(resolve => {
      const deadline = Date.now()+3000;
      const inspect = () => reports.length >= expected.length || Date.now()>deadline ? resolve() : setTimeout(inspect,20);
      inspect();
    });
  }
  await page.evaluate(() => new Promise(resolve => setTimeout(resolve,100)));
  assert.deepEqual(reports.map(({surface,action,code})=>[surface,action,code]),expected);
  for (const payload of reports) {
    assert(!JSON.stringify(payload).includes(privateMarker));
    assert(Object.keys(payload).every(key=>['event_id','surface','action','code','source','line','day'].includes(key)));
  }
}
try {
  for (const form of [manual,fixed]) {
    const isManual = form===manual;
    outcomes = [result(422),result(422,'Не настроен сертификат ResultUrl2'),result(503),result(504),{abort:true},
      {status:200,json:{payment_form:{method:'POST',action:origin+'/test-target',fields:{test:'ok'}}}}];
    await open(form.replace(/<!doctype html>/i,'')+'<script>HTMLFormElement.prototype.submit=function(){window.paymentSubmitted=true}</script>');
    await page.locator('#email').fill('qa@example.test');
    await page.locator('#comment').fill(privateMarker);
    if(isManual) await page.locator('#amount').fill('3500');
    await page.locator('[name=accept_offer]').check();
    await page.locator('[name=data_consent]').check();
    for(let i=0;i<5;i++){
      await page.locator('button[type=submit]').click();
      await page.locator('#payment-error').waitFor();
      await page.locator('button[type=submit]').and(page.locator(':enabled')).waitFor();
    }
    await page.locator('button[type=submit]').click();
    await page.waitForFunction(()=>window.paymentSubmitted);
    await expectReports([['checkout','checkout-start','server'],['checkout','checkout-start','server'],['checkout','checkout-start','timeout'],['checkout','checkout-start','network']]);
    assert.equal(requests.length,6);
    assert(requests.every(({body})=>body.email==='qa@example.test'&&body.comment===privateMarker));
  }

  const contextScript = '<script>window.EdabalansAppContext={};window.EdabalansIdentity={source:"native"};HTMLFormElement.prototype.submit=function(){window.paymentSubmitted=true}</script><script src="/masterclass.js"></script>';
  await open(contextScript);
  outcomes = [result(409),{status:200,json:{amount:101,payment_form:{}}},result(422),result(422,'Не заполнены реквизиты магазина Robokassa'),result(503),{status:200,json:{amount:100,payment_form:{method:'POST',action:origin+'/test-target',fields:{test:'ok'}}}}];
  const openNative = () => page.evaluate(()=>{window.EdabalansMasterclassOfferView.checkout('/api/payments/robokassa/account-tariffs/checkout',{expected_price:100},'Test','100').catch(()=>{})});
  // Closing an untouched dialog performs no operation.
  await openNative();
  await page.locator('.mc-native-checkout__close').click();
  await page.locator('.mc-native-checkout').waitFor({state:'detached'});
  assert.equal(requests.length,0);
  await openNative();
  await page.locator('.mc-native-checkout__submit').click();
  assert.equal(requests.length,0);
  await page.locator('[name=accept_offer]').check();
  await page.locator('[name=data_consent]').check();
  for(let i=0;i<5;i++){
    await page.locator('.mc-native-checkout__submit').click();
    await page.waitForFunction(()=>!document.querySelector('.mc-native-checkout__submit').disabled);
  }
  await page.locator('.mc-native-checkout__submit').click();
  await page.waitForFunction(()=>window.paymentSubmitted);
  await expectReports([['checkout','checkout-start','server'],['checkout','checkout-start','server']]);
  assert.equal(requests.length,6);

  const offerRoot = '<div id="masterclass-offers-app"></div><script>window.EdabalansAppContext={app:"masterclass-offers",accountOffer:true}</script><script src="/masterclass.js"></script>';
  outcomes = [result(503),{status:200,json:{offers:[],owned_products:[]}}];
  await open(offerRoot);
  await page.locator('[data-sale-retry]').click();
  await page.getByText('Подходящих предложений сейчас нет').waitFor();
  await expectReports([['checkout','checkout-prices','server']]);
  assert.equal(requests.length,2);

  const tariffRoot = '<div id="masterclass-offers-app"></div><script>window.EdabalansAppContext={app:"masterclass-offers",publicMasterclass:true}</script><script src="/masterclass.js"></script>';
  outcomes = [result(503)];
  await open(tariffRoot);
  await page.getByText(privateMarker).waitFor();
  await expectReports([['checkout','checkout-prices','server']]);
  tariffMarkupStatus = 404;
  outcomes = [{json:{tariffs:[]}}];
  await open(tariffRoot);
  await page.getByText('Не удалось загрузить тарифы').waitFor();
  await expectReports([['checkout','checkout-prices','server']]);
  tariffMarkupStatus = 200;

  const personalRoot = '<script>window.EdabalansAppContext={linkToken:"synthetic-token"};window.EdabalansIdentity={source:"native",email:"qa@example.test"}</script>'+personal;
  outcomes = [{json:{}},result(404,'Персональная ссылка не найдена')];
  await open(personalRoot);
  await page.getByText('Ссылка не открылась').waitFor();
  await expectReports([]);
  outcomes = [{json:{}},result(410,'Срок действия персональной ссылки закончился')];
  await open(personalRoot);
  await page.getByText('Ссылка не открылась').waitFor();
  await expectReports([]);
  outcomes = [{json:{}},result(404)];
  await open(personalRoot);
  await page.getByText('Ссылка не открылась').waitFor();
  await expectReports([['account','app-load','server']]);
  for(const mode of ['free','paid']){
    outcomes = [{json:{}},{json:{mode,email:'qa@example.test',resources:[],final_amount:100}},result(503)];
    await open(personalRoot);
    await page.locator('#pa-action').click();
    await page.getByText('Ссылка не открылась').waitFor();
    await expectReports([['account',mode==='free'?'app-action':'checkout-start','server']]);
    assert.equal(requests.length,3);
  }
  outcomes = [{json:{}},{json:{mode:'free',email:'qa@example.test',resources:[]}},
    {json:{status:'claimed',email:'qa@example.test'}}];
  await open(personalRoot);
  await page.locator('#pa-action').click();
  await page.getByText('Доступ уже оформлен').waitFor();
  await expectReports([]);
  assert.equal(requests.length,3);
  console.log('checkout telemetry synthetic scenarios PASS');
} finally { await browser.close(); }
