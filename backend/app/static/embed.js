(function () {
  'use strict';
  if (window.EdabalansEmbed) return;
  var loaderOnly = document.currentScript && document.currentScript.getAttribute('data-edabalans-loader-only') === 'true';

  var ownerScript = document.currentScript;
  var APP_HOST = ownerScript && ownerScript.src
    ? new URL(ownerScript.src, location.href).origin : location.origin;
  var accountViewUser = new URL(location.href).searchParams.get('account_user');
  if (accountViewUser && location.origin === APP_HOST) {
    var nativeFetch = window.fetch.bind(window);
    window.fetch = function (input, options) {
      var url = new URL(typeof input === 'string' || input instanceof URL ? input : input.url, location.href);
      var scoped = url.origin === APP_HOST && (url.pathname.startsWith('/apps/') || /^\/api\/(account|masterclass|calories|recipes|apps|access|payments)(\/|-|$)/.test(url.pathname));
      if (url.pathname.indexOf('/api/account-auth/') === 0 && ['/api/account-auth/session','/api/account-auth/account','/api/account-auth/legal-acceptances'].indexOf(url.pathname) < 0) scoped = false;
      if (!scoped) return nativeFetch(input, options);
      var headers = new Headers(options && options.headers || input.headers || {});
      headers.set('X-Edabalans-Account-User', accountViewUser);
      return nativeFetch(input, Object.assign({}, options || {}, {headers: headers, cache: 'no-store'}));
    };
  }
  var STORAGE_IDENTITY = 'edabalans_identity_v1';
  var PUBLIC_ACCOUNT_URL = APP_HOST + '/lk' + (accountViewUser ? '?account_user=' + encodeURIComponent(accountViewUser) : '');
  var appHtmlRequests = {};
  var stylesheetRequests = {};
  var readyRequests = new WeakMap();
  var loadingScreens = new WeakMap();
  var fullscreenLoading = null;
  var roots = {
    account: 'account-app',
    'masterclass-course': 'masterclass-course-app',
    'calories-course': 'calories-course-app',
    'recipes-course': 'recipes-course-app',
    'masterclass-sales': 'masterclass-sales-app',
    dqs: 'dqs-app',
    strength: 'strength-app',
    metabolism: 'metabolism-app',
    'onboarding-questionnaire': 'onboarding-questionnaire-app',
    'masterclass-offers': 'masterclass-offers-app',
    'recipes-part-1': 'recipes-part-1-app',
    'recipes-part-2': 'recipes-part-2-app',
    'recipes': 'recipes-app',
    'closing-review': 'closing-review-app',
    'personal-access': 'personal-access-app'
  };

  function normalizeEmail(value) {
    return String(value || '').trim().toLowerCase();
  }

  function validEmail(value) {
    return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value);
  }

  function escapeHtml(value) {
    return String(value || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }

  // Critical loader styles are synchronous: the loader must not wait for its own CSS.
  function ensureLoadingStyles() {
    if (document.getElementById('edabalans-loading-styles')) return;
    var style = document.createElement('style');
    style.id = 'edabalans-loading-styles';
    style.textContent = '.ed-loading{box-sizing:border-box;display:grid;place-items:center;min-height:260px;padding:24px;background:#fff;color:#46515b;font:600 15px/1.5 var(--ed-font-body, Manrope, Arial, sans-serif);text-align:center}' +
      '.ed-loading-screen{position:fixed;inset:0;z-index:2147483000;min-height:100dvh}.ed-loading-inline{position:absolute;inset:0;z-index:100}' +
      '.ed-loading-stage{min-height:46px;max-width:320px;margin:0 0 18px}.ed-loading-dots{display:flex;justify-content:center;align-items:center;gap:9px;height:22px}' +
      '.ed-loading-dots i{display:block;width:10px;height:10px;border-radius:50%;background:#27aff5;animation:ed-loading-pulse 1.1s ease-in-out infinite}.ed-loading-dots i:nth-child(2){animation-delay:.15s}.ed-loading-dots i:nth-child(3){animation-delay:.3s;background:#f39a2f}' +
      '.ed-loading-error{max-width:420px;margin:12px 0;color:#b42318}.ed-loading-retry{min-height:44px;padding:10px 22px;border:0;border-radius:12px;background:#27aff5;color:#fff;font:800 15px/1.4 var(--ed-font-body, Manrope, Arial, sans-serif);cursor:pointer}.ed-loading-retry:focus-visible{outline:3px solid #118ed8;outline-offset:3px}' +
      'body:has(>.ed-loading-screen){background:#fff!important}body:has(>.ed-loading-screen) [data-edabalans-app]{pointer-events:none}' +
      '@keyframes ed-loading-pulse{0%,70%,100%{transform:translateY(0);opacity:.45}35%{transform:translateY(-6px);opacity:1}}@media(prefers-reduced-motion:reduce){.ed-loading-dots i{animation:none;opacity:1}}';
    document.head.appendChild(style);
  }

  function loadingHtml(stage) {
    ensureLoadingStyles();
    return '<div class="ed-loading" role="status" aria-live="polite"><div><p class="ed-loading-stage">' + escapeHtml(stage) + '</p><div class="ed-loading-dots" aria-hidden="true"><i></i><i></i><i></i></div></div></div>';
  }

  function beginLoading(mount, stage) {
    var current = loadingScreens.get(mount);
    if (current) { current.stage = stage; renderLoadingStage(current.shared); return; }
    var inline = mount.getAttribute('data-edabalans-inline') === 'true' || Boolean(mount.closest('#inline-app-frame,#dqs-frame'));
    var shared = fullscreenLoading;
    for (var ancestor = mount.parentElement; !shared && ancestor; ancestor = ancestor.parentElement) {
      var ancestorState = loadingScreens.get(ancestor);
      if (ancestorState) shared = ancestorState.shared;
    }
    if (!shared) {
      var parent = inline ? mount.parentElement : document.body;
      var overlay = document.createElement('div');
      overlay.innerHTML = loadingHtml(stage);
      overlay = overlay.firstElementChild;
      overlay.classList.add(inline ? 'ed-loading-inline' : 'ed-loading-screen');
      shared = {overlay: overlay, parent: parent, position: parent.style.position, inline: inline, states: [], failed: false};
      if (inline && getComputedStyle(parent).position === 'static') parent.style.position = 'relative';
      parent.appendChild(overlay);
      if (!inline) fullscreenLoading = shared;
    }
    var state = {shared: shared, mount: mount, stage: stage, visibility: mount.style.visibility};
    mount.style.visibility = 'hidden';
    mount.setAttribute('aria-busy', 'true');
    shared.states.push(state);
    loadingScreens.set(mount, state);
    renderLoadingStage(shared);
  }

  function renderLoadingStage(shared) {
    if (shared.failed || !shared.states.length) return;
    // A parent waiting for its child must not overwrite the child's actual stage.
    shared.overlay.querySelector('.ed-loading-stage').textContent = shared.states[shared.states.length - 1].stage;
  }

  function finishLoading(mount) {
    var state = loadingScreens.get(mount);
    if (!state) return;
    mount.style.visibility = state.visibility;
    mount.removeAttribute('aria-busy');
    loadingScreens.delete(mount);
    var shared = state.shared;
    shared.states.splice(shared.states.indexOf(state), 1);
    if (shared.states.length) { renderLoadingStage(shared); return; }
    shared.overlay.remove();
    if (shared.inline) shared.parent.style.position = shared.position;
    if (fullscreenLoading === shared) fullscreenLoading = null;
  }

  function failLoading(mount, error, retry) {
    var code = mount.getAttribute('data-edabalans-app');
    window.EdabalansBrowserErrors?.report('mount', error, {
      surface: ['account','masterclass-course','calories-course','recipes-course','dqs','strength','metabolism','recipes'].includes(code) ? code : 'app'
    });
    beginLoading(mount, 'Не удалось загрузить страницу');
    var shared = loadingScreens.get(mount).shared;
    shared.failed = true;
    var overlay = shared.overlay;
    overlay.querySelector('.ed-loading-stage').textContent = 'Не удалось загрузить страницу';
    var dots = overlay.querySelector('.ed-loading-dots');
    if (dots) dots.remove();
    overlay.querySelectorAll('.ed-loading-error,.ed-loading-retry').forEach(function (item) { item.remove(); });
    var message = document.createElement('p');
    message.className = 'ed-loading-error';
    message.textContent = String(error.message || error);
    overlay.firstElementChild.appendChild(message);
    var button = document.createElement('button');
    button.type = 'button'; button.className = 'ed-loading-retry'; button.textContent = 'Повторить';
    button.onclick = function () { finishLoading(mount); retry(); };
    overlay.firstElementChild.appendChild(button);
  }

  function waitUntilReady(mount, request) { readyRequests.set(mount, request); }

  function appHtml(app) {
    if (appHtmlRequests[app]) return appHtmlRequests[app];
    appHtmlRequests[app] = fetch(APP_HOST + '/apps/' + app + '.html', {credentials:'include',cache:'no-store'}).then(function (response) {
      if (response.status === 401) throw new Error('Войдите в личный кабинет.');
      if (response.status === 403) throw new Error('Нет доступа к приложению. Проверьте доступ в личном кабинете.');
      if (!response.ok) throw new Error('Не удалось загрузить приложение');
      return response.text();
    }).finally(function () { delete appHtmlRequests[app]; });
    return appHtmlRequests[app];
  }

  function loadStylesheet(href) {
    var url = new URL(href, APP_HOST).href;
    if (stylesheetRequests[url]) return stylesheetRequests[url];
    var existing = Array.prototype.find.call(document.querySelectorAll('link[rel="stylesheet"]'), function (link) { return link.href === url; });
    if (existing && existing.sheet) return Promise.resolve();
    stylesheetRequests[url] = new Promise(function (resolve, reject) {
      var link = existing || document.createElement('link');
      link.rel = 'stylesheet'; link.href = url;
      link.addEventListener('load', resolve, {once: true});
      link.addEventListener('error', function () { link.remove(); delete stylesheetRequests[url]; reject(new Error('Не удалось загрузить оформление страницы')); }, {once: true});
      if (!existing) document.head.appendChild(link);
    });
    return stylesheetRequests[url];
  }
  function rememberNative(email) {
    if (!accountViewUser) try {
      localStorage.setItem(STORAGE_IDENTITY, JSON.stringify({
        email: email,
        sessionToken: '',
        expiresAt: 0,
        source: 'native',
        confirmedAt: new Date().toISOString()
      }));
    } catch (error) {}
    window.EdabalansIdentity = {email: email, sessionToken: '', source: 'native'};
  }

  function redirectToAccountLogin() {
    try {
      localStorage.removeItem(STORAGE_IDENTITY);
    } catch (error) {}
    window.EdabalansIdentity = null;
    var returnTo = location.pathname + location.search;
    var destination = PUBLIC_ACCOUNT_URL;
    if (returnTo && returnTo.indexOf('/lk') !== 0) {
      destination += (destination.indexOf('?') >= 0 ? '&' : '?') + 'next=' + encodeURIComponent(returnTo);
    }
    window.top.location.replace(destination);
  }

  function showStandaloneAccessError(mount, message) {
    finishLoading(mount);
    mount.innerHTML = '<div style="box-sizing:border-box;min-height:100vh;display:grid;place-items:center;padding:22px;background:#f4f4f6;font:16px/1.5 var(--ed-font-body, Manrope, Arial, sans-serif);color:#17172b">' +
      '<div style="width:min(520px,100%);padding:26px;border-radius:22px;background:#fff;box-shadow:0 16px 50px rgba(15,23,42,.12)">' +
      '<h1 style="margin:0 0 12px;font-size:24px">Приложение не открылось</h1>' +
      '<p style="margin:0 0 18px">' + escapeHtml(message) + '</p>' +
      '<a href="' + escapeHtml(PUBLIC_ACCOUNT_URL) + '" style="display:block;padding:13px 18px;border-radius:12px;background:#239fe9;color:#fff;text-align:center;text-decoration:none;font-weight:700">Войти в личный кабинет</a>' +
      '</div></div>';
    ensureLegalFooter(mount);
  }

  function nativeSession() {
    var controller = new AbortController(), timer = setTimeout(function () { controller.abort(); }, 15000);
    return fetch(APP_HOST + '/api/account-auth/session', {credentials: 'include', signal: controller.signal})
      .then(function (response) { if (!response.ok) throw new Error('Не удалось проверить вход'); return response.json(); })
      .catch(function (error) { if (error.name === 'AbortError') throw new Error('Проверка входа заняла слишком много времени. Повторите загрузку.'); throw error; })
      .finally(function () { clearTimeout(timer); });
  }

  function prefetchAppHtml(appCode) {
    if (!roots[appCode] || appCode === 'recipes') return;
    return appHtml(appCode).then(function (html) {
      prepareAppAssets(new DOMParser().parseFromString(html, 'text/html')).catch(function () {});
    }).catch(function () {});
  }

  function prepareAppAssets(doc) {
    Array.prototype.forEach.call(doc.querySelectorAll('script[src]'), function (source) {
      var url = new URL(source.getAttribute('src'), APP_HOST).href;
      if (document.querySelector('link[rel="preload"][href="' + url + '"]')) return;
      var link = document.createElement('link');
      link.rel = 'preload'; link.as = 'script'; link.href = url;
      document.head.appendChild(link);
    });
    var styles = Array.prototype.map.call(doc.querySelectorAll('link[rel="stylesheet"][href]'), function (source) {
      var href = source.getAttribute('href');
      var request = loadStylesheet(href);
      if (new URL(href, APP_HOST).hostname === 'fonts.googleapis.com') {
        request.catch(function () {});
        return Promise.resolve();
      }
      return request;
    });
    return Promise.all(styles);
  }

  function telegramMiniAppSession(appCode) {
    var telegram = window.Telegram && window.Telegram.WebApp;
    var initData = telegram && String(telegram.initData || '');
    if (!initData) return Promise.resolve(null);
    try {
      telegram.ready();
      telegram.expand();
    } catch (error) {}
    return fetch(APP_HOST + '/api/account-auth/telegram-miniapp', {
      method: 'POST',
      credentials: 'include',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({init_data: initData, app_code: appCode})
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (payload) {
        if (!response.ok) {
          throw new Error(payload.detail || 'Не удалось войти через Telegram');
        }
        return payload;
      });
    });
  }

  function maxMiniAppSession(appCode) {
    var max = window.WebApp;
    var initData = max && String(max.initData || '');
    if (!initData) return Promise.resolve(null);
    try {
      if (typeof max.ready === 'function') max.ready();
      if (typeof max.expand === 'function') max.expand();
    } catch (error) {}
    return fetch(APP_HOST + '/api/account-auth/max-miniapp', {
      method: 'POST',
      credentials: 'include',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({init_data: initData, app_code: appCode})
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (payload) {
        if (!response.ok) {
          throw new Error(payload.detail || 'Не удалось войти через MAX');
        }
        return payload;
      });
    });
  }

  function ensureAppShellStylesheet() {
    if (document.getElementById('edabalans-app-shell-styles')) return;
    var link = document.createElement('link');
    link.id = 'edabalans-app-shell-styles';
    link.rel = 'stylesheet';
    link.href = APP_HOST + '/assets/app-shell.css';
    document.head.appendChild(link);
  }

  var footerRendererPromise;

  function ensureFooterRenderer() {
    if (window.EdabalansFooter) return Promise.resolve(window.EdabalansFooter);
    if (footerRendererPromise) return footerRendererPromise;
    footerRendererPromise = new Promise(function (resolve, reject) {
      var existing = document.getElementById('edabalans-footer-renderer');
      var script = existing || document.createElement('script');
      function failed(error) {
        footerRendererPromise = null;
        if (script.parentElement) script.parentElement.removeChild(script);
        reject(error);
      }
      function ready() {
        if (window.EdabalansFooter) resolve(window.EdabalansFooter);
        else failed(new Error('Не удалось загрузить общий подвал'));
      }
      script.addEventListener('load', ready, {once: true});
      script.addEventListener('error', failed, {once: true});
      if (!existing) {
        script.id = 'edabalans-footer-renderer';
        script.src = APP_HOST + '/site-footer.js';
        document.head.appendChild(script);
      }
    });
    return footerRendererPromise;
  }

  var discussionSettingsScript;

  function loadDiscussionSettingsAssets() {
    var style = loadStylesheet('/assets/masterclass-discussion.css?v=20261205-account-cards');
    if (!window.EdabalansMasterclassDiscussion && !discussionSettingsScript) {
      discussionSettingsScript = new Promise(function (resolve, reject) {
        var script = document.createElement('script');
        function failed() {
          script.remove();
          reject(new Error('Не удалось загрузить настройки уведомлений'));
        }
        script.src = APP_HOST + '/assets/masterclass-discussion.js?v=20261208-settings';
        script.onload = function () {
          if (window.EdabalansMasterclassDiscussion) resolve();
          else failed();
        };
        script.onerror = failed;
        document.head.appendChild(script);
      }).catch(function (error) {
        discussionSettingsScript = null;
        throw error;
      });
    }
    return Promise.all([style, discussionSettingsScript]).then(function () {
      return window.EdabalansMasterclassDiscussion;
    });
  }

  var courseFooterApps = 'masterclass-course,calories-course,recipes-course'.split(',');
  var inlineFooterApps = 'dqs,strength,metabolism,recipes'.split(',');
  var accountChildSelector = courseFooterApps.concat(inlineFooterApps, ['masterclass-offers'])
    .map(function (app) { return '[data-edabalans-app="' + app + '"]'; }).join(',');

  function legalFooterPlacement(mount) {
    var appMount = mount;
    var app = mount.getAttribute('data-edabalans-app');
    if (app === 'account') {
      appMount = mount.querySelector('#account-app > .account-course:is(' + accountChildSelector + ')') || mount;
      app = appMount.getAttribute('data-edabalans-app');
    }
    if (inlineFooterApps.includes(app) && !appMount.hasAttribute('data-edabalans-admin-user')) {
      var journal = app === 'strength' && appMount.querySelector(
        '#strength-app .st-journal-canvas > [data-axis]'
      );
      return {host: journal || appMount, mode: 'private-app-inline'};
    }
    if (courseFooterApps.includes(app)) {
      return {host: appMount.querySelector(':scope > .main') || appMount, mode: 'private-two-line'};
    }
    return {host: appMount, mode: app === 'account' || app === 'masterclass-offers' ? 'private-two-line' : 'private'};
  }

  function ensureLegalFooter(mount) {
    if (window.Telegram?.WebApp?.initData || window.WebApp?.initData || mount.closest('#max-app-root')) return;
    if (mount.hasAttribute('data-edabalans-footer-owner')) return;
    if (mount.parentElement && mount.parentElement.closest('[data-edabalans-footer-owner]')) return;
    mount.setAttribute('data-edabalans-footer-owner', 'true');
    var footer = document.createElement('div');
    footer.setAttribute('data-edabalans-footer', 'private');
    var footerLoadRetries = 0;
    function append() {
      if (!mount.isConnected) return;
      var placement = legalFooterPlacement(mount);
      if (footer.parentElement !== placement.host) placement.host.appendChild(footer);
      ensureFooterRenderer()
        .then(function (renderer) {
          if (mount.isConnected && footer.isConnected) renderer.mount(footer, legalFooterPlacement(mount).mode);
        })
        .catch(function () {
          if (footerLoadRetries >= 1) return;
          footerLoadRetries += 1;
          setTimeout(append, 300);
        });
    }
    append();
    new MutationObserver(append).observe(mount, {childList: true, subtree: true});
  }

  function executeScripts(doc) {
    var scripts = doc.querySelectorAll('script');
    return Array.prototype.reduce.call(scripts, function (promise, source) {
      return promise.then(function () {
        return new Promise(function (resolve, reject) {
          var script = document.createElement('script');
          if (source.getAttribute('src')) {
            var sourcePath = source.getAttribute('src');
            script.src = sourcePath.charAt(0) === '/' ? APP_HOST + sourcePath : sourcePath;
            script.onload = resolve;
            script.onerror = reject;
          } else {
            script.text = source.textContent;
          }
          document.body.appendChild(script);
          if (!source.getAttribute('src')) resolve();
        });
      });
    }, Promise.resolve());
  }

  function jsonRequest(url, options) {
    return fetch(url, options).then(function (response) {
      return response.json().then(function (payload) {
        if (!response.ok) {
          var error = new Error(payload.detail || payload.error || 'Не удалось выполнить запрос');
          error.status = response.status;
          throw error;
        }
        return payload;
      });
    });
  }

  function dqsLegalGate(mount) {
    var identity = window.EdabalansIdentity || {};
    var email = normalizeEmail(identity.email);
    if (!validEmail(email)) return Promise.resolve();
    return fetch(APP_HOST + '/api/apps/dqs/access?email=' + encodeURIComponent(email))
      .then(function (response) {
        return response.json().then(function (payload) {
          // The DQS fragment owns its existing login/access error flow. The
          // preflight only replaces the app when entitlement was confirmed.
          return response.ok ? payload : null;
        });
      })
      .then(function (status) {
        if (!status) return;
        var legal = status.legal;
        if (!legal || !legal.required) return;
        finishLoading(mount);
        return new Promise(function (resolve, reject) {
          var documents = legal.documents || [];
          var cards = documents.map(function (item) {
            var policy = item.code === 'personal_data_consent'
              ? ' · <a href="' + escapeHtml((APP_HOST === location.origin ? '' : APP_HOST) + '/legal/privacy') + '" target="_blank" rel="noopener">Политика обработки данных ↗</a>'
              : '';
            return '<label class="edabalans-dqs-legal-card">' +
              '<input type="checkbox" data-edabalans-dqs-legal="' + escapeHtml(item.code) + '"' + (item.accepted ? ' checked disabled' : '') + '>' +
              '<span><strong>' + escapeHtml(item.title) + '</strong>' +
              '<span>' + escapeHtml(item.summary) + '</span>' +
              '<a href="' + escapeHtml(APP_HOST + item.url) + '" target="_blank" rel="noopener">Читать полностью ↗</a>' + policy + '</span></label>';
          }).join('');
          mount.innerHTML = '<style>' +
            '.edabalans-dqs-legal-shell{box-sizing:border-box;min-height:70vh;display:grid;place-items:center;padding:32px 18px;background:#f5f0e7;color:#25241f;font:16px/1.5 var(--ed-font-body, Manrope, Arial, sans-serif)}' +
            '.edabalans-dqs-legal-window{box-sizing:border-box;width:min(760px,100%);padding:28px;border:1px solid #e3a38f;border-radius:24px;background:#fffdf8;box-shadow:0 18px 50px rgba(80,53,27,.12)}' +
            '.edabalans-dqs-legal-window>p{margin:12px 0 22px;color:#684c43}' +
            '.edabalans-dqs-legal-list{display:grid;gap:12px}' +
            '.edabalans-dqs-legal-card{box-sizing:border-box;display:grid;grid-template-columns:26px 1fr;gap:12px;padding:18px;border:1px solid #ead4ca;border-radius:16px;background:#fff}' +
            '.edabalans-dqs-legal-card input{width:22px;height:22px;margin:2px 0 0;accent-color:#dc6748}' +
            '.edabalans-dqs-legal-card strong,.edabalans-dqs-legal-card span>span{display:block}' +
            '.edabalans-dqs-legal-card span>span{margin-top:6px;color:#716e67;font-size:15px}' +
            '.edabalans-dqs-legal-card a{display:inline-block;margin-top:10px;color:#94412d;font-size:14px;font-weight:800}' +
            '.edabalans-dqs-legal-action{width:100%;margin-top:18px;padding:14px 20px;border:0;border-radius:14px;background:#25241f;color:#fff;font-size:16px;font-weight:850;cursor:pointer}' +
            '.edabalans-dqs-legal-action:disabled{background:#d8d1c7;color:#817b73;cursor:default}' +
            '.edabalans-dqs-legal-error{min-height:21px;margin:10px 0 0;color:#9b3725;text-align:center;font-size:14px}' +
            '@media(max-width:600px){.edabalans-dqs-legal-shell{padding:14px}.edabalans-dqs-legal-window{padding:21px 16px}}' +
            '</style><section class="edabalans-dqs-legal-shell"><div class="edabalans-dqs-legal-window" role="dialog" aria-modal="true" aria-label="Подтверждение документов">' +
            '<p>Чтобы пользоваться личным кабинетом, прочитайте дисклеймер и политику обработки персональных данных.</p>' +
            '<div class="edabalans-dqs-legal-list">' + cards + '</div>' +
            '<button class="edabalans-dqs-legal-action" type="button" disabled>Принять и продолжить</button>' +
            '<p class="edabalans-dqs-legal-error" aria-live="polite"></p></div></section>';
          if (mount.getAttribute('data-edabalans-inline') !== 'true') ensureLegalFooter(mount);
          var boxes = Array.prototype.slice.call(mount.querySelectorAll('[data-edabalans-dqs-legal]'));
          var button = mount.querySelector('.edabalans-dqs-legal-action');
          var error = mount.querySelector('.edabalans-dqs-legal-error');
          function update() {
            button.disabled = !boxes.length || !boxes.every(function (box) { return box.checked; });
          }
          boxes.forEach(function (box) { box.addEventListener('change', update); });
          update();
          button.addEventListener('click', function () {
            button.disabled = true;
            error.textContent = 'Сохраняю подтверждение…';
            jsonRequest(APP_HOST + '/api/account/legal-acceptances', {
              method: 'POST',
              headers: {'Content-Type': 'application/json'},
              body: JSON.stringify({
                email: email,
                document_codes: documents.map(function (item) { return item.code; })
              })
            }).then(function (account) {
              if (account.legal && account.legal.required) {
                throw new Error('Подтверждение не сохранилось. Попробуйте ещё раз.');
              }
              resolve();
            }).catch(function (failure) {
              error.textContent = String(failure.message || failure);
              update();
            });
          });
        });
      });
  }

  var managerContextRequest;
  function managerContext() {
    if (!managerContextRequest) {
      var query = new URLSearchParams(location.search).get('app_user');
      var controller = new AbortController(), timer = setTimeout(function () { controller.abort(); }, 15000);
      managerContextRequest = jsonRequest(APP_HOST + '/api/apps/manager/context' + (query ? '?app_user=' + encodeURIComponent(query) : ''), {credentials: 'include', cache: 'no-store', signal: controller.signal})
        .catch(function (error) { managerContextRequest = null; if (error.name === 'AbortError') throw new Error('Проверка выбора клиента заняла слишком много времени. Повторите загрузку.'); if (error.status === 401) error.managerLoginRequired = true; throw error; })
        .finally(function () { clearTimeout(timer); });
    }
    return managerContextRequest;
  }

  function load(mount) {
    ensureAppShellStylesheet();
    var app = String(mount.getAttribute('data-edabalans-app') || '').toLowerCase();
    if (app === 'metabolism-old') {
      app = 'metabolism';
      mount.setAttribute('data-edabalans-app', app);
    }
    var adminUser = String(mount.getAttribute('data-edabalans-admin-user') || '');
    var supportsClientPicker = ['strength', 'dqs', 'metabolism', 'recipes'].indexOf(app) >= 0 && !adminUser;
    var pageParams = new URLSearchParams(location.search);
    var managerEntry = supportsClientPicker && ['strength', 'dqs', 'metabolism'].includes(app) && pageParams.get('app_manager') === '1';
    var nativeManager = supportsClientPicker && Boolean(pageParams.get('app_user'));
    var navigationContext;
    function attachClientPicker(surface, required) {
      if (!supportsClientPicker) return;
      var contextRequest = mount.edabalansManagerContext ? Promise.resolve(mount.edabalansManagerContext) : managerContext();
      return contextRequest.catch(function (error) {
        if (required) throw error;
        console.warn('Выбор клиента:', error.message);
        return {};
      }).then(function (context) {
        if (surface.isConnected) return import(APP_HOST + '/assets/app-client-picker.mjs?v=20261216-dismiss-first').then(function (picker) {
          if (!surface.isConnected) return;
          if (context.can_manage) {
            picker.mount(surface, app, context, APP_HOST);
            surface.dispatchEvent(new Event('edabalans:client-picker-mounted'));
          }
          else if (navigationContext) picker.mountPublicAppNavigation(surface, app, navigationContext, APP_HOST);
        });
      }).catch(function (error) { if (required) throw error; console.warn('Выбор клиента:', error.message); });
    }
    var placement = String(mount.getAttribute('data-edabalans-placement') || '');
    var placementToken = String(mount.getAttribute('data-edabalans-placement-token') || '');
    var accountOffer = mount.getAttribute('data-edabalans-account-offer') === 'true';
    var publicMasterclass = mount.getAttribute('data-edabalans-public-masterclass') === 'true';
    var focusProductCode = String(mount.getAttribute('data-edabalans-focus-product') || '');
    var accountUrl = String(
      mount.getAttribute('data-edabalans-account-url') ||
      (location.hostname === 'app.edabalans.ru' ? PUBLIC_ACCOUNT_URL : '/lk')
    );
    if (accountViewUser) { var scopedAccountUrl = new URL(accountUrl, APP_HOST); scopedAccountUrl.searchParams.set('account_user', accountViewUser); accountUrl = scopedAccountUrl.href; }
    var purchaseReturnUrl = String(mount.getAttribute('data-edabalans-purchase-return-url') || '');
    var linkToken = String(mount.getAttribute('data-edabalans-link-token') || new URLSearchParams(location.search).get('access_token') || '');
    if (!roots[app]) {
      mount.textContent = 'Неизвестное приложение: ' + app;
      return Promise.resolve();
    }
    beginLoading(mount, 'Загрузка страницы');
    readyRequests.delete(mount);
    function showManagerEntry(detail) {
      finishLoading(mount);
      mount.innerHTML = '<section class="standalone-loading"><div><p data-manager-message></p></div></section>';
      var content = mount.querySelector('[data-manager-message]');
      content.textContent = !detail ? 'Выберите клиента.' : detail.has_access ? 'У клиента есть доступ. Начальное состояние появится после явного открытия.' : 'У клиента пока нет данных и действующего доступа.';
      if (detail && detail.has_access) {
        var open = document.createElement('button');
        open.type = 'button'; open.className = 'ed-loading-retry'; open.textContent = 'Открыть приложение';
        content.after(open);
        open.onclick = function () {
          open.disabled = true;
          jsonRequest(APP_HOST + '/admin/api/apps/' + app + '/users/' + encodeURIComponent(adminUser) + '/open', {method:'POST', credentials:'include'}).then(function () { location.reload(); }).catch(function (error) { content.textContent = error.message; open.disabled = false; });
        };
      }
      return attachClientPicker(mount, true).then(function () {
        if (!detail) mount.querySelector('.ed-client-button')?.click();
        return false;
      });
    }
    var preflight = nativeManager || managerEntry ? managerContext().then(function (context) {
      if (!context.can_manage || (nativeManager && !context.selected)) {
        var error = new Error('Выбор клиента доступен только владельцу приложения');
        error.managerLoginRequired = !context.can_manage;
        throw error;
      }
      if (managerEntry && !context.selected) return showManagerEntry(null);
      adminUser = context.selected.user_id;
      if (managerEntry) return jsonRequest(APP_HOST + '/admin/api/apps/' + app + '/users/' + encodeURIComponent(adminUser), {credentials:'include', cache:'no-store'}).then(function (detail) {
        if (!detail.has_state) return showManagerEntry(detail);
      });
    }) : app === 'dqs' && !adminUser ? dqsLegalGate(mount) : Promise.resolve();
    return preflight.then(function (shouldLoad) {
      if (shouldLoad === false) return null;
      beginLoading(mount, 'Загрузка страницы');
      return appHtml(app);
      })
      .then(function (html) {
        if (html === null) return;
        window.EdabalansAppHost = APP_HOST;
        window.EdabalansAppContext = adminUser
          ? {mode: 'admin', targetUserId: adminUser, app: app, placement: placement, placementToken: placementToken, accountUrl: accountUrl, purchaseReturnUrl: purchaseReturnUrl, linkToken: linkToken, accountOffer: accountOffer, publicMasterclass: publicMasterclass, focusProductCode: focusProductCode}
          : {mode: 'user', app: app, placement: placement, placementToken: placementToken, accountUrl: accountUrl, purchaseReturnUrl: purchaseReturnUrl, linkToken: linkToken, accountOffer: accountOffer, publicMasterclass: publicMasterclass, focusProductCode: focusProductCode};
        window.EdabalansAppContext.nativeManager = Boolean(nativeManager);
        navigationContext = window.EdabalansAppContext;
        navigationContext.externalAdminToolbar = mount.hasAttribute('data-edabalans-external-admin-toolbar');
        if (app === 'metabolism' && adminUser && mount.hasAttribute('data-diary-metabolism')) {
          window.EdabalansAppContext.previewEmptyMetabolism = true;
        }
        var doc = new DOMParser().parseFromString(html, 'text/html');
        var iconDefinitionsId = "ed-app-icon-definitions-" + app;
        var iconDefinitions = doc.getElementById(iconDefinitionsId);
        if (iconDefinitions && !document.getElementById(iconDefinitionsId)) {
          document.body.prepend(document.importNode(iconDefinitions, true));
        }
        var sourceRoot = doc.getElementById(roots[app]);
        mount.id = roots[app];
        mount.classList.toggle('course-shell', Boolean(sourceRoot && sourceRoot.classList.contains('course-shell')));
        mount.innerHTML = sourceRoot ? sourceRoot.innerHTML : '';
        Array.prototype.forEach.call(doc.querySelectorAll('style'), function (style) {
          var key = 'edabalans-style-' + app;
          if (!document.getElementById(key)) {
            var copy = document.createElement('style');
            copy.id = key;
            copy.textContent = style.textContent;
            document.head.appendChild(copy);
          }
        });
        if (mount.getAttribute('data-edabalans-inline') !== 'true') {
          ensureLegalFooter(mount);
        }
        // App-owned shared styles must also be mounted when HTML is embedded in /lk.
        return prepareAppAssets(doc).then(function () { return executeScripts(doc); }).then(function () {
          return readyRequests.get(mount);
        }).then(function () {
          finishLoading(mount);
          if (['account','strength','dqs','metabolism','recipes'].indexOf(app) >= 0 && !adminUser && !accountViewUser && !mount.querySelector('.ed-app-maintenance')) {
            // Successful mounting is a real opening; HTML prefetch and managed previews are not.
            fetch(APP_HOST + '/api/apps/activity', {method:'POST', credentials:'include',
              headers:{'Content-Type':'application/json'}, body:JSON.stringify({app_code:app})}).catch(function () {});
          }
          attachClientPicker(mount);
        });
      })
      .catch(function (error) {
        failLoading(mount, error, function () { if (nativeManager || managerEntry) managerContextRequest = null; load(mount); });
        var failed = loadingScreens.get(mount);
        var overlay = failed && failed.shared.overlay;
        if (overlay) {
          if (managerEntry && error.managerLoginRequired) {
            var login = document.createElement('a');
            login.className = 'ed-loading-retry'; login.textContent = 'Войти в админку';
            login.href = '/admin?next=' + encodeURIComponent(location.pathname + location.search);
            overlay.firstElementChild.appendChild(login);
          }
          attachClientPicker(overlay.firstElementChild);
        }
      });
  }

  window.addEventListener?.("pageshow", function (event) {
    if (event.persisted && document.querySelector("[data-edabalans-app]")) location.reload();
  });

  function start(mounts) {
    mounts.forEach(load);
  }

  var standaloneBridgeReady = false;
  function boot() {
    var initialMount = document.querySelector('[data-edabalans-app]:not([data-edabalans-manual="true"])');
    if (initialMount) beginLoading(initialMount, 'Проверка авторизации');
    if (window.EdabalansStandaloneBridge && !standaloneBridgeReady) {
      return window.EdabalansStandaloneBridge.then(function (ready) {
        standaloneBridgeReady = ready;
        if (ready) return boot();
        var mount = document.querySelector('[data-edabalans-app]');
        if (mount && mount.hasAttribute('data-edabalans-maintenance')) return load(mount);
        if (mount) failLoading(mount, new Error('Не удалось загрузить вход через мессенджер. Проверьте соединение и повторите.'), function () { location.reload(); });
      });
    }
    var mounts = Array.prototype.slice.call(document.querySelectorAll('[data-edabalans-app]'))
      .filter(function (mount) { return mount.getAttribute('data-edabalans-manual') !== 'true'; });
    if (!mounts.length) return;
    beginLoading(mounts[0], 'Проверка авторизации');
    if (location.origin !== APP_HOST) {
      redirectToAccountLogin();
      return;
    }
    var appCode = String(mounts[0].getAttribute('data-edabalans-app') || '').toLowerCase();
    if (appCode === 'metabolism-old') appCode = 'metabolism';
    var telegram = window.Telegram && window.Telegram.WebApp;
    var hasTelegramInitData = Boolean(telegram && telegram.initData);
    var max = window.WebApp;
    var hasMaxInitData = Boolean(max && max.initData);
    var maintenance = appCode === 'recipes' && mounts[0].hasAttribute('data-edabalans-maintenance');
    if (hasTelegramInitData) {
      telegramMiniAppSession(appCode).then(function (telegramSession) {
        if (!telegramSession || !validEmail(telegramSession.email)) {
          if (maintenance) return start(mounts);
          showStandaloneAccessError(mounts[0], 'Telegram не подключён к личному кабинету');
          return;
        }
        rememberNative(normalizeEmail(telegramSession.email));
        start(mounts);
      }).catch(function (error) {
        if (maintenance) return start(mounts);
        showStandaloneAccessError(mounts[0], error.message || String(error));
      });
      return;
    }
    if (hasMaxInitData) {
      maxMiniAppSession(appCode).then(function (maxSession) {
        if (!maxSession || !validEmail(maxSession.email)) {
          if (maintenance) return start(mounts);
          showStandaloneAccessError(mounts[0], 'MAX не подключён к личному кабинету');
          return;
        }
        rememberNative(normalizeEmail(maxSession.email));
        start(mounts);
      }).catch(function (error) {
        if (maintenance) return start(mounts);
        showStandaloneAccessError(mounts[0], error.message || String(error));
      });
      return;
    }
    if (maintenance) return start(mounts);
    nativeSession().then(function (session) {
        if (!session.authenticated || !validEmail(session.email)) {
          redirectToAccountLogin();
          return;
        }
        rememberNative(normalizeEmail(session.email));
        start(mounts);
      }).catch(function (error) { failLoading(mounts[0], error, boot); });
  }

  window.EdabalansEmbed = {load: load, boot: boot, prefetch: prefetchAppHtml, beginLoading: beginLoading, finishLoading: finishLoading, failLoading: failLoading, loadingHtml: loadingHtml, waitUntilReady: waitUntilReady, ensureFooterRenderer: ensureFooterRenderer, loadDiscussionSettingsAssets: loadDiscussionSettingsAssets};

  if (!loaderOnly) {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
    else boot();
  }
}());
