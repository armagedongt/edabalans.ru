"use strict";

const $ = id => document.getElementById(id);
const endpoint = '/admin/api/post-order';
const labels = {
  channel: ['ТГ · Факт', 'ТГ · Желаемое', 'MAX · Желаемое'],
  bot: ['Входная группа', 'Первый этап', 'Второй этап']
};
const pinLists = [
  {icon:'list-checks', label:'Задание из закрепа', ids:[392,732,734,310,265,465,701]},
  {icon:'star', label:'Подборка в конце закрепа', ids:[769,546,518,354]}
];
const blank = {name:'',ref:'',extra:'',body:'',url:'',notes:[],number:0,sourceRef:''};
let state, original, cards, version, editing, drag;
let view = 'channel', mobile = 1, saving = false, pending = false, failed = false;
const undo = [], redo = [];
const editable = col => view === 'bot' || col > 0;
const meta = slot => cards[slot.id] || blank;
const header = document.querySelector('header');
new ResizeObserver(() => {
  document.documentElement.style.setProperty('--toolbar-height', header.offsetHeight + 'px');
}).observe(header);

function status(message, error = false) {
  $('status').textContent = message;
  $('status').classList.toggle('error', error);
}

async function load() {
  const response = await fetch(endpoint, {cache:'no-store'});
  if (!response.ok) throw new Error('Не удалось загрузить порядок постов');
  const data = await response.json();
  state = data.order;
  original = data.original;
  cards = data.cards;
  version = data.version;
  try {
    const history = JSON.parse(sessionStorage.getItem('post-order-history'));
    if (history?.version === version && history.order === JSON.stringify(state)) {
      undo.push(...history.undo);
      redo.push(...history.redo);
    }
  } catch {
    // The board also works with browser storage disabled.
  }
  status('Сохранено в админке');
  render();
}

async function save() {
  pending = true;
  if (saving || failed) return;
  saving = true;
  status('Сохраняю…');
  try {
    while (pending) {
      pending = false;
      const response = await fetch(endpoint, {
        method:'PUT', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({version, order:state})
      });
      if (!response.ok) throw new Error(response.status === 409
        ? 'Порядок изменился в другой вкладке. Скопируйте свой вариант перед обновлением.'
        : 'Не удалось сохранить. Скопируйте порядок и повторите загрузку.');
      version = (await response.json()).version;
    }
    try {
      sessionStorage.setItem('post-order-history', JSON.stringify({
        version, order:JSON.stringify(state), undo, redo
      }));
    } catch {
      // Keep undo available in memory if the browser blocks storage.
    }
    status('Сохранено в админке');
  } catch (error) {
    failed = true;
    status(error.message, true);
  } finally {
    saving = false;
  }
}
window.addEventListener('beforeunload', event => {
  if (saving || failed || pending) event.preventDefault();
});

function edit(action) {
  undo.push({view, rows:structuredClone(state[view])});
  if (undo.length > 60) undo.shift();
  redo.length = 0;
  action();
  render();
  save();
}
function restore(from, to) {
  const previous = from.pop();
  if (!previous) return;
  view = previous.view;
  to.push({view, rows:state[view]});
  state[view] = previous.rows;
  render();
  save();
}

function element(tag, cls = '', text = '') {
  const node = document.createElement(tag);
  node.className = cls;
  node.textContent = text;
  return node;
}
function button(text, label, action, cls = '') {
  const node = element('button', cls, text);
  node.type = 'button';
  node.title = label;
  node.setAttribute('aria-label', label);
  node.onclick = action;
  return node;
}

