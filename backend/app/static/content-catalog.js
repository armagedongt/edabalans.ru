(() => {
  "use strict";
  let PAGE_SIZE = 20;
  const editorialBase = "/admin/api/content/editorial";
  let collections = [], selectedCollection = null, groupEditorial = null;
  const noteDrafts=new Map();

  const state = { mode: "catalog", offset: 0, page: null, selectedKey: null, group: null, itemId: null, dirty: false, saving: false, candidateSelection: new Set(), candidateSelectionKey: null };
  const el = (id) => document.getElementById(id);
  const list = el("group-list"), editor = el("editor"), empty = el("empty");
  const groupControls = el("group-controls");
  const pageSize = el("page-size");
  let selectionRequest = 0, selectionPending = false, displayedMode = null, displayedKey = null;
  function setSelectionBusy(busy) {
    selectionPending = busy;
    for (const block of [editor, groupControls]) { block.inert = busy; block.setAttribute("aria-busy", String(busy)); }
  }

  async function api(url, options = {}) {
    const response = await fetch(url, { credentials: "same-origin", ...options });
    if (response.status === 401) { location.href = `/admin?next=${encodeURIComponent(location.pathname)}`; throw new Error("Нужен вход"); }
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.detail || `Ошибка ${response.status}`);
    return payload;
  }
  function text(value) { return value == null ? "" : String(value); }
  function setStatus(message, error = false) { el("save-state").textContent = message; el("save-state").classList.toggle("error", error); }
  function markDirty() { state.dirty = true; el("save").disabled = false; setStatus("Есть несохранённые изменения"); }
  function canLeave() { return !state.saving && (!state.dirty || confirm("Изменения не сохранены. Перейти без сохранения?")); }
  function queryString() {
    const params = new URLSearchParams({ offset: state.offset, limit: PAGE_SIZE });
    const values = { q: el("search").value.trim(), source: el("source").value, shape: el("shape").value, purpose: el("purpose").value, editorial_status: el("editorial-status").value, collection_id: state.mode === "collections" ? selectedCollection : null };
    Object.entries(values).forEach(([key, value]) => { if (value) params.set(key, value); });
    return params;
  }
  function itemLabel(item, index) { return `${index + 1}. ${item.source_label}${item.variant_label ? " · " + item.variant_label : ""}${item.editorial_status === "removed" ? " · В архиве" : ""}`; }
  function groupCard(group) {
    const button = document.createElement("button"); button.type = "button"; button.className = "group-card";
    button.classList.toggle("active", group.key === state.selectedKey);
    const title = document.createElement("h2"); title.textContent = group.title;
    const snippet = document.createElement("p"); snippet.textContent = group.snippet || "";
    const meta = document.createElement("div"); meta.className = "group-meta";
    [...(group.sources || []), group.is_family ? `${group.manifestations} версии` : "единичный"].forEach((value) => { const span = document.createElement("span"); span.textContent = value; meta.append(span); });
    button.append(title, snippet, meta); button.onclick = async () => {
      try {
        await selectGroup(group.key);
        if(state.selectedKey===group.key && !selectionPending && !editor.hidden && matchMedia("(max-width:950px)").matches)editor.scrollIntoView({block:"start"});
      } catch(error){fail(error);}
    }; return button;
  }
  function candidateCard(group) {
    const first = group.items[0] || {};
    return groupCard({ key: group.id, title: first.title || "Возможная семья", snippet: first.text || "", sources: [...new Set(group.items.map((item) => item.source_label))], is_family: true, manifestations: group.items.length });
  }
  async function loadSummary() {
    const value = await api("/admin/api/content/authoring/summary");
    el("summary").textContent = `${value.manifestations} материалов · ${value.families} семей · ${value.candidate_groups} кандидатов`;
  }
  let listRequest = 0, appliedQuery = null;
  async function loadPage(append = false, preserveEditor = false) {
    const request = ++listRequest;
    const previousCount=preserveEditor?state.page?.groups.length||0:0,previousScroll=list.scrollTop;
    if (!append) { state.offset = 0; if(!preserveEditor){++selectionRequest;setSelectionBusy(true);} }
    else state.offset = state.page.groups.length;
    el("load-more").disabled = true;
    const status = el("deferred-only").checked ? "deferred" : "pending";
    if(!append&&!preserveEditor) appliedQuery=state.mode === "candidates" ? new URLSearchParams({status}) : queryString();
    const params=new URLSearchParams(appliedQuery);params.set("offset",state.offset);params.set("limit",PAGE_SIZE);
    const url = `/admin/api/content/authoring/${state.mode === "candidates" ? "candidates" : "groups"}?${params}`;
    const page = state.mode === "collections" && !selectedCollection ? {total:0,groups:[]} : await api(url);
    if (request !== listRequest) return;
    if(preserveEditor){
      while(page.groups.length<previousCount&&page.groups.length<page.total){
        params.set("offset",page.groups.length);params.set("limit",Math.min(PAGE_SIZE,previousCount-page.groups.length));
        const more=await api(`/admin/api/content/authoring/${state.mode==="candidates"?"candidates":"groups"}?${params}`);
        if(request!==listRequest)return;
        if(!more.groups.length)break;
        page.groups.push(...more.groups);page.total=more.total;
      }
    }
    state.page = append ? {...page, groups:[...state.page.groups,...page.groups]} : page;
    const pageGroups = state.page.groups || [];
    const cards = (append ? page.groups : pageGroups).map(state.mode === "candidates" ? candidateCard : groupCard);
    if (append) list.append(...cards); else list.replaceChildren(...cards);
    if(preserveEditor)list.scrollTop=previousScroll;
    el("page-label").textContent = `${pageGroups.length} из ${state.page.total}`;
    el("load-more").hidden = pageGroups.length >= state.page.total;
    el("load-more").disabled = false;
    el("load-more").textContent = `Ещё ${Math.min(PAGE_SIZE, Math.max(0,state.page.total-pageGroups.length))} материалов`;
    if (!pageGroups.length) {
      if(preserveEditor&&state.group)return;
      setSelectionBusy(false);state.selectedKey=null;state.group=null;groupEditorial=null;editor.hidden=true;groupControls.hidden=true;el("metadata-section").hidden=true;empty.hidden=false;empty.textContent="Ничего не найдено";return;
    }
    if (!append&&!preserveEditor) {
      const keys=pageGroups.map(row=>state.mode==="candidates"?row.id:row.key);
      const nextKey=keys.includes(state.selectedKey)?state.selectedKey:keys[0];
      await selectGroup(nextKey,false);
    }
    renderListSelection();
  }
  el("load-more").onclick=()=>loadPage(true).catch(error=>{el("load-more").disabled=false;setStatus(error.message,true)});
  function renderListSelection() { list.querySelectorAll(".group-card").forEach((button, index) => { const row = state.page.groups[index]; const active = (state.mode === "candidates" ? row.id : row.key) === state.selectedKey; button.classList.toggle("active", active); if (active) button.setAttribute("aria-current", "true"); else button.removeAttribute("aria-current"); }); }
  async function selectGroup(key, check = true) {
    if (check && !canLeave()) return;
    if (check && !selectionPending && key===state.selectedKey && state.group) return;
    const request=++selectionRequest, mode=state.mode;
    setSelectionBusy(true);
    if (editor.hidden) { empty.hidden=false; empty.textContent="Открываю материал…"; }
    else setStatus("Открываю материал…");
    try {
      const group=mode==="candidates"
        ? state.page.groups.find(row=>row.id===key)
        : await api(`/admin/api/content/authoring/groups/${encodeURIComponent(key)}`);
      if(request!==selectionRequest||mode!==state.mode)return;
      if(!group?.items?.length)throw new Error("Материал недоступен");
      const preferredStatus=mode==="catalog"?el("editorial-status").value:"active";
      const item=group.items.find(row=>preferredStatus!=="all"&&row.editorial_status===preferredStatus)
        ||group.items.find(row=>row.editorial_status==="active")||group.items[0];
      const groupKey=mode==="candidates"?item.effective_group_key:key;
      // Keep the entire previous editor mounted until both content and its controls are ready.
      const [sets,metadata]=await Promise.all([
        api(`${editorialBase}/collections`),
        api(`${editorialBase}/group/${encodeURIComponent(groupKey)}`),
      ]);
      if(request!==selectionRequest||mode!==state.mode)return;
      state.selectedKey=key;state.group=group;state.itemId=item.id;displayedMode=mode;displayedKey=key;
      collections=sets;groupEditorial=metadata;el("tag-target").value="family";
      if(mode==="candidates"&&state.candidateSelectionKey!==key){
        state.candidateSelectionKey=key;state.candidateSelection=new Set(group.items.map(row=>row.id));
      }
      renderEditor();renderListSelection();
    } catch(error) {
      if(request===selectionRequest){
        if(editor.hidden||displayedMode!==mode)throw error;
        state.selectedKey=displayedKey;renderListSelection();
        setStatus(`Не удалось открыть материал: ${error.message}`,true);
      }
    } finally { if(request===selectionRequest)setSelectionBusy(false); }
  }
  function topLink(label, href) { const a = document.createElement("a"); a.href = href; a.target = "_blank"; a.rel = "noopener"; a.textContent = label; return a; }
  function renderEditor() {
    const items = state.group?.items || [], item = items.find((row) => row.id === state.itemId) || items[0];
    if (!item) { editor.hidden = true; empty.hidden = false; return; }
    state.itemId = item.id; editor.hidden = false; groupControls.hidden = false; empty.hidden = true; state.dirty = false;
    el("group-title").textContent=`Версии (${items.length})`;
    el("metadata-section").hidden=false;
    const top = el("top-links"); top.replaceChildren();
    if (/^https?:\/\//.test(item.canonical_url || "")) top.append(topLink("Открыть оригинал ↗", item.canonical_url));
    (item.media || []).forEach((media, index) => {
      const href = media.source_url || media.preview_url;
      if (href) top.append(topLink(`Медиа ${index + 1} ↗`, href));
      else { const span = document.createElement("span"); const locator = media.metadata?.source_locator; span.textContent = locator ? `Медиа ${index + 1}: ${locator}` : `Медиа ${index + 1}: привязка сохранена`; top.append(span); }
    });

    renderVersionTabs();
    el("variant").value = item.variant_label || "";
    el("text").value = editorText(item);
    updateArchiveState(item);
    renderVersionNotes(item);
    el("save").disabled = true; setStatus("Изменений нет");
    const metadata = el("metadata"); metadata.innerHTML = "";
    const grid = document.createElement("div"); grid.className = "metadata-grid";
    const rows = [["Источник", item.source_label], ["ID", item.external_id], ["Редакция", item.revision], ["Назначение", item.purpose], ["Продажа", item.sales_level], ["Темы", (item.topics || []).join(", ") || "—"], ["Смыслы", (item.meanings || []).join(", ") || "—"], ["Функция", item.primary_function || "—"], ["Ключ каталога", item.catalog_key]];
    rows.forEach(([label, value]) => { const span = document.createElement("span"); span.textContent = label; const bold = document.createElement("b"); bold.textContent = text(value); grid.append(span, bold); }); metadata.append(grid);
    renderCandidatePanel(); renderEditorial();
  }
  function firstParagraph(text) { return text.trim().split(/\n[\t ]*\n/,1)[0].replace(/\s*\n\s*/g," ").trim(); }
  function editorText(item) {
    const body=item.text||"",title=(item.title||"").trim();
    if(!title||firstParagraph(body)===title)return body;
    return title+(body?"\n\n"+body:"");
  }
  function updateArchiveState(item) {
    const archived=item.editorial_status==="removed";
    el("removed-note").hidden=!archived;

  }
  function renderVersionTabs() {
    const tabs=el("version-tabs");tabs.replaceChildren();
    for(const [index,row] of state.group.items.entries()){
      const chip=document.createElement("span");chip.className="version-chip";chip.classList.toggle("active",row.id===state.itemId);chip.classList.toggle("removed",row.editorial_status==="removed");
      const button=document.createElement("button");button.type="button";button.className="version-select";button.setAttribute("aria-pressed",String(row.id===state.itemId));button.textContent=itemLabel(row,index);button.onclick=()=>{if(row.id!==state.itemId&&canLeave()){state.itemId=row.id;const nextKey=state.mode==="candidates"?row.effective_group_key:state.selectedKey;if(groupEditorial?.group_key!==nextKey){groupEditorial=null;el("tag-target").value="family";}renderEditor();if(!groupEditorial)loadEditorial(state.selectedKey).catch(error=>setStatus(error.message,true));}};
      const archive=document.createElement("button");archive.type="button";archive.className="version-archive";const archived=row.editorial_status==="removed";archive.textContent=archived?"↶":"×";archive.title=archived?"Вернуть в рабочий список":"Скрыть версию из рабочего списка";archive.setAttribute("aria-label",`${archive.title}: версия ${index+1}`);archive.onclick=()=>archiveVersion(row.id);
      const main=groupEditorial?.preferences.find(p=>p.destination==="default");
      if(main?.item_id===row.id){chip.classList.add("is-primary");const mark=document.createElement("span");mark.className="primary-mark";mark.textContent="✓";mark.title="Основная версия";chip.append(mark);}
      const bot=groupEditorial?.preferences.find(p=>p.destination==="bot");
      if(bot?.item_id===row.id){const mark=document.createElement("span");mark.className="bot-mark";mark.textContent="Бот";mark.title="Версия для бота";chip.append(mark);}
      chip.append(button,archive);tabs.append(chip);
    }
  }
  async function archiveVersion(id) {
    if(state.saving)return;
    if(state.dirty&&state.itemId===id){setStatus("Сначала сохраните текст этой версии",true);return;}
    const group=state.group,row=group.items.find(item=>item.id===id);
    if(!row)return;
    const desired=row.editorial_status==="removed"?"active":"removed";
    state.saving=true;
    try {
      const updated=await api(`/admin/api/content/authoring/items/${encodeURIComponent(id)}`,{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({expected_revision:row.revision,title:row.title,text:row.text||"",variant_label:row.variant_label||"",editorial_status:desired})});
      if(state.group!==group)return;
      group.items[group.items.findIndex(item=>item.id===id)]={...updated,effective_group_key:row.effective_group_key};
      renderVersionTabs();if(state.itemId===id)updateArchiveState(updated);
      setStatus(desired==="removed"?"Версия в архиве":"Версия возвращена");
      await loadSummary();
      if(state.selectedKey&&state.mode!=="candidates")await loadPage(false,true);
      if(!state.dirty)await loadEditorial(state.selectedKey);
    } catch(error){setStatus(`Не сохранено: ${error.message}`,true);} finally{state.saving=false;}
  }
  function renderVersionNotes(item) {
    const note=groupEditorial?.item_notes?.find(row=>row.item_id===item.id)?.note||"";
    el("version-comment").value=noteDrafts.get(item.id)??note;
    el("version-comment").disabled=!groupEditorial;el("save-note").disabled=!groupEditorial;
  }
  el("version-comment").addEventListener("input",()=>noteDrafts.set(currentItem().id,el("version-comment").value));
  el("save-note").onclick=async()=>{
    const item=currentItem(),key=state.selectedKey,note=el("version-comment").value;
    if(!groupEditorial)return;
    el("save-note").disabled=true;
    try {
      await api(`${editorialBase}/items/${encodeURIComponent(item.id)}/note`,{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({note})});
      if(noteDrafts.get(item.id)===note)noteDrafts.delete(item.id);
      if(state.selectedKey===key){await loadEditorial(key);setStatus("Комментарий сохранён");}
    } catch(error){setStatus(error.message,true);}
    finally{el("save-note").disabled=!groupEditorial;}
  };
  function renderCandidatePanel() {
    const panel = el("candidate-panel"); panel.hidden = state.mode !== "candidates"; if (panel.hidden) return;el("defer-candidate").textContent=el("deferred-only").checked?"Вернуть к рассмотрению":"Отложить";el("merge-candidate").hidden=el("deferred-only").checked;el("reject-candidate").hidden=el("deferred-only").checked;
    const checks = el("candidate-checks"); checks.replaceChildren();
    state.group.items.forEach((item) => { const label = document.createElement("label"); label.className = "candidate-check"; const input = document.createElement("input"); input.type = "checkbox"; input.value = item.id; input.checked = state.candidateSelection.has(item.id); input.onchange = () => { if (input.checked) state.candidateSelection.add(item.id); else state.candidateSelection.delete(item.id); }; const span = document.createElement("span"); span.textContent = `${item.source_label} · ${item.title}`; label.append(input, span); checks.append(label); });
  }
  function currentItem() { return state.group.items.find((row) => row.id === state.itemId); }
  async function save() {
    if (selectionPending || state.saving || !state.dirty) return; state.saving = true; el("save").disabled = true; setStatus("Сохраняю…");
    const item = currentItem();
    const title=firstParagraph(el("text").value);
    if(!title||title.length>400){setStatus("Первый абзац должен содержать заголовок длиной до 400 символов",true);el("save").disabled=false;state.saving=false;return;}
    try {
      const updated = await api(`/admin/api/content/authoring/items/${encodeURIComponent(item.id)}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ expected_revision: item.revision, title, text: el("text").value, variant_label: el("variant").value, editorial_status: item.editorial_status }) });
      const index = state.group.items.findIndex((row) => row.id === updated.id); state.group.items[index] = {...updated,effective_group_key:item.effective_group_key};
      const selectedRow=state.page?.groups.find(row=>(state.mode==="candidates"?row.id:row.key)===state.selectedKey);
      if(selectedRow){selectedRow.title=state.group.items[0].title;const heading=list.querySelector(".group-card.active h2");if(heading)heading.textContent=selectedRow.title;}
      state.dirty = false; setStatus(`Сохранено · редакция ${updated.revision}`);
      const statusFilter = el("editorial-status").value;
      if (state.mode === "catalog" && statusFilter !== "all" && updated.editorial_status !== statusFilter) {
        state.selectedKey = null;
        await loadPage();
      } else {
        renderEditor(); setStatus(`Сохранено · редакция ${updated.revision}`);
      }
      await loadSummary();
      if(state.selectedKey) {
        if(state.mode!=="candidates")await loadPage(false,true);
        await loadEditorial(state.selectedKey);
      }
    } catch (error) { setStatus(`Не сохранено: ${error.message}`, true); el("save").disabled = false; }
    finally { state.saving = false; }
  }
  async function candidateDecision(action) {
    if(state.saving)return;
    if (state.dirty) { setStatus("Сначала сохраните изменения в тексте", true); return; }
    const selected = [...state.candidateSelection];
    if (action === "merge" && selected.length < 2) { setStatus("Для семьи нужно выбрать хотя бы два материала", true); return; }
    state.saving=true;el("text").disabled=true;el("variant").disabled=true;
    try {
      setStatus("Сохраняю решение…"); await api("/admin/api/content/authoring/candidates/decision", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ candidate_id: state.group.id, pair_keys: state.group.pair_keys, action, selected_ids: ["defer","restore"].includes(action)?[]:selected }) }); state.selectedKey = null; state.candidateSelectionKey = null; state.candidateSelection.clear(); await Promise.all([loadPage(), loadSummary()]);
    } catch (error) { setStatus(`Решение не сохранено: ${error.message}`, true); }
    finally{state.saving=false;el("text").disabled=false;el("variant").disabled=false;}
  }
  ["variant", "text"].forEach((id) => el(id).addEventListener("input", markDirty));
  el("save").onclick = save; el("merge-candidate").onclick = () => candidateDecision("merge"); el("reject-candidate").onclick = () => candidateDecision("reject");
  el("filters").onsubmit = (event) => { event.preventDefault(); if (!canLeave()) return; state.offset = 0; state.selectedKey = null; loadPage().catch(fail); };
  async function switchMode(mode) {
    if (!canLeave()) return;
    ++selectionRequest;setSelectionBusy(true);
    state.mode=mode;state.offset=0;state.selectedKey=null;
    document.querySelectorAll("[data-mode]").forEach(button=>button.setAttribute("aria-selected",String(button.dataset.mode===mode)));
    el("collection-choices").hidden=mode!=="collections";el("deferred-filter").hidden=mode!=="candidates";
    el("filters").hidden=true;el("search-toggle").setAttribute("aria-expanded","false");
    if (mode === "collections") { await loadCollections(); }
    await loadPage();
  }
  document.querySelectorAll("[data-mode]").forEach(button=>button.onclick=()=>switchMode(button.dataset.mode).catch(fail));
  el("search-toggle").onclick=()=>{el("filters").hidden=!el("filters").hidden;el("search-toggle").setAttribute("aria-expanded",String(!el("filters").hidden));if(!el("filters").hidden)el("search").focus();};
  pageSize.onchange=()=>{if(!canLeave()){pageSize.value=String(PAGE_SIZE);return;}PAGE_SIZE=Number(pageSize.value);state.offset=0;state.selectedKey=null;loadPage().catch(fail);};
  el("deferred-only").onchange=()=>{if(!canLeave()){el("deferred-only").checked=!el("deferred-only").checked;return;}state.offset=0;state.selectedKey=null;loadPage().catch(fail);};
  el("defer-candidate").onclick=()=>candidateDecision(el("deferred-only").checked?"restore":"defer");
  async function loadCollections(){
    collections=await api(`${editorialBase}/collections`);
    const target=el("collection-list");target.replaceChildren();
    for(const collection of collections){const option=document.createElement("option");option.value=collection.id;option.textContent=`${collection.title} · ${collection.count}`;target.append(option);}
    if(!collections.some(c=>c.id===selectedCollection))selectedCollection=collections[0]?.id||null;
    target.value=selectedCollection||"";
  }
  el("collection-list").onchange=()=>{if(!canLeave()){el("collection-list").value=selectedCollection;return;}selectedCollection=el("collection-list").value;state.selectedKey=null;loadPage().catch(fail);};
  async function loadEditorial(key){
    const item=currentItem();
    const groupKey=state.mode==="candidates"?item.effective_group_key:key;
    if(!groupKey)return;
    const [sets,metadata]=await Promise.all([api(`${editorialBase}/collections`),api(`${editorialBase}/group/${encodeURIComponent(groupKey)}`)]);
    if(selectionPending||state.selectedKey!==key||state.itemId!==item.id)return;
    collections=sets;groupEditorial=metadata;renderEditorial();renderVersionNotes(currentItem());
  }
  function membershipTarget(kind){return kind==="family"?(groupEditorial?.group_key?.startsWith("family:")?groupEditorial.group_key.slice(7):null):currentItem().id;}
  async function setMembership(collectionId,kind,targetId,present){
    const key=state.selectedKey;
    const existing=groupEditorial.collections.find(member=>member.collection_id===collectionId&&member.target.kind===kind&&member.target.id===targetId);
    await api(`${editorialBase}/collections/${encodeURIComponent(collectionId)}/members`,{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({kind,target_id:targetId,present,note:existing?.note||""})});
    if(state.selectedKey===key){await loadEditorial(key);if(state.mode==="collections")await loadPage(false,true);setStatus(present?"Тег назначен":"Тег снят");}
  }
  function renderTagOptions(){
    const select=el("tag-select"),kind=el("tag-target").value,targetId=groupEditorial?membershipTarget(kind):null;
    select.replaceChildren(new Option("Выберите тег",""));
    if(targetId)for(const collection of collections){if(!groupEditorial.collections.some(m=>m.collection_id===collection.id&&m.target.kind===kind&&m.target.id===targetId))select.append(new Option(collection.title,collection.id));}
    select.disabled=!targetId;el("tag-add").disabled=!targetId;el("tag-create").disabled=!targetId;
  }
  function renderEditorial(){
    const container=el("memberships");container.replaceChildren();
    renderPrimaryChoice();
    if(!groupEditorial||!state.group){el("tag-target").hidden=true;renderTagOptions();return;}
    const hasFamily=groupEditorial.group_key.startsWith("family:");
    el("tag-target").hidden=!hasFamily;el("tag-target").querySelector('[value="family"]').disabled=!hasFamily;
    if(!hasFamily)el("tag-target").value="item";
    for(const kind of ["family","item"]){const targetId=membershipTarget(kind);if(!targetId)continue;
      for(const member of groupEditorial.collections.filter(m=>m.target.kind===kind&&m.target.id===targetId)){
        const name=collections.find(c=>c.id===member.collection_id)?.title||member.collection_id;
        const chip=document.createElement("span");chip.className="tag-chip";chip.textContent=`${name} · ${kind==="family"?"весь материал":"эта версия"}`;
        const remove=document.createElement("button");remove.type="button";remove.textContent="×";remove.setAttribute("aria-label",`Снять тег ${name}`);remove.onclick=()=>setMembership(member.collection_id,kind,targetId,false).catch(e=>setStatus(e.message,true));chip.append(remove);container.append(chip);
      }
    }
    if(!container.childNodes.length)container.textContent="Теги не назначены";
    renderTagOptions();
    renderVersionTabs();
  }
  function renderPrimaryChoice(){
    const status=el("main-version-status");status.hidden=true;status.replaceChildren();
    for(const [destination,id,label] of [["default","main-version","Основная"],["bot","bot-version","Для бота"]]){
      const check=el(id),pref=groupEditorial?.preferences.find(p=>p.destination===destination);
      check.disabled=!groupEditorial||state.saving;
      check.checked=Boolean(pref&&pref.item_id===state.itemId);
      if(!check.checked)continue;
      const item=state.group?.items.find(i=>i.id===pref.item_id);
      if(item?.revision!==pref.revision){
        status.hidden=false;const row=document.createElement("span");row.className="pinned-status";
        row.append(document.createTextNode(`${label}: редакция ${pref.revision}. `),actionButton("Обновить",()=>savePreference(destination,false)),actionButton("Открыть",()=>readPreference(destination)));status.append(row);
      }
    }
  }
  el("tag-target").onchange=renderTagOptions;
  async function assignTag(create=false){
    let id=el("tag-select").value;const kind=el("tag-target").value;
    if((!create&&!id)||!groupEditorial||selectionPending)return;
    const targetId=membershipTarget(kind),key=state.selectedKey;
    try{
      if(create){
        const title=prompt("Название нового тега")?.trim();if(!title)return;
        let collection=collections.find(c=>c.title.toLocaleLowerCase("ru")===title.toLocaleLowerCase("ru"));
        if(!collection){const hash=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(title.toLocaleLowerCase("ru")));const tagKey="tag-"+Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,"0")).join("").slice(0,32);collection=await api(`${editorialBase}/collections/${tagKey}`,{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({title,parent_id:null})});}
        id=collection.id;
      }
      if(state.selectedKey!==key||!groupEditorial)return;
      await setMembership(id,kind,targetId,true);
    }catch(error){setStatus(error.message,true);}
  }
  el("tag-add").onclick=()=>assignTag();
  el("tag-create").onclick=()=>assignTag(true);
  function actionButton(label,action){const button=document.createElement("button");button.type="button";button.textContent=label;button.onclick=()=>Promise.resolve(action()).catch(e=>{setStatus(e.message,true);});return button;}
  async function savePreference(destination,clear=false){
    if(!groupEditorial)return;
    if(state.saving){renderPrimaryChoice();setStatus("Дождитесь сохранения изменений",true);return;}
    const item=currentItem(),key=state.selectedKey;
    if(!clear&&state.dirty){renderPrimaryChoice();setStatus("Сначала сохраните текст выбранной версии",true);return;}
    const version=groupEditorial.versions.find(v=>v.item_id===item.id&&v.revision===item.revision);if(!clear&&!version){renderPrimaryChoice();return;}
    state.saving=true;renderPrimaryChoice();
    try{await api(`${editorialBase}/group/${encodeURIComponent(groupEditorial.group_key)}/preferences`,{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({destination,version_id:clear?null:version.version_id,note:""})});
      if(state.selectedKey===key){await loadEditorial(key);setStatus(clear?"Отметка снята":"Версия назначена");}
    }finally{state.saving=false;renderPrimaryChoice();}
  }
  async function readPreference(destination){
    const pref=groupEditorial?.preferences.find(p=>p.destination===destination);if(!pref)return;
    const detail=await api(`/admin/api/content/items/${encodeURIComponent(pref.item_id)}/versions/${encodeURIComponent(pref.version_id)}`);
    el("library-title").textContent=`Закреплённая редакция ${detail.revision}`;result.replaceChildren();const body=document.createElement("pre");body.className="revision-text";body.textContent=detail.text||"";result.append(body);for(const media of detail.media||[]){const url=media.source_url||media.preview_url;if(url&&/^https?:\/\//.test(url))result.append(topLink("Медиа ↗",url),document.createTextNode(" "));}if(detail.canonical_url&&/^https?:\/\//.test(detail.canonical_url))result.append(topLink("Оригинал ↗",detail.canonical_url));dialog.showModal();
  }
  el("main-version").onchange=()=>savePreference("default",!el("main-version").checked).catch(e=>{setStatus(e.message,true);renderPrimaryChoice()});
  el("bot-version").onchange=()=>savePreference("bot",!el("bot-version").checked).catch(e=>{setStatus(e.message,true);renderPrimaryChoice()});
  const dialog=el("library-dialog"),result=el("library-results");el("library-close").onclick=()=>dialog.close();
  async function loadReviews(){const rows=await api("/admin/api/library/reviews?status=pending&limit=100");el("review-count").textContent=rows.length;return rows;}
  el("reviews-open").onclick=async()=>{el("library-title").textContent="Решения";dialog.showModal();result.replaceChildren();for(const row of await loadReviews()){const article=document.createElement("article"),title=document.createElement("h3");title.textContent=row.title;article.append(title);if(row.details?.reason){const reason=document.createElement("p");reason.textContent=row.details.reason;article.append(reason);}for(const [label,status] of [["Решено","resolved"],["Снять","dismissed"]]){const button=document.createElement("button");button.textContent=label;button.onclick=async()=>{const note=prompt("Какое решение принято?");if(note===null)return;await api(`/admin/api/library/reviews/${encodeURIComponent(row.review_key)}/decision`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({status,decision:{owner_note:note}})});dialog.close();loadReviews();};article.append(button);}result.append(article);}};
  el("source-search").onclick=async()=>{const query=el("search").value.trim();if(!query)return;el("library-title").textContent="Источники и документы";dialog.showModal();result.replaceChildren();const data=await api(`/admin/api/library/search?q=${encodeURIComponent(query)}&contour=all&limit=50`);for(const row of data.results){const b=document.createElement("button");b.className="library-result";b.textContent=row.title+" · "+row.source;b.onclick=async()=>{const detail=await api(`/admin/api/library/read?uri=${encodeURIComponent(row.uri)}`);el("library-title").textContent=detail.title;result.textContent=detail.text||"";};result.append(b);}};
  el("help-open").onclick=()=>{el("library-title").textContent="Как работать с Библиотекарем";result.replaceChildren();const steps=["Выберите материал в списке справа, затем нужную версию.","Редактируйте текст слева. Первый абзац — заголовок. Нажмите Сохранить.","В тегах выберите, относится ли метка только к этому варианту или ко всему материалу. Тег назначается кнопкой Добавить, снимается крестиком.","Подборки в верхней шапке открывают список материалов выбранного тега. Новый тег создаётся кнопкой Создать тег, существующий — через выбор и Добавить. Поиск открывается в верхней шапке.","Выберите вариант и отметьте Основная рядом с названием. Другие варианты можно оставить запасными. Если для рассылки нужна другая редакция, выберите её и поставьте галочку Для бота.","Крестик рядом с версией убирает её в архив. Стрелка возврата восстанавливает. Оставьте комментарий и нажмите галочку.","Во вкладке Возможные семьи отметьте варианты и объедините, отклоните или отложите вопрос."];const ol=document.createElement("ol");for(const step of steps){const li=document.createElement("li");li.textContent=step;ol.append(li);}result.append(ol);dialog.showModal();};
  document.addEventListener("keydown", (event) => { if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") { event.preventDefault(); save(); } });
  window.addEventListener("beforeunload", (event) => { if (state.dirty) { event.preventDefault(); event.returnValue = ""; } });
  function fail(error) { setSelectionBusy(false); empty.hidden = false; editor.hidden = true; groupControls.hidden=true;el("metadata-section").hidden=true; empty.textContent = `Ошибка: ${error.message}`; }
  Promise.all([loadSummary(), loadPage()]).catch(fail);
  loadReviews().catch(()=>{});
})();
