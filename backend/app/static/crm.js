(function () {
  "use strict";

  const root = document.getElementById("crm-app");
  const state = {
    view: "users", query: "", users: [], payments: [], tags: [], offset: 0,
    paymentOffset: 0, paymentSnapshotAt: null, userProducts: null, userTags: null, userRequest: null, userDetails: new Map(),
    paymentFilters: { q: "", product_code: "", date_from: "", date_to: "", amount_kind: "all" }, userFilters: { buyer_kind: "all", product_code: "", first_seen_from: "", first_seen_to: "", masterclass_access: "", accompaniment_status: "all", tag_id: "" },
    courseAccessPreview: null, addManualAccountOpen: false, addPaidOfferOpen: false,
    reconciliationState: "open", reconciliationOffset: 0, reconciliationRequest: 0
  };
  const pageSize = 100;
  const paymentPageSize = 100;
  const tagCategories = {
    manual: "Ручные",
    subscription: "Подписка",
    content_action: "Контент и действия",
    mailing_funnel: "Рассылки и воронки",
    source: "Источники",
    purchase_signal: "Сигналы о покупке",
    other: "Прочее",
    technical: "Служебные"
    ,content: "Материалы", funnel: "Старые воронки", intensive: "Старый интенсив",
    refund: "Возвраты", lottery: "Лотерея",
    obsolete: "Устаревшее", purchase: "Покупки", routing: "Маршрутизация",
    tariff: "Тарифы", access_hint: "Проверка доступов", review: "На разбор",
    content_review: "Контент на разбор"
  };

  function esc(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  function money(value) {
    if (value === null || value === undefined) return "сумма неизвестна";
    return new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(value || 0) + " ₽";
  }

  function date(value, withTime) {
    if (!value) return "—";
    const parsed = new Date(value);
    if (Number.isNaN(parsed.getTime())) return esc(value);
    return parsed.toLocaleString("ru-RU", withTime ? {
      day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit"
    } : { day: "2-digit", month: "2-digit", year: "numeric" });
  }

  async function api(path, options) {
    const response = await fetch(path, {
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...(options && options.headers) },
      ...options
    });
    if (response.status === 401) {
      location.replace(`/admin?next=${encodeURIComponent(location.pathname + location.search)}`);
      throw new Error("Сессия завершена");
    }
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.detail || `Ошибка сервера ${response.status}`);
    }
    return response.status === 204 ? null : response.json();
  }

  function top(active) {
    return `
      <div class="crm-top">
        <div class="crm-head">
          <div class="crm-title">CRM</div>
          <div class="crm-tabs" aria-label="Раздел CRM">
            <a class="crm-tab" href="/admin/client-board/" style="text-decoration:none">Доска клиентов</a>
            <button class="crm-tab ${active === "users" || active === "buyers" ? "active" : ""}" data-view="users">Люди</button>
            <button class="crm-tab ${active === "payments" ? "active" : ""}" data-view="payments">Оплаты</button>
            <button class="crm-tab ${active === "tags" ? "active" : ""}" data-view="tags">Теги</button>
            <button class="crm-tab ${active === "reconciliation" ? "active" : ""}" data-view="reconciliation">Непонятки</button>
          </div>${active === "users" ? '<div class="crm-head-actions"><button class="crm-btn alt small" id="add-paid-offer">Персональное предложение</button><button class="crm-btn small" id="add-manual-account">Добавить человека</button></div>' : ""}
        </div>
      </div>`;
  }

  function userEmail(user) {
    const emails = user.emails || [];
    const primary = emails.find((item) => item.primary) || emails[0];
    return user.email || (primary && primary.email) || "";
  }

  async function copyText(value) {
    try {
      await navigator.clipboard.writeText(value);
      return true;
    } catch (_) {
      const field = document.createElement("textarea");
      field.value = value;
      field.setAttribute("readonly", "");
      field.style.cssText = "position:fixed;opacity:0;pointer-events:none";
      document.body.append(field);
      field.select();
      const copied = document.execCommand("copy");
      field.remove();
      return copied;
    }
  }

  function bindTop() {
    root.querySelectorAll("[data-view]").forEach((button) => {
      button.addEventListener("click", () => {
        const view = button.dataset.view;
        const url = new URL(location.href);
        if (view === "reconciliation") url.searchParams.set("view", view);
        else if (url.searchParams.get("view") === "reconciliation") url.searchParams.delete("view");
        if (url.href !== location.href) history.pushState(null, "", url);
        showView(view).catch(showError);
      });
    });
  }

  function historicalRecords(records) {
    return records.map((record) => {
        const row = record.data || {};
        const label = row["название"] || row.purpose_raw || row.product_name_raw || row["Мастер-класс"] || row.source || record.source;
        const status = row["как учтено"] || row["режим"] || row["основание привязки"] || "";
        const value = row.amount ?? row["сумма"];
        const paid = row.paid_at || row["дата оплаты"];
        const url = record.source_link && record.source_link.startsWith("https://") ? record.source_link : "";
        return `<details class="crm-row"><summary>${esc(label)}${value != null ? ` · ${esc(value)} ${esc(row.currency || "₽")}` : ""}${paid ? ` · ${date(paid, false)}` : ""}</summary>
          <div class="crm-row-meta">${esc(status)}</div>${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">Открыть источник</a>` : ""}
          <pre class="crm-history-details">${esc(JSON.stringify(row, null, 2))}</pre></details>`;
    }).join("");
  }

  function historicalSections(user) {
    const records = user.historical_sources || [];
    if (!records.length) return "";
    return `<details class="crm-card"><summary class="crm-card-title">История из источников (${records.length})</summary>
      ${historicalRecords(records)}</details>`;
  }

  async function renderReconciliation() {
    const request = ++state.reconciliationRequest;
    const archived = state.reconciliationState === "archive";
    const params = new URLSearchParams({ offset: state.reconciliationOffset });
    if (!archived) params.set("state", state.reconciliationState);
    let result;
    try {
      result = await api("/admin/api/crm/reconciliation" + (archived ? "/archive?" : "?") + params);
    } catch (error) {
      if (state.view === "reconciliation" && request === state.reconciliationRequest) throw error;
      return;
    }
    if (state.view !== "reconciliation" || request !== state.reconciliationRequest) return;
    const cases = archived ? `<section class="crm-card">${historicalRecords(result.rows)}</section>` : result.rows.map((item) => `<article class="crm-card">
      <h2 class="crm-card-title">${esc(item.caption)}</h2>
      <p class="crm-row-meta">${esc(item.category)}</p>
      ${item.suggestion ? `<p>${esc(item.suggestion)}</p>` : ""}
      ${item.owner ? `<a href="/crm?view=reconciliation&user=${encodeURIComponent(item.owner)}">Открыть карточку</a>` : ""}
      ${item.incoming ? `<details><summary>Данные источника</summary><pre class="crm-history-details">${esc(JSON.stringify(item.incoming, null, 2))}</pre></details>` : ""}
      ${item.current && Object.keys(item.current).length ? `<details><summary>Данные CRM</summary><pre class="crm-history-details">${esc(JSON.stringify(item.current, null, 2))}</pre></details>` : ""}
      <form class="crm-reconciliation-form" data-case="${esc(item.id)}" data-version="${item.version}">
        <label>Заметка<textarea name="note" maxlength="4000" rows="2">${esc(item.note)}</textarea></label>
        <div class="crm-reconciliation-actions">
          <button type="submit" class="crm-btn alt small" value="${item.state}">Сохранить заметку</button>
          ${item.state === "closed" ? '<button type="submit" class="crm-btn alt small" value="open">Вернуть в работу</button>' :
            `${item.state === "deferred" ? '<button type="submit" class="crm-btn alt small" value="open">Вернуть в работу</button>' :
              '<button type="submit" class="crm-btn alt small" value="deferred">Отложить</button>'}
              <button type="submit" class="crm-btn alt small" value="closed">Закрыть</button>`}
        </div><div class="crm-row-meta" role="status"></div>
      </form></article>`).join("");
    root.innerHTML = top("reconciliation") + `
      <section class="crm-card">
        <div class="crm-reconciliation-actions" aria-label="Состояние вопроса">
          ${[["open", "Открытые"], ["deferred", "Отложенные"], ["closed", "Закрытые"], ["archive", "Архив без карточки"]].map(([value, name]) =>
            `<button type="button" class="crm-btn alt small" data-case-state="${value}" aria-pressed="${state.reconciliationState === value}">${name}</button>`).join("")}
        </div>
        <details><summary>Добавить вопрос</summary>
          <form id="new-reconciliation-question" class="crm-reconciliation-form">
            <label>Заголовок<input name="caption" maxlength="255" required></label>
            <label>Заметка<textarea name="note" maxlength="4000" rows="2"></textarea></label>
            <button type="submit" class="crm-btn small">Добавить</button><div class="crm-row-meta" role="status"></div>
          </form>
        </details>
      </section>
      ${result.rows.length ? cases : '<p class="crm-empty">Пока пусто</p>'}
      <div class="crm-reconciliation-actions">
        ${state.reconciliationOffset ? '<button type="button" class="crm-btn alt small" data-case-page="-50">Назад</button>' : ""}
        ${result.more ? '<button type="button" class="crm-btn alt small" data-case-page="50">Дальше</button>' : ""}
      </div>`;
    bindTop();
    root.querySelectorAll("[data-case-state]").forEach((button) => button.addEventListener("click", () => {
      state.reconciliationState = button.dataset.caseState;
      state.reconciliationOffset = 0;
      renderReconciliation().catch(showError);
    }));
    root.querySelectorAll("[data-case-page]").forEach((button) => button.addEventListener("click", () => {
      state.reconciliationOffset += Number(button.dataset.casePage);
      renderReconciliation().catch(showError);
    }));
    root.querySelectorAll(".crm-reconciliation-form").forEach((form) => form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const buttons = form.querySelectorAll("button");
      buttons.forEach((button) => { button.disabled = true; });
      const values = new FormData(form);
      const note = values.get("note");
      const item = form.dataset.case;
      try {
        const body = item ? { state: event.submitter.value, note, version: Number(form.dataset.version) } :
          { caption: values.get("caption"), note };
        await api("/admin/api/crm/reconciliation" + (item ? "/" + encodeURIComponent(item) : ""), {
          method: item ? "PATCH" : "POST", body: JSON.stringify(body)
        });
        if (!item) state.reconciliationState = "open";
        state.reconciliationOffset = 0;
        await renderReconciliation();
      } catch (error) {
        form.querySelector("[role=status]").textContent = error.message;
      } finally {
        buttons.forEach((button) => { button.disabled = false; });
      }
    }));
  }

  function loadUserDetail(id) {
    if (!state.userDetails.has(id)) {
      const request = api(`/admin/api/users/${id}`).catch((error) => {
        state.userDetails.delete(id);
        throw error;
      });
      state.userDetails.set(id, request);
    }
    return state.userDetails.get(id);
  }

  function crmUrlForUser(userId) {
    const url = new URL(location.href);
    if (userId) url.searchParams.set("user", userId);
    else url.searchParams.delete("user");
    return `${url.pathname}${url.search}${url.hash}`;
  }

  function setCurrentUserUrl(userId, replace = false) {
    const method = replace ? "replaceState" : "pushState";
    history[method]({ user: userId || null }, "", crmUrlForUser(userId));
  }

  function botAge(value) {
    if (!value) return "не запускал";
    const started = new Date(value);
    if (Number.isNaN(started.getTime())) return "—";
    const days = Math.max(0, Math.floor((Date.now() - started.getTime()) / 86400000));
    return days === 0 ? "сегодня" : `${days} дн.`;
  }

  function telegramPlaneIcon() {
    return `<svg viewBox="190 270 580 510" aria-hidden="true"><path fill="currentColor" d="M226.328 494.722c145.761-63.505 242.957-105.372 291.589-125.6 138.855-57.755 167.708-67.787 186.514-68.119 4.137-.072 13.385.953 19.375 5.814 5.059 4.105 6.451 9.65 7.117 13.541.666 3.892 1.495 12.757.836 19.683-7.525 79.062-40.084 270.924-56.648 359.475-7.009 37.469-20.81 50.032-34.17 51.261-29.036 2.672-51.085-19.189-79.208-37.624-44.006-28.847-68.867-46.804-111.583-74.953-49.366-32.531-17.364-50.411 10.769-79.631 7.363-7.647 135.296-124.012 137.772-134.568.31-1.32.597-6.241-2.326-8.84-2.924-2.599-7.239-1.71-10.353-1.003-4.413 1.002-74.714 47.468-210.902 139.399-19.954 13.703-38.029 20.379-54.223 20.029-17.853-.386-52.194-10.094-77.723-18.393-31.313-10.178-56.2-15.56-54.032-32.846 1.128-9.004 13.527-18.212 37.196-27.624Z"/></svg>`;
  }

  function copyIcon() {
    return `<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.9" d="M9 8.25h8.25A1.75 1.75 0 0 1 19 10v8.25A1.75 1.75 0 0 1 17.25 20H9a1.75 1.75 0 0 1-1.75-1.75V10A1.75 1.75 0 0 1 9 8.25Zm-2.25-4.5H15A1.75 1.75 0 0 1 16.75 5.5v.75"/></svg>`;
  }

  function messengerIcon(platform) {
    const body = platform === "telegram"
      ? telegramPlaneIcon()
      : platform === "max"
        ? '<img src="/assets/max-logo.png" alt="">'
        : "MSG";
    return `<span class="crm-messenger-icon is-${esc(platform || "other")}" aria-label="${esc(platform || "messenger")}">${body}</span>`;
  }

  function botStart(user) {
    const starts = (user.messengers || [])
      .map((item) => item.main_scenario_seen_at || item.first_seen_at || (item.platform === "telegram" ? user.first_seen_at : null))
      .filter(Boolean)
      .sort();
    return starts[0] || null;
  }

  function channelState(user) {
    const statuses = (user.messengers || []).map((item) => item.subscription_status).filter(Boolean);
    if (statuses.some((value) => ["active", "subscribed"].includes(value))) return { label: "Подписан", tone: "is-positive" };
    if (statuses.some((value) => ["inactive", "unsubscribed", "left", "blocked"].includes(value))) return { label: "Не подписан", tone: "is-negative" };
    return { label: "Не проверено", tone: "is-unknown" };
  }

  function accessCodes(user) {
    return (user.accesses || []).map((item) => typeof item === "string" ? item : item.code);
  }

  function clientStage(user) {
    const accesses = accessCodes(user);
    if (accesses.includes("ACCESS_COACHING")) return { code:"support", label:"Сопровождение" };
    if (accesses.includes("ACCESS_CONSULTATION")) return { code:"consultation", label:"Консультация" };
    if ((user.purchase_count || 0) > 0) return { code:"buyer", label:"Покупатель" };
    return { code:"lead", label:"Лид" };
  }

  function messengerContact(user, platform) {
    const account = (user.messengers || []).find((item) => item.platform === platform);
    const username = account && account.username || (platform === "telegram" ? user.telegram : null);
    const handle = username && !/^https?:\/\//i.test(username) ? username.replace(/^@/, "") : username;
    const value = platform === "max"
      ? account && account.platform_user_id ? account.platform_user_id : handle ? `@${handle}` : "—"
      : handle ? `@${handle}` : account && account.platform_user_id ? account.platform_user_id : "—";
    if (platform === "telegram" && handle) return `<a class="crm-contact-link" href="https://t.me/${encodeURIComponent(handle)}" target="_blank" rel="noopener">${esc(value)}</a>`;
    if (platform === "max" && username && /^https:\/\/max\.ru\/u\//i.test(username)) return `<a class="crm-contact-link" href="${esc(username)}" target="_blank" rel="noopener">MAX</a>`;
    return `<span class="crm-contact-plain">${esc(value)}</span>`;
  }

  function profileMessengerButton(user, platform, compact = false) {
    const account = (user.messengers || []).find((item) => item.platform === platform);
    if (!account) return "";
    const username = account.username || "";
    const telegramHandle = username && !/^https?:\/\//i.test(username) ? username.replace(/^@/, "") : "";
    const isPublicMax = /^https:\/\/max\.ru\/u\//i.test(username);
    const tag = platform === "telegram" && telegramHandle ? "a" : platform === "max" && isPublicMax ? "a" : "span";
    const href = platform === "telegram" && telegramHandle
      ? ` href="https://t.me/${encodeURIComponent(telegramHandle)}" target="_blank" rel="noopener"`
      : platform === "max" && isPublicMax ? ` href="${esc(username)}" target="_blank" rel="noopener"` : "";
    const platformName = platform === "telegram" ? "Telegram" : "MAX";
    const title = platform === "max" && account.platform_user_id ? ` title="MAX: ${esc(account.platform_user_id)}"` : ` title="${platformName}"`;
    const body = platform === "telegram"
      ? `${telegramPlaneIcon()}${compact ? "" : "<span>Telegram</span>"}`
      : `<img src="/assets/max-logo.png" alt="">${compact ? "" : "<span>MAX</span>"}`;
    return `<${tag} class="crm-contact-button crm-contact-button--${platform}${compact ? " crm-contact-button--icon" : ""}"${href}${title} aria-label="${platformName}">${body}</${tag}>`;
  }

  function courseProgressPreview(user) {
    const progress = user.product_progress || [];
    if (!progress.length) return "";
    return `<div class="crm-popover-section-title">Прогресс курсов</div>${progress.map((item) => `<div class="crm-progress-item"><div><strong>${esc(item.name)}</strong><span>${item.legacy_assumed_complete ? "пройдено полностью" : `${item.completed} из ${item.total}`}</span></div><div class="crm-progress-track"><i style="width:${Math.max(0, Math.min(100, item.percent || 0))}%"></i></div></div>`).join("")}`;
  }

  function paymentDelayFromBot(user, payment) {
    const startedAt = botStart(user);
    if (!startedAt || !payment || !(payment.paid_at || payment.source_event_at)) return "срок не определён";
    const started = new Date(startedAt).getTime();
    const paid = new Date(payment.paid_at || payment.source_event_at).getTime();
    if (Number.isNaN(started) || Number.isNaN(paid) || paid < started) return "срок не определён";
    const days = Math.floor((paid - started) / 86400000);
    return days === 0 ? "в день старта бота" : `через ${days} дн. после старта бота`;
  }

  function previewTrigger(kind, user, label) {
    const descriptions = { email: "email", tariff: "тариф и доступы", payments: "оплаты", accesses: "доступы", messengers: "мессенджеры", notes: "заметки", progress: "статус и прогресс" };
    const popoverRole = kind === "email" ? "dialog" : "tooltip";
    return `<div class="crm-preview ${kind}" data-preview-kind="${kind}" data-preview-user="${esc(user.id)}">
      <button class="crm-preview-trigger ${kind}" type="button" aria-expanded="false" aria-label="Показать ${descriptions[kind]}: ${esc(user.display_name || user.email || "человек")}">${label}</button>
      <div class="crm-popover" role="${popoverRole}"><div class="crm-popover-loading">Загружаю…</div></div>
    </div>`;
  }

  function previewContent(kind, user) {
    if (kind === "email") {
      const email = userEmail(user);
      return email
        ? `<div class="crm-popover-title">Email</div><div class="crm-popover-item"><strong>${esc(email)}</strong><span>Нажмите значок копирования справа от имени, чтобы скопировать адрес.</span></div>`
        : '<div class="crm-popover-empty">Email не указан</div>';
    }
    if (kind === "messengers") {
      const messengers = user.messengers || [];
      if (!messengers.length) return '<div class="crm-popover-empty">Мессенджер не подключён</div>';
      return `<div class="crm-popover-title">Мессенджеры</div>${messengers.map((item) => `<div class="crm-popover-item"><strong>${messengerIcon(item.platform)} ${esc(item.platform === "telegram" ? "Telegram" : item.platform === "max" ? "MAX" : item.platform)}</strong><span>${item.username ? `@${esc(item.username)} · ` : ""}в боте ${botAge(item.main_scenario_seen_at || item.first_seen_at)} · ${channelState({ messengers: [item] }).label.toLowerCase()}</span></div>`).join("")}`;
    }
    if (kind === "notes") {
      const notes = user.notes || [];
      if (!notes.length) return '<div class="crm-popover-empty">Заметок пока нет</div>';
      return `<div class="crm-popover-title">Последние заметки</div>${notes.slice(0, 4).map((item) => `<div class="crm-popover-item"><strong>${esc(item.body)}</strong><span>${date(item.created_at, false)} · ${esc(item.author)}</span></div>`).join("")}${notes.length > 4 ? `<div class="crm-popover-note">Ещё ${notes.length - 4} — в карточке</div>` : ""}`;
    }
    if (kind === "tariff") {
      const products = [...(user.purchased_products || [])].sort((left, right) => String(left.purchased_at || "").localeCompare(String(right.purchased_at || "")));
      const initial = products[0];
      const accesses = (user.accesses || []).filter((item) => typeof item !== "string" && !item.revoked_at);
      const purchase = initial
        ? `<div class="crm-popover-line"><strong>${esc(initial.product_name || "Продукт")}</strong><span>${esc(initial.tariff || "Основной")}${initial.purchased_at ? ` · ${date(initial.purchased_at, false)}` : ""}</span></div>`
        : '<div class="crm-popover-empty">Подтверждённый тариф не найден</div>';
      const accessList = accesses.length
        ? `<div class="crm-popover-line crm-popover-accesses"><strong>Доступно</strong><span>${accesses.map((item) => `${esc(item.name || item.code)}${item.paused_at ? " (приостановлен)" : ""}`).join(" · ")}</span></div>`
        : '<div class="crm-popover-note">Активных доступов нет</div>';
      return `${purchase}${accessList}${courseProgressPreview(user)}`;
    }
    if (kind === "payments") {
      const payments = (user.payments || []).filter((item) => ["paid", "confirmed"].includes(item.status));
      if (!payments.length) return '<div class="crm-popover-empty">Подтверждённых покупок нет</div>';
      return `<div class="crm-popover-title">Оплаты</div>${payments.slice(0, 8).map((item) => `<div class="crm-popover-payment"><strong>${item.amount_is_estimated ? "≈ " : ""}${money(item.amount)}</strong><span>${esc(item.product_name || item.product_name_raw || "Продукт")}${item.tariff ? ` · ${esc(item.tariff)}` : ""} · ${date(item.paid_at || item.source_event_at, false)}</span></div>`).join("")}${payments.length > 8 ? `<div class="crm-popover-note">Ещё ${payments.length - 8} — в карточке</div>` : ""}${courseProgressPreview(user)}`;
    }
    if (kind === "progress") {
      const stage = clientStage(user);
      if (stage.code === "lead") {
        const source = (user.attribution || []).find((item) => item.source || item.utm_source);
        const events = (user.attribution || []).slice(-4).reverse();
        return `<div class="crm-popover-title">Путь лида</div><div class="crm-popover-item"><strong>${esc((source && (source.source || source.utm_source)) || "Источник не определён")}</strong><span>первое появление ${date(user.first_seen_at, false)}</span></div>${(user.messengers || []).map((item) => `<div class="crm-popover-item"><strong>${messengerIcon(item.platform)} ${esc(item.platform)}</strong><span>старт ${date(item.main_scenario_seen_at || item.first_seen_at, false)} · ${channelState({messengers:[item]}).label.toLowerCase()}</span></div>`).join("")}${events.map((item) => `<div class="crm-popover-item"><strong>${esc(item.event_type || "Событие")}</strong><span>${date(item.occurred_at, false)}</span></div>`).join("")}`;
      }
      const progress = user.product_progress || [];
      return `<div class="crm-popover-title">${esc(stage.label)} · прогресс</div>${progress.map((item) => `<div class="crm-progress-item"><div><strong>${esc(item.name)}</strong><span>${item.legacy_assumed_complete ? "пройдено полностью" : `${item.completed} из ${item.total}`}</span></div><div class="crm-progress-track"><i style="width:${Math.max(0, Math.min(100, item.percent || 0))}%"></i></div></div>`).join("") || '<div class="crm-popover-empty">Прогресс по продуктам пока не зафиксирован</div>'}`;
    }
    const accesses = (user.accesses || []).filter((item) => !item.revoked_at);
    if (!accesses.length) return '<div class="crm-popover-empty">Действующих доступов нет</div>';
    return `<div class="crm-popover-title">Доступы</div>${accesses.map((item) => `<div class="crm-popover-item"><strong>${esc(item.name || item.code)}</strong><span>${item.paused_at ? "На паузе" : "Действует"}${item.expires_at ? ` · до ${date(item.expires_at, false)}` : " · без срока"}</span></div>`).join("")}`;
  }

  function bindUserPreviews() {
    root.querySelectorAll(".crm-preview").forEach((preview) => {
      let loaded = false;
      const trigger = preview.querySelector(".crm-preview-trigger");
      const popover = preview.querySelector(".crm-popover");
      const place = () => {
        const triggerRect = trigger.getBoundingClientRect();
        const popoverRect = popover.getBoundingClientRect();
        const left = Math.max(10, Math.min(triggerRect.left, window.innerWidth - popoverRect.width - 10));
        const below = triggerRect.bottom + 7;
        const top = below + popoverRect.height <= window.innerHeight - 10
          ? below
          : Math.max(10, triggerRect.top - popoverRect.height - 7);
        popover.style.left = `${left}px`;
        popover.style.top = `${top}px`;
      };
      const load = async () => {
        trigger.setAttribute("aria-expanded", "true");
        requestAnimationFrame(place);
        if (loaded) return;
        try {
          const user = await loadUserDetail(preview.dataset.previewUser);
          popover.innerHTML = previewContent(preview.dataset.previewKind, user);
          loaded = true;
          requestAnimationFrame(place);
        } catch (error) {
          popover.innerHTML = `<div class="crm-popover-empty">${esc(error.message)}</div>`;
        }
      };
      preview.addEventListener("pointerenter", load);
      preview.addEventListener("focusin", load);
      preview.addEventListener("pointerleave", () => trigger.setAttribute("aria-expanded", "false"));
      preview.addEventListener("focusout", (event) => { if (!preview.contains(event.relatedTarget)) trigger.setAttribute("aria-expanded", "false"); });
      trigger.addEventListener("click", (event) => {
        if (preview.dataset.previewKind === "email") return;
        event.stopPropagation();
        load();
      });
    });
    const addManual = document.getElementById("add-manual-account");
    if (addManual) addManual.addEventListener("click", () => { state.addManualAccountOpen = !state.addManualAccountOpen; renderUsers(false).catch(showError); });
    const addPaidOffer = document.getElementById("add-paid-offer");
    if (addPaidOffer) addPaidOffer.addEventListener("click", () => { state.addPaidOfferOpen = !state.addPaidOfferOpen; renderUsers(false).catch(showError); });
  }

  function peopleMode() {
    if (["active", "former"].includes(state.userFilters.accompaniment_status)) return "support";
    if (state.userFilters.buyer_kind === "non_buyers") return "leads";
    if (state.userFilters.buyer_kind === "buyers") return "buyers";
    return "all";
  }

  function userRow(user, mode) {
    const stage = clientStage(user);
    const source = esc(user.first_source || "—");
    const messengerButton = (platform) => profileMessengerButton(user, platform, true);
    const messengers = `<span class="crm-table-messengers" aria-label="Мессенджеры">
      <span class="crm-table-messenger-slot crm-table-messenger-slot--telegram">${messengerButton("telegram")}</span>
      <span class="crm-table-messenger-slot crm-table-messenger-slot--max">${messengerButton("max")}</span>
    </span>`;
    const email = userEmail(user);
    const displayName = user.display_name || email || user.telegram || "Без имени";
    const copyEmail = email
      ? `<button class="crm-copy-email" type="button" data-copy-email="${esc(email)}" aria-label="Скопировать email: ${esc(email)}" title="Скопировать email">${copyIcon()}</button>`
      : "";
    const commonStart = `
      <tr data-user-id="${esc(user.id)}" tabindex="0" role="link" aria-label="Открыть карточку: ${esc(displayName)}">
        <td class="crm-person-name">${previewTrigger("email", user, `<strong>${esc(displayName)}</strong>`)}${copyEmail}</td>
        <td class="crm-contact-cell">${messengers}</td>
        <td class="crm-source-cell">${source}</td>`;
    const startedAt = botStart(user);
    const bot = `<td class="crm-bot-age"><strong>${startedAt ? `с ${date(startedAt, false)} · ${botAge(startedAt)}` : "не запускал"}</strong><span>${user.first_purchase_at ? `первая покупка ${date(user.first_purchase_at, false)}` : "покупки ещё нет"}</span></td>`;
    const subscription = `<td><span class="crm-channel-state ${channelState(user).tone}">${channelState(user).label}</span></td>`;
    const progress = `<td>${previewTrigger("progress", user, `<span class="crm-stage is-${stage.code}">${esc(stage.label)}</span>`)}</td>`;
    const paid = `<td class="crm-money">${previewTrigger("payments", user, `<strong>${money(user.ltv_rub)}</strong>${user.estimated_ltv_rub ? `<span class="crm-estimated">+ ≈ ${money(user.estimated_ltv_rub)}</span>` : ""}`)}</td>`;
    if (mode === "leads") {
      return `${commonStart}${bot}${subscription}${progress}<td>${previewTrigger("notes", user, `<strong>${user.note_count || 0}</strong>`)}</td></tr>`;
    }
    if (mode === "support") {
      return `${commonStart}${paid}${subscription}${progress}<td>${previewTrigger("notes", user, `<strong>${user.note_count || 0}</strong>`)}</td></tr>`;
    }
    return `${commonStart}<td>${previewTrigger("tariff", user, esc(user.initial_tariff || "—"))}</td>${paid}${progress}${bot}${subscription}</tr>`;
  }

  function bindUserCards() {
    root.querySelectorAll("[data-user-id]").forEach((item) => {
      item.addEventListener("click", (event) => { if (!event.target.closest(".crm-preview:not(.email), .crm-copy-email, a")) openUser(item.dataset.userId); });
      item.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" && event.key !== " ") return;
        if (event.target.closest(".crm-preview:not(.email), .crm-copy-email, a")) return;
        event.preventDefault();
        openUser(item.dataset.userId);
      });
    });
  }

  function bindEmailCopyButtons() {
    root.querySelectorAll(".crm-copy-email").forEach((button) => {
      button.addEventListener("click", async (event) => {
        event.stopPropagation();
        try {
          const copied = await copyText(button.dataset.copyEmail || "");
          if (!copied) throw new Error("clipboard unavailable");
          button.setAttribute("aria-label", "Email скопирован");
          button.title = "Скопировано";
        } catch (_) {
          button.setAttribute("aria-label", "Не удалось скопировать email");
          button.title = "Не удалось скопировать";
        }
      });
    });
  }

  async function loadUserRows() {
    if (state.userRequest) state.userRequest.abort();
    state.userRequest = new AbortController();
    const result = document.getElementById("crm-user-results");
    if (result) result.classList.add("is-loading");
    const filters = state.userFilters;
    const params = new URLSearchParams({ q: state.query, buyers_only: "false", limit: String(pageSize), offset: String(state.offset) });
    Object.entries(filters).forEach(([key, value]) => { if (value !== "") params.set(key, value); });
    try {
      state.users = await api(`/admin/api/users?${params}`, { signal: state.userRequest.signal });
    } catch (error) {
      if (error.name === "AbortError") return;
      const current = document.getElementById("crm-user-results");
      if (current) {
        current.classList.remove("is-loading");
        current.innerHTML = `<div class="crm-error inline"><strong>Люди не загрузились</strong><div>${esc(error.message)}</div><button class="crm-btn small" id="crm-results-retry">Повторить</button></div>`;
        document.getElementById("crm-results-retry").addEventListener("click", () => loadUserRows());
      }
      return;
    }
    const current = document.getElementById("crm-user-results");
    if (!current) return;
    current.classList.remove("is-loading");
    const mode = peopleMode();
    const headings = mode === "leads"
      ? ["Имя", "Мессенджеры", "Источник", "В боте", "Подписка", "Статус", "Заметки"]
      : mode === "support"
        ? ["Имя", "Мессенджеры", "Источник", "Итого", "Подписка", "Статус", "Заметки"]
        : ["Имя", "Мессенджеры", "Источник", "Тариф", "Итого", "Статус", "В боте", "Подписка"];
    const columnClass = (heading) => `crm-col-${({"Имя":"name","Email":"email","Мессенджеры":"messengers","Источник":"source","Тариф":"tariff","Итого":"total","Статус":"status","В боте":"bot","Подписка":"channel","Заметки":"notes"})[heading] || "default"}`;
    current.innerHTML = `<div class="crm-table-wrap"><table class="crm-table crm-people-table crm-people-${mode}"><colgroup>${headings.map((heading) => `<col class="${columnClass(heading)}">`).join("")}</colgroup><thead><tr>${headings.map((heading) => `<th>${heading}</th>`).join("")}</tr></thead><tbody>${state.users.map((user) => userRow(user, mode)).join("") || `<tr><td colspan="${headings.length}" class="crm-empty">Ничего не найдено</td></tr>`}</tbody></table></div>
      <div class="crm-pager"><button class="crm-btn alt small" id="crm-prev" ${state.offset === 0 ? "disabled" : ""}>← Предыдущие</button><span>${state.users.length ? `${state.offset + 1}–${state.offset + state.users.length}` : "0"}</span><button class="crm-btn alt small" id="crm-next" ${state.users.length < pageSize ? "disabled" : ""}>Следующие →</button></div>`;
    bindUserCards();
    bindUserPreviews();
    bindEmailCopyButtons();
    document.getElementById("crm-prev").addEventListener("click", () => { state.offset = Math.max(0, state.offset - pageSize); loadUserRows().catch(showError); });
    document.getElementById("crm-next").addEventListener("click", () => { state.offset += pageSize; loadUserRows().catch(showError); });
  }

  async function renderUsers(buyersOnly) {
    root.innerHTML = top("users") + '<div class="crm-loading">Загружаю клиентов…</div>';
    bindTop();
    if (buyersOnly) state.userFilters.buyer_kind = "buyers";
    const referenceRequest = state.userProducts && state.userTags ? null : Promise.all([api("/admin/api/payment-products"), api("/admin/api/tags?status=active")]).catch(() => null);
    const products = state.userProducts || [];
    const tags = state.userTags || [];
    const filters = state.userFilters;
    root.innerHTML = top("users") + `
      ${state.addPaidOfferOpen ? `<section class="crm-card crm-new-account"><div class="crm-card-title">Персональное платное предложение</div><div class="crm-card-sub">Карточка не создаётся до оплаты. После оплаты доступы добавятся к существующему ЛК либо будет создан новый и пароль уйдёт на эту почту.</div><form class="crm-form" id="paid-offer-form"><label><div class="crm-k">EMAIL ПОЛУЧАТЕЛЯ</div><input class="crm-input" id="paid-offer-email" type="email" required placeholder="name@example.com"></label><div class="crm-access-matrix crm-personal-access-matrix" role="table" aria-label="Что откроется после оплаты"><div class="crm-access-matrix-head" role="row"><span>Продукт</span><span>Право</span><span>Старт</span><span>Все уроки</span></div>${[
        ["ACCESS_MASTERCLASS", "Мастер-класс"], ["ACCESS_RECIPES", "Система рецептов"], ["ACCESS_CALORIES", "Калорийный курс"], ["ACCESS_STRENGTH", "Курс тренировок"]
      ].map(([code, name]) => `<div class="crm-access-matrix-row" data-paid-offer-course="${code}"><strong>${name}</strong><label class="crm-access-matrix-cell is-right"><input type="checkbox" data-paid-offer-setting="entitled"><span>✓</span></label><label class="crm-access-matrix-cell is-start"><input type="checkbox" data-paid-offer-setting="start-open" disabled><span>✓</span></label><label class="crm-access-matrix-cell is-all"><input type="checkbox" data-paid-offer-setting="all-lessons-open" disabled><span>✓</span></label></div>`).join("")}</div><div class="crm-two-fields"><label><div class="crm-k">ОБЫЧНАЯ СТОИМОСТЬ</div><input class="crm-input" id="paid-offer-standard" type="number" min="0" step="1" placeholder="например 10800"></label><label><div class="crm-k">ИТОГО К ОПЛАТЕ</div><input class="crm-input" id="paid-offer-final" type="number" min="1" step="1" required placeholder="например 6900"></label></div><label><div class="crm-k">ССЫЛКА ДЕЙСТВУЕТ, ДНЕЙ</div><input class="crm-input" id="paid-offer-days" type="number" min="1" max="365" value="14"></label><button class="crm-btn small">Сформировать ссылку и сообщение</button></form><div id="paid-offer-result"></div><div class="crm-card-sub" style="margin-top:12px">Активные предложения можно отменить; саму секретную ссылку после закрытия окна безопасно не восстанавливаем — вместо этого создайте новую.</div><div id="paid-offer-active"></div></section>` : ""}
      ${state.addManualAccountOpen ? `<section class="crm-card crm-new-account"><div class="crm-card-title">Новый человек</div><div class="crm-card-sub">Создастся пустая карточка без покупок и доступов. Пароль появится здесь и будет поставлен в очередь на отправку по указанной почте.</div><form class="crm-two-fields" id="manual-account-form"><label><div class="crm-k">EMAIL</div><input class="crm-input" id="manual-account-email" type="email" required placeholder="name@example.com"></label><label><div class="crm-k">ИМЯ, ЕСЛИ ИЗВЕСТНО</div><input class="crm-input" id="manual-account-name" maxlength="255"></label><button class="crm-btn small">Создать и отправить пароль</button></form><div id="manual-account-result"></div></section>` : ""}
      <div class="crm-toolbar">
        <input class="crm-search" id="crm-search" placeholder="Поиск по имени, email или Telegram" value="${esc(state.query)}">
        <button class="crm-btn alt" id="crm-refresh">Обновить</button>
      </div>
      <div class="crm-quick-filters" aria-label="Быстрые фильтры"><button class="crm-chip ${filters.buyer_kind === "all" && filters.masterclass_access === "" && filters.accompaniment_status === "all" ? "active" : ""}" data-people-all>Все</button><button class="crm-chip ${filters.buyer_kind === "buyers" ? "active" : ""}" data-buyer-kind="buyers">Покупатели</button><button class="crm-chip ${filters.buyer_kind === "non_buyers" ? "active" : ""}" data-buyer-kind="non_buyers">Лиды</button><button class="crm-chip ${filters.accompaniment_status === "active" ? "active" : ""}" data-accompaniment="active">Сопровождение</button><button class="crm-chip ${filters.accompaniment_status === "former" ? "active" : ""}" data-accompaniment="former">Бывшее сопровождение</button><button class="crm-chip ${filters.masterclass_access === "true" ? "active" : ""}" data-masterclass-access="true">Есть МК</button><button class="crm-chip ${filters.masterclass_access === "false" ? "active" : ""}" data-masterclass-access="false">Нет МК</button><button class="crm-chip" data-view="access">Проблемы доступа</button></div>
      <details class="crm-card crm-filters"><summary>Другие фильтры</summary><form class="crm-payment-toolbar" id="crm-user-filters"><label><span>Первое появление с</span><input class="crm-input" name="first_seen_from" type="date" value="${esc(filters.first_seen_from)}"></label><label><span>по</span><input class="crm-input" name="first_seen_to" type="date" value="${esc(filters.first_seen_to)}"></label><select class="crm-input" id="crm-product-filter" name="product_code"><option value="">Любой продукт</option>${products.map((item) => `<option value="${esc(item.code)}" ${filters.product_code === item.code ? "selected" : ""}>${esc(item.name)}</option>`).join("")}</select><select class="crm-input" name="masterclass_access"><option value="">Доступ к МК: любой</option><option value="true" ${filters.masterclass_access === "true" ? "selected" : ""}>Доступ к МК есть</option><option value="false" ${filters.masterclass_access === "false" ? "selected" : ""}>Нет доступа к МК</option></select><select class="crm-input" id="crm-tag-filter" name="tag_id"><option value="">Любой тег</option>${tags.map((item) => `<option value="${esc(item.id)}" ${filters.tag_id === item.id ? "selected" : ""}>${esc(item.name)}</option>`).join("")}</select><button class="crm-btn small">Применить</button><button class="crm-btn alt small" type="button" id="crm-reset-filters">Сбросить</button></form><div class="crm-filter-help"><p><b>Первое появление</b> — самая ранняя известная запись человека в CRM, а не обязательно вход из Telegram или сайта.</p><p><b>Тег</b> — метка для отбора; он сам по себе не подтверждает оплату и не выдаёт доступ.</p><p><b>Проблемы доступа</b> — очередь спорных исторических случаев. Действующие права меняются в карточке человека.</p></div></details>
      <div id="crm-user-results" class="crm-results"><div class="crm-loading inline">Загружаю людей…</div></div>`;
    bindTop();
    const search = document.getElementById("crm-search");
    let timer;
    search.addEventListener("input", () => {
      clearTimeout(timer);
      state.query = search.value;
      state.offset = 0;
      timer = setTimeout(() => loadUserRows().catch(showError), 300);
    });
    document.getElementById("crm-user-filters").addEventListener("submit", (event) => { event.preventDefault(); state.userFilters = { ...state.userFilters, ...Object.fromEntries(new FormData(event.currentTarget).entries()) }; state.offset = 0; loadUserRows().catch(showError); });
    document.getElementById("crm-reset-filters").addEventListener("click", () => { state.userFilters = { buyer_kind: "all", product_code: "", first_seen_from: "", first_seen_to: "", masterclass_access: "", accompaniment_status: "all", tag_id: "" }; state.offset = 0; renderUsers(false).catch(showError); });
    document.getElementById("crm-refresh").addEventListener("click", () => loadUserRows().catch(showError));
    root.querySelector("[data-people-all]").addEventListener("click", () => { state.userFilters.buyer_kind = "all"; state.userFilters.masterclass_access = ""; state.userFilters.accompaniment_status = "all"; state.offset = 0; renderUsers(false).catch(showError); });
    root.querySelectorAll("[data-buyer-kind]").forEach((button) => button.addEventListener("click", () => { state.userFilters.buyer_kind = button.dataset.buyerKind; state.userFilters.accompaniment_status = "all"; state.offset = 0; renderUsers(false).catch(showError); }));
    root.querySelectorAll("[data-masterclass-access]").forEach((button) => button.addEventListener("click", () => { state.userFilters.masterclass_access = button.dataset.masterclassAccess; state.offset = 0; renderUsers(false).catch(showError); }));
    root.querySelectorAll("[data-accompaniment]").forEach((button) => button.addEventListener("click", () => { state.userFilters.accompaniment_status = button.dataset.accompaniment; state.userFilters.buyer_kind = "all"; state.offset = 0; renderUsers(false).catch(showError); }));
    await loadUserRows();
    if (referenceRequest) referenceRequest.then((loadedReferences) => {
      if (!loadedReferences) return;
      const [loadedProducts, loadedTags] = loadedReferences;
      state.userProducts = loadedProducts; state.userTags = loadedTags;
      const productSelect = document.getElementById("crm-product-filter");
      const tagSelect = document.getElementById("crm-tag-filter");
      if (productSelect) productSelect.innerHTML = `<option value="">Любой продукт</option>${loadedProducts.map((item) => `<option value="${esc(item.code)}">${esc(item.name)}</option>`).join("")}`;
      if (tagSelect) tagSelect.innerHTML = `<option value="">Любой тег</option>${loadedTags.map((item) => `<option value="${esc(item.id)}">${esc(item.name)}</option>`).join("")}`;
      if (productSelect) productSelect.value = filters.product_code;
      if (tagSelect) tagSelect.value = filters.tag_id;
    });
  }

  async function renderTags() {
    root.innerHTML = top("tags") + '<div class="crm-loading">Загружаю теги…</div>';
    bindTop();
    const q = state.tagQuery || "";
    const category = state.tagCategory || "";
    const status = state.tagStatus === undefined ? "active" : state.tagStatus;
    const params = new URLSearchParams({ q, category, status });
    state.tags = await api(`/admin/api/tags?${params}`);
    const categoryOptions = Object.entries(tagCategories).map(([value, label]) => `<option value="${value}">${label}</option>`).join("");
    const cards = state.tags.map((tag) => `
      <article class="crm-card crm-tag-card" data-tag-id="${esc(tag.id)}">
        <div class="crm-tag-head"><div><strong>${esc(tag.name)}</strong><div class="crm-row-meta">${tag.user_count} человек · ${esc(tag.sources || "источник не указан")}</div></div>
          <span class="crm-status ${tag.status === "active" ? "st-paid" : "st-processing"}">${tag.status === "merged" ? `объединён → ${esc(tag.merged_into_name)}` : esc(tag.status)}</span></div>
        ${tag.status === "merged" ? "" : `<div class="crm-tag-edit">
          <input class="crm-input tag-name" value="${esc(tag.name)}">
          <select class="crm-input tag-category">${categoryOptions.replace(`value="${esc(tag.category)}"`, `value="${esc(tag.category)}" selected`)}</select>
          <select class="crm-input tag-status"><option value="active" ${tag.status === "active" ? "selected" : ""}>Активен</option><option value="review" ${tag.status === "review" ? "selected" : ""}>На разбор</option><option value="archived" ${tag.status === "archived" ? "selected" : ""}>Архив</option></select>
          <button class="crm-btn small tag-save">Сохранить</button>
          <button class="crm-btn alt small tag-merge">Объединить</button>
        </div>`}
      </article>`).join("");
    root.innerHTML = top("tags") + `
      <div class="crm-toolbar crm-tag-toolbar">
        <input class="crm-search" id="tag-search" placeholder="Поиск тега" value="${esc(q)}">
        <select class="crm-input" id="tag-category-filter"><option value="">Все группы</option>${categoryOptions}</select>
        <select class="crm-input" id="tag-status-filter"><option value="active">Активные</option><option value="review">На разбор</option><option value="archived">Архив</option><option value="merged">Объединённые</option><option value="">Все</option></select>
      </div>
      <section class="crm-card"><div class="crm-card-title">Порядок в тегах <span class="crm-card-sub">${state.tags.length} вариантов</span></div>
        <div class="crm-row-meta">Переименование сразу меняет название у всех людей. «Объединить» сохраняет исходные назначения и показывает основной тег — действие обратимо.</div></section>
      <div class="crm-tag-list">${cards || '<div class="crm-card crm-empty">Теги не найдены</div>'}</div>
      <div class="crm-foot">Исходные назначения LeadTeh сохраняются · покупки остаются отдельными фактами</div>`;
    bindTop();
    document.getElementById("tag-category-filter").value = category;
    document.getElementById("tag-status-filter").value = status;
    let timer;
    document.getElementById("tag-search").addEventListener("input", (event) => {
      clearTimeout(timer);
      state.tagQuery = event.target.value;
      timer = setTimeout(() => renderTags().catch(showError), 300);
    });
    document.getElementById("tag-category-filter").addEventListener("change", (event) => {
      state.tagCategory = event.target.value;
      renderTags().catch(showError);
    });
    document.getElementById("tag-status-filter").addEventListener("change", (event) => {
      state.tagStatus = event.target.value;
      renderTags().catch(showError);
    });
    root.querySelectorAll(".crm-tag-card").forEach((card) => {
      const id = card.dataset.tagId;
      const save = card.querySelector(".tag-save");
      if (save) save.addEventListener("click", async () => {
        await api(`/admin/api/tags/${id}`, { method: "PATCH", body: JSON.stringify({
          name: card.querySelector(".tag-name").value,
          category: card.querySelector(".tag-category").value,
          status: card.querySelector(".tag-status").value
        }) });
        state.userTags = null;
        await renderTags();
      });
      const merge = card.querySelector(".tag-merge");
      if (merge) merge.addEventListener("click", async () => {
        const targetName = window.prompt("Введите точное название основного тега, в который объединяем:");
        if (!targetName) return;
        await api(`/admin/api/tags/${id}/merge`, { method: "POST", body: JSON.stringify({ target_name: targetName }) });
        state.userTags = null;
        await renderTags();
      });
    });
  }

  async function renderTagAudit() {
    root.innerHTML = top("tags") + '<div class="crm-loading">Собираю каталог тегов…</div>';
    bindTop();
    const [tags, variables] = await Promise.all([
      api("/admin/api/tags?status="), api("/admin/api/audit/variables")
    ]);
    const labels = {content:"Материалы",source:"Источники",tariff:"Тарифы и подсказки",
      purchase:"Подтверждения покупок",subscription:"Подписки",routing:"Маршрутизация",
      access_hint:"Проверка доступов",review:"На разбор",content_review:"Контент на разбор",
      refund:"Возвраты",lottery:"Лотерея",
      funnel:"Архив — старые воронки",intensive:"Архив — старый интенсив",
      obsolete:"Архив — устаревшее",technical:"Архив — служебное"};
    const grouped = {};
    tags.forEach((tag) => (grouped[tag.category] ||= []).push(tag));
    const columns = Object.entries(labels).map(([key,label]) => {
      const items = grouped[key] || [];
      return `<section class="crm-tag-column"><h3>${label} · ${items.length}</h3>${items.map((tag) =>
        `<button class="crm-tag-chip" data-tag-id="${esc(tag.id)}"><strong>${esc(tag.name)}</strong><small>${tag.user_count} человек · ${esc(tag.status)}${tag.audit_reason ? ` · ${esc(tag.audit_reason)}` : ""}</small></button>`
      ).join("") || '<div class="crm-row-meta">Пусто</div>'}</section>`;
    }).join("");
    const variableActions = variables.reduce((acc,item) => { acc[item.action]=(acc[item.action]||0)+1; return acc; },{});
    root.innerHTML = top("tags") + `
      <div class="crm-review-banner">Старые теги не удалены: архив скрыт из карточек, объединения обратимы, сомнительные записи находятся в «На разбор».</div>
      <div class="crm-tag-board">${columns}</div>
      <section class="crm-card" style="margin-top:10px"><div class="crm-card-title">Переменные LeadTeh <span class="crm-card-sub">${variables.length} разобрано</span></div>
        <div class="crm-row-meta">Не превращаем 227 технических переменных в колонки CRM. Итог аудита: ${Object.entries(variableActions).map(([k,v])=>`${esc(k)} — ${v}`).join(" · ")}</div></section>
      <div class="crm-foot">Нажмите тег, чтобы открыть точное редактирование</div>`;
    bindTop();
    root.querySelectorAll("[data-tag-id]").forEach((button) => button.addEventListener("click", () => {
      state.tagQuery = button.querySelector("strong").textContent; state.tagStatus = ""; renderTags().catch(showError);
    }));
  }

  async function renderAccessReviews() {
    root.innerHTML = top("access") + '<div class="crm-loading">Загружаю очередь…</div>';
    bindTop();
    const rows = await api("/admin/api/access-reviews");
    root.innerHTML = top("access") + `<section class="crm-card"><div class="crm-card-title">Ручная проверка доступов <span class="crm-card-sub">${rows.length} человек</span></div>
      <div class="crm-row-meta">Сначала человек регистрируется в личном кабинете, затем связывает Telegram по email. Никакой исторический тег не выдаёт доступ автоматически.</div></section>
      <div class="crm-list">${rows.map((user) => `<article class="crm-client"><button class="crm-client-button" data-user-id="${esc(user.id)}"><div class="crm-client-top"><div><div class="crm-name">${esc(user.display_name || user.email || user.telegram || "Без имени")}</div><div class="crm-email">${esc(user.email || "ждём регистрацию/email")} ${user.telegram ? `· @${esc(user.telegram)}` : ""}</div></div><span class="crm-status st-processing">${esc(user.access_review_status)}</span></div><div class="crm-row-meta">Покупок: ${user.purchase_count} · Tilda: ${esc(user.tilda_access_status)}</div></button></article>`).join("") || '<div class="crm-card crm-empty">Очередь пуста</div>'}</div>`;
    bindTop(); bindUserCards();
  }

  async function renderPayments() {
    root.innerHTML = top("payments") + '<div class="crm-loading">Загружаю оплаты…</div>';
    bindTop();
    const filters = state.paymentFilters;
    const params = new URLSearchParams({ limit: String(paymentPageSize), offset: String(state.paymentOffset) });
    Object.entries(filters).forEach(([key, value]) => { if (value !== "") params.set(key, value); });
    if (state.paymentSnapshotAt) params.set("snapshot_at", state.paymentSnapshotAt);
    const productRequest = state.userProducts ? Promise.resolve(state.userProducts) : api("/admin/api/payment-products").catch(() => null);
    const payments = await api(`/admin/api/payments?${params}`);
    const products = state.userProducts || [];
    state.payments = payments;
    if (!state.paymentSnapshotAt && payments[0] && payments[0].snapshot_at) state.paymentSnapshotAt = payments[0].snapshot_at;
    const rows = state.payments.map((payment) => `
      <tr ${payment.user_id ? `data-user-id="${esc(payment.user_id)}"` : ""}>
        <td>${date(payment.paid_at || payment.source_event_at, true)}</td>
        <td><strong>${esc(payment.display_name || payment.payer_name || "Без имени")}</strong><div class="crm-email">${esc(payment.email || (payment.user_id ? "" : "ещё не привязан к карточке"))}</div></td>
        <td>${esc(payment.product_name || "Продукт не определён")}${payment.external_order_id ? `<div class="crm-row-meta">№ ${esc(payment.external_order_id)}</div>` : ""}${payment.review_status === "pending" || !["paid","confirmed"].includes(payment.status) ? `<div class="crm-payment-warning">${payment.review_status === "pending" ? "нужна проверка" : esc(payment.status)}</div>` : ""}</td>
        <td class="crm-money crm-payment-amount">${payment.amount_is_estimated ? "≈ " : ""}${money(payment.amount)}</td>
      </tr>`).join("");
    root.innerHTML = top("payments") + `<form class="crm-payment-toolbar" id="payment-filters">
        <input class="crm-input" id="payment-q" placeholder="Человек, email или продукт" value="${esc(filters.q)}">
        <select class="crm-input" id="payment-product"><option value="">Все продукты</option>${products.map((item) => `<option value="${esc(item.code)}" ${filters.product_code === item.code ? "selected" : ""}>${esc(item.name)}</option>`).join("")}</select>
        <label><span>С</span><input class="crm-input" id="payment-from" type="date" value="${esc(filters.date_from)}"></label>
        <label><span>По</span><input class="crm-input" id="payment-to" type="date" value="${esc(filters.date_to)}"></label>
        <select class="crm-input" id="payment-kind"><option value="all">Факт и оценки</option><option value="actual" ${filters.amount_kind === "actual" ? "selected" : ""}>Только факт</option><option value="estimated" ${filters.amount_kind === "estimated" ? "selected" : ""}>Только оценки</option></select>
        <button class="crm-btn" type="submit">Показать</button>
      </form>
      <div class="crm-table-wrap"><table class="crm-table">
        <thead><tr><th>Дата</th><th>Человек</th><th>Что куплено</th><th>Сумма</th></tr></thead>
        <tbody>${rows || '<tr><td colspan="4" class="crm-empty">Оплат пока нет</td></tr>'}</tbody>
      </table></div>
      <div class="crm-pager"><button class="crm-btn alt small" id="payment-prev" ${state.paymentOffset === 0 ? "disabled" : ""}>← Предыдущие</button><span>${state.payments.length ? `${state.paymentOffset + 1}–${state.paymentOffset + state.payments.length}` : "0"}</span><button class="crm-btn alt small" id="payment-next" ${state.payments.length < paymentPageSize ? "disabled" : ""}>Следующие →</button></div>`;
    bindTop();
    bindUserCards();
    document.getElementById("payment-filters").addEventListener("submit", (event) => {
      event.preventDefault();
      state.paymentFilters = {
        q: document.getElementById("payment-q").value,
        product_code: document.getElementById("payment-product").value,
        date_from: document.getElementById("payment-from").value,
        date_to: document.getElementById("payment-to").value,
        amount_kind: document.getElementById("payment-kind").value
      };
      state.paymentOffset = 0;
      state.paymentSnapshotAt = null;
      renderPayments().catch(showError);
    });
    document.getElementById("payment-prev").addEventListener("click", () => { state.paymentOffset = Math.max(0, state.paymentOffset - paymentPageSize); renderPayments().catch(showError); });
    document.getElementById("payment-next").addEventListener("click", () => { state.paymentOffset += paymentPageSize; renderPayments().catch(showError); });
    productRequest.then((loadedProducts) => {
      if (!loadedProducts) return;
      state.userProducts = loadedProducts;
      const select = document.getElementById("payment-product");
      if (!select) return;
      select.innerHTML = `<option value="">Все продукты</option>${loadedProducts.map((item) => `<option value="${esc(item.code)}">${esc(item.name)}</option>`).join("")}`;
      select.value = filters.product_code;
    });
  }

  function renderStructure() {
    root.innerHTML = top("structure") + `
      <section class="crm-card">
        <div class="crm-card-title">Главный принцип</div>
        <p>Один человек хранится один раз в таблице <strong>users</strong>. Email, Telegram, оплаты, доступы, теги и данные приложений присоединяются к нему по единому <strong>user_id</strong>.</p>
        <p class="crm-row-meta">Поэтому база не превращается в одну таблицу с сотнями колонок, а карточка клиента собирает связанные сведения в одном понятном экране.</p>
        <p class="crm-row-meta"><strong>История</strong> — перенесённые данные, которые могут быть неполными. <strong>Новая система</strong> — клиенты, созданные текущим API после переключения интеграций.</p>
      </section>
      <div class="crm-flow">
        <div class="crm-flow-step"><strong>1. Человек</strong>users → основная карточка и постоянный user_id</div>
        <div class="crm-flow-step"><strong>2. Контакты</strong>user_emails + messenger_accounts → почты, Telegram и будущие каналы</div>
        <div class="crm-flow-step"><strong>3. Продажи</strong>payments → каждая попытка оплаты и купленный продукт</div>
        <div class="crm-flow-step"><strong>4. Доступ</strong>products + product_access_rules → user_accesses → что именно разрешено человеку</div>
        <div class="crm-flow-step"><strong>5. Работа с клиентом</strong>tags + user_tags + client_notes + attribution_events → сегменты, заметки и источники</div>
        <div class="crm-flow-step"><strong>6. Приложения</strong>отдельные таблицы DQS, тренировок и других продуктов будут ссылаться на тот же users.id</div>
      </div>
      <div class="crm-structure-grid">
        <section class="crm-card"><div class="crm-card-title">CRM-ядро</div><div class="crm-row-meta">users, user_emails, messenger_accounts, payments, attribution_events, tags, user_tags, client_notes</div></section>
        <section class="crm-card"><div class="crm-card-title">Продукты и права</div><div class="crm-row-meta">products, product_aliases, resources, product_access_rules, user_accesses</div></section>
        <section class="crm-card"><div class="crm-card-title">Контроль переноса</div><div class="crm-row-meta">import_batches, legacy_import_records, user_merge_events — технический журнал импорта и объединения дублей</div></section>
      </div>
      <section class="crm-card" style="margin-top:10px">
        <div class="crm-card-title">Полный паспорт базы</div>
        <p class="crm-row-meta">В документе перечислены все таблицы, их поля, связи, правила изменения и схема добавления будущих приложений.</p>
        <a class="crm-doc-link" href="https://github.com/armagedongt/edabalans.ru/blob/main/docs/CRM_DATA_MODEL.md" target="_blank" rel="noopener">Открыть документ</a>
      </section>
      <div class="crm-foot">Эта вкладка и документ обновляются вместе с каждой миграцией структуры базы</div>`;
    bindTop();
  }

  function purchaseCard(item, user) {
    const code = String(item.product_code || "").toUpperCase();
    const tone = /CONSULT|COACHING/.test(code) ? "is-service" : /DQS|ADDON|RECIPE/.test(code) || item.tariff === "Дополнение" ? "is-addon" : "is-core";
    const details = [
      date(item.paid_at || item.purchased_at || item.source_event_at, false),
      item.external_order_id ? `№ ${item.external_order_id}` : "",
    ].filter(Boolean).join(" · ");
    const amount = item.amount === undefined || item.amount === null
      ? ""
      : `<strong class="crm-purchase-amount">${item.amount_is_estimated ? "≈ " : ""}${money(item.amount)}</strong>`;
    return `<div class="crm-preview crm-purchase-preview" data-preview-kind="progress" data-preview-user="${esc(user.id)}"><button class="crm-preview-trigger crm-purchase-item ${tone}" type="button" aria-expanded="false" aria-label="Показать прогресс: ${esc(item.product_name || "продукт")}"><span class="crm-purchase-main"><span><strong>${esc(item.product_name || "Продукт не определён")}</strong>${item.tariff ? `<span class="crm-purchase-tariff">${esc(item.tariff)}</span>` : ""}</span>${amount}</span>${details && details !== "—" ? `<span class="crm-row-meta">${esc(details)}</span>` : ""}</button><div class="crm-popover" role="tooltip"><div class="crm-popover-loading">Загружаю…</div></div></div>`;
  }

  function previewCourseAccesses(userId, courses, modules) {
    if (state.courseAccessPreview && state.courseAccessPreview.userId === userId) return state.courseAccessPreview;
    state.courseAccessPreview = {
      userId,
      openCode: null,
      items: (courses || []).map((item) => ({ code:item.resource_code, name:item.name, entitled:item.entitled, startOpen:item.start_open, allLessonsOpen:item.all_lessons_open, available:item.available })),
      apps: Object.fromEntries(["dqs", "strength", "metabolism"].map((code) => {
        const item = modules && modules[code] || {};
        return [code, {
          entitled: Boolean(item.entitled),
          startOpen: Boolean(item.start_open),
          manualStartOpen: Boolean(item.manual_start_open)
        }];
      }))
    };
    return state.courseAccessPreview;
  }

  function accessMatrixCell(value, tone, title) {
    return `<span class="crm-access-matrix-cell ${value ? `is-${tone}` : "is-empty"}" title="${esc(title)}">${value ? "✓" : "—"}</span>`;
  }

  function courseAccessPreview(userId, courses, modules) {
    const preview = previewCourseAccesses(userId, courses, modules);
    const rows = preview.items.map((item) => `
      <div class="crm-access-matrix-row" data-course-code="${esc(item.code)}">
        <strong>${esc(item.name)}</strong>
        ${accessMatrixCell(item.entitled, "right", "Право на курс")}
        ${accessMatrixCell(item.startOpen, "start", "Открыт для старта")}
        ${accessMatrixCell(item.allLessonsOpen, "all", "Все уроки открыты")}
        <button class="crm-course-access-control" type="button" data-course-configure aria-expanded="${String(preview.openCode === item.code)}" aria-label="${preview.openCode === item.code ? "Скрыть" : "Настроить"} доступ к курсу ${esc(item.name)}">${preview.openCode === item.code ? "Скрыть" : "Настроить"}</button>
        ${preview.openCode === item.code ? `<div class="crm-course-access-popover">
            <label class="crm-course-check"><input type="checkbox" data-course-setting="entitled" ${item.entitled ? "checked" : ""}><span><strong>Право на курс</strong><small>Выдано после покупки либо вручную.</small></span></label>
            <label class="crm-course-check"><input type="checkbox" data-course-setting="start-open" ${item.startOpen ? "checked" : ""} ${item.entitled ? "" : "disabled"}><span><strong>Открыт для старта</strong><small>Ученик может начать курс сейчас.</small></span></label>
            <label class="crm-course-check"><input type="checkbox" data-course-setting="all-lessons-open" ${item.allLessonsOpen ? "checked" : ""} ${item.entitled && item.startOpen ? "" : "disabled"}><span><strong>Все уроки открыты</strong><small>Иначе действует обычный порядок открытия.</small></span></label>
          </div>` : ""}
      </div>`).join("");
    return `<section class="crm-card crm-course-access-card" id="course-access-preview">
      <div class="crm-card-title">Курсы и доступы</div>
      <div id="course-access" class="crm-access-matrix" role="table" aria-label="Настройка курсовых доступов">
        <div class="crm-access-matrix-head" role="row"><span>Курс</span><span>Право на курс</span><span>Открыт для старта</span><span>Все уроки открыты</span><span></span></div>
        ${rows}
      </div>
      <details class="crm-access-applications" open>
        <summary>Приложения <span>отдельные права</span></summary>
        <div class="crm-access-app-list">
          <div class="crm-access-app-head"><span>Приложение</span><span>Право</span><span>Открыто</span></div>${[
          ["dqs", "DQS"],
          ["strength", "Дневник силовых тренировок"],
          ["metabolism", "Калькулятор метаболизма"],
        ].map(([code, name]) => {
          const item = preview.apps[code];
          const state = item.startOpen ? "✓" : "—";
          const note = item.manualStartOpen ? "вручную" : item.startOpen ? "по правилу" : "по программе";
          return `<div class="crm-app-access">
            <strong>${name}</strong>
            ${accessMatrixCell(item.entitled, "right", item.entitled ? "Право есть" : "Права нет")}
            <label class="crm-app-start" title="Включает или отменяет только ручное открытие сейчас"><input type="checkbox" aria-label="Открыть сейчас: ${esc(name)}" data-app-access="${code}" ${item.manualStartOpen ? "checked" : ""}><span class="crm-app-start-state ${item.startOpen ? "is-open" : ""}">${state}</span><small>${note}</small></label>
          </div>`;
        }).join("")}</div>
      </details>
    </section>`;
  }

  function bindCourseAccessPreview(userId) {
    const previewElement = document.getElementById("course-access-preview");
    if (!previewElement) return;
    previewElement.querySelectorAll("[data-course-configure]").forEach((button) => {
      button.addEventListener("click", () => {
        const preview = previewCourseAccesses(userId);
        const code = button.closest("[data-course-code]").dataset.courseCode;
        preview.openCode = preview.openCode === code ? null : code;
        previewElement.outerHTML = courseAccessPreview(userId);
        bindCourseAccessPreview(userId);
      });
    });
    previewElement.querySelectorAll("[data-app-access]").forEach((input) => {
      input.addEventListener("change", async () => {
        const checked = input.checked;
        input.disabled = true;
        try {
          await api(`/admin/api/users/${userId}/app-accesses/${input.dataset.appAccess}`, {
            method:"PUT", body:JSON.stringify({start_open:checked})
          });
          await refreshUser(userId);
        } catch (error) {
          input.checked = !checked;
          input.disabled = false;
          alert(error.message);
        }
      });
    });
    previewElement.querySelectorAll("[data-course-setting]").forEach((input) => {
      input.addEventListener("change", async () => {
        const preview = previewCourseAccesses(userId);
        const code = input.closest("[data-course-code]").dataset.courseCode;
        const item = preview.items.find((course) => course.code === code);
        if (!item) return;
        preview.openCode = code;
        if (input.dataset.courseSetting === "entitled") {
          item.entitled = input.checked;
          if (!item.entitled) { item.startOpen = false; item.allLessonsOpen = false; }
        }
        if (input.dataset.courseSetting === "start-open") {
          item.startOpen = input.checked;
          if (!item.startOpen) item.allLessonsOpen = false;
        }
        if (input.dataset.courseSetting === "all-lessons-open") item.allLessonsOpen = input.checked;
        try {
          const result = await api(`/admin/api/users/${userId}/course-accesses/${code}`, {method:"PUT", body:JSON.stringify({entitled:item.entitled,start_open:item.startOpen,all_lessons_open:item.allLessonsOpen})});
          preview.items = result.courses.map((course) => ({code:course.resource_code,name:course.name,entitled:course.entitled,startOpen:course.start_open,allLessonsOpen:course.all_lessons_open,available:course.available}));
        } catch (error) { alert(error.message); }
        previewElement.outerHTML = courseAccessPreview(userId);
        bindCourseAccessPreview(userId);
      });
    });
  }

  function accountIdentityCard(user) {
    const membership = user.tilda_membership;
    const registeredEmails = user.emails.filter((item) => item.verification_status === "tilda_registered");
    const tildaStatus = membership ? "Найден в выгрузке" : registeredEmails.length ? "Регистрация подтверждена" : "Не проверено";
    const memberStatus = membership && ({Active:"Активен",Inactive:"Неактивен"}[membership.account_status] || membership.account_status);
    return `<section class="crm-card" id="crm-account-identity"><div class="crm-card-title">Личные кабинеты</div>
      <div class="crm-row"><div class="crm-k">КАБИНЕТ САЙТА</div><div class="crm-row-main"><strong>${user.credential.exists ? "Создан" : "Не создан"}</strong></div>${user.credential.created_at ? `<div class="crm-row-meta">Создан ${date(user.credential.created_at, true)}</div>` : ""}</div>
      <div class="crm-row"><div class="crm-k">КАБИНЕТ TILDA</div><div class="crm-row-main"><strong>${tildaStatus}</strong>${memberStatus ? `<span>${esc(memberStatus)}</span>` : ""}</div>
        ${registeredEmails.length ? `<div class="crm-row-meta">Email регистрации: ${registeredEmails.map((item) => esc(item.email)).join(", ")}</div>` : ""}
        ${membership ? `<div class="crm-row-meta">Регистрация: ${date(membership.member_created_at, true)} · Последняя активность: ${date(membership.last_active_at, true)}</div><div class="crm-row-meta"><strong>Группы Tilda:</strong> ${membership.groups.length ? membership.groups.map(esc).join(" · ") : "групп нет"}</div><div class="crm-row-meta">Сохранённая выгрузка Tilda${membership.imported_at ? ` · загружена ${date(membership.imported_at, true)}` : ""}. Текущее состояние проверяется в Tilda.</div>` : `<div class="crm-row-meta">${registeredEmails.length ? "Список групп не загружен." : "Регистрация и группы Tilda не проверены."}</div>`}
      </div></section>`;
  }

  async function openUser(id, updateUrl = true) {
    if (updateUrl && new URLSearchParams(location.search).get("user") !== id) {
      setCurrentUserUrl(id);
    }
    root.innerHTML = top("") + '<div class="crm-loading">Открываю карточку…</div>';
    const user = await loadUserDetail(id);
    state.courseAccessPreview = null;
    const [moduleResult, personalLinkResult, courseResult] = await Promise.all([
      api(`/admin/api/users/${id}/modules`),
      api(`/admin/api/users/${id}/personal-access-links`),
      api(`/admin/api/users/${id}/course-accesses`)
    ]);
    const modules = moduleResult.modules;
    const personalLinks = personalLinkResult.links || [];
    let botState = null;
    try { botState = await api(`/bot-api/users/${id}`); } catch (_) { /* Telegram may not be connected yet. */ }
    const primaryEmail = user.emails[0] && user.emails[0].email;
    const stage = clientStage(user);
    const otherTags = user.tags.filter((item) => item.category !== "purchase");
    const purchasedByCode = new Map((user.purchased_products || []).map((item) => [item.product_code, item]));
    const confirmedPayments = (user.payments || []).filter((item) => ["paid", "confirmed"].includes(item.status));
    const purchaseHistory = confirmedPayments.length
      ? confirmedPayments.map((item) => ({ ...purchasedByCode.get(item.product_code), ...item, tariff: item.tariff || (purchasedByCode.get(item.product_code) || {}).tariff }))
      : (user.purchased_products || []);
    const firstPayment = [...confirmedPayments].sort((left, right) => String(left.paid_at || left.source_event_at || "").localeCompare(String(right.paid_at || right.source_event_at || "")))[0];
    const accessByCode = Array.from(user.accesses.filter((item) => !item.revoked_at).reduce((groups, item) => {
      const current = groups.get(item.code);
      if (!current || (current.paused_at && !item.paused_at)) groups.set(item.code, item);
      return groups;
    }, new Map()).values());
    root.innerHTML = `
      <div class="crm-profile-head">
        <div class="crm-profile-id">
          <button class="crm-back" id="crm-back">← Назад</button>
          <div class="crm-profile-identity"><div class="crm-name">${esc(user.display_name || primaryEmail || "Без имени")}</div>
          <span class="crm-profile-email">${esc(primaryEmail || "email не указан")}</span><span class="crm-profile-messengers">${profileMessengerButton(user, "telegram")}${profileMessengerButton(user, "max")}</span></div>
        </div>
      </div>
      <section class="crm-card crm-apps-card"><div class="crm-card-title">Человек в системе</div>
        <div class="crm-app-links">
          <a class="crm-app-link available" href="/admin/client-diary?user=${user.id}"><strong>Дневник</strong><span>открыть разбор</span></a>
          <a class="crm-app-link ${modules.dqs.exists || modules.dqs.has_access ? "available" : "disabled"}" href="${modules.dqs.exists || modules.dqs.has_access ? `/admin/dqs?user=${user.id}` : "#"}"><strong>DQS</strong><span>${modules.dqs.exists ? "открыть аналитику" : modules.dqs.has_access ? "доступ есть, данных нет" : "нет доступа"}</span></a>
          <a class="crm-app-link ${modules.strength.exists || modules.strength.has_access ? "available" : "disabled"}" href="${modules.strength.exists || modules.strength.has_access ? `/admin/strength?user=${user.id}` : "#"}"><strong>Силовые</strong><span>${modules.strength.exists ? "открыть тренировки" : modules.strength.has_access ? "открыть приложение" : "нет доступа"}</span></a>
          <a class="crm-app-link ${modules.metabolism.exists || modules.metabolism.has_access ? "available" : "disabled"}" href="${modules.metabolism.exists || modules.metabolism.has_access ? `/admin/metabolism?user=${user.id}` : "#"}"><strong>Метаболизм</strong><span>${modules.metabolism.exists ? "открыть расчёт" : modules.metabolism.has_access ? "открыть приложение" : "нет доступа"}</span></a>
        </div>
      </section>
      <div class="crm-profile-summary">
        <div><span>Первое появление</span><strong>${date(user.first_seen_at, false)}</strong></div>
        <div><span>Первая оплата</span><strong>${firstPayment ? date(firstPayment.paid_at || firstPayment.source_event_at, false) : "—"}</strong><em>${paymentDelayFromBot(user, firstPayment)}</em></div>
        <div><span>Оплачено</span>${previewTrigger("payments", user, `<strong>${money(user.ltv_rub)}</strong>`)}</div>
        <div><span>Статус и прогресс</span>${previewTrigger("progress", user, `<span class="crm-stage is-${stage.code}">${esc(stage.label)}</span>`)}</div>
        <div><span>Подписка</span><span class="crm-channel-state ${channelState(user).tone}">${channelState(user).label}</span></div>
      </div>
      <section class="crm-card crm-coaching-payments"><div class="crm-card-title">Оплаченное сопровождение</div>
        ${user.coaching_payments ? `<div class="crm-row"><strong>${user.coaching_payments.payment_count} оплат · ${money(user.coaching_payments.amount_rub)}</strong></div>
        <div class="crm-row-meta">По подписке: ${user.coaching_payments.monthly_payments} · Другие оплаты сопровождения: ${user.coaching_payments.other_payments}${user.coaching_payments.unknown_amount_count ? ` · Без подтверждённой суммы в рублях: ${user.coaching_payments.unknown_amount_count}` : ""}</div>` : '<div class="crm-row-meta">Сведения об оплатах сопровождения не загружены.</div>'}
        <div class="crm-card-sub">Считаются подтверждённые оплаты с назначением «сопровождение». Свободная оплата должна быть связана с человеком и услугой. Число оплат не заменяет даты реально проведённой работы.</div>
      </section>
      ${historicalSections(user)}
      <section class="crm-card crm-note-card"><div class="crm-card-title">Заметки</div>
        <div class="crm-note-layout"><form class="crm-form" id="note-form"><textarea class="crm-textarea" id="note-body" placeholder="Добавить комментарий о клиенте"></textarea><button class="crm-btn small" type="submit">Сохранить заметку</button></form>
        <div class="crm-note-history">${user.notes.slice(0, 3).map((item) => `<div class="crm-row"><div>${esc(item.body)}</div><div class="crm-row-meta">${date(item.created_at, true)} · ${esc(item.author)}</div></div>`).join("") || '<div class="crm-empty">Заметок пока нет</div>'}${user.notes.length > 3 ? `<div class="crm-row-meta">Ещё ${user.notes.length - 3} заметок</div>` : ""}</div></div>
      </section>
      <div class="crm-profile-main-grid">
        <div class="crm-profile-stack">
        ${courseAccessPreview(id, courseResult.courses, modules)}
        <section class="crm-card crm-journey-card"><div class="crm-card-title">Путь по сайту и ботам</div>
          ${(user.observed_contacts || []).map(contact => `<div class="crm-row-meta">Контакт из персональной ссылки: ${esc(contact.platform === "telegram" ? "Telegram" : "MAX")} · ${esc(contact.username || contact.first_name || contact.platform_user_id)}${contact.source_bot ? ` · @${esc(contact.source_bot.replace(/^@/, ""))}` : ""} · <a href="/crm?user=${esc(contact.user_id)}">Карточка контакта и его путь</a></div>`).join("")}
          ${(user.browser_journey || []).length ? user.browser_journey.map(item => `<div class="crm-row-meta">${date(item.occurred_at)} · ${esc(({visitor_state:"Связь браузера с контактом", browser_page:"Открытие страницы", browser_action:"Переход", start_first:"Первый старт бота", start_repeat:"Повторный старт бота"})[item.event_type] || item.event_type)}${item.source_bot ? ` · @${esc(item.source_bot.replace(/^@/, ""))}` : ""}${item.page_url ? ` · ${esc(item.page_url)}` : ""}${item.raw_query?.utm_source ? ` · ${esc(item.raw_query.utm_source)}` : ""}${item.raw_query?.utm_campaign ? ` / ${esc(item.raw_query.utm_campaign)}` : ""}</div>`).join("") : '<div class="crm-row-meta">Переходы ещё не сохранены</div>'}
        </section>
        <section class="crm-card crm-purchases-card"><div class="crm-card-title">История покупок</div>
          <div class="crm-purchase-grid">${purchaseHistory.map((item) => purchaseCard(item, user)).join("") || '<div class="crm-empty">Подтверждённых покупок пока нет</div>'}</div>
          ${user.credential.exists && ["pending", "conflict", "waiting_registration"].includes(user.access_review_status) ? '<p class="crm-row-meta">После завершения проверки клиент сможет открыть действующие доступы.</p><button class="crm-btn small" id="complete-access-review" type="button">Завершить проверку доступов</button><p class="crm-row-meta" id="complete-access-review-status" role="status"></p>' : ""}
          ${personalLinkResult.confirmed_upgrade_enabled ? '<p class="crm-row-meta">Доплаты за обновление показаны в личном кабинете.</p>' : personalLinkResult.confirmed_upgrade_eligible ? '<button class="crm-btn small" id="confirm-upgrade" type="button">Подтвердить прежнюю покупку и показать доплаты в ЛК</button><p class="crm-row-meta" id="confirm-upgrade-status" role="status"></p>' : ""}
          <details class="crm-inline-personal"><summary><strong>Ссылка для текущего ЛК</strong></summary>
            <form class="crm-form" id="personal-link-form">
              <div class="crm-card-sub">Для каждого выбранного курса задайте право, старт и порядок открытия материалов.</div>
              <div class="crm-access-matrix crm-personal-access-matrix" role="table" aria-label="Настройка доступа в персональной ссылке">
                <div class="crm-access-matrix-head" role="row"><span>Курс</span><span>Право на курс</span><span>Открыт для старта</span><span>Все уроки открыты</span><span></span></div>
                ${courseResult.courses.map((course) => `<div class="crm-access-matrix-row" data-personal-course="${esc(course.resource_code)}"><strong>${esc(course.name)}</strong><label class="crm-access-matrix-cell is-right"><input type="checkbox" data-personal-setting="entitled"><span>✓</span></label><label class="crm-access-matrix-cell is-start"><input type="checkbox" data-personal-setting="start-open" disabled><span>✓</span></label><label class="crm-access-matrix-cell is-all"><input type="checkbox" data-personal-setting="all-lessons-open" disabled><span>✓</span></label><span></span></div>`).join("")}
              </div>
              <div class="crm-two-fields"><label><div class="crm-k">ОБЫЧНАЯ СТОИМОСТЬ</div><input class="crm-input" id="personal-standard" type="number" min="0" step="1" placeholder="например 10800"></label><label><div class="crm-k">ИТОГО</div><input class="crm-input" id="personal-final" type="number" min="0" step="1" value="0"></label></div>
              <label><div class="crm-k">ССЫЛКА ДЕЙСТВУЕТ, ДНЕЙ</div><input class="crm-input" id="personal-days" type="number" min="1" max="365" value="14"></label>
              <button class="crm-btn small">Сформировать ссылку и сообщение</button>
            </form>
            <div id="personal-link-result"></div>
            ${personalLinks.length ? `<div class="crm-card-sub" style="margin-top:14px">Последние ссылки</div>${personalLinks.slice(0,5).map((item)=>`<div class="crm-row"><div class="crm-row-main"><span>${item.mode==='free'?'Бесплатно':money(item.final_amount)}</span><strong>${esc(item.status)}</strong></div><div class="crm-row-meta">${esc(item.resources.join(', '))} · до ${date(item.expires_at,true)}</div></div>`).join("")}` : ""}
          </details>
        </section>
        <section class="crm-card"><div class="crm-card-title">Этапы рассылки <span class="crm-card-sub">${botState ? esc(botState.run_status || "без цепочки") : "не подключена"}</span></div>
            ${botState ? `<div class="crm-row-meta">Шаг: ${esc(botState.current_step || "—")} · отправлено ${botState.sent} из ${botState.total}</div>
              <div style="height:8px;background:#edf1ea;border-radius:8px;overflow:hidden;margin:10px 0"><div style="height:100%;width:${botState.total ? Math.min(100, botState.sent / botState.total * 100) : 0}%;background:#2f6b47"></div></div>
              ${botState.error ? `<div class="crm-row-meta" style="color:#a83d16">${esc(botState.error)}</div>` : ""}
              ` : '<div class="crm-row-meta">У клиента нет доступного контакта в боте. Сообщение можно скопировать и отправить самостоятельно.</div>'}
            <form class="crm-form" id="telegram-message-form">
              <div class="crm-two-fields"><button class="crm-btn small" id="prepare-account-message" type="button" ${user.credential.password_available && primaryEmail ? "" : "disabled"}>Подготовить логин и пароль</button><button class="crm-btn small" id="copy-account-message" type="button">Скопировать сообщение</button></div>
              ${!user.credential.password_available ? '<div class="crm-row-meta">Сначала создайте пароль в блоке «Контакты».</div>' : ""}
              <label><div class="crm-k">СООБЩЕНИЕ ЧЕЛОВЕКУ</div><textarea class="crm-textarea" id="telegram-message" rows="10" placeholder="Подготовьте сообщение с доступами или напишите свой текст"></textarea></label>
              <div class="crm-two-fields"><button class="crm-btn small" id="send-account-message" type="submit" ${botState ? "" : "disabled"}>Отправить в бота</button><button class="crm-btn small" id="send-account-email" type="button" ${primaryEmail ? "" : "disabled"}>Отправить на почту</button></div>
              <div class="crm-row-meta" id="account-message-status" role="status"></div>
            </form>
        </section>
        </div>
        <div class="crm-profile-stack">
          <section class="crm-card"><div class="crm-card-title">Контакты</div>
            <form class="crm-form" id="name-form"><label><div class="crm-k">ИМЯ</div><input class="crm-input" id="display-name" value="${esc(user.display_name || "")}"></label>
              <button class="crm-btn small" type="submit">Сохранить имя</button></form>
            ${user.emails.map((item) => `<div class="crm-row"><div class="crm-row-main"><span>${esc(item.email)}</span><span>${item.primary ? "основной" : ""}</span></div>${item.verification_status === "tilda_registered" ? '<div class="crm-row-meta">Регистрация в Tilda подтверждена выгрузкой</div>' : ""}</div>`).join("") || `<form class="crm-two" id="email-form"><input class="crm-input" id="link-email" type="email" placeholder="Email после регистрации в ЛК"><button class="crm-btn small">Связать</button></form>`}
            ${user.phones.map((item) => `<div class="crm-row"><div class="crm-row-main"><span>${esc(item.phone)}</span><span>телефон</span></div></div>`).join("")}
            <div class="crm-row"><div class="crm-k">ВХОД В ЛИЧНЫЙ КАБИНЕТ</div><div class="crm-row-main"><span>${user.credential.exists ? "Пароль создан" : "Пароль ещё не создан"}</span><code id="account-password-value">••••••••</code></div><div class="crm-two" style="margin-top:10px"><button class="crm-btn small" id="reveal-account-password" type="button" ${user.credential.password_available ? "" : "disabled"}>Показать пароль</button><button class="crm-btn small" id="reset-account-password" type="button">${user.credential.exists ? "Задать новый" : "Создать пароль"}</button></div></div>
          </section>
        <section class="crm-card"><div class="crm-card-title">Теги</div><div class="crm-tags">${otherTags.map((item) => `<span class="crm-tag">${esc(item.name)}</span>`).join("") || '<span class="crm-tag empty">тегов нет</span>'}</div>
            <form class="crm-two" id="tag-form" style="margin-top:10px"><input class="crm-input" id="tag-name" placeholder="Например: рассылка 100"><button class="crm-btn small" type="submit">Добавить</button></form>
        </section>
        </div>
      </div>
      ${accountIdentityCard(user)}`;

    bindTop();
    const paidOfferForm = document.getElementById("paid-offer-form");
    if (paidOfferForm) {
      const activeOffers = document.getElementById("paid-offer-active");
      const loadActiveOffers = async () => {
        try {
          const result = await api("/admin/api/personal-access-links");
          const rows = result.links || [];
          activeOffers.innerHTML = rows.length ? rows.map((item) => `<div class="crm-row"><div class="crm-row-main"><span>${esc(item.email)} · ${esc((item.resources || []).join(", "))}</span><strong>${esc(String(item.final_amount))} ₽</strong></div><div class="crm-row-meta">до ${esc((item.expires_at || "").slice(0, 10))}${item.checkout_started ? " · оплата начата" : ""}</div><button class="crm-btn alt small" type="button" data-cancel-paid-offer="${esc(item.id)}">Отменить</button></div>`).join("") : "";
          activeOffers.querySelectorAll("[data-cancel-paid-offer]").forEach((button) => button.addEventListener("click", async () => {
            if (!window.confirm("Отменить это предложение? Уже открытая ссылка больше не оплатится.")) return;
            await api(`/admin/api/personal-access-links/${button.dataset.cancelPaidOffer}/cancel`, {method:"POST"});
            await loadActiveOffers();
          }));
        } catch (_) { activeOffers.innerHTML = ""; }
      };
      void loadActiveOffers();
      const synchronize = (input) => {
        const row = input.closest("[data-paid-offer-course]");
        const right = row.querySelector('[data-paid-offer-setting="entitled"]');
        const start = row.querySelector('[data-paid-offer-setting="start-open"]');
        const all = row.querySelector('[data-paid-offer-setting="all-lessons-open"]');
        if (input.dataset.paidOfferSetting === "entitled" && !right.checked) { start.checked = false; all.checked = false; }
        if (input.dataset.paidOfferSetting === "start-open" && !start.checked) all.checked = false;
        start.disabled = !right.checked; all.disabled = !right.checked || !start.checked;
      };
      root.querySelectorAll("[data-paid-offer-setting]").forEach((input) => input.addEventListener("change", () => synchronize(input)));
      paidOfferForm.addEventListener("submit", async (event) => {
        event.preventDefault();
        const resourceSettings = Array.from(root.querySelectorAll("[data-paid-offer-course]")).map((row) => ({ resource_code:row.dataset.paidOfferCourse, start_open:row.querySelector('[data-paid-offer-setting="start-open"]').checked, all_lessons_open:row.querySelector('[data-paid-offer-setting="all-lessons-open"]').checked, entitled:row.querySelector('[data-paid-offer-setting="entitled"]').checked })).filter((item) => item.entitled);
        if (!resourceSettings.length) { document.getElementById("paid-offer-result").innerHTML = '<div class="crm-review-banner">Выберите хотя бы один продукт.</div>'; return; }
        const standardValue = document.getElementById("paid-offer-standard").value;
        const result = await api("/admin/api/personal-access-links", {method:"POST", body:JSON.stringify({email:document.getElementById("paid-offer-email").value, resource_codes:resourceSettings.map((item)=>item.resource_code), resource_settings:resourceSettings.map(({entitled,...item})=>item), standard_amount:standardValue===""?null:Number(standardValue), final_amount:Number(document.getElementById("paid-offer-final").value), expires_days:Number(document.getElementById("paid-offer-days").value||14)})});
        document.getElementById("paid-offer-result").innerHTML = `<textarea class="crm-textarea" id="paid-offer-ready-text" readonly>${esc(result.telegram_text)}</textarea><button class="crm-btn small" id="copy-paid-offer-text" type="button">Скопировать сообщение</button>`;
        document.getElementById("copy-paid-offer-text").onclick = async () => { await copyText(result.telegram_text); document.getElementById("copy-paid-offer-text").textContent = "Скопировано"; };
        await loadActiveOffers();
      });
    }
    const manualAccountForm = document.getElementById("manual-account-form");
    if (manualAccountForm) manualAccountForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const result = await api("/admin/api/users", { method:"POST", body:JSON.stringify({ email:document.getElementById("manual-account-email").value, display_name:document.getElementById("manual-account-name").value }) });
      document.getElementById("manual-account-result").innerHTML = `<div class="crm-review-banner">Карточка создана, письмо поставлено в очередь. Пароль: <code>${esc(result.password)}</code> <button class="crm-btn small" id="manual-password-copy" type="button">Скопировать</button></div>`;
      document.getElementById("manual-password-copy").addEventListener("click", async () => { await copyText(result.password); document.getElementById("manual-password-copy").textContent = "Скопировано"; });
      state.userDetails.delete(result.user_id);
      await loadUserRows();
    });
    bindUserPreviews();
    bindCourseAccessPreview(id);
    const completeReview = document.getElementById("complete-access-review");
    if (completeReview) completeReview.addEventListener("click", async () => {
      completeReview.disabled = true;
      const status = document.getElementById("complete-access-review-status");
      try {
        await api(`/admin/api/users/${id}/access-review`, {
          method:"PATCH",
          body:JSON.stringify({status:"completed",tilda_status:user.tilda_access_status,note:user.access_review_note}),
        });
        await refreshUser(id);
      } catch (error) {
        if (status.isConnected) status.textContent = error.message;
        else showError(error);
        completeReview.disabled = false;
      }
    });
    const confirmUpgrade = document.getElementById("confirm-upgrade");
    if (confirmUpgrade) confirmUpgrade.addEventListener("click", async () => {
      confirmUpgrade.disabled = true;
      const status = document.getElementById("confirm-upgrade-status");
      try {
        await api(`/admin/api/users/${id}/confirmed-upgrade`, {method:"POST"});
        await refreshUser(id);
      } catch (error) {
        if (status.isConnected) status.textContent = error.message;
        else showError(error);
        confirmUpgrade.disabled = false;
      }
    });
    document.getElementById("crm-back").addEventListener("click", () => {
      setCurrentUserUrl(null);
      showView(state.view);
    });
    document.getElementById("name-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      await api(`/admin/api/users/${id}`, { method: "PATCH", body: JSON.stringify({ display_name: document.getElementById("display-name").value }) });
      await refreshUser(id);
    });
    const emailForm = document.getElementById("email-form");
    if (emailForm) emailForm.addEventListener("submit", async (event) => { event.preventDefault(); await api(`/admin/api/users/${id}/email`, {method:"POST", body:JSON.stringify({email:document.getElementById("link-email").value})}); await refreshUser(id); });
    document.getElementById("reveal-account-password").addEventListener("click", async () => {
      const result = await api(`/admin/api/users/${id}/credential/reveal`, {method:"POST"});
      document.getElementById("account-password-value").textContent = result.password;
    });
    document.getElementById("reset-account-password").addEventListener("click", async () => {
      if (user.credential.exists && !window.confirm("Текущий пароль перестанет работать, а все активные входы клиента завершатся. Продолжить?")) return;
      const result = await api(`/admin/api/users/${id}/credential/reset`, {method:"POST"});
      await refreshUser(id);
      document.getElementById("account-password-value").textContent = result.password;
    });
    root.querySelectorAll("[data-personal-setting]").forEach((input) => input.addEventListener("change", () => {
      const row = input.closest("[data-personal-course]");
      const right = row.querySelector('[data-personal-setting="entitled"]');
      const start = row.querySelector('[data-personal-setting="start-open"]');
      const all = row.querySelector('[data-personal-setting="all-lessons-open"]');
      if (input.dataset.personalSetting === "entitled" && !right.checked) { start.checked = false; all.checked = false; }
      if (input.dataset.personalSetting === "start-open" && !start.checked) all.checked = false;
      start.disabled = !right.checked; all.disabled = !right.checked || !start.checked;
    }));
    document.getElementById("personal-link-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const resourceSettings = Array.from(root.querySelectorAll("[data-personal-course]")).map((row) => ({ resource_code:row.dataset.personalCourse, start_open:row.querySelector('[data-personal-setting="start-open"]').checked, all_lessons_open:row.querySelector('[data-personal-setting="all-lessons-open"]').checked, entitled:row.querySelector('[data-personal-setting="entitled"]').checked })).filter((item) => item.entitled);
      const resourceCodes = resourceSettings.map((item) => item.resource_code);
      if (!resourceCodes.length) { document.getElementById("personal-link-result").innerHTML = '<div class="crm-review-banner">Выберите хотя бы один продукт.</div>'; return; }
      const standardValue = document.getElementById("personal-standard").value;
      const result = await api(`/admin/api/users/${id}/personal-access-links`, {method:"POST",body:JSON.stringify({resource_codes:resourceCodes,resource_settings:resourceSettings.map(({entitled,...item})=>item),standard_amount:standardValue===""?null:Number(standardValue),final_amount:Number(document.getElementById("personal-final").value||0),expires_days:Number(document.getElementById("personal-days").value||14)})});
      document.getElementById("personal-link-result").innerHTML = `<textarea class="crm-textarea" id="personal-ready-text" readonly>${esc(result.telegram_text)}</textarea><button class="crm-btn small" id="copy-personal-text" type="button">Скопировать сообщение</button>`;
      document.getElementById("copy-personal-text").onclick = async () => { await navigator.clipboard.writeText(result.telegram_text); document.getElementById("copy-personal-text").textContent = "Скопировано"; };
    });
    root.querySelectorAll(".revoke-access").forEach((button)=>button.addEventListener("click", async()=>{ if (!window.confirm("Закрыть этот доступ?")) return; await api(`/admin/api/users/${id}/accesses/${button.dataset.code}`, {method:"DELETE"}); await refreshUser(id); }));
    root.querySelectorAll(".pause-access").forEach((button)=>button.addEventListener("click", async()=>{ await api(`/admin/api/users/${id}/accesses/${button.dataset.code}/pause`, {method:"POST"}); await refreshUser(id); }));
    root.querySelectorAll(".resume-access").forEach((button)=>button.addEventListener("click", async()=>{ await api(`/admin/api/users/${id}/accesses/${button.dataset.code}/resume`, {method:"POST"}); await refreshUser(id); }));
    document.getElementById("tag-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const name = document.getElementById("tag-name").value.trim();
      if (!name) return;
      await api(`/admin/api/users/${id}/tags`, { method: "POST", body: JSON.stringify({ name }) });
      await refreshUser(id);
    });
    document.getElementById("note-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const body = document.getElementById("note-body").value.trim();
      if (!body) return;
      await api(`/admin/api/users/${id}/notes`, { method: "POST", body: JSON.stringify({ body }) });
      await refreshUser(id);
    });
    const telegramForm = document.getElementById("telegram-message-form");
    const messageField = document.getElementById("telegram-message");
    const messageStatus = document.getElementById("account-message-status");
    document.getElementById("send-account-email").addEventListener("click", async (event) => {
      const text = messageField.value;
      if (!text.trim()) { messageStatus.textContent = "Сначала подготовьте или напишите сообщение."; return; }
      const button = event.currentTarget;
      button.disabled = true;
      try {
        const result = await api(`/admin/api/users/${id}/messages/email`, {method:"POST",body:JSON.stringify({text})});
        messageStatus.textContent = `Письмо поставлено в очередь отправки на ${result.email}.`;
      } catch (error) { messageStatus.textContent = error.message; }
      finally { button.disabled = false; }
    });
    document.getElementById("prepare-account-message").addEventListener("click", async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      try {
        const [credential, currentCourses, currentModules] = await Promise.all([
          api(`/admin/api/users/${id}/credential/reveal`, {method:"POST"}),
          api(`/admin/api/users/${id}/course-accesses`),
          api(`/admin/api/users/${id}/modules`)
        ]);
        const courses = currentCourses.courses.filter(course => course.entitled).map(course =>
          `• ${course.name} — ${!course.start_open ? "начало по условиям программы" : course.all_lessons_open ? "материалы открыты сразу" : "можно начать, материалы открываются последовательно"}.`
        );
        const applications = [["dqs", "Quality Score (DQS)"], ["metabolism", "Калькулятор метаболизма"], ["strength", "Дневник силовых тренировок"]]
          .filter(([code]) => currentModules.modules[code]?.has_access)
          .map(([code, name]) => `• ${name} — ${currentModules.modules[code].start_open ? "доступен" : "откроется по условиям программы"}.`);
        messageField.value = [
          `${user.display_name || "Здравствуйте"}, ваш личный кабинет готов.`,
          "", `Вход: ${location.origin.replace("://admin.", "://")}/lk`, `Логин: ${primaryEmail}`, `Пароль: ${credential.password}`,
          "", "Ваши доступы:", ...(courses.length || applications.length ? [...courses, ...applications] : ["Доступы к программам пока не выданы."]),
          "", "Если возникнут проблемы со входом или доступами, напишите мне."
        ].join("\n");
        messageStatus.textContent = "Сообщение подготовлено. Можно отредактировать, скопировать или отправить в бота.";
      } catch (error) { messageStatus.textContent = error.message; }
      finally { button.disabled = false; }
    });
    document.getElementById("copy-account-message").addEventListener("click", async () => {
      if (!messageField.value.trim()) { messageStatus.textContent = "Сначала подготовьте или напишите сообщение."; return; }
      try {
        const copied = await copyText(messageField.value);
        messageStatus.textContent = copied ? "Сообщение скопировано." : "Не удалось скопировать. Выделите текст и скопируйте вручную.";
      }
      catch (error) { messageStatus.textContent = error.message; }
    });
    if (telegramForm) telegramForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const text = messageField.value.trim();
      if (!text || !botState) return;
      const button = document.getElementById("send-account-message");
      button.disabled = true;
      try {
        await api(`/bot-api/users/${id}/messages`, { method: "POST", body: JSON.stringify({ text }) });
        messageStatus.textContent = "Сообщение отправлено в бота.";
      } catch (error) { messageStatus.textContent = error.message; }
      finally { button.disabled = false; }
    });
  }

  async function refreshUser(id) {
    state.userDetails.delete(id);
    await openUser(id);
  }

  async function loadHome(view) {
    return showView(view || state.view);
  }

  async function showView(view) {
    if (view !== state.view && (view === "users" || view === "buyers")) state.offset = 0;
    if (view !== state.view && view === "payments") { state.paymentOffset = 0; state.paymentSnapshotAt = null; }
    state.view = view;
    if (view === "payments") return renderPayments();
    if (view === "reconciliation") return renderReconciliation();
    if (view === "access") return renderAccessReviews();
    if (view === "tags") return renderTagAudit();
    if (view === "structure") return renderStructure();
    return renderUsers(view === "buyers");
  }

  function showError(error) {
    root.innerHTML = `<div class="crm-error"><strong>CRM не загрузилась</strong><div style="margin-top:8px">${esc(error.message)}</div><button class="crm-btn" style="margin-top:14px" id="retry">Повторить</button></div>`;
    const retry = document.getElementById("retry");
    if (retry) retry.addEventListener("click", () => loadHome().catch(showError));
  }

  async function initialise() {
    const params = new URLSearchParams(location.search); state.query = params.get("q") || "";
    if (params.get("people") === "leads") state.userFilters.buyer_kind = "non_buyers";
    const requestedView = params.get("view");
    const view = ["payments", "reconciliation"].includes(requestedView) ? requestedView : "users";
    const initialUser = params.get("user");
    if (initialUser) {
      state.view = view;
      await openUser(initialUser, false);
      if (location.hash === "#course-access") document.getElementById("course-access")?.scrollIntoView();
      return;
    }
    state.addManualAccountOpen = view === "users" && params.get("create") === "1";
    await showView(view);
    if (state.addManualAccountOpen) document.getElementById("manual-account-email")?.focus();
  }

  window.addEventListener("popstate", () => {
    const params = new URLSearchParams(location.search);
    const userId = params.get("user");
    const requestedView = params.get("view");
    const view = ["payments", "reconciliation"].includes(requestedView) ? requestedView : "users";
    if (userId) {
      state.view = view;
      openUser(userId, false).catch(showError);
    } else showView(view).catch(showError);
  });

  initialise().catch(showError);
})();
