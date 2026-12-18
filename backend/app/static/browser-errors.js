(function () {
  'use strict';
  if (window.EdabalansBrowserErrors) return;

  const endpoint = '/api/public/browser-errors';
  const appNames = new Set([
    'account', 'masterclass-course', 'recipes-course', 'calories-course',
    'strength', 'dqs', 'metabolism', 'recipes',
  ]);
  const pending = [];
  let sending = false;
  let retry = null;

  function currentSurface() {
    const app = new URLSearchParams(location.search).get('account_app');
    if (appNames.has(app)) return app;
    const path = location.pathname;
    if (path === '/') return 'homepage';
    if (path.startsWith('/admin')) return 'crm';
    if (path.startsWith('/apps/channel-bridge')) return 'channel-bridge';
    if (path.startsWith('/payments') || path.startsWith('/robokassa') || path.startsWith('/api/payments/robokassa')) return 'checkout';
    if (path.startsWith('/intensive') || path.startsWith('/i/')) return 'intensive';
    if (path.startsWith('/blog')) return 'blog';
    if (path.startsWith('/lk')) return 'account';
    const standalone = path.match(/^\/apps\/([a-z-]+)\.html$/);
    if (standalone) return appNames.has(standalone[1]) ? standalone[1] : 'app';
    return 'site';
  }

  function codeOf(error) {
    const message = typeof error?.message === 'string' ? error.message : '';
    if (error?.status === 408 || error?.status === 504 || error?.timeout === true || error?.name === 'TimeoutError') return 'timeout';
    if (error?.status >= 400) return 'server';
    if (error?.noResponse === true) return 'network';
    if (error?.name === 'TypeError') {
      if (/(?:null|undefined)/i.test(message) && /['"]after['"]/.test(message)) return 'null-after';
      if (/(?:null|undefined).*(?:read|object|property|evaluate)/i.test(message)) return 'null-object';
      if (/failed to fetch|networkerror|load failed/i.test(message)) return 'network';
      return 'type';
    }
    return {ReferenceError:'reference', SyntaxError:'syntax', RangeError:'range'}[error?.name] || 'unknown';
  }

  function scriptLocation(error, frame) {
    const stack = typeof error?.stack === 'string' ? error.stack : '';
    const found = stack.match(/((?:https?:\/\/|(?:chrome|moz|safari-web)-extension:\/\/)[^\s)]+):(\d+):\d+/);
    const address = frame?.filename || found?.[1];
    if (!address) return {};
    const url = new URL(address, location.href);
    if (url.origin !== location.origin) return null;
    const basename = url.pathname.split('/').pop();
    const line = Number(frame?.lineno || found?.[2]) || undefined;
    return {
      source: /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,62}\.m?js$/.test(basename) ? basename : undefined,
      line: line > 0 && line <= 2000000 ? line : undefined,
    };
  }

  function later() {
    if (retry === null) retry = setTimeout(() => { retry = null; void drain(); }, 60000);
  }

  async function drain() {
    if (sending || !navigator.onLine || !pending.length) return;
    if (retry !== null) clearTimeout(retry);
    retry = null;
    sending = true;
    try {
      while (pending.length && navigator.onLine) {
        const item = pending[0];
        try {
          const response = await fetch(endpoint, {
            method: 'POST', credentials: item.anonymous ? 'omit' : 'same-origin',
            headers: {'Content-Type': 'application/json'}, body: JSON.stringify(item.payload),
            keepalive: true, referrerPolicy: 'no-referrer',
          });
          if (response.status === 429 || response.status >= 500) {
            item.anonymous = true;
            later();
            break;
          }
          pending.shift();
        } catch {
          item.anonymous = true;
          later();
          break;
        }
      }
    } finally {
      sending = false;
    }
  }

  function report(action, error, context = {}) {
    try {
      if (pending.length >= 20 || !crypto.randomUUID || error?.name === 'AbortError') return;
      if ([400,401,403,409,413,415,422,429].includes(error?.status)) return;
      const locationInfo = scriptLocation(error, context.frame);
      if (locationInfo === null && (action === 'script' || action === 'async')) return;
      const day = Number(context.day);
      const payload = {
        event_id: crypto.randomUUID(), surface: context.surface || currentSurface(),
        action, code: codeOf(error), ...locationInfo,
        day: Number.isInteger(day) && day > 0 && day <= 365 ? day : undefined,
      };
      pending.push({payload, anonymous: !navigator.onLine});
      if (retry === null) void drain();
    } catch {
      // The service must not interrupt the action that failed.
    }
  }

  window.EdabalansBrowserErrors = {report};
  window.addEventListener('error', event => {
    if (event.error || event.filename) report('script', event.error, {frame: event});
  });
  window.addEventListener('unhandledrejection', event => report('async', event.reason));
  window.addEventListener('online', drain);
})();
