const appEmoji = {strength:'💪',dqs:'🥑',metabolism:'🔥',recipes:'🍲'};
const switchIconHref = name => {
  const local = 'app-ui-' + name;
  return document.getElementById(local) ? '#' + local : '/assets/ui-icons/lucide.svg#' + name;
};
const switchIcon = (name, className) => `<span class="${className}" aria-hidden="true"><svg viewBox="0 0 24 24">${name === 'chevron-down' ? '<path d="m6 9 6 6 6-6"/>' : `<use href="${switchIconHref(name)}"></use>`}</svg></span>`;
const supported = new Set(['account', 'strength', 'dqs', 'metabolism', 'recipes']);
const appPaths = {account:'/lk', strength: '/training', dqs: '/dqs', metabolism: '/metabolism', recipes: '/recipes'};
const appLabels = {account:'Личный кабинет', strength:'Силовые', dqs:'DQS', metabolism:'Авторский калькулятор метаболизма', recipes:'Рецепты'};
const productHeaders = new Set(['strength','dqs','metabolism','recipes']);
const catalogProducts = {strength:'training', dqs:'masterclass', recipes:'recipes', metabolism:'calories'};

export function applicationIcon(code) {
  const emoji = appEmoji[code];
  if (emoji) return `<span class="ed-switch-icon ed-switch-emoji" aria-hidden="true">${emoji}</span>`;
  return switchIcon(code === 'account' ? 'user-round' : 'layout-grid','ed-switch-icon');
}

export function positionClientPopup(dialog, button) {
  const rect = button.getBoundingClientRect();
  dialog.style.setProperty('--picker-left', Math.max(12, Math.min(rect.left, document.documentElement.clientWidth - dialog.offsetWidth - 12)) + 'px');
  dialog.style.setProperty('--picker-top', Math.max(12, Math.min(rect.bottom + 6, innerHeight - 180)) + 'px');
}

export function bindApplicationMenu(button, app, label, createPanel) {
  installStyles();
  button.classList.add('ed-app-switch-button','ed-app-switch-trigger');
  const icon = switchIcon('user-round','ed-switch-icon');
  button.innerHTML = icon+'<span class="ed-switch-label"></span>'+switchIcon('chevron-down','ed-switch-chevron');
  button.title = button.getAttribute('aria-label') || 'Выбрать приложение';
  button.querySelector('.ed-switch-label').textContent = label || appLabels[app] || 'Дашборд клиента';
  button.removeAttribute('aria-haspopup');
  button.setAttribute('aria-expanded','false');
  let panel, observer;
  function position() {
    if (!panel) return;
    panel.style.translate = '';
    const bounds = panel.getBoundingClientRect();
    const correction = Math.max(0,12-bounds.left)-Math.max(0,bounds.right-innerWidth+12);
    if (correction) panel.style.translate = `${correction}px 0`;
  }
  const dismissBeforeAction = app === 'strength';
  function outside(event) {
    if (button.parentElement?.contains(event.target)) return;
    if (dismissBeforeAction) {
      event.preventDefault();
      event.stopPropagation();
    }
    close();
  }
  function escape(event) { if (event.key === 'Escape') { event.preventDefault(); close(); button.focus(); } }
  function close() {
    if (!panel) return;
    const returnFocus = panel.contains(document.activeElement);
    observer?.disconnect();
    window.removeEventListener('resize',position);
    panel.remove();
    panel = null;
    button.setAttribute('aria-expanded','false');
    if (returnFocus) button.focus({preventScroll:true});
    document.removeEventListener('click',outside,dismissBeforeAction);
    document.removeEventListener('keydown',escape);
  }
  button.onclick = () => {
    if (panel) { close(); return; }
    const slot = button.closest('.ed-anchored-app-switch');
    panel = createPanel(close);
    panel.classList.add('ed-app-switch-inline');
    panel.querySelectorAll('[data-app-menu-icon]').forEach(link =>
      link.insertAdjacentHTML('afterbegin',applicationIcon(link.dataset.appMenuIcon)));
    slot.append(panel);
    button.setAttribute('aria-expanded','true');
    position();
    observer = new ResizeObserver(position);
    observer.observe(panel);
    window.addEventListener('resize',position);
    document.addEventListener('click',outside,dismissBeforeAction);
    document.addEventListener('keydown',escape);
  };
  return close;
}

function addApplicationLink(nav, app, code, label, href) {
  const link = document.createElement('a');
  link.href = href;
  link.textContent = label;
  link.dataset.appMenuIcon = code;
  if (code === app) link.setAttribute('aria-current','page');
  nav.append(link);
  return link;
}

function appMenuSlot(app, createPanel, product = false) {
  const button = document.createElement('button');
  button.type = 'button';
  button.setAttribute('aria-label','Выбрать приложение');
  if (product) button.classList.add('ed-product-switch-trigger');
  const slot = document.createElement('div');
  slot.className = 'ed-anchored-app-switch' + (product ? ' ed-product-switch' : '');
  slot.append(button);
  const close = bindApplicationMenu(button,app,(app==='dqs'?'Diet Quality Score':app==='metabolism'?'Метаболизм':appLabels[app]) || 'Дашборд',createPanel);
  return {slot,close};
}

