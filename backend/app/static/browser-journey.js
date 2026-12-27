(function () {
  'use strict';
  if (window.EdabalansBrowserJourney || window.top !== window) return;
  const script = document.currentScript;
  const apiHost = script && script.src ? new URL(script.src).origin : location.origin;
  const roots = [new URL(apiHost).hostname, 'edabalans.ru', 'xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai',
    'xn--d1acalydg7ar.xn--p1ai'];
  const allowed = host => roots.some(root => host === root || host.endsWith('.' + root));
  if (!allowed(location.hostname) || /^(?:\/(?:admin|crm|api|auth|health|ready|weather))(?:\/|$)/.test(location.pathname)) return;
  const query = new URLSearchParams(location.search);
  const incoming = query.get('visitor_transfer') || '';
  const source = query.get('source_context') || window.EdabalansCheckoutSourceContext || '';
  const personal = query.get('i') || query.get('token') || '';
  const readCookie = name => {
    const found = document.cookie.split(';').map(item => item.trim()).find(item => item.startsWith(name + '='));
    return found ? found.slice(name.length + 1) : '';
  };
  let context = readCookie('edabalans_visitor');
  let transfer = '';
  let initialized = false;
  let pageSent = false;
  const accepted = () => readCookie('edabalans_cookie_notice') === 'accepted-v1' ||
    Boolean(window.EdabalansCookieNotice && window.EdabalansCookieNotice.accepted());
  const attribution = {};
  ['utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'utm_term', 'yclid', 'alias'].forEach(key => {
    if (query.get(key)) attribution[key] = query.get(key).slice(0, 512);
  });
  function remember(value) {
    context = value;
    const root = roots.find(item => location.hostname === item || location.hostname.endsWith('.' + item));
    document.cookie = 'edabalans_visitor=' + value + '; Max-Age=31536000; Path=/; SameSite=Lax' +
      (root ? '; Domain=' + root : '') + (location.protocol === 'https:' ? '; Secure' : '');
  }
  const visitId = crypto.randomUUID();
  let sessionId = visitId;
  let activeMs = 0;
  let started = null;
  let depth = 0;
  let referrer = '';
  try { referrer = new URL(document.referrer).hostname; } catch (_) {}
  function beginVisit() {
    try {
      const previous = JSON.parse(sessionStorage.getItem('edabalans_journey') || 'null');
      if (previous && Date.now() - previous.at < 1800000 && !attribution.utm_source &&
          referrer && allowed(referrer)) sessionId = previous.id;
      sessionStorage.setItem('edabalans_journey', JSON.stringify({id: sessionId, at: Date.now()}));
    } catch (_) {}
    if (!document.hidden) started = performance.now();
    measure();
  }
  function measure() {
    if (!accepted() || document.hidden) return;
    const height = document.documentElement.scrollHeight;
    if (height) depth = Math.max(depth, Math.min(100, Math.round(100 * (window.scrollY + innerHeight) / height)));
  }
  function progress() {
    if (!pageSent || !accepted() || started === null) return;
    activeMs += performance.now() - started;
    started = document.hidden ? null : performance.now();
    try { sessionStorage.setItem('edabalans_journey', JSON.stringify({id: sessionId, at: Date.now()})); } catch (_) {}
    void send('progress');
  }
  let queue = Promise.resolve();
  function send(event, action, target) {
    const next = queue.then(() => perform(event, action, target));
    queue = next.catch(() => {});
    return next;
  }
  async function perform(event, action, target) {
    const abort = new AbortController();
    const timeout = setTimeout(() => abort.abort(), 1500);
    try {
      const response = await fetch(apiHost + '/api/public/browser-journey', {
        method: 'POST', credentials: apiHost === location.origin ? 'same-origin' : 'omit', cache: 'no-store', signal: abort.signal,
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({context, transfer: initialized ? '' : incoming, source_context: initialized ? '' : source,
          personal_token: initialized ? '' : personal, event, accepted: accepted(), page_url: location.origin + location.pathname,
          attribution, action: action || null, visit_id: visitId, session_id: sessionId,
          active_seconds: Math.min(86400, Math.floor(activeMs / 1000)), depth_percent: depth,
          page_title: document.title.slice(0, 180), referrer_host: referrer, target_url: target || ''}),
        keepalive: event === 'progress' || event === 'action'
      });
      if (!response.ok) return;
      const result = await response.json();
      remember(result.context);
      transfer = result.transfer;
      initialized = true;
      if (result.accepted && !accepted()) window.EdabalansCookieNotice?.accept();
      document.dispatchEvent(new CustomEvent('edabalans:journey-ready'));
      if (incoming) {
        const clean = new URL(location.href);
        clean.searchParams.delete('visitor_transfer');
        history.replaceState(history.state, '', clean);
      }
      return true;
    } catch (_error) {} finally { clearTimeout(timeout); }
  }
  async function page() {
    if (pageSent || !accepted()) return;
    beginVisit();
    pageSent = Boolean(await send('page'));
  }
  const ready = send('init').then(page);
  function decorate(value) {
    const target = new URL(value, location.href);
    if (transfer && target.origin !== location.origin && target.protocol === 'https:' && allowed(target.hostname)) {
      target.searchParams.set('visitor_transfer', transfer);
      if (target.hostname.startsWith('go.') || /^\/(go|r)\//.test(target.pathname)) target.searchParams.set('browser_context', context);
    }
    return target.href;
  }
  window.EdabalansBrowserJourney = Object.freeze({ready, context: () => context, transfer: () => transfer, decorate});
  document.addEventListener('edabalans:cookie-accepted', () => { ready.then(async () => { await send('init'); await page(); }); });
  document.addEventListener('click', event => {
    const anchor = event.target.closest && event.target.closest('a[href]');
    if (!anchor) return;
    let target;
    try { target = new URL(anchor.href, location.href); } catch (_error) { return; }
    if (transfer && target.origin !== location.origin && target.protocol === 'https:' && allowed(target.hostname)) {
      anchor.href = decorate(target.href);
    }
    if (accepted()) void send('action', 'link:' + target.hostname + target.pathname.slice(0, 50),
      target.origin + target.pathname);
  }, true);
  window.addEventListener('scroll', measure, {passive: true});
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) progress();
    else if (pageSent && accepted()) { started = performance.now(); measure(); }
  });
  window.addEventListener('pagehide', progress);
  setInterval(progress, 15000);
  setInterval(() => { void send('init'); }, 5 * 60 * 1000);
})();
