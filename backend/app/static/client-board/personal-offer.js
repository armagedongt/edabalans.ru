(() => {
  'use strict';

  const courses = new Map([
    ['ACCESS_MASTERCLASS', 'Мастер-класс'],
    ['ACCESS_RECIPES', 'Система рецептов'],
    ['ACCESS_CALORIES', 'Калорийный курс'],
    ['ACCESS_STRENGTH', 'Курс тренировок'],
  ]);
  const levels = ['Право', 'Старт', 'Открыто'];
  const applications = new Map([
    ['dqs', 'DQS'],
    ['strength', 'Силовые тренировки'],
    ['metabolism', 'Метаболизм и калории'],
  ]);
  const amountLimit = 10_000_000;
  const rubles = new Intl.NumberFormat('ru-RU', { style: 'currency', currency: 'RUB', maximumFractionDigits: 2 });
  const demoKey = '#offer-demo=';
  const demoPage = Boolean(document.body?.dataset.preview);
  let dialog;
  let ranks = new Map();
  let existingRanks = new Map();
  let targetUserId = '';
  let openRevision = 0;
  let activeCourses = [];
  let activeApplications = [];
  let preview = false;

  function displayError(message = '') {
    const target = dialog.querySelector('[data-offer-error]');
    target.textContent = message;
    target.hidden = !message;
  }

  function courseTable(label) {
    return '<table class="board-offer-table" aria-label="'+label+'"><thead><tr><th scope="col">Курс</th>'+
      levels.map(level=>'<th scope="col">'+level+'</th>').join('')+'</tr></thead><tbody></tbody></table>';
  }

  function availableCourses(resources) {
    const names = new Map(resources.map(({code,name})=>[code,name]));
    return Array.from(courses).filter(([code])=>names.has(code)).map(([code,name])=>[code,names.get(code)||name]);
  }

  function renderCourseRows(table, rows) {
    const body = table.tBodies[0];
    body.replaceChildren();
    for (const [code, name] of rows) {
      const row = body.insertRow();
      const heading = document.createElement('th');
      heading.scope = 'row';
      heading.textContent = name;
      row.append(heading);
      for (const [index, title] of levels.entries()) {
        const button = document.createElement('button');
        const rank = index + 1;
        button.type = 'button';
        button.className = 'board-offer-level';
        button.dataset.code = code;
        button.dataset.rank = rank;
        button.setAttribute('aria-label', name + ' · ' + title);
        button.setAttribute('aria-pressed', 'false');
        button.textContent = '–';
        row.insertCell().append(button);
      }
    }
  }

  function availableApplications(resources) {
    const activeCodes = new Set(resources.map(({code})=>code));
    return Array.from(applications).filter(([code])=>activeCodes.has(code));
  }

  function renderApplicationRows(list, rows) {
    list.replaceChildren();
    for (const [code, name] of rows) {
      const label = document.createElement('label');
      const select = document.createElement('select');
      select.dataset.appCode = code;
      for (const [value, text] of [
        ['', '—'], ['1', 'Право'], ['2', 'Открыто'],
      ]) select.add(new Option(text, value));
      label.append(name, select);
      list.append(label);
    }
  }

  function renderLevels() {
    renderCourseRows(dialog.querySelector('.board-offer-table'), activeCourses);
    const list = dialog.querySelector('[data-offer-app-list]');
    dialog.querySelector('[data-offer-apps]').hidden = !activeApplications.length;
    renderApplicationRows(list, activeApplications);
    refreshLevels();
  }

  function courseRanks(states, openCourseCodes) {
    return new Map(states.filter(({ resource_code, entitled }) => courses.has(resource_code) && entitled)
      .map(({ resource_code, start_open, all_lessons_open }) => [resource_code, all_lessons_open ? 3 : start_open || openCourseCodes.includes(resource_code) ? 2 : 1]));
  }

  async function loadExistingRanks(userId) {
    const id = encodeURIComponent(userId);
    const options = { credentials: 'same-origin', cache: 'no-store' };
    const [response, cardResponse] = await Promise.all([
      fetch('/admin/client-board/api/' + id + '/accesses', options),
      fetch('/admin/client-board/api/' + id, options),
    ]);
    if (response.status === 404 && cardResponse.status === 404) {
      const person = await fetch('/admin/api/users/' + id, options);
      if (!person.ok || (await person.json()).id !== userId) throw new Error('Не удалось загрузить карточку клиента.');
      return {ranks: new Map(), accountOnly: true};
    }
    if (!response.ok) throw new Error('Не удалось загрузить доступы клиента.');
    const {courses: states, apps} = await response.json();
    if (!Array.isArray(states) || !apps || typeof apps !== 'object') {
      throw new Error('Не удалось загрузить доступы клиента.');
    }
    if (!cardResponse.ok && cardResponse.status !== 404) throw new Error('Не удалось загрузить карточку клиента.');
    const {openCourseCodes = []} = cardResponse.ok ? await cardResponse.json() : {};
    const result = courseRanks(states, openCourseCodes);
    for (const [code, app] of Object.entries(apps)) result.set(code, app.start_open ? 2 : app.entitled ? 1 : 0);
    return {ranks: result, accountOnly: false};
  }

  function usesAccountLink(form) {
    return Boolean(targetUserId) && (form.elements.delivery.value === 'account' || form.elements.final_amount.valueAsNumber === 0);
  }

  function currentRank(code) {
    return usesAccountLink(dialog.querySelector('form')) ? 0 : existingRanks.get(code) || 0;
  }

  function refreshLevels() {
    dialog.querySelector('[data-existing-rights]').hidden =
      !existingRanks.size || usesAccountLink(dialog.querySelector('form'));
    for (const button of dialog.querySelectorAll('[data-rank]')) {
      const rank = Number(button.dataset.rank);
      const existing = currentRank(button.dataset.code);
      const locked = existing >= rank;
      const selected = locked || (ranks.get(button.dataset.code) || 0) >= rank;
      button.disabled = locked;
      button.title = locked ? 'У клиента уже есть этот доступ' : '';
      button.setAttribute('aria-pressed', String(selected));
      button.textContent = selected ? '✓' : '–';
    }
    for (const select of dialog.querySelectorAll('[data-app-code]')) {
      const existing = currentRank(select.dataset.appCode);
      select.disabled = existing >= 2;
      select.options[0].text = existing >= 2 ? 'Уже открыто' : existing === 1 ? 'Право уже есть' : 'Как обычно';
      select.options[1].disabled = existing >= 1;
      if (Number(select.value) <= existing) select.value = '';
    }
  }

  function previewUrl(payload, recipientKnown) {
    const url = new URL(location.href);
    url.hash = demoKey + encodeURIComponent(JSON.stringify({
      amount: payload.final_amount,
      codes: payload.resource_codes,
      recipientKnown,
    }));
    return url.href;
  }

  function mountDemoPayment() {
    if (!demoPage || !location.hash.startsWith(demoKey)) return;
    let data;
    try {
      data = JSON.parse(decodeURIComponent(location.hash.slice(demoKey.length)));
    } catch {
      return;
    }
    const names = Array.isArray(data?.codes) ? data.codes.map(code => courses.get(code) || applications.get(code)).filter(Boolean) : [];
    if (!names.length || !Number.isFinite(data.amount) || data.amount <= 0 || data.amount > amountLimit) return;

    const page = document.createElement('main');
    page.className = 'board-offer-payment-demo';
    page.innerHTML = '<header><p>Демонстрация оплаты</p><h1>Страница индивидуальной оплаты</h1></header>' +
      '<p>Если я прислал вам эту страницу, значит, я уже согласовал с вами покупку и цену. Сумма уже указана.</p>' +
      '<section class="board-offer-payment-card" aria-label="Состав и сумма">' +
      '<div class="board-offer-payment-total"><span>К оплате</span><strong></strong></div>' +
      '<ul aria-label="Продукты в предложении"></ul>' +
      '<label>Электронная почта<input type="email" placeholder="name@example.com" autocomplete="off"></label>' +
      '<p><label><input type="checkbox"> Принимаю публичную оферту</label></p>' +
      '<p data-demo-consent><label><input type="checkbox"> Даю согласие на обработку персональных данных</label></p>' +
      '<button class="primary" type="button" disabled>К оплате</button></section>';
    page.querySelector('strong').textContent = rubles.format(data.amount);
    for (const name of names) {
      const entry = document.createElement('li');
      entry.textContent = name;
      page.querySelector('ul').append(entry);
    }
    if (data.recipientKnown) {
      page.querySelector('input[type=email]').closest('label').hidden = true;
      page.querySelector('[data-demo-consent]').hidden = true;
    }
    for (const element of document.body.children) element.hidden = true;
    document.body.append(page);
  }

  async function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const submitButton = form.querySelector('[data-offer-submit]');
    if (submitButton.disabled) return;
    displayError();
    const data = new FormData(form);
    const email = String(data.get('email')).trim();
    const finalAmount = Number(data.get('final_amount'));
    const standardValue = String(data.get('standard_amount')).trim();
    const standardAmount = standardValue ? Number(standardValue) : null;
    const expiresDays = Number(data.get('expires_days'));
    if (finalAmount === 0 && !targetUserId) return displayError('Бесплатную ссылку можно создать из карточки человека.');
    const accountLink = usesAccountLink(form);
    const entries = [
      ...Array.from(ranks).filter(([code, rank]) => rank > currentRank(code)),
      ...Array.from(form.querySelectorAll('[data-app-code]')).filter(select => !select.disabled && select.value)
        .map(select => [select.dataset.appCode, Number(select.value)]),
    ];
    if (!entries.length) return displayError(accountLink ? 'Выберите хотя бы один доступ.' : 'Выберите доступ, которого у клиента ещё нет.');
    if (standardAmount !== null && standardAmount < finalAmount) {
      return displayError('Обычная стоимость должна быть не ниже суммы к оплате.');
    }

    const payload = {
      email,
      resource_codes: entries.map(([code]) => code),
      resource_settings: entries.map(([code, rank]) => ({
        resource_code: code,
        start_open: rank >= 2,
        all_lessons_open: rank === 3,
      })),
      final_amount: finalAmount,
      standard_amount: standardAmount,
      expires_days: expiresDays,
    };

    let href;
    let message = '';
    submitButton.disabled = true;
    dialog.dataset.busy = 'true';
    try {
      if (preview) {
        href = previewUrl(payload, form.elements.email.readOnly);
      } else {
        if (targetUserId && !accountLink) {
          const fresh = await loadExistingRanks(targetUserId);
          if (fresh.accountOnly) throw new Error('Для этой карточки доступна только ссылка текущего ЛК. Откройте форму заново.');
          const changed = entries.some(([code]) => fresh.ranks.get(code) !== existingRanks.get(code));
          existingRanks = fresh.ranks;
          refreshLevels();
          if (changed) throw new Error('Доступы клиента изменились. Проверьте обновлённый набор.');
        }
        const endpoint = accountLink
          ? '/admin/api/users/' + encodeURIComponent(targetUserId) + '/personal-access-links'
          : '/admin/api/personal-access-links';
        const response = await fetch(endpoint, {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
          cache: 'no-store',
        });
        if (response.status === 401) throw new Error('Войдите в админку заново.');
        const data = await response.json().catch(() => ({}));
        if (!response.ok || !data.ok || typeof data.url !== 'string') {
          throw new Error(typeof data.detail === 'string' ? data.detail : 'Не удалось создать ссылку. Проверьте сумму, почту и доступы.');
        }
        const url = new URL(data.url, location.origin);
        const expected = accountLink ? url.pathname === '/personal-access' && url.searchParams.has('access_token')
          : url.pathname.startsWith('/access-links/');
        if (!expected || (url.protocol !== 'https:' && url.origin !== location.origin)) {
          throw new Error('Получена недопустимая ссылка.');
        }
        href = url.href;
        if (accountLink) message = data.telegram_text || '';
      }
    } catch (error) {
      displayError(error.message);
      return;
    } finally {
      submitButton.disabled = false;
      delete dialog.dataset.busy;
    }
    const output = dialog.querySelector('[data-offer-output]');
    output.hidden = false;
    output.querySelector('input').value = href;
    output.querySelector('a').href = href;
    const text = output.querySelector('textarea');
    text.value = message;
    text.closest('label').hidden = !message;
    dialog.querySelector('[data-offer-form]').hidden = true;
    output.querySelector('input').focus();
  }

  function ensureDialog() {
    if (dialog) return;
    dialog = document.createElement('dialog');
    dialog.className = 'board-offer-dialog';
    dialog.setAttribute('aria-labelledby', 'board-offer-title');
    dialog.innerHTML = '<div class="board-offer-header"><h2 id="board-offer-title">Персональное предложение</h2>' +
      '<button type="button" class="control" data-offer-close aria-label="Закрыть">×</button></div>' +
      (demoPage ? '' : '<p><a class="control" href="/admin/client-board/?view=offers" data-offer-list>Все персональные предложения</a></p>') +
      '<form data-offer-form>' +
      '<label>Почта получателя <span class="board-offer-email-hint"></span><input name="email" type="email" maxlength="320" placeholder="name@example.com"></label>' +
      '<p class="board-offer-mode"></p>' +
      '<p class="board-offer-mode">Право — открыть по правилам курса. Старт — открыть сразу. Открыто — сразу показать все уроки.</p>' +
      '<p class="board-offer-mode" data-existing-rights hidden>Галочки в рамке уже есть у клиента. В предложение попадут только добавленные доступы.</p>' +
      courseTable('Доступы после оплаты') +
      '<fieldset data-offer-apps hidden><legend>Приложения</legend>'+
      '<div data-offer-app-list></div></fieldset>'+
      '<div class="board-offer-amounts"><label>К оплате, ₽<input name="final_amount" type="number" min="0.01" max="10000000" step="0.01" inputmode="decimal" required></label>' +
      '<label>Обычная цена, ₽<input name="standard_amount" type="number" min="0" max="10000000" step="0.01" inputmode="decimal" placeholder="По желанию"></label>' +
      '<label>Срок ссылки, дней<input name="expires_days" type="number" min="1" max="365" value="14" step="1" inputmode="numeric" required></label><button class="primary" type="submit" data-offer-submit>Сформировать ссылку</button></div>' +
      '<label data-offer-delivery hidden>Способ открытия<select name="delivery"><option value="checkout">Страница оплаты</option><option value="account">Ссылка для текущего ЛК</option></select></label>' +
      '<p data-offer-error role="alert" hidden></p>' +
      '</form>' +
      '<section data-offer-output hidden><label>Ссылка <input type="text" readonly></label>' +
      '<label hidden>Сообщение для клиента<textarea readonly></textarea></label>' +
      '<div class="board-offer-actions"><a class="control" target="_blank" rel="noopener">Открыть</a><button type="button" class="primary" data-offer-copy>Скопировать</button></div>' +
      '<p class="board-offer-copy-status" role="status"></p></section>';
    document.body.append(dialog);

    dialog.querySelector('form').addEventListener('submit', submit);
    dialog.querySelector('[name=delivery]').addEventListener('change', refreshLevels);
    dialog.querySelector('[name=final_amount]').addEventListener('input', refreshLevels);
    dialog.addEventListener('cancel', (event) => {
      if (dialog.dataset.busy) event.preventDefault();
    });
    dialog.addEventListener('click', async (event) => {
      if (!(event.target instanceof HTMLElement)) return;
      if (event.target.closest('[data-offer-list]') && dialog.dataset.busy) event.preventDefault();
      const button = event.target.closest('button');
      if (!button) return;
      if (button.hasAttribute('data-offer-close') && !dialog.dataset.busy) dialog.close();
      if (button.dataset.rank && !button.disabled && !dialog.dataset.busy) {
        const rank = Number(button.dataset.rank);
        const existing = currentRank(button.dataset.code);
        const current = ranks.get(button.dataset.code) || existing;
        ranks.set(button.dataset.code, current >= rank ? Math.max(existing, rank - 1) : rank);
        displayError();
        refreshLevels();
      }
      if (button.hasAttribute('data-offer-copy')) {
        const input = dialog.querySelector('[data-offer-output] input');
        const status = dialog.querySelector('[role=status]');
        try {
          await navigator.clipboard.writeText(input.value);
          status.textContent = 'Ссылка скопирована.';
        } catch {
          input.select();
          status.textContent = 'Ссылка выделена для копирования.';
        }
      }
    });
  }

  async function open({ email = '', userId = '', preview: local = false, existingCourses = [], openCourseCodes = [] } = {}) {
    ensureDialog();
    if (dialog.open || dialog.dataset.busy) return;
    const revision = ++openRevision;
    targetUserId = userId;
    preview = Boolean(local) && demoPage;
    const form = dialog.querySelector('form');
    form.reset();
    form.elements.final_amount.min = userId ? '0' : '0.01';
    form.elements.delivery.disabled = !userId;
    form.elements.delivery.closest('label').hidden = !userId;
    form.hidden = false;
    dialog.querySelector('[data-offer-output]').hidden = true;
    dialog.querySelector('[role=status]').textContent = '';
    displayError();
    const recipient = form.elements.email;
    recipient.value = email;
    recipient.required = !preview;
    recipient.readOnly = Boolean(email);
    dialog.querySelector('.board-offer-email-hint').textContent = preview && !email ? '· можно оставить пустой' : '';
    dialog.querySelector('.board-offer-mode').textContent = preview
      ? 'Локальная демонстрация. Ссылка не принимает оплату.'
      : 'Ссылка закрепляется за указанной почтой.';
    dialog.querySelector('[data-existing-rights]').hidden = !userId && !existingCourses.length;
    ranks = new Map();
    existingRanks = preview ? courseRanks(existingCourses, openCourseCodes) : new Map();
    activeCourses = preview ? Array.from(courses) : [];
    activeApplications = preview ? Array.from(applications) : [];
    const submitButton = form.querySelector('[data-offer-submit]');
    submitButton.disabled = !preview;
    renderLevels();
    dialog.showModal();
    if (preview) return;
    try {
      const [response, customerRanks] = await Promise.all([
        fetch('/admin/api/resources', { credentials: 'same-origin', cache: 'no-store' }),
        userId ? loadExistingRanks(userId) : {ranks: new Map(), accountOnly: false},
      ]);
      if (!response.ok) throw new Error('Список действующих курсов не загрузился.');
      const data = await response.json();
      if (!dialog.open || revision !== openRevision) return;
      existingRanks = customerRanks.ranks;
      if (customerRanks.accountOnly) {
        form.elements.delivery.value = "account";
        form.elements.delivery.disabled = true;
      }
      activeCourses = availableCourses(data);
      activeApplications = availableApplications(data);
      renderLevels();
      if (!activeCourses.length && !activeApplications.length) throw new Error('Нет действующих курсов и приложений.');
      if (userId && !email) throw new Error('В карточке клиента нет почты.');
      submitButton.disabled = false;
    } catch (error) {
      if (dialog.open && revision === openRevision) {
        displayError(error.message || 'Не удалось загрузить курсы и доступы.');
      }
    }
  }

  window.ClientBoardOffer = { open, courseTable, availableCourses, renderCourseRows, availableApplications, renderApplicationRows };
  if (demoPage) mountDemoPayment();
})();