function productAccountLink(root) {
  return root.querySelector('[data-ed-app-navigation]');
}

export function mountPublicAppNavigation(root, app, context, host) {
  if (!productHeaders.has(app) || root.dataset.publicAppNavigation) return;
  root.dataset.publicAppNavigation = 'true';
  let slot, close, accountRequest;
  function decorate() {
    if (!root.isConnected) { close?.(); observer.disconnect(); return; }
    if (slot && !slot.isConnected) close?.();
    const anchor = productAccountLink(root);
    if (!anchor) return;
    const accountUrl = new URL(anchor.href,host);
    const userId = accountUrl.searchParams.get('account_user');
    ({slot,close} = appMenuSlot(app, closeMenu => {
      const panel = document.createElement('div');
      panel.innerHTML = '<nav aria-label="Приложения"></nav><p role="status">Загружаю приложения…</p>';
      const nav = panel.querySelector('nav'), status = panel.querySelector('[role=status]');
      addApplicationLink(nav,app,'account',appLabels.account,accountUrl.href);
      nav.addEventListener('click', event => {
        const link = event.target.closest('a');
        if (!link) return;
        if (link.hasAttribute('aria-current')) { event.preventDefault(); closeMenu(); }
        else if (context.canSwitchClient?.() === false) {
          event.preventDefault();
          status.textContent = 'Сначала сохраните текущие изменения или дождитесь сохранения.';
        }
      });
      async function load() {
        try {
          accountRequest ||= fetch(host + '/api/account-auth/account', {
            credentials:'include',cache:'no-store', headers:userId ? {'X-Edabalans-Account-User':userId} : {},
          }).then(async response => {
            if (!response.ok) throw new Error('account unavailable');
            const account = await response.json();
            if (!Array.isArray(account.applications)) throw new Error('applications unavailable');
            return account.applications;
          }).catch(error => { accountRequest = undefined; throw error; });
          const items = await accountRequest;
          if (!panel.isConnected) return;
          for (const item of items) {
            if (!productHeaders.has(item.code) && item.code !== 'recipes') continue;
            const product = catalogProducts[item.code];
            const href = new URL(item.app === item.code || !product ? appPaths[item.code] : '/lk?product=' + product,host);
            if (userId) href.searchParams.set('account_user',userId);
            const label = item.code === 'strength' ? 'Силовые тренировки' : item.title || appLabels[item.code];
            const destination = href.origin === location.origin ? href.pathname + href.search : href.href;
            const link = addApplicationLink(nav,app,item.code,label,destination);
            link.insertAdjacentHTML('afterbegin',applicationIcon(item.code));
          }
          status.textContent = '';
        } catch {
          if (!panel.isConnected) return;
          status.textContent = 'Не удалось загрузить приложения. ';
          const retry = document.createElement('button');
          retry.type = 'button'; retry.textContent = 'Повторить';
          retry.onclick = () => { retry.disabled = true; load(); };
          status.append(retry);
        }
      }
      load();
      return panel;
    },true));
    anchor.replaceWith(slot);
  }
  const observer = new MutationObserver(decorate);
  observer.observe(root, {childList:true,subtree:true});
  decorate();
}

const pickerDate = new Intl.DateTimeFormat('ru-RU',{day:'numeric',month:'short',year:'numeric',timeZone:'Europe/Moscow'});
function clientDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '' : pickerDate.format(date).replace(/\sг\.?$/u,'');
}

