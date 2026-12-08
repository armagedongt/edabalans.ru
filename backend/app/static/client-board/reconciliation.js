(() => {
  "use strict";
  const route = "/admin/client-board/";
  const apiRoot = "/admin/api/crm/reconciliation";
  const params = new URLSearchParams(location.search);
  const view = params.get("view");
  const active = ["reconciliation", "history"].includes(view);
  const panel = document.querySelector("#board-reconciliation");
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
      const label = [state === "candidate" ? "Предварительная связь" : "",
        data["как учтено"] || data["режим"] || data["основание привязки"] || ""].filter(Boolean).join(" · ");
      return `<details class="board-history-record"><summary>${esc(heading)}${amount == null ? "" : ` · ${esc(amount)} ${esc(data.currency || "₽")}`}${when ? ` · ${esc(when)}` : ""}</summary>
        ${label ? `<p class="muted">${esc(label)}</p>` : ""}
        ${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">Открыть источник</a>` : ""}
        <pre>${json(data)}</pre></details>`;
    }).join("");
  }
  window.BoardReconciliation = {active, records};
  if (!active || !panel) return;
  document.querySelector("#workspace").hidden = true;
  panel.hidden = false;
  panel.innerHTML = '<p class="empty" role="status">Загружаю данные…</p>';
  if (view === "reconciliation") document.querySelector('[data-board-view="reconciliation"]')?.setAttribute("aria-current", "page");

  async function fetchAdmin(path, method = "GET", data = null) {
    const response = await fetch(path, {
      method, credentials: "same-origin", cache: "no-store",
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
    const categories = Object.entries(data.category_counts || {}).sort(([a], [b]) => a.localeCompare(b, "ru"));
    if (category && !categories.some(([name]) => name === category)) categories.push([category, 0]);
    panel.innerHTML = `<h2 class="board-history-title">Непонятки</h2>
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
      ${data.rows.length ? archive ? `<section class="card board-history-card">${records(data.rows)}</section>` : data.rows.map(question).join("") : '<p class="empty">Пока пусто</p>'}
      <nav class="board-history-actions" aria-label="Страницы">
        ${offset ? '<button class="control" type="button" data-queue-page="-1">Назад</button>' : ""}
        ${data.more ? '<button class="control" type="button" data-queue-page="1">Дальше</button>' : ""}
      </nav>`;
  }

  async function showProfile() {
    const id = params.get("user");
    if (!id) throw new Error("Карточка не указана");
    const userPath = "/admin/api/users/" + encodeURIComponent(id);
    const user = await fetchAdmin(userPath);
    const source = params.get("from");
    const from = ["leads", "sales", "reconciliation"].includes(source) ? source : "reconciliation";
    const back = {view: from};
    if (from === "reconciliation" && params.has("status")) back.status = params.get("status");
    if (from === "reconciliation" && params.has("category")) back.category = params.get("category");
    const referrer = document.referrer ? new URL(document.referrer) : null;
    const backUrl = referrer?.origin === location.origin && referrer.pathname === route &&
      referrer.searchParams.get("view") === from ? referrer.pathname + referrer.search : linkTo(back);
    const row = (title, text) => `<div class="item"><div><b>${esc(title)}</b><p class="muted note-text">${esc(text)}</p></div></div>`;
    const group = (title, rows) => `<section class="card board-history-card"><h3>${title}</h3>${rows.join("") || '<p class="muted">Нет записей</p>'}</section>`;
    const entries = [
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
          [x.utm_campaign, date(x.occurred_at)].filter(Boolean).join(" · "))),
      ]),
      group("Теги", (user.tags || []).map(x => row(x.name, x.category))),
      group("Заметки", (user.notes || []).map(x => row(x.body, [x.author, date(x.created_at)].filter(Boolean).join(" · ")))),
    ];
    panel.innerHTML = `<a class="control" href="${esc(backUrl)}">Назад</a>
      <section class="card board-history-card">
      <h2>${esc(user.display_name || user.emails?.[0]?.email || "Без имени")}</h2>
      <p class="muted">${esc((user.emails || []).map(x => x.email).join(", "))}</p>
      <a class="control" href="${esc(linkTo({user: id, tab: "payments"}))}" data-active-card hidden>Рабочая карточка</a>
      <details><summary>Изменить имя</summary><form class="board-history-form" data-profile-form="name">
        <label>Имя<input name="display_name" maxlength="255" value="${esc(user.display_name)}" required></label>
        <div class="board-history-actions"><button class="primary">Сохранить</button></div><span class="muted" role="status"></span>
      </form></details>
      <details><summary>Добавить заметку</summary><form class="board-history-form" data-profile-form="note">
        <label>Заметка<textarea name="body" maxlength="4000" required></textarea></label>
        <div class="board-history-actions"><button class="primary">Добавить</button></div><span class="muted" role="status"></span>
      </form></details>
      </section>
      ${entries.join("")}
      <section class="card board-history-card"><h3>История из источников</h3>
      ${records(user.historical_sources || []) || '<p class="muted">Исторических записей пока нет</p>'}</section>`;
    fetchAdmin(route + "api/" + encodeURIComponent(id)).then(() => {
      const link = panel.querySelector("[data-active-card]");
      if (link) link.hidden = false;
    }).catch(() => {});
    for (const form of panel.querySelectorAll("[data-profile-form]")) {
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const button = form.querySelector("button");
        button.disabled = true;
        try {
          const name = form.dataset.profileForm === "name";
          await fetchAdmin(userPath + (name ? "" : "/notes"), name ? "PATCH" : "POST", Object.fromEntries(new FormData(form)));
          await showProfile();
        } catch (error) { form.querySelector("[role=status]").textContent = error.message; }
        finally { button.disabled = false; }
      });
    }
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
      history.replaceState(null, "", url);
    } else if (button.hasAttribute("data-queue-category")) {
      category = button.dataset.queueCategory;
      offset = 0;
      const url = new URL(location.href);
      if (category) url.searchParams.set("category", category);
      else url.searchParams.delete("category");
      history.replaceState(null, "", url);
    } else if (button.dataset.queuePage) {
      offset += Number(button.dataset.queuePage) * pageSize;
    } else return;
    showQueue().catch(showError);
  });
  panel.addEventListener("submit", async (event) => {
    const form = event.target.closest(".board-history-form");
    if (!form || form.dataset.profileForm) return;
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
        history.replaceState(null, "", linkTo({view: "reconciliation"}));
      }
      offset = 0;
      await showQueue();
    } catch (error) { form.querySelector("[role=status]").textContent = error.message; }
    finally { buttons.forEach((button) => { button.disabled = false; }); }
  });
  (view === "history" ? showProfile() : showQueue()).catch(showError);
})();
