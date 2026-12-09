const days = document.querySelector('#days'), dialog = document.querySelector('#editor'), status = document.querySelector('#status');
const noteDialog = document.querySelector('#note-editor'), noteForm = document.querySelector('#note-form'), noteText = document.querySelector('#note-text');
let data = [], past = false, editingDate = null;
const drafts = new Map();
const mobile = () => matchMedia('(pointer:coarse)').matches;
const today = () => new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
const label = key => new Intl.DateTimeFormat('ru',{day:'2-digit',month:'2-digit',weekday:'short',timeZone:'Europe/Moscow'}).format(new Date(key+'T12:00:00Z'));
function el(tag,text,cls) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function isFree(day) {
  return /^выходной(?:$|[\s·.,])/iu.test(day.text.trim()) ||
    day.schedule.some(item=>/^выходной$/iu.test((item.title || '').trim()));
}
function fieldText(day,text) {
  return isFree(day) ? text.replace(/^выходной[^\S\r\n]*(?:\r?\n|$)/iu,'').trimStart() : text;
}
function saveText(day,text) {
  const scheduledFree = day.schedule.some(item=>/^выходной$/iu.test((item.title || '').trim()));
  return !scheduledFree && /^выходной[^\S\r\n]*(?:\r?\n|$)/iu.test(day.text) ? 'Выходной'+(text?'\n\n'+text:'') : text;
}
function fieldMaxLength(day) {
  const prefix = saveText(day,'');
  return 2000-(prefix?prefix.length+2:0);
}
function draftFor(key) {
  if (!drafts.has(key)) {
    const day = data.find(day=>day.date===key);
    const text = day ? fieldText(day,day.text) : '';
    drafts.set(key,{text,saved:text,version:day?.textVersion ?? null,commented:!!day?.comments?.length,id:null,pending:false});
  }
  return drafts.get(key);
}
function changeDraft(draft,text) {
  if (draft.text!==text) draft.id = null;
  draft.text = text; status.textContent = '';
}
function commentField(day) {
  const draft = draftFor(day.date);
  if (mobile()) {
    const cell = el('button',draft.saved,'note-cell'+(draft.commented?' has-comment':'')); cell.type = 'button';
    cell.setAttribute('aria-label','Расписание и примечание · '+label(day.date));
    cell.onclick = () => openNote(day.date);
    return cell;
  }
  const form = el('form',null,'inline-note'), input = el('textarea'), save = el('button','Сохранить');
  input.rows = 1; input.maxLength = fieldMaxLength(day); input.value = draft.text;
  input.classList.toggle('has-comment',draft.commented);
  input.setAttribute('aria-label','Расписание и примечание · '+label(day.date));
  input.disabled = save.disabled = draft.pending;
  save.type = 'submit'; save.hidden = draft.text===draft.saved;
  function fit() {input.style.height='auto'; input.style.height=Math.max(36,input.scrollHeight+2)+'px';}
  input.onfocus = fit;
  input.oninput = () => {changeDraft(draft,input.value); save.hidden=draft.text===draft.saved; fit();};
  form.onsubmit = event => {event.preventDefault(); saveNote(day.date,form);};
  form.append(input,save);
  requestAnimationFrame(()=>{if(input.isConnected) fit();});
  return form;
}
function createDay(day) {
  const row = el('div',null,'day'); row.dataset.date = day.date;
  const weekend = [0,6].includes(new Date(day.date+'T12:00Z').getUTCDay());
  const date = el('div',null,'date '+day.phase);
  date.append(el('span',day.date.slice(8)+'.'+day.date.slice(5,7)),
    el('small',new Intl.DateTimeFormat('ru',{weekday:'short',timeZone:'Europe/Moscow'}).format(new Date(day.date+'T12:00Z')),'weekday'+(weekend?' weekend':'')));
  date.setAttribute('aria-label',label(day.date)+(day.phase==='period'?' · метка цикла':day.phase==='ovulation'?' · метка овуляции':''));
  const content = el('div',null,'day-content'), events = el('div',null,'events');
  if (!day.meetings.length && isFree(day)) events.append(el('span','Свободно','free-day'));
  if (day.meetings.length) {
    const times = [...new Set(day.meetings.map(meeting=>meeting.time).filter(Boolean))];
    const button = el('button','Наша встреча'+(times.length?' · '+times.join(', '):''),'meeting');
    button.onclick = () => openMeetings(day); events.append(button);
  }
  if (events.childElementCount) {content.classList.add('with-tags'); content.append(events);}
  content.append(commentField(day)); row.append(date,content); return row;
}
function render() {
  days.replaceChildren(...data.filter(day=>past || day.date>=today()).map(createDay));
}
function refreshRow(key) {
  const day = data.find(item=>item.date===key);
  if (day) days.querySelector('[data-date="'+key+'"]')?.replaceWith(createDay(day));
}
function openMeetings(day) {
  document.querySelector('#date-title').textContent=label(day.date);
  const meetings=document.querySelector('#meetings'); meetings.replaceChildren();
  meetings.append(el('h3','Наша встреча'));
  const shown = new Set();
  for (const meeting of day.meetings) {
    const text = [meeting.time,meeting.comment].filter(Boolean).join(' · ');
    if (text && !shown.has(text)) {meetings.append(el('p',text)); shown.add(text);}
  }
  dialog.showModal();
}
function openNote(key) {
  editingDate=key;
  document.querySelector('#note-title').textContent=label(key);
  document.querySelector('#note-error').textContent='';
  noteText.value=draftFor(key).text;
  noteText.maxLength=fieldMaxLength(data.find(day=>day.date===key));
  noteText.classList.toggle('has-comment',draftFor(key).commented);
  noteDialog.showModal(); noteText.focus();
}
function cancelNote() {
  if (editingDate && draftFor(editingDate).pending) return;
  if (editingDate) {const draft=draftFor(editingDate); draft.text=draft.saved; draft.id=null;}
  const key=editingDate; noteDialog.close(); editingDate=null; if(key) refreshRow(key);
}
async function saveNote(key,form) {
  const draft=draftFor(key), note=draft.text.trim();
  if (draft.pending) return;
  if (note===draft.saved) {draft.text=draft.saved; if(noteDialog.open) {noteDialog.close(); editingDate=null;} refreshRow(key); return;}
  draft.pending=true; draft.id=draft.id || crypto.randomUUID().replaceAll('-','');
  const errorOutput=noteDialog.open?document.querySelector('#note-error'):status;
  errorOutput.textContent='';
  for (const control of form.querySelectorAll('textarea,button')) control.disabled=true;
  try {
    const response=await fetch('api/comments',{method:'POST',headers:{'Content-Type':'application/json','X-Sonya-Request':'1'},body:JSON.stringify({id:draft.id,date:key,note:saveText(data.find(day=>day.date===key),note),expectedVersion:draft.version,fullText:true})});
    const result=await response.json().catch(()=>null);
    if (!response.ok || !result) throw Error(typeof result?.detail==='string'?result.detail:'Не удалось сохранить примечание');
    Object.assign(data.find(day=>day.date===key),{text:result.note,textVersion:result.version});
    draft.saved=draft.text=fieldText(data.find(day=>day.date===key),result.note);
    draft.version=result.version; draft.id=null; draft.commented=true;
    status.textContent='Сохранено';
    if (noteDialog.open && editingDate===key) {noteDialog.close(); editingDate=null;}
  } catch(error) {errorOutput.textContent=error.message;}
  finally {
    draft.pending=false;
    for (const control of form.querySelectorAll('textarea,button')) control.disabled=false;
    refreshRow(key);
  }
}
noteForm.onsubmit=event=>{event.preventDefault(); const draft=draftFor(editingDate); changeDraft(draft,noteText.value); saveNote(editingDate,noteForm);};
document.querySelector('#note-cancel').onclick=cancelNote;
noteDialog.addEventListener('cancel',event=>{if(editingDate && draftFor(editingDate).pending) event.preventDefault();else cancelNote();});
document.querySelector('#past').onclick=()=>{past=!past; document.querySelector('#past').textContent=past?'Скрыть прошедшее':'Прошедшее'; render();};
document.querySelector('#close').onclick=()=>dialog.close();
for (const modal of [dialog,noteDialog]) modal.addEventListener('click',event=>{
  if (event.target!==modal) return;
  const bounds=modal.getBoundingClientRect();
  if (event.clientX<bounds.left || event.clientX>bounds.right ||
      event.clientY<bounds.top || event.clientY>bounds.bottom) {
    if (modal===noteDialog) cancelNote(); else modal.close();
  }
});
fetch('api/state').then(async response=>{if(!response.ok)throw Error('Не удалось загрузить календарь'); data=(await response.json()).days; render();}).catch(error=>{status.textContent=error.message;});
