import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';
import { join } from 'node:path';

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE_URL || 'playwright');
const base = process.env.PAYMENT_BASE_URL || 'http://127.0.0.1:8789';
const evidence = process.env.PAYMENT_EVIDENCE_DIR;
if (evidence) await mkdir(evidence, { recursive: true });
const browser = await chromium.launch({ headless: true });
const report = [];
try {
  for (const width of [360, 430, 519, 520, 521, 768, 1440]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/api/account-auth/session', route => route.fulfill({ json: { authenticated: true, email: 'member@example.test' } }));
    await page.route('**/api/payments/robokassa/subscription/offer', route => route.fulfill({ json: { amount: 9700 } }));
    await page.route('**/api/payments/robokassa/subscription/mine', route => route.fulfill({ json: { subscription: { exists: false } } }));
    let submitted;
    await page.route('**/api/payments/robokassa/*-checkout', route => {
      submitted = route.request().postDataJSON();
      return route.fulfill({ status: 422, json: { detail: 'Проверка формы: платёж не создавался' } });
    });
    for (const path of ['/pay', '/payment_5900', '/subscription']) {
      await page.goto(base + path);
      await page.locator('#email').waitFor();
      await page.waitForFunction(() => document.getElementById('email').value === 'member@example.test');
      await page.evaluate(() => document.fonts.ready);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, path + ' overflows');
      const style = await page.locator('h1').evaluate(node => {
        const s = getComputedStyle(node);
        return { font: s.fontFamily, weight: s.fontWeight, size: s.fontSize, leading: s.lineHeight };
      });
      assert.ok(style.font.includes('Manrope'));
      assert.equal(style.weight, '800');
      const color = await page.locator('button[type="submit"]').evaluate(node => getComputedStyle(node).backgroundColor);
      assert.equal(color, 'rgb(251, 107, 43)');
      if (evidence) await page.screenshot({ path: join(evidence, `${path.slice(1)}-${width}.png`), fullPage: true });
      report.push({ path, width, style, color, overflow: false });
      if (path === '/subscription') {
        assert.equal(await page.getByText('если списание не пройдёт', { exact: false }).count(), 0);
        continue;
      }
      assert.equal(await page.locator('#payer-name').count(), 0);
      assert.equal(await page.locator('#comment').isVisible(), true);
      if (width !== 430) continue;
      await page.locator('#email').fill('changed@example.test');
      if (path === '/pay') await page.locator('#amount').fill('5 900,50');
      else assert.equal(await page.locator('#amount').count(), 0);
      await page.locator('[name=accept_offer]').check();
      await page.locator('[name=data_consent]').check();
      await page.locator('button[type=submit]').click();
      await page.getByRole('alert').waitFor();
      assert.equal(submitted.email, 'changed@example.test');
      if (path === '/pay') assert.equal(submitted.amount, 5900.5);
      else { assert.equal(submitted.payment_page, 'payment_5900'); assert.equal(submitted.amount, undefined); }
      assert.equal(await page.locator('button[type=submit]').isEnabled(), true);
    }
    assert.deepEqual(errors, []);
    await page.close();
  }
  const guest = await browser.newPage();
  await guest.route('**/api/account-auth/session', route => route.fulfill({ json: { authenticated: false, email: '' } }));
  await guest.goto(base + '/pay');
  assert.equal(await guest.locator('#email').inputValue(), '');
  await guest.close();
  const delayed = await browser.newPage();
  let release;
  const ready = new Promise(resolve => { release = resolve; });
  await delayed.route('**/api/account-auth/session', async route => {
    await ready;
    await route.fulfill({ json: { authenticated: true, email: 'member@example.test' } });
  });
  await delayed.goto(base + '/pay', { waitUntil: 'domcontentloaded' });
  await delayed.locator('#email').fill('typed@example.test');
  const sessionResponse = delayed.waitForResponse('**/api/account-auth/session');
  release();
  await sessionResponse;
  assert.equal(await delayed.locator('#email').inputValue(), 'typed@example.test');
  await delayed.close();
  for (const [path, endpoint, expected] of [
    ['/pay', 'manual-checkout', { amount: 3500.5 }],
    ['/payment_7900', 'fixed-checkout', { payment_page: 'payment_7900' }],
    ['/payment_9800', 'fixed-checkout', { payment_page: 'payment_9800' }],
  ]) {
    const success = await browser.newPage();
    await success.route('**/api/account-auth/session', route => route.fulfill({ json: { authenticated: false } }));
    let checkout;
    await success.route('**/api/payments/robokassa/' + endpoint, route => {
      checkout = route.request().postDataJSON();
      return route.fulfill({ json: { payment_form: {
        action: 'https://gateway.example.test/pay', method: 'POST',
        fields: { MerchantLogin: 'test-shop', InvId: '12345', SignatureValue: 'test-signature' },
      } } });
    });
    let gatewayFields;
    await success.route('https://gateway.example.test/pay', route => {
      assert.equal(route.request().method(), 'POST');
      gatewayFields = Object.fromEntries(new URLSearchParams(route.request().postData()));
      return route.fulfill({ contentType: 'text/html', body: '<p>Тестовая платёжная форма</p>' });
    });
    await success.goto(base + path);
    await success.locator('#email').fill('buyer@example.test');
    if (path === '/pay') await success.locator('#amount').fill('3500,50');
    await success.locator('[name=accept_offer]').check();
    await success.locator('[name=data_consent]').check();
    await success.locator('button[type=submit]').click();
    await success.waitForURL('https://gateway.example.test/pay');
    assert.deepEqual(gatewayFields, { MerchantLogin: 'test-shop', InvId: '12345', SignatureValue: 'test-signature' });
    for (const [key, value] of Object.entries(expected)) assert.equal(checkout[key], value);
    await success.close();
  }
  for (const width of [360, 430, 519, 520, 521, 768, 1440]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    const active = { exists: true, status: 'active', amount: 9700, next_charge_at: '2027-01-03T09:00:00Z' };
    await page.route('**/api/account-auth/session', route => route.fulfill({ json: { authenticated: true, email: 'member@example.test' } }));
    await page.route('**/api/payments/robokassa/subscription/offer', route => route.fulfill({ json: { amount: 9700 } }));
    await page.route('**/api/payments/robokassa/subscription/mine', route => route.fulfill({ json: { subscription: active } }));
    let cancellations = 0;
    await page.route('**/api/payments/robokassa/subscription/cancel', route => {
      assert.equal(route.request().method(), 'POST');
      cancellations++;
      if (width === 430 && cancellations === 1) return route.fulfill({ status: 503, json: { detail: 'Попробуйте ещё раз' } });
      return route.fulfill({ json: { subscription: { ...active, status: 'cancelled', current_period_end: active.next_charge_at } } });
    });
    await page.goto(base + '/subscription');
    const start = page.getByRole('button', { name: 'Отключить подписку', exact: true });
    await start.waitFor();
    await page.evaluate(() => document.fonts.ready);
    assert.equal(await page.getByRole('dialog').count(), 0);
    if (width === 430) {
      await page.evaluate(() => { window.invalidEvents=0;window.manageSubmits=0;const f=document.getElementById('purchase-form');f.addEventListener('invalid',()=>window.invalidEvents++,true);f.addEventListener('submit',()=>window.manageSubmits++); });
      await page.evaluate(()=>window.scrollTo(0,0));
      await page.locator('#purchase-form button').evaluate(node=>node.click());
      await page.waitForFunction(()=>{const box=document.getElementById('manage').getBoundingClientRect();return box.top>=0&&box.bottom<=innerHeight});
      assert.deepEqual(await page.evaluate(() => [window.invalidEvents,window.manageSubmits]),[0,1]);
    }
    if (evidence) await page.locator('#manage').screenshot({ path: join(evidence, `manage-${width}.png`) });
    await start.click();
    const dialog = page.getByRole('dialog', { name: 'Отключить подписку?' });
    await dialog.waitFor();
    assert.equal(cancellations, 0);
    assert.equal(await page.getByRole('button', { name: 'Оставить подписку', exact: true }).evaluate(node => node === document.activeElement), true);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    if (evidence) await dialog.screenshot({ path: join(evidence, `cancel-dialog-${width}.png`) });
    await page.getByRole('button', { name: 'Оставить подписку', exact: true }).click();
    assert.equal(await dialog.isVisible(), false);
    assert.equal(cancellations, 0);
    assert.equal(await start.evaluate(node => node === document.activeElement), true);
    await start.click();
    await page.keyboard.press('Escape');
    assert.equal(await dialog.isVisible(), false);
    assert.equal(cancellations, 0);
    await start.click();
    const confirm = page.getByRole('button', { name: 'Всё же отключить', exact: true });
    await confirm.click();
    if (width === 430) {
      await dialog.getByRole('alert').waitFor();
      assert.equal(await dialog.isVisible(), true);
      assert.equal(await confirm.isEnabled(), true);
      await confirm.click();
    }
    await page.getByText('Автопродление отключено', { exact: true }).waitFor();
    assert.equal(await dialog.isVisible(), false);
    assert.equal(cancellations, width === 430 ? 2 : 1);
    assert.match(await page.locator('#manage-content').innerText(), /3 января 2027/);
    assert.equal(await start.count(), 0);
    await page.close();
  }
  for (const state of ["pending", "expired", "changed", "guest-changed"]) {
   const expired=state==="expired";
   for (const width of [360,430,768,1440]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    await page.route('**/api/account-auth/session', route => route.fulfill({ json: { authenticated: state!=='guest-changed', email: 'member@example.test' } }));
    await page.route('**/api/payments/robokassa/subscription/offer', route => route.fulfill({ json: { amount: state==='guest-changed'?9900:9700 } }));
    await page.route('**/api/payments/robokassa/subscription/mine', route => route.fulfill({ json: { subscription: {
      exists: true, status: 'pending', amount: 9900, payment_expired: expired, payment_expires_at: '2027-01-03T09:00:00Z',
    } } }));
    let requestBody,checkoutRequests=0;
    await page.route('**/api/payments/robokassa/subscription/checkout', route => {
      checkoutRequests++;requestBody = route.request().postDataJSON();
      return route.fulfill({ json: { amount: state==='pending'?9900:9700, expires_at:'2027-01-03T10:00:00Z', payment_form: { method: 'POST', action: 'https://gateway.example.test/pay', fields: { InvId: expired ? 'new-invoice' : 'same-invoice' } } } });
    });
    let invoice;
    await page.route('https://gateway.example.test/pay', route => {
      invoice = new URLSearchParams(route.request().postData()).get('InvId');
      return route.fulfill({ contentType: 'text/html', body: 'Тестовая оплата' });
    });
    await page.goto(base + '/subscription');
    const action = page.locator('#manage-content').getByRole('link', { name: expired ? 'Получить новый счёт' : 'Продолжить оплату' });
    if(state!=='guest-changed')await action.waitFor();
    await page.waitForFunction(() => !document.querySelector('#purchase-form button').disabled);
    assert.match(await page.locator('#price').innerText(), expired ? /9\s*700/ : /9\s*900/);
    if (evidence) await page.locator('#manage').screenshot({ path: join(evidence, `${state}-invoice-${width}.png`) });
    if(state!=='guest-changed')await action.click();
    await page.locator('#email').fill('member@example.test');
    for (const field of ['accept_offer', 'data_consent', 'accept_terms']) await page.locator(`[name=${field}]`).check();
    await page.locator('#purchase-form button').click();
    if(state.includes('changed')){
      await page.locator('#invoice-update').waitFor();
      if(evidence)await page.locator('[aria-labelledby=purchase-title]').screenshot({path:join(evidence,`updated-invoice-${width}.png`)});
      assert.equal(invoice,undefined);
      assert.equal(await page.locator('[name=accept_terms]').isChecked(),false);
      assert.match(await page.locator('#price').innerText(),/9\s*700/);
      await page.locator('[name=accept_terms]').check();
      await page.locator('#purchase-form button').click();
    }
    await page.waitForURL('https://gateway.example.test/pay');
    assert.equal(invoice, expired ? 'new-invoice' : 'same-invoice');
    assert.equal(requestBody.email, 'member@example.test');
    assert.equal(checkoutRequests,1);
    await page.close();
  }
  }
  if (evidence) await writeFile(join(evidence, 'report.json'), JSON.stringify(report, null, 2));
  console.log('PASS: inline/fixed forms, session email, guest, delayed session, validation recovery, typography, cancellation dialog and 7 widths');
} finally {
  await browser.close();
}
