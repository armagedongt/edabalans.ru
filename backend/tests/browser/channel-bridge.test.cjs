const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const vm = require('node:vm');
const source = readFileSync(join(__dirname, '../../app/static/channel-bridge/bridge.js'), 'utf8');
const target = 'https://t.me/Fitness_Talks/260';

async function run({ inTelegram = true, verify = 'ok', navigationError = false, platform = 'tdesktop', startParam = '', permissionApi = true, supportsPermission = true, requestWriteAccess = startParam === 'writepreview', alreadyAllowed, serverTarget = target, analyticsFailure = false, earlyClick = false } = {}) {
  const calls = [];
  const observations = [];
  const status = {};
  const listeners = {};
  const button = {
    removeAttribute: name => { delete button[name]; },
    addEventListener: (name, callback) => { listeners[name] = callback; },
    removeEventListener: (name) => { delete listeners[name]; }
  };
  const elements = { destination: { textContent: JSON.stringify(target) }, status, 'open-post': button };
  const app = {
    platform,
    initDataUnsafe: {
      start_param: startParam,
      user: alreadyAllowed === undefined ? {} : { allows_write_to_pm: alreadyAllowed }
    },
    isVersionAtLeast: version => { assert.equal(version, '6.9'); return supportsPermission; },
    initData: inTelegram ? 'signed-input' : '',
    ready: () => calls.push('ready'),
    openTelegramLink: (url) => {
      calls.push(['open', url]);
      if (navigationError) throw new Error('Unsupported client');
    },
    close: () => calls.push('close')
  };
  let permissionCallback;
  if (permissionApi) app.requestWriteAccess = callback => {
    if (!supportsPermission) throw new Error('WebAppMethodUnsupported');
    calls.push('permission');
    permissionCallback = callback;
  };
  const context = {
    document: { getElementById: id => elements[id] },
    window: { Telegram: { WebApp: app }, location: { replace: url => calls.push(['navigate', url]) } },
    AbortController,
    setTimeout,
    clearTimeout,
    fetch: async (url, options) => {
      if (url.endsWith('/event')) {observations.push(JSON.parse(options.body)); if(analyticsFailure) throw new Error('Analytics offline'); return {ok:true};}
      calls.push(['verify', url, options]);
      if (verify === 'timeout' && calls.filter(x => x[0] === 'verify').length === 1) {
        return {ok: false, status: 504};
      }
      if (verify === 'network') throw new Error('Offline');
      return { ok: verify !== 'unauthorized', json: async () => ({ destination: verify === 'wrong-target' ? 'https://example.com' : serverTarget, request_write_access: requestWriteAccess }) };
    }
  };
  vm.runInNewContext(source, context);
  if (earlyClick) {
    assert.equal(button.href, undefined);
    listeners.click();
  }
  await new Promise(resolve => setImmediate(resolve));
  return { calls, observations, status, button, listeners, answerPermission: allowed => permissionCallback(allowed) };
}

test('a tap during verification never cancels navigation or the fallback', async () => {
  for (const serverTarget of [target,'https://t.me/Fitness_Talks_bot?start=BEF88',
    '/intensive?from=tg&utm_source=pikabu&utm_medium=miniapp&utm_content=7k6m']) {
    const result = await run({serverTarget, earlyClick:true});
    assert.equal(result.button.href, serverTarget);
    assert.equal(result.calls[2][1], serverTarget);
    assert.deepEqual(result.observations.map(e => e.event), ['channel_open_requested']);
  }
  const failed = await run({earlyClick:true, verify:'network'});
  assert.equal(failed.button.href, target);
  assert.match(failed.status.textContent, /Если переход/);
  assert.equal(failed.observations.length, 0);
});

test('Telegram opens the owned bot or reads the article in the same webview', async () => {
  const bot = 'https://t.me/Fitness_Talks_bot?start=BEF88';
  const article = '/intensive?from=tg&utm_source=pikabu&utm_medium=miniapp&utm_content=7k6m';
  for (const [serverTarget, action] of [[bot,'open'], [article,'navigate']]) {
    const result = await run({serverTarget, requestWriteAccess:true});
    assert.equal(result.button.href, serverTarget);
    assert.deepEqual(result.calls[2], [action, serverTarget]);
    assert.equal(result.calls.includes('permission'), false);
    assert.equal(result.calls.includes('close'), action === 'open');
    assert.deepEqual(result.observations.map(e => e.event), ['channel_open_requested']);
  }
  for (const serverTarget of [bot + '&other=1', article + '&redirect=https://example.com', '//example.com/intensive']) {
    const result = await run({serverTarget});
    assert.equal(result.button.href, target);
    assert.equal(result.observations.length, 0);
  }
});

test('short entry uses verified server mode rather than the untrusted client start parameter', async () => {
  const shortEntry = await run({ startParam: 'ig', requestWriteAccess: true, platform: 'android' });
  assert.equal(shortEntry.calls.at(-1), 'permission');
  shortEntry.answerPermission(true);
  assert.deepEqual(shortEntry.calls.at(-1), ['navigate', target]);
  const untrusted = await run({ startParam: 'writepreview', requestWriteAccess: false });
  assert.equal(untrusted.calls.includes('permission'), false);
  assert.equal(untrusted.calls.at(-1), 'close');
});

test('Android opens the post without waiting for a write-access callback when permission already exists', async () => {
  const result = await run({ platform: 'android', requestWriteAccess: true, alreadyAllowed: true });
  assert.deepEqual(result.calls.map(call => Array.isArray(call) ? call[0] : call), ['ready', 'verify', 'navigate']);
  assert.equal(result.calls.at(-1)[1], target);
  assert.deepEqual(result.observations.map(event => event.event), ['channel_open_requested']);
});

