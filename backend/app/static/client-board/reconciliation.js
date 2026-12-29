(() => {
  "use strict";
  const route = "/admin/client-board/";
  const apiRoot = "/admin/api/crm/reconciliation";
  const params = new URLSearchParams(location.search);
  const view = params.get("view");
  const active = ["reconciliation", "history", "historical-sales"].includes(view);
  const page = document.querySelector("#board-reconciliation");
  const queueDialog = document.querySelector("#board-queue-dialog");
  const queueTrigger = document.querySelector('[data-board-view="reconciliation"]');
  const panel = !active ? queueDialog?.querySelector("[data-queue-content]") : page;

  queueTrigger?.addEventListener("click", event => {
    if (active || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || queueDialog.open) return;
    event.preventDefault();
    panel.innerHTML = '<p class="empty" role="status">Загружаю данные…</p>';
    queueDialog.showModal();
    showQueue().catch(showError);
  });
  queueDialog?.addEventListener("close", () => queueTrigger.focus({preventScroll:true}));
  const states = {open: "Открытые", deferred: "Отложенные", closed: "Закрытые", archive: "Архив без карточки"};
  const pageSize = 50;
  let state = Object.hasOwn(states, params.get("status")) ? params.get("status") : "open";
  let category = params.get("category") || "";
  let offset = 0;
  let generation = 0;

  const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) =>
    ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})[c]);
  const json = (value) => esc(JSON.stringify(value, null, 2));
  const date = (value) => {
    if (!value) return "";
    const instant = new Date(value);
    return Number.isNaN(instant.getTime()) ? value : instant.toLocaleString("ru-RU", {
      dateStyle: "medium", timeStyle: "short", timeZone: "Europe/Moscow",
    });
  };
  const paymentStatus = {paid: "Оплачено", pending: "Ожидает оплаты", cancelled: "Отменено", failed: "Ошибка", refunded: "Возврат"};
  const emailStatus = {verified: "Подтверждена", unverified: "Не подтверждена"};
  const sourceDetails = (title, value) => value && Object.keys(value).length
    ? `<details class="board-history-record"><summary>${esc(title)}</summary><pre>${json(value)}</pre></details>` : "";
  const linkTo = (query) => route + "?" + new URLSearchParams(query);

  function records(items) {
    return items.map(({data = {}, state, source, source_link: link}) => {
      const url = typeof link === "string" && link.startsWith("https://") ? link : "";
      const heading = data["название"] || data.purpose_raw || data.product_name_raw || data["Мастер-класс"] || data.source || source;
      const amount = data.amount ?? data["сумма"];
      const when = data.paid_at || data["дата оплаты"];
      const label = [source && source !== heading ? source : "", state === "candidate" ? "Предварительная связь" : "",
        data["как учтено"] || data["режим"] || data["основание привязки"] || ""].filter(Boolean).join(" · ");
      return `<details class="board-history-record"><summary>${esc(heading)}${amount == null ? "" : ` · ${esc(amount)} ${esc(data.currency || "₽")}`}${when ? ` · ${esc(when)}` : ""}</summary>
        ${label ? `<p class="muted">${esc(label)}</p>` : ""}
        ${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">Открыть источник</a>` : ""}
        <pre>${json(data)}</pre></details>`;
    }).join("");
  }
  const supplementaryLabels = {
    id: "Идентификатор CRM", status: "Статус записи", data_origin: "Происхождение данных",
    accompaniment_status: "Статус сопровождения", first_seen_at: "Первое появление",
    access_review_status: "Статус проверки доступов", access_review_note: "Заметка о проверке доступов",
    tilda_access_status: "Доступ в Tilda", tilda_membership: "Снимок кабинета Tilda",
    product_progress: "Прогресс продуктов", emails: "Почтовые адреса", credential: "Состояние входа",
    messengers: "Мессенджеры", phones: "Телефоны", purchase_count: "Число покупок",
    coaching_payments: "Оплаты сопровождения", ltv_rub: "Подтверждённая сумма",
    estimated_ltv_rub: "Оценочная сумма", total_ltv_rub: "Полная учтённая сумма",
    payments: "Платёжные записи", purchased_products: "Купленные продукты", accesses: "Выданные права",
    observed_contacts: "Контакты, замеченные при оплате", browser_journey: "История переходов и сообщений",
    attribution: "Источники и переходы", tags: "Теги", notes: "Заметки", masterclass: "События и анкеты Мастер-класса",
  };

  window.BoardReconciliation = {active, records, showProfile, loadPerson, fetchAdmin, profileSections, profileEditors, bindProfileEditors, additionalFields};
  function updateOpenCount(count) {
    const badge = document.querySelector("[data-reconciliation-count]");
    if (!badge || typeof count !== "number") return;
    badge.textContent = count;
    badge.hidden = count === 0;
    badge.parentElement.setAttribute("aria-label", count ? "Непонятки: " + count : "Непонятки");
  }

  if (!active || view !== "reconciliation") {
    fetchAdmin(apiRoot + "?state=open&limit=1").then(data => updateOpenCount(data.state_counts?.open)).catch(() => {});
  }

  if (!panel) return;
  if (active) {
    document.querySelector("#workspace").hidden = true;
    panel.hidden = false;
    panel.innerHTML = '<p class="empty" role="status">Загружаю данные…</p>';
    if (view === "reconciliation") queueTrigger?.setAttribute("aria-current", "page");
    if (view === "historical-sales") document.querySelector('[data-board-view="sales"]')?.setAttribute("aria-current", "page");
  }

  async function fetchAdmin(path, method = "GET", data = null, signal = undefined) {
    const response = await fetch(path, {
      method, signal, credentials: "same-origin", cache: "no-store",
      headers: data ? {"Content-Type": "application/json", "X-Client-Board-Request": "1"} : {},
      body: data ? JSON.stringify(data) : undefined,
    });
    if (response.status === 401) {
      location.assign("/admin?" + new URLSearchParams({next: location.pathname + location.search}));
      throw new Error("Требуется вход администратора");
    }
    const result = await response.json().catch(() => null);
    if (!response.ok) throw new Error(typeof result?.detail === "string" ? result.detail : "Не удалось загрузить данные");
    return result;
  }

  function showError(error) {
    panel.innerHTML = `<section class="card board-history-card"><p role="alert">${esc(error.message)}</p>
      <a class="control" href="${esc(location.pathname + location.search)}">Повторить</a></section>`;
  }

  function question(item) {
    const profile = item.owner ? `<a class="control" href="${esc(linkTo({view: "history", user: item.owner, from: "reconciliation", status: state, category}))}">Открыть карточку</a>` : "";
    return `<article class="card board-history-card"><h3>${esc(item.caption)}</h3><p class="muted">${esc(item.category)}</p>
      ${item.suggestion ? `<p>${esc(item.suggestion)}</p>` : ""}${profile}
      ${sourceDetails("Данные источника", item.incoming)}${sourceDetails("Данные CRM", item.current)}
      <form class="board-history-form" data-case="${esc(item.id)}" data-version="${esc(item.version)}">
      <label>Заметка<textarea name="note" rows="2" maxlength="4000">${esc(item.note)}</textarea></label>
      <div class="board-history-actions">
      <button type="submit" class="control" value="${esc(item.state)}">Сохранить заметку</button>
      ${item.state !== "open" ? '<button type="submit" class="control" value="open">Вернуть в работу</button>' : ""}
      ${item.state === "open" ? '<button type="submit" class="control" value="deferred">Отложить</button>' : ""}
      ${item.state !== "closed" ? '<button type="submit" class="control" value="closed">Закрыть вопрос</button>' : ""}
      </div><span class="muted" role="status"></span></form></article>`;
  }

  async function showQueue() {
    const current = ++generation;
    const archive = state === "archive";
    const query = new URLSearchParams({offset, limit: pageSize});
    if (!archive) query.set("state", state);
    if (!archive && category) query.set("category", category);
    let data;
    try { data = await fetchAdmin(apiRoot + (archive ? "/archive?" : "?") + query); }
    catch (error) { if (current === generation) throw error; return; }
    if (current !== generation) return;
    const stateCounts = data.state_counts || {};
    updateOpenCount(stateCounts.open);
    const categories = Object.entries(data.category_counts || {}).sort(([a], [b]) => a.localeCompare(b, "ru"));
    if (category && !categories.some(([name]) => name === category)) categories.push([category, 0]);
    panel.innerHTML = `${active ? '<h2 class="board-history-title">Непонятки</h2>' : ""}
      <section class="card board-history-card">
        <nav class="tabs board-history-actions" aria-label="Состояние вопросов">${Object.entries(states).map(([key, title]) =>
          `<button type="button" data-queue-state="${key}" aria-pressed="${key === state}">${title}${stateCounts[key] == null ? "" : ` (${stateCounts[key]})`}</button>`).join("")}</nav>
        ${archive ? "" : `<nav class="board-history-actions" aria-label="Виды вопросов">
          <button type="button" class="control" data-queue-category="" aria-pressed="${!category}">Все виды</button>
          ${categories.map(([name, count]) => `<button type="button" class="control" data-queue-category="${esc(name)}" aria-pressed="${category === name}">${esc(name)} (${count})</button>`).join("")}</nav>`}
        ${archive ? "" : `<details><summary>Добавить вопрос</summary>
          <form class="board-history-form">
            <label>Заголовок<input name="caption" maxlength="255" required></label>
            <label>Заметка<textarea name="note" rows="2" maxlength="4000"></textarea></label>
            <div class="board-history-actions"><button class="primary" type="submit">Добавить</button></div>
            <span class="muted" role="status"></span>
          </form></details>`}
      </section>
      ${archive ? "" : '<details class="card board-history-card" data-access-review-queue><summary>Проверка доступов</summary><div data-access-review-list></div></details>'}
      ${data.rows.length ? archive ? `<section class="card board-history-card">${records(data.rows)}</section>` : data.rows.map(question).join("") : '<p class="empty">Пока пусто</p>'}
      <nav class="board-history-actions" aria-label="Страницы">
        ${offset ? '<button class="control" type="button" data-queue-page="-1">Назад</button>' : ""}
        ${data.more ? '<button class="control" type="button" data-queue-page="1">Дальше</button>' : ""}
      </nav>`;
    panel.querySelector("[data-access-review-queue]")?.addEventListener("toggle", event => {
      if (event.currentTarget.open) window.BoardRegister?.mountAccessReview(event.currentTarget.querySelector("[data-access-review-list]"));
    });
  }

  async function showHistoricalSales() {
    const start = Math.max(0,Number.parseInt(params.get("offset"),10) || 0);
    const q = params.get("q") || "";
    const query = new URLSearchParams({offset:start,limit:pageSize,q});
    const {rows,more} = await fetchAdmin(apiRoot + "/purchases?" + query);
    const state = {view,q,offset:start};
    panel.innerHTML = `<div class="board-history-actions">
      <a class="control" href="${esc(linkTo({view:"sales"}))}">К продажам</a></div>
      <h2 class="board-history-title">Исторические оплаты</h2>
      <form class="card board-register-filters" action="${route}">
        <input type="hidden" name="view" value="historical-sales">
        <label>Поиск<input type="search" name="q" maxlength="255" value="${esc(q)}" placeholder="Имя, почта или назначение"></label>
        <button class="primary" type="submit">Показать</button>
      </form>
      ${rows.length ? rows.map(item => `<section class="card board-history-card">
        <a href="${esc(linkTo({view:"history",user:item.owner,from:view,back:new URLSearchParams(state)}))}">
          ${esc(item.display_name || item.data?.email || "Без имени")}</a>
        ${records([item])}</section>`).join("") : '<p class="empty">Исторические оплаты не найдены</p>'}
      <nav class="board-history-actions" aria-label="Страницы">
        ${start ? `<a class="control" href="${esc(linkTo({...state,offset:Math.max(0,start-pageSize)}))}">Назад</a>` : ""}
        ${more ? `<a class="control" href="${esc(linkTo({...state,offset:start+pageSize}))}">Дальше</a>` : ""}
      </nav>`;
  }

  function bindCourseEditor(panel,userPath) {
    const details = panel.querySelector("[data-profile-courses]");
    if (!details) return;
    const editor = details.querySelector("[data-course-editor]");
    function render(courses, message = "") {
      editor.innerHTML = courses.map(course => `<form class="board-history-form board-history-record" data-course="${esc(course.resource_code)}">
        <h4>${esc(course.name)}</h4><fieldset${course.available ? "" : " disabled"}>
          <label><input type="checkbox" name="entitled"${course.entitled ? " checked" : ""}> Право на курс</label>
          <label><input type="checkbox" name="start_open"${course.start_open ? " checked" : ""}${course.entitled ? "" : " disabled"}> Открыть старт</label>
          <label><input type="checkbox" name="all_lessons_open"${course.all_lessons_open ? " checked" : ""}${course.start_open ? "" : " disabled"}> Открыть все уроки</label>
          <button type="submit" class="control">Сохранить</button>
        </fieldset><span role="status">${message === course.resource_code ? "Сохранено" : ""}</span></form>`).join("");
    }
    let loaded = false;
    details.addEventListener("toggle", async () => {
      if (!details.open || loaded) return;
      loaded = true;
      try { render((await fetchAdmin(userPath + "/course-accesses")).courses); }
      catch (error) { editor.textContent = error.message; loaded = false; }
    });
    editor.addEventListener("change", (event) => {
      const {entitled,start_open,all_lessons_open} = event.target.form.elements;
      if (!entitled.checked) start_open.checked = false;
      if (!start_open.checked) all_lessons_open.checked = false;
      start_open.disabled = !entitled.checked;
      all_lessons_open.disabled = !start_open.checked;
    });
    editor.addEventListener("submit", async (event) => {
      event.preventDefault();
      const form = event.target;
      const code = form.dataset.course;
      const data = Object.fromEntries([...form.querySelectorAll("input")].map(input => [input.name,input.checked]));
      editor.querySelectorAll("fieldset").forEach(fieldset => { fieldset.disabled = true; });
      try {
        const result = await fetchAdmin(userPath + "/course-accesses/" + encodeURIComponent(code),"PUT",data);
        render(result.courses,code);
      } catch (error) {
        const courses = await fetchAdmin(userPath + "/course-accesses").catch(() => null);
        if (courses) render(courses.courses);
        else loaded = false;
        const status = [...editor.querySelectorAll("[data-course]")].find(item => item.dataset.course === code)?.querySelector("[role=status]");
        if (status) status.textContent = error.message;
      }
    });
  }

  function loadPerson(id, signal) {
    return fetchAdmin("/admin/api/users/" + encodeURIComponent(id), "GET", null, signal);
  }

  function transferLetters(user) {
    const letters = user.tilda_transfer_letters || [];
    if (!letters.length) return "";
    const status = {sent: "Отправлено", excluded: "Исключено", failed: "Ошибка", draft: "Черновик", pending: "Ожидало отправки", retry: "Ожидало повтора", superseded: "Устарело"};
    return `<section class="board-additional-history"><h4>Письма переноса кабинета</h4>${letters.map(letter => `
      <details class="board-history-record" data-transfer-letter data-letter-url="${esc("/admin/api/users/" + encodeURIComponent(user.id) + "/tilda-transfer-letters/" + encodeURIComponent(letter.id))}">
        <summary>${esc(status[letter.status] || letter.status)} · ${esc(date(letter.sent_at || letter.created_at))}</summary>
        <button type="button" class="control" data-letter-read>Показать сохранённое письмо</button>
        <pre data-letter-text></pre>
      </details>`).join("")}</section>`;
  }

  document.addEventListener("click", async event => {
    const button = event.target.closest("[data-letter-read]");
    if (!button) return;
    const record = button.closest("[data-transfer-letter]");
    const output = record.querySelector("[data-letter-text]");
    button.disabled = true;
    try {
      const letter = await fetchAdmin(record.dataset.letterUrl);
      const labels = {prepare_tilda_letter: "Подготовлено", refresh_tilda_letter: "Обновлено", edit_tilda_letter: "Изменено", launch_tilda_letter: "Запущено", view_tilda_letter: "Просмотрено"};
      const audit = (letter.audit || []).map(event => date(event.at) + " · " + (labels[event.action] || event.action) + " · " + event.actor);
      output.textContent = ["Кому: " + letter.recipient, "Тема: " + letter.subject, "", letter.text,
        ...(audit.length ? ["", "История действий", ...audit] : [])].join("\n");
    } catch (error) {
      output.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });

  function additionalFields(user, used = []) {
    const standard = new Set(used);
    const rows = Object.entries(supplementaryLabels).flatMap(([key, title]) => {
      if (standard.has(key)) return [];
      let value = user[key];
      if (key === "credential" && value) {
        const {exists, password_available, password_version, issued_via, created_at, updated_at} = value;
        value = {exists, password_available, password_version, issued_via, created_at, updated_at};
      }
      if (key === "browser_journey" && Array.isArray(value) && value.length) {
        const labels = {
          visitor_state: "Связь с браузером", browser_page: "Открытие страницы", browser_action: "Действие на сайте",
          start_first: "Первый старт бота", start_repeat: "Повторный старт бота", start_maintenance: "Старт во время обслуживания",
          campaign_direct_sent: "Отправка сообщения", campaign_family_sent: "Отправка из серии",
          campaign_skipped: "Пропуск", campaign_opportunity: "Условие продолжения",
        };
        const families = {
          diary: "Дневник питания", two_types: "Два типа людей", finished_subscribed: "Статья дочитана, есть подписка",
        };
        const events = value.map(event => {
          const query = event.raw_query || {};
          const path = typeof event.page_url === "string" ? event.page_url.split(/[?#]/, 1)[0] : "";
          const post = event.channel_post || (query.utm_medium === "ch" && query.utm_content);
          const details = [
            date(event.occurred_at), labels[event.event_type] || event.event_type,
            event.source_bot, event.action, path,
            post && `Пост канала №${post}`,
            event.post_code && `Сообщение ${event.post_code}`,
            !event.post_code && (families[event.family] || event.family),
            ({threads: "Threads", pikabu: "Пикабу", yandex: "Яндекс.Директ"})[event.channel_source]
              || event.channel_source || query.utm_source, query.utm_campaign,
            query.utm_content && query.utm_medium !== "ch" &&
              (query.utm_medium === "bot" ? `Ссылка из сообщения ${query.utm_content}` : `Метка ${query.utm_content}`),
          ].filter(Boolean);
          return `<div class="board-history-record">${esc(details.join(" · "))}</div>`;
        });
        return [`<dt>${esc(title)}</dt><dd>${events.join("")}</dd>`];
      }
      if (value == null || value === "" || (Array.isArray(value) && !value.length)) return [];
      if (key === "observed_contacts" && Array.isArray(value)) {
        const contacts = value.map(contact => {
          const id = contact?.user_id;
          const card = typeof id === "string" && /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(id)
            ? `<a href="${esc(linkTo({filter: "leads", buyer_kind: "all", user: id}))}">Карточка контакта и его путь</a>` : "";
          return `<div><pre>${json(contact)}</pre>${card}</div>`;
        }).join("");
        return [`<dt>${esc(title)}</dt><dd>${contacts}</dd>`];
      }
      return [`<dt>${esc(title)}</dt><dd>${typeof value === "object" ? `<pre>${json(value)}</pre>` : esc(value)}</dd>`];
    });
    const history = records(user.historical_sources || []);
    const letters = transferLetters(user);
    return `${rows.length ? `<dl class="board-additional-fields">${rows.join("")}</dl>` : ""}
      ${history ? `<section class="board-additional-history"><h4>Исторические источники</h4>${history}</section>` : ""}
      ${letters}
      ${rows.length || history || letters ? "" : '<p class="muted">Дополнительных сведений пока нет</p>'}`;
  }

  function profileRows(user, row, group) {
    const observed = user.marketing_observations || {};
    const entry = observed.channel_entry;
    const channel = entry ? row("Последний вход через канал", [entry.source === "yandex" ? "Яндекс.Директ" : entry.source,
      entry.messenger === "max" ? "MAX" : "Telegram", entry.campaign, entry.ad && `Объявление: ${entry.ad}`, date(entry.at)].filter(Boolean).join(" · ")) : "";
    const afterEntry = entry ? row("Действия после входа", [entry.subscription_at ? `Подписка ${date(entry.subscription_at)}` : "Подписка не зафиксирована",
      entry.bot_start_at ? `Старт ${date(entry.bot_start_at)}` : "Старт не зафиксирован"].join(" · ")) : "";
    const article = observed.article_observed_at || entry ? row(entry ? "Статья после входа" : "Статья (за всё время)", [date(observed.article_observed_at),
      Number.isInteger(observed.article_viewed_percent) ? `Просмотрено до ${observed.article_viewed_percent}% текста` : "Процент неизвестен"].filter(Boolean).join(" · ")) : "";
    const homepage = observed.homepage_observed_at || entry ? row(entry ? "Главная после входа" : "Главная (за всё время)", [date(observed.homepage_observed_at),
      Number.isInteger(observed.homepage_scroll_percent) ? `Прокрутка до ${observed.homepage_scroll_percent}%` : "Глубина неизвестна"].filter(Boolean).join(" · ")) : "";
    return [
      group("Контакты", [
        ...(user.emails || []).map(x => row(x.email, [x.primary && "Основная", emailStatus[x.verification_status] || x.verification_status].filter(Boolean).join(" · "))),
        ...(user.messengers || []).map(x => row({telegram: "Telegram", max: "MAX"}[x.platform] || x.platform,
          [x.username, x.platform_user_id].filter(Boolean).join(" · "))),
        ...(user.phones || []).map(x => row(x.phone, x.source)),
      ]),
      group("Продажи и оплаты", (user.payments || []).map(x => row(x.product_name || x.product_name_raw || "Назначение не указано",
        [x.tariff, x.amount == null ? "" : `${x.amount} ${x.currency || "₽"}`, x.amount_is_estimated && "Оценка",
          date(x.paid_at || x.source_event_at), paymentStatus[x.status] || x.status, x.payment_system || x.source].filter(Boolean).join(" · ")))),
      group("Доступы", (user.accesses || []).map(x => row(x.name, x.revoked_at ? "Отозван" : x.paused_at ? "На паузе" :
        [x.granted_at && `Выдан ${date(x.granted_at)}`, x.expires_at && `До ${date(x.expires_at)}`].filter(Boolean).join(" · ")))),
      group("Источник и первое появление", [
        ...(user.first_seen_at ? [row("Первое появление", date(user.first_seen_at))] : []),
        ...(user.attribution || []).map(x => row(x.source || x.utm_source || x.event_type,
          [x.utm_campaign, x.utm_content && `Объявление: ${x.utm_content}`, date(x.occurred_at)].filter(Boolean).join(" · "))),
        channel, afterEntry, article, homepage,
      ]),
      group("Теги", (user.tags || []).map(x => row(x.name, x.category))),
      group("Заметки", (user.notes || []).map(x => row(x.body, [x.author, date(x.created_at)].filter(Boolean).join(" · ")))),
    ];
  }

  function profileSections(user) {
    const row = (title, text) => `<div class="item"><div><b>${esc(title)}</b><p class="muted note-text">${esc(text)}</p></div></div>`;
    const group = (title, rows) => `<section class="card section-card"><div class="section-head"><h3>${title}</h3></div>${rows.join("") || '<p class="muted">Нет записей</p>'}</section>`;
    const [contacts, payments, accesses, source, tags, notes] = profileRows(user, row, group);
    const courses = group("Прогресс курсов", (user.product_progress || []).map(x =>
      row(x.name, x.total ? `${x.completed} из ${x.total}` : "")));
    return {contacts, payments, accesses, source, tags, notes, courses};
  }

  async function showProfile(panel = document.querySelector("#board-reconciliation"), id = params.get("user"), embedded = false) {
    if (!id) throw new Error("Карточка не указана");
    const userPath = "/admin/api/users/" + encodeURIComponent(id);
    const user = await loadPerson(id);
    if (!panel.isConnected) return;
    const source = params.get("from");
    const from = ["leads", "sales", "reconciliation", "historical-sales", "card"].includes(source) ? source : "reconciliation";
    const back = {view: from};
    if (from === "reconciliation" && params.has("status")) back.status = params.get("status");
    if (from === "reconciliation" && params.has("category")) back.category = params.get("category");
    const previous = new URLSearchParams(params.get("back") || "");
    const backUrl = from === "card"
      ? linkTo(previous.get("user") === id ? previous : {user:id, tab:"access"})
      : ["leads", "sales", "historical-sales"].includes(from) && previous.get("view") === from
        ? linkTo(previous) : linkTo(back);
    const {contacts, payments, accesses, source: origin, tags, notes} = profileSections(user);
    const entries = [contacts, payments, accesses, origin, tags, notes];
    const backControl = embedded ? '<button type="button" class="control back" data-action="back">К списку</button>'
      : `<a class="control" href="${esc(backUrl)}">Назад</a>`;
    panel.innerHTML = `${backControl}
      <section class="card board-history-card">
      <h2>${esc(user.display_name || user.emails?.[0]?.email || "Без имени")}</h2>
      <p class="muted">${esc((user.emails || []).map(x => x.email).join(", "))}</p>
      <a class="control" href="${esc(linkTo({user: id, tab: "payments"}))}" data-active-card hidden>Рабочая карточка</a>
      ${profileEditors(user, "access")}
      ${profileEditors(user, "overview")}
      </section>
      ${entries.join("")}
      ${transferLetters(user)}
      <section class="card board-history-card"><details data-profile-courses><summary>Управление доступом к курсам</summary>
        <div data-course-editor><p>Загружаю права…</p></div></details></section>
      <section class="card board-history-card"><h3>История из источников</h3>
      ${records(user.historical_sources || []) || '<p class="muted">Исторических записей пока нет</p>'}</section>`;
    if (!embedded) fetchAdmin(route + "api/" + encodeURIComponent(id)).then(() => {
      const link = panel.querySelector("[data-active-card]");
      if (link) link.hidden = false;
    }).catch(() => {});
    bindProfileEditors(panel, user, () => showProfile(panel, id, embedded));
    if (!embedded && params.get("tab") === "access") {
      const courses = panel.querySelector("[data-profile-courses]");
      courses.open = true;
      courses.scrollIntoView({block:"start"});
    }
  }

  function profileEditors(user, tab) {
    if (tab === "access") return `<details><summary>Почта и вход</summary>
        <form class="board-history-form" data-profile-form="email">
          <label>Привязать почту<input type="email" name="email" maxlength="320" required></label>
          <div class="board-history-actions"><button class="primary">Привязать</button></div><span class="muted" role="status"></span>
        </form>
        <div class="board-history-actions">
          ${user.credential?.password_available ? '<button type="button" class="control" data-credential="reveal">Показать пароль</button>' : ""}
          ${user.emails?.length ? '<button type="button" class="control" data-credential="reset">Задать новый пароль</button>' : ""}
        </div><output data-password></output>
      </details>`;
    if (tab === "overview") return `<details><summary>Изменить имя</summary><form class="board-history-form" data-profile-form="name">
        <label>Имя<input name="display_name" maxlength="255" value="${esc(user.display_name)}" required></label>
        <div class="board-history-actions"><button class="primary">Сохранить</button></div><span class="muted" role="status"></span>
      </form></details>
      <details><summary>Добавить заметку</summary><form class="board-history-form" data-profile-form="note">
        <label>Заметка<textarea name="body" maxlength="4000" required></textarea></label>
        <div class="board-history-actions"><button class="primary">Добавить</button></div><span class="muted" role="status"></span>
      </form></details>`;
    return "";
  }

  function bindProfileEditors(panel, user, reload) {
    const userPath = "/admin/api/users/" + encodeURIComponent(user.id);
    for (const form of panel.querySelectorAll("[data-profile-form]")) {
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const button = form.querySelector("button");
        button.disabled = true;
        try {
          const action = form.dataset.profileForm;
          const suffix = {name:"", note:"/notes", email:"/email"}[action];
          await fetchAdmin(userPath + suffix, action === "name" ? "PATCH" : "POST", Object.fromEntries(new FormData(form)));
          if (form.isConnected) await reload();
        } catch (error) { form.querySelector("[role=status]").textContent = error.message; }
        finally { button.disabled = false; }
      });
    }
    for (const button of panel.querySelectorAll("[data-credential]")) {
      button.addEventListener("click", async () => {
        const action = button.dataset.credential;
        if (action === "reset" && user.credential?.exists &&
            !window.confirm("Текущий пароль перестанет работать, а все входы клиента завершатся. Продолжить?")) return;
        const output = panel.querySelector("[data-password]");
        button.disabled = true;
        output.textContent = "";
        try {
          const result = await fetchAdmin(userPath + "/credential/" + action, "POST", {});
          output.textContent = result.password;
        } catch (error) { output.textContent = error.message; }
        finally { button.disabled = false; }
      });
    }
    bindCourseEditor(panel,userPath);
  }

  panel.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.dataset.queueState) {
      state = button.dataset.queueState;
      category = "";
      offset = 0;
      const url = new URL(location.href);
      url.searchParams.set("status", state);
      url.searchParams.delete("category");
      if (active) history.replaceState(null, "", url);
    } else if (button.hasAttribute("data-queue-category")) {
      category = button.dataset.queueCategory;
      offset = 0;
      const url = new URL(location.href);
      if (category) url.searchParams.set("category", category);
      else url.searchParams.delete("category");
      if (active) history.replaceState(null, "", url);
    } else if (button.dataset.queuePage) {
      offset += Number(button.dataset.queuePage) * pageSize;
    } else return;
    showQueue().catch(showError);
  });
  panel.addEventListener("submit", async (event) => {
    const form = event.target.closest(".board-history-form");
    if (!form || form.dataset.profileForm || form.dataset.course) return;
    event.preventDefault();
    const buttons = form.querySelectorAll("button");
    buttons.forEach((button) => { button.disabled = true; });
    const formData = new FormData(form);
    const id = form.dataset.case;
    const note = formData.get("note");
    try {
      if (id) await fetchAdmin(apiRoot + "/" + encodeURIComponent(id), "PATCH",
        {state: event.submitter?.value || state, note, version: Number(form.dataset.version)});
      else {
        await fetchAdmin(apiRoot, "POST", {caption: formData.get("caption"), note});
        state = "open";
        category = "";
        if (active) history.replaceState(null, "", linkTo({view: "reconciliation"}));
      }
      offset = 0;
      await showQueue();
    } catch (error) { form.querySelector("[role=status]").textContent = error.message; }
    finally { buttons.forEach((button) => { button.disabled = false; }); }
  });
  if (!active) return;
  const render = {history:showProfile,reconciliation:showQueue,"historical-sales":showHistoricalSales}[view];
  render().catch(showError);
})();