function installStyles() {
  if (!document.getElementById('app-client-picker-style')) {
    // An open admin tab can load the new picker while retaining the previous shared CSS.
    if (!getComputedStyle(document.documentElement).getPropertyValue('--ed-favorite-fill')) {
      const sharedStyle = document.createElement('link');
      sharedStyle.rel = 'stylesheet';
      sharedStyle.href = new URL('site-typography.css?v=20261211-favorite-stars', import.meta.url).href;
      if (![...document.querySelectorAll('link[rel="stylesheet"]')].some(link => link.href === sharedStyle.href)) {
        document.head.append(sharedStyle);
      }
    }
    const style = document.createElement('style');
    style.id = 'app-client-picker-style';
    style.textContent = `
      .ed-client-button{display:inline-flex;align-items:center;gap:5px;max-width:100%;min-height:34px;padding:4px 8px;border:1px solid var(--ed-work-border,#b9dff3);border-radius:8px;background:#fff;color:var(--ed-work-action,#0879b3);font:650 13px/1.25 var(--ed-font-body,Manrope,sans-serif);cursor:pointer;text-align:left}
      .ed-client-button span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}.ed-client-button:after{content:'';flex:none;width:20px;height:20px;margin-inline-start:auto;border-radius:6px;background:var(--ed-work-soft,#edf8ff) url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%230879b3' stroke-width='1.75' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E") center/16px no-repeat}
      .ed-client-button:focus-visible,.ed-client-popup :focus-visible{outline:2px solid var(--ed-work-action,#0879b3);outline-offset:2px}
      .admin-product-toolbar>.ed-anchored-app-switch{order:-1}
      .admin-product-toolbar:has(.ed-app-switch-inline){z-index:1200}
      .ed-app-switch-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:0 0 8px;padding:8px;border:1px solid #dce9f1;border-radius:12px;background:#fff}
      .ed-app-switch-bar .ed-client-button{min-width:0;max-width:60%}
      .ed-app-switch-bar > .ed-anchored-app-switch{max-width:48%}
      .ed-app-switch-bar > .account-session{min-width:0}
      .ed-app-switch-bar > .account-session [data-account-profile]{max-width:100%}
      .ed-app-switch-button{flex:none;min-height:32px;margin-left:auto;padding:3px 8px;border:1px solid var(--ed-work-border,#b9dff3);border-radius:8px;background:#fff;color:var(--ed-work-action,#0879b3);font:inherit;cursor:pointer}
      #strength-app .ed-app-switch-button{font-size:12px}
      @media(max-width:700px){
        #strength-app .st-top:has(>.ed-app-switch-button){flex-wrap:wrap}
        #strength-app .st-top:has(>.ed-app-switch-button)>.st-top-email{flex:1 1 50%}
        #strength-app .ed-app-switch-button{order:1;font-size:11px;margin-left:auto}
      }
      .ed-client-popup{box-sizing:border-box;position:fixed;inset:var(--picker-top,12px) auto auto var(--picker-left,12px);margin:0;padding:12px;width:min(560px,calc(100vw - 24px));max-height:calc(100dvh - var(--picker-top,12px) - 12px);overflow:hidden;overscroll-behavior:contain;border:1px solid var(--ed-work-border,#b9dff3);border-radius:16px;background:#fff;color:#17172b;box-shadow:0 10px 35px #17172b22;font:14px/1.4 var(--ed-font-body,Manrope,Arial,sans-serif)}
      html:root:has(.ed-client-button){scrollbar-gutter:stable}
      .ed-client-popup[open]{display:flex;flex-direction:column;gap:8px}
      .ed-client-popup::backdrop{background:transparent}
      .ed-client-popup header{display:flex;align-items:center;gap:6px}
      .ed-client-popup header strong{margin-inline-end:auto}
      .ed-client-popup :is(button,input){font:inherit}
      .ed-client-popup button{cursor:pointer}
      .ed-client-popup :is(.ed-client-own,.ed-client-more,[data-client-close],.ed-client-search button){min-height:40px;padding:4px 8px;border:1px solid var(--ed-work-border,#b9dff3);border-radius:8px;background:#fff;color:var(--ed-work-action,#0879b3)}
      .ed-client-popup [data-client-close]{flex:none;width:40px}
      .ed-client-popup button:not(.ed-favorite-star):is(:hover,[aria-pressed=true],[aria-current=true]){background:var(--ed-work-soft,#edf8ff)}
      .ed-client-popup input{box-sizing:border-box;width:100%;min-width:0;min-height:40px;padding:8px;border:1px solid var(--ed-work-border,#b9dff3);border-radius:8px}
      .ed-client-search{display:grid;grid-template-columns:minmax(0,1fr) 40px 40px;gap:6px}
      .ed-client-popup svg{display:block;width:20px;height:20px;margin:auto;fill:none;stroke:currentColor;stroke-width:1.75;stroke-linecap:round;stroke-linejoin:round}
      .ed-client-list{overflow:auto;min-height:0;overscroll-behavior:contain}
      .ed-client-item{display:grid;grid-template-columns:minmax(0,1fr) repeat(2,48px);align-items:center;border-bottom:1px solid #efeff5}
      .ed-client-row{width:100%;min-width:0;min-height:56px;padding:8px;text-align:left;border:0;border-radius:8px;background:#fff;color:#17172b}
      .ed-client-identity{display:flex;align-items:baseline;gap:6px;min-width:0;white-space:nowrap}
      .ed-client-identity strong{max-width:48%}
      .ed-client-identity :is(strong,small){min-width:0;overflow:hidden;text-overflow:ellipsis}
      .ed-client-row small,.ed-client-message,.ed-client-group{color:#62677a}
      .ed-client-row .ed-client-activity{display:block;margin-top:3px;font-size:12px;line-height:1.2}
      .ed-client-popup .ed-client-favorite{display:grid;place-items:center;min-width:48px;min-height:48px;padding:0;border:0;border-radius:8px;touch-action:manipulation}
      .ed-client-popup .ed-client-favorite[aria-pressed=false]{background:#fff}
      .ed-client-group{display:grid;grid-template-columns:minmax(0,1fr) repeat(2,48px);align-items:end;margin:4px 0;font-size:12px;font-weight:700}
      .ed-client-group span:not(:first-child){text-align:center}
      .ed-client-message{margin:0;font-size:13px;overflow-wrap:anywhere}
      .ed-client-message:empty{display:none}
      .ed-client-logout{align-self:flex-end}
      @media(max-width:700px){
        .ed-client-popup{inset:0;width:100dvw;max-width:none;max-height:100dvh;padding:max(12px,env(safe-area-inset-top)) 12px max(12px,env(safe-area-inset-bottom));border-radius:0}
        .ed-client-popup[open]{height:100dvh}
        .ed-client-popup::backdrop{background:#17314930}
        .ed-client-popup input{font-size:16px}
        .ed-client-list{flex:1}
        .ed-client-identity{flex-direction:column;align-items:flex-start;gap:2px}
        .ed-client-identity :is(strong,small){max-width:100%}
      }
      .ed-anchored-app-switch{position:relative;min-width:0}
      .ed-app-switch-trigger{display:flex;max-width:100%;align-items:center;gap:5px;margin:0;padding:4px 7px;min-height:36px;font-weight:700}
      .ed-switch-label{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}
      .ed-switch-icon,.ed-switch-chevron{display:grid;place-items:center;flex:none;width:20px;height:20px}
      .ed-switch-emoji{font:15px/1 "Segoe UI Emoji","Apple Color Emoji","Noto Color Emoji",sans-serif}
      .ed-switch-chevron{margin-inline-start:auto;border-radius:6px;background:var(--ed-work-soft,#edf8ff)}
      .ed-switch-icon svg,.ed-switch-chevron svg{display:block;width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.75;stroke-linecap:round;stroke-linejoin:round}
      .ed-product-switch{min-width:max-content}
      .ed-product-client-row{display:flex;align-items:center;gap:6px;min-width:0;margin:0 0 4px}
      .ed-product-client-row .ed-client-button{width:100%;max-width:100%;justify-content:space-between;color:var(--ed-work-action,#0879b3)}
      :is(#dqs-app,#metabolism-app,#strength-app) {--ed-app-tool-size:36px;--ed-app-tool-icon:20px}
      .ed-product-switch-trigger{justify-content:center;height:var(--ed-app-tool-size,36px);min-height:var(--ed-app-tool-size,36px)}
      .ed-product-switch-trigger :is(.ed-switch-icon,.ed-switch-chevron) svg{width:var(--ed-app-tool-icon,20px);height:var(--ed-app-tool-icon,20px)}
      @media(max-width:700px){:is(#dqs-app,#metabolism-app,#strength-app){--ed-app-tool-size:32px;--ed-app-tool-icon:18px}}
      @media(max-width:370px){:is(#dqs-app,#metabolism-app,#strength-app){--ed-app-tool-size:28px;--ed-app-tool-icon:16px}}
      @media(max-width:700px){
        .ed-product-switch-trigger .ed-switch-label{display:none}
        .ed-product-switch-trigger{height:var(--ed-app-tool-size,34px);min-height:var(--ed-app-tool-size,34px);min-width:48px;gap:3px;padding-inline:4px}
        .ed-product-switch-trigger :is(.ed-switch-icon,.ed-switch-chevron){width:17px}
        .ed-product-switch-trigger{min-width:calc(2 * var(--ed-app-tool-size,34px));justify-content:space-between}
        .ed-product-client-row .ed-client-button{min-height:28px}
      }
      .ed-app-switch-trigger[aria-expanded="true"] .ed-switch-chevron svg{transform:rotate(180deg)}
      #strength-app .ed-strength-app-switch .ed-app-switch-trigger{min-width:0;font:700 13px/1.25 var(--ed-font-body,Manrope,Arial,sans-serif)}
      #strength-app[data-journal-header="desktop"] .st-session-toolbar .st-header-tools:has(>.ed-strength-app-switch>.ed-app-switch-trigger){grid-template-columns:134px}
      #strength-app[data-journal-header="mobile"] .st-top:has(>.st-header-tools>.ed-strength-app-switch){grid-template-columns:minmax(0,1fr) max-content}
      #strength-app[data-journal-header="mobile"] .st-header-tools:has(>.ed-strength-app-switch){grid-template-columns:118px;grid-auto-columns:32px}
      #strength-app[data-journal-header="mobile"] .ed-strength-app-switch :is(.ed-switch-icon,.ed-switch-chevron){width:17px}
      .ed-app-switch-inline{position:absolute;inset:calc(100% + 4px) 0 auto auto;z-index:1200;width:max-content;max-width:min(280px,calc(100vw - 24px));padding:4px;border:1px solid var(--ed-work-border,#b9dff3);border-radius:8px;background:#fff;box-shadow:0 6px 16px #173a5320;font:700 13px/1.3 var(--ed-font-body,Manrope,Arial,sans-serif)}
      .ed-app-switch-inline nav{display:grid}
      .ed-app-switch-inline a{display:grid;grid-template-columns:24px minmax(0,1fr);align-items:center;gap:6px;min-height:36px;padding:4px 8px;border-radius:6px;color:var(--ed-work-action,#0879b3);text-decoration:none}
      .ed-app-switch-inline a:is(:hover,:focus-visible,[aria-current]){background:var(--ed-work-soft,#edf8ff)}
      .ed-app-switch-inline p{margin:4px 8px;color:#273b50}
      .ed-app-switch-inline p:empty{display:none}
    `;
    document.head.append(style);
  }
}