for (const allowed of [true, false]) {
  test(`permission preview waits for the answer (${allowed}) before automatically opening Android channel`, async () => {
    const result = await run({ platform: 'android', startParam: 'writepreview' });
    assert.deepEqual(result.calls.map(x => Array.isArray(x) ? x[0] : x), ['ready', 'verify', 'permission']);
    result.answerPermission(allowed);
    assert.deepEqual(result.calls.at(-1), ['navigate', target]);
    assert.equal(result.calls.includes('close'), false);
  });
}

test('permission preview does not request permission after failed verification', async () => {
  const result = await run({ startParam: 'writepreview', verify: 'unauthorized' });
  assert.equal(result.calls.includes('permission'), false);
});

test('older SDK retains automatic channel navigation for permission preview', async () => {
  const result = await run({ startParam: 'writepreview', supportsPermission: false });
  assert.equal(result.calls.at(-1), 'close');
});

test('verifies before opening the fixed post, then closes the Mini App', async () => {
  const result = await run();
  assert.deepEqual(result.calls.map(x => Array.isArray(x) ? x[0] : x), ['ready', 'verify', 'open', 'close']);
  assert.equal(result.calls[2][1], target);
  const options = result.calls[1][2];
  assert.equal(options.credentials, 'omit');
  assert.equal(JSON.parse(options.body).init_data, 'signed-input');
  result.listeners.click({ preventDefault() { assert.fail('Manual link was intercepted'); } });
  assert.equal(result.calls.filter(x => x === 'close').length, 1);
});

test('Android automatically uses native URL navigation after verification and never closes the fallback', async () => {
  const result = await run({ platform: 'android' });
  assert.deepEqual(result.calls.map(x => Array.isArray(x) ? x[0] : x), ['ready', 'verify', 'navigate']);
  assert.equal(result.calls.at(-1)[1], target);
  result.listeners.click({ preventDefault() { assert.fail('Manual link was intercepted'); } });
  assert.deepEqual(result.calls.at(-1), ['navigate', target]);
  assert.equal(result.button.href, target);
  assert.equal(result.calls.includes('close'), false);
});

test('Android verification failure keeps the ordinary post link', async () => {
  const result = await run({ platform: 'android', verify: 'network' });
  assert.equal(result.calls.some(x => Array.isArray(x) && x[0] === 'navigate'), false);
  result.listeners.click({ preventDefault() { assert.fail('Manual link was intercepted'); } });
  assert.equal(result.button.href, target);
  assert.equal(result.calls.some(x => Array.isArray(x) && x[0] === 'open'), false);
});

test('iOS keeps automatic SDK navigation without an immediate close', async () => {
  const result = await run({ platform: 'ios' });
  assert.equal(result.calls.at(-1)[0], 'open');
  assert.equal(result.calls.includes('close'), false);
});

test('ordinary browser retains a direct link without identifying or navigating automatically', async () => {
  const result = await run({ inTelegram: false });
  assert.deepEqual(result.calls, []);
  assert.equal(result.button.href, target);
});

test('a verification timeout retries the signed launch and closes desktop once', async () => {
  const result = await run({verify: 'timeout', startParam: 'U-test'});
  assert.equal(result.calls.filter(x => x[0] === 'verify').length, 2);
  assert.deepEqual(result.calls.filter(x => x[0] === 'open'), [['open', target]]);
  assert.equal(result.calls.filter(x => x === 'close').length, 1);
});

for (const verify of ['network', 'unauthorized', 'wrong-target']) {
  test(`${verify}: offers manual navigation without an automatic retry`, async () => {
    const result = await run({ verify });
    assert.equal(result.calls.some(x => Array.isArray(x) && x[0] === 'open'), false);
    assert.match(result.status.textContent, /Открыть канал/);
    result.listeners.click({ preventDefault() { assert.fail('Manual link was intercepted'); } });
    assert.equal(result.button.href, target);
    assert.deepEqual(result.observations, []);
    assert.equal(result.calls.includes('close'), false);
  });
}

test('SDK navigation failure keeps a usable ordinary link and does not close the screen', async () => {
  const result = await run({ navigationError: true });
  assert.equal(result.calls.includes('close'), false);
  result.listeners.click({ preventDefault() { assert.fail('Manual link was intercepted'); } });
  assert.equal(result.button.href, target);
});


for (const granted of [true, false]) {
  test(`observes permission result ${granted} without making navigation wait for analytics`, async () => {
    const result = await run({platform:'android',requestWriteAccess:true,analyticsFailure:true});
    result.answerPermission(granted);
    assert.deepEqual(result.calls.at(-1), ['navigate',target]);
    assert.deepEqual(result.observations.map(e=>e.event), ['channel_permission_requested','channel_permission_result','channel_open_requested']);
    assert.equal(result.observations[1].granted,granted);
    await new Promise(resolve=>setImmediate(resolve));
  });
}

test('verified constructor post replaces fallback and remains the manual destination', async()=>{
  const post='https://t.me/Fitness_Talks/123';
  const result=await run({platform:'android',serverTarget:post});
  assert.deepEqual(result.calls.at(-1),['navigate',post]);
  assert.equal(result.button.href,post);
  assert.deepEqual(result.observations.map(e=>e.event),['channel_open_requested']);
});

test('manual post link remains usable while the permission callback is pending', async () => {
  const result = await run({ platform: 'android', requestWriteAccess: true });
  result.listeners.click({ preventDefault() { assert.fail('Manual link was intercepted'); } });
  assert.equal(result.button.href, target);
  result.answerPermission(false);
  assert.equal(result.calls.at(-1), 'permission');
  assert.deepEqual(result.observations.map(e => e.event), [
    'channel_permission_requested', 'channel_open_requested', 'channel_permission_result'
  ]);
});