function openCard(col, index) {
  const slot = state[view][col][index];
  const card = meta(slot);
  editing = {col, index};
  $('heading').textContent = slot.name || 'Пустой блок';
  $('name').hidden = $('save').hidden = !editable(col);
  $('name').value = slot.name;
  $('body').textContent = card.outdated ? 'Предыдущая копия. Концовка изменена в Telegram.\n\n' + card.body
    : card.body || (card.url ? 'Откройте оригинал в Telegram.' : '');
  $('body').classList.toggle('long', $('body').textContent.length > 420);
  $('body').scrollTop = 0;
  $('source').hidden = !card.url;
  $('source').href = card.url || '#';
  $('source').textContent = card.url ? 'Telegram · №' + card.url.split('/').pop() + ' ↗' : '';
  const photo = $('photoSource') || element('a');
  photo.id = 'photoSource';
  photo.hidden = !card.photo;
  photo.href = card.photo || '#';
  photo.target = '_blank';
  photo.rel = 'noopener';
  photo.textContent = card.photo ? 'Фото №' + card.photo.split('/').pop() + ' ↗' : '';
  $('source').after(photo);
  const previous = view === 'channel' && col === 0 && card.previous;
  $('previousPost').hidden = !previous;
  $('previousPost').textContent = 'До переноса';
  $('previousPost').onclick = () => {
    const past = $('previousPost').textContent === 'До переноса';
    $('heading').textContent = past ? previous.pos + ' · ' + previous.name : slot.name;
    $('body').textContent = past ? previous.body || 'Текст не сохранён' : card.body;
    $('body').scrollTop = 0;
    $('previousPost').textContent = past ? 'Сейчас' : 'До переноса';
    $('copyPost').hidden = past || !card.body;
    $('source').hidden = past || !card.url;
  };
  $('copyPost').hidden = !card.body || card.outdated;
  $('copyPost').textContent = 'Копировать текст';
  $('detail').showModal();
}
function showNotes(slot) {
  $('notes-title').textContent = slot.name;
  $('noteList').replaceChildren(...meta(slot).notes.map(text => element('li', '', text)));
  $('notes').showModal();
}

function positions(rows, board, col) {
  const pin = rows.findIndex(slot => slot.pin);
  const excluded = slot => board === 'channel' && col === 2 &&
    ((!slot.name && !meta(slot).ref && !meta(slot).body) || [302,683].includes(meta(slot).number));
  let position = board === 'bot' ? state.bot.slice(0,col).reduce((sum, stage) => sum + stage.length, 0)
    : -rows.slice(0, Math.max(pin,0)).filter(slot => !excluded(slot)).length;
  return rows.map(slot => excluded(slot) ? null : position++);
}
function exportOrder() {
  const lines = [];
  for (const [board, title] of [['channel','Канал'],['bot','Бот']]) {
    state[board].forEach((rows, col) => {
      const points = positions(rows, board, col);
      lines.push('', title + ' · ' + labels[board][col] + ' · ' + points.filter(n => n !== null).length);
      rows.forEach((slot, index) => {
        const pos = points[index] === null ? (slot.name ? 'Вне выпуска' : 'Визуально')
          : points[index] > 0 ? '+' + points[index] : points[index];
        const card = meta(slot);
        const ref = [card.ref, card.extra, ...card.notes].filter(Boolean).join(' · ');
        lines.push(pos + ' | ' + (slot.name || 'Пустой блок') + (ref ? ' | ' + ref : ''));
      });
    });
  }
  return lines.join('\n').trim();
}

