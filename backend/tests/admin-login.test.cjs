const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');

const source = readFileSync(join(__dirname, '../app/static/admin-login.js'), 'utf8');
const user = '12345678-9abc-4def-8123-456789abcdef';
const card = `/crm?user=${user}`;

async function submitLogin(destination, hash, ok = true) {
  let submitHandler;
  let locationReplaced;
  const search = destination === null ? '' : `?${new URLSearchParams({ next: destination })}`;
  const error = {};
  const form = {
    elements: { password: { focus() {}, select() {} } },
    addEventListener(event, handler) { if (event === 'submit') submitHandler = handler; },
    querySelector() { return {}; },
  };
  const elements = { 'login-form': form, 'login-error': error, 'show-password': { addEventListener() {} } };
  vm.runInNewContext(source, {
    document: { getElementById: id => elements[id] },
    location: { origin: 'https://admin.example.test', pathname: '/admin', search, hash, replace: value => { locationReplaced = value; } },
    URL, URLSearchParams,
    FormData: class { *[Symbol.iterator]() {} },
    fetch: async () => ({ ok, json: async () => ({ detail: 'login failed' }) }),
  });
  await submitHandler({ preventDefault() {} });
  return { destination: locationReplaced, error: error.textContent };
}

test('successful legacy CRM card login restores the course access anchor', async () => {
  assert.equal((await submitLogin(card, '#course-access')).destination, `${card}#course-access`);
  const filtered = `${card}&q=synthetic`;
  const boardCard = `/admin/client-board/?user=${user}&from=registry&q=synthetic`;
  assert.equal((await submitLogin(boardCard, '#course-access')).destination, `${boardCard}#course-access`);
  assert.equal((await submitLogin(filtered, '#course-access')).destination, `${filtered}#course-access`);
});

test('other login destinations and fragments remain unchanged', async () => {
  const cases = [
    [card, ''],
    [card, '#other'],
    [`${card}#explicit`, '#course-access'],
    ['/crm', '#course-access'],
    ['/crm?q=synthetic', '#course-access'],
    ['/crm?user=invalid', '#course-access'],
    ['/admin/client-board/?q=synthetic', '#course-access'],
    ['/admin/pricing', '#course-access'],
  ];
  for (const [destination, hash] of cases) {
    assert.equal((await submitLogin(destination, hash)).destination, destination);
  }
  assert.equal((await submitLogin(null, '#course-access')).destination, '/admin');
});

test('a failed login stays on the form', async () => {
  assert.deepEqual(await submitLogin(card, '#course-access', false), {
    destination: undefined,
    error: 'login failed',
  });
});
