(() => {
  "use strict";
  const route = "/admin/client-board/";
  const params = new URLSearchParams(location.search);
  const view = params.get("view");
  const active = ["leads", "sales", "create"].includes(view);
  window.BoardRegister = {active};
  if (!active) return;

  const root = document.querySelector("#board-register");
  document.querySelector("#workspace").hidden = true;
  document.querySelector(`[data-board-view="${view}"]`)?.setAttribute("aria-current", "page");
  root.hidden = false;
  const sales = view === "sales";
  const pageSize = 50;
  const offset = Math.max(0, Number.parseInt(params.get("offset"), 10) || 0);
  const heading = {leads:"Лиды", sales:"Продажи", create:"Добавить человека"}[view];
  const fields = sales
    ? ["q","product_code","date_from","date_to","amount_kind"]
    : ["q","buyer_kind","product_code","tag_id","first_seen_from","first_seen_to","masterclass_access","accompaniment_status"];
  const statusNames = {paid:"Оплачено", confirmed:"Подтверждена", pending:"Ожидает оплаты", cancelled:"Отменена", failed:"Ошибка", refunded:"Возврат"};
  const esc = value => String(value ?? "").replace(/[&<>"']/g, char =>
    ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"})[char]);
  const linkTo = values => route + "?" + new URLSearchParams(values);
  const date = value => value ? new Date(value).toLocaleDateString("ru-RU", {timeZone:"Europe/Moscow"}) : "";
  const formatMoney = new Intl.NumberFormat("ru-RU", {maximumFractionDigits:2});
  const money = (amount, currency) => amount == null ? "—" : formatMoney.format(amount) + " " + (currency === "RUB" || !currency ? "₽" : currency);
  const filter = new URLSearchParams();
  for (const key of fields) if (params.get(key)) filter.set(key, params.get(key));
  if (!sales && !filter.has("buyer_kind")) filter.set("buyer_kind", "non_buyers");
  let snapshot = sales ? params.get("snapshot_at") : null;

  async function request(path, data) {
    const response = await fetch("/admin/api/" + path, {
      method:data ? "POST" : "GET",
      credentials:"same-origin", cache:"no-store",
      headers:data ? {"Content-Type":"application/json","X-Client-Board-Request":"1"} : {},
      body:data ? JSON.stringify(data) : undefined,
    });
    if (response.status === 401) {
      location.assign("/admin?" + new URLSearchParams({next:location.pathname + location.search}));
      throw new Error("Требуется вход администратора");
    }
    const result = await response.json().catch(() => null);
    if (!response.ok) throw new Error(typeof result?.detail === "string" ? result.detail : "Не удалось выполнить запрос");
    return result;
  }

  const pageParams = (start, useSnapshot = true) => {
    const next = new URLSearchParams(filter);
    next.set("view", view);
    if (start) next.set("offset", start);
    if (sales && useSnapshot && snapshot) next.set("snapshot_at", snapshot);
    return next;
  };
  const cardLink = (id, name) => id
    ? `<a href="${esc(linkTo({view:"history",user:id,from:view,back:pageParams(offset).toString()}))}">${esc(name)}</a>`
    : esc(name);
  const text = value => esc(value || "—");

  function optionList(name, label, options) {
    const current = filter.get(name) || options[0][0];
    return `<label>${label}<select name="${name}">${options.map(([value, name]) =>
      `<option value="${esc(value)}"${current === value ? " selected" : ""}>${esc(name)}</option>`).join("")}</select></label>`;
  }

  function input(name, label, type, placeholder = "") {
    return `<label>${label}<input type="${type}" name="${name}" maxlength="255" value="${esc(filter.get(name))}" placeholder="${placeholder}"></label>`;
  }

  function filters(products, tags) {
    const selectable = (name, label, empty, rows, key) => {
      const current = filter.get(name);
      const options = [["", empty], ...rows.map(item => [item[key], item.name])];
      if (current && !options.some(([value]) => value === current)) options.push([current, current]);
      return optionList(name, label, options);
    };
    const scope = sales ? "" : optionList("buyer_kind","Люди",[
      ["non_buyers","Лиды без покупок"],["buyers","Покупатели"],["all","Все люди"],
    ]);
    const dates = sales
      ? input("date_from","Оплата с","date") + input("date_to","Оплата по","date")
      : input("first_seen_from","Появился с","date") + input("first_seen_to","Появился по","date");
    const extra = sales
      ? optionList("amount_kind","Сумма",[["all","Факт и оценки"],["actual","Только факт"],["estimated","Только оценки"]])
      : selectable("tag_id","Тег","Все теги",tags,"id") +
        optionList("masterclass_access","Доступ к мастер-классу",[["","Любой"],["true","Открыт"],["false","Закрыт"]]) +
        optionList("accompaniment_status","Сопровождение",[["all","Любое"],["active","Сейчас"],["former","Раньше"]]);
    return `<form class="card board-register-filters">
      ${input("q","Поиск","search",sales ? "Имя, почта или продукт" : "Имя, почта, телефон или мессенджер")}
      ${scope}${selectable("product_code","Продукт","Все продукты",products,"code")}${dates}${extra}
      <button type="submit" class="primary">Показать</button>
    </form>`;
  }

  function leadRow(person) {
    const channels = (person.messengers || []).map(account =>
      [account.platform === "telegram" ? "Telegram" : account.platform === "max" ? "MAX" : account.platform,
        account.username || account.platform_user_id].filter(Boolean).join(" "));
    const paid = person.purchase_count ? `${person.purchase_count} · ${money(person.total_ltv_rub ?? person.ltv_rub)}`
      : person.historical_purchase ? "Историческая покупка" : "—";
    return `<tr>
      <td>${cardLink(person.id,person.display_name || person.email || "Без имени")}
        ${person.email && person.display_name ? `<small>${esc(person.email)}</small>` : ""}</td>
      <td>${text(channels.join(" · ") || person.telegram)}</td>
      <td>${text(person.first_source)}<small>${esc(date(person.first_seen_at))}</small></td>
      <td>${text(person.initial_tariff)}</td>
      <td>${esc(paid)}<small>${esc(date(person.first_purchase_at))}</small></td>
      <td>${esc(person.note_count || "—")}</td>
    </tr>`;
  }

  function saleRow(payment) {
    const name = payment.display_name || payment.payer_name || payment.email || "Без имени";
    return `<tr>
      <td>${text(date(payment.paid_at || payment.source_event_at))}</td>
      <td>${cardLink(payment.user_id,name)}
        ${payment.email && name !== payment.email ? `<small>${esc(payment.email)}</small>` : ""}
        ${payment.user_id ? "" : "<small>Без карточки</small>"}</td>
      <td>${text(payment.product_name || payment.product_name_raw)}
        ${payment.external_order_id ? `<small>№ ${esc(payment.external_order_id)}</small>` : ""}</td>
      <td>${text(statusNames[payment.status] || payment.status)}
        ${payment.review_status === "pending" ? "<small>Нужна сверка</small>" : ""}
        <small>${esc(payment.payment_system || payment.source)}</small></td>
      <td>${payment.amount_is_estimated ? "≈ " : ""}${esc(money(payment.amount,payment.currency))}</td>
    </tr>`;
  }

  async function showList() {
    const query = new URLSearchParams(filter);
    query.set("offset",offset);
    query.set("limit",pageSize + 1);
    if (!sales) query.set("include_historical","true");
    if (snapshot) query.set("snapshot_at",snapshot);
    const [rows, products, tags] = await Promise.all([
      request((sales ? "payments?" : "users?") + query),
      request("payment-products").catch(() => []),
      sales ? [] : request("tags?status=active").catch(() => []),
    ]);
    if (sales && rows.length) snapshot = rows[0].snapshot_at || snapshot;
    const columns = sales ? ["Дата","Человек","Что куплено","Статус","Сумма"]
      : ["Человек","Мессенджеры","Источник","Первый тариф","Оплаты","Заметки"];
    const links = sales
      ? `<a class="control" href="${esc(linkTo({view:"historical-sales"}))}">Исторические оплаты</a>
        <a class="control" href="${esc(linkTo({view:"reconciliation",status:"archive"}))}">Архив без карточки</a>` : "";
    root.innerHTML = `<div class="board-register-header"><h2>${heading}</h2>${links}</div>
      ${filters(products,tags)}
      <div class="card board-register-scroll" role="region" aria-label="${heading}" tabindex="0">
        <table class="board-register-table"><thead><tr>${columns.map(title => `<th scope="col">${title}</th>`).join("")}</tr></thead>
        <tbody>${rows.length ? rows.slice(0,pageSize).map(sales ? saleRow : leadRow).join("") :
          `<tr><td colspan="${columns.length}">По этим условиям ничего не найдено</td></tr>`}</tbody></table>
      </div>
      <nav class="board-register-header" aria-label="Страницы">
        ${offset ? `<a class="control" href="${esc(linkTo(pageParams(Math.max(0,offset-pageSize))))}">Назад</a>` : ""}
        ${rows.length ? `<span>${offset+1}–${offset+Math.min(rows.length,pageSize)}</span>` : ""}
        ${rows.length > pageSize ? `<a class="control" href="${esc(linkTo(pageParams(offset+pageSize)))}">Дальше</a>` : ""}
      </nav>`;
    root.querySelector("form").addEventListener("submit",event => {
      event.preventDefault();
      const data = new FormData(event.currentTarget);
      for (const key of fields) {
        const value = data.get(key)?.trim();
        if (value) filter.set(key,value);
        else filter.delete(key);
      }
      location.assign(linkTo(pageParams(0,false)));
    });
  }

  function showCreate() {
    root.innerHTML = `<div class="board-register-header"><h2>${heading}</h2></div>
      <form class="card board-register-filters">
        <label>Имя<input name="display_name" maxlength="255" autocomplete="off"></label>
        <label>Почта<input type="email" name="email" maxlength="320" required autocomplete="off"></label>
        <button type="submit" class="primary">Создать кабинет и отправить письмо</button>
        <p role="status"></p>
      </form>`;
    root.querySelector("form").addEventListener("submit",async event => {
      event.preventDefault();
      const form = event.currentTarget;
      const button = form.querySelector("button");
      const message = form.querySelector("[role=status]");
      button.disabled = true;
      try {
        const user = await request("users",Object.fromEntries(new FormData(form)));
        root.innerHTML = `<section class="card board-register-filters">
          <h2>Кабинет создан</h2><p>Письмо с данными для входа поставлено в очередь.</p>
          ${user.password ? '<p>Пароль для ручной передачи <code data-password></code></p>' : ""}
          <a class="control" href="${esc(linkTo({view:"history",user:user.user_id}))}">Открыть карточку</a></section>`;
        if (user.password) root.querySelector("[data-password]").textContent = user.password;
      } catch (error) {
        message.textContent = error.message;
        button.disabled = false;
      }
    });
  }

  if (view === "create") showCreate();
  else {
    root.innerHTML = '<p class="empty" role="status">Загружаю данные…</p>';
    showList().catch(error => {
      root.innerHTML = `<h2>${heading}</h2><p role="alert">${esc(error.message)}</p>
        <a class="control" href="${esc(linkTo(pageParams(offset)))}">Повторить</a>`;
    });
  }
})();