function move(from, index, to, pos, copy = false) {
  if (!editable(to)) return;
  const rows = state[view], item = rows[from][index];
  if (!item) return;
  const clone = !editable(from) || copy;
  if (item.pin && rows[to].some(slot => slot.pin) && (clone || from !== to)) return;
  if (!clone && from === to) {
    if (pos === index || pos === index + 1) return;
    if (pos > index) pos--;
  }
  edit(() => {
    if (!clone) rows[from].splice(index, 1);
    rows[to].splice(pos, 0, structuredClone(item));
  });
}
function clearMark() {
  document.querySelectorAll('.before,.after,.emptyTarget').forEach(e => e.classList.remove('before','after','emptyTarget'));
}
function pinMarker(group) {
  const mark = element('span', 'pin-marker ' + group.icon);
  mark.title = group.label;
  mark.setAttribute('role','img');
  mark.setAttribute('aria-label', group.label);
  mark.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><use href="#' + group.icon + '"/></svg>';
  return mark;
}
function pinGroup(slot) {
  if (slot.pin || !slot.name) return;
  const card = meta(slot);
  const source = card.sourceRef.match(/из №(\d+)/)?.[1] || card.url.match(/\/Fitness_Talks\/(\d+)$/i)?.[1] || card.number;
  return pinLists.find(group => group.ids.includes(Number(source)));
}
function orderMatches(rows, col) {
  const expected = original.channel[col];
  const end = expected.findIndex(slot => slot.pin) + 17;
  return rows.length >= end && expected.slice(0,end).every((slot,i) => rows[i].id === slot.id && rows[i].name === slot.name);
}
function makeRow(slot, col, index, number, line) {
  const card = meta(slot);
  const row = element('article', slot.pin ? 'pin' : !slot.name ? 'blank' : card.ref === 'Черновик' ? 'draft' : '');
  if (slot.name && card.approved?.[col] && (view === 'bot' || col !== 0 || slot.name === card.name)) {
    row.classList.add('approved');
    row.title = view === 'channel' && col === 0 ? 'Уже в основном канале' : 'Текст согласован';
  }
  row.dataset.index = index;
  row.style.setProperty('--line', line);
  const external = view === 'channel' && col > 0 && card.external && (card.approved?.[col] || slot.pin);
  const title = button(slot.name || (number === null ? 'Визуальный разделитель' : 'Пустой блок'),
    external ? 'Открыть редакцию в Telegram' : 'Открыть карточку', () => {
      if (external) window.open(card.url, '_blank', 'noopener');
      else openCard(col,index);
    }, 'title');
  title.append(element('small','',[card.ref,card.extra].filter(Boolean).join(' · ')));
  const actions = element('div','actions');
  const grip = button('⠿','Перетащить карточку', () => {}, 'grip');
  grip.onpointerdown = event => {
    if (event.pointerType !== 'touch' || !editable(col)) return;
    grip.setPointerCapture(event.pointerId);
    row.classList.add('dragging');
    let position = index;
    grip.onpointermove = moveEvent => {
      const current = document.elementFromPoint(moveEvent.clientX, moveEvent.clientY)?.closest('article');
      if (!current || current.parentElement !== row.parentElement) return;
      const bounds = current.getBoundingClientRect();
      position = Number(current.dataset.index) + Number(moveEvent.clientY > bounds.top + bounds.height / 2);
      clearMark();
      current.classList.add(position > Number(current.dataset.index) ? 'after' : 'before');
    };
    const finish = () => {
      grip.onpointermove = null;
      row.classList.remove('dragging');
      clearMark();
    };
    grip.onpointercancel = finish;
    grip.onpointerup = () => {
      finish();
      move(col,index,col,position);
    };
  };
  grip.draggable = true;
  grip.ondragstart = event => {
    drag = {col,index};
    event.dataTransfer.effectAllowed = editable(col) ? 'copyMove' : 'copy';
    event.dataTransfer.setData('text/plain',slot.name || 'Блок');
    row.classList.add('dragging');
  };
  grip.ondragend = () => {drag = null; row.classList.remove('dragging'); clearMark();};
  grip.onkeydown = event => {
    if (!editable(col) || !['ArrowUp','ArrowDown'].includes(event.key)) return;
    event.preventDefault();
    const next = index + (event.key === 'ArrowUp' ? -1 : 1);
    if (next < 0 || next >= state[view][col].length) return;
    move(col,index,col,next > index ? next + 1 : next);
    $('board').children[col].querySelector('[data-index="' + next + '"] .grip').focus();
  };
  actions.append(grip);
  const position = element('span','num',number === null ? '—' : number > 0 ? '+' + number : String(number));
  const group = view === 'channel' && pinGroup(slot);
  if (group) actions.append(pinMarker(group));
  if (card.notes.length) {
    const marker = button((card.review ? '✎ ' : '⋯ ') + card.notes.length,
      'Примечания · ' + card.notes.length, () => showNotes(slot), 'note-count');
    actions.append(marker);
  }
  if (external) actions.append(button('≡','Открыть карточку и текст',() => openCard(col,index),'details'));
  const column = state[view][col];
  actions.append(button('⧉','Копировать ниже',() => edit(() => {
    column.splice(index + 1,0,{...slot,pin:false});
  }),'copy'));
  row.append(position,title,button('×','Удалить карточку',() => edit(() => column.splice(index,1)),'delete'),actions);
  return row;
}

