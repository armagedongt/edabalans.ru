'use strict';

window.BoardJourneys = (() => {
  const endpoint = '/admin/api/crm/journeys';
  const date = new Intl.DateTimeFormat('ru-RU', {
    dateStyle: 'short', timeStyle: 'medium', timeZone: 'Europe/Moscow'
  });
  const feeds = {site: 'Сайт', bot: 'Боты', channel: 'Каналы'};
  const directions = {in: 'Вход', out: 'Выход', page: 'Посещение'};
  const entries = {start_first: 'Первый вход', start_repeat: 'Повторный вход', start_maintenance: 'Вход в сопровождение'};
  const stages = {entry: 'День 1', day1: 'День 1', day2: 'День 2', day3: 'День 3', other: 'Другие шаги'};
  const platform = value => ({tg: 'Telegram', telegram: 'Telegram', max: 'MAX'})[value] || '';
  const time = value => value && Number.isFinite(Date.parse(value)) ? date.format(new Date(value)) : 'Нет данных';
  const display = value => escapeHTML(value ?? 'Нет данных');
  const metric = (value, unit) => value == null ? 'Нет данных' : display(value) + unit;
  const get = (path, signal) => window.BoardReconciliation.fetchAdmin(path, 'GET', null, signal);

  function sourceName(value) {
    if (!value) return null;
    const host = String(value).toLowerCase().replace(/^www\./, '');
    const site = location.hostname.replace(/^admin\./, '');
    if (host === site || host === 'edabalans.ru' || host === 'xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai'
        || host === 'похудение-это-есть.рф' || host === 'go.' + site) return 'Сайт';
    return ({'t.me':'Telegram', 'telegram':'Telegram', 'tg':'Telegram', 'max.ru':'MAX',
      'max':'MAX', 'yandex.ru':'Яндекс', 'ya.ru':'Яндекс', 'google.com':'Google',
      'pikabu.ru':'Пикабу', 'vk.com':'ВКонтакте', 'threads.com':'Threads',
      threads:'Threads', pikabu:'Пикабу', yandex:'Яндекс.Директ', website:'Сайт',
      instagram:'Instagram', youtube:'YouTube', dzen:'Дзен', vk:'ВКонтакте', tiktok:'TikTok', other:'Другое'})[host] || value;
  }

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
      const path = decodeURIComponent(url.pathname);
      const host = sourceName(url.hostname);
      const label = host === 'Сайт' ? (path === '/' ? 'Главная' : path) :
        host + (path === '/' ? '' : ' · ' + path);
      return '<a href="' + escapeHTML(url.href) + '" target="_blank" rel="noopener noreferrer">' +
        display(label) + '</a>';
    } catch {
      return display(title);
    }
  }

  function page(row) {
    return target(row.target_url, row.page_title) + ' · ' +
      metric(row.active_seconds, ' с') + ' · ' + metric(row.depth_percent, '%');
  }

  function table(rows, feed, personal) {
    const headers = ['Дата и время', ...personal ? [] : ['Человек']];
    if (feed === 'site') headers.push('Страница', 'Источник визита', 'Источник лида', 'Время', 'Глубина', 'Переходы');
    else headers.push('Источник', 'Мессенджер', 'Действие', 'Пост', 'Куда', 'Время', 'Переходы');
    const body = rows.map(row => {
      const cells = [time(row.occurred_at)];
      if (!personal) {
        cells.push(row.user_id
          ? '<a href="?user=' + encodeURIComponent(row.user_id) + '&amp;tab=journeys">' + display(row.user_name || 'Карточка клиента') + '</a>'
          : row.visitor_status === 'returning' ? 'Повторный визит · человек не определён' : 'Не определён');
      }
      const post = [row.post_number != null ? '№' + row.post_number : '', row.post_title || row.post_code].filter(Boolean).join(' · ');
      const source = [platform(row.platform), sourceName(row.source), row.utm_campaign, row.utm_content].filter(Boolean);
      const pages = row.pages || [];
      const duration = pages.length
        ? '<details><summary>' + metric(row.active_seconds, ' с') + '</summary><ol>' +
          pages.map(item => '<li>' + page(item) + '</li>').join('') + '</ol></details>'
        : metric(row.active_seconds, ' с');
      if (feed === 'site') {
        cells.push(target(row.target_url, row.page_title), display([...new Set(source)].join(' · ') || null),
          display(sourceName(row.lead_source)), duration, metric(row.depth_percent, '%'));
      } else {
        const external = [sourceName(row.external_source), row.entry_code].filter(Boolean).join(' · ');
        cells.push(display(external || null), display(platform(row.platform)), display(entries[row.event_type] || directions[row.direction]),
          display(post || null), target(row.target_url, row.page_title), duration);
      }
      cells.push(display(row.click_count));
      return '<tr class="journey-row">' + cells.map(cell => '<td><div class="journey-cell">' + cell + '</div></td>').join('') + '</tr>';
    });
    return rows.length ? '<div class="journey-grid"><table><thead><tr>' +
      headers.map(label => '<th scope="col">' + label + '</th>').join('') +
      '</tr></thead><tbody>' + body.join('') + '</tbody></table></div>' : '';
  }

  function postSummary(stats) {
    if (!stats?.length) return '';
    const rows = stats.map(row => '<tr>' + [platform(row.platform), '№' + row.post_number, row.starts, row.people]
      .map(value => '<td>' + display(value) + '</td>').join('') + '</tr>').join('');
    return '<details class="section-card post-summary"><summary>Запуски бота по постам</summary>' +
      '<div class="journey-grid"><table><thead><tr><th>Мессенджер</th><th>Пост</th>' +
      '<th>Запуски</th><th>Человек</th></tr></thead><tbody>' + rows + '</tbody></table></div></details>';
  }

  function stepData(step, index, run) {
    const states = {
      sent: ['complete', 'Отправлено'], pending: ['unknown', 'Ожидает'],
      reminder: ['started', 'Напоминание отправлено'], error: ['error', 'Ошибка доставки'],
      skipped: step.skip_confirmed ? ['complete', 'Не понадобилось'] : ['unknown', 'Пропущено'],
      empty: ['unknown', 'Свободное место']
    };
    const [state, status] = states[step.status] || ['unknown', 'Нет данных'];
    const title = step.title || 'Свободное место';
    const facts = [status + (step.occurred_at ? ' · ' + time(step.occurred_at) : ''), step.reason].filter(Boolean);
    if (step.code === 'W3' && run.opened) facts.push('Статья открыта');
    if (step.code === 'W3' && run.finished) facts.push('Статья дочитана');
    const links = (step.links || []).filter(link => link.clicked === true).map(link =>
      '<li>Переход подтверждён · ' + target(link.url) + '</li>');
    return {number: index + 1, title, state, status, facts, description: [title, ...facts].join('. '),
      materials: '<strong>' + escapeHTML(title) + '</strong><ul>' +
        facts.map(fact => '<li>' + escapeHTML(fact) + '</li>').join('') + links.join('') + '</ul>'};
  }

  function funnel(run, index) {
    const title = [run.title || run.code, platform(run.platform),
      run.version != null && 'Версия ' + run.version].filter(Boolean).join(' · ');
    const steps = run.steps;
    const data = steps.map((step, i) => stepData(step, i, run));
    const groups = [];
    for (const step of steps) {
      if (step.status === 'empty') continue;
      const stage = stages[step.stage] || stages.other;
      if (groups.at(-1)?.name === stage) groups.at(-1).count++;
      else groups.push({name: stage, count: 1});
    }
    const sent = steps.filter(step => step.status === 'sent' || step.status === 'reminder').length;
    const skipped = steps.filter(step => step.status === 'skipped').length;
    const visited = steps.filter(step => step.links?.some(link => link.clicked === true)).length;
    const summary = ['Отправлено: ' + sent, 'Переходы по шагам: ' + visited, 'Пропущено: ' + skipped];
    if (run.opened) summary.push('Статья открыта');
    if (run.finished) summary.push('Статья дочитана');
    const history = (run.history || []).map(item => '<li>' + time(item.occurred_at) + ' · ' +
      display(item.title || item.code) + '</li>').join('');
    return '<section class="board-funnel-run"><h4>' + escapeHTML(title) + '</h4>' +
      '<p class="journey-summary">' + summary.map(display).join(' · ') + '</p>' +
      '<div class="journey-stages" style="--step-count:' + data.length + '">' + groups.map(g => '<span title="' + escapeHTML(g.name) + '" style="grid-column:span ' + g.count +
        '">' + escapeHTML(g.count===1 ? g.name.replace('День ', 'Д') : g.name) + '</span>').join('') + '</div>' +
      (progressStrip('journey-' + index, title, data) || '<p>Нет данных о шагах</p>') +
      (history ? '<details><summary>История входов и ответов</summary><ol>' + history + '</ol></details>' : '') +
      '</section>';
  }

  function funnels(runs) {
    const current = [], archive = [];
    runs.forEach((run, i) => (run.archived ? archive : current).push(funnel(run, i)));
    return section('Воронки', current.join('') || '<p class="muted">Нет текущих запусков</p>') +
      (archive.length ? '<details class="card section-card"><summary>Архивные воронки</summary>' + archive.join('') + '</details>' : '');
  }

  function mount(root, userId) {
    let feed = 'site', cursor = '', next = '', request, timer, platformFilter = '';
    root.innerHTML = (userId ? '<div data-runs></div>' : '') +
      '<section class="card section-card"><nav class="tabs journey-tabs" aria-label="Ленты">' + Object.entries(feeds).map(([key, title]) =>
        '<button type="button" data-feed="' + key + '" aria-pressed="' + (key === feed) + '">' + title + '</button>').join('') +
      '</nav><nav class="tabs journey-platforms" aria-label="Мессенджер" hidden>' +
      [['','Все'],['tg','Telegram'],['max','MAX']].map(([key,title]) =>
        '<button type="button" data-platform="' + key + '" aria-pressed="' + !key + '">' + title + '</button>').join('') +
      '</nav><form class="journey-filter">' +
      '<label>С<input type="date" name="since"></label><label>По<input type="date" name="until"></label>' +
      (userId ? '' : '<label>Поиск<input type="search" name="q" placeholder="Человек, источник, пост"></label>') +
      '<button class="control">Найти</button></form><p data-status role="status"></p><div data-events></div>' +
      '<div class="journey-pages"><button class="control" data-first type="button">К началу</button>' +
      '<button class="control" data-next type="button">Дальше</button></div></section>';
    const find = selector => root.querySelector(selector);
    const form = find('form'), status = find('[data-status]'), events = find('[data-events]');
    const runs = find('[data-runs]'), first = find('[data-first]'), more = find('[data-next]');
    const active = () => root.isConnected;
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
      if (feed !== 'site' && platformFilter) params.set('platform', platformFilter);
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
        const html = postSummary(result.post_stats) + table(result.items, feed, Boolean(userId));
        if (events.dataset.rendered !== html || reset) {
          events.innerHTML = html;
          events.querySelectorAll('.journey-cell').forEach(cell => {
            const summary = cell.querySelector('summary');
            cell.title = (summary || cell).textContent;
          });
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
          const html = funnels(result.runs);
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
      if (button.hasAttribute('data-platform')) {
        platformFilter = button.dataset.platform;
        for (const item of root.querySelectorAll('[data-platform]')) item.setAttribute('aria-pressed', String(item === button));
        cursor = '';
        refresh(true);
      } else if (button.dataset.feed) {
        feed = button.dataset.feed;
        find('.journey-platforms').hidden = feed === 'site';
        platformFilter = '';
        for (const item of root.querySelectorAll('[data-platform]')) item.setAttribute('aria-pressed', String(!item.dataset.platform));
        for (const item of root.querySelectorAll('[data-feed]')) item.setAttribute('aria-pressed', String(item === button));
        cursor = '';
        refresh(true);
      } else if (button === first || button === more) {
        cursor = button === first ? '' : next;
        refresh(true);
      }
    };
    timer = setInterval(refresh, 30000);
    refresh(true);
  }

  const pageView = document.getElementById('board-journeys');
  const trigger = document.getElementById('board-journeys-open');
  trigger.addEventListener('click', () => location.assign('/admin/client-board/?view=journeys'));
  if (new URLSearchParams(location.search).get('view') === 'journeys') {
    document.getElementById('workspace').hidden = true;
    pageView.hidden = false;
    document.title = 'Переходы · CRM';
    mount(pageView.querySelector('[data-journeys]'));
  }
  return {mount};
})();