export function mount(root, app, context, host, admin) {
  if (!root.isConnected || (!supported.has(app) && !(admin && app === 'dashboard')) || !context.can_manage || root.dataset.clientPicker) return;
  root.dataset.clientPicker = 'true';
  installStyles();
  const identity = context.selected || context.actor || {};
  const managerEntry = !admin && new URLSearchParams(location.search).get('app_manager') === '1';
  if(admin?.button){const label=admin.button.querySelector('span');const full=label?.textContent||'';const email=identity.email||full.split(' · ')[0];if(label&&email.includes('@')){label.textContent=email;admin.button.title=full;}}
  const favoriteScopes = [app, 'global'];
  const favoriteKey = 'edabalans-client-favorites:' + (context.actor?.user_id || 'admin') + ':' + app;
  const favorites = new Map(favoriteScopes.map(code => [code, new Set()]));
  const favoriteUsers = new Map();
  const pendingStars = new Set();
  let favoriteWrite = Promise.resolve();
  let favoritesLoaded = false, favoriteGeneration = 0, favoritePreload, dialogCleanup, renderActiveRows;
  const favoriteEndpoint = admin ? '/admin/api/apps/client-favorites' : '/api/apps/manager/favorites';
  const directoryEndpoint = admin ? '/admin/api/apps/client-directory' : '/api/apps/manager/users';
  let legacyFavorites = [];
  try {
    const saved = JSON.parse(localStorage.getItem(favoriteKey) || '[]');
    if (Array.isArray(saved)) legacyFavorites = saved.slice(0,100).filter(id => typeof id === 'string' && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id));
  } catch {}
  let dialog, opener;
  function destination(code, userId) {
    const url = new URL(appPaths[code], host);
    if (userId) url.searchParams.set(code === 'account' ? 'account_user' : 'app_user', userId);
    if (managerEntry && ['strength','dqs','metabolism'].includes(code)) url.searchParams.set('app_manager','1');
    return url;
  }
  let closeInlineApps;
  function bindAppNavigation(panel, close, isOpen) {
    const nav = panel.querySelector('nav'), status = panel.querySelector('[role=status]');
    const userId = context.selected?.user_id;
    function addProduct(code,label) {
      const link = addApplicationLink(nav,app,code,label,admin?.appHref ? new URL(admin.appHref(code,userId),host) : destination(code,userId));
      if (!managerEntry && userId && code !== app && ['strength','dqs','metabolism'].includes(code)) link.dataset.appCode = code;
    }
    if (admin && app === 'dashboard') addApplicationLink(nav,app,'admin','Админка',new URL('/admin',host));
    addProduct('account',appLabels.account);
    for (const [code,label] of Object.entries(appLabels)) if (code !== 'account') addProduct(code,label);
    if (context.dashboard_url) {
      const dashboard = new URL(context.dashboard_url, host);
      dashboard.searchParams.set('view', 'apps');
      if (identity.user_id) dashboard.searchParams.set('user', identity.user_id);
      if (!context.selected && identity.user_id) dashboard.searchParams.set('own', '1');
      addApplicationLink(nav,app,'dashboard','Дашборд клиента',dashboard);
    }
    let opening = false;
    nav.addEventListener('click',async event=>{
      const link=event.target.closest('a');
      if (!link) return;
      if (link.hasAttribute('aria-current') || !maySwitch()) {
        event.preventDefault();
        if (link.hasAttribute('aria-current')) close();
        else status.textContent='Сначала сохраните текущие изменения или дождитесь сохранения.';
        return;
      }
      if (opening) { event.preventDefault(); return; }
      if ((link.dataset.appCode || pendingStars.size) && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
        event.preventDefault(); opening=true;
        status.textContent='Открываю…';
        try {
          if (link.dataset.appCode) await ensureState(link.dataset.appCode,userId);
          await finishFavoriteWrites();
          if(isOpen()){
            if(maySwitch())location.assign(link.href);
            else status.textContent='Сначала сохраните текущие изменения.';
          }
        } catch(error){status.textContent=error.message;}
        finally{opening=false;}
      }
    });
  }
  function appSwitchButton(product = false) {
    return appMenuSlot(app,closeMenu => {
      closeInlineApps?.();
      const panel = document.createElement('div');
      panel.innerHTML = '<nav aria-label="Приложения"></nav><p role="status"></p>';
      bindAppNavigation(panel,closeMenu,()=>panel.isConnected);
      closeInlineApps = closeMenu;
      return panel;
    },product).slot;
  }
  function clientButton() {
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'ed-client-button';
    button.setAttribute('aria-label', 'Выбрать клиента'); button.setAttribute('aria-haspopup', 'dialog');
    const label = document.createElement('span');
    const name = identity.display_name === identity.email ? '' : identity.display_name;
    label.textContent = identity.email || name || identity.telegram_username || 'Выбрать клиента';
    button.append(label);
    button.title = [identity.email, name || identity.telegram_username].filter(Boolean).join(' · ') || label.textContent;
    button.onclick = () => open(button);
    return button;
  }
  function decorate() {
    if (!root.isConnected) { observer.disconnect(); renderActiveRows = null; dialogCleanup?.(); dialog?.remove(); closeInlineApps?.(); return; }
    if (closeInlineApps && !root.querySelector('.ed-app-switch-inline')) closeInlineApps();
    if (admin) {
      admin.button.onclick = () => open(admin.button);
      return;
    }
    if (app === 'account') {
      const button = root.querySelector('[data-account-profile]');
      if (button && !button.dataset.clientPickerBound) {
        button.dataset.clientPickerBound = 'true';
        button.setAttribute('aria-haspopup','dialog');
        button.setAttribute('aria-label','Выбрать клиента');
        button.removeAttribute('aria-expanded');
        button.onclick = () => open(button);
        const session = button.closest('.account-session');
        if (session) {
          const bar = document.createElement('div');
          bar.className = 'ed-app-switch-bar';
          session.before(bar);
          bar.append(appSwitchButton(),session);
        }
      }
      return;
    }
    if (productHeaders.has(app)) {
      for (const anchor of root.querySelectorAll('[data-ed-app-navigation]')) anchor.replaceWith(appSwitchButton(true));
      const header = root.querySelector({dqs:'.dqs-sticky',strength:'.st-top, .st-analysis-header, .st-internal-toolbar',metabolism:':scope > .top',recipes:'.recipe-shell > .recipe-heading'}[app]);
      if (header) {
        root.querySelector(':scope > .ed-app-switch-bar')?.remove();
        if (app === 'strength') {
          for (const place of root.querySelectorAll('.st-top-email')) {
            place.classList.add('ed-product-client-row');
            place.hidden = false;
            if (!place.querySelector('.ed-client-button')) place.replaceChildren(clientButton());
          }
        } else if (!header.querySelector(':scope > .ed-product-client-row')) {
          const row = document.createElement('div');
          row.className = 'ed-product-client-row';
          row.append(clientButton());
          header.prepend(row);
        }
        return;
      }
    }
    const selector = app === 'recipes' ? '.recipe-shell' : null;
    const surface = selector && root.querySelector(selector) || root;
    if (surface !== root) root.querySelector(':scope > .ed-app-switch-bar')?.remove();
    if (surface.querySelector(':scope > .ed-app-switch-bar')) return;
    const bar = document.createElement('div');
    bar.className = 'ed-app-switch-bar'; bar.append(appSwitchButton(), clientButton()); surface.prepend(bar);
  }
  async function api(path, options = {}) {
    const controller = new AbortController(), timer = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(host + path, {credentials: 'include', cache: 'no-store', ...options, signal: controller.signal});
      const data = await response.json();
      if (!response.ok || data.ok === false) throw new Error(data.detail === 'user has no active access' ? 'У клиента нет действующего доступа к этому приложению.' : typeof data.detail === 'string' ? data.detail : data.error || 'Не удалось открыть клиента');
      return data;
    } catch (error) {
      if (error.name === 'AbortError') throw new Error('Сервер не ответил. Повторите выбор клиента.');
      throw error;
    } finally { clearTimeout(timer); }
  }
  function maySwitch() {
    if (admin) return admin.maySwitch();
    const check = window.EdabalansAppContext?.canSwitchClient;
    return !check || check();
  }
  async function ensureState(code, userId) {
    const base = '/admin/api/apps/' + code + '/users/' + encodeURIComponent(userId);
    const detail = await api(base);
    if (!detail.has_state) await api(base + '/open', {method: 'POST'});
  }
  function navigate(userId) {
    if (admin) { admin.navigate(userId); return; }
    // /lk does not restore its active embedded application on reload.
    const url = new URL(appPaths[app], location.origin);
    if (app === 'account') {
      for (const key of ['layout','theme']) { const value = new URL(location.href).searchParams.get(key); if(value)url.searchParams.set(key,value); }
      if(userId && userId !== context.actor?.user_id)url.searchParams.set('account_user',userId);
    } else {
      if (userId) url.searchParams.set('app_user', userId);
      if (managerEntry && userId) url.searchParams.set('app_manager','1');
      if (app === 'strength' && new URLSearchParams(location.search).get('mobile') === '1') url.searchParams.set('mobile','1');
    }
    url.hash = '';
    location.assign(url.href);
  }
  async function finishFavoriteWrites() {
    while (pendingStars.size) await favoriteWrite;
  }
  function saveFavorite(body) {
    return api(favoriteEndpoint,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  }
  function preloadFavorites() {
    favoritePreload ||= (async () => {
      await favoriteWrite;
      const revision = favoriteGeneration;
      const snapshot = await Promise.all(favoriteScopes.map(async code => {
        let data = await api(favoriteEndpoint + '?' + new URLSearchParams({app_code:code}));
        if (code === app && legacyFavorites.length) {
          data = await saveFavorite({app_code:app,import_ids:legacyFavorites});
          legacyFavorites = [];
          try { localStorage.removeItem(favoriteKey); } catch {}
        }
        const ids = new Set(data.favorite_ids);
        const params = new URLSearchParams({app_code:app,scope:'all'});
        ids.forEach(id => params.append('favorite_ids',id));
        const rows = ids.size ? (await api(directoryEndpoint + '?' + params)).users : [];
        return {code, ids, rows:rows.filter(user => ids.has(user.user_id))};
      }));
      if (revision !== favoriteGeneration) return;
      favoriteUsers.clear();
      for (const {code,ids,rows} of snapshot) {
        favorites.set(code,ids);
        rows.forEach(user => favoriteUsers.set(user.user_id,user));
      }
      favoritesLoaded = true;
    })().finally(() => { favoritePreload = null; });
    return favoritePreload;
  }
  async function open(button) {
    dialogCleanup?.();
    dialog?.remove(); opener = button;
    dialog = document.createElement('dialog'); dialog.className = 'ed-client-popup'; dialog.setAttribute('aria-label', 'Выбрать клиента');
    dialog.dataset.app = app;
    const usedLabel = app === 'strength' ? 'Есть записи тренировок' : 'Пользовались приложением';
    dialog.innerHTML = '<header><strong>Выбрать клиента</strong><button class="ed-client-own" type="button">Мои данные</button>'+
      '<button type="button" data-client-close aria-label="Закрыть">'+switchIcon('x','ed-client-icon')+'</button></header>'+
      '<div class="ed-client-search"><input type="search" aria-label="Имя, фамилия или email" placeholder="Имя, фамилия или email" autocomplete="off">'+
      '<button type="button" data-scope="used" aria-label="'+usedLabel+'" title="'+usedLabel+'" aria-pressed="false">'+switchIcon('clipboard-list','ed-client-icon')+'</button>'+
      '<button type="button" data-scope="active" aria-label="Активные за 30 дней" title="Активные за 30 дней" aria-pressed="false">'+switchIcon('calendar-days','ed-client-icon')+'</button></div>'+
      '<p class="ed-client-message" role="status"></p><div class="ed-client-group"><span></span><span>Здесь</span><span>Везде</span></div><div class="ed-client-list"></div><button class="ed-client-more" type="button" hidden>Показать ещё</button>';
    document.body.append(dialog);
    if (admin || (!context.actor && (managerEntry || context.selected))) dialog.querySelector('.ed-client-own').hidden = true;
    if(app==='account'){
      dialog.querySelector('.ed-client-own').textContent='Мой кабинет';
      const logout=document.createElement('button');logout.type='button';logout.className='ed-client-own ed-client-logout';logout.textContent='Выйти';logout.onclick=async()=>{await finishFavoriteWrites();if(logout.isConnected && dialog.open)root.querySelector('.account-logout')?.click();};dialog.append(logout);
    }
    const currentDialog = dialog, list = dialog.querySelector('.ed-client-list'), input = dialog.querySelector('input'), message = dialog.querySelector('[role=status]'), more = dialog.querySelector('.ed-client-more');
    let generation = 0, timer, offset = 0, busy = false, scope = 'all', users = [];
    async function refreshFavorites() {
      if (!currentDialog.open || document.visibilityState === 'hidden') return;
      try {
        await preloadFavorites();
        if (currentDialog.open) {
          renderRows();
          if (showsFavorites()) message.textContent = '';
        }
      } catch(error) { if (currentDialog.open) message.textContent = error.message; }
    }
    dialogCleanup = () => { window.removeEventListener('focus',refreshFavorites); window.removeEventListener('resize',position); window.removeEventListener('scroll',position); document.removeEventListener('visibilitychange',refreshFavorites); };
    window.addEventListener('focus',refreshFavorites); document.addEventListener('visibilitychange',refreshFavorites);
    function close() { renderActiveRows = null; dialogCleanup(); clearTimeout(timer); generation++; currentDialog.close(); currentDialog.remove(); opener?.focus({preventScroll: true}); }
    currentDialog.querySelector('[data-client-close]').onclick = close;
    currentDialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
    currentDialog.addEventListener('keydown', event => { if (event.key === 'Escape') { event.preventDefault(); close(); } });
    currentDialog.addEventListener('click', event => { if (event.target === currentDialog) { const r = currentDialog.getBoundingClientRect(); if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) close(); } });
    currentDialog.querySelector('.ed-client-own').onclick = () => choose();
    async function choose(user) {
      if (busy) return;
      if(app==='account'&&user&&!user.email){message.textContent='У клиента не указан email для входа в кабинет.';return;}
      if (!maySwitch()) { message.textContent = 'Сначала сохраните текущие изменения или дождитесь сохранения.'; return; }
      busy = true; message.textContent = 'Открываю…';
      try {
        if (user && !admin && !managerEntry && app !== 'recipes' && app !== 'account') await ensureState(app, user.user_id);
        await finishFavoriteWrites();
        // Inputs may have changed while the state request was running.
        if (!currentDialog.open) return;
        if (maySwitch()) navigate(user?.user_id || ''); else message.textContent = 'Сначала дождитесь сохранения текущих изменений.';
      } catch (error) { message.textContent = error.message; }
      finally { busy = false; }
    }
    function displayName(user) {
      const name = (user.display_name || '').trim();
      return /\p{L}/u.test(name) ? name : user.email || name || 'Без имени';
    }
    function showsFavorites() {
      return scope === 'all' && !input.value.trim();
    }
    function renderRows() {
      const focus = list.contains(document.activeElement) ? document.activeElement : null;
      const focusedUser = focus?.closest('.ed-client-item')?.dataset.userId;
      list.replaceChildren();
      const group = document.createElement('div');
      const showingFavorites = showsFavorites();
      currentDialog.querySelector('.ed-client-group span').textContent = showingFavorites ? 'Избранное' : 'Клиенты';
      if (showingFavorites) group.id = 'ed-client-favorites';
      list.append(group);
      const entries = showingFavorites ? [...favoriteUsers.values()].filter(user =>
        favoriteScopes.some(code => favorites.get(code).has(user.user_id))) : users;
      for (const user of entries) {
        const item = document.createElement('div'); item.className = 'ed-client-item'; item.dataset.userId = user.user_id;
        const row = document.createElement('button'); row.type = 'button'; row.className = 'ed-client-row'; row.setAttribute('aria-current', String(user.user_id === identity.user_id));
        const name = document.createElement('strong'), email = document.createElement('small'), activity = document.createElement('small');
        const line = document.createElement('span'); line.className = 'ed-client-identity';
        name.textContent = displayName(user); email.textContent = user.email; line.append(name);
        if (user.email && name.textContent !== user.email) line.append(email); else name.style.maxWidth = '100%';
        row.append(line); row.title = [...new Set([name.textContent,user.email].filter(Boolean))].join(' · ');
        activity.className = 'ed-client-activity';
        activity.textContent = app === 'strength'
          ? user.has_fact ? (user.last_workout_date ? 'Последняя тренировка · '+clientDate(user.last_workout_date) : 'Есть факт · дата не указана') : user.has_plan ? 'Есть план · факта ещё нет' : user.has_record ? 'Есть запись тренировки' : 'Пока нет записей'
          : user.has_opened_app ? (admin ? 'Активность' : 'Открывал') + (user.last_opened_at ? ' · ' + clientDate(user.last_opened_at) : '') : admin ? 'Нет активности' : 'Ещё не открывал';
        row.append(activity); row.onclick = () => choose(user);
        item.append(row);
        let replacement = row;
        for (const code of favoriteScopes) {
          const favorite = favorites.get(code).has(user.user_id);
          const star = document.createElement('button');
          star.type = 'button'; star.className = 'ed-client-favorite ed-favorite-star'; star.dataset.favoriteScope = code;
          star.innerHTML = switchIcon('star','ed-client-icon');
          star.setAttribute('aria-pressed',String(favorite));
          const label = code === 'global' ? 'Избранное во всех приложениях' : 'Избранное в этом приложении';
          star.title = label;
          star.setAttribute('aria-label',label + ': ' + displayName(user));
          const key = code + ':' + user.user_id;
          star.disabled = pendingStars.has(key);
          star.onclick = () => {
            if (pendingStars.has(key)) return;
            pendingStars.add(key);
            favoriteGeneration++;
            star.disabled = true;
            favoriteWrite = favoriteWrite.then(async () => {
              try {
                const data = await saveFavorite({app_code:code,user_id:user.user_id,favorite:!favorite});
                favorites.set(code,new Set(data.favorite_ids));
                if (!favorite) favoriteUsers.set(user.user_id,user);
              } catch(error) {
                if (dialog?.open) dialog.querySelector('[role=status]').textContent = error.message;
              } finally {
                pendingStars.delete(key);
                renderActiveRows?.();
              }
            });
          };
          item.append(star);
          if (focus?.dataset.favoriteScope === code) replacement = star;
        }
        group.append(item);
        if (user.user_id === focusedUser) {
          queueMicrotask(() => { if (replacement.isConnected && document.activeElement === document.body) replacement.focus({preventScroll:true}); });
        }
      }
      if (showingFavorites && favoritesLoaded && !entries.length) {
        const empty = document.createElement('p'); empty.className = 'ed-client-message';
        empty.textContent = 'Найдите клиента и отметьте его звездой.';
        group.append(empty);
      }
    }
    async function draw(append = false) {
      const request = ++generation;
      if (!append) { offset = 0; users = []; renderRows(); }
      more.hidden = true;
      if (showsFavorites()) { message.textContent = ''; return; }
      message.textContent = 'Загружаю…';
      try {
        const params = new URLSearchParams({q:input.value.trim(), offset:String(offset), app_code:app, scope});
        const data = await api(directoryEndpoint + '?' + params);
        if (generation !== request || !currentDialog.open) return;
        users = [...new Map([...users, ...data.users].map(user => [user.user_id, user])).values()];
        renderRows();
        offset += data.users.length; more.hidden = !data.more;
        message.textContent = users.length ? '' : 'Ничего не найдено';
      } catch (error) { if (request === generation && currentDialog.open) message.textContent = error.message; }
    }
    for (const filter of currentDialog.querySelectorAll('[data-scope]')) {
      filter.onclick = () => {
        clearTimeout(timer);
        scope = scope === filter.dataset.scope ? 'all' : filter.dataset.scope;
        currentDialog.querySelectorAll('[data-scope]').forEach(tab => tab.setAttribute('aria-pressed',String(tab.dataset.scope === scope)));
        draw();
      };
    }
    input.oninput = () => {
      generation++; clearTimeout(timer);
      users = []; renderRows(); more.hidden = true;
      timer = setTimeout(draw,220);
    };
    more.onclick = () => draw(true);
    const position = () => positionClientPopup(currentDialog, button);
    currentDialog.showModal();
    position();
    window.addEventListener('resize',position);
    window.addEventListener('scroll',position);
    if (matchMedia('(max-width:700px)').matches) currentDialog.querySelector('[data-client-close]').focus({preventScroll:true});
    else input.focus({preventScroll:true});
    renderActiveRows = renderRows;
    renderRows();
    if (!favoritesLoaded) message.textContent = 'Загружаю избранное…';
    await refreshFavorites();
  }
  const observer = new MutationObserver(decorate);
  if (!admin) observer.observe(root, {childList: true, subtree: true, attributes: true, attributeFilter:['data-journal-header']});
  decorate();
  preloadFavorites().catch(() => {});
  return {open,appSwitchButton,finishFavoriteWrites};
}