function render() {
  $('transferNote').hidden = view !== 'channel';
  $('botNote').hidden = view !== 'bot';
  $('pinLegend').replaceChildren();
  if (view === 'channel') for (const group of pinLists) {
    const item = element('span','legend-item');
    item.append(pinMarker(group), group.label);
    $('pinLegend').append(item);
  }
  $('hint').textContent = (view === 'channel' ? 'Сверху старые посты. Ноль — закреп. Из факта перетаскивается копия. ' :
    'Ноль — навигация. Напоминание одно, два варианта. При просмотре 25% или более и подписке пропускаем. ') +
    '⠿ — перетянуть. Ctrl — копия. ⧉ — копия ниже. × — убрать с доски. Цифра рядом с ⋯ или ✎ открывает примечания. Зелёный в факте — уже на месте, в плане — согласован.';
  $('undo').disabled = !undo.length;
  $('redo').disabled = !redo.length;
  document.querySelectorAll('[data-view]').forEach(tab => tab.setAttribute('aria-selected',String(tab.dataset.view === view)));
  $('board').replaceChildren();
  $('mobile').replaceChildren();
  const maxCards = state.channel[2];
  const japan = maxCards.findIndex(slot => meta(slot).number === 465);
  const maxZero = maxCards.findIndex(slot => slot.pin);
  const maxEnd = view === 'channel' && japan > maxZero ? japan - maxZero : null;
  state[view].forEach((rows,col) => {
    const points = positions(rows,view,col);
    const label = labels[view][col];
    const tab = button(label,label,() => {mobile = col; render();}, mobile === col ? 'active' : '');
    $('mobile').append(tab);
    const section = element('section',mobile === col ? 'show' : '');
    const head = element('div','head');
    head.append(element('h2','',label),element('span','count',points.filter(n => n !== null).length +
      ' · ' + (view === 'bot' ? ['Вход','До «12 действий»','Продолжение и резерв'][col] : col ? 'План' : 'Факт')));
    const list = element('div','list');
    const zero = Math.max(0,rows.findIndex(slot => slot.pin));
    const pad = view === 'bot' ? 0 : Math.max(...state[view].map(items => items.findIndex(slot => slot.pin))) - zero;
    const boundary = view === 'channel' && col !== 2 && rows.length > zero + 16;
    const release = maxEnd !== null && rows.length > zero + maxEnd;
    const lineFor = index => index + pad + 2 + Number(boundary && index > zero + 16) + Number(release && index > zero + maxEnd);
    section.style.setProperty('--rows',lineFor(rows.length));
    rows.forEach((slot,index) => {
      list.append(makeRow(slot,col,index,points[index],lineFor(index)));
      if (boundary && index === zero + 16) {
        const agreed = col === 1 && orderMatches(rows,col);
        const title = !col ? 'После +16' : agreed ? 'Порядок согласован до +16' : 'Порядок до +16 изменён';
        const line = element('div','order-boundary' + (col && !agreed ? ' changed' : ''),title);
        line.style.setProperty('--line',lineFor(index)+1);
        line.dataset.after = index;
        list.append(line);
      }
      if (release && col === 2 && index === japan) {
        const line = element('div','order-boundary release','MAX · Первый выпуск до «Почему японцы худые, а ты нет?» включительно');
        line.style.setProperty('--line',lineFor(index)+1+Number(index === zero+16));
        line.dataset.after = index;
        list.append(line);
      }
    });
    const position = event => {
      const divider = event.target.closest('.order-boundary');
      if (divider) return Number(divider.dataset.after)+1;
      const row = event.target.closest('article');
      if (!row) return rows.length;
      const box = row.getBoundingClientRect();
      return Number(row.dataset.index) + Number(event.clientY > box.top + box.height/2);
    };
    if (editable(col)) {
      section.ondragover = event => {
        if (!drag) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = !editable(drag.col) || event.ctrlKey ? 'copy' : 'move';
        clearMark();
        const pos = position(event);
        if (!rows.length) list.classList.add('emptyTarget');
        else if (pos === rows.length) list.lastElementChild.classList.add('after');
        else list.querySelector('[data-index="' + pos + '"]').classList.add('before');
      };
      section.ondrop = event => {
        if (!drag) return;
        event.preventDefault();
        clearMark();
        const {col:from,index} = drag;
        drag = null;
        move(from,index,col,position(event),event.ctrlKey);
      };
    }
    section.append(head,list);
    if (editable(col)) {
      const add = button('＋ Пустой блок','Добавить блок в конец',() => edit(() =>
        rows.push({id:'blank',name:'',pin:false})),'add');
      add.style.setProperty('--line',lineFor(rows.length));
      section.append(add);
    }
    $('board').append(section);
  });
}
$('help').onclick = () => $('guide').showModal();
$('undo').onclick = () => restore(undo,redo);
$('redo').onclick = () => restore(redo,undo);
$('reset').onclick = () => {
  if (state && confirm('Вернуть все три колонки к исходному порядку?')) {
    edit(() => {state[view] = structuredClone(original[view]);});
  }
};
$('export').onclick = async () => {
  if (!state) return;
  const order = exportOrder();
  try {
    await navigator.clipboard.writeText(order);
    if (!failed && !saving) status('Обе воронки скопированы');
  } catch {
    $('exportText').value = order;
    $('exportDialog').showModal();
    $('exportText').select();
  }
};
for (const name of ['reset','export']) $(name + 'Mobile').onclick = () => {
  $('guide').close();
  $(name).click();
};
$('form').onsubmit = event => {
  event.preventDefault();
  const {col,index} = editing;
  if (editable(col)) edit(() => {state[view][col][index].name = $('name').value.trim();});
  $('detail').close();
};
$('copyPost').onclick = async () => {
  try {
    await navigator.clipboard.writeText($('body').textContent);
    $('copyPost').textContent = 'Скопировано';
  } catch {
    const range = document.createRange();
    range.selectNodeContents($('body'));
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    $('copyPost').textContent = 'Нажмите Ctrl+C';
  }
};
$('close').onclick = () => $('detail').close();
$('closeExport').onclick = () => $('exportDialog').close();
document.querySelectorAll('[data-close]').forEach(btn => btn.onclick = () => btn.closest('dialog').close());
document.querySelectorAll('[data-view]').forEach(tab => tab.onclick = () => {
  if (!state) return;
  view = tab.dataset.view;
  mobile = view === 'bot' ? 0 : 1;
  render();
  window.scrollTo(0,0);
});
document.addEventListener('keydown',event => {
  if (document.querySelector('dialog[open]') || !(event.ctrlKey || event.metaKey) || event.altKey || event.isComposing) return;
  if (event.code !== 'KeyZ' && event.code !== 'KeyY') return;
  event.preventDefault();
  $(event.code === 'KeyY' || event.shiftKey ? 'redo' : 'undo').click();
});
load().catch(error => status(error.message, true));
