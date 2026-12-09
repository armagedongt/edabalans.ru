const switchIcons = {dashboard:'layout-grid',account:'user-round',strength:'dumbbell',dqs:'chart-column',metabolism:'flame',recipes:'soup'};
const switchIcon = (name, className) => `<span class="${className}" aria-hidden="true"><svg viewBox="0 0 24 24">${name === 'chevron-down' ? '<path d="m6 9 6 6 6-6"/>' : `<use href="/assets/ui-icons/lucide.svg#${name}"></use>`}</svg></span>`;
const supported = new Set(['account', 'strength', 'dqs', 'metabolism', 'recipes']);
const appPaths = {account:'/lk', strength: '/training', dqs: '/dqs', metabolism: '/metabolism', recipes: '/recipes'};
const appLabels = {account:'Личный кабинет', strength:'Силовые', dqs:'DQS', metabolism:'Калькулятор метаболизма', recipes:'Рецепты'};

export function mount(root, app, context, host, admin) {
  if (!root.isConnected || (!supported.has(app) && !(admin && app === 'dashboard')) || !context.can_manage || root.dataset.clientPicker) return;
  root.dataset.clientPicker = 'true';
  if (!document.getElementById('app-client-picker-style')) {
    const style = document.createElement('style');
    style.id = 'app-client-picker-style';
    style.textContent = `
      .ed-client-button{display:inline-flex;align-items:center;gap:5px;max-width:100%;min-height:32px;padding:2px 6px;border:1px solid var(--ed-app-line,#e7e7ef);border-radius:8px;background:#fff;color:inherit;font:inherit;cursor:pointer;text-align:left}
      .ed-client-button span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}.ed-client-button:after{content:'▾';flex:none;color:var(--ed-work-action,#0879b3)}
      .ed-client-button:focus-visible,.ed-client-popup :focus-visible{outline:2px solid var(--ed-work-action,#0879b3);outline-offset:2px}
      .ed-app-switch-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:0 0 8px;padding:8px;border:1px solid #dce9f1;border-radius:12px;background:#fff}
      .ed-app-switch-bar .ed-client-button{min-width:0;max-width:60%}
      .ed-app-switch-button{flex:none;min-height:32px;margin-left:auto;padding:3px 8px;border:1px solid var(--ed-work-border,#b9dff3);border-radius:8px;background:#fff;color:var(--ed-work-action,#0879b3);font:inherit;cursor:pointer}
      #strength-app .ed-app-switch-button{font-size:12px}
      @media(max-width:700px){
        #strength-app .st-top:has(>.ed-app-switch-button){flex-wrap:wrap}
        #strength-app .st-top:has(>.ed-app-switch-button)>.st-top-email{flex:1 1 50%}
        #strength-app .ed-app-switch-button{order:1;font-size:11px;margin-left:auto}
      }
      .ed-app-switch-drawer{position:fixed;inset:0 0 0 auto;margin:0;width:min(350px,100vw);height:100dvh;max-height:100dvh;padding:16px;border:0;border-radius:14px 0 0 14px;background:#fff;color:#273b50;box-sizing:border-box;box-shadow:0 0 36px #22375025;font:14px/1.4 var(--ed-font-body,Manrope,Arial,sans-serif)}
      .ed-app-switch-drawer::backdrop{background:#17314930}.ed-app-switch-drawer header{display:flex;align-items:center;justify-content:space-between}.ed-app-switch-drawer header button{border:0;background:transparent;font-size:24px;min-width:36px;cursor:pointer}
      .ed-app-switch-drawer nav{display:grid;gap:5px;margin-top:12px}.ed-app-switch-drawer nav a{display:block;padding:10px;border:1px solid #dce9f1;border-radius:8px;color:var(--ed-work-action,#0879b3);text-decoration:none}
      .ed-app-switch-drawer nav a[aria-current],.ed-app-switch-drawer nav a:hover{background:var(--ed-work-soft,#edf8ff);border-color:var(--ed-work-border,#b9dff3)}
      .ed-client-popup{box-sizing:border-box;position:fixed;margin:0;padding:12px;width:min(400px,calc(100vw - 24px));max-height:65dvh;border:1px solid #e7e7ef;border-radius:var(--ed-app-radius-large,16px);background:#fff;color:#17172b;box-shadow:0 10px 35px #17172b22;font:14px/1.4 var(--ed-font-body,Manrope,Arial,sans-serif)}
      .ed-client-popup[open]{display:flex;flex-direction:column;gap:8px}.ed-client-popup::backdrop{background:transparent}.ed-client-popup header{display:flex;justify-content:space-between;align-items:center;gap:10px}
      .ed-client-popup button,.ed-client-popup input{font:inherit}.ed-client-popup button{cursor:pointer}.ed-client-popup header button{border:0;background:transparent;font-size:22px;min-width:36px;min-height:36px}
      .ed-client-popup input{box-sizing:border-box;width:100%;min-height:40px;padding:8px;border:1px solid #d8d8e4;border-radius:8px}.ed-client-list{overflow:auto;min-height:40px;overscroll-behavior:contain}
      .ed-client-row{display:block;width:100%;min-height:56px;padding:8px;text-align:left;border:0;border-bottom:1px solid #efeff5;background:#fff;color:#17172b}.ed-client-row:hover,.ed-client-row[aria-current=true]{background:var(--ed-work-soft,#edf8ff)}.ed-client-row small{color:#62677a}.ed-client-identity{display:flex;align-items:baseline;gap:6px;min-width:0;white-space:nowrap}.ed-client-identity strong{flex:0 1 auto;max-width:48%;min-width:0;overflow:hidden;text-overflow:ellipsis}.ed-client-identity small{flex:1 1 0;min-width:0;overflow:hidden;text-overflow:ellipsis;font-size:11px}.ed-client-more,.ed-client-own,.ed-client-favorites-toggle{min-height:40px;border:1px solid #e7e7ef;background:#fff;color:var(--ed-work-action,#0879b3);border-radius:8px}.ed-client-actions{display:grid;grid-template-columns:1fr 1fr;gap:8px}.ed-client-favorites-toggle[aria-expanded=true]{background:var(--ed-work-soft,#edf8ff);border-color:var(--ed-work-action,#0879b3)}.ed-client-message{margin:0;color:#62677a;font-size:13px;overflow-wrap:anywhere}
      .ed-client-scopes{display:flex;flex-wrap:wrap;gap:4px}.ed-client-scopes button{flex:1;min-height:38px;padding:5px;border:1px solid var(--ed-app-line,#e7e7ef);border-radius:8px;background:#fff;color:inherit;font-size:12px}.ed-client-scopes button[aria-pressed=true]{background:var(--ed-work-soft,#edf8ff);border-color:var(--ed-work-action,#0879b3)}
      .ed-client-item{display:grid;grid-template-columns:minmax(0,1fr) 48px;align-items:stretch;border-bottom:1px solid #efeff5}.ed-client-item .ed-client-row{border-bottom:0;min-width:0}.ed-client-popup .ed-client-favorite{border:0;background:#fff;color:var(--ed-app-muted,#687789);font-size:30px;line-height:1;min-width:48px;min-height:48px;padding:0;touch-action:manipulation}.ed-client-popup .ed-client-favorite[aria-pressed=true]{color:var(--ed-favorite-ink,#a75d10)}.ed-client-group{margin:8px 0 3px;font-size:12px;font-weight:700;color:#62677a}.ed-client-row .ed-client-activity{display:block;margin-top:3px;font-size:10px;line-height:1.2;color:#62677a}
      .ed-client-popup--compact{width:min(560px,calc(100vw - 24px));overflow:hidden}
      .ed-client-popup--compact header strong{margin-inline-end:auto}
      .ed-client-popup--compact header .ed-client-own{padding:0 10px;min-height:36px;border:1px solid var(--ed-app-line,#dce9f1);border-radius:8px;color:var(--ed-work-action,#0879b3);font-size:13px}
      .ed-client-popup--compact .ed-client-list{min-height:0}
      .ed-client-popup--compact .ed-client-message:empty{display:none}

      .ed-client-popup--compact .ed-client-logout{align-self:flex-end;padding:4px 10px;min-height:32px}
      .ed-client-popup--compact :focus-visible{outline:2px solid var(--ed-work-action,#0879b3);outline-offset:2px}
      @media(max-width:390px){
        .ed-client-popup--compact .ed-client-identity{flex-direction:column;align-items:flex-start;gap:2px}
        .ed-client-popup--compact .ed-client-identity :is(strong,small){max-width:100%;flex:auto}
      }
      .ed-client-search{display:grid;grid-template-columns:minmax(0,1fr) 40px;gap:6px}
      .ed-client-search button{display:grid;place-items:center;padding:0;border:1px solid var(--ed-app-line,#dce9f1);border-radius:8px;background:#fff;color:var(--ed-work-action,#0879b3)}
      .ed-client-search button[aria-pressed="true"]{border-color:var(--ed-work-action,#0879b3);background:var(--ed-work-soft,#edf8ff)}
      .ed-client-search svg{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.75;stroke-linecap:round;stroke-linejoin:round}
      .ed-anchored-app-switch{position:relative;min-width:0}
      .ed-app-switch-trigger{display:flex;align-items:center;gap:5px;margin:0;padding:4px 7px;min-height:36px;font-weight:700}
      .ed-switch-label{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}
      .ed-switch-icon,.ed-switch-chevron{display:grid;place-items:center;flex:none;width:20px;height:20px}
      .ed-switch-chevron{margin-inline-start:auto;border-radius:6px;background:var(--ed-work-soft,#edf8ff)}
      .ed-switch-icon svg,.ed-switch-chevron svg{display:block;width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.75;stroke-linecap:round;stroke-linejoin:round}
      .ed-app-switch-trigger[aria-expanded="true"] .ed-switch-chevron svg{transform:rotate(180deg)}
      #strength-app .ed-strength-app-switch .ed-app-switch-trigger{min-width:0;font:700 13px/1.25 var(--ed-font-body,Manrope,Arial,sans-serif)}
      #strength-app[data-journal-header="desktop"] .st-session-toolbar .st-header-tools:has(>.ed-strength-app-switch>.ed-app-switch-trigger){grid-template-columns:134px}
      #strength-app[data-journal-header="mobile"] .st-top:has(>.st-header-tools>.ed-strength-app-switch){grid-template-columns:minmax(0,1fr) max-content}
      #strength-app[data-journal-header="mobile"] .st-header-tools:has(>.ed-strength-app-switch){grid-template-columns:118px;grid-auto-columns:32px}
      #strength-app[data-journal-header="mobile"] .ed-strength-app-switch :is(.ed-switch-icon,.ed-switch-chevron){width:17px}
      .ed-app-switch-inline{position:absolute;inset:calc(100% + 4px) 0 auto auto;z-index:75;width:max-content;max-width:min(280px,calc(100vw - 24px));padding:4px;border:1px solid var(--ed-work-border,#b9dff3);border-radius:8px;background:#fff;box-shadow:0 6px 16px #173a5320;font:700 13px/1.3 var(--ed-font-body,Manrope,Arial,sans-serif)}
      .ed-app-switch-inline nav{display:grid}
      .ed-app-switch-inline a{display:grid;grid-template-columns:24px minmax(0,1fr);align-items:center;gap:6px;min-height:36px;padding:4px 8px;border-radius:6px;color:var(--ed-work-action,#0879b3);text-decoration:none}
      .ed-app-switch-inline a:is(:hover,:focus-visible,[aria-current]){background:var(--ed-work-soft,#edf8ff)}
      .ed-app-switch-inline p{margin:4px 8px;color:#273b50}
      .ed-app-switch-inline p:empty{display:none}
    `;
    document.head.append(style);
  }
  const identity = context.selected || context.actor || {};
  const compactPicker = app === 'strength';
  const favoriteKey = 'edabalans-client-favorites:' + (context.actor?.user_id || 'admin') + ':' + app;
  let favorites = new Set(), favoriteUsers = [], favoritesLoaded = false;
  let favoriteGeneration = 0, favoritePreload;
  const favoriteEndpoint = admin ? '/admin/api/apps/client-favorites' : '/api/apps/manager/favorites';
  const directoryEndpoint = admin ? '/admin/api/apps/client-directory' : '/api/apps/manager/users';
  let legacyFavorites = [], pendingFavoriteWrite, dialogCleanup;
  try {
    const saved = JSON.parse(localStorage.getItem(favoriteKey) || '[]');
    if (Array.isArray(saved)) legacyFavorites = saved.slice(0,100).filter(id => typeof id === 'string' && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id));
  } catch {}
  let dialog, opener, drawer;
  function destination(code, userId) {
    const url = new URL(appPaths[code], host);
    if (userId) url.searchParams.set(code === 'account' ? 'account_user' : 'app_user', userId);
    return url;
  }
  let closeInlineApps;
  const inlineApps = () => app === 'account' || app === 'strength';
  function bindAppNavigation(panel, close, isOpen, inline) {
    const nav = panel.querySelector('nav'), status = panel.querySelector('[role=status]');
    const labels = {dashboard:'Дашборд',account:'Личный кабинет',strength:'Силовые',dqs:'DQS',metabolism:'Кальк. метаболизма',recipes:'Рецепты'};
    function add(code, label, url) {
      const link = document.createElement('a');
      link.href = url.href;
      if (inline) {
        link.innerHTML = switchIcon(switchIcons[code], 'ed-switch-icon');
        link.append(document.createTextNode(labels[code]));
      } else link.textContent = label;
      if (code === app) link.setAttribute('aria-current','page');
      nav.append(link);
      return link;
    }
    const userId = context.selected?.user_id;
    if (context.dashboard_url) {
      const dashboard = new URL(context.dashboard_url, host);
      dashboard.searchParams.set('view', 'apps');
      if (identity.user_id) dashboard.searchParams.set('user', identity.user_id);
      if (!context.selected && identity.user_id) dashboard.searchParams.set('own', '1');
      add('dashboard','Дашборд клиента',dashboard);
    }
    for (const [code,label] of Object.entries(appLabels)) {
      const link = add(code,label,destination(code,userId));
      if (userId && code !== app && ['strength','dqs','metabolism'].includes(code)) link.dataset.appCode = code;
    }
    let opening = false, revision = 0;
    panel.addEventListener('close',()=>{revision++;});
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
      if (link.dataset.appCode && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
        event.preventDefault(); opening=true;
        const started=revision;
        status.textContent='Открываю…';
        try {
          await ensureState(link.dataset.appCode,userId);
          if(isOpen()&&started===revision){
            if(maySwitch())location.assign(link.href);
            else status.textContent='Сначала сохраните текущие изменения.';
          }
        } catch(error){status.textContent=error.message;}
        finally{opening=false;}
      }
    });
  }
  function appSwitchButton() {
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'ed-app-switch-button';
    button.setAttribute('aria-label','Выбрать приложение');
    button.setAttribute('aria-haspopup','dialog');
    button.textContent = 'Приложения ▾';
    if(inlineApps()){
      button.classList.add('ed-app-switch-trigger');
      button.innerHTML=switchIcon(switchIcons[app], 'ed-switch-icon')+'<span class="ed-switch-label">'+appLabels[app]+'</span>'+switchIcon('chevron-down','ed-switch-chevron');
      button.removeAttribute('aria-haspopup');
      button.setAttribute('aria-expanded','false');
    }
    button.onclick = () => {
      const slot = button.closest('.ed-anchored-app-switch');
      if (slot && inlineApps()) {
        if (button.getAttribute('aria-expanded') === 'true') { closeInlineApps?.(); return; }
        closeInlineApps?.();
        const panel = document.createElement('div');
        panel.className = 'ed-app-switch-inline';
        panel.innerHTML = '<nav aria-label="Приложения"></nav><p role="status"></p>';
        function outside(event){ if(!slot.contains(event.target))close(); }
        function escape(event){ if(event.key==='Escape'){event.preventDefault();close();button.focus();} }
        function close(){
          const returnFocus = panel.contains(document.activeElement);
          panel.remove(); button.setAttribute('aria-expanded','false');
          if(returnFocus) button.focus({preventScroll:true});
          document.removeEventListener('click',outside);
          document.removeEventListener('keydown',escape);
          closeInlineApps=undefined;
        }
        bindAppNavigation(panel,close,()=>panel.isConnected,true);
        slot.append(panel); button.setAttribute('aria-expanded','true');
        const bounds = panel.getBoundingClientRect();
        const correction = Math.max(0,12-bounds.left)-Math.max(0,bounds.right-innerWidth+12);
        if(correction)panel.style.translate = `${correction}px 0`;
        document.addEventListener('click',outside);
        document.addEventListener('keydown',escape);
        closeInlineApps=close;
        return;
      }
      closeInlineApps?.();
      if (!drawer) {
        const surface = document.createElement('dialog');
        surface.className='ed-app-switch-drawer';
        surface.setAttribute('aria-label','Приложения');
        surface.innerHTML='<header><strong>Приложения</strong><button type="button" aria-label="Закрыть" autofocus>×</button></header><nav></nav><p role="status"></p>';
        bindAppNavigation(surface,()=>surface.close(),()=>surface.open,false);
        surface.querySelector('header button').onclick=()=>surface.close();
        surface.addEventListener('click',event=>{if(event.target===surface&&event.clientX<surface.getBoundingClientRect().left)surface.close();});
        document.body.append(surface);
        drawer=surface;
      }
      drawer.querySelector('[role=status]').textContent='';
      drawer.showModal();
    };
    return button;
  }
  function clientButton() {
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'ed-client-button';
    button.setAttribute('aria-label', 'Выбрать клиента'); button.setAttribute('aria-haspopup', 'dialog');
    const label = document.createElement('span'); label.textContent = identity.email || identity.display_name || 'Выбрать клиента'; button.append(label);
    button.title = [identity.display_name, identity.email].filter(Boolean).join(' · ');
    button.onclick = () => open(button);
    return button;
  }
  function decorate() {
    if (!root.isConnected) { observer.disconnect(); dialog?.remove(); drawer?.remove(); closeInlineApps?.(); return; }
    if (closeInlineApps && (!inlineApps() || !root.querySelector('.ed-app-switch-inline'))) closeInlineApps();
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
          const switchSlot = document.createElement('div');
          switchSlot.className='ed-anchored-app-switch';
          switchSlot.append(appSwitchButton());
          bar.append(session, switchSlot);
        }
      }
      return;
    }
    const strengthHeaders = app === 'strength' ? root.querySelectorAll('.st-top-email') : [];
    if (strengthHeaders.length) {
      root.querySelector(':scope > .ed-app-switch-bar')?.remove();
      for (const place of strengthHeaders) {
        if (!place.querySelector('.ed-client-button')) place.replaceChildren(clientButton());
        const header = place.closest('.st-session-toolbar, .st-top');
        if (place.closest('.st-template-board-heading, .st-internal-toolbar')) continue;
        if (header && !header.querySelector('.ed-app-switch-button')) {
          const slot = header.querySelector('[data-strength-app-icon]');
          const switcher = appSwitchButton();
          const wrapper = document.createElement('div');
          wrapper.className='ed-anchored-app-switch ed-strength-app-switch';
          wrapper.append(switcher);
          if(slot)slot.replaceWith(wrapper);else header.append(wrapper);
        }
      }
      return;
    }
    const selector = {dqs: '.dqs-sticky', metabolism: '.mw-window', recipes: '.recipe-shell'}[app];
    const surface = selector && root.querySelector(selector) || root;
    if (surface !== root) root.querySelector(':scope > .ed-app-switch-bar')?.remove();
    if (surface.querySelector(':scope > .ed-app-switch-bar')) return;
    const bar = document.createElement('div');
    bar.className = 'ed-app-switch-bar'; bar.append(clientButton(), appSwitchButton()); surface.prepend(bar);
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
    } else if (userId) url.searchParams.set('app_user', userId); else url.searchParams.delete('app_user');
    url.hash = '';
    location.assign(url.href);
  }
  async function syncFavorites() {
    if (pendingFavoriteWrite) await pendingFavoriteWrite.catch(() => {});
    const request = ++favoriteGeneration;
    let data = await api(favoriteEndpoint + '?' + new URLSearchParams({app_code:app}));
    if (request !== favoriteGeneration) return;
    if (legacyFavorites.length) {
      data = await api(favoriteEndpoint, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({app_code:app,import_ids:legacyFavorites})});
      legacyFavorites = [];
      try { localStorage.removeItem(favoriteKey); } catch {}
    }
    if (request === favoriteGeneration) {
      const ids=data.favorite_ids;
      if(compactPicker&&(ids.length!==favorites.size||ids.some(id=>!favorites.has(id))))favoritesLoaded=false;
      favorites=new Set(ids);
    }
  }
  function preloadFavorites() {
    favoritePreload ||= (async () => {
      await syncFavorites();
      const revision = favoriteGeneration;
      const params = new URLSearchParams({app_code:app, scope:'all'});
      for (const id of favorites) params.append('favorite_ids', id);
      const data = favorites.size ? await api(directoryEndpoint + '?' + params) : {users:[]};
      if (revision !== favoriteGeneration) return;
      favoriteUsers = data.users.filter(user => favorites.has(user.user_id));
      favoritesLoaded = true;
    })().finally(() => { favoritePreload = null; });
    return favoritePreload;
  }
  async function open(button) {
    dialogCleanup?.();
    dialog?.remove(); opener = button;
    dialog = document.createElement('dialog'); dialog.className = 'ed-client-popup'; dialog.setAttribute('aria-label', 'Выбрать клиента');
    dialog.dataset.app = app;
    if (compactPicker) dialog.classList.add('ed-client-popup--compact');
    const searchField = '<input type="search" aria-label="Имя, фамилия или email" placeholder="Имя, фамилия или email" autocomplete="off">';
    const ownButton = '<button class="ed-client-own" type="button">Мои данные</button>';
    const closeButton = '<button type="button" data-client-close aria-label="Закрыть">×</button>';
    const footer = '<p class="ed-client-message" role="status"></p><div class="ed-client-list"></div><button class="ed-client-more" type="button" hidden>Показать ещё</button>';
    if (compactPicker) {
      const filterLabel = 'Есть записи тренировок';
      dialog.innerHTML = '<header><strong>Выбрать клиента</strong>'+ownButton+closeButton+'</header><div class="ed-client-search">'+searchField+
        '<button type="button" data-scope="used" aria-label="'+filterLabel+'" title="'+filterLabel+'" aria-pressed="false"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="5" width="14" height="16" rx="2"/><path d="M9 5V3h6v2m-6 7 2 2 4-4"/></svg></button></div>'+footer;
    } else {
      dialog.innerHTML = '<header><strong>Выбрать клиента</strong>'+closeButton+'</header><div class="ed-client-scopes" role="group" aria-label="Показать клиентов"><button type="button" data-scope="used" aria-pressed="true">Уже заходили</button><button type="button" data-scope="active" aria-pressed="false">Активные · 30 дней</button><button type="button" data-scope="all" aria-pressed="false">Все клиенты</button></div>'+searchField+'<div class="ed-client-actions">'+ownButton+'<button class="ed-client-favorites-toggle" type="button" aria-controls="ed-client-favorites">Избранное</button></div>'+footer;
    }
    document.body.append(dialog);
    if (admin) dialog.querySelector('.ed-client-own').hidden = true;
    if(app==='account'){
      dialog.querySelector('.ed-client-own').textContent='Мой кабинет';
      const logout=document.createElement('button');logout.type='button';logout.className='ed-client-own ed-client-logout';logout.textContent='Выйти';logout.onclick=()=>root.querySelector('.account-logout').click();dialog.append(logout);
    }
    const currentDialog = dialog, list = dialog.querySelector('.ed-client-list'), input = dialog.querySelector('input'), message = dialog.querySelector('[role=status]'), more = dialog.querySelector('.ed-client-more');
    const favoritesToggle = dialog.querySelector('.ed-client-favorites-toggle');
    let favoritesExpanded = compactPicker || favorites.size > 0;
    if (favoritesToggle) {
      favoritesToggle.setAttribute('aria-expanded', String(favoritesExpanded));
      favoritesToggle.onclick = () => { favoritesExpanded = !favoritesExpanded; renderRows(); };
    }
    let generation = 0, timer, offset = 0, busy = false, favoriteBusy = false, scope = compactPicker ? 'all' : admin ? 'active' : 'used', users = [];
    async function refreshFavorites() {
      if (!currentDialog.isConnected || !currentDialog.open || document.visibilityState === 'hidden' || favoriteBusy) return;
      try {
        if (compactPicker) { const before = JSON.stringify(favoriteUsers); await preloadFavorites(); if (currentDialog.open && before !== JSON.stringify(favoriteUsers)) renderRows(); }
        else { await syncFavorites(); if (currentDialog.open) await draw(false,true); }
      }
      catch(error) { if (currentDialog.isConnected) message.textContent=error.message; }
    }
    dialogCleanup = () => { window.removeEventListener('focus',refreshFavorites); document.removeEventListener('visibilitychange',refreshFavorites); };
    window.addEventListener('focus',refreshFavorites); document.addEventListener('visibilitychange',refreshFavorites);
    function close() { dialogCleanup(); clearTimeout(timer); generation++; currentDialog.close(); currentDialog.remove(); opener?.focus({preventScroll: true}); }
    currentDialog.querySelector('[data-client-close]').onclick = close;
    currentDialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
    currentDialog.addEventListener('keydown', event => { if (event.key === 'Escape') { event.preventDefault(); close(); } });
    currentDialog.addEventListener('click', event => { if (event.target === currentDialog) { const r = currentDialog.getBoundingClientRect(); if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) close(); } });
    currentDialog.querySelector('.ed-client-own').onclick = () => { if (maySwitch()) navigate(''); else message.textContent = 'Сначала сохраните текущие изменения или дождитесь сохранения.'; };
    async function choose(user) {
      if (busy) return;
      if(app==='account'&&!user.email){message.textContent='У клиента не указан email для входа в кабинет.';return;}
      if (!maySwitch()) { message.textContent = 'Сначала сохраните текущие изменения или дождитесь сохранения.'; return; }
      if (admin) { navigate(user.user_id); return; }
      busy = true; message.textContent = 'Открываю…';
      try {
        if (app !== 'recipes' && app !== 'account') await ensureState(app, user.user_id);
        // Inputs may have changed while the state request was running.
        if (!currentDialog.open) return;
        if (maySwitch()) navigate(user.user_id); else message.textContent = 'Сначала дождитесь сохранения текущих изменений.';
      } catch (error) { message.textContent = error.message; }
      finally { busy = false; }
    }
    function displayName(user) {
      const name = (user.display_name || '').trim();
      return /\p{L}/u.test(name) ? name : user.email || name || 'Без имени';
    }
    function showsCompactFavorites() {
      return scope === 'all' && !input.value.trim();
    }
    function renderRows() {
      const focus = list.contains(document.activeElement) ? document.activeElement : null;
      const focusedUser = focus?.closest('.ed-client-item')?.dataset.userId;
      list.replaceChildren();
      if(!compactPicker)users.sort((a,b) => Number(favorites.has(b.user_id))-Number(favorites.has(a.user_id)) || (Date.parse(b.last_opened_at)||0)-(Date.parse(a.last_opened_at)||0));
      favoritesToggle?.setAttribute('aria-expanded', String(favoritesExpanded));
      const favoriteList = document.createElement('div'); favoriteList.id = 'ed-client-favorites'; favoriteList.hidden = !favoritesExpanded;
      if (!compactPicker) list.append(favoriteList);
      let regularHeading = false;
      const entries = users.map(user => ({user, inFavorites: !compactPicker && favorites.has(user.user_id)}));
      if (compactPicker && showsCompactFavorites()) entries.push(...favoriteUsers.filter(user=>favorites.has(user.user_id)).map(user=>({user,inFavorites:true})));
      for (const {user,inFavorites} of entries) {
        const favorite = favorites.has(user.user_id);
        if (!inFavorites && !regularHeading) { const heading = document.createElement('h3'); heading.className = 'ed-client-group'; heading.textContent = scope === 'all' ? 'Результаты поиска' : app==='strength' ? 'Есть записи тренировок' : 'Пользовались приложением'; list.append(heading); regularHeading = true; }
        const item = document.createElement('div'); item.className = 'ed-client-item'; item.dataset.userId = user.user_id;
        const row = document.createElement('button'); row.type = 'button'; row.className = 'ed-client-row'; row.setAttribute('aria-current', String(user.user_id === identity.user_id));
        const name = document.createElement('strong'), email = document.createElement('small'), activity = document.createElement('small');
        const line = document.createElement('span'); line.className = 'ed-client-identity';
        name.textContent = displayName(user); email.textContent = user.email; line.append(name);
        if (user.email && name.textContent !== user.email) line.append(email); else name.style.maxWidth = '100%';
        row.append(line); row.title = [...new Set([name.textContent,user.email].filter(Boolean))].join(' · ');
        activity.className = 'ed-client-activity';
        activity.textContent = app === 'strength'
          ? user.has_fact ? (user.last_workout_date ? 'Последняя тренировка · '+new Date(user.last_workout_date).toLocaleDateString('ru-RU') : 'Есть факт · дата не указана') : user.has_plan ? 'Есть план · факта ещё нет' : user.has_record ? 'Есть запись тренировки' : 'Пока нет записей'
          : user.has_opened_app ? (admin ? 'Активность' : 'Открывал') + (user.last_opened_at ? ' · ' + new Date(user.last_opened_at).toLocaleDateString('ru-RU') : '') : admin ? 'Нет активности' : 'Ещё не открывал';
        row.append(activity); row.onclick = () => choose(user);
        const star = document.createElement('button'); star.type = 'button'; star.className = 'ed-client-favorite'; star.textContent = favorite ? '★' : '☆'; star.setAttribute('aria-pressed', String(favorite));
        star.title = (favorite ? 'Убрать из избранного: ' : 'Добавить в избранное: ') + displayName(user); star.setAttribute('aria-label', star.title);
        star.onclick = async () => {
          if (favoriteBusy) return;
          favoriteBusy = true; favoriteGeneration++; star.disabled = true;
          try {
            pendingFavoriteWrite = api(favoriteEndpoint,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({app_code:app,user_id:user.user_id,favorite:!favorite})});
            const data = await pendingFavoriteWrite;
            favorites = new Set(data.favorite_ids);
            if (favorites.has(user.user_id)) {
              favoritesExpanded = true;
              if (compactPicker && !favoriteUsers.some(item=>item.user_id===user.user_id)) favoriteUsers.push(user);
            }
            if (currentDialog.isConnected && currentDialog.open) { renderRows(); if (!compactPicker) await draw(false,true); }
          } catch(error) { if (currentDialog.isConnected) message.textContent=error.message; }
          finally { pendingFavoriteWrite=null; favoriteBusy=false; if(star.isConnected)star.disabled=false; }
        };
        item.append(row, star); (inFavorites ? favoriteList : list).append(item);
        if (user.user_id === focusedUser) {
          const replacement = focus.classList.contains('ed-client-favorite') ? star : row;
          queueMicrotask(() => { if (replacement.isConnected && document.activeElement === document.body) replacement.focus({preventScroll: true}); });
        }
      }
      if (compactPicker && showsCompactFavorites()) {
        const heading = document.createElement('h3'); heading.className = 'ed-client-group'; heading.textContent = 'Избранное';
        list.append(heading, favoriteList);
      }
      if (!favoriteList.childElementCount) { const empty = document.createElement('p'); empty.className = 'ed-client-message'; empty.textContent = 'Пока нет избранных в этом списке.'; favoriteList.append(empty); }
    }
    async function draw(append = false, preserve = false) {
      const request = ++generation;
      if (!append) {
        offset = 0;
        if (!preserve) {
          users = [];
          if (compactPicker) renderRows();
          else list.replaceChildren();
        }
      }
      const query = input.value.trim(), search = scope !== 'all' || Boolean(query);
      if (!search && compactPicker) {
        more.hidden = true;
        message.textContent = '';
        return;
      }
      if (!search) { users = []; list.replaceChildren(); more.hidden = true; message.textContent = 'Введите имя или email для поиска по всей базе.'; return; }
      more.hidden = true; message.textContent = 'Загружаю…';
      try {
        const params = new URLSearchParams({q:query, offset:String(offset), app_code:app, scope});
        if (!compactPicker) for (const id of favorites) params.append('favorite_ids', id);
        const data = await api(directoryEndpoint + '?' + params);
        if (generation !== request || !currentDialog.open) return;
        users = [...new Map([...(append ? users : []), ...data.users].map(user => [user.user_id, user])).values()]; renderRows();
        offset += data.users.length; more.hidden = !data.more;
        message.textContent = !search || users.length ? '' : compactPicker || scope === 'all' ? 'Ничего не найдено' : 'Пока нет пользователей. Найдите клиента во вкладке «Все клиенты».';
      } catch (error) { if (request === generation && currentDialog.open) message.textContent = error.message; }
    }
    for (const button of currentDialog.querySelectorAll('[data-scope]')) {
      button.setAttribute('aria-pressed', String(button.dataset.scope === scope));
      if (admin && app !== 'strength' && button.dataset.scope === 'used') button.textContent = 'Была активность';
      button.onclick = () => {
        generation++; clearTimeout(timer); scope = compactPicker && scope === 'used' ? 'all' : button.dataset.scope;
        currentDialog.querySelectorAll('[data-scope]').forEach(tab => tab.setAttribute('aria-pressed', String(tab.dataset.scope === scope)));
        draw();
      };
    }
    input.oninput = () => {
      generation++; clearTimeout(timer);
      if (compactPicker) { users = []; renderRows(); more.hidden = true; }
      timer = setTimeout(() => draw(), 220);
    };
    more.onclick = () => draw(true);
    currentDialog.showModal();
    const rect = button.getBoundingClientRect();
    currentDialog.style.left = Math.max(12, Math.min(rect.left, innerWidth - currentDialog.offsetWidth - 12)) + 'px';
    const below = rect.bottom < innerHeight / 2;
    const inset = Math.max(12, below ? rect.bottom + 6 : innerHeight - rect.top + 6);
    if (below) currentDialog.style.top = inset + 'px';
    else { currentDialog.style.bottom = inset + 'px'; currentDialog.style.top = 'auto'; }
    if (compactPicker) currentDialog.style.maxHeight = Math.max(180, innerHeight - inset - 12) + 'px';
    input.focus();
    try {
      if (compactPicker) {
        if (favoritesLoaded) { renderRows(); await refreshFavorites(); }
        else {
          message.textContent = 'Загружаю избранное…';
          await preloadFavorites();
          if (currentDialog.open) {
            renderRows();
            if (showsCompactFavorites()) message.textContent = '';
          }
        }
      } else {
        message.textContent = 'Загружаю избранное…';
        await syncFavorites();
        favoritesExpanded = favorites.size > 0;
        await draw();
      }
    }
    catch(error) { if(currentDialog.isConnected)message.textContent=error.message; }
  }
  const observer = new MutationObserver(decorate);
  if (!admin) observer.observe(root, {childList: true, subtree: true, attributes: true, attributeFilter:['data-journal-header']});
  decorate();
  if (compactPicker) preloadFavorites().catch(() => {});
  return {open};
}
