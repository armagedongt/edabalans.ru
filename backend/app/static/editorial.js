(() => {
  "use strict";
  const find = selector => document.querySelector(selector);
  const tabs = document.querySelectorAll('[role="tab"]');
  const search = find("input");
  const table = find("table");
  const reader = find("article");
  const navigation = find("article nav");
  const body = find("#text");
  const topics = find("aside");
  const status = find("output");
  const api = "/admin/api/library/";
  const columns = {
    sources: ["Название", "Автор", "Тема", "Оригинал", "Видео", "Методичка"],
    examples: ["Название", "Формат", "Приём", "Оригинал", "Разбор", "Методичка"],
    model: ["Название", "Версия"],
    drafts: ["Название", "Тема", "Стадия", "Версия", "Текст", "Оформлено"],
  };
  let section = "sources";
  let topic = "";
  let items = [];
  let requestNo = 0;
  let readNo = 0;
  let timer;

  function element(tag, label) {
    const node = document.createElement(tag);
    node.textContent = label;
    return node;
  }

  function button(label, action) {
    const node = element("button", label);
    node.onclick = action;
    return node;
  }

  function external(url, label) {
    if (typeof url !== "string" || !/^https?:\/\//i.test(url)) return null;
    const link = element("a", label);
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    return link;
  }

  async function get(path) {
    const response = await fetch(api + path, {cache: "no-store"});
    if (!response.ok) throw new Error("Ошибка " + response.status);
    return response.json();
  }

  function byKey(key) {
    return items.find(item => item.resource_key === key);
  }

  function original(item) {
    const relation = item.relations.find(link => link.type === "derived_from");
    const provenance = typeof item.derived_from === "string"
      ? item.derived_from.replace("knowledge://resource/", "") : "";
    const parent = byKey(relation?.key || provenance || item.resource_key.replace(/\.(guide|analysis)$/, ""));
    return parent === item ? null : parent;
  }

  function derivatives(item, collection) {
    return items.filter(other => other.collection === collection && other !== item &&
      (original(other) === item || other.resource_key === item.resource_key + ".guide"));
  }

  function links(item, collection) {
    return items.filter(other => other.collection === collection &&
      [item, ...derivatives(item, "examples")].some(source =>
        source.relations.some(link => link.key === other.resource_key) ||
        other.relations.some(link => link.key === source.resource_key)));
  }

  function openButton(item, label) {
    return button(label, () => open(item));
  }

  function video(item) {
    if (item.format === "telegram_post") return null;
    return external(item.source_url, "Видео") || external(item.canonical_uri, "Видео");
  }

  function formatted(item) {
    if (item.collection !== "drafts") return null;
    if (item.formatted_version != null && item.formatted_version !== item.version) return null;
    const url = item.formatted_url && item.formatted_version === item.version
      ? item.formatted_url : item.telegram_url;
    return external(url, "Открыть");
  }

  function setEditing(active) {
    reader.classList.toggle("editing", active);
    find(".catalog-header").inert = topics.inert = find("#registry").inert = active;
    find("article header").hidden = active;
  }

  function editDraft(item, data) {
    const field = element("textarea", "");
    field.setAttribute("aria-label", "Текст черновика");
    field.value = data.text;
    const message = element("div", "");
    message.setAttribute("role", "status");
    const save = button("Сохранить", async () => {
      if (!field.value.trim()) {
        message.textContent = "Введите текст черновика.";
        return;
      }
      field.readOnly = save.disabled = cancel.disabled = true;
      message.textContent = "Сохраняю…";
      try {
        const response = await fetch(api + "editorial/drafts/" + encodeURIComponent(item.resource_key), {
          method: "PUT",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({expected_version: data.version, text: field.value}),
        });
        if (response.status === 409) {
          const error = await response.json();
          message.textContent = error.detail === "historical version"
            ? "Этот текст уже есть в истории. Измените текст или отмените правку."
            : "Версия изменилась. Скопируйте правки, отмените редактирование и откройте черновик заново.";
          return;
        }
        if (!response.ok) {
          message.textContent = response.status === 401
            ? "Войдите в админку в другой вкладке и повторите сохранение."
            : "Не удалось сохранить. Проверьте текст и повторите попытку.";
          return;
        }
        const saved = await response.json();
        item.version = saved.version;
        item.snippet = saved.text.slice(0, 180);
        setEditing(false);
        open(item, saved);
        load();
      } catch {
        message.textContent = "Связь прервалась. Скопируйте правки и проверьте текущую версию.";
      } finally {
        field.readOnly = save.disabled = cancel.disabled = false;
      }
    });
    const cancel = button("Отменить", () => {
      setEditing(false);
      open(item, data);
    });
    const actions = element("div", "");
    actions.className = "draft-actions";
    actions.append(save, cancel);
    setEditing(true);
    body.replaceChildren(field, message, actions);
    reader.scrollTop = 0;
    field.focus();
  }

  function closeReader() {
    readNo++;
    reader.hidden = true;
    const row = find("tr.selected");
    if (row) {
      row.classList.remove("selected");
      row.querySelector("button").focus({preventScroll: true});
    }
  }

  async function open(item, snapshot) {
    const current = ++readNo;
    reader.hidden = false;
    reader.scrollTop = 0;
    find("article h2").textContent = item.title;
    body.textContent = "Загрузка…";
    navigation.replaceChildren();
    const source = original(item);
    const base = source || item;
    if (source) navigation.append(openButton(source, "Оригинал · v" + source.version));
    const movie = video(base);
    if (movie) navigation.append(movie);
    if (base.format === "telegram_post") {
      const post = external(base.telegram_url || base.source_url, "Оригинал в Telegram");
      if (post) navigation.append(post);
    }
    const related = new Set([...derivatives(base, "guides"), ...derivatives(base, "examples"),
      ...links(item, "examples"), ...links(item, "guides")]);
    for (const other of related) {
      if (other !== item) navigation.append(openButton(other, other.title));
    }
    if (item.family_id) {
      for (const sibling of items.filter(x => x !== item && x.family_id === item.family_id)) {
        navigation.append(openButton(sibling, sibling.title));
      }
    }
    const exact = formatted(item);
    if (exact) {
      exact.textContent = "Оформленная версия";
      navigation.append(exact);
    }
    const publications = item.related_publications || [item.related_publication];
    for (const url of [].concat(publications).flatMap(value => String(value || "").split(/\s+/))) {
      const link = external(url, "Связанная публикация");
      if (link) navigation.append(link);
    }
    try {
      const data = snapshot || await get("read?uri=" + encodeURIComponent("knowledge://resource/" + item.resource_key));
      if (current !== readNo) return;
      if (item.collection === "drafts" && item.version !== data.version) {
        item.version = data.version;
        item.snippet = data.text.slice(0, 180);
        open(item, data);
        render();
        return;
      }
      const version = element("small", "Версия " + data.version);
      if (source && item.source_version) version.append(" · Разбор оригинала v" + item.source_version);
      body.replaceChildren(version);
      if (item.editable && item.collection === "drafts") {
        const edit = button("Редактировать", () => editDraft(item, data));
        edit.className = "edit-draft";
        body.append(edit);
      }
      for (const line of (data.text || "Текст отсутствует").split("\n")) {
        if (line.startsWith("## ")) body.append(element("h3", line.slice(3)));
        else {
          body.append("\n");
          let start = 0;
          for (const match of line.matchAll(/\[([^\]]+)\]\((knowledge:\/\/resource\/[^)]+|https?:\/\/[^)]+)\)/g)) {
            const target = byKey(match[2].replace("knowledge://resource/", ""));
            const link = target ? openButton(target, match[1]) : external(match[2], match[1]);
            if (!link) continue;
            body.append(line.slice(start, match.index), link);
            start = match.index + match[0].length;
          }
          body.append(line.slice(start));
        }
      }
      if (item.notes) body.append(element("h3", "Заметки автора"), String(item.notes));
    } catch (error) {
      if (current === readNo) body.textContent = error.message;
    }
  }

  function values(item) {
    const name = openButton(item, item.title);
    const theme = item.topics.join(", ");
    if (section === "drafts") return [name, theme, item.stage, item.version, item.snippet, formatted(item)];
    if (section === "model") return [name, item.version];
    if (section === "examples") {
      const analysis = derivatives(item, "examples")[0];
      const source = original(item) || item;
      const guide = links(item, "guides")[0] || derivatives(source, "guides")[0];
      const post = item.format === "telegram_post" && external(item.telegram_url || item.source_url, "Пост");
      if (item.stage) name.append(" · " + item.stage);
      return [name, post ? "Telegram" : item.format, item.technique || item.subject,
        post || video(source) || openButton(source, "Текст"),
        openButton(analysis || item, "Разбор"), guide && openButton(guide, "Методичка")];
    }
    const guide = derivatives(item, "guides")[0];
    return [name, item.author, theme, openButton(item, "Текст"), video(item),
      guide ? openButton(guide, "Разбор") : "Нужна"];
  }

  function render() {
    const rows = items.filter(item => item.collection === section ||
      (section === "model" && item.collection === "index"))
      .filter(item => section !== "examples" || original(item)?.collection !== "examples");
    const labels = [...new Set(rows.flatMap(row => row.topics))].sort((a, b) => a.localeCompare(b, "ru"));
    topics.replaceChildren();
    for (const label of ["", ...labels]) {
      const control = button(label || "Все темы", () => {
        topic = label;
        closeReader();
        render();
      });
      control.setAttribute("aria-pressed", label === topic);
      topics.append(control);
    }
    table.className = section;
    const header = element("tr", "");
    for (const label of columns[section]) header.append(element("th", label));
    table.tHead.replaceChildren(header);
    const needle = search.value.toLowerCase().trim();
    const visible = rows.filter(item => (!topic || item.topics.includes(topic)) &&
      (item.matched || derivatives(item, section === "examples" ? "examples" : "guides").some(x => x.matched)
        || [item.title, item.author, item.stage, item.subject, ...item.topics]
        .some(value => value?.toLowerCase().includes(needle))));
    status.textContent = visible.length ? String(visible.length) : "Ничего не найдено";
    table.tBodies[0].replaceChildren();
    for (const item of visible) {
      const row = table.tBodies[0].insertRow();
      row.onclick = event => {
        if (event.target.closest("a, [aria-expanded]")) return;
        find("tr.selected")?.classList.remove("selected");
        row.classList.add("selected");
        if (!event.target.closest("button")) open(item);
      };
      for (const value of values(item)) {
        const cell = row.insertCell();
        cell.append(value || "—");
        cell.title = cell.textContent;
        if (typeof value === "string" && value.length > 12) {
          const control = button(value, () => {
            const expanded = control.getAttribute("aria-expanded") === "true";
            control.setAttribute("aria-expanded", !expanded);
            control.classList.toggle("expanded", !expanded);
          });
          control.setAttribute("aria-expanded", "false");
          cell.replaceChildren(control);
        }
      }
    }
  }

  async function load() {
    const current = ++requestNo;
    try {
      const result = await get("editorial?q=" + encodeURIComponent(search.value));
      if (current !== requestNo) return;
      items = result.items;
      render();
    } catch (error) {
      if (current === requestNo) {
        status.textContent = error.message;
        status.append(button("Повторить", load));
      }
    }
  }

  for (const tab of tabs) {
    tab.onclick = () => {
      for (const other of tabs) other.setAttribute("aria-selected", other === tab);
      section = tab.dataset.section;
      topic = "";
      closeReader();
      render();
    };
  }
  find("#back").onclick = closeReader;
  search.oninput = () => {
    closeReader();
    requestNo++;
    clearTimeout(timer);
    timer = setTimeout(load, 250);
  };
  load();
})();
