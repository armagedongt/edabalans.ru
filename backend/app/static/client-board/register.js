(() => {
  "use strict";
  const route = "/admin/client-board/";
  const params = new URLSearchParams(location.search);
  const view = params.get("view");
  const active = ["sales", "create", "tags", "access-review", "offers"].includes(view);
  window.BoardRegister = {active};
  const root = document.querySelector("#board-register");
  if (active) {
    document.querySelector("#workspace").hidden = true;
    document.querySelector(`[data-board-view="${view}"]`)?.setAttribute("aria-current", "page");
    root.hidden = false;
  }
  const pageSize = 50;
  let offset = Math.max(0, Number.parseInt(params.get("offset"), 10) || 0);
  const heading = {sales:"Продажи",create:"Добавить человека",tags:"Теги","access-review":"Проверка доступов",offers:"Персональные предложения"}[view];
  const fields = ["q","product_code","date_from","date_to","amount_kind"];
  const statusNames = {paid:"Оплачено", confirmed:"Подтверждена", pending:"Ожидает оплаты", cancelled:"Отменена", failed:"Ошибка", refunded:"Возврат"};
  const esc = value => String(value ?? "").replace(/[&<>"']/g, char =>
    ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"})[char]);
  const linkTo = values => route + "?" + new URLSearchParams(values);
  const date = value => value ? new Date(value).toLocaleDateString("ru-RU", {timeZone:"Europe/Moscow"}) : "";
  const formatMoney = new Intl.NumberFormat("ru-RU", {maximumFractionDigits:2});
  const money = (amount, currency) => amount == null ? "—" : formatMoney.format(amount) + " " + (currency === "RUB" || !currency ? "₽" : currency);
  const filter = new URLSearchParams();
  if (view === "sales") for (const key of fields) if (params.get(key)) filter.set(key, params.get(key));
  let snapshot = params.get("snapshot_at");

  async function request(path, data, method = data ? "POST" : "GET") {
    const response = await fetch("/admin/api/" + path, {
      method,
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
    next.set("view", "sales");
    if (start) next.set("offset", start);
    if (useSnapshot && snapshot) next.set("snapshot_at", snapshot);
    return next;
  };
  const cardLink = (id, name) => id
    ? `<a href="${esc(linkTo({view:"history",user:id,from:"sales",back:pageParams(offset).toString()}))}">${esc(name)}</a>`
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

  function filters(products) {
    const current = filter.get("product_code");
    const options = [["", "Все продукты"], ...products.map(item => [item.code, item.name])];
    if (current && !options.some(([value]) => value === current)) options.push([current, current]);
    return `<form class="card board-register-filters">
      ${input("q","Поиск","search","Имя, почта или продукт")}
      ${optionList("product_code","Продукт",options)}
      ${input("date_from","Оплата с","date")}${input("date_to","Оплата по","date")}
      ${optionList("amount_kind","Сумма",[["all","Факт и оценки"],["actual","Только факт"],["estimated","Только оценки"]])}
      <button type="submit" class="primary">Показать</button>
    </form>`;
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

  async function showList(host = root, go = openRegisterPage, isCurrent = () => true) {
    const query = new URLSearchParams(filter);
    query.set("offset",offset);
    query.set("limit",pageSize + 1);
    if (snapshot) query.set("snapshot_at",snapshot);
    const [rows, products] = await Promise.all([
      request("payments?" + query),
      request("payment-products").catch(() => []),
    ]);
    if (!isCurrent()) return;
    if (rows.length) snapshot = rows[0].snapshot_at || snapshot;
    const columns = ["Дата","Человек","Что куплено","Статус","Сумма"];
    const links = `<a class="control" href="${esc(linkTo({view:"historical-sales"}))}">Исторические оплаты</a>
        <a class="control" href="${esc(linkTo({view:"reconciliation",status:"archive"}))}">Архив без карточки</a>`;
    host.innerHTML = `<div class="board-register-header">${host===root?'<h2>Продажи</h2><a class="control" href="/admin/client-board/">К клиентам</a>':''}${links}</div>
      ${filters(products)}
      <div class="card board-register-scroll" role="region" aria-label="Продажи" tabindex="0">
        <table class="board-register-table"><thead><tr>${columns.map(title => `<th scope="col">${title}</th>`).join("")}</tr></thead>
        <tbody>${rows.length ? rows.slice(0,pageSize).map(saleRow).join("") :
          `<tr><td colspan="${columns.length}">По этим условиям ничего не найдено</td></tr>`}</tbody></table>
      </div>
      <nav class="board-register-header" aria-label="Страницы">
        ${offset ? `<a class="control" data-sales-page="${Math.max(0,offset-pageSize)}" href="${esc(linkTo(pageParams(Math.max(0,offset-pageSize))))}">Назад</a>` : ""}
        ${rows.length ? `<span>${offset+1}–${offset+Math.min(rows.length,pageSize)}</span>` : ""}
        ${rows.length > pageSize ? `<a class="control" data-sales-page="${offset+pageSize}" href="${esc(linkTo(pageParams(offset+pageSize)))}">Дальше</a>` : ""}
      </nav>`;
    host.querySelector("form").addEventListener("submit",event => {
      event.preventDefault();
      const data = new FormData(event.currentTarget);
      for (const key of fields) {
        const value = data.get(key)?.trim();
        if (value) filter.set(key,value);
        else filter.delete(key);
      }
      go(0,false);
    });
    if(host!==root)for(const link of host.querySelectorAll("[data-sales-page]")){
      link.addEventListener("click",event=>{
        if(event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;
        event.preventDefault();
        go(Number(link.dataset.salesPage),true);
      });
    }
  }

  function openRegisterPage(start, useSnapshot) {
    location.assign(linkTo(pageParams(start,useSnapshot)));
  }

  const salesDialog = document.querySelector("#board-sales-dialog");
  const salesTrigger = document.querySelector('[data-board-view="sales"]');
  if (salesDialog && salesTrigger && view !== "sales") {
    const host = salesDialog.querySelector("[data-sales-content]");
    let generation = 0;
    const loadSales = (start = 0, useSnapshot = false) => {
      const current = ++generation;
      const isCurrent = () => salesDialog.open && current === generation;
      offset = start;
      if (!useSnapshot) snapshot = null;
      host.textContent = "Загружаю продажи…";
      showList(host, loadSales, isCurrent).catch(error => {
        if (!isCurrent()) return;
        host.innerHTML = `<p role="alert">${esc(error.message)}</p><button class="control" type="button">Повторить</button>`;
        host.querySelector("button").onclick = () => loadSales(start, useSnapshot);
      });
    };
    salesTrigger.addEventListener("click", event => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || salesDialog.open) return;
      event.preventDefault();
      salesDialog.showModal();
      loadSales();
    });
    salesDialog.addEventListener("close", () => salesTrigger.focus({preventScroll:true}));
    salesDialog.addEventListener("click", event => {
      if (event.target !== salesDialog) return;
      const bounds = salesDialog.getBoundingClientRect();
      if (event.clientX < bounds.left || event.clientX > bounds.right ||
          event.clientY < bounds.top || event.clientY > bounds.bottom) salesDialog.close();
    });
  }

  const createTrigger = document.querySelector("[data-board-view=create]");
  const createDialog = document.querySelector("#board-create-dialog");
  const createContent = createDialog.querySelector("[data-create-content]");

  async function copyCredentials(login, password, accountUrl) {
    const plain = `Личный кабинет: ${accountUrl}\nЛогин: ${login}\nПароль: ${password}`;
    const rich = `<p>Личный кабинет: <a href="${esc(accountUrl)}">${esc(accountUrl)}</a></p><p>Логин: <code>${esc(login)}</code><br>Пароль: <code>${esc(password)}</code></p>`;
    if (typeof ClipboardItem === "function" && navigator.clipboard?.write) {
      try {
        await navigator.clipboard.write([new ClipboardItem({
          "text/plain":new Blob([plain],{type:"text/plain"}),
          "text/html":new Blob([rich],{type:"text/html"}),
        })]);
        return;
      } catch {
        // Some clients or clipboard permissions support plain text only.
      }
    }
    await navigator.clipboard.writeText(plain);
  }

  function showCreated(host, account, mode) {
    const path = "users/" + encodeURIComponent(account.user_id);
    host.innerHTML = `<section class="board-created" aria-label="Кабинет создан">
      <h3>Кабинет создан</h3>
      <dl>
        <div><dt>Личный кабинет</dt><dd><a data-account-url></a></dd></div>
        <div><dt>Логин</dt><dd><code data-login></code></dd></div>
        <div><dt>Пароль</dt><dd><code data-password></code></dd></div>
      </dl>
      <div class="board-create-actions">
        <button type="button" class="primary" data-copy-credentials>Скопировать для Telegram</button>
        <a class="control" href="${esc(linkTo({user:account.user_id}))}">Открыть карточку</a>
      </div>
      <section class="board-create-messengers" aria-label="Привязка мессенджеров">
        <div><button type="button" class="control" data-connect="telegram">Ссылка для Telegram</button><input type="text" aria-label="Ссылка для Telegram" readonly hidden></div>
        <div><button type="button" class="control" data-connect="max">Ссылка для MAX</button><input type="text" aria-label="Ссылка для MAX" readonly hidden></div>
      </section>
      <p class="muted" role="status" data-create-result>${account.email_status === "queued" ? "Письмо с доступами поставлено в очередь." : ""}</p>
    </section>`;
    const link = host.querySelector("[data-account-url]");
    link.href = account.account_url;
    link.textContent = account.account_url;
    host.querySelector("[data-login]").textContent = account.login;
    host.querySelector("[data-password]").textContent = account.password;
    const status = host.querySelector("[data-create-result]");
    const copy = async () => {
      try {
        await copyCredentials(account.login, account.password, account.account_url);
        status.textContent = "Ссылка, логин и пароль скопированы.";
      } catch {
        status.textContent = "Буфер обмена недоступен. Данные можно выделить и скопировать вручную.";
      }
    };
    const copyButton = host.querySelector("[data-copy-credentials]");
    copyButton.onclick = copy;
    copyButton.focus();
    if (mode === "copy") void copy();
    for (const button of host.querySelectorAll("[data-connect]")) {
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          const result = await request(path + "/messenger-link/" + button.dataset.connect, {});
          if (!button.isConnected) return;
          const input = button.nextElementSibling;
          input.value = result.deep_link;
          input.hidden = false;
          input.focus();
          input.select();
          status.textContent = "Скопируйте ссылку и передайте человеку. Привязка появится после его подтверждения.";
        } catch (error) {
          status.textContent = error.message;
        } finally {
          button.disabled = false;
        }
      });
    }
  }

  function showCreate(host = root) {
    const matrix = window.ClientBoardOffer;
    host.innerHTML = `${host === root ? '<h2>Добавить человека</h2>' : ""}
      <form class="board-create-form">
        <div class="board-create-fields">
          <label>Почта<input type="email" name="email" maxlength="320" required autocomplete="off"></label>
          <label>Имя и фамилия<input name="display_name" maxlength="255" autocomplete="off"></label>
          <label>Telegram<input name="telegram" maxlength="128" placeholder="@имя или ID" autocomplete="off"></label>
          <label>MAX<input name="max" maxlength="128" placeholder="Имя или ID" autocomplete="off"></label>
        </div>
        <p class="muted">Пароль создаётся при сохранении. Мессенджер подтверждается по ссылке из этой формы.</p>
        <h3>Доступы к курсам</h3>
        ${matrix.courseTable("Доступы к курсам")}
        <fieldset data-offer-apps hidden><legend>Приложения</legend><div data-offer-app-list></div></fieldset>
        <p class="muted" data-create-courses-status role="status">Загружаю доступы…</p>
        <div class="board-create-actions">
          <button type="submit" class="control" value="copy">Сохранить и скопировать</button>
          <button type="submit" class="primary" value="email">Сохранить и отправить на почту</button>
        </div>
        <p role="status" data-create-status></p>
      </form>`;
    const form = host.querySelector("form");
    const table = form.querySelector(".board-offer-table");
    const courseStatus = form.querySelector("[data-create-courses-status]");
    const ranks = new Map();
    table.addEventListener("click", event => {
      const button = event.target.closest("[data-rank]");
      if (!button) return;
      const level = Number(button.dataset.rank);
      const current = ranks.get(button.dataset.code) || 0;
      const rank = level <= current ? level - 1 : level;
      if (rank) ranks.set(button.dataset.code,rank);
      else ranks.delete(button.dataset.code);
      for (const choice of button.closest("tr").querySelectorAll("[data-rank]")) {
        const checked = Number(choice.dataset.rank) <= rank;
        choice.setAttribute("aria-pressed", String(checked));
        choice.textContent = checked ? "✓" : "–";
      }
    });
    request("resources").then(resources => {
      if (!form.isConnected) return;
      const courses = matrix.availableCourses(resources);
      matrix.renderCourseRows(table,courses);
      const applications = matrix.availableApplications(resources);
      form.querySelector("[data-offer-apps]").hidden = !applications.length;
      matrix.renderApplicationRows(form.querySelector("[data-offer-app-list]"),applications);
      courseStatus.textContent = courses.length ? "" : "Нет доступных курсов.";
    }).catch(error => {
      courseStatus.textContent = error.message;
    });
    form.addEventListener("submit",async event => {
      event.preventDefault();
      if (form.dataset.busy) return;
      const dialog = host === root ? null : createDialog;
      const choice = event.submitter?.value || "copy";
      const fields = Object.fromEntries(new FormData(form));
      const buttons = [...form.querySelectorAll("button")];
      const message = form.querySelector("[data-create-status]");
      form.dataset.busy = "1";
      if (dialog) dialog.dataset.busy = "1";
      buttons.forEach(button => {button.disabled = true;});
      message.textContent = "Сохраняю…";
      try {
        const applicationRanks = Object.fromEntries([...form.querySelectorAll("[data-app-code]")]
          .filter(select => select.value).map(select => [select.dataset.appCode, Number(select.value)]));
        const account = await request("users", {
          ...fields, delivery:choice, course_ranks:Object.fromEntries(ranks), application_ranks:applicationRanks,
        });
        if (form.isConnected) showCreated(host,account,choice);
      } catch (error) {
        message.textContent = error.message;
      } finally {
        delete form.dataset.busy;
        if (dialog) delete dialog.dataset.busy;
        buttons.forEach(button => {button.disabled = false;});
      }
    });
  }

  createTrigger?.addEventListener("click", event => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || createDialog.open) return;
    event.preventDefault();
    showCreate(createContent);
    createDialog.showModal();
    createContent.querySelector('[name="email"]').focus();
  });
  const createClose = createDialog.querySelector('form[method="dialog"]');
  createClose.addEventListener("submit", event => {
    if (createDialog.dataset.busy) event.preventDefault();
  });
  createDialog.addEventListener("cancel", event => {
    if (createDialog.dataset.busy) event.preventDefault();
  });
  createDialog.addEventListener("close", () => {
    if (createDialog.open) return;
    createContent.replaceChildren();
    createTrigger?.focus({preventScroll:true});
  });

  const crmHeader = () => `<div class="board-register-header"><h2>${heading}</h2><a class="control" href="${route}">К клиентам</a></div>`;

  async function mountAccessReview(host) {
    host.textContent = "Загружаю проверки…";
    try {
      const rows = await request("access-reviews");
      if (!host.isConnected) return;
      host.innerHTML = rows.length ? rows.map(user => `<article class="card board-history-card">
        <h3>${text(user.display_name || user.email || user.telegram)}</h3>
        <p>${text(user.email)} · ${text(user.access_review_status)}</p>
        <div class="board-history-actions">
          <a class="control" href="${esc(linkTo({user:user.id,tab:"access"}))}">Карточка</a>
          <button type="button" class="control" data-complete-review="${esc(user.id)}">Завершить проверку</button>
        </div><p role="status"></p></article>`).join("") : '<p class="empty">Очередь пуста.</p>';
      host.querySelectorAll("[data-complete-review]").forEach(button => {
        button.onclick = async () => {
          if (!window.confirm("Завершить проверку доступов этого человека?")) return;
          const path = "users/" + encodeURIComponent(button.dataset.completeReview);
          button.disabled = true;
          try {
            const user = await request(path);
            if (!user.credential?.exists) throw Error("Сначала создайте пароль для входа");
            await request(path + "/access-review", {status:"completed",tilda_status:user.tilda_access_status,note:user.access_review_note}, "PATCH");
            if (host.isConnected) await mountAccessReview(host);
          } catch (error) {
            button.closest("article").querySelector("[role=status]").textContent = error.message;
            button.disabled = false;
          }
        };
      });
    } catch (error) {
      host.textContent = error.message;
    }
  }
  window.BoardRegister.mountAccessReview = mountAccessReview;

  function showAccessReview() {
    root.innerHTML = crmHeader() + '<div data-access-reviews></div>';
    return mountAccessReview(root.querySelector("[data-access-reviews]"));
  }

  async function showOffers() {
    const user = params.get("user");
    const personPath = user ? "users/" + encodeURIComponent(user) + "/" : "";
    const data = await request(personPath + "personal-access-links");
    const rows = data.links.map(link => {
      const active = link.status ? link.mode === "paid" && link.status === "active" : true;
      return `<article class="card board-register-filters">
        <div><strong>${text(link.email || (link.resources || []).join(", "))}</strong>
        <p>${esc(money(link.final_amount))} · до ${text(date(link.expires_at))} · ${text(link.status || "Активно")}${link.checkout_started ? " · оплата начата" : ""}</p></div>
        ${active ? `<button type="button" class="control" data-cancel-offer="${esc(link.id)}">Отменить предложение</button>` : ""}</article>`;
    }).join("");
    const upgrade = data.confirmed_upgrade_enabled ? '<p>Доплаты за обновление показаны в личном кабинете.</p>' :
      data.confirmed_upgrade_eligible ? '<button type="button" class="control" data-confirm-upgrade>Подтвердить прежнюю покупку и показать доплаты в ЛК</button>' : "";
    const back = user ? linkTo({filter:"leads",buyer_kind:"all",user,tab:"access"}) : route;
    root.innerHTML = `<div class="board-register-header"><h2>${heading}</h2><a class="control" href="${esc(back)}">${user ? "К карточке" : "К клиентам"}</a></div>
      ${upgrade}<p role="status"></p>${rows || '<p class="empty">Предложений нет.</p>'}`;
    for (const button of root.querySelectorAll("[data-cancel-offer],[data-confirm-upgrade]")) {
      button.addEventListener("click", async () => {
        if (!window.confirm(button.textContent + "?")) return;
        const path = button.dataset.cancelOffer
          ? "personal-access-links/" + encodeURIComponent(button.dataset.cancelOffer) + "/cancel"
          : personPath + "confirmed-upgrade";
        button.disabled = true;
        try {
          await request(path, null, "POST");
          await showOffers();
        } catch (error) {
          root.querySelector("[role=status]").textContent = error.message;
          button.disabled = false;
        }
      });
    }
  }

  const tagCategories = {
    manual:"Ручные", subscription:"Подписка", content_action:"Контент и действия", mailing_funnel:"Рассылки и воронки",
    source:"Источники", purchase_signal:"Сигналы о покупке", other:"Прочее", technical:"Служебные",
    content:"Материалы", funnel:"Старые воронки", intensive:"Старый интенсив", refund:"Возвраты", lottery:"Лотерея",
    obsolete:"Устаревшее", purchase:"Покупки", routing:"Маршрутизация", tariff:"Тарифы", access_hint:"Проверка доступов",
    review:"На разбор", content_review:"Контент на разбор",
  };
  const tagStates = {active:"Активные",review:"На разбор",archived:"Архив",merged:"Объединённые"};

  function choices(values, current) {
    return Object.entries(values).map(([value,label]) =>
      `<option value="${esc(value)}"${value === current ? " selected" : ""}>${esc(label)}</option>`).join("");
  }

  function tagCard(tag) {
    const summary = `<h3>${text(tag.name)}</h3><p>${esc(tag.user_count)} человек · ${text(tag.sources)}${tag.audit_reason ? " · " + esc(tag.audit_reason) : ""}</p>`;
    if (tag.status === "merged") return `<article class="card board-register-filters">${summary}<p>Объединён с «${text(tag.merged_into_name)}»</p></article>`;
    return `<form class="card board-register-filters" data-tag="${esc(tag.id)}">
      <div>${summary}</div>
      <label>Название<input name="name" value="${esc(tag.name)}" required maxlength="255"></label>
      <label>Группа<select name="category">${choices(tagCategories,tag.category)}</select></label>
      <label>Статус<select name="status">${choices({active:tagStates.active,review:tagStates.review,archived:tagStates.archived},tag.status)}</select></label>
      <button class="control" type="submit">Сохранить</button>
      <button class="control" type="button" data-merge>Объединить</button><p role="status"></p></form>`;
  }

  async function showTags() {
    const q = params.get("q") || "";
    const category = params.get("category") || "";
    const status = params.get("status") ?? "active";
    const [tags, variables] = await Promise.all([
      request("tags?" + new URLSearchParams({q,category,status})),
      request("audit/variables"),
    ]);
    const actions = new Map();
    for (const {action} of variables) actions.set(action,(actions.get(action) || 0) + 1);
    root.innerHTML = crmHeader() + `<form class="card board-register-filters" method="get" action="${route}">
      <input type="hidden" name="view" value="tags">
      <label>Поиск тега<input name="q" type="search" value="${esc(q)}" maxlength="255"></label>
      <label>Группа<select name="category">${choices({"":"Все группы",...tagCategories},category)}</select></label>
      <label>Статус<select name="status">${choices({"":"Все",...tagStates},status)}</select></label>
      <button class="control" type="submit">Показать</button></form>
      <details class="card board-register-filters"><summary>Переменные LeadTeh (${variables.length})</summary>
      <p>${Array.from(actions,([action,count])=>`${esc(action)} — ${count}`).join(" · ")}</p></details>
      ${tags.length ? tags.map(tagCard).join("") : '<p class="empty">Теги не найдены.</p>'}`;
    for (const form of root.querySelectorAll("form[data-tag]")) {
      const path = "tags/" + encodeURIComponent(form.dataset.tag);
      async function save(button, action) {
        const buttons = [...form.querySelectorAll("button")];
        buttons.forEach(item => item.disabled = true);
        try {
          await action();
          await showTags();
        } catch (error) {
          form.querySelector("[role=status]").textContent = error.message;
          buttons.forEach(item => item.disabled = false);
          button.focus();
        }
      }
      form.addEventListener("submit",event => {
        event.preventDefault();
        save(event.submitter || form.querySelector("button"), () => request(path,Object.fromEntries(new FormData(form)),"PATCH"));
      });
      form.querySelector("[data-merge]").addEventListener("click",event => {
        const target = window.prompt("Точное название тега, в который объединяем")?.trim();
        if (target) save(event.currentTarget, () => request(path + "/merge",{target_name:target}));
      });
    }
  }

  if (!active) return;
  if (view === "create") showCreate();
  else {
    root.innerHTML = '<p class="empty" role="status">Загружаю данные…</p>';
    const load = {sales:showList,tags:showTags,"access-review":showAccessReview,offers:showOffers}[view];
    load().catch(error => {
      root.innerHTML = `<h2>${heading}</h2><p role="alert">${esc(error.message)}</p>
        <a class="control" href="${esc(location.pathname + location.search)}">Повторить</a>`;
    });
  }
})();
