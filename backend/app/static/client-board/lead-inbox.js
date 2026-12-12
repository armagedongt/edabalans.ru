(() => {
  'use strict';

  const endpoint = '/admin/client-board/api/lead-inbox';
  const placeholder = '<details class="notification-block board-lead-inbox" data-lead-inbox><summary>Входящие лидов</summary>' +
    '<p class="muted" data-inbox-status role="status"></p><div data-inbox-list></div><div data-inbox-more></div></details>';

  function button(label, action) {
    const element = document.createElement('button');
    element.className = 'control';
    element.type = 'button';
    element.textContent = label;
    element.addEventListener('click', action);
    return element;
  }

  function mount(container, openCard) {
    const panel = container.querySelector('[data-lead-inbox]');
    if (!panel) return;
    const status = panel.querySelector('[data-inbox-status]');
    const list = panel.querySelector('[data-inbox-list]');
    const controls = panel.querySelector('[data-inbox-more]');
    const channel = {telegram: 'Telegram', max: 'MAX'};
    let loading = false;
    let loaded = false;

    function renderRow(entry) {
      const wrapper = document.createElement('div');
      wrapper.className = 'item';
      wrapper.innerHTML = '<div><b></b><p class="muted"></p><p class="note-text"></p></div><div class="task-actions"></div>';
      wrapper.querySelector('b').textContent = entry.name || 'Имя не указано';
      wrapper.querySelector('.muted').textContent = [channel[entry.platform], stamp(entry.received_at)].filter(Boolean).join(' · ');
      wrapper.querySelector('.note-text').textContent = entry.preview;
      const actions = wrapper.querySelector('.task-actions');
      const card = document.createElement('a');
      card.className = 'control';
      card.href = '/admin/client-board/?' + new URLSearchParams({filter: 'leads', user: entry.user_id});
      card.textContent = 'Карточка';
      if (openCard) card.addEventListener('click', event => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        openCard(entry.user_id);
      });
      const mark = button('Отметить обработанным', async () => {
        mark.disabled = true;
        try {
          const response = await fetch(endpoint + '/' + encodeURIComponent(entry.id) + '/handled', {
            method: 'POST', headers: {'X-Client-Board-Request': '1'},
          });
          if (!response.ok) throw Error(response.status === 404 ? 'Сообщение больше не в очереди. Обновите список.' : 'Не удалось сохранить отметку');
          wrapper.remove();
          status.textContent = list.childElementCount || controls.childElementCount
            ? 'Отмечено обработанным' : 'Необработанных сообщений больше нет';
        } catch (error) {
          status.textContent = error.message;
        } finally {
          mark.disabled = false;
        }
      });
      actions.append(mark, card);
      return wrapper;
    }

    async function load(cursor) {
      if (loading) return;
      loading = true;
      controls.replaceChildren();
      status.textContent = 'Загружаю входящие…';
      try {
        const query = cursor ? '?' + new URLSearchParams(cursor) : '';
        const response = await fetch(endpoint + query, {cache: 'no-store'});
        if (!response.ok) throw Error('Не удалось загрузить входящие');
        const {rows, next} = await response.json();
        if (!panel.isConnected) return;
        loaded = true;
        list.append(...rows.map(renderRow));
        if (next) controls.append(button('Показать ещё', () => load(next)));
        status.textContent = list.childElementCount ? '' :
          next ? 'На этой странице все сообщения обработаны' : 'Необработанных сообщений нет';
      } catch (error) {
        if (!panel.isConnected) return;
        status.textContent = error.message;
        controls.append(button('Повторить', () => load(cursor)));
      } finally {
        loading = false;
      }
    }

    panel.addEventListener('toggle', () => {
      if (panel.open && !loaded) load();
    });
  }

  window.BoardLeadInbox = {placeholder, mount};
})();
