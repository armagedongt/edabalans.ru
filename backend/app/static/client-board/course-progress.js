(() => {
  'use strict';

  let request;
  const courseCodes = new Set(['calories', 'recipes', 'ACCESS_CALORIES', 'ACCESS_CALORIES_LEGACY', 'ACCESS_RECIPES']);
  const date = new Intl.DateTimeFormat('ru-RU', {
    dateStyle: 'medium', timeStyle: 'short', timeZone: 'Europe/Moscow',
  });

  function reset() {
    request?.controller.abort();
    request = null;
  }

  async function fetchCourses(id, signal) {
    const response = await fetch('/admin/client-board/api/' + encodeURIComponent(id) + '/course-progress', {cache: 'no-store', signal});
    if (response.status === 401) {
      location.assign('/admin?' + new URLSearchParams({next: location.pathname + location.search}));
    }
    if (!response.ok) throw Error('Не удалось загрузить прогресс курсов');
    const data = await response.json();
    if (data.user_id !== id || !Array.isArray(data.courses)) throw Error('Не удалось загрузить прогресс курсов');
    return data.courses;
  }

  function format(value) {
    return date.format(new Date(value));
  }

  function stepView(course, stage) {
    const facts = [];
    if (stage.opened_at) facts.push('Открыт ' + format(stage.opened_at));
    if (stage.completed_at) facts.push('Завершён ' + format(stage.completed_at));
    if (stage.last_marked_at) facts.push('Последняя отметка ' + format(stage.last_marked_at));
    const materials = stage.items.map(material => item(material.title,
      material.marked_at ? 'Отметка ' + format(material.marked_at) : '',
      chip(material.marked_at ? 'Пройден' : 'Без отметки', material.marked_at ? 'green' : 'neutral'))).join('');
    return {number: stage.number, title: course.unit + ' ' + stage.number + ' · ' + stage.title,
      state: stage.state, facts, materials};
  }

  async function mount(pane, id, previous) {
    const host = document.createElement('div');
    host.innerHTML = '<p class="muted" role="status">Загружаю прогресс курсов…</p>';
    pane.append(host);
    if (request?.id !== id || Date.now() >= request.validUntil) {
      reset();
      const controller = new AbortController();
      request = {id, controller, validUntil: Date.now() + 45000, promise: fetchCourses(id, controller.signal)};
    }
    const current = request;
    try {
      const courses = await current.promise;
      if (!host.isConnected || current.controller.signal.aborted) return;
      host.innerHTML = courses.map(course => course.unavailable
        ? section('Прогресс курса', '<p class="muted">Опубликованная программа пока недоступна</p>')
        : section(escapeHTML(course.title), progressStrip(
          'course-' + course.code, course.title, course.steps.map(stage => stepView(course, stage)),
        ))).join('');
      if (courses.length) bindProgressStrips(host, previous);
      else host.remove();
    } catch (error) {
      if (!host.isConnected || current.controller.signal.aborted) return;
      if (request === current) request = null;
      host.innerHTML = '<p class="muted" role="alert">' + escapeHTML(error.message) +
        '</p><button class="control" type="button">Повторить</button>';
      host.querySelector('button').addEventListener('click', () => {
        host.remove();
        mount(pane, id, previous);
      });
    }
  }

  window.BoardCourseProgress = {mount, reset, handles: code => courseCodes.has(code)};
})();
