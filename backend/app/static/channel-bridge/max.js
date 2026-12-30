(async function () {
  'use strict';
  const app = window.WebApp;
  const root = document.getElementById('max-app-root');
  const botUrl = 'https://max.ru/id230409966750_bot?start=BEF88';
  let target = 'https://max.ru/id230409966750_biz';
  let button;
  function record() {
    if (!app || !app.initData) return;
    fetch('/apps/channel-bridge/max/event', {method: 'POST', keepalive: true,
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({init_data: app.initData, event: 'channel_open_requested'})}).catch(() => {});
  }
  function open(event) {
    if (!app || !app.initData || typeof app.openMaxLink !== 'function') return;
    try { app.openMaxLink(target); event?.preventDefault(); record(); } catch (error) {
      window.EdabalansBrowserErrors?.report('bridge-open', error, {surface: 'channel-bridge'});
      document.getElementById('status').textContent = 'Если переход не сработал, нажмите «' + button.textContent + '».';
    }
  }
  try {
    const card = await fetch('/apps/channel-bridge/card', {cache: 'no-store'});
    if (!card.ok) throw new Error('Card unavailable');
    const doc = new DOMParser().parseFromString(await card.text(), 'text/html');
    document.head.appendChild(doc.querySelector('style'));
    root.replaceWith(doc.querySelector('main'));
    button = document.getElementById('open-post');
    button.href = target;
    if (!app || !app.initData) return;
    button.removeAttribute('href');
    app.ready?.();
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 9000);
    const response = await fetch('/apps/channel-bridge/max/verify', {method: 'POST', signal: controller.signal,
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify({init_data: app.initData})})
      .finally(() => clearTimeout(timer));
    if (!response.ok) throw Object.assign(new Error('Verification unavailable'), {status: response.status});
    const data = await response.json();
    const article = typeof data.destination === 'string' && /^\/intensive\?from=max&utm_source=[a-z]+&utm_medium=miniapp&utm_content=[a-z0-9_-]+$/.test(data.destination);
    const bot = data.destination === botUrl;
    if (typeof data.destination !== 'string' || (!article && !bot && !/^https:\/\/max\.ru\/(?:id230409966750_biz(?:\/[A-Za-z0-9_-]{1,128})?|c\/-[0-9]{1,20}\/[A-Za-z0-9_-]{1,128})$/.test(data.destination))) throw new Error('Invalid destination');
    target = data.destination;
    button.href = target;
    if (article || bot) {
      button.textContent = article ? 'Читать статью' : 'Открыть бота';
      document.title = button.textContent;
      button.previousElementSibling.textContent = article ? 'Как сделать похудение проще' :
        'В боте вы сможете получить статью «Как сделать похудение проще». Если появится кнопка «Начать», нажмите её.';
    }
    if (article) {
      record();
      window.location.replace(target);
      return;
    }
    button.addEventListener('click', open);
    open();
  } catch (error) {
    window.EdabalansBrowserErrors?.report('bridge-open', error, {surface: 'channel-bridge'});
    if (button) {
      button.href = target;
      document.getElementById('status').textContent = 'Если переход не сработал, нажмите «' + button.textContent + '».';
    }
    else { root.textContent = ''; const link = document.createElement('a'); link.href = target; link.textContent = 'Открыть канал'; root.appendChild(link); }
  }
}());
