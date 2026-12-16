const $ = id => document.getElementById(id);
const esc = value => String(value).replace(/[&<>"']/g, c => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
}[c]));
const formatted = value => esc(value).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
const paragraphs = value => value.trim().split(/\n\s*\n/).filter(Boolean);
let screens = [], illustrations = {}, current = 0;
function lessonParts(screen) {
  const body = screen.paragraphs.join('\n\n');
  const starts = [...body.matchAll(/^\d+\.\s+/gm)];
  return {
    lead: paragraphs(body.slice(0, starts[0]?.index ?? body.length)),
    items: starts.map((match, index) => paragraphs(body.slice(
      match.index + match[0].length, starts[index + 1]?.index ?? body.length
    )))
  };
}

function figure(key) {
  const shot = illustrations[key], a = shot.annotation;
  let targets = '', labels = '';
  for (const mark of a.marks) {
    if (mark.ellipse) {
      const [cx, cy, rx, ry] = mark.ellipse;
      const ellipse = `<ellipse cx="${cx}" cy="${cy}" rx="${rx}" ry="${ry}"`;
      targets += ellipse + ' class="annotation-target-halo"/>' + ellipse + ' class="annotation-target"/>';
      if (!mark.n) continue;
    }
    if (!mark.n) {
      const [[x,y],[tip,top]]=mark.leader;
      labels+=`<path class="annotation-leader" d="M ${x} ${y} L ${tip} ${top} m -5 ${mark.down?-5:5} l 5 ${mark.down?5:-5} l 5 ${mark.down?-5:5}"/>`;
      continue;
    }
    const [x, y, width, height, radius] = mark.target;
    const rect = `<rect x="${x}" y="${y}" width="${width}" height="${height}" rx="${radius}"`;
    if (!mark.ellipse) targets += rect + ' class="annotation-target-halo"/>' + rect + ' class="annotation-target"/>';
    labels += `<polyline class="annotation-leader" points="${mark.leader.map(p => p.join(',')).join(' ')}"/>` +
      `<circle class="annotation-badge" cx="${mark.badge[0]}" cy="${mark.badge[1]}" r="11"/>` +
      `<text class="annotation-badge-label" x="${mark.badge[0]}" y="${mark.badge[1]}">${mark.n}</text>`;
  }
  return `<figure class="shot" data-shot="${key}" style="width:${a.width}px"><div class="shot-plate" style="aspect-ratio:${a.width}/${a.height}">` +
    `<img src="${esc(shot.src)}" alt="${esc(shot.alt)}" width="${shot.width}" height="${shot.height}" ` +
    `style="position:absolute;left:${(a.imageX || 0) / a.width * 100}%;top:${a.offset / a.height * 100}%;width:${a.imageWidth / a.width * 100}%">` +
    (targets || labels ? `<svg aria-hidden="true" viewBox="0 0 ${a.width} ${a.height}">${targets}${labels}</svg>` : '') + '</div>' +
    (shot.caption ? `<figcaption>${esc(shot.caption)}</figcaption>` : '') + '</figure>';
}

function show(index, moveFocus = false) {
  current = Math.max(0, Math.min(screens.length - 1, index));
  const screen = screens[current], parts = lessonParts(screen);
  $('tutorial').dataset.scene = screen.scene;
  $('counter').textContent = `${current + 1} / ${screens.length}`;
  $('lesson-title').textContent = screen.title;
  $('lesson-lead').innerHTML = parts.lead.map(p => `<p>${formatted(p)}</p>`).join('');
  $('lesson-lead').hidden = !parts.lead.length;
  $('lesson-after').innerHTML=screen.after?`<p>${formatted(screen.after)}</p>`:'';
  $('lesson-after').hidden=!screen.after;
  $('screenshots').innerHTML = screen.shots.map(figure).join('');
  $('lesson-text').innerHTML = parts.items.map(item =>
    '<li>' + item.map(p => `<p>${formatted(p)}</p>`).join('') + '</li>'
  ).join('');
  for (const id of ['previous', 'previous-top']) $(id).disabled = current === 0;
  for (const id of ['next', 'next-top']) $(id).disabled = current === screens.length - 1;
  if (moveFocus) $('lesson-title').focus({preventScroll:true});
  window.scrollTo(0, 0);
}

for (const id of ['previous', 'previous-top']) $(id).onclick = () => show(current - 1, true);
for (const id of ['next', 'next-top']) $(id).onclick = () => show(current + 1, true);

let close;
try {
  if (window.parent !== window && typeof window.parent.ST?.closeModal === 'function') {
    close = () => window.parent.ST.closeModal();
  }
} catch { /* A public guide may also be embedded on another origin. */ }
if (close) {
  $('close-tutorial').hidden = false;
  $('close-tutorial').onclick = close;
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') { event.preventDefault(); close(); }
    if (event.key === 'Tab') {
      const buttons = [...document.querySelectorAll('button:not(:disabled):not([hidden])')];
      const first = buttons[0], last = buttons.at(-1);
      if (event.shiftKey && (document.activeElement === first || !buttons.includes(document.activeElement))) {
        event.preventDefault(); last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault(); first.focus();
      }
    }
  });
}

fetch('content.json?v=17').then(response => {
  if (!response.ok) throw new Error('tutorial unavailable');
  return response.json();
}).then(data => {
  screens = data.screens;
  illustrations = data.illustrations;
  $('tutorial-error').hidden = true;
  show(0);
}).catch(() => {
  $('tutorial-error').textContent = 'Не удалось загрузить справку. Обновите страницу.';
});
