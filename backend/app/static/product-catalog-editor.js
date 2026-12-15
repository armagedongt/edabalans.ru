(() => {
  "use strict";

  const documents = {
    masterclass: "program", recipes: "recipes", calories: "calories", training: "training",
    consultation: "consultation", discussion: "discussion",
  };
  const editorUrl = "/admin/api/product-catalog";
  const popupTitles = {
    fullDescription: "Полное описание",
    marketing: "Контент для ИИ",
    descriptor: "Общее краткое описание",
  };
  const documentUrl = "/admin/api/public-site/content/";
  const catalog = document.querySelector("#catalog");

  const status = document.querySelector("#status");
  const error = document.querySelector("#error");
  const historyDialog = document.querySelector("#catalog-history-dialog");
  const openHistory = document.querySelector("#open-history");
  const history = document.querySelector("#history");
  const popup = document.querySelector("#description-dialog");
  const title = document.querySelector("#description-title");
  const body = document.querySelector("#description-body");
  const field = document.querySelector("#description-field");
  const textarea = field.querySelector("textarea");
  const fieldLabel = document.querySelector("#description-label");
  const popupError = document.querySelector("#description-error");
  const popupStatus = document.querySelector("#description-status");
  const editDescription = document.querySelector("#edit-description");
  const cancelDescription = document.querySelector("#cancel-description");
  const saveDescription = document.querySelector("#save-description");
  let data;
  let savedManifest;
  let dirty = false;
  let saving = false;
  let opened;
  let closePointerDownOnBackdrop = false;

  async function api(url, method = "GET", payload) {
    const options = { method };
    if (payload) {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(payload);
    }
    const response = await fetch(url, options);
    const result = await response.json();
    if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "Ошибка сервера");
    return result;
  }

  function showError(element, message = "") {
    element.textContent = message;
    element.hidden = !message;
  }

  function node(tag, className, value) {
    const result = document.createElement(tag);
    if (className) result.className = className;
    if (value) result.textContent = value;
    return result;
  }

  function action(label, callback) {
    const button = node("button", "catalog-action", label);
    button.type = "button";
    button.addEventListener("click", callback);
    return button;
  }

  function editable(item, key, label, { multiline = false, singleLine = false, choices } = {}) {
    const wrapper = node("label", "catalog-field");
    wrapper.append(node("span", "", label));
    const input = node(choices ? "select" : multiline ? "textarea" : "input");
    if (choices) {
      for (const [value, text] of choices) input.add(new Option(text, value));
    } else if (multiline) {
      input.rows = 2;
    }
    input.value = item[key] ?? "";
    input.addEventListener("input", () => {
      item[key] = singleLine ? input.value.replace(/\s*\n\s*/g, " ") : input.value;
      if (singleLine && input.value !== item[key]) input.value = item[key];
      dirty = true;
      state();
    });
    wrapper.append(input);
    return wrapper;
  }

  function activeStatus(item) {
    const control = node("label", "catalog-active");
    const checkbox = node("input");
    const caption = node("span", "", "Активен в каталоге");
    const inactiveStatus = item.status === "archived" ? "archived" : "planned";
    checkbox.type = "checkbox";
    checkbox.checked = item.status === "active";
    control.title = "Активный продукт может показываться в допродажах. Снятие галочки убирает его из этого отбора. Уже выданный доступ сохраняется.";
    checkbox.addEventListener("change", () => {
      item.status = checkbox.checked ? "active" : inactiveStatus;
      dirty = true;
      state();
    });
    control.append(checkbox, caption);
    return control;
  }

  function productRow(item) {
    const row = node("tr", "product-row");
    row.dataset.code = item.code;
    const values = [
      editable(item, "fullName", "Полное название", { multiline: true, singleLine: true }),
      editable(item, "shortName", "Краткое название", { multiline: true, singleLine: true }),
    ];
    for (const value of values) value.classList.add("catalog-summary");
    const descriptionCell = node("div");
    const description = editable(item, item.accountDescriptor ? "accountDescriptor" : "descriptor", "Краткое описание", { multiline: true });
    description.classList.add("catalog-summary");
    descriptionCell.append(description);
    if (item.accountDescriptor) {
      const alternate = action("Общее краткое описание", () => openDescription(item, "descriptor"));
      alternate.className = "catalog-description-alt";
      descriptionCell.append(alternate);
    }
    const actions = node("div", "catalog-actions");
    const full = action("Полное описание", () => openDescription(item));
    full.classList.add("catalog-full-action");
    actions.append(full, action("Контент для ИИ", () => openDescription(item, "marketing")), activeStatus(item));
    for (const value of [...values, descriptionCell, actions]) {
      const cell = node("td");
      cell.append(value);
      row.append(cell);
    }
    return row;
  }

  function renderHistory() {
    const rows = data.history || [];
    openHistory.disabled = !rows.length;
    history.replaceChildren(...rows.map((entry) => {
      const row = node("div", "history-row");
      const date = new Date(entry.created_at).toLocaleString("ru-RU", { timeZone: "Europe/Moscow" });
      row.append(node("span", "", "Редакция " + entry.version + " · " + date));
      if (entry.active) row.append(node("strong", "", "Активна"));
      else row.append(action("Вернуть", () => restoreVersion(entry.version)));
      return row;
    }));
  }

  function render() {
    const groups = [
      { key: "courses", items: [] },
      { key: "apps", items: [] },
      { key: "subscription", items: [] },
    ];
    for (const item of data.active.manifest.products) {
      const group = item.code.endsWith("_app") ? groups[1] : item.code === "subscription" ? groups[2] : groups[0];
      group.items.push(item);
    }
    const rows = [];
    for (const group of groups) {
      for (const item of group.items) {
        const row = productRow(item);
        row.dataset.group = group.key;
        rows.push(row);
      }
    }
    catalog.replaceChildren(...rows);
    renderHistory();
  }

  function state() {
    document.dispatchEvent(new CustomEvent("pricing-toolbar-state", {detail: {
      screen: "products", undo: dirty && !saving && !!data, apply: dirty && !saving && !!data,
    }}));
    status.textContent = saving ? "Сохраняю…" : dirty ? "Есть несохранённые изменения" : "Редакция " + data.active.version;
  }

  async function writeCatalog(url, method, values) {
    if (saving) return;
    saving = true;
    catalog.inert = true;
    state();
    showError(error);
    try {
      const baseVersion = data.active.version;
      data = await api(url, method, { expected_version: baseVersion, ...values });
      savedManifest = structuredClone(data.active.manifest);
      dirty = false;
      render();
      document.dispatchEvent(new CustomEvent("product-catalog-saved", {detail: {source: "products", baseVersion, result: data}}));
    } catch (problem) {
      showError(error, problem.message);
    } finally {
      saving = false;
      catalog.inert = false;
      state();
    }
  }

  function restoreVersion(version) {
    const message = dirty ? "Вернуть редакцию " + version + " и сбросить несохранённые правки?" : "Вернуть редакцию " + version + "?";
    if (!window.confirm(message)) return;
    historyDialog.close();
    writeCatalog(editorUrl + "/versions/" + version + "/restore", "POST");
  }

  function editing(visible) {
    field.hidden = !visible;
    body.hidden = visible;
    cancelDescription.hidden = !visible;
    saveDescription.hidden = !visible;
    editDescription.hidden = visible || !opened?.ready;
  }

  function showDescription(current) {
    body.classList.toggle("is-plain", !current.slug);
    if (current.slug) {
      // The public-site content service returns rendered, escaped editorial Markdown.
      body.innerHTML = current.document.html;
    } else {
      body.textContent = current.item[current.key] || (current.key === "fullDescription"
        ? "Полное описание пока не добавлено."
        : "Текст пока не добавлен.");
    }
    editing(false);
  }

  async function openDescription(item, key = "fullDescription") {
    if (popup.open) return;
    const current = { item, key, slug: key === "fullDescription" ? documents[item.code] : null, ready: false };
    opened = current;
    title.textContent = key === "fullDescription" ? item.fullName : popupTitles[key] + " · " + item.fullName;
    fieldLabel.textContent = popupTitles[key];
    body.textContent = "Загрузка…";
    showError(popupError);
    editing(false);
    const saveLabel = current.slug ? "Сохранить описание" : "Применить к черновику";
    saveDescription.setAttribute("aria-label", saveLabel);
    saveDescription.title = saveLabel;
    showError(popupStatus);
    popup.showModal();
    try {
      if (current.slug) current.document = (await api(documentUrl + current.slug)).active;
      if (opened !== current) return;
      current.ready = true;
      showDescription(current);
    } catch (problem) {
      if (opened === current) {
        body.textContent = "";
        showError(popupError, problem.message);
      }
    }
  }

  editDescription.addEventListener("click", () => {
    textarea.value = opened.document?.markdown ?? opened.item[opened.key] ?? "";
    opened.initialText = textarea.value;
    showError(popupStatus);
    editing(true);
    textarea.focus({ preventScroll: true });
    textarea.setSelectionRange(0, 0);
    textarea.scrollTop = 0;
    field.parentElement.scrollTop = 0;
  });
  cancelDescription.addEventListener("click", () => {
    showError(popupError);
    showDescription(opened);
    editDescription.focus();
  });
  saveDescription.addEventListener("click", async () => {
    const current = opened;
    const text = textarea.value.trim();
    if (!current.slug) {
      current.item[current.key] = text;
      dirty = true;
      state();
      showDescription(current);
      showError(popupStatus, "Черновик обновлён. Закройте окно и сохраните каталог.");
      return;
    }
    showError(popupError);
    saveDescription.disabled = true;
    cancelDescription.disabled = true;
    textarea.readOnly = true;
    try {
      current.document = (await api(documentUrl + current.slug, "PUT", {
        markdown: text, expected_version: current.document.version,
      })).active;
      if (opened === current) showDescription(current);
    } catch (problem) {
      if (opened === current) showError(popupError, problem.message);
    } finally {
      saveDescription.disabled = false;
      cancelDescription.disabled = false;
      textarea.readOnly = false;
    }
  });
  function confirmDiscard() {
    return !textarea.readOnly && (field.hidden || textarea.value === opened.initialText || window.confirm("Закрыть без сохранения правок?"));
  }

  popup.querySelector("form").addEventListener("submit", (event) => {
    if (!confirmDiscard()) event.preventDefault();
  });
  popup.addEventListener("cancel", (event) => {
    if (!confirmDiscard()) event.preventDefault();
  });
  popup.addEventListener("pointerdown", (event) => {
    closePointerDownOnBackdrop = event.target === popup;
  });
  popup.addEventListener("click", (event) => {
    if (event.target === popup && closePointerDownOnBackdrop && confirmDiscard()) popup.close();
  });
  popup.addEventListener("close", () => { opened = null; });
  openHistory.addEventListener("click", () => historyDialog.showModal());
  historyDialog.addEventListener("click", (event) => {
    if (event.target !== historyDialog) return;
    const rect = historyDialog.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) historyDialog.close();
  });
  document.addEventListener("pricing-toolbar-action", (event) => {
    if (event.detail.screen !== "products" || !dirty || saving || !data) return;
    if (event.detail.action === "apply") {
      writeCatalog(editorUrl, "PUT", {payload: data.active.manifest});
      return;
    }
    data.active.manifest = structuredClone(savedManifest);
    dirty = false;
    render();
    state();
  });

  window.addEventListener("beforeunload", (event) => {
    if (!dirty && (!opened || field.hidden || textarea.value === opened.initialText)) return;
    event.preventDefault();
    event.returnValue = "";
  });
  async function loadCatalog() {
    try {
      const result = await api(editorUrl);
      if (dirty || saving || (data && result.active.version < data.active.version)) return;
      data = result;
      savedManifest = structuredClone(data.active.manifest);
      render();
      state();
    } catch (problem) {
      status.textContent = "";
      showError(error, problem.message);
    }
  }
  document.addEventListener("product-catalog-saved", (event) => {
    const {source, baseVersion, result} = event.detail;
    if (source !== "tariffs" || saving) return;
    const next = structuredClone(result);
    if (dirty) {
      if (data.active.version !== baseVersion) return;
      savedManifest = structuredClone(next.active.manifest);
      next.active.manifest.products = data.active.manifest.products;
      data = next;
      renderHistory();
    } else {
      data = next;
      savedManifest = structuredClone(data.active.manifest);
      render();
    }
    state();
  });
  loadCatalog();
})();
