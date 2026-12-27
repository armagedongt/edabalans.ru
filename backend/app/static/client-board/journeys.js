'use strict';

window.BoardJourneys = (() => {
  const endpoint = '/admin/api/crm/journeys';
  const date = new Intl.DateTimeFormat('ru-RU', {
    dateStyle: 'short', timeStyle: 'medium', timeZone: 'Europe/Moscow'
  });
  const feeds = {site: 'Сайт', bot: 'Боты', channel: 'Каналы'};
  const directions = {in: 'Вход', out: 'Выход', page: 'Посещение'};
  const entries = {start_first: 'Первый вход', start_repeat: 'Повторный вход', start_maintenance: 'Вход в сопровождение'};
  const stages = {entry: 'Вход', day1: 'День 1', day2: 'День 2', day3: 'День 3', other: 'Другие шаги'};
  const platform = value => ({tg: 'Telegram', telegram: 'Telegram', max: 'MAX'})[value] || '';
  const time = value => value && Number.isFinite(Date.parse(value)) ? date.format(new Date(value)) : 'Нет данных';
  const observation = value => value === true ? 'Да' : value === false ? 'Нет' : time(value);
  const display = value => escapeHTML(value ?? 'Нет данных');
  const metric = (value, unit) => value == null ? 'Нет данных' : display(value) + unit;
  const get = (path, signal) => window.BoardReconciliation.fetchAdmin(path, 'GET', null, signal);

  function target(value, title) {
    if (!value) return display(title);
    try {
      const url = new URL(value, location.origin);
      if (!['https:', 'http:'].includes(url.protocol)) return display(title);
      for (const key of [...url.searchParams.keys()]) {
        if (!['utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'utm_term'].includes(key)) url.searchParams.delete(key);
      }
      url.hash = '';
      url.username = url.password = '';
      return '<a href="' + escapeHTML(url.href) + '" target="_blank" rel="noopener noreferrer">' +
        display(title || url.pathname) + '</a>';
    } catch {
      return display(title);
    }
  }

  function page(row) {
    return target(row.target_url, row.page_title) + ' · ' +
      metric(row.active_seconds, ' с') + ' · ' + metric(row.depth_percent, '%');
  }

  function eventRow(row, personal) {
    const person = row.user_id
      ? '<button class="control" type="button" data-journey-person="' + escapeHTML(row.user_id) + '">' +
        display(row.user_name || 'Карточка клиента') + '</button>'
      : row.visitor_status === 'returning' ? 'Повторный визит · человек не определён' : 'Не определён';
    const post = [row.post_number != null ? '№' + row.post_number : '', row.post_title, row.post_code]
      .filter(Boolean).join(' · ');
    const source = [row.source, row.utm_campaign, row.utm_content].filter(Boolean).join(' · ');
    const pages = row.pages || [];
    return '<article class="journey-row"><div><strong>' + time(row.occurred_at) + '</strong> · ' +
      display([platform(row.platform), entries[row.event_type] || directions[row.direction]].filter(Boolean).join(' · ')) +
      (personal ? '' : ' · ' + person) + '</div>' +
      '<div>' + display(post || row.source) + '</div>' +
      '<div>Источник ' + display(source || null) + ' · Первый источник ' + display(row.lead_source) + '</div>' +
      (row.source_hint ? '<div class="muted">Возможный источник · ' + display(row.source_hint) + '</div>' : '') +
      '<div>' + page(row) + ' · Переходы ' + display(row.click_count) + '</div>' +
      (pages.length ? '<details><summary>Страницы · ' + pages.length + '</summary><ol>' +
        pages.map(item => '<li>' + page(item) + '</li>').join('') + '</ol></details>' : '') + '</article>';
  }

  function stepData(step, index) {
    const states = {
      sent: ['complete', 'Отправлено'], pending: ['unknown', 'Ожидает'],
      reminder: ['started', 'Напоминание отправлено'], error: ['error', 'Ошибка доставки'],
      skipped: step.skip_confirmed ? ['complete', 'Не понадобилось'] : ['unknown', 'Пропущено'],
      empty: ['unknown', 'Свободное место']
    };
    const [state, status] = states[step.status] || ['unknown', 'Нет данных'];
    const facts = [step.code, step.occurred_at && time(step.occurred_at), step.reason].filter(Boolean);
    const links = (step.links || []).map(link => '<div>' + target(link.url) + ' · ' +
      (link.clicked == null ? 'Нет данных' : link.clicked ? 'Переход подтверждён' : 'Перехода нет') + '</div>');
    return {number: index + 1, title: step.title || step.code || 'Свободное место',
      state, status, facts, materials: links.join('')};
  }

  function funnel(run, index) {
    const title = [run.title || run.code, platform(run.platform),
      run.version != null && 'Версия ' + run.version].filter(Boolean).join(' · ');
    const steps = run.steps;
    const data = steps.map(stepData);
    const groups = [];
    for (const step of steps) {
      if (step.status === 'empty') continue;
      const stage = stages[step.stage] || stages.other;
      if (groups.at(-1)?.name === stage) groups.at(-1).count++;
      else groups.push({name: stage, count: 1});
    }
    const history = (run.history || []).map(item => '<li>' + time(item.occurred_at) + ' · ' +
      display(item.title || item.code) + '</li>').join('');
    return '<section class="board-funnel-run"><h4>' + escapeHTML(title) + '</h4>' +
      '<p>Открытие · ' + observation(run.opened) + ' · Дочитывание · ' + observation(run.finished) + '</p>' +
      '<div class="journey-stages" style="--step-count:' + data.length + '">' + groups.map(g => '<span title="' + escapeHTML(g.name) + '" style="grid-column:span ' + g.count +
        '">' + escapeHTML(g.name) + '</span>').join('') + '</div>' +
      (progressStrip('journey-' + index, title, data) || '<p>Нет данных о шагах</p>') +
      (history ? '<details><summary>История входов и ответов</summary><ol>' + history + '</ol></details>' : '') +
      '</section>';
  }

  function mount(root, userId) {
    const dialog = root.closest('dialog');
    let feed = 'site', cursor = '', next = '', request, timer;
    root.innerHTML = (userId ? '<div data-runs></div>' : '') +
      '<nav class="tabs journey-tabs" aria-label="Ленты">' + Object.entries(feeds).map(([key, title]) =>
        '<button type="button" data-feed="' + key + '" aria-pressed="' + (key === feed) + '">' + title + '</button>').join('') +
      '</nav><form class="journey-filter"><label>Площадка<select name="platform"><option value="">Все</option>' +
      '<option value="tg">Telegram</option><option value="max">MAX</option></select></label>' +
      '<label>С<input type="date" name="since"></label><label>По<input type="date" name="until"></label>' +
      '<label>Поиск<input type="search" name="q" placeholder="Человек, источник, пост"></label>' +
      '<button class="control">Найти</button></form><p data-status role="status"></p><div data-events></div>' +
      '<div class="journey-pages"><button class="control" data-first type="button">К началу</button>' +
      '<button class="control" data-next type="button">Дальше</button></div>';
    const find = selector => root.querySelector(selector);
    const form = find('form'), status = find('[data-status]'), events = find('[data-events]');
    const runs = find('[data-runs]'), first = find('[data-first]'), more = find('[data-next]');
    const active = () => root.isConnected && (!dialog || dialog.open);
    const stop = () => { clearInterval(timer); request?.abort(); };
    async function refresh(reset = false) {
      if (!active()) return stop();
      if (document.hidden && !reset) return;
      if (!reset && (cursor || root.querySelector('details[open], [aria-expanded=true]'))) return;
      request?.abort();
      const controller = new AbortController();
      request = controller;
      const params = new URLSearchParams({feed, limit: '30'});
      if (userId) params.set('user_id', userId);
      if (cursor) params.set('cursor', cursor);
      for (const [key, value] of new FormData(form)) {
        if (!value) continue;
        if (key === 'since' || key === 'until') {
          const start = new Date(value + 'T00:00:00+03:00');
          if (key === 'until') start.setUTCDate(start.getUTCDate() + 1);
          params.set(key, start.toISOString());
        } else params.set(key, value);
      }
      if (reset) {
        status.textContent = 'Загружаю…';
        events.replaceChildren();
        first.disabled = more.disabled = true;
      }
      try {
        const result = await get(endpoint + '?' + params, controller.signal);
        if (!active() || controller.signal.aborted) return;
        const html = result.items.map(row => eventRow(row, userId)).join('');
        if (events.dataset.rendered !== html || reset) {
          events.innerHTML = html;
          events.dataset.rendered = html;
        }
        next = result.next_cursor || '';
        first.disabled = !cursor;
        more.disabled = !next;
        status.textContent = result.items.length ? '' : 'За этот период переходов нет';
      } catch {
        if (!controller.signal.aborted && active()) status.textContent = 'Не удалось загрузить переходы. Повторите поиск.';
      }
      if (runs && !controller.signal.aborted && active()) {
        try {
          const result = await get(endpoint + '/' + encodeURIComponent(userId) + '/funnels', controller.signal);
          if (!active() || controller.signal.aborted || result.user_id !== userId) return;
          const html = result.runs.map(funnel).join('') || '<p>Запусков воронок пока нет</p>';
          if (runs.dataset.rendered !== html) {
            runs.innerHTML = html;
            runs.dataset.rendered = html;
            bindProgressStrips(runs);
          }
        } catch {
          if (!controller.signal.aborted && active()) {
            runs.textContent = 'Не удалось загрузить воронки';
            delete runs.dataset.rendered;
          }
        }
      }
    }
    form.onsubmit = event => { event.preventDefault(); cursor = ''; refresh(true); };
    root.onclick = event => {
      const button = event.target.closest('button');
      if (!button) return;
      if (button.dataset.journeyPerson) {
        dialog.close();
        tab = 'journeys';
        attempt(() => openCard(button.dataset.journeyPerson));
      } else if (button.dataset.feed) {
        feed = button.dataset.feed;
        for (const item of root.querySelectorAll('[data-feed]')) item.setAttribute('aria-pressed', String(item === button));
        cursor = '';
        refresh(true);
      } else if (button === first || button === more) {
        cursor = button === first ? '' : next;
        refresh(true);
      }
    };
    if (dialog) dialog.addEventListener('close', stop, {once: true});
    timer = setInterval(refresh, 30000);
    refresh(true);
  }

  const dialog = document.getElementById('board-journeys');
  document.getElementById('board-journeys-open').addEventListener('click', () => {
    dialog.showModal();
    mount(dialog.querySelector('[data-journeys]'));
  });
  return {mount};
})();