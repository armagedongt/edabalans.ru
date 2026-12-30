(function () {
  "use strict";

  const root = document.getElementById("admin-content");
  const title = document.getElementById("admin-title");
  const kicker = document.getElementById("admin-kicker");
  const marketingTabs = document.getElementById("marketing-tabs");
  const labels = { dqs: "DQS", strength: "Силовые", metabolism: "Авторский калькулятор метаболизма" };
  const clientApps = { "client-diary": "Дашборд", ...labels };
  const descriptions = {
    dqs: "30-дневный дневник качества рациона",
    strength: "Тренировочные сессии, упражнения и прогресс",
    metabolism: "Два сохранённых варианта расчёта пользователя"
  };
  const pageParams = new URLSearchParams(location.search);
  let clearDiarySelection = () => {};
  const strengthMobileMode = location.pathname === "/admin/strength" && pageParams.get("mobile") === "1";
  if (strengthMobileMode) document.body.classList.add("strength-mobile-admin");
  if (pageParams.get("view") === "apps" && location.pathname === "/admin/client-diary") document.body.classList.add("client-diary-app-view");
  if (location.pathname === "/admin/strength" && pageParams.has("user")) document.body.classList.add("admin-strength-managed");
  const dqsCategories = (window.EdabalansDqsCategoryRows || []).map(({ label, scores, icon, group, id }) => [label, scores, icon, group, id]);
  // Representative serving sizes from the app's DQS category help.
  const diaryServingSizes = {
    fruit: 180, vegetables: 120, greens: 20, meat: 80, dairy: 130, cheese: 30, nuts: 10,
    oil: 10, "whole-grains": 95, legumes: 125, potatoes: 215, "other-garnishes": 95,
    sweets: 70, drinks: 375, alcohol: 112.5, fried: 90, "processed-meat": 90
  };

  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
  }

  function date(value) {
    if (!value) return "—";
    const parsed = new Date(value);
    return Number.isNaN(parsed.getTime()) ? esc(value) : parsed.toLocaleString("ru-RU", { dateStyle: "short", timeStyle: "short" });
  }

  function money(value) {
    return new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 0 }).format(value || 0) + " ₽";
  }

  async function api(path, options = {}) {
    const response = await fetch(path, { credentials: "same-origin", ...options });
    if (response.status === 401) {
      location.replace(`/admin?next=${encodeURIComponent(location.pathname + location.search)}`);
      throw new Error("Сессия завершена");
    }
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.detail || `Ошибка сервера ${response.status}`);
    }
    return response.json();
  }

  function section() {
    return location.pathname.split("/").filter(Boolean)[1] || "home";
  }

  function selectNavigation(active) {
    document.querySelectorAll("[data-section]").forEach((link) => link.classList.toggle("active", link.dataset.section === active));
  }

  function setHeading(name, sub) {
    if (marketingTabs) return;
    title.textContent = name;
    if (kicker) kicker.textContent = sub || "Похудение — это есть!";
  }

  function loading() { root.innerHTML = '<div class="admin-empty">Загружаю…</div>'; }
  function failure(error) { root.innerHTML = `<div class="admin-error"><strong>Раздел не загрузился</strong><div>${esc(error.message)}</div></div>`; }

  function summaryText(code, summary) {
    if (code === "dqs") return `${summary.filled_days || 0} из 30 дней${summary.start_date ? ` · старт ${esc(summary.start_date)}` : ""}`;
    if (code === "strength") return `${summary.sessions || 0} тренировок · заполнено ${summary.filled_sessions || 0}`;
    return `${summary.saved_variants || 0} сохранённых варианта · активный №${summary.active_variant || 1}`;
  }

  async function dashboard() {
    setHeading("Главное", "ЕДИНАЯ АДМИНКА");
    loading();
    const summary = await api("/admin/api/summary");
    root.innerHTML = `
      <div class="admin-home-head">
        <div><small>ЕДИНАЯ АДМИНКА</small><h1>Главное</h1></div>
        <div class="admin-home-actions"><form id="admin-home-search"><input name="q" placeholder="Найти человека по имени, email или Telegram"><button>Найти</button></form></div>
      </div>
      <div class="admin-grid">
        <article class="admin-stat"><small>ЛЮДЕЙ В CRM</small><b>${summary.users}</b><span>единый user_id</span></article>
        <article class="admin-stat"><small>ПОКУПАТЕЛЕЙ</small><b>${summary.buyers}</b><span>подтверждённые покупки</span></article>
        <article class="admin-stat"><small>ОПЛАТ В ИСТОРИИ</small><b>${summary.paid_payments}</b><span>${money(summary.revenue_rub)}</span></article>
        <article class="admin-stat"><small>ПРОВЕРИТЬ ДОСТУПЫ</small><b>${summary.access_reviews}</b><span>очередь CRM</span></article>
      </div>
      <div class="admin-home-note">Все рабочие разделы находятся в меню слева. На телефоне оно открывается кнопкой ☰.</div>`;
    document.getElementById("admin-home-search").addEventListener("submit", (event) => {
      event.preventDefault();
      const q = new FormData(event.currentTarget).get("q").trim();
      location.href = `/admin/users${q ? `?q=${encodeURIComponent(q)}` : ""}`;
    });
  }

  function appCard(code, count) {
    return `<article class="admin-module"><h3>${labels[code]}</h3><p>${descriptions[code]}</p><footer><span class="admin-badge">${count} пользователей</span><a class="admin-action alt" href="/admin/${code}">Открыть</a></footer></article>`;
  }

  function personButton(user, href) {
    return `<button class="admin-person" data-href="${esc(href)}"><div><h3>${esc(user.display_name || user.email || user.telegram || "Без имени")}</h3><p>${esc(user.email || "email не указан")}${user.telegram ? ` · @${esc(user.telegram)}` : ""}</p></div><div class="admin-actions"><span class="admin-badge ${user.purchase_count ? "" : "off"}">${user.purchase_count || 0} покупок</span><span class="admin-badge">Открыть →</span></div></button>`;
  }

  function bindPersonButtons() {
    root.querySelectorAll("[data-href]").forEach((button) => button.addEventListener("click", () => { location.href = button.dataset.href; }));
  }

  function strengthMobileUrl(userId) {
    const params = new URLSearchParams({ mobile: "1" });
    if (userId) params.set("user", userId);
    return `/admin/strength?${params}`;
  }

  function renderStrengthMobilePerson(user, appDetail) {
    root.innerHTML = `${managedApplicationToolbar("strength", user)}
      ${appDetail.has_state
        ? `<div class="strength-mobile-app" data-edabalans-app="strength" data-edabalans-admin-user="${esc(user.id)}" data-edabalans-account-url="${esc(strengthMobileUrl(user.id))}"><div class="admin-empty">Загружаю тренировки…</div></div>`
        : '<div class="strength-mobile-empty standalone">У этого клиента пока нет записей в тренировках.</div>'}`;
    bindManagedToolbar("strength", user);
    const mount = document.querySelector("[data-edabalans-admin-user]");
    if (mount && window.EdabalansEmbed) window.EdabalansEmbed.load(mount);
  }

  async function users() {
    const params = new URLSearchParams(location.search);
    const selected = params.get("user");
    if (selected) return person(selected, null);
    setHeading("Люди", "ЕДИНАЯ КАРТОЧКА");
    loading();
    const q = params.get("q") || "";
    const rows = await api(`/admin/api/users?limit=250&q=${encodeURIComponent(q)}`);
    root.innerHTML = `<div class="admin-toolbar"><input class="admin-filter" id="people-filter" value="${esc(q)}" placeholder="Имя, email или Telegram"><button class="admin-action" id="people-search">Найти</button></div><div class="admin-list">${rows.map((user) => personButton(user, `/admin/users?user=${user.id}`)).join("") || '<div class="admin-empty">Люди не найдены</div>'}</div>`;
    bindPersonButtons();
    const search = () => { const value = document.getElementById("people-filter").value.trim(); location.href = `/admin/users${value ? `?q=${encodeURIComponent(value)}` : ""}`; };
    document.getElementById("people-search").onclick = search;
    document.getElementById("people-filter").addEventListener("keydown", (event) => { if (event.key === "Enter") search(); });
  }

  function applicationUserHref(code, userId) {
    const params = new URLSearchParams();
    if (userId) params.set("user", userId);
    if (pageParams.get("view") === "apps") params.set("view", "apps");
    if (code === "strength" && strengthMobileMode) params.set("mobile", "1");
    return `/admin/${code}${params.size ? "?" + params : ""}`;
  }

  function standaloneApplicationHref(code, userId) {
    const url = new URL({strength: "/training", dqs: "/dqs", metabolism: "/metabolism", recipes: "/recipes", account: "/lk"}[code], document.body.dataset.publicSite || location.origin);
    if (userId) url.searchParams.set(code === "account" ? "account_user" : "app_user", userId);
    return esc(url.href);
  }

  function applicationUserStatus(code, user) {
    if (user.has_state) return summaryText(code, user.summary || {});
    if (user.has_access) return "доступ есть, приложение ещё не открывалось";
    return "нет доступа и данных";
  }

  function applicationUserRows(code, users) {
    return users.map((user) => `
      <button class="admin-app-person ${user.has_state ? "started" : ""}" type="button" data-user-id="${esc(user.user_id)}">
        <span class="admin-app-person-copy"><strong>${esc(user.display_name || user.email || "Без имени")}</strong><small>${esc(user.email || "email не указан")}</small></span>
        <span class="admin-app-person-state">${esc(applicationUserStatus(code, user))}</span>
        <span class="admin-app-person-open">Открыть →</span>
      </button>`).join("") || '<div class="admin-empty compact">Ничего не найдено</div>';
  }

  function bindApplicationUserRows(container, code) {
    container.querySelectorAll("[data-user-id]").forEach((button) => button.addEventListener("click", () => {
      location.href = applicationUserHref(code, button.dataset.userId);
    }));
  }

  function managedApplicationToolbar(code, user = {}) {
    const app = code !== "client-diary";
    const name = user.display_name === user.email ? "" : user.display_name;
    const label = (app ? [user.email, name || user.telegram_username].filter(Boolean).join(" · ") : user.email || name) || "Выбрать клиента";
    const applicationsMode = pageParams.get("view") === "apps";
    const standaloneUser = applicationsMode && pageParams.get("own") === "1" ? undefined : user.id;
    return `
      <section class="admin-managed-toolbar admin-client-toolbar ${code === "strength" ? "admin-strength-toolbar" : ""} ${app ? "admin-product-toolbar" : ""}" aria-label="Клиент и приложение">
        <button class="ed-client-button" id="admin-managed-person" type="button" aria-haspopup="dialog" aria-label="Выбрать клиента" title="${esc(user.display_name || label)}"><span>${esc(label)}</span></button>
        <div class="ed-anchored-app-switch"><button class="admin-client-app-button${app ? " ed-product-switch-trigger" : ""}" id="admin-managed-app" type="button" aria-expanded="false" aria-label="Выбрать приложение" title="${esc(clientApps[code])}"><span>${esc(code === "metabolism" ? "Метаболизм" : clientApps[code])}</span></button></div>
        <template data-admin-app-menu><div><nav aria-label="Приложения">${app ? `<a data-app-menu-icon="account" href="${standaloneApplicationHref("account", standaloneUser)}">Личный кабинет</a>` : ""}${Object.entries(clientApps).map(([key, name]) => {
            const useStandalone = applicationsMode && key !== "client-diary" && key !== code;
            const href = useStandalone ? standaloneApplicationHref(key, standaloneUser) : applicationUserHref(key, user.id);
            return `<a data-app-menu-icon="${key}" href="${href}"${key === code ? ' aria-current="page"' : ""}${useStandalone && standaloneUser ? ` data-open-app="${key}"` : ""}>${esc(name)}</a>`;
          }).join("")}
          <a data-app-menu-icon="recipes" href="${standaloneApplicationHref("recipes", standaloneUser)}">Рецепты</a>
          ${app ? "" : `<a data-app-menu-icon="account" href="${standaloneApplicationHref("account", standaloneUser)}">Личный кабинет</a>`}
          ${user.id ? `<a data-app-menu-icon="dashboard" href="/admin/client-board/?user=${encodeURIComponent(user.id)}">CRM</a>` : ""}
          ${code === "strength" && user.id ? '<a class="admin-managed-back" data-app-menu-icon="strength" href="/admin/strength">Все клиенты в «Силовых»</a>' : ""}
          </nav><p role="status"></p>
        </div></template>
      </section>`;
  }

  function bindManagedToolbar(code, user = {}, maySwitch = () => window.EdabalansAppContext?.canSwitchClient?.() !== false) {
    const toolbar = root.querySelector(".admin-client-toolbar");
    const menuTemplate = toolbar.querySelector("[data-admin-app-menu]");
    const appButton = toolbar.querySelector("#admin-managed-app");
    const button = toolbar.querySelector("#admin-managed-person");
    const appKey = code === "client-diary" ? "dashboard" : code;
    let bindManagedApplicationMenu;
    let pickerRequest;
    function loadPicker() {
      return pickerRequest ||= import("/assets/app-client-picker.mjs?v=20261216-dismiss-first").then(({ mount, bindApplicationMenu }) => {
        const picker = mount(toolbar, appKey, {
          can_manage: true, selected: { user_id: user.id }
        }, location.origin, {
          button, maySwitch, navigate: (id) => location.assign(applicationUserHref(code, id))
        });
        bindManagedApplicationMenu = trigger => {
          bindApplicationMenu(trigger, appKey, appButton.textContent.trim(), close => {
            const menu = menuTemplate.content.firstElementChild.cloneNode(true);
            const status = menu.querySelector("[role=status]");
            let opening = false;
            menu.addEventListener("click", async event => {
              const link = event.target.closest("a");
              if (!link) return;
              if (link.hasAttribute("aria-current")) { event.preventDefault(); close(); return; }
              if (opening || !maySwitch()) {
                event.preventDefault();
                if (!opening) status.textContent = "Сначала сохраните текущие изменения.";
                return;
              }
              if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
              event.preventDefault();
              opening = true;
              status.textContent = "Открываю…";
              try {
                if (link.dataset.openApp) {
                  const path = `/admin/api/apps/${link.dataset.openApp}/users/${encodeURIComponent(user.id)}`;
                  const detail = await api(path, {cache: "no-store"});
                  if (!detail.has_state) await api(path + "/open", {method: "POST"});
                }
                await picker.finishFavoriteWrites();
                if (menu.isConnected && maySwitch()) location.assign(link.href);
              } catch (error) { status.textContent = error.message; }
              finally { opening = false; }
            });
            return menu;
          });
        };
        bindManagedApplicationMenu(appButton);
        return picker;
      }).catch(error => { pickerRequest = null; throw error; });
    }
    async function openManagedClient(trigger) {
      if (trigger.disabled) return;
      if (toolbar.nextElementSibling?.classList.contains("admin-client-picker-error")) toolbar.nextElementSibling.remove();
      trigger.disabled = true;
      try {
        const picker = await loadPicker();
        trigger.disabled = false;
        if (trigger.isConnected) await picker.open(trigger);
      } catch {
        pickerRequest = null;
        trigger.disabled = false;
        if (trigger.isConnected && code !== "strength") {
          window.alert("Не удалось открыть список клиентов. Попробуйте ещё раз.");
        } else if (trigger.isConnected) {
          const status = document.createElement("p");
          status.className = "admin-client-picker-error";
          status.setAttribute("role", "alert");
          status.textContent = "Не удалось открыть список клиентов. Попробуйте ещё раз.";
          toolbar.after(status);
        }
      }
    }
    button.onclick = () => openManagedClient(button);
    appButton.onclick = () => loadPicker().then(() => { if (appButton.isConnected) appButton.click(); }).catch(error => console.warn(error));
    loadPicker().catch(() => {});
    if (code === "strength") {
      root.querySelector(".admin-managed-app")?.addEventListener("click", event => {
        const trigger = event.target.closest("[data-template-client]");
        if (trigger) openManagedClient(trigger);
        const appTrigger = event.target.closest("[data-strength-managed-app]");
        if (appTrigger && !appTrigger.onclick) {
          loadPicker().then(() => {
            if (!appTrigger.isConnected || appTrigger.onclick) return;
            bindManagedApplicationMenu(appTrigger);
            appTrigger.click();
          }).catch(error => console.warn(error));
        }
      });
    }
  }

  async function managedApplicationPerson(id, code) {
    setHeading(labels[code], "АДМИНИСТРАТИВНЫЙ РЕЖИМ");
    loading();
    const detail = await api(`/admin/api/apps/${code}/users/${id}`);
    const stage = detail.has_state
      ? `<div class="admin-managed-app" data-edabalans-external-admin-toolbar data-edabalans-app="${code}" data-edabalans-admin-user="${esc(detail.user.id)}" data-edabalans-account-url="${esc(applicationUserHref(code, detail.user.id))}"><div class="admin-empty">Загружаю приложение…</div></div>`
      : `<section class="admin-managed-empty"><strong>${esc(labels[code])} ещё не открывался</strong><p>${detail.has_access ? "Доступ у человека есть. Начальное состояние появится только после явного открытия." : "У человека нет действующего доступа к этому приложению."}</p>${detail.has_access ? '<button class="admin-action" id="admin-open-app" type="button">Открыть приложение</button>' : ""}</section>`;
    root.innerHTML = `${managedApplicationToolbar(code, detail.user)}${stage}`;
    bindManagedToolbar(code, detail.user);
    const openButton = document.getElementById("admin-open-app");
    if (openButton) openButton.addEventListener("click", async () => {
      openButton.disabled = true;
      openButton.textContent = "Открываю…";
      try {
        await api(`/admin/api/apps/${code}/users/${id}/open`, { method: "POST" });
        await managedApplicationPerson(id, code);
      } catch (error) {
        openButton.disabled = false;
        openButton.textContent = "Открыть приложение";
        failure(error);
      }
    });
    const mount = document.querySelector("[data-edabalans-admin-user]");
    if (mount && window.EdabalansEmbed) window.EdabalansEmbed.load(mount);
  }

  async function application(code) {
    const selected = new URLSearchParams(location.search).get("user");
    if (selected) return managedApplicationPerson(selected, code);
    setHeading(labels[code], "ПРИЛОЖЕНИЕ");
    loading();
    const result = await api(`/admin/api/apps/users?app_code=${code}`);
    root.innerHTML = `
      ${managedApplicationToolbar(code)}
      <div class="admin-app-directory-head"><h1>${esc(labels[code])}</h1><label><input id="admin-app-directory-search" type="search" aria-label="Поиск человека" placeholder="Имя или email"></label></div>
      <div class="admin-app-directory-list">${applicationUserRows(code, result.users || [])}</div>`;
    const list = root.querySelector(".admin-app-directory-list");
    bindManagedToolbar(code);
    const input = document.getElementById("admin-app-directory-search");
    let requestNumber = 0;
    let timer = null;
    bindApplicationUserRows(list, code);
    input.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        const currentRequest = ++requestNumber;
        const q = input.value.trim();
        try {
          const next = await api(`/admin/api/apps/users?app_code=${code}${q ? `&q=${encodeURIComponent(q)}` : ""}`);
          if (currentRequest !== requestNumber) return;
          list.innerHTML = applicationUserRows(code, next.users || []);
          bindApplicationUserRows(list, code);
        } catch (error) {
          if (currentRequest === requestNumber) list.innerHTML = `<div class="admin-error">${esc(error.message)}</div>`;
        }
      }, 220);
    });
  }

  function switcher(user, modules, context) {
    const items = [
      { code: "crm", label: "CRM", exists: true, href: `/admin/client-board/?user=${user.id}` },
      ...["dqs", "strength", "metabolism"].map((code) => ({ code, label: labels[code], exists: modules[code].exists || modules[code].has_access, hasState: modules[code].exists, href: `/admin/${code}?user=${user.id}` })),
      { code: "telegram", label: "Telegram", exists: modules.telegram.exists, href: `/bot?view=contacts&user=${user.id}` }
    ];
    return `<div class="admin-switcher">${items.map((item) => `<a class="admin-switch ${item.exists ? "exists" : ""} ${context === item.code ? "active" : ""}" href="${item.exists ? esc(item.href) : "#"}"><b>${esc(item.label)}</b><small>${item.hasState === false ? "доступ есть, данных нет" : item.exists ? "Открыть данные" : "недоступно"}</small></a>`).join("")}</div>`;
  }

  async function person(id, context) {
    setHeading("Карточка человека", "ЕДИНЫЙ USER_ID");
    loading();
    let user;
    let moduleResult;
    let appDetail;
    if (context) {
      [moduleResult, appDetail] = await Promise.all([
        api(`/admin/api/users/${id}/modules`),
        api(`/admin/api/apps/${context}/users/${id}`)
      ]);
      user = { ...appDetail.user, emails: [{ email: appDetail.user.email }], purchase_count: 0, accesses: [] };
    } else {
      [user, moduleResult] = await Promise.all([
        api(`/admin/api/users/${id}`),
        api(`/admin/api/users/${id}/modules`)
      ]);
    }
    const modules = moduleResult.modules;
    const email = user.emails[0] && user.emails[0].email;
    if (context === "strength" && strengthMobileMode) {
      renderStrengthMobilePerson({ ...user, email }, appDetail);
      return;
    }
    root.innerHTML = `
      <div class="admin-mode-banner"><div><strong>Административный режим</strong><span>Вы работаете с профилем ${esc(user.display_name || email || "без имени")}</span></div><button class="admin-action alt" id="admin-back" type="button">Сменить профиль</button></div>
      <div class="admin-profile-head"><div class="admin-profile-id"><div class="admin-avatar">${esc((user.display_name || email || "?").charAt(0).toUpperCase())}</div><div><h2>${esc(user.display_name || email || "Без имени")}</h2><p>${esc(email || "email не указан")} · ${esc(user.id)}</p></div></div><div class="admin-badges">${context ? `<span class="admin-badge">${appDetail.has_access ? "доступ есть" : "нет доступа"}</span><span class="admin-badge ${appDetail.has_state ? "" : "off"}">${appDetail.has_state ? "данные есть" : "данных нет"}</span>` : `<span class="admin-badge">${user.purchase_count} покупок</span><span class="admin-badge">${user.accesses.filter((item) => !item.revoked_at).length} доступов</span>`}</div></div>
      ${switcher(user, modules, context || "users")}
      <div class="admin-detail-grid ${context ? "app-context" : ""}">
        <article class="admin-card"><h3>${context ? labels[context] : "Сводка по приложениям"}</h3><div id="admin-app-panel">${context ? appDetails(context, appDetail) : moduleOverview(modules)}</div></article>
        <article class="admin-card"><h3>Быстрые переходы</h3><div class="admin-links"><a class="admin-action alt" href="/admin/client-board/?user=${user.id}">Карточка CRM</a>${modules.telegram.exists ? `<a class="admin-action alt" href="/bot?view=contacts&user=${user.id}">Пользователь в боте</a>` : ""}${modules.dqs.exists || modules.dqs.has_access ? `<a class="admin-action alt" href="/admin/dqs?user=${user.id}">DQS</a>` : ""}${modules.strength.exists || modules.strength.has_access ? `<a class="admin-action alt" href="/admin/strength?user=${user.id}">Силовые</a>` : ""}${modules.metabolism.exists || modules.metabolism.has_access ? `<a class="admin-action alt" href="/admin/metabolism?user=${user.id}">Метаболизм</a>` : ""}</div><div class="admin-note" style="margin-top:14px">В DQS, силовых и метаболизме изменения выполняются тем же интерфейсом, который видит человек, и записываются в журнал.</div></article>
      </div><div class="admin-footer">Все разделы связаны одним users.id; данные не копируются между приложениями.</div>`;
    document.getElementById("admin-back").onclick = () => { location.href = context ? `/admin/${context}` : "/admin/users"; };
    const openButton = document.getElementById("admin-open-app");
    if (openButton) openButton.onclick = async () => {
      openButton.disabled = true;
      openButton.textContent = "Открываю…";
      try {
        await api(`/admin/api/apps/${context}/users/${id}/open`, { method: "POST" });
        await person(id, context);
      } catch (error) {
        failure(error);
      }
    };
    if (["dqs", "strength", "metabolism"].includes(context) && appDetail.has_state) {
      const mount = document.querySelector("[data-edabalans-admin-user]");
      if (mount && window.EdabalansEmbed) window.EdabalansEmbed.load(mount);
    }
  }

  function moduleOverview(modules) {
    return `<div class="admin-rows">${["dqs", "strength", "metabolism"].map((code) => `<div class="admin-row"><span>${labels[code]}</span><b>${modules[code].exists ? summaryText(code, modules[code].summary) : modules[code].has_access ? "доступ есть, данных нет" : "нет доступа"}</b></div>`).join("")}<div class="admin-row"><span>Telegram</span><b>${modules.telegram.exists ? `@${esc(modules.telegram.username || "без username")}` : "не связан"}</b></div></div>`;
  }

  function appDetails(code, detail) {
    if (!detail.has_state) {
      return `<div class="admin-empty compact">Данных пока нет.</div>${detail.has_access ? '<button class="admin-action" id="admin-open-app" type="button">Открыть приложение</button><p class="admin-help">Начальное состояние будет создано только после этого действия.</p>' : '<div class="admin-note">У человека нет действующего доступа к приложению.</div>'}`;
    }
    const state = detail.state;
    if (["dqs", "strength", "metabolism"].includes(code)) return `<div data-edabalans-app="${code}" data-edabalans-admin-user="${esc(detail.user.id)}" data-edabalans-account-url="/admin/${code}"><div class="admin-empty">Загружаю приложение…</div></div>`;
    const summary = state.summary;
    let rows;
    if (code === "strength") rows = [["Тренировок", summary.sessions], ["Заполненных", summary.filled_sessions], ["Последняя дата", summary.last_date || "—"], ["Скрыто упражнений", summary.hidden_exercises]];
    else rows = [["Сохранено вариантов", summary.saved_variants], ["Активный вариант", summary.active_variant], ["Версия формулы", summary.formula_version]];
    return `<div class="admin-kpis">${rows.slice(0, 3).map(([key, value]) => `<div class="admin-kpi"><small>${esc(key)}</small><b>${esc(value)}</b></div>`).join("")}</div><div class="admin-rows" style="margin-top:10px">${rows.slice(3).map(([key, value]) => `<div class="admin-row"><span>${esc(key)}</span><b>${esc(value)}</b></div>`).join("")}<div class="admin-row"><span>Обновлено</span><b>${date(state.updated_at)}</b></div><div class="admin-row"><span>Версия состояния</span><b>${state.version}</b></div></div>`;
  }

  function dqsPortionScore(index, portions) {
    const scores = dqsCategories[index][1];
    const value = Math.max(0, Number(portions || 0));
    const whole = Math.floor(value);
    let total = 0;
    for (let position = 1; position <= Math.min(whole, scores.length); position += 1) total += scores[position - 1];
    total += Math.max(0, whole - scores.length) * scores.at(-1);
    const fraction = value - whole;
    if (fraction) total += fraction * scores[Math.min(whole + 1, scores.length) - 1];
    return total;
  }

  function dqsCategoryScore(day, index) {
    const diversity = [0, 1, 2, 3, 4, 8].includes(index) && Array.isArray(day.d) && day.d[index] === true ? 1 : 0;
    return dqsPortionScore(index, Array.isArray(day.p) ? day.p[index] : 0) + diversity;
  }

  function dqsDayScore(day) {
    return dqsCategories.reduce((total, _, index) => total + dqsCategoryScore(day, index), 0);
  }

  function dqsEntryDate(startDate, dayNumber) {
    if (!startDate) return "";
    const value = new Date(`${startDate}T00:00:00Z`);
    if (!Number.isFinite(value.getTime())) return "";
    value.setUTCDate(value.getUTCDate() + dayNumber - 1);
    return value.toISOString().slice(0, 10);
  }

  function dqsAnalytics(data, period, customRange = {}) {
    const days = data && data.days && typeof data.days === "object" ? data.days : {};
    const entries = Object.keys(days).map((key) => ({ number: Number(key), day: days[key], date: dqsEntryDate(data.start_date, Number(key)) })).filter((entry) => entry.number >= 1 && entry.number <= 30 && entry.day && Array.isArray(entry.day.p)).sort((a, b) => a.number - b.number);
    const selected = period === "custom"
      ? entries.filter((entry) => (!customRange.from || entry.date >= customRange.from) && (!customRange.to || entry.date <= customRange.to))
      : entries.slice(-Number(period));
    const scores = selected.map((entry) => dqsDayScore(entry.day));
    const average = scores.length ? scores.reduce((sum, value) => sum + value, 0) / scores.length : null;
    const lastSeven = scores.slice(-7);
    const lastAverage = lastSeven.length ? lastSeven.reduce((sum, value) => sum + value, 0) / lastSeven.length : null;
    const categoryRows = dqsCategories.map((category, index) => {
      const portions = selected.length ? selected.reduce((sum, entry) => sum + Number(entry.day.p[index] || 0), 0) / selected.length : 0;
      const points = selected.length ? selected.reduce((sum, entry) => sum + dqsCategoryScore(entry.day, index), 0) / selected.length : 0;
      return `<div class="dqs-admin-category"><span>${esc(category[0])}</span><b>${portions.toFixed(1)} порц.</b><em>${points >= 0 ? "+" : ""}${points.toFixed(1)}</em></div>`;
    }).join("");
    const min = scores.length ? Math.min(...scores, 0) : 0;
    const max = scores.length ? Math.max(...scores, 1) : 1;
    const chart = selected.map((entry) => {
      const score = dqsDayScore(entry.day);
      const height = Math.max(8, ((score - min) / Math.max(1, max - min)) * 92);
      return `<div class="dqs-admin-bar" title="День ${entry.number}: ${score.toFixed(1)}"><i style="height:${height}px"></i><small>${entry.number}</small></div>`;
    }).join("");
    const feed = selected.slice().reverse().map((entry) => {
      const portions = dqsCategories.map((category, index) => Number(entry.day.p[index] || 0) ? `${category[0]} ${Number(entry.day.p[index])}` : "").filter(Boolean).join(" · ");
      return `<div class="dqs-admin-feed"><div><b>День ${entry.number}</b><small>${esc(entry.date || "дата не задана")}</small><p>${esc(portions || "порции не указаны")}</p></div><strong>${dqsDayScore(entry.day).toFixed(1)}</strong></div>`;
    }).join("");
    const matrixHead = dqsCategories.map((category) => `<th>${esc(category[0])}</th>`).join("");
    const matrixRows = selected.map((entry) => `<tr><th>День ${entry.number}</th>${dqsCategories.map((_, index) => `<td>${dqsCategoryScore(entry.day, index).toFixed(1)}</td>`).join("")}</tr>`).join("");
    const bounds = entries.length ? { from: entries[0].date, to: entries[entries.length - 1].date } : { from: "", to: "" };
    return `<div class="dqs-admin-periods">${[7,14,30].map((value) => `<button class="${period === value ? "active" : ""}" data-dqs-period="${value}">${value} дней</button>`).join("")}<button class="${period === "custom" ? "active" : ""}" data-dqs-period="custom">Период</button><input data-dqs-from type="date" value="${esc(customRange.from || bounds.from)}"><input data-dqs-to type="date" value="${esc(customRange.to || bounds.to)}"></div><div class="admin-kpis"><div class="admin-kpi"><small>СТАРТ</small><b>${esc(data.start_date || "—")}</b></div><div class="admin-kpi"><small>ЗАПОЛНЕНО</small><b>${entries.length} / 30</b></div><div class="admin-kpi"><small>СРЕДНИЙ DQS</small><b>${average === null ? "—" : average.toFixed(1)}</b></div></div><div class="admin-row"><span>Последние 7 заполненных дней</span><b>${lastAverage === null ? "—" : lastAverage.toFixed(1)}</b></div><h4 class="dqs-admin-title">Динамика по дням</h4><div class="dqs-admin-chart">${chart || '<div class="admin-empty">Нет заполненных дней</div>'}</div><h4 class="dqs-admin-title">Средние по категориям</h4><div class="dqs-admin-categories">${categoryRows}</div><details class="dqs-admin-matrix"><summary>Матрица баллов по дням</summary><div><table><thead><tr><th>День</th>${matrixHead}</tr></thead><tbody>${matrixRows}</tbody></table></div></details><h4 class="dqs-admin-title">Лента заполнений</h4><div>${feed || '<div class="admin-empty">Нет данных</div>'}</div>`;
  }

  function bindDqsPeriods(detail) {
    document.querySelectorAll("[data-dqs-period]").forEach((button) => button.addEventListener("click", () => {
      const value = button.dataset.dqsPeriod;
      const range = { from: document.querySelector("[data-dqs-from]").value, to: document.querySelector("[data-dqs-to]").value };
      document.getElementById("admin-app-panel").innerHTML = dqsAnalytics(detail.state.data, value === "custom" ? "custom" : Number(value), range);
      bindDqsPeriods(detail);
    }));
    document.querySelectorAll("[data-dqs-from],[data-dqs-to]").forEach((input) => input.addEventListener("change", () => {
      const range = { from: document.querySelector("[data-dqs-from]").value, to: document.querySelector("[data-dqs-to]").value };
      document.getElementById("admin-app-panel").innerHTML = dqsAnalytics(detail.state.data, "custom", range);
      bindDqsPeriods(detail);
    }));
  }

  const contentNumber = (value) => value == null ? "—" : new Intl.NumberFormat("ru-RU").format(value);

  function contentEntity(entity) {
    const text = esc(entity.text || "");
    if (entity.type === "link" || entity.type === "text_link") {
      const href = entity.href || entity.text;
      return href ? `<a href="${esc(href)}" target="_blank" rel="noopener">${text}</a>` : text;
    }
    if (entity.type === "bold") return `<strong>${text}</strong>`;
    if (entity.type === "italic") return `<em>${text}</em>`;
    if (entity.type === "underline") return `<u>${text}</u>`;
    if (entity.type === "strikethrough") return `<s>${text}</s>`;
    if (entity.type === "blockquote") return `<span class="content-quote">${text}</span>`;
    return text;
  }

  function contentMedia(media, index) {
    const label = media.type === "video_file" || media.type === "video" ? "Видео" : media.type === "photo" || media.type === "image" ? "Изображение" : "Медиа";
    const href = media.source_url || media.preview_url;
    return `<div class="content-media-marker"><b>▧ ${label} ${index + 1}</b><span>${href ? `<a href="${esc(href)}" target="_blank" rel="noopener">Открыть вложение ↗</a>` : "Файл не копировался; позиция сохранена"}</span></div>`;
  }

  function contentBody(item) {
    if (!item.blocks || !item.blocks.length) return `<div class="content-post-text">${esc(item.text || "Текст ещё не импортирован")}</div>`;
    const mediaByMessage = new Map();
    item.media.forEach((media, index) => {
      const id = media.metadata && media.metadata.telegram_message_id;
      if (id != null) mediaByMessage.set(String(id), [...(mediaByMessage.get(String(id)) || []), [media, index]]);
    });
    const used = new Set();
    const blocks = item.blocks.map((block) => {
      const entities = block.entities || block.segments || [];
      const text = entities.length ? entities.map(contentEntity).join("") : esc(block.text || "");
      const positions = Array.isArray(block.media_positions) ? block.media_positions : [];
      const attached = positions.map((position) => [item.media[position], position]).filter(([media]) => media);
      (mediaByMessage.get(String(block.message_id)) || []).forEach((pair) => attached.push(pair));
      attached.forEach(([, index]) => used.add(index));
      const poll = block.poll ? `<div class="content-poll"><b>${esc(block.poll.question || "Опрос")}</b>${(block.poll.answers || []).map((answer) => `<span>${esc(answer)}</span>`).join("")}</div>` : "";
      return `<div class="content-block">${text ? `<div>${text}</div>` : ""}${poll}${attached.map(([media, index]) => contentMedia(media, index)).join("")}</div>`;
    }).join("");
    const remaining = item.media.map((media, index) => used.has(index) ? "" : contentMedia(media, index)).join("");
    return `<div class="content-post-text">${blocks}${remaining}</div>`;
  }

  function contentMetricCards(metrics) {
    const reactions = (metrics.emotions || []).reduce((sum, item) => sum + Number(item.count || 0), 0);
    const cards = [
      ["Просмотры", metrics.views], ["Рейтинг", metrics.rating], ["Плюсы", metrics.pluses],
      ["Минусы", metrics.minuses], ["Сохранения", metrics.saves],
      ["Комментарии", metrics.comments_reported], ["Реакции", reactions || null],
      ["Репосты", metrics.details && metrics.details.forwards]
    ];
    return `<div class="content-metrics">${cards.map(([label, value]) => `<div><small>${label}</small><b>${contentNumber(value)}</b></div>`).join("")}</div>`;
  }

  async function contentComments(item) {
    if (item.source !== "pikabu") return "";
    const comments = await api(`/admin/api/content/items/${encodeURIComponent(item.id)}/comments`);
    const reported = item.metrics.comments_reported;
    return `<article class="admin-card content-comments"><div class="content-comments-head"><div><h3>Комментарии</h3><p>Загружено ${comments.length}${reported == null ? "" : ` из ${reported}`}</p></div><a class="admin-action alt" href="${esc(item.canonical_url)}#comments" target="_blank" rel="noopener">Открыть на Pikabu ↗</a></div>${comments.length ? comments.map((comment) => `<div class="content-comment ${comment.is_owner_comment ? "owner" : ""}" style="--depth:${Math.min(comment.depth || 0, 6)}"><div><b>${esc(comment.author_name || "Без имени")}</b><span>${date(comment.published_at)} · рейтинг ${contentNumber(comment.rating)}</span></div><p>${esc(comment.text)}</p>${comment.permalink ? `<a href="${esc(comment.permalink)}" target="_blank" rel="noopener">Комментарий ↗</a>` : ""}</div>`).join("") : '<div class="admin-empty compact">Тексты комментариев ещё не собраны. Число комментариев и ссылка на обсуждение доступны выше.</div>'}</article>`;
  }

  async function contentCatalog() {
    const params = new URLSearchParams(location.search);
    const selected = params.get("item");
    setHeading("Каталог статей", "АВТОРСКИЕ МАТЕРИАЛЫ");
    loading();
    if (selected) {
      const item = await api(`/admin/api/content/items/${encodeURIComponent(selected)}`);
      const recommendations = { present: "Есть ссылки на другие материалы", mentioned_without_links: "Упомянуты без ссылок", absent: "Не упомянуты", review: "Нужно проверить" };
      const links = item.links.map((link) => `<div class="content-link"><b>${esc(link.text || link.type || "Ссылка")}</b><a href="${esc(link.url)}" target="_blank" rel="noopener">${esc(link.url)}</a></div>`).join("") || '<div class="admin-empty compact">Ссылок нет</div>';
      root.innerHTML = `
        <button class="admin-back" id="admin-back">← Назад к каталогу</button>
        <div class="admin-profile-head"><div class="admin-profile-id"><div><h2>${esc(item.title)}</h2><p>${item.source === "pikabu" ? "Pikabu" : "Telegram"} · ${date(item.published_at)} · ID ${esc(item.external_id)}</p></div></div><div class="admin-actions">${item.app_deep_link ? `<a class="admin-action" href="${esc(item.app_deep_link)}">Открыть в Telegram</a>` : ""}<a class="admin-action alt" href="${esc(item.canonical_url)}" target="_blank" rel="noopener">Оригинал ↗</a></div></div>
        <div class="admin-detail-grid content-detail-grid">
          <article class="admin-card"><h3>Текст</h3>${contentBody(item)}</article>
          <article class="admin-card"><h3>Разметка</h3><div class="content-primary-link"><small>ОРИГИНАЛ</small><a href="${esc(item.canonical_url)}" target="_blank" rel="noopener">${esc(item.canonical_url)} ↗</a></div>${contentMetricCards(item.metrics)}<div class="content-section"><h4>CTA</h4>${item.cta_url ? `<b>${esc(item.cta_text || "CTA")}</b><a class="content-visible-url" href="${esc(item.cta_url)}" target="_blank" rel="noopener">${esc(item.cta_url)}</a>` : '<span class="admin-help">Нет CTA</span>'}</div><div class="admin-rows"><div class="admin-row"><span>Рекомендации</span><b>${esc(recommendations[item.recommendations_status] || item.recommendations_status)}</b></div><div class="admin-row"><span>Медиа</span><b>${item.media.length} вложений</b></div><div class="admin-row"><span>Ссылки</span><b>${item.links.length}</b></div></div><div class="content-section"><h4>Ссылки из поста</h4>${links}</div></article>
        </div><div id="content-comments"></div>`;
      document.getElementById("admin-back").onclick = () => { location.href = `/admin/content?source=${encodeURIComponent(item.source)}`; };
      document.getElementById("content-comments").innerHTML = await contentComments(item);
      return;
    }
    const q = params.get("q") || "";
    const source = ["pikabu", "telegram"].includes(params.get("source")) ? params.get("source") : "pikabu";
    const sort = params.get("sort") || "date";
    const hasLinks = params.get("links") || "";
    const [summary, rows] = await Promise.all([
      api("/admin/api/content/summary"),
      api(`/admin/api/content/items?limit=1000&q=${encodeURIComponent(q)}&source=${source}&sort=${encodeURIComponent(sort)}&has_links=${encodeURIComponent(hasLinks)}`)
    ]);
    const navUrl = (nextSource) => `/admin/content?source=${nextSource}`;
    root.innerHTML = `
      <div class="content-source-tabs"><a class="${source === "pikabu" ? "active" : ""}" href="${navUrl("pikabu")}">Pikabu <b>${summary.by_source.pikabu || 0}</b></a><a class="${source === "telegram" ? "active" : ""}" href="${navUrl("telegram")}">Telegram <b>${summary.by_source.telegram || 0}</b></a></div>
      <div class="admin-toolbar content-toolbar"><input class="admin-filter" id="content-filter" value="${esc(q)}" placeholder="Заголовок или ID поста"><select id="content-sort"><option value="date">По дате</option><option value="views">По просмотрам</option><option value="likes">По лайкам / реакциям</option><option value="rating">По рейтингу</option><option value="comments">По комментариям</option><option value="links">По числу ссылок</option></select><select id="content-links"><option value="">Все ссылки</option><option value="yes">Есть ссылки</option><option value="no">Без ссылок</option></select><button class="admin-action" id="content-search">Применить</button></div>
      <div class="admin-list">${rows.map((item) => { const badges = [["просм.", item.views], ["рейтинг", item.rating], ["комм.", item.comments_reported], ["ссылок", item.link_count]].filter(([, value]) => value != null); return `<button class="admin-person content-person" data-content-id="${esc(item.id)}"><div><h3>${esc(item.title)}</h3><p>${date(item.published_at)} · ${esc(item.external_id)}</p></div><div class="content-preview-metrics">${badges.map(([label, value]) => `<span><b>${contentNumber(value)}</b> ${label}</span>`).join("")}<span class="admin-badge ${item.cta_url ? "" : "off"}">${item.cta_url ? "CTA" : "без CTA"}</span></div></button>`; }).join("") || '<div class="admin-empty">В этом источнике материалов пока нет</div>'}</div>`;
    document.getElementById("content-sort").value = sort;
    document.getElementById("content-links").value = hasLinks;
    root.querySelectorAll("[data-content-id]").forEach((button) => button.addEventListener("click", () => { location.href = `/admin/content?source=${source}&item=${encodeURIComponent(button.dataset.contentId)}`; }));
    const search = () => { const next = new URLSearchParams({ source, sort: document.getElementById("content-sort").value }); const value = document.getElementById("content-filter").value.trim(); const links = document.getElementById("content-links").value; if (value) next.set("q", value); if (links) next.set("links", links); location.href = `/admin/content?${next}`; };
    document.getElementById("content-search").onclick = search;
    document.getElementById("content-filter").addEventListener("keydown", (event) => { if (event.key === "Enter") search(); });
  }

  function pricingAmount(value) {
    return value === null || value === undefined ? "" : String(value);
  }

  function tariffCopyEditor(host, loadingAllowed) {
    const endpoint = "/admin/api/product-catalog";
    const fields = [...host.querySelectorAll("[data-tariff-field]")];
    const message = host.querySelector("[data-tariff-status]");
    let catalog;
    let savedTariffs;
    let dirty = false;

    function render() {
      const byCode = new Map(catalog.manifest.tariffs.map(item => [item.code, item]));
      for (const field of fields) {
        const item = byCode.get(field.dataset.tariffCode);
        field.disabled = !item;
        if (item) field.value = item[field.dataset.tariffField];
      }
    }

    async function load() {
      try {
        const next = (await api(endpoint)).active;
        if (dirty || !host.isConnected || (catalog && next.version < catalog.version)) return;
        catalog = next;
        savedTariffs = structuredClone(catalog.manifest.tariffs);
        render();
      } catch (error) {
        if (message) message.textContent = error.message;
      }
    }

    document.addEventListener("product-catalog-saved", (event) => {
      const {source, baseVersion, result} = event.detail;
      if (source !== "products" || !loadingAllowed) return;
      const next = structuredClone(result.active);
      if (dirty) {
        if (catalog.version !== baseVersion || JSON.stringify(savedTariffs) !== JSON.stringify(next.manifest.tariffs)) return;
        next.manifest.tariffs = catalog.manifest.tariffs;
      } else {
        savedTariffs = structuredClone(next.manifest.tariffs);
      }
      catalog = next;
      if (!dirty) render();
    }, {signal: pricingBindings.signal});
    for (const field of fields) {
      field.addEventListener("input", () => {
        const item = catalog.manifest.tariffs.find(tariff => tariff.code === field.dataset.tariffCode);
        item[field.dataset.tariffField] = field.value;
        dirty = JSON.stringify(catalog.manifest.tariffs) !== JSON.stringify(savedTariffs);
        message.textContent = dirty ? "Тексты тарифов изменены" : "";
      });
    }
    function undo() {
      if (!dirty) return;
      catalog.manifest.tariffs = structuredClone(savedTariffs);
      dirty = false;
      render();
      message.textContent = "";
    }

    async function save() {
      if (!dirty) return true;
      try {
        const baseVersion = catalog.version;
        const result = await api(endpoint, {
          method: "PUT", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ expected_version: baseVersion, payload: catalog.manifest }),
        });
        catalog = result.active;
        savedTariffs = structuredClone(catalog.manifest.tariffs);
        dirty = false;
        render();
        message.textContent = "Тексты тарифов сохранены";
        document.dispatchEvent(new CustomEvent("product-catalog-saved", {detail: {source: "tariffs", baseVersion, result}}));
        return true;
      } catch (error) {
        message.textContent = error.message;
        return false;
      }
    }

    if (fields.length && loadingAllowed) load();
    return {dirty: () => dirty, undo, save};
  }

  let pricingMustConfirm = () => false;
  window.addEventListener("beforeunload", (event) => {
    if (!pricingMustConfirm()) return;
    event.preventDefault();
    event.returnValue = "";
  });

  const pricingTabs = document.getElementById("pricing-tabs");
  let showPricingScreen = () => {};
  let productTools = {undo: false, apply: false};
  let priceTools = () => ({});
  function refreshPricingTools() {
    if (!pricingTabs) return;
    const screen = pricingScreen();
    const tools = screen === "products" ? productTools : priceTools(screen);
    for (const action of ["undo", "apply"]) {
      const button = document.getElementById("workspace-" + action);
      const label = tools[action + "Label"] || (action === "undo" ? "Отменить" : "Применить");
      button.disabled = !tools[action];
      button.setAttribute("aria-label", label);
      button.title = tools[action + "Title"] || label;
    }
  }

  function pricingScreen() {
    const screen = new URLSearchParams(location.search).get("section");
    if (location.pathname === "/admin/products") return "products";
    return screen === "products" ? "products" : "upsells";
  }

  if (pricingTabs) {
    document.addEventListener("pricing-toolbar-state", (event) => {
      productTools = event.detail;
      refreshPricingTools();
    });
    for (const action of ["undo", "apply"]) {
      document.getElementById("workspace-" + action).onclick = () => {
        const screen = pricingScreen();
        if (screen === "products") document.dispatchEvent(new CustomEvent("pricing-toolbar-action", {detail: {screen, action}}));
        else priceTools(screen)[action]?.();
      };
    }
    showPricingScreen = () => {
      const screen = pricingScreen();
      const showPrices = screen === "upsells";
      root.parentElement.dataset.screen = screen;
      pricingTabs.previousElementSibling.textContent = showPrices ? "Цены" : "Описания";
      if (!showPrices) {
        document.getElementById("pricing-history")?.close();
        document.getElementById("pricing-help")?.close();
      }
      if (screen !== "products") document.getElementById("catalog-history-dialog")?.close();
      root.hidden = !showPrices;
      for (const panel of document.querySelectorAll("[data-pricing-panel]")) panel.hidden = panel.dataset.pricingPanel !== screen;
      for (const tab of pricingTabs.querySelectorAll("[data-section]")) tab.setAttribute("aria-selected", String(tab.dataset.section === screen));
      const versionTools = root.querySelector("#pricing-version-tools");
      const side = showPrices && root.querySelector("#pricing-matrix-version");
      const dock = side || root.querySelector("#pricing-history");
      if (versionTools && dock) {
        if (side && versionTools.parentElement !== side) side.append(versionTools);
        if (!side && versionTools.nextElementSibling !== dock) dock.before(versionTools);
      }
      refreshPricingTools();
      document.dispatchEvent(new CustomEvent("pricing-screen", {detail: screen}));
    };
    pricingTabs.onclick = (event) => {
      const target = event.target.closest("[data-section]");
      if (!target || target.dataset.section === pricingScreen()) return;
      const address = new URL(location.href);
      address.pathname = "/admin/pricing";
      address.searchParams.set("section", target.dataset.section);
      history.pushState(null, "", address);
      window.scrollTo(0, 0);
      showPricingScreen();
    };
    showPricingScreen();
  }

  function bindPricingTutorial(dialog, opener) {
    const viewport = dialog.querySelector("[data-tour-viewport]");
    const pane = dialog.querySelector(".pricing-tour-pane");
    const prompt = dialog.querySelector(".pricing-tour-prompt");
    const note = dialog.querySelector("#pricing-tour-note");
    const title = note.querySelector("h3");
    const body = note.querySelector("p");
    const points = [...dialog.querySelectorAll("[data-tour-title]")];
    let selected = null;

    function positionNote() {
      note.removeAttribute("data-anchored");
      if (!selected || viewport.clientWidth < 760) return;
      note.dataset.anchored = "";
      const bounds = pane.getBoundingClientRect();
      const marker = selected.getBoundingClientRect();
      const width = note.offsetWidth;
      const height = note.offsetHeight;
      const left = marker.left - bounds.left - width - 12;
      const right = marker.right - bounds.left + 12;
      const above = marker.top - bounds.top - height - 10;
      const below = Math.max(marker.bottom - bounds.top + 10, viewport.clientHeight * 0.2);
      const lastX = bounds.width - width - 8;
      const lastY = viewport.clientHeight - height - 8;
      const markers = points.map(point => point.getBoundingClientRect());
      const gap = 6;
      for (const [candidateX, candidateY] of [[left, below], [right, below], [left, above], [right, above]]) {
        const x = Math.max(8, Math.min(candidateX, lastX));
        const y = Math.max(8, Math.min(candidateY, lastY));
        if (markers.some(rect => rect.left - gap < bounds.left + x + width &&
          rect.right + gap > bounds.left + x && rect.top - gap < bounds.top + y + height &&
          rect.bottom + gap > bounds.top + y)) continue;
        note.style.setProperty("--note-left", `${x}px`);
        note.style.setProperty("--note-top", `${y}px`);
        return;
      }
      note.removeAttribute("data-anchored");
    }

    function showNote(point) {
      selected?.setAttribute("aria-pressed", "false");
      selected = point;
      prompt.hidden = Boolean(selected);
      note.hidden = !selected;
      if (selected) {
        selected.setAttribute("aria-pressed", "true");
        title.textContent = `${selected.textContent}. ${selected.dataset.tourTitle}`;
        body.textContent = selected.dataset.tourNote;
      }
      positionNote();
    }

    opener.onclick = () => {
      showNote(null);
      dialog.showModal();
      dialog.scrollTop = 0;
    };
    for (const point of points) point.onclick = () => showNote(selected === point ? null : point);
    note.querySelector("button").onclick = () => {
      const point = selected;
      showNote(null);
      point?.focus({preventScroll:true});
    };
    window.addEventListener("resize", positionNote, {signal: pricingBindings.signal});
  }

  const pricingScenario = {tariff: null, extras: new Set()};

  function bindPricingPreview(payload, selected, currentScenarioSettings, stageHeadings) {
    const host = document.getElementById("pricing-preview-content");
    if (!host) return;
    const products = payload.offer_preview_products || [];
    if (!products.length) {
      root.querySelector(".pricing-scenario-status").textContent = "Список продуктов недоступен.";
      return;
    }
    const tariffLabels = {
      MASTERCLASS_BASIC: "Минимальный", MASTERCLASS_RECIPES: "Обсуждения", MASTERCLASS_CONSULT: "Консультация",
    };
    const knownTariffs = payload.offer_preview_tariffs || {};
    const presets = (selected.entries || [])
      .filter(entry => entry.section === "site_tariffs" && Object.hasOwn(tariffLabels, entry.product_code))
      .map(entry => ({
        code: entry.product_code, entryCode: entry.code, name: payload.tariff_names?.[entry.product_code] || entry.name,
        label: tariffLabels[entry.product_code], amount: entry.sale_amount,
        owned: new Set([...(knownTariffs[entry.product_code] || []),
          ...products.filter(product => product.resource && (entry.resource_codes || []).includes(product.resource)).map(product => product.code)]),
      }));
    host.innerHTML = `<div class="pricing-purchase-group" role="group" aria-label="Тариф для проверки">
      <strong>Тариф для проверки</strong><div class="pricing-purchase-options">${presets.map(item =>
        `<label title="${esc(item.name)}"><input type="checkbox" name="tariff" value="${esc(item.code)}"
          aria-label="${esc(item.label)}"><span>${esc(item.label)}</span>${item.amount != null ? `<small data-tariff-amount>${money(item.amount)}</small>` : ""}</label>`
      ).join("")}</div></div>`;

    const status = root.querySelector(".pricing-scenario-status");
    const openCustomerPreview = root.querySelector("#pricing-open-customer");
    const cells = new Map([...root.querySelectorAll("[data-offer-stage]")]
      .map(cell => [`${cell.dataset.offerStage}:${cell.dataset.offerKey}`, cell]));
    const tariffInputs = [...host.querySelectorAll("[name=tariff]")];
    const tariffAmounts = presets.map((item, index) => {
      const field = root.querySelector(`[data-price-code="${CSS.escape(item.entryCode)}"] [data-field="sale_amount"]`);
      return [item, field, tariffInputs[index].closest("label").querySelector("[data-tariff-amount]")];
    });
    const ownershipInputs = [...root.querySelectorAll("[data-scenario-owned]")]
      .map(input => [input, input.dataset.scenarioOwned.split(" ")]);
    const preset = () => presets.find(item => item.code === pricingScenario.tariff);
    const owned = () => new Set([...(preset()?.owned || []), ...pricingScenario.extras]);
    function syncChecks() {
      const currentPreset = preset();
      const current = owned();
      for (const input of tariffInputs) input.checked = input.value === pricingScenario.tariff;
      for (const [input, products] of ownershipInputs) {
        const included = currentPreset && products.every(code => currentPreset.owned.has(code));
        input.disabled = !currentPreset || Boolean(included);
        input.checked = Boolean(currentPreset) && products.every(code => current.has(code));
        input.title = included ? "Входит во входной тариф" : input.getAttribute("aria-label");
      }
    }
    function clearScenario() {
      for (const cell of cells.values()) {
        cell.removeAttribute("data-scenario-visible");
        cell.removeAttribute("title");
        const amount = cell.querySelector("[data-scenario-amount]");
        amount.textContent = "";
        amount.hidden = true;
      }
    }
    function drawScenario(stages) {
      const byOffer = new Map();
      for (const stage of stages) {
        for (const offer of stage.offers) {
          const key = `${stage.stage}:${offer.matrix_key}`;
          if (!byOffer.has(key)) byOffer.set(key, []);
          byOffer.get(key).push(offer);
        }
      }
      for (const [key, offers] of byOffer) {
        const cell = cells.get(key);
        if (!cell) continue;
        const amounts = [...new Set(offers.map(offer => offer.amount))].sort((a, b) => a - b);
        cell.dataset.scenarioVisible = "";
        cell.title = offers.map(offer => `${offer.items.join(" + ")} · ${money(offer.amount)} · ${offer.surfaces.map(surface => surface === "account" ? "ЛК" : "курс").join(" и ")}`).join("\n");
        const field = cell.querySelector("[data-stage-price]");
        const editorAmount = field.value === "" ? Number(field.placeholder) : field.valueAsNumber;
        const amount = cell.querySelector("[data-scenario-amount]");
        if (amounts.length > 1 || amounts[0] !== editorAmount) {
          amount.textContent = `К оплате ${amounts.map(money).join(" / ")}`;
          amount.hidden = false;
        }
      }
      status.textContent = root.querySelector("[data-scenario-visible]") ? "" : "Для выбранных покупок допродаж нет.";
    }

    const signal = pricingBindings.signal;
    function requestPreview(stage) {
      return api("/admin/api/pricing/offer-preview", {
        method: "POST", headers: {"Content-Type": "application/json"}, signal,
        body: JSON.stringify({owned: [...owned()], tariff: pricingScenario.tariff, version: selected.id,
          surface: stage ? "account" : "both", preview_stage: stage, ...currentScenarioSettings()}),
      });
    }
    openCustomerPreview.addEventListener("click", () => {
      const offerView = window.EdabalansMasterclassOfferView;
      if (!offerView) {
        status.textContent = "Предпросмотр недоступен. Обновите страницу.";
        return;
      }
      const load = preset() ? async stage => (await requestPreview(stage)).offer : null;
      offerView.openPreview(openCustomerPreview, stageHeadings, load, signal);
    }, {signal});

    let pending;
    let requestId = 0;
    async function refresh() {
      clearTimeout(pending);
      if (pricingScreen() !== "upsells") return;
      const current = ++requestId;
      for (const [item, field, text] of tariffAmounts) {
        if (text) text.textContent = money(field?.value && field.validity.valid ? Number(field.value) : item.amount);
      }
      clearScenario();
      if (!preset()) {
        status.textContent = "";
        return;
      }
      status.textContent = "Считаю…";
      try {
        const result = await requestPreview();
        if (current === requestId && host.isConnected) drawScenario(result.stages);
      } catch (error) {
        if (current === requestId && host.isConnected) status.textContent = error.message;
      }
    }
    host.onchange = (event) => {
      const input = event.target;
      if (input.name !== "tariff") return;
      pricingScenario.tariff = input.checked ? input.value : null;
      if (!pricingScenario.tariff) pricingScenario.extras.clear();
      syncChecks();
      refresh();
    };
    for (const [input, products] of ownershipInputs) {
      input.addEventListener("change", () => {
        for (const code of products) {
          if (input.checked) pricingScenario.extras.add(code);
          else pricingScenario.extras.delete(code);
        }
        syncChecks();
        refresh();
      }, {signal});
    }
    document.addEventListener("pricing-screen", refresh, {signal});
    root.addEventListener("input", (event) => {
      if (!preset() || !event.target.matches('[data-stage-price], [data-field="sale_amount"]')) return;
      requestId++;
      clearTimeout(pending);
      pending = setTimeout(refresh, 150);
    }, {signal});
    root.addEventListener("change", (event) => {
      if (event.target.matches("[data-stage-show]")) refresh();
    }, {signal});
    signal.addEventListener("abort", () => { clearTimeout(pending); }, {once: true});
    syncChecks();
    refresh();
    return refresh;
  }

  let pricingBindings;
  async function pricingCatalog() {
    priceTools = () => ({});
    refreshPricingTools();
    pricingBindings?.abort();
    pricingBindings = new AbortController();
    setHeading("Продукты и цены");
    loading();
    const payload = await api("/admin/api/pricing");
    const versions = payload.versions || [];
    const selectedId = new URLSearchParams(location.search).get("version");
    const selected = versions.find((item) => item.id === selectedId)
      || versions.find((item) => item.status === "draft")
      || versions.find((item) => item.status === "active")
      || versions[0];
    const live = payload.live_consumption_enabled;
    const stageNames = { early: "Стартовая скидка", second: "Вторая ступень", review: "Финальный разбор", last_week: "Последняя неделя", standard: "Итоговые цены" };
    const stageHeadings = { early: "Старт", second: "Этап 2", review: "Разбор", last_week: "Неделя", standard: "Итог" };
    if (!selected) {
      root.innerHTML = `<div class="pricing-banner"><div><h3>Каталог ещё не создан</h3><p>Создайте первый черновик. Он не повлияет на сайт.</p></div><button class="admin-action" id="pricing-create">Создать черновик</button></div>`;
      document.getElementById("pricing-create").onclick = async () => { await api("/admin/api/pricing/drafts", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ expected_active: payload.active_revision, expected_draft: null }) }); await pricingCatalog(); };
      return;
    }
    const sameRevision = (left, right) => left == null && right == null || left && right && left.id === right.id && left.version_number === right.version_number && left.sha256 === right.sha256;
    const blockedDraft = selected.status === "draft" && (!selected.authoring_ready || !sameRevision(selected.base_active, payload.active_revision));
    const previewReadOnly = payload.preview_read_only === true;
    const editable = selected.status === "draft" && !blockedDraft && !previewReadOnly;
    const stageGuides = payload.offer_stage_rules || {};
    const grouped = (selected.entries || []).reduce((result, entry) => {
      const section = entry.section === "offer_stages" ? "upsells" : entry.section;
      (result[section] ||= []).push(entry);
      return result;
    }, {});
    const bundleInfo = (entry) => {
      const products = payload.bundle_products?.[entry.code] || [];
      return products.length ? products.map(code => payload.product_names?.[code] || code).join(" · ")
        : entry.item_count ? "Продуктов в наборе: "+entry.item_count : "";
    };
    const renderPricingRows = (entries) =>
      entries.map((entry) => `<div class="pricing-row" data-price-code="${esc(entry.code)}" data-price-section="${esc(entry.section)}">
          ${entry.section === "site_tariffs" ? `<div class="tariff-inline">
            <label class="pricing-cell">Название<input class="pricing-input" data-tariff-field="name" data-tariff-code="${esc(entry.product_code)}" value="${esc(payload.tariff_names?.[entry.product_code] || entry.name)}" disabled></label>
          </div>` : `<div class="pricing-name"><b>${esc(payload.product_names?.[entry.product_code] || entry.name)}</b>${bundleInfo(entry) ? `<small>${esc(bundleInfo(entry))}</small>` : ""}</div>`}
          <div class="pricing-cell"><label>Базовая, ₽<input class="pricing-input" data-field="regular_amount" type="number" min="0" step="0.01" value="${esc(pricingAmount(entry.regular_amount))}"></label></div>
          <div class="pricing-cell"><label>До скидки, ₽<input class="pricing-input" data-field="compare_at_amount" type="number" min="0" step="0.01" value="${esc(pricingAmount(entry.compare_at_amount))}"></label></div>
          <div class="pricing-cell"><label>К оплате, ₽<input class="pricing-input" data-field="sale_amount" type="number" min="0" step="0.01" value="${esc(pricingAmount(entry.sale_amount))}"></label></div>
          ${entry.code === 'site.masterclass.recipes' ? `<div class="pricing-cell"><label>СТАРТ ГРУППЫ<input class="pricing-input" data-field="group_start_date" type="date" value="${esc(entry.metadata?.group_start_date || '')}"></label><small>Пусто — обычный тариф</small></div>` : ''}
          ${entry.code === 'site.masterclass.consult' ? `<div class="pricing-cell"><label>ДОПЛАТА ЗА ПОДДЕРЖКУ<input class="pricing-input" data-field="course_support_amount" type="number" min="0.01" step="0.01" value="${esc(pricingAmount(entry.metadata?.course_support_amount))}"></label></div>` : ''}
          ${entry.section === "site_tariffs" ? `<output class="pricing-discount" aria-label="Скидка"></output>` : ""}<label class="pricing-check"><input data-field="enabled" type="checkbox" ${entry.enabled ? "checked" : ""}> Активна</label>
        </div>`).join("");
    const counts = payload.purchase_counts || { rows: [], unknown: 0 };
    const stages = Object.keys(stageNames);
    const matrixRows = new Map(), other = [];
    for (const entry of grouped.upsells || []) {
      const fallbackOnly = /[.]bundle[.][1-4]$/.test(entry.code) || entry.code === "upsell.standard.consultation";
      if (!stages.includes(entry.stage_code) || (payload.staged_upsells && fallbackOnly)) {
        other.push(entry);
        continue;
      }
      const key = entry.code.split(".").slice(2).join(".");
      if (!matrixRows.has(key)) matrixRows.set(key, {});
      matrixRows.get(key)[entry.stage_code] = entry;
    }
    const matrixCell = (entry, name, stage) => {
      if (!entry) return "<td>—</td>";
      return `<td data-price-code="${esc(entry.code)}" data-price-section="${esc(entry.section)}">
        <div class="pricing-matrix-controls">
          <input class="pricing-input" data-field="sale_amount" type="number" min="0" step="0.01"
            aria-label="${esc(name + ", " + stage + ", ₽")}" value="${esc(pricingAmount(entry.sale_amount))}">
          <output class="pricing-count" aria-label="Подтверждённые покупки"></output>
        </div>
        ${entry.code.endsWith(".single") ? '<small class="pricing-count-breakdown"></small>' : ""}
        <input type="hidden" data-field="regular_amount" value="${esc(pricingAmount(entry.regular_amount))}">
        <input type="hidden" data-field="compare_at_amount" value="${esc(pricingAmount(entry.compare_at_amount))}">
        <input type="checkbox" hidden data-field="enabled" ${entry.enabled ? "checked" : ""}>
      </td>`;
    };
    const legacyMatrix = `<table class="pricing-matrix"><thead><tr><th scope="col">Предложение</th>
      ${stages.map(stage => `<th scope="col">${esc(stageHeadings[stage])}${stageGuides[stage] ? `
      <details class="pricing-stage-help"><summary aria-label="Правила этапа «${esc(stageNames[stage])}»">?</summary>
        <p>${esc(stageGuides[stage])}</p></details>` : ""}</th>`).join("")}</tr></thead>
      <tbody>${[...matrixRows].map(([key, entries]) => {
        const sample = Object.values(entries)[0];
        const name = key === "single" ? "Один продукт · рецепты / калорийный курс"
          : key === "consultation" && payload.staged_upsells ? "Консультация в курсе"
          : key === "consultation" ? "Консультация" : sample.name;
        return `<tr><th scope="row">${esc(name)}</th>
          ${stages.map(stage => matrixCell(entries[stage], name, stageNames[stage])).join("")}</tr>`;
      }).join("")}</tbody></table>
      <p class="pricing-guide">Справа от цены — подтверждённые покупки по этой строке и сумме. Для общей цены «Один продукт»: Р — рецепты, К — калорийный курс.${counts.unknown ? ` Покупок без точной привязки к ступени: ${esc(counts.unknown)}.` : ""}</p>
      ${payload.staged_upsells ? `<details><summary>Как показываются отдельные продукты</summary>
        <p class="pricing-guide">Рецепты и Калорийный курс используют общую цену «Один продукт» на каждой ступени. Отдельная цена обсуждений берётся из «Базовых цен». Консультация из личного кабинета использует базовую цену, отдельные цены консультации на этапе разбора и последней недели относятся к предложениям внутри курса.</p>
        <p class="pricing-guide">Состав витрины по этапам и местам показа задаётся правилами курса. Для разовой продажи конкретному человеку используйте «Персональное предложение» в CRM.</p></details>` : ""}
      `;
    const serviceRows = other.length ? `<div hidden>${renderPricingRows(other)}</div>` : "";
    const stageEditor = payload.stage_editor?.[selected.id];
    const offerSettings = {};
    const countKey = (stage, key) => {
      if (key === "recipes" || key === "calories") return [`upsell.${stage}.single`, `single:${key}`];
      if (key === "consultation" || key === "discussion") return [`upsell.${stage}.${key}`, `single:${key}`];
      return [`upsell.${stage}.staged.${key}`, `upgrade:${key === "full" ? "consultation" : key}`];
    };
    const stageOfferCell = (stage, key, label, baseEntry) => {
      const row = stageEditor[stage];
      const linked = Boolean(baseEntry && stage === "standard" && editable);
      const saved = row.overrides[key] || {};
      const automatic = payload.stage_course_defaults[stage].includes(key);
      const fallback = row.prices[key];
      const defaultText = automatic ? "По правилу этапа показывается в курсе и ЛК" : "По правилу этапа скрыто в курсе и ЛК";
      return `<td data-offer-stage="${stage}" data-offer-key="${key}">
        <div class="pricing-matrix-controls">
          <input data-stage-show type="checkbox" aria-label="${esc(label + ", " + stageNames[stage] + ", показывать")}"
            title="${esc(defaultText)}" ${(saved.show ?? automatic) ? "checked" : ""} ${editable ? "" : "disabled"}>
          <input class="pricing-input" data-stage-price type="number" min="${key === "consultation" || key === "full" ? (payload.stage_consultation_min || 1) : 1}" max="10000000" step="1"
            aria-label="${esc(label + ", " + stageNames[stage] + ", цена")}" placeholder="${esc(fallback ?? "—")}"
            value="${esc(linked ? baseEntry.sale_amount : saved.price ?? "")}" ${linked ? 'readonly data-linked-final' : ""}
            title="${linked ? "Берётся из базовой цены в этой строке" : "Серая сумма — текущая цена. Введите новую только для этого этапа."}">
          <output class="pricing-count" data-stage-count aria-label="Подтверждённые покупки" title="Покупки с точной привязкой к позиции, этапу и цене"></output>
        </div>
        <span class="pricing-scenario-amount" data-scenario-amount hidden></span>
      </td>`;
    };
    const singleKeys = ["recipes", "discussion", "calories", "consultation"];
    const productPrices = [...(grouped.products || []), ...(grouped.subscriptions || [])];
    const byProductPrice = new Map(productPrices.map(entry => [entry.code, entry]));
    const otherProducts = productPrices.filter(entry => !singleKeys.some(key => entry.code === "product." + key));
    const bundleKeys = Object.keys(payload.stage_offer_labels || {}).filter(key => !singleKeys.includes(key));
    const productName = (entry) => payload.product_names?.[entry.product_code] || entry.name;
    const productFields = [["regular_amount", "Справочная цена"], ["compare_at_amount", "До скидки"]];
    const basePriceField = (entry, field, label) => {
      const linked = field === "sale_amount";
      const min = entry.code === "product.consultation" ? (payload.stage_consultation_min || 1) : 1;
      return `<input class="pricing-input" data-field="${field}" type="number"
        ${linked ? `data-final-base-price min="${min}" max="10000000" step="1" required` : 'min="0" step="0.01"'}
        aria-label="${esc(productName(entry) + ", " + label)}" value="${esc(pricingAmount(entry[field]))}">`;
    };
    const renderMatrixBase = (entry) => entry ? `<td data-matrix-base>
      <div class="pricing-matrix-base-controls">
        ${basePriceField(entry, "sale_amount", "базовая цена")}
        <details class="pricing-matrix-base-extra">
          <summary aria-label="${esc(productName(entry) + ", остальные цены")}">?</summary>
          <div class="pricing-matrix-base-fields">${productFields.map(([field, label]) => `<label>${label}${basePriceField(entry, field, label)}</label>`).join("")}</div>
        </details>
      </div>
    </td>` : '<td data-matrix-base class="pricing-matrix-unconfigured">—</td>';
    const baseRowAttributes = (entry) => entry ? `data-price-code="${esc(entry.code)}" data-price-section="${esc(entry.section)}" data-matrix-product` : "";
    const offerName = (key) => {
      const label = payload.stage_offer_labels[key];
      const members = payload.bundle_products?.[`upsell.${stages[0]}.staged.${key === "full" ? "self" : key}`];
      const components = key === "full" && members ? [...members, "consultation"] : members || [key];
      const names = components.map(code => payload.product_names?.[code] || payload.stage_offer_labels[code] || code);
      const showComposition = key === "self" || key === "full";
      const help = members?.length && !showComposition ? `<details class="pricing-stage-help pricing-bundle-help">
        <summary aria-label="Состав набора «${esc(label)}»">?</summary>
        <p>${esc(names.join(" + "))}</p></details>` : "";
      const composition = showComposition ? `<ul class="pricing-bundle-items">${names.map(name => `<li>${esc(name)}</li>`).join("")}</ul>` : "";
      return `<div class="pricing-offer-name"><input type="checkbox" data-scenario-owned="${esc(components.join(" "))}"
        aria-label="${esc(label + " · уже куплено")}" disabled><div>${esc(label)} ${help}${composition}</div></div>`;
    };
    const renderOfferRow = (key, entry) => `<tr ${baseRowAttributes(entry)}><th scope="row">${offerName(key)}</th>
      ${renderMatrixBase(entry)}
      ${stages.map(stage => stageOfferCell(stage, key, payload.stage_offer_labels[key], entry)).join("")}</tr>`;
    const matrixGroup = (title) => `<tr class="pricing-matrix-group"><th scope="rowgroup" colspan="${stages.length + 2}">${title}</th></tr>`;
    const renderOfferRows = () => `<tbody>
      ${matrixGroup("Разовые")}
      ${singleKeys.map(key => renderOfferRow(key, byProductPrice.get("product." + key))).join("")}
    </tbody><tbody>${matrixGroup("Наборы")}${bundleKeys.map(key => renderOfferRow(key)).join("")}</tbody>`;
    const tariffEditor = grouped.site_tariffs?.length ? `<section id="pricing-base" class="pricing-base-group">
      <h3>Входные тарифы</h3>
      <div class="pricing-tariffs">${renderPricingRows(grouped.site_tariffs)}</div>
      <p class="pricing-guide" role="status" data-tariff-status></p>
    </section>` : '<div id="pricing-base"></div>';
    const productColumns = [
      ["regular_amount", "Базовая, ₽"],
      ["compare_at_amount", "До скидки, ₽"],
      ["sale_amount", "К оплате, ₽"],
    ];
    const productTable = (entries) => `<table class="pricing-product-table">
      <thead><tr><th scope="col" aria-label="Продукт"></th>${productColumns.map(([, label]) => `<th scope="col">${label}</th>`).join("")}<th scope="col">Активна</th></tr></thead>
      <tbody>${entries.map(entry => {
        const name = payload.product_names?.[entry.product_code] || entry.name;
        return `<tr data-price-code="${esc(entry.code)}" data-price-section="${esc(entry.section)}">
          <th scope="row">${esc(name)}</th>
          ${productColumns.map(([field, label]) => `<td><input class="pricing-input" data-field="${field}" type="number" min="0" step="0.01"
            aria-label="${esc(name + ", " + label)}" value="${esc(pricingAmount(entry[field]))}"></td>`).join("")}
          <td class="pricing-product-active"><input class="pricing-input pricing-product-toggle" data-field="enabled" type="checkbox"
            aria-label="${esc(name + ", активна")}" ${entry.enabled ? "checked" : ""}></td>
        </tr>`;
      }).join("")}</tbody>
    </table>`;
    const otherBasePrices = otherProducts.length ? `<details class="pricing-base-group pricing-other-base">
      <summary>Другие базовые цены</summary>
      ${productTable(otherProducts)}
    </details>` : "";
    const customMatrix = stageEditor ? `
      <div class="pricing-matrix-layout">
        <aside class="pricing-matrix-side" aria-label="Предпросмотр и версии">
          <div class="pricing-matrix-scenario-tools">
            <button type="button" class="admin-action pricing-help-button" id="pricing-open-help"><span aria-hidden="true">?</span> Как работает матрица</button>
            <div class="pricing-constructor" id="pricing-preview-content" aria-label="Покупки для предпросмотра"></div>
            <button type="button" class="admin-action pricing-open-customer" id="pricing-open-customer"
              aria-haspopup="dialog">Как увидит клиент</button>
            <p class="pricing-scenario-status" role="status"></p>
          </div>
          <div id="pricing-matrix-version"></div>
        </aside>
        <section class="pricing-matrix-editor" aria-label="Настройка допродаж">
          <table class="pricing-matrix pricing-live-matrix" aria-label="Цены и допродажи"><thead><tr>
            <th scope="col">Предложение <small title="Галочка используется только в конструкторе">· Куплено</small></th>
            <th scope="col" data-base-heading>Базовая цена
              <span class="pricing-base-help">
                <button type="button" aria-label="Как работает базовая цена" aria-describedby="pricing-base-tooltip">?</button>
                <span id="pricing-base-tooltip" role="tooltip">Цена разового продукта после окончания скидок. В черновике из этого поля заполняется колонка «Итог».</span>
              </span>
            </th>
            ${stages.map(stage => `<th scope="col">${esc(stageHeadings[stage])}${stageGuides[stage] ? `
              <details class="pricing-stage-help"><summary aria-label="Правила этапа «${esc(stageNames[stage])}»">?</summary>
              <p>${esc(stageGuides[stage])}</p></details>` : ""}</th>`).join("")}</tr></thead>
            ${renderOfferRows()}
          </table>
          ${counts.unknown ? `<p class="pricing-guide">Покупок без точной привязки к этапу: ${esc(counts.unknown)}.</p>` : ""}
        </section>
      </div>
      ${tariffEditor}
      ${otherBasePrices}
      <dialog id="pricing-help" class="pricing-history-dialog pricing-help-dialog" aria-labelledby="pricing-help-title">
        <div class="pricing-history-head"><h2 id="pricing-help-title">Как работает матрица</h2>
          <form method="dialog"><button class="admin-action workspace-icon" aria-label="Закрыть инструкцию">×</button></form>
        </div>
        <div class="pricing-tour-pane">
          <div class="pricing-tour-viewport" id="pricing-tour-viewport" data-tour-viewport role="region" aria-label="Скриншот матрицы с выносками" tabindex="-1">
            <figure class="pricing-tour-overview">
              <img src="/admin/static/pricing-tutorial-overview.png" width="1440" height="481" alt="Матрица допродаж и панель проверки. Красные номера от 1 до 8 открывают пояснения к отмеченным областям.">
              <svg class="pricing-tour-arrows" aria-hidden="true" viewBox="0 55 1440 481">
                <defs><marker id="pricing-tour-arrowhead" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="4" markerHeight="4" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 Z"/></marker></defs>
                <path d="M 786 102 L 786 87 L 336 87 L 336 107" marker-end="url(#pricing-tour-arrowhead)"/>
                <path d="M 786 87 L 1009 87 L 1009 107" marker-end="url(#pricing-tour-arrowhead)"/>
                <path d="M 499 99 L 468 99 L 446 112" marker-end="url(#pricing-tour-arrowhead)"/>
                <path d="M 315 241 L 87 241" marker-end="url(#pricing-tour-arrowhead)"/>
                <path d="M 777 242 L 798 254 L 798 261" marker-end="url(#pricing-tour-arrowhead)"/>
                <path d="M 1384 260 L 1405 224 L 1405 137 L 1396 137" marker-end="url(#pricing-tour-arrowhead)"/>
                <path d="M 208 196 L 65 196 L 49 186" marker-end="url(#pricing-tour-arrowhead)"/>
                <path d="M 644 344 L 684 344" marker-end="url(#pricing-tour-arrowhead)"/>
                <path d="M 1384 352 L 1318 356" marker-end="url(#pricing-tour-arrowhead)"/>
              </svg>
              <button type="button" class="pricing-tour-badge" style="--badge-x:54.58%;--badge-y:9.77%" aria-label="1. Базовая цена и итог" aria-pressed="false" aria-controls="pricing-tour-note" data-tour-title="Базовая цена и «Итог»" data-tour-note="Меняете базовую цену разового продукта — «Итог» повторяет сумму. По «?» рядом открываются справочная и зачёркнутая цены.">1</button>
              <button type="button" class="pricing-tour-badge" style="--badge-x:34.65%;--badge-y:9.15%" aria-label="2. Цена и показ на этапе" aria-pressed="false" aria-controls="pricing-tour-note" data-tour-title="Цена и показ на этапе" data-tour-note="Галочка рядом с суммой включает показ после публикации. Впишите цену для этапа или оставьте серую сумму по правилу. Срок этапа — под «?» в заголовке.">2</button>
              <button type="button" class="pricing-tour-badge" style="--badge-x:21.88%;--badge-y:38.67%" aria-label="3. Наборы" aria-pressed="false" aria-controls="pricing-tour-note" data-tour-title="Наборы" data-tour-note="У наборов свои цены по этапам. Пары предлагаются целиком. В больших наборах уже купленное засчитывается в доплату.">3</button>
              <button type="button" class="pricing-tour-badge" style="--badge-x:53.96%;--badge-y:38.88%" aria-label="4. Счётчик покупок" aria-pressed="false" aria-controls="pricing-tour-note" data-tour-title="Счётчик покупок" data-tour-note="Цифра справа показывает подтверждённые покупки этого предложения на этом этапе и по указанной цене.">4</button>
              <button type="button" class="pricing-tour-badge" style="--badge-x:96.11%;--badge-y:42.62%" aria-label="5. Тариф для проверки" aria-pressed="false" aria-controls="pricing-tour-note" data-tour-title="Тариф для проверки" data-tour-note="Выберите входной тариф. Конструктор сам отметит продукты, которые уже входят в него.">5</button>
              <button type="button" class="pricing-tour-badge" style="--badge-x:14.44%;--badge-y:29.31%" aria-label="6. Уже куплено" aria-pressed="false" aria-controls="pricing-tour-note" data-tour-title="Уже куплено" data-tour-note="Отметьте слева то, к чему у клиента уже есть доступ. Галочки меняют только предпросмотр.">6</button>
              <button type="button" class="pricing-tour-badge" style="--badge-x:44.72%;--badge-y:60.08%" aria-label="7. Что увидит клиент" aria-pressed="false" aria-controls="pricing-tour-note" data-tour-title="Что увидит клиент" data-tour-note="Оранжевым выделены доступные предложения. «К оплате» показывает сумму после зачёта. В примере набор за 6&nbsp;500&nbsp;₽ обходится в 4&nbsp;100&nbsp;₽.">7</button>
              <button type="button" class="pricing-tour-badge" style="--badge-x:96.11%;--badge-y:61.75%" aria-label="8. Сохранение и публикация" aria-pressed="false" aria-controls="pricing-tour-note" data-tour-title="Сохранение и публикация" data-tour-note="Сохраните правки в черновике галочкой в шапке. «Опубликовать» применит условия к новым покупкам. Прошлые версии доступны в «Истории цен».">8</button>
            </figure>
          </div>
          <p class="pricing-tour-prompt">Нажмите на красный номер, чтобы открыть пояснение.</p>
          <section class="pricing-tour-note" id="pricing-tour-note" aria-labelledby="pricing-tour-note-title" aria-live="polite" hidden>
            <button type="button" class="admin-action pricing-tour-note-close" aria-label="Закрыть пояснение">×</button>
            <h3 id="pricing-tour-note-title"></h3><p></p>
          </section>
        </div>
      </dialog>
      <section class="pricing-offer-rules" aria-labelledby="pricing-rules-title">
        <h2 id="pricing-rules-title">Как считаются допродажи</h2>
        <dl>
          <dt>Что увидит клиент</dt>
          <dd>Курс и общий раздел допродаж ЛК показывают один список на текущем этапе. Галочка рядом с ценой управляет показом в обоих местах. Уже купленные продукты исключаются. Если два предложения дают одинаковый состав, остаётся более дешёвое. Прямая карточка продукта показывает предложения с этим продуктом.</dd>
          <dt>Когда меняется этап</dt>
          <dd>${stages.map(stage => `<strong>${esc(stageHeadings[stage])}.</strong> ${esc(stageGuides[stage] || "")}`).join(" ")}</dd>
          <dt>Откуда берётся цена</dt>
          <dd>В «Итоге» разовые продукты берут базовую цену из той же строки черновика. Для остальных этапов сумма действует на своём этапе после публикации. Пустое поле оставляет цену по правилам. У рецептов и «Калорийного» по умолчанию одна цена этапа, обсуждения берут базовую. Цена консультации в общем списке на разборе и последней неделе может отличаться от прямой покупки из карточки ЛК.</dd>
          <dt>Наборы из двух продуктов</dt>
          <dd>Пара доступна, когда у клиента нет ни одного продукта из неё. Если один уже куплен, второй можно купить отдельно по правилам этапа.</dd>
          <dt>Все самостоятельные дополнения</dt>
          <dd>Если часть тройки уже есть, предлагаются только недостающие продукты. Из цены тройки вычитается зачёт за купленное. Зачёт ограничен подтверждённой оплатой и текущей ценой купленной пары либо долями отдельных продуктов. Если подтверждённой суммы нет, используется расчётная доля. При нулевой доплате предложение не показывается.</dd>
          <dt>Все дополнения с консультацией</dt>
          <dd>Если цена перехода не задана в матрице, сервер рассчитывает её по тарифам и цене «Калорийного». При наличии подтверждённой оплаты минимального тарифа в этом расчёте используется фактически уплаченная сумма. Затем засчитываются уже купленные дополнения. Переход скрывается при купленной консультации. Для предложения с консультацией действует минимальная цена.</dd>
          <dt>Что показывает конструктор</dt>
          <dd>Тариф включает предпросмотр. Галочки слева от названий отмечают уже купленные позиции. Оранжевый означает показ в курсе и ЛК. «К оплате» появляется, если рассчитанная сумма отличается от цены в поле. Конструктор считает зачёт по установленному пределу, а сумма для конкретного клиента дополнительно зависит от подтверждённых оплат. Счётчик рядом с ценой показывает число подтверждённых оплат по предложению, этапу и сумме.</dd>
        </dl>
      </section>
      <div hidden>${legacyMatrix}</div>${serviceRows}` : legacyMatrix + serviceRows;
    const statusLabel = (version) => ({ draft: "Черновик", active: "На сайте", archived: "Архив" }[version.status] || version.status);
    const historyRows = versions.map(version => `<button type="button" class="admin-row" data-pricing-version="${esc(version.id)}">
      <span><b>№${version.version_number}</b> · ${esc(version.name)}</span>
      <span>${version.activated_at && version.status !== "draft" ? date(version.activated_at) + " · " : ""}${esc(statusLabel(version))}</span>
    </button>`).join("");
    const sections = `<section id="pricing-upsells" data-pricing-panel="upsells" class="pricing-section" role="tabpanel" aria-labelledby="pricing-tab-upsells" hidden>
      ${stageEditor ? customMatrix : (productPrices.length ? productTable(productPrices) : "") + customMatrix + tariffEditor}
    </section>`;
    const previous = versions.filter(version => version.status !== "draft" && version.version_number < selected.version_number)
      .sort((left, right) => right.version_number - left.version_number)[0];
    const priorEntries = new Map((previous?.entries || []).map(entry => [entry.code, entry]));
    const changed = selected.entries.filter(entry => {
      const prior = priorEntries.get(entry.code);
      return !prior || ["sale_amount", "compare_at_amount", "regular_amount", "enabled"].some(field => entry[field] !== prior[field])
        || entry.metadata?.group_start_date !== prior.metadata?.group_start_date
        || entry.metadata?.course_support_amount !== prior.metadata?.course_support_amount;
    });
    const describeChange = (entry) => {
      const prior = priorEntries.get(entry.code);
      if (!prior) return entry.name + " добавлен";
      const fields = [];
      if (entry.sale_amount !== prior.sale_amount) fields.push(money(prior.sale_amount) + " → " + money(entry.sale_amount));
      if (entry.regular_amount !== prior.regular_amount) fields.push("базовая цена");
      if (entry.compare_at_amount !== prior.compare_at_amount) fields.push("зачёркнутая цена");
      if (entry.enabled !== prior.enabled) fields.push(entry.enabled ? "включено" : "выключено");
      if (entry.metadata?.group_start_date !== prior.metadata?.group_start_date) fields.push("старт группы");
      if (entry.metadata?.course_support_amount !== prior.metadata?.course_support_amount) fields.push("доплата за поддержку");
      return entry.name + ": " + fields.join(", ");
    };
    const versionSummary = previous ? changed.length
      ? `Изменено строк: ${changed.length}. ${changed.slice(0, 3).map(describeChange).join(" | ")}${changed.length > 3 ? "…" : ""}`
      : "Цены и активность строк без изменений."
      : "Предыдущая версия недоступна для сравнения.";
    root.innerHTML = `
      <article class="admin-card ${editable ? "" : "pricing-readonly"}">
        ${sections}
        <div class="workspace-bottom" id="pricing-version-tools">
          <button type="button" class="admin-action" id="pricing-open-history">История цен</button>
          ${live ? "" : '<span class="pricing-catalog-status" data-inactive>Каталог выключен</span>'}
          <div class="pricing-version">
          <div class="pricing-version-head">
            <label class="pricing-version-name"><b>Версия ${selected.version_number}</b>
              <textarea class="pricing-input" id="pricing-name" aria-label="Название версии" rows="2">${esc(selected.name)}</textarea>
            </label>
            <div class="pricing-actions">
              <span class="admin-badge ${selected.status === "draft" ? "warn" : ""}">${esc(statusLabel(selected))}</span>
              ${selected.activated_at && selected.status !== "draft" ? `<time datetime="${esc(selected.activated_at)}" title="Дата публикации">${date(selected.activated_at)}</time>` : ""}
              ${previewReadOnly ? '<span>Локальный снимок цен</span>' : blockedDraft ? '<span>Черновик устарел</span>' : editable ? '<button class="admin-action" id="pricing-publish">Опубликовать</button>' : '<button class="admin-action" id="pricing-create">Редактировать</button>'}
            </div>
          </div>
          ${previous && changed.length ? `<p class="pricing-version-summary">${esc(versionSummary)}</p>` : ""}
          </div>

        </div>
        <dialog id="pricing-history" class="pricing-history-dialog" aria-labelledby="pricing-history-title">
          <div class="pricing-history-head"><h2 id="pricing-history-title">История цен</h2>
            <form method="dialog"><button class="admin-action workspace-icon" aria-label="Закрыть историю цен">×</button></form>
          </div>
          <div class="pricing-history">${historyRows}</div>
        </dialog>
      </article>`;
    showPricingScreen();
    const tariff = tariffCopyEditor(root.querySelector("#pricing-base"), !previewReadOnly);
    const hasUnsavedTariffCopy = tariff.dirty;
    let hasUnsavedPricing = () => false;
    pricingMustConfirm = () => hasUnsavedTariffCopy() || hasUnsavedPricing();
    const mayLeave = () => {
      if (pricingMustConfirm() && !window.confirm("Есть несохранённые изменения. Перейти без сохранения?")) return false;
      pricingMustConfirm = () => false;
      return true;
    };
    root.querySelectorAll("[data-pricing-version]").forEach((button) => button.onclick = () => {
      if (!mayLeave()) return;
      location.href = `/admin/pricing?version=${encodeURIComponent(button.dataset.pricingVersion)}&section=${pricingScreen()}`;
    });

    for (const kind of ["history", "help"]) {
      const dialog = document.getElementById(`pricing-${kind}`);
      if (!dialog) continue;
      const opener = document.getElementById(`pricing-open-${kind}`);
      if (kind === "help") bindPricingTutorial(dialog, opener);
      else opener.onclick = () => dialog.showModal();
      dialog.onclick = (event) => {
        if (event.target !== dialog) return;
        const rect = dialog.getBoundingClientRect();
        if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
      };
      dialog.onclose = () => { if (!opener.closest("[hidden]")) opener.focus(); };
      if (kind === "history" && new URLSearchParams(location.search).get("section") === "history") dialog.showModal();
    }
    const baseHelp = root.querySelector(".pricing-base-help button");
    if (baseHelp) baseHelp.onclick = () => baseHelp.focus();
    let refreshPricingPreview = () => {};
    let restoreSelected;
    let selectedUndo;
    let selectedUndoLabel;
    const baseInputs = () => root.querySelectorAll(
      "#pricing-base input[data-field], [data-matrix-base] input[data-field], .pricing-product-table input[data-field], #pricing-name"
    );
    const restoreBase = () => {
      for (const input of baseInputs()) {
        if (input.type === "checkbox") input.checked = input.defaultChecked;
        else input.value = input.defaultValue;
        input.dispatchEvent(new Event("input", {bubbles: true}));
        input.dispatchEvent(new Event("change", {bubbles: true}));
      }
    };
    const baseChanged = () => [...baseInputs()]
      .some(input => input.type === "checkbox" ? input.checked !== input.defaultChecked : input.value !== input.defaultValue);
    let writesPending = false;
    let applyChanges = async () => {};
    priceTools = (screen) => {
      if (writesPending || screen !== "upsells") return {};
      if (editable && selectedUndo) return {
        undo: restoreSelected, undoLabel: selectedUndoLabel, undoTitle: selectedUndo,
        apply: hasUnsavedPricing() || hasUnsavedTariffCopy() ? applyChanges : null, applyLabel: "Сохранить цены и тарифы",
      };
      return {
        undo: ((editable && baseChanged()) || hasUnsavedTariffCopy()) ? () => {
          tariff.undo();
          if (editable) restoreBase();
          refreshPricingTools();
        } : null,
        undoLabel: "Отменить правки цен и тарифов",
        apply: ((editable && hasUnsavedPricing()) || hasUnsavedTariffCopy()) ? applyChanges : null,
        applyLabel: "Сохранить цены и тарифы",
      };
    };
    root.onchange = refreshPricingTools;
    root.addEventListener("focusin", (event) => {
      if (event.target.closest("[data-offer-stage]")) return;
      selectedUndo = null;
      refreshPricingTools();
    }, {signal: pricingBindings.signal});

    const linkedFinalPrices = new Map();
    for (const cell of root.querySelectorAll("[data-offer-stage]")) {
      const {offerStage: stage, offerKey: key} = cell.dataset;
      const saved = stageEditor[stage].overrides[key] || {};
      const show = cell.querySelector("[data-stage-show]");
      const price = cell.querySelector("[data-stage-price]");
      const linkedBase = price.hasAttribute("data-linked-final")
        ? cell.closest("[data-matrix-product]").querySelector("[data-final-base-price]") : null;
      if (linkedBase) linkedFinalPrices.set(key, linkedBase);
      const count = cell.querySelector("[data-stage-count]");
      const [priceCode, offerCode] = countKey(stage, key);
      const automatic = payload.stage_course_defaults[stage].includes(key);
      (offerSettings[stage] ||= {})[key] = {...saved};
      const current = offerSettings[stage][key];
      const refresh = () => {
        show.checked = current.show ?? automatic;
        show.title = current.show === undefined
          ? `По правилу этапа ${automatic ? "показывается" : "скрыто"} в курсе и ЛК`
          : current.show ? "Показывать после публикации" : "Скрыть после публикации";
        if (linkedBase) price.value = linkedBase.value;
        const effectivePrice = linkedBase
          ? (linkedBase.validity.valid ? linkedBase.valueAsNumber : null)
          : current.price ?? stageEditor[stage].prices[key];
        count.textContent = effectivePrice == null ? "—" : counts.rows
          .filter(row => row.entry === priceCode && row.offer === offerCode && Number(row.amount) === effectivePrice)
          .reduce((total, row) => total + row.count, 0);
      };
      const selectVisibility = () => {
        selectedUndo = current.show !== undefined ? show.getAttribute("aria-label") : null;
        selectedUndoLabel = "Вернуть исходный показ";
        restoreSelected = () => { delete current.show; refresh(); show.focus(); selectVisibility(); refreshPricingPreview(); };
        refreshPricingTools();
      };
      const selectPrice = () => {
        selectedUndo = Object.is(current.price, saved.price) ? null : price.getAttribute("aria-label");
        selectedUndoLabel = "Отменить правку суммы";
        restoreSelected = () => {
          price.value = saved.price ?? "";
          price.dispatchEvent(new Event("input", {bubbles: true}));
          price.focus();
        };
        refreshPricingTools();
      };
      show.addEventListener("focus", selectVisibility);
      show.addEventListener("change", () => { current.show = show.checked; refresh(); selectVisibility(); });
      if (linkedBase) {
        linkedBase.addEventListener("input", refresh);
        price.addEventListener("focus", () => { selectedUndo = null; refreshPricingTools(); });
      } else {
        price.addEventListener("focus", selectPrice);
        price.addEventListener("input", () => {
          if (price.value === "") delete current.price;
          else current.price = price.valueAsNumber;
          refresh();
          selectPrice();
        });
      }
      refresh();
    }
    const stageSettings = (stage, linkBasePrices) => Object.fromEntries(
      Object.entries(offerSettings[stage]).map(([key, setting]) => {
        const base = linkBasePrices && stage === "standard" && linkedFinalPrices.get(key);
        if (!base || !base.validity.valid || base.valueAsNumber === (setting.price ?? stageEditor[stage].prices[key]))
          return [key, setting];
        return [key, {...setting, price: base.valueAsNumber}];
      }).filter(([, setting]) => Object.keys(setting).length)
    );
    const entriesByCode = new Map((selected.entries || []).map(entry => [entry.code, entry]));
    refreshPricingPreview = bindPricingPreview(payload, selected, () => {
      if (!editable) return {};
      const currentPrices = (section) => Object.fromEntries([...root.querySelectorAll(`[data-price-section="${section}"]`)]
        .flatMap(row => {
          const field = row.querySelector('[data-field="sale_amount"]');
          const entry = entriesByCode.get(row.dataset.priceCode);
          return field?.value && field.validity.valid && Number(field.value) !== Number(entry?.sale_amount)
            ? [[row.dataset.priceCode, field.value]] : [];
        }));
      return {
        product_prices: currentPrices("products"),
        tariff_prices: currentPrices("site_tariffs"),
        stage_offers: Object.fromEntries(Object.keys(offerSettings).map(stage => [
          stage, Object.fromEntries(Object.entries(stageSettings(stage, true)).map(([key, entry]) => [
            key, {show: entry.show, price: Number.isInteger(entry.price) ? entry.price : undefined},
          ])),
        ])),
      };
    }, stageHeadings) || refreshPricingPreview;
    const updatePurchaseCount = (row) => {
      if (row.hasAttribute("data-matrix-product")) return;
      const output = row.querySelector(".pricing-count");
      if (!output) return;
      const price = row.querySelector('[data-field="sale_amount"]').value;
      const matches = counts.rows.filter(item => price !== "" && item.entry === row.dataset.priceCode && Number(item.amount) === Number(price));
      const total = matches.reduce((sum, item) => sum + item.count, 0);
      output.textContent = price === "" ? "—" : total;
      const labels = matches.map(item => {
        const code = item.offer.replace(/^single:/, "");
        return (payload.product_names?.[code] || (code === "calories" ? "Калорийный курс" : code === "recipes" ? "Система рецептов" : "Покупки")) + ": " + item.count;
      });
      output.title = labels.join(" · ") || "Подтверждённых покупок по этой цене нет";
      const breakdown = row.querySelector(".pricing-count-breakdown");
      if (breakdown) {
        const productCount = (code) => matches.filter(item => item.offer === "single:" + code)
          .reduce((sum, item) => sum + item.count, 0);
        breakdown.textContent = price === "" ? "" : "Р " + productCount("recipes") + " · К " + productCount("calories");
      }
    };
    root.querySelectorAll("[data-price-code]").forEach(updatePurchaseCount);
    const updateDiscount = (row) => {
      const amount = (field) => row.querySelector(`[data-field="${field}"]`).value;
      const sale = amount("sale_amount");
      if (row.dataset.priceSection !== "site_tariffs") return;
      const reference = Number(amount("compare_at_amount"));
      const discount = sale === "" ? 0 : reference - Number(sale);
      const formatted = new Intl.NumberFormat("ru-RU", {maximumFractionDigits:2});
      row.querySelector("output").textContent = discount > 0
        ? `−${formatted.format(discount)} ₽ · −${Math.round(discount * 100 / reference)}%` : "Без скидки";
    };
    root.querySelectorAll("[data-price-code]").forEach(updateDiscount);
    root.oninput = (event) => {
      const row = event.target.closest("[data-price-code]");
      if (row) { updateDiscount(row); updatePurchaseCount(row); }
      refreshPricingTools();
    };
    if (!editable) root.querySelectorAll(".pricing-input:not([data-tariff-field]), .pricing-check input").forEach(input => { input.disabled = true; });
    applyChanges = async () => {
      if (writesPending) return;
      const savePrices = editable && hasUnsavedPricing();
      if (savePrices) {
        const invalid = [...root.querySelectorAll("[data-stage-price], [data-matrix-base] input[type=number]")]
          .find(input => !input.validity.valid);
        if (invalid) {
          const disclosure = invalid.closest("details");
          if (disclosure) disclosure.open = true;
          invalid.reportValidity();
          return;
        }
      }
      writesPending = root.inert = true;
      refreshPricingTools();
      try {
        const saveTariffCopy = hasUnsavedTariffCopy();
        if (saveTariffCopy && !await tariff.save()) return;
        if (savePrices) await writePricing(`/admin/api/pricing/versions/${selected.id}`, "PUT", JSON.parse(currentForm()), saveTariffCopy);
      } finally {
        writesPending = root.inert = false;
        refreshPricingTools();
      }
    };
    refreshPricingTools();
    if (blockedDraft || previewReadOnly) return;
    if (!editable) {
      document.getElementById("pricing-create").onclick = async () => {
        if (hasUnsavedTariffCopy()) { alert("Сначала сохраните тексты тарифов."); return; }
        root.inert = true;
        try {
          const result = await api("/admin/api/pricing/drafts", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ expected_active: payload.active_revision, expected_draft: null }) });
          location.href = `/admin/pricing?version=${result.version.id}&section=upsells`;
        } catch (error) {
          root.inert = false;
          alert(error.message);
        }
      };
      return;
    }
    const collect = () => Array.from(root.querySelectorAll("[data-price-code]")).map((row) => ({
      code: row.dataset.priceCode,
      regular_amount: row.querySelector('[data-field="regular_amount"]').value === "" ? null : row.querySelector('[data-field="regular_amount"]').value,
      compare_at_amount: row.querySelector('[data-field="compare_at_amount"]').value === "" ? null : row.querySelector('[data-field="compare_at_amount"]').value,
      sale_amount: row.querySelector('[data-field="sale_amount"]').value,
      enabled: row.querySelector('[data-field="enabled"]')?.checked ?? byProductPrice.get(row.dataset.priceCode).enabled,
      ...(row.dataset.priceCode === 'site.masterclass.recipes' ? {
        group_start_date: row.querySelector('[data-field="group_start_date"]').value || null
      } : {}),
      ...(row.dataset.priceCode === 'site.masterclass.consult' ? {
        course_support_amount: row.querySelector('[data-field="course_support_amount"]').value || null
      } : {})
    }));
    const collectOfferSettings = (entries, linkBasePrices) => {
      if (!stageEditor) return entries;
      return entries.map(entry => {
        const stage = stages.find(key => entry.code === `upsell.${key}.single`);
        if (!stage) return entry;
        const values = stageSettings(stage, linkBasePrices);
        const result = {...entry};
        if (Object.keys(values).length || Object.keys(stageEditor[stage].overrides).length) result.stage_offers = values;
        return result;
      });
    };
    const currentForm = (linkBasePrices = true) => JSON.stringify({
      name: document.getElementById("pricing-name").value,
      note: selected.note ?? null,
      entries: collectOfferSettings(collect(), linkBasePrices),
    });
    const savedForm = currentForm(false);
    hasUnsavedPricing = () => currentForm() !== savedForm;
    refreshPricingTools();
    const writePricing = async (path, method, data, savedTariffCopy = false) => {
      root.inert = true;
      writesPending = true;
      refreshPricingTools();
      try {
        await api(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify({
          ...data, expected_active: payload.active_revision, expected_draft: selected.revision,
        }) });
        pricingMustConfirm = () => false;
        await pricingCatalog();
      } catch (error) {
        alert(savedTariffCopy ? "Тексты тарифов сохранены. Цены не сохранены. " + error.message : error.message);
      } finally {
        writesPending = root.inert = false;
        refreshPricingTools();
      }
    };
    document.getElementById("pricing-publish").onclick = async () => {
      if (hasUnsavedTariffCopy()) { alert("Сначала сохраните тексты тарифов."); return; }
      if (currentForm() !== savedForm) { alert("Сначала сохраните изменения черновика."); return; }
      if (!confirm(live ? "Опубликовать эту версию? Новые покупки получат эти цены." : "Опубликовать эту версию? Режим использования каталога остаётся выключенным.")) return;
      await writePricing(`/admin/api/pricing/versions/${selected.id}/publish`, "POST", {confirm: true});
    };
  }

  function moscowToday() {
    const parts = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Moscow", year: "numeric", month: "2-digit", day: "2-digit" })
      .formatToParts(new Date())
      .reduce((result, part) => { result[part.type] = part.value; return result; }, {});
    return `${parts.year}-${parts.month}-${parts.day}`;
  }

  function marketingDate(value) {
    if (!value) return "—";
    return new Intl.DateTimeFormat("ru-RU", {
      timeZone: "Europe/Moscow", day: "2-digit", month: "2-digit", year: "2-digit", hour: "2-digit", minute: "2-digit"
    }).format(new Date(value));
  }

  function marketingShortDate(value) {
    if (!value) return "—";
    return new Intl.DateTimeFormat("ru-RU", {
      timeZone: "Europe/Moscow", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit"
    }).format(new Date(value)).replace(", ", " · ");
  }

  function marketingEvent(value, fallback = "—") {
    if (!value) return `<span class="marketing-empty">${esc(fallback)}</span>`;
    return `<b>${marketingDate(value.at)}</b>${value.detail ? `<small>${esc(value.detail)}</small>` : ""}${value.label ? `<small>${esc(value.label)}</small>` : ""}`;
  }

  function marketingEvents(values) {
    if (!values || !values.length) return '<span class="marketing-empty">—</span>';
    return values.map((value) => `<span class="marketing-event-list">${marketingEvent(value)}</span>`).join("");
  }

  function marketingOption(value, selected) {
    return `<option value="${esc(value)}" ${value === selected ? "selected" : ""}>${esc(value)}</option>`;
  }

  function marketingTimeline(item) {
    const entries = [];
    const add = (value, label) => {
      if (!value || !value.at) return;
      entries.push({ at: value.at, label: value.label || label, detail: value.detail || "" });
    };
    add(item.landing_entry, "Переход с посадки");
    add(item.start, "Старт бота");
    add(item.site_home, "Главная интенсива");
    (item.check_before_day_one || []).forEach((value) => add(value, "Проверка подписки"));
    add(item.day_one, "Открыл день 1");
    add(item.subscription, "Подписка подтверждена");
    (item.check_after_day_one || []).forEach((value) => add(value, "Проверка подписки"));
    add(item.later_days, "Открыл дни 2+");
    (item.other_actions || []).forEach((value) => add(value, value.label || "Другое действие"));
    return entries.sort((left, right) => left.at.localeCompare(right.at)).filter((entry, index, all) =>
      index === 0 || entry.at !== all[index - 1].at || entry.label !== all[index - 1].label
    );
  }

  function marketingPopoverData(title, entries) {
    return encodeURIComponent(JSON.stringify({ title, entries }));
  }

  function marketingPopoverButton(summary, title, entries) {
    return `<button type="button" class="marketing-popover-trigger" data-marketing-popover="${marketingPopoverData(title, entries)}">${esc(summary)}</button>`;
  }

  function bindMarketingTimelinePopover() {
    const popover = root.querySelector("#marketing-timeline-popover");
    if (!popover) return;
    const hide = () => { popover.hidden = true; };
    root.querySelectorAll("[data-marketing-popover]").forEach((cell) => {
      const show = () => {
        const data = JSON.parse(decodeURIComponent(cell.dataset.marketingPopover));
        popover.innerHTML = `<b>${esc(data.title)}</b><div>${data.entries.map((entry) => `<span>${entry.at ? `<time>${marketingDate(entry.at)}</time>` : ""}<strong>${esc(entry.label)}</strong>${entry.detail ? `<small>${esc(entry.detail)}</small>` : ""}</span>`).join("") || "Данных пока нет"}</div>`;
        popover.hidden = false;
        const box = cell.getBoundingClientRect();
        const width = Math.min(340, window.innerWidth - 24);
        const left = Math.max(12, Math.min(box.left, window.innerWidth - width - 12));
        popover.style.width = `${width}px`;
        popover.style.left = `${left}px`;
        popover.style.top = `${Math.max(12, Math.min(box.bottom + 8, window.innerHeight - popover.offsetHeight - 12))}px`;
      };
      cell.addEventListener("mouseenter", show);
      cell.addEventListener("mouseleave", hide);
      cell.addEventListener("focusin", show);
      cell.addEventListener("focusout", hide);
    });
  }

  function openMarketingWorkspace() {
    const params = new URLSearchParams(location.search);
    const current = params.get("view") === "links" ? "links" : "overview";
    const client = params.get("user");
    for (const tab of marketingTabs.querySelectorAll("[data-marketing-view]")) {
      const active = tab.dataset.marketingView === current;
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
      if (active) root.setAttribute("aria-labelledby", tab.id);
      tab.onclick = () => {
        if (active) return;
        const target = new URL("/admin/marketing", location.origin);
        if (tab.dataset.marketingView === "links") target.searchParams.set("view", "links");
        if (client) target.searchParams.set("user", client);
        location.assign(target);
      };
      tab.onkeydown = event => {
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        const target = event.key === "Home" ? "overview" : event.key === "End" ? "links" : current === "links" ? "overview" : "links";
        marketingTabs.querySelector(`[data-marketing-view="${target}"]`).click();
      };
    }
    return current === "links" ? channelLinks() : marketingDashboard();
  }

  async function marketingDashboard() {
    setHeading("Аналитика", "МАРКЕТИНГ И ВОРОНКА");
    loading();
    const params = new URLSearchParams(location.search);
    const from = params.get("from") || "2025-12-01";
    const to = params.get("to") || moscowToday();
    const source = params.get("source") || "";
    const campaign = params.get("campaign") || "";
    const creative = params.get("creative") || "";
    const user = params.get("user") || "";
    const request = new URLSearchParams({ from, to });
    if (source) request.set("source", source);
    if (campaign) request.set("campaign", campaign);
    if (creative) request.set("creative", creative);
    if (user) request.set("user", user);
    const data = await api(`/admin/api/marketing/overview?${request}`);
    const selected = data.filters.selected;
    const missingStage = (code) => data.collection[code] ? "—" : "не подключено";
    const rows = (data.rows || []).map((item) => {
      const userName = item.user_id
        ? `<a href="/admin/users?user=${encodeURIComponent(item.user_id)}">${esc(item.display_name)}</a>`
        : `<b>${esc(item.display_name)}</b>`;
      const allActions = marketingTimeline(item);
      const courseActions = allActions.filter((action) => /день|подписк|интенсив|видео/i.test(action.label));
      const maxDay = item.later_days?.max_day;
      const courseSummary = maxDay ? `день ${maxDay}` : item.day_one ? "день 1" : item.subscription ? "подписан" : courseActions.some(action => /статью|заголовок|текста|знакомиться|раздел|конец/i.test(action.label)) ? "Статья" : "—";
      const status = item.status === "blocked" ? "Заблокировал" : item.status === "lost_before_start" ? "Не стартовал" : !item.start ? "Читатель" : item.is_new_lead ? "Новый" : "Повторный";
      const sourceDetails = [
        { label: `Источник: ${item.source}` },
        { label: `Размещение: ${item.placement}` },
        { label: `Кампания: ${item.campaign}` },
        { label: `Объявление: ${item.creative}` },
        { label: `Ссылка: ${item.link_name}` },
      ];
      const entryDetails = item.landing_entry ? [{ at: item.landing_entry.at, label: item.landing_entry.label, detail: `${item.landing_entry.messenger || item.messenger} · ${item.landing_entry.method === "qr" ? "QR" : "кнопка"}` }] : [];
      const startDetails = item.start ? [{ at: item.start.at, label: item.start.label || "Старт бота" }] : [];
      const statusDetails = [{ label: status }, { label: `Мессенджер: ${item.messenger}` }];
      const lastAction = item.last_action || allActions.at(-1);
      const profileDetails = [
        { label: item.display_name },
        ...item.usernames.map((username) => ({ label: username })),
        ...allActions,
      ];
      return `<tr>
        <td class="marketing-person" data-marketing-popover="${marketingPopoverData("Путь пользователя", profileDetails)}">${userName}</td>
        <td>${marketingPopoverButton(item.source, "Источник и кампания", sourceDetails)}</td>
        <td>${marketingPopoverButton(item.landing_entry ? (item.landing_entry.method === "qr" ? "QR" : "Кнопка") : "—", "Вход с посадки", entryDetails)}</td>
        <td>${marketingPopoverButton(item.start ? marketingShortDate(item.start.at) : "—", "Старт бота", startDetails)}</td>
        <td>${marketingPopoverButton(status, "Статус", statusDetails)}</td>
        <td>${marketingPopoverButton(courseSummary, "Путь в интенсиве", courseActions)}</td>
        <td>${marketingPopoverButton(lastAction ? marketingShortDate(lastAction.at) : "—", "Все действия", allActions)}</td>
      </tr>`;
    }).join("");
    const analytics = (data.analytics || []).map((item) => `<tr>
      <td>${esc(item.label)}</td>
      <td>${item.collection === "not_connected" ? '<span class="marketing-empty">не подключено</span>' : item.count.toLocaleString("ru-RU")}</td>
      <td>${item.conversion_from_previous === null ? "—" : `${item.conversion_from_previous.toLocaleString("ru-RU")}%`}</td>
      <td>${item.lost_from_previous === null ? "—" : item.lost_from_previous.toLocaleString("ru-RU")}</td>
      <td>${item.conversion_from_start === null ? "—" : `${item.conversion_from_start.toLocaleString("ru-RU")}%`}</td>
    </tr>`).join("");
    const entryBreakdown = (data.entry_breakdown || []).map((item) => `<tr>
      <td>${esc(item.source)}</td><td>${esc(item.campaign)}</td><td>${esc(item.creative)}</td>
      <td>${esc(item.messenger)}</td><td>${item.entry === "qr" ? "QR-код" : "Кнопка"}</td>
      <td>${item.entries.toLocaleString("ru-RU")}</td><td>${item.starts.toLocaleString("ru-RU")}</td>
      <td>${item.lost.toLocaleString("ru-RU")}</td><td>${item.conversion === null ? "—" : `${item.conversion.toLocaleString("ru-RU")}%`}</td>
    </tr>`).join("");
    root.innerHTML = `
      <div class="marketing-sticky-head">
        <nav class="marketing-quick-nav" aria-label="Разделы аналитики"><a href="#marketing-journeys">Пути людей</a><a href="#marketing-conversions">Конверсии</a><a href="#marketing-entry-losses">Потери до старта</a></nav>
        <form class="marketing-filters" id="marketing-filters">
        <div class="marketing-date-range"><label>С<input name="from" type="date" min="2025-12-01" value="${esc(data.period.from)}"></label><label>По<input name="to" type="date" min="2025-12-01" value="${esc(data.period.to)}"></label></div>
        <label>Источник<select name="source"><option value="">Все источники</option>${data.filters.sources.map((value) => marketingOption(value, selected.source)).join("")}</select></label>
        <label>Кампания<select name="campaign"><option value="">Все кампании</option>${data.filters.campaigns.map((value) => marketingOption(value, selected.campaign)).join("")}</select></label>
        <label>Объявление<select name="creative"><option value="">Все объявления</option>${data.filters.creatives.map((value) => marketingOption(value, selected.creative)).join("")}</select></label>
        <label class="marketing-user-filter">Пользователь<input name="user" value="${esc(selected.user)}" placeholder="Имя, username или ID"></label>
        <div class="marketing-filter-actions"><button class="admin-action">Показать</button><a class="admin-action alt" href="/admin/marketing">Сбросить</a></div>
        </form>
      </div>
      <div class="marketing-result-line">Найдено пользователей: <b>${data.totals.matching_rows.toLocaleString("ru-RU")}</b>${data.totals.rows < data.totals.matching_rows ? ` · в таблице первые ${data.totals.rows.toLocaleString("ru-RU")}, аналитика по всем` : ""}</div>
      ${data.totals.events_truncated ? '<div class="marketing-note">Событий больше безопасного предела отчёта. Текущая таблица и аналитика неполные — сузьте период.</div>' : ""}
      <div class="marketing-table-wrap" id="marketing-journeys"><table class="marketing-table marketing-leads"><thead><tr>
        <th>Пользователь</th><th>Источник</th><th>Вход</th><th>Старт</th><th>Статус</th><th>Интенсив</th><th>Последнее</th>
      </tr></thead><tbody>${rows || '<tr><td colspan="7"><div class="admin-empty">По выбранным фильтрам пользователей нет</div></td></tr>'}</tbody></table></div>
      <h2 class="marketing-analytics-title" id="marketing-conversions">Конверсии текущего среза</h2>
      <div class="marketing-table-wrap marketing-analytics-wrap" id="marketing-conversions-table"><table class="marketing-table marketing-analytics"><thead><tr><th>Действие</th><th>Количество</th><th>От прошлого шага</th><th>Потеряно</th><th>От стартовавших</th></tr></thead><tbody>${analytics}</tbody></table></div>
      <h2 class="marketing-analytics-title" id="marketing-entry-losses">Потери до старта по объявлениям</h2>
      <div class="marketing-table-wrap" id="marketing-entry-losses-table"><table class="marketing-table"><thead><tr><th>Источник</th><th>Кампания</th><th>Объявление</th><th>Мессенджер</th><th>Способ</th><th>Переходы</th><th>Старты</th><th>Потеряно</th><th>Конверсия</th></tr></thead><tbody>${entryBreakdown || '<tr><td colspan="9"><div class="admin-empty">Новые точные данные появятся после публикации обновлённой посадки</div></td></tr>'}</tbody></table></div>
      ${data.totals.clicks_ignore_user_filter ? '<div class="marketing-note">Переходы считаются по источнику и кампании: технический клик пока нельзя надёжно привязать к поиску конкретного пользователя.</div>' : ""}<aside class="marketing-timeline-popover" id="marketing-timeline-popover" hidden></aside>`;
    document.getElementById("marketing-filters").addEventListener("submit", (event) => {
      event.preventDefault();
      const form = new FormData(event.currentTarget);
      const next = new URLSearchParams();
      for (const key of ["from", "to", "source", "campaign", "creative", "user"]) {
        const value = String(form.get(key) || "").trim();
        if (value) next.set(key, value);
      }
      location.href = `/admin/marketing?${next}`;
    });
    bindMarketingTimelinePopover();
  }


  let lastCopiedChannelUrl = '';

  async function channelLinks() {
    setHeading("Ссылки на канал", "МАРКЕТИНГ И ВОРОНКА");
    loading();
    const data = await api('/admin/api/channel-links');
    const query = new URLSearchParams(location.search);
    const from = query.get('from') || moscowToday();
    const to = query.get('to') || moscowToday();
    const platform = query.get('platform') || '';
    const linkId = query.get('link_id') || '';
    const reportQuery = new URLSearchParams({from, to, platform, link_id:linkId});
    const report = await api('/admin/api/channel-links/report?' + reportQuery);
    const options = selected => Object.entries(data.platforms).map(([code,label]) => `<option value="${esc(code)}" ${selected===code?'selected':''}>${esc(label)}</option>`).join('');
    const metricKeys = ['entries','unique_people','known','already_allowed','permission_yes','permission_no','permission_unknown','permission_not_requested','server_allowed','new_contacts_allowed','channel_requested','bot_starts','subscriptions_observed','article_opened','article_read','homepage_opened'];
    const metricLabels = ['Входы','Люди','Уже были в боте','Уже разрешено писать','Клиент: разрешено','Не получено','Нет ответа','Без запроса','Telegram подтвердил','Новые контакты: разрешили','Переход запрошен','Старт бота','Подписка подтверждена','Статья открыта','Прочитано >75%','Главная открыта'];
    const summary = rows => rows.map(r=>`<tr><td>${esc(data.platforms[r.platform]||r.platform||'Не определён')}</td><td>${esc(r.placement||'Все ссылки')}</td>${metricKeys.map(key=>`<td>${r[key]??'—'}</td>`).join('')}</tr>`).join('');
    const orderLabels = {channel_then_bot:'Подписка → старт бота',bot_then_channel:'Старт бота → подписка',channel_only:'Подписка; старт не замечен',bot_only:'Старт; подписка не замечена',not_observed:'Пока не наблюдалось'};
    const modes = {ask:'Запрашивать',skip:'Не запрашивать',ab:'A/B-тест'};
    const destinations = row => `<div class="channel-destinations">
      ${[['Telegram', 'telegram_target', 'destination'], ['MAX', 'max_target', 'max_destination']].map(([label, key, field]) =>
        `<div class="channel-target">
          <label>${label}<select name="${key}" aria-label="Назначение в ${label}">
            <option value="channel">${label === 'MAX' ? 'Канал или пост' : 'Пост канала'}</option>
            <option value="bot">Бот</option>
            <option value="article">Статья</option>
          </select></label>
          <label>Куда в ${label}<input name="${field}" type="url" required value="${esc(row[field])}"></label>
          <small hidden></small>
        </div>`).join('')}
    </div>`;
    const linksTable = (links, label) => `<div class="marketing-table-wrap"><table class="marketing-table channel-links-table" aria-label="${esc(label)}">
      <thead><tr><th>Площадка</th><th>Размещение</th><th>Код</th><th>Разрешение</th><th>Действия</th></tr></thead>
      <tbody>${links.map(row => `<tr>
        <td>${esc(data.platforms[row.platform])}</td><td><b>${esc(row.is_profile ? row.placement : row.name)}</b>${row.post_id ? `<small>${esc(row.post_id)}</small>` : ''}</td>
        <td><code>${esc(row.code)}</code></td>
        <td data-mode-platform="${esc(row.platform)}">${esc(modes[row.permission_mode] || modes.skip)}</td>
        <td><div class="channel-link-actions">
          ${row.short_url ? `<button type="button" class="admin-action alt" data-copy="${esc(row.short_url)}" title="Скопировать короткую ссылку">Короткая</button>` : ''}
          <button type="button" class="admin-action alt" data-copy="${esc(row.url)}" title="Скопировать ссылку Telegram">Telegram</button>
          <button type="button" class="admin-action alt" data-copy="${esc(row.max_url)}" title="Скопировать ссылку MAX">MAX</button>
          <button type="button" class="admin-action alt" data-edit="${esc(row.id)}" aria-label="Настроить адреса: ${esc(row.name)}" title="Настроить адреса">⚙</button>
        </div></td>
      </tr>`).join('') || '<tr><td colspan="5">Ссылок пока нет</td></tr>'}</tbody></table></div>`;
    root.innerHTML = `
      <section class="channel-platform-permissions" aria-labelledby="permission-heading">
        <h3 id="permission-heading">Запрос разрешения писать в Telegram</h3>
        ${Object.entries(data.platforms).map(([code, label]) => `
          <div class="channel-permission-row" role="radiogroup" aria-label="${esc(label)}">
            <strong>${esc(label)}</strong>
            ${Object.entries(modes).map(([mode,title]) => `<label>
              <input type="radio" name="permission-${esc(code)}" data-permission="${esc(code)}"
                value="${mode}" ${mode === (data.permissions?.[code]?.mode || 'skip') ? 'checked' : ''}>
              <span>${title}</span>
            </label>`).join('')}
          </div>`).join('')}
        <p class="channel-permission-status" role="status"></p>
      </section>
      <details class="channel-profile-links"><summary>Ссылки для шапок профилей</summary>
        ${linksTable(data.links.filter(row=>row.is_profile), 'Ссылки для шапок профилей')}
      </details>
      <form id="channel-link-form" class="marketing-filters channel-link-form">
        <label>Площадка<select name="platform" required><option value="">Выбрать площадку</option>${options('')}</select></label>
        ${destinations(data.defaults)}
        <label>Идентификатор поста<input name="post_id" required maxlength="100" pattern="[a-zA-Z0-9_-]+" autocomplete="off" placeholder="Например, post_123"></label>
        <label>Название поста<input name="name" required maxlength="255" placeholder="Например: Пост о ресторанах"></label>
        <button class="admin-action" type="submit">Создать ссылку</button>
      </form>
      <p id="channel-form-status" role="status"></p>
      ${linksTable(data.links.filter(row=>!row.is_profile), 'Ссылки на посты')}
      <dialog id="channel-settings" class="channel-settings" aria-labelledby="channel-settings-title">
        <form id="channel-settings-form">
          <h3 id="channel-settings-title">Куда ведёт ссылка</h3>
          ${destinations(data.defaults)}
          <p id="channel-settings-status" role="status"></p>
          <div class="channel-link-actions"><button class="admin-action" type="submit">Сохранить</button>
            <button type="button" class="admin-action alt" data-close-channel-settings>Закрыть</button></div>
        </form>
      </dialog>
      <h2>Статистика</h2>
      <form id="channel-report-form" class="marketing-filters"><label>С<input type="date" name="from" value="${esc(from)}" required></label><label>По<input type="date" name="to" value="${esc(to)}" required></label><label>Площадка<select name="platform"><option value="">Все площадки</option>${options(platform)}</select></label><label>Ссылка<select name="link_id"><option value="">Все ссылки</option>${data.links.map(r=>`<option value="${esc(r.id)}" ${r.id===linkId?'selected':''}>${esc(r.name)}</option>`).join('')}</select></label><button class="admin-action">Показать</button></form>
      <p>${esc(report.note)}</p>${report.truncated?'<p class="admin-error">Отчёт неполный: сузьте период.</p>':''}
      ${[['По площадкам',report.platforms],['По ссылкам',report.links]].map(([title,rows])=>`<h3>${title}</h3><div class="marketing-table-wrap"><table class="marketing-table"><thead><tr><th>Площадка</th><th>Размещение</th>${metricLabels.map(label=>`<th>${label}</th>`).join('')}</tr></thead><tbody>${summary(rows)||`<tr><td colspan="${metricKeys.length+2}">Переходов пока нет</td></tr>`}</tbody></table></div>`).join('')}
      <h3>Наблюдаемые пути после входа</h3>
      <p>Действия показаны до следующего входа этого человека или конца выбранного периода. Это хронология, а не доказательство причины покупки. Показаны фактически виденные блоки и глубина прокрутки главной; отсутствие события не доказывает отсутствие действия.</p>
      ${report.visits_truncated?'<p>Показаны первые500входов; сводные таблицы учитывают весь доступный срез.</p>':''}
      <div class="marketing-table-wrap"><table class="marketing-table"><thead><tr><th>Вход</th><th>Оплаты после входа</th><th>Площадка / пост</th><th>Пользователь</th><th>Порядок действий</th><th>Сообщение само</th><th>Материал выдан</th><th>Статья</th><th>Главная</th></tr></thead><tbody>${report.visits.map(v=>`<tr><td>${marketingDate(v.at)}${v.channel_post ? `<small>Пост №${esc(v.channel_post)} · ${v.source_confirmed ? "Связь подтверждена" : "По времени"}</small>` : ''}</td><td>${(v.observed_payments || []).map(marketingDate).join('<br>') || '—'}</td><td>${esc(data.platforms[v.platform]||v.platform||'Не определён')}<small>${esc(v.placement||v.code)} · ${v.messenger==='max'?'MAX':'Telegram'}</small>${v.utm_campaign?`<small>Кампания: ${esc(v.utm_campaign)}</small>`:''}${v.utm_content?`<small>Объявление: ${esc(v.utm_content)}</small>`:''}</td><td>${v.user_id?`<a href="/admin/client-board/?user=${encodeURIComponent(v.user_id)}">CRM</a><a href="/admin/marketing?user=${encodeURIComponent(v.user_id)}">Путь</a>`:esc(v.telegram_user_id)}</td><td>${esc(orderLabels[v.order]||'Неизвестно')}</td><td>${v.automatic_message_sent===false?'Нет':v.automatic_message_sent===true?'Да':'Неизвестно'}</td><td>${v.article_message_at?marketingDate(v.article_message_at):'Не замечено'}</td><td>${v.article_read_percent===null?'Неизвестно':v.article_read_percent+'%'}<small>${v.article_opened_at?marketingDate(v.article_opened_at):''}</small></td><td>${v.homepage_opened_at?marketingDate(v.homepage_opened_at):'Не замечено'}<small>Глубина: ${v.homepage_read_percent == null ? 'неизвестна' : v.homepage_read_percent+'%'}</small><small>${esc(v.homepage_farthest_section?.name||'Блок не определён')}</small><small>${esc((v.homepage_seen_sections||[]).map(s=>s.name).join(', '))}</small></td></tr>`).join('')||'<tr><td colspan="9">Входов пока нет</td></tr>'}</tbody></table></div>
      <p><a href="/admin/marketing">Полная аналитика и пути людей</a></p>`;
    const status = root.querySelector('#channel-form-status');
    const form = root.querySelector('#channel-link-form');
    const dialog = root.querySelector('#channel-settings');
    const settingsForm = root.querySelector('#channel-settings-form');
    const settingsStatus = root.querySelector('#channel-settings-status');
    const profiles = root.querySelector('.channel-profile-links');
    function setTargets(scope, row) {
      scope.querySelectorAll('.channel-target').forEach(group => {
        const select = group.querySelector('select');
        const input = group.querySelector('input');
        const hint = group.querySelector('small');
        input.value = row[input.name];
        select.value = row[select.name] || 'channel';
        select.onchange = () => {
          const direct = select.value !== 'channel';
          input.disabled = input.parentElement.hidden = direct;
          hint.hidden = !direct;
          hint.textContent = select.value === 'bot' ? 'Перейти в чат с ботом за статьёй' :
            'Читать «Как сделать похудение проще» внутри приложения';
        };
        select.onchange();
      });
    }
    setTargets(form, data.defaults);
    let editing = null;
    function fields(row) {
      const {name, platform, placement, destination, max_destination, permission_mode, telegram_target, max_target} = row;
      return {name, platform, placement, destination, max_destination, permission_mode, telegram_target, max_target};
    }
    function save(row, changes) {
      const payload = {...fields(row), ...changes, expected_version: row.version};
      return api('/admin/api/channel-links/' + row.id, {
        method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)
      });
    }
    const copySelector = '.channel-link-actions [data-copy]';
    const copyError = 'Не удалось скопировать ссылку.';
    function showLastCopied() {
      root.querySelectorAll(copySelector).forEach(button => {
        const copied = button.dataset.copy === lastCopiedChannelUrl;
        button.classList.toggle('is-copied', copied);
        if (copied) button.setAttribute('aria-current', 'true');
        else button.removeAttribute('aria-current');
      });
    }
    showLastCopied();
    root.querySelectorAll(copySelector).forEach(button => button.onclick = async () => {
      try {
        await navigator.clipboard.writeText(button.dataset.copy);
        lastCopiedChannelUrl = button.dataset.copy;
        showLastCopied();
        if (status.textContent === copyError) status.textContent = '';
      } catch (_) {
        status.textContent = copyError;
      }
    });
    const permissionStatus = root.querySelector('.channel-permission-status');
    root.querySelectorAll('[data-permission]').forEach(input => input.onchange = async () => {
      const platform = input.dataset.permission;
      const previous = data.permissions?.[platform] || {mode:'skip', version:0};
      const choices = [...input.closest('[role="radiogroup"]').querySelectorAll('input')];
      const hadFocus = document.activeElement === input;
      choices.forEach(choice => choice.disabled = true);
      try {
        const saved = await api('/admin/api/channel-links/permissions/' + platform, {
          method:'PUT', headers:{'Content-Type':'application/json'},
          body:JSON.stringify({mode:input.value, expected_version:previous.version})
        });
        data.permissions[platform] = saved;
        data.links.filter(row => row.platform === platform).forEach(row => row.permission_mode = saved.mode);
        root.querySelectorAll('[data-mode-platform]').forEach(cell => {
          if (cell.dataset.modePlatform === platform) cell.textContent = modes[saved.mode];
        });
        permissionStatus.textContent = 'Настройка сохранена для ' + data.platforms[platform] + '.';
      } catch (error) {
        choices.find(choice => choice.value === previous.mode).checked = true;
        permissionStatus.textContent = error.message;
      } finally {
        choices.forEach(choice => choice.disabled = false);
        if (hadFocus && document.activeElement === document.body) {
          choices.find(choice => choice.checked).focus({preventScroll:true});
        }
      }
    });
    root.querySelectorAll('[data-edit]').forEach(button => button.onclick = () => {
      editing = data.links.find(row => row.id === button.dataset.edit);
      setTargets(settingsForm, editing);
      settingsStatus.textContent = '';
      dialog.showModal();
    });
    const settingsClose = root.querySelector('[data-close-channel-settings]');
    const settingsSave = settingsForm.querySelector('[type="submit"]');
    settingsClose.onclick = () => dialog.close();
    dialog.addEventListener('cancel', event => {
      if (settingsSave.disabled) event.preventDefault();
    });
    settingsForm.onsubmit = async event => {
      event.preventDefault();
      const row = editing;
      settingsSave.disabled = settingsClose.disabled = true;
      try {
        Object.assign(row, await save(row, Object.fromEntries(new FormData(settingsForm))));
        status.textContent = `Назначения сохранены. Ссылки с кодом ${row.code} остались прежними.`;
        dialog.close();
      } catch (error) {
        settingsStatus.textContent = error.message;
      } finally {
        settingsSave.disabled = settingsClose.disabled = false;
      }
    };
    form.onsubmit = async event => {
      event.preventDefault();
      const button = form.querySelector('[type="submit"]');
      button.disabled = true;
      const payload = Object.fromEntries(new FormData(form));
      payload.placement = payload.name;
      try {
        const saved = await api('/admin/api/channel-links', {
          method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)
        });
        const open = profiles.open;
        await channelLinks();
        root.querySelector('.channel-profile-links').open = open;
        root.querySelector('#channel-form-status').textContent = `Создана ссылка ${saved.code}.`;
      } catch (error) {
        status.textContent = error.message;
        button.disabled = false;
      }
    };
    root.querySelector('#channel-report-form').onsubmit = event => {
      event.preventDefault();
      const filters = new URLSearchParams(new FormData(event.currentTarget));
      filters.set("view", "links");
      const client = query.get("user");
      if (client) filters.set("user", client);
      location.href = "/admin/marketing?" + filters;
    };
  }

  function bindDiaryCellSelection() {
    let selection = null, selectedCells = [], tooltip = null;
    const format = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
    function clear() {
      selectedCells.forEach(cell => cell.classList.remove("diary-cell-selected"));
      selectedCells = [];
      selection?.table.classList.remove("diary-selecting");
      selection = null;
      tooltip?.remove();
      tooltip = null;
    }
    function cellAt(target) {
      const cell = target instanceof Element ? target.closest(".diary-daily-grid tbody td") : null;
      return cell && cell.cellIndex > 1 && !cell.matches(".diary-day-note,.diary-activity") ? cell : null;
    }
    function valueOf(cell) {
      const text = cell.textContent.trim().replace(/^≈\s*/, "").replace(/\s/g, "").replace(",", ".");
      return /^-?\d+(\.\d+)?$/.test(text) && Number.isFinite(Number(text)) ? Number(text) : null;
    }
    function position(x, y) {
      if (!tooltip) return;
      tooltip.style.left = `${Math.max(8, Math.min(x + 16, innerWidth - tooltip.offsetWidth - 8))}px`;
      tooltip.style.top = `${Math.max(8, Math.min(y + 18, innerHeight - tooltip.offsetHeight - 8))}px`;
    }
    function draw(end, x, y) {
      selectedCells.forEach(cell => cell.classList.remove("diary-cell-selected"));
      selectedCells = [];
      selection.end = end;
      const firstRow = Math.min(selection.start.parentElement.rowIndex, end.parentElement.rowIndex);
      const lastRow = Math.max(selection.start.parentElement.rowIndex, end.parentElement.rowIndex);
      const firstCol = Math.min(selection.start.cellIndex, end.cellIndex);
      const lastCol = Math.max(selection.start.cellIndex, end.cellIndex);
      const groups = new Map();
      for (const row of selection.table.tBodies[0].rows) {
        if (row.rowIndex < firstRow || row.rowIndex > lastRow) continue;
        for (const cell of row.cells) {
          if (cell.cellIndex < firstCol || cell.cellIndex > lastCol || !cellAt(cell) || !cell.getClientRects().length) continue;
          cell.classList.add("diary-cell-selected");
          selectedCells.push(cell);
          const value = valueOf(cell);
          if (value === null) continue;
          const group = groups.get(cell.cellIndex) || { sum: 0, count: 0, estimated: false };
          group.sum += value;
          group.count++;
          group.estimated ||= cell.textContent.trim().startsWith("≈");
          groups.set(cell.cellIndex, group);
        }
      }
      tooltip.replaceChildren();
      const heading = document.createElement("strong");
      heading.textContent = "Среднее по выделению";
      tooltip.append(heading);
      if (!groups.size) tooltip.append(document.createTextNode("Нет числовых значений"));
      for (const [column, group] of groups) {
        const header = selection.table.tHead.rows[0].cells[column];
        const label = header.getAttribute("aria-label") || header.title || header.textContent;
        const line = document.createElement("span");
        line.textContent = `${label}: ${group.estimated ? "≈ " : ""}${format.format(group.sum / group.count)} (${group.count} знач.)`;
        tooltip.append(line);
      }
      position(x, y);
    }
    root.addEventListener("pointerdown", event => {
      if (event.pointerType !== "mouse" || event.button !== 0 || event.target.closest("a,button,input,select,textarea,summary")) return;
      const cell = cellAt(event.target);
      if (!cell) return;
      clear();
      event.preventDefault();
      const table = cell.closest("table");
      selection = { table, start: cell, end: cell, dragging: true };
      table.classList.add("diary-selecting");
      tooltip = document.createElement("div");
      tooltip.className = "diary-selection-tooltip";
      tooltip.setAttribute("role", "status");
      document.body.append(tooltip);
      draw(cell, event.clientX, event.clientY);
    });
    document.addEventListener("pointermove", event => {
      if (!selection?.dragging) return;
      if (!selection.table.isConnected) { clear(); return; }
      const cell = cellAt(document.elementFromPoint(event.clientX, event.clientY));
      if (cell?.closest("table") === selection.table && cell !== selection.end) draw(cell, event.clientX, event.clientY);
      else position(event.clientX, event.clientY);
    });
    document.addEventListener("pointerup", () => {
      if (!selection) return;
      selection.dragging = false;
      selection.table.classList.remove("diary-selecting");
    });
    document.addEventListener("pointercancel", clear);
    document.addEventListener("pointerdown", event => {
      if (selection && !selection.table.contains(event.target)) clear();
    }, true);
    document.addEventListener("keydown", event => { if (event.key === "Escape") clear(); });
    window.addEventListener("blur", clear);
    window.addEventListener("resize", clear);
    return clear;
  }

  async function clientDiary() {
    const selected = pageParams.get("user") || "";
    const history = location.pathname === "/admin/client-diary/history";
    setHeading("Дневник клиента", "CRM");
    if (!/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(selected)) {
      root.innerHTML = `${managedApplicationToolbar("client-diary")}<div class="admin-empty">Выберите клиента.</div>`;
      bindManagedToolbar("client-diary");
      return;
    }
    loading();
    const [dqs, strength, diary] = await Promise.all([
      api(`/admin/api/apps/dqs/users/${selected}`, { cache: "no-store" }),
      api(`/admin/api/apps/strength/users/${selected}`, { cache: "no-store" }),
      api(`/admin/api/users/${selected}/diary${history ? "?history=true" : ""}`, { cache: "no-store" })
    ]);
    const { imported, notes, history_available: historyAvailable, history_outdated: historyOutdated, share_token: shareToken } = diary;
    const oldCategories = imported?.categories ?? [];
    if (!dqsCategories.length && dqs.has_state) throw new Error("Не загрузились правила DQS");
    const name = dqs.user.display_name || dqs.user.email || "Дневник клиента";
    setHeading(name, history ? "Исторический дневник" : "Дневник");
    const source = dqs.state?.data;
    const parseDailyNote = (body) => {
      const lines = body.trim().split(/\r?\n/);
      const first = lines.shift() || "";
      const match = /^(\d{4}-\d{2}-\d{2})\s*(?:[—:]\s*)?(.*)$/.exec(first);
      if (!match || dqsEntryDate(match[1], 1) !== match[1]) return null;
      return { date: match[1], text: [match[2], ...lines].filter(Boolean).join("\n") };
    };
    const rows = new Map();
    function day(date) {
      if (!rows.has(date)) rows.set(date, { workouts: 0 });
      return rows.get(date);
    }
    for (const [key, entry] of Object.entries(source?.days || {})) {
      const index = Number(key);
      if (!Number.isInteger(index) || index < 1 || index > 30 || !Array.isArray(entry?.p)) continue;
      if (!entry.updated && !entry.p.some(p => Number(p) > 0) && !entry.d?.some?.(value => value === true)) continue;
      const date = dqsEntryDate(source.start_date, index);
      if (date) day(date).dqs = entry;
    }
    for (const session of strength.state?.data?.workouts ?? []) {
      if (session?.status === "filled" && dqsEntryDate(session.date, 1) === session.date && session.date) day(session.date).workouts++;
    }
    for (const record of imported?.days ?? []) {
      const item = day(record.date);
      Object.assign(item, record);
      // Same daily-measurement rule as the current dashboard adapter.
      if (record.food_complete === false) for (const key of ["kcal", "protein", "fat", "carbs"]) item[key] = null;
      if (record.training_sessions) item.workouts = record.training_sessions.length;
    }
    const showNativeDqs = !oldCategories.length || [...rows.values()].some(item => item.dqs);
    function addDailyNote(note) {
      const dated = parseDailyNote(note.body);
      if (!dated?.text) return;
      const item = day(dated.date);
      (item.notes ??= []).unshift(dated.text);
    }
    [...notes].reverse().forEach(addDailyNote);
    const number = new Intl.NumberFormat("ru-RU", { minimumFractionDigits: 1, maximumFractionDigits: 2 });
    const avg = (values) => values.reduce((sum, value) => sum + value, 0) / values.length;
    const dayLabel = (date) => date.split("-").reverse().join(".");
    const alcoholIndex = dqsCategories.findIndex(([, , , , id]) => id === "alcohol");
    const metrics = [
      ["weight", "Вес", "кг", 7, "Нет взвешиваний"],
      ...(oldCategories.length ? [["old-score", "DQS · старая шкала", "баллы", 5, "Нет записей старого DQS"]] : []),
      ...(showNativeDqs ? [["score", "DQS", "баллы", 5, "Нет записей DQS"]] : []),
      ["steps", "Шаги", "шагов", 5, "Нет данных о шагах"],
      ["kcal", "Калорийность", "ккал", 5, "Нет выгрузки калорий"]
    ];
    function chartContent(key, title, unit, windowSize, missing, from, to) {
      const points = [...rows].sort(([a], [b]) => a.localeCompare(b)).flatMap(([date, row]) => {
        let value = row[key];
        if (key === "score" && row.dqs) value = dqsDayScore(row.dqs);
        if (key === "old-score") value = row.legacy_dqs?.total;
        if (key === "steps" && row.steps_qualifier) value = null;
        return Number.isFinite(value) ? [{ date, value }] : [];
      });
      const shown = points.map((point, i) => ({
        ...point,
        mean: i + 1 >= windowSize ? avg(points.slice(i + 1 - windowSize, i + 1).map(item => item.value)) : null
      })).filter(({ date }) => (!from || date >= from) && (!to || date <= to));
      if (!shown.length) return `<p class="diary-chart-empty">${missing}</p>`;
      const values = shown.flatMap(({ value, mean }) => mean === null ? [value] : [value, mean]);
      const low = Math.min(...values), high = Math.max(...values);
      const first = Date.parse(shown[0].date), duration = Date.parse(shown.at(-1).date) - first;
      const x = (date) => duration ? 8 + (Date.parse(date) - first) / duration * 384 : 200;
      const y = (value) => high === low ? 50 : 88 - (value - low) / (high - low) * 76;
      const line = (field) => shown.filter(item => item[field] !== null).map(item => `${x(item.date)},${y(item[field])}`).join(" ");
      const last = shown.at(-1);
      return `<div class="diary-chart-caption"><span>${number.format(last.value)} ${unit}</span><span>SMA ${windowSize}: ${last.mean === null ? "мало замеров" : number.format(last.mean)}</span></div>
        <svg viewBox="0 0 400 100" preserveAspectRatio="none" role="img" aria-label="${title}, исходные значения и SMA">
          <path class="diary-chart-gridlines" d="M8 12H392 M8 50H392 M8 88H392"/>
          <polyline class="diary-chart-raw" points="${line("value")}"/>
          <polyline class="diary-chart-mean" points="${line("mean")}"/>
          ${shown.map(({ date, value }) => `<circle cx="${x(date)}" cy="${y(value)}" r="2.8"><title>${dayLabel(date)} · ${number.format(value)} ${unit}</title></circle>`).join("")}
        </svg><div class="diary-chart-caption"><span>${dayLabel(shown[0].date)}</span><span>${dayLabel(last.date)}</span></div>`;
    }
    function categoryMark(group, id, value) {
      if (group === "plants" || group === "proteins" || group === "garnishes" && id !== "other-garnishes") {
        return value === 0 ? "zero" : value <= 1.5 ? "low" : "";
      }
      if (id === "nuts") return value === 0 ? "zero" : value > 2 ? "high" : "";
      return (group === "harmful" || id === "other-garnishes") && value > 2.5 ? "high" : "";
    }
    function dailyTable() {
      const daily = [...rows].sort(([a], [b]) => a.localeCompare(b));
      const weights = [];
      let visibleIndex = 0;
      const metricText = value => Number.isFinite(value) ? number.format(value) : "";
      const stepNumber = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 0 });
      const table = daily.map(([date, item]) => {
        const diversity = item.dqs?.d?.filter(value => value === true).length;
        const categories = dqsCategories.map(([, , , group, id], i) => {
          const value = item.dqs?.p?.[i];
          const mark = value == null ? "" : categoryMark(group, id, Number(value));
          return `<td class="diary-category"><span class="${mark}">${value == null ? "" : number.format(value)}</span></td>`;
        }).join("");
        const legacy = item.legacy_dqs;
        const legacyCells = oldCategories.map((_, i) => {
          const category = legacy?.categories[i];
          return `<td class="diary-category">${category ? `${metricText(category.portions)} порц.<br><small class="diary-category-score">${metricText(category.score)} б.</small>` : ""}</td>`;
        }).join("");
        if (Number.isFinite(item.weight)) weights.push(item.weight);
        const weightMean = Number.isFinite(item.weight) && weights.length >= 7 ? avg(weights.slice(-7)) : null;
        if (imported?.table_from && date < imported.table_from) return "";
        const steps = Number.isFinite(item.steps) ? [item.steps_qualifier, stepNumber.format(item.steps)].filter(Boolean).join(" ") : "";
        const alcohol = item.alcohol ?? (item.dqs?.p?.[alcoholIndex] > 0 ? "Да" : item.dqs?.p?.[alcoholIndex] === 0 ? "Нет" : null);
        const sessions = item.training_sessions;
        const activeKnown = sessions?.length && sessions.every(s => Number.isFinite(s.kcal_active));
        const activeKcal = activeKnown ? sessions.reduce((sum, s) => sum + s.kcal_active, 0) : null;
        const estimated = sessions?.some(s => s.active_estimated);
        const duration = seconds => {
          if (!Number.isFinite(seconds)) return "—";
          const minutes = Math.round(seconds / 60);
          return `${Math.floor(minutes / 60)} ч ${minutes % 60} мин`;
        };
        const training = sessions?.length ? `<details><summary>${esc([...new Set(sessions.map(s => s.type))].join(", "))}</summary>${sessions.map(s => `<p><a href="${esc(s.source_url)}" target="_blank" rel="noopener noreferrer">${esc(s.start)} · ${esc(s.type)}</a><br>Чистое: ${duration(s.moving_seconds)}; общее: ${duration(s.elapsed_seconds)}<br>Калории: ${metricText(s.kcal_total)} общие; ${s.active_estimated ? "≈ " : ""}${metricText(s.kcal_active)} активные${s.active_estimated ? `<br><small>Оценка: общие − БМР ${metricText(s.basal_kcal_day)} × ${s.duration_basis === "moving" ? "чистое" : "общее"} время / 24 ч.</small>` : ""}</p>`).join("")}</details>` : esc(item.activity === "" && !item.workouts ? "Нет" : item.activity ?? "");
        return `<tr><td>${++visibleIndex}</td><th class="diary-date" scope="row">${dayLabel(date)}</th>
          ${oldCategories.length ? `<td>${metricText(legacy?.total)}</td><td>${legacy?.categories.filter(category => category.variety === true).length ?? ""}</td>${legacyCells}` : ""}
          ${showNativeDqs ? `<td>${item.dqs ? number.format(dqsDayScore(item.dqs)) : ""}</td><td><span class="${diversity === 0 ? "diversity-low" : ""}">${diversity ?? ""}</span></td>${categories}` : ""}
          <td class="diary-divider">${metricText(item.weight)}</td><td class="diary-separator">${metricText(weightMean)}</td><td class="diary-divider">${metricText(item.kcal)}</td>${["protein", "fat", "carbs"].map(key => `<td class="diary-calorie-detail">${metricText(item[key])}</td>`).join("")}${'<td class="diary-calorie-detail"></td>'.repeat(4)}
          <td class="diary-divider">${esc(steps)}</td><td class="diary-divider">${item.workouts || ""}</td><td title="${estimated ? "Расчётная оценка активных калорий. Исходные значения и формула — в подробностях тренировки." : "Активные калории тренировок"}">${activeKnown ? `${estimated ? "≈ " : ""}${metricText(activeKcal)}` : ""}</td><td class="diary-activity">${training}</td>
          <td class="diary-divider">${esc(alcohol === "" ? "Нет" : alcohol ?? "")}</td>
          <td class="diary-day-note">${esc(item.notes?.join("\n\n") || "")}</td></tr>`;
      }).join("");
      return `<div class="diary-grid diary-daily-grid" tabindex="0" aria-label="Данные по дням"><table><thead><tr>
        <th>№</th><th class="diary-date">Дата</th>
        ${oldCategories.length ? `<th>DQS (стар.)</th><th title="Разнообразие">Разн.</th>${oldCategories.map(label => `<th class="diary-category">${esc(label)}</th>`).join("")}` : ""}
        ${showNativeDqs ? `<th>DQS</th><th title="Разнообразие">Разн.</th>${dqsCategories.map(([label, , icon]) => `<th class="diary-category" aria-label="${esc(label)}" title="${esc(label)}">${esc(icon)}</th>`).join("")}` : ""}
        <th class="diary-divider">Вес</th><th class="diary-separator">SMA 7</th><th class="diary-divider">Ккал</th>
        ${["Белки", "Жиры", "Углеводы", "Расход", "Цель", "Дефицит", "SMA 5"].map(label => `<th class="diary-calorie-detail">${label}</th>`).join("")}
        <th class="diary-divider">Шаги</th><th class="diary-divider">Тренировок</th><th>Ккал трен. актив.</th><th>Тренировка</th>
        <th class="diary-divider">Алк.</th><th>Заметка</th></tr></thead><tbody>${table}</tbody></table></div>${table ? "" : "<p>Нет записей по дням.</p>"}`;
    }
    function historicalNutritionSummary(from, to) {
      const entries = [...rows].flatMap(([date, item]) => item.legacy_dqs && (!from || date >= from) && (!to || date <= to) ? [item.legacy_dqs] : []);
      if (!entries.length) return "";
      const scores = oldCategories.map((_, i) => avg(entries.map(entry => entry.categories[i].score)));
      const scale = Math.max(1, ...scores.map(Math.abs));
      return `<section class="diary-summary"><h2>Система оценки качества питания · старая шкала</h2>
        <p>${entries.length} дн. · средний DQS ${number.format(avg(entries.map(entry => entry.total)))}</p>
        <div class="diary-grid" tabindex="0" aria-label="Средние показатели по старым категориям"><table><thead>
        <tr><th>Категория</th><th>Порций в день</th><th colspan="2">Баллов в день</th></tr></thead>
        <tbody>${oldCategories.map((category, i) => {
          const portions = avg(entries.map(entry => entry.categories[i].portions));
          const tone = scores[i] < 0 ? "negative" : "positive";
          return `<tr><th scope="row">${esc(category)}</th><td>${number.format(portions)}</td>
            <td>${number.format(scores[i])}</td><td class="diary-bar"><span class="${tone}" style="width:${Math.abs(scores[i]) * 100 / scale}%"></span></td></tr>`;
        }).join("")}</tbody></table></div></section>`;
    }
    function nutritionSummary(from, to) {
      const entries = [...rows].flatMap(([date, item]) => item.dqs && (!from || date >= from) && (!to || date <= to) ? [item.dqs] : []);
      if (!entries.length) return "";
      const scores = dqsCategories.map((_, i) => avg(entries.map(entry => dqsCategoryScore(entry, i))));
      const scale = Math.max(1, ...scores.map(Math.abs));
      return `<section class="diary-summary"><h2>Система оценки качества питания</h2><p>Среднее за день · DQS ${number.format(avg(entries.map(dqsDayScore)))}</p>
        <div class="diary-grid" tabindex="0" aria-label="Среднее за день"><table><thead><tr><th>Категория</th><th>Порции</th><th>≈ г / мл</th><th colspan="2">Баллы</th></tr></thead>
        <tbody>${dqsCategories.map(([label, , icon, , id], i) => {
          const portions = avg(entries.map(entry => Number(entry.p[i]) || 0));
          const score = scores[i];
          const tone = score < 0 ? "negative" : score > 0 ? "positive" : "";
          return `<tr><th scope="row">${esc(icon)} ${esc(label)}</th><td>${number.format(portions)}</td><td>${diaryServingSizes[id] == null ? "" : number.format(portions * diaryServingSizes[id])}</td>
            <td>${number.format(score)}</td><td class="diary-bar"><span class="${tone}" style="width:${Math.abs(score) * 100 / scale}%"></span></td></tr>`;
        }).join("")}</tbody></table></div></section>`;
    }
    const diaryLink = history || historyAvailable
      ? `<div class="admin-actions"><a class="admin-action alt" href="/admin/client-diary${history ? "" : "/history"}?user=${selected}">${history ? "Обычный дневник" : historyOutdated ? "Исторический дневник (Неактуально)" : "Исторический дневник"}</a></div>`
      : "";
    const energySummaries = imported?.energy_summaries?.length ? `<section><h2>Расход по Garmin · среднее за день</h2><div class="diary-grid"><table><thead><tr><th>Период</th><th>Активные, ккал</th><th>В покое, ккал</th><th>Всего, ккал</th></tr></thead><tbody>${imported.energy_summaries.map(s => `<tr><th>${dayLabel(s.start)} — ${dayLabel(s.end)}</th><td>${metricTextSummary(s.active)}</td><td>${metricTextSummary(s.resting)}</td><td>${metricTextSummary(s.total)}</td></tr>`).join("")}</tbody></table></div><p>Активные калории здесь включают тренировки и остальное движение за день.</p></section>` : "";
    function metricTextSummary(value) { return Number.isFinite(value) ? number.format(value) : ""; }
    root.innerHTML = `${managedApplicationToolbar("client-diary", dqs.user)}<div class="client-diary">
      ${diaryLink}
      ${/^[A-Za-z0-9_-]{43}$/.test(shareToken || "") ? `<div class="admin-actions"><a class="admin-action alt" href="https://похудение-это-есть.рф/client-diary-share#${esc(shareToken)}" target="_blank" rel="noopener noreferrer">Ссылка для клиента</a></div>` : ""}
      ${history && historyOutdated ? '<p class="admin-note"><strong>Неактуально.</strong> В данных исходной таблицы есть ошибки. Архив сохранён для справки.</p>' : ""}
      <div data-diary-summary></div>
      ${energySummaries}
      <section><div class="diary-heading"><h2>По дням</h2><div class="diary-controls"><button type="button" data-diary-categories aria-expanded="true">Скрыть категории</button><button type="button" data-diary-calories aria-expanded="false">Детали калорий</button></div></div><div data-diary-days>${dailyTable()}</div>
        ${showNativeDqs ? '<ul class="diary-legend" aria-label="Цвета таблицы"><li class="diversity-low">Низкое разнообразие</li><li class="zero">0 порций</li><li class="low">Мало порций</li><li class="high">Много порций</li></ul>' : ""}</section>
      <section><div class="diary-heading"><h2>Динамика</h2><div class="diary-controls"><label>С <input type="date" data-diary-from></label><label>По <input type="date" data-diary-to></label></div></div>
        <div class="diary-charts">${metrics.map(([key, title, , windowSize]) => `<article data-diary-chart="${key}"><div class="diary-heading"><h3>${title}</h3><div class="diary-controls"><label>SMA <select aria-label="Период SMA: ${title}">${[3,5,7,10,14,21,30].map(n => `<option${n === windowSize ? " selected" : ""}>${n}</option>`).join("")}</select></label><button type="button" aria-label="Развернуть график: ${title}" title="На весь экран">⛶</button></div></div><div data-chart-plot></div></article>`).join("")}</div>
      </section>
      <section aria-label="Авторский калькулятор метаболизма"><div class="admin-managed-app" data-diary-metabolism data-edabalans-app="metabolism" data-edabalans-inline="true" data-edabalans-admin-user="${esc(selected)}" data-edabalans-account-url="${esc(applicationUserHref("metabolism", selected))}"><div class="admin-empty">Загружаю калькулятор…</div></div></section>
      <section><h2>Калории по приёмам пищи</h2><div class="diary-grid" tabindex="0" aria-label="Калории по приёмам пищи"><table><thead><tr>${["Дата", "Приёмов пищи", "Завтрак", "Обед", "Ужин", "Перекусы", "Итого, ккал"].map(label => `<th>${label}</th>`).join("")}</tr></thead><tbody><tr><td colspan="7">Выгрузка калорий пока не загружена</td></tr></tbody></table></div></section>
      <section><h2>Заметки</h2><form class="diary-notes-form"><label>Дата <input type="date" name="day"></label><textarea name="body" rows="4" maxlength="9985" required aria-label="Заметка" placeholder="Заметка к разбору"></textarea><button>Сохранить заметку</button><p role="status"></p></form>
      <div data-diary-notes></div></section></div>`;
    const noteList = root.querySelector("[data-diary-notes]");
    const wrapper = root.querySelector(".client-diary");
    wrapper.classList.add("diary-calories-collapsed");
    const calorieToggle = root.querySelector("[data-diary-calories]");
    calorieToggle.onclick = () => {
      clearDiarySelection();
      const collapsed = wrapper.classList.toggle("diary-calories-collapsed");
      calorieToggle.setAttribute("aria-expanded", String(!collapsed));
    };
    const from = root.querySelector("[data-diary-from]"), to = root.querySelector("[data-diary-to]");
    function drawChart(metric) {
      const card = root.querySelector(`[data-diary-chart="${metric[0]}"]`);
      const [key, title, unit, , missing] = metric;
      card.querySelector("[data-chart-plot]").innerHTML = chartContent(key, title, unit, Number(card.querySelector("select").value), missing, from.value, to.value);
    }
    function drawPeriod() {
      from.max = to.value;
      to.min = from.value;
      root.querySelector("[data-diary-summary]").innerHTML = historicalNutritionSummary(from.value, to.value) + nutritionSummary(from.value, to.value);
      metrics.forEach(drawChart);
    }
    for (const metric of metrics) {
      const card = root.querySelector(`[data-diary-chart="${metric[0]}"]`);
      card.querySelector("select").onchange = () => drawChart(metric);
      card.querySelector("button").onclick = () => {
        const request = document.fullscreenElement === card ? document.exitFullscreen() : card.requestFullscreen();
        request.catch(() => {});
      };
    }
    from.onchange = to.onchange = drawPeriod;
    drawPeriod();
    const calculator = root.querySelector("[data-diary-metabolism]");
    window.EdabalansEmbed?.load(calculator);
    const categoryToggle = root.querySelector("[data-diary-categories]");
    categoryToggle.onclick = () => {
      clearDiarySelection();
      const hidden = root.querySelector(".client-diary").classList.toggle("diary-categories-hidden");
      categoryToggle.setAttribute("aria-expanded", String(!hidden));
      categoryToggle.textContent = hidden ? "Показать категории" : "Скрыть категории";
    };
    function showNotes() {
      noteList.innerHTML = notes.map(note => `<div class="diary-note"><small>${date(note.created_at)}</small><p>${esc(note.body)}</p></div>`).join("");
    }
    showNotes();
    const form = root.querySelector(".diary-notes-form");
    bindManagedToolbar("client-diary", dqs.user, () => window.EdabalansAppContext?.canSwitchClient?.() !== false && !form.elements.body.disabled &&
      (!form.elements.body.value.trim() || window.confirm("Уйти со страницы без сохранения заметки?")));
    const status = form.querySelector("[role=status]");
    form.onsubmit = async (event) => {
      event.preventDefault();
      const message = form.elements.body.value.trim();
      if (!message) return;
      const day = form.elements.day.value;
      const body = day ? `${day} — ${message}` : message;
      const button = form.querySelector("button");
      button.disabled = true;
      form.elements.day.disabled = form.elements.body.disabled = true;
      status.textContent = "";
      try {
        await api(`/admin/api/users/${selected}/notes`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ body })
        });
        const note = { body, created_at: new Date().toISOString() };
        notes.unshift(note);
        addDailyNote(note);
        clearDiarySelection();
        root.querySelector("[data-diary-days]").innerHTML = dailyTable();
        showNotes();
        form.reset();
        status.textContent = "Сохранено";
      } catch {
        status.textContent = "Не удалось сохранить заметку. Текст остался в поле.";
      } finally {
        button.disabled = false;
        form.elements.day.disabled = form.elements.body.disabled = false;
      }
    };
  }

  async function run() {
    clearDiarySelection();
    const active = section();
    selectNavigation(active);
    if (active === "client-diary") return clientDiary();
    if (["dqs", "strength", "metabolism"].includes(active)) return application(active);
    if (active === "users") return users();
    if (active === "content") return contentCatalog();
    if (pricingTabs) return pricingCatalog();
    if (marketingTabs) return openMarketingWorkspace();
    if (active === "marketing") return marketingDashboard();
    if (active === "channel-links") return channelLinks();
    return dashboard();
  }

  document.getElementById("admin-global-search")?.addEventListener("submit", (event) => {
    event.preventDefault();
    const q = new FormData(event.currentTarget).get("q").trim();
    location.href = `/admin/users${q ? `?q=${encodeURIComponent(q)}` : ""}`;
  });
  document.getElementById("admin-logout")?.addEventListener("click", async () => {
    await fetch("/admin/api/logout", { method: "POST", credentials: "same-origin" });
    location.replace("/admin");
  });
  window.addEventListener("popstate", (event) => {
    if (pricingTabs) { showPricingScreen(); return; }
    if (event.state?.edStrengthScreen) return;
    run().catch(failure);
  });
  clearDiarySelection = bindDiaryCellSelection();
  run().catch(failure);
}());
