(() => {
  "use strict";

  const categories = {
    clients: "Клиенты",
    applications: "Приложения",
    commerce: "Продукты и оплата",
    courses: "Курсы",
    marketing: "Контент и привлечение",
    service: "Мессенджеры",
    knowledge: "Документация и инструменты",
    external: "Сервисы",
  };
  const tabs = Array.from(document.querySelectorAll(".hub-tabs [data-section]"));
  const panel = document.querySelector("#hub-panel");
  const viewButtons = [...document.querySelectorAll(".hub-views [data-layout]")];
  const linkedApps = {"/dqs": "/admin/dqs", "/training": "/admin/strength", "/metabolism": "/admin/metabolism"};
  const status = document.querySelector("#hub-status");
  const recovery = document.querySelector("#hub-recovery");
  let selected = tabs.find(tab => tab.dataset.section === new URLSearchParams(location.search).get("section")) || tabs[0];
  let entries = null;

  function sectionFor(entry) {
    if (entry.hub_section) return entry.hub_section;
    if (entry.category === "knowledge") return "technical";
    if (entry.category === "external") return "personal";
    return "project";
  }

  function safeLink(raw) {
    if (typeof raw !== "string" || (!raw.startsWith("/") && !raw.startsWith("https://"))) return null;
    try {
      const url = new URL(raw, location.origin);
      if (url.username || url.password) return null;
      if (raw.startsWith("/") && url.origin !== location.origin) return null;
      return url;
    } catch {
      return null;
    }
  }

  function element(tag, className, value) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (value) node.textContent = value;
    return node;
  }

  function makeCard(entry) {
    const url = safeLink(entry.url);
    if (!url) return null;
    const item = element("li");
    const anchor = element("a", "hub-card");
    anchor.href = url.href;
    if (url.origin !== location.origin) {
      anchor.target = "_blank";
      anchor.rel = "noopener noreferrer";
    }

    const managedPath = linkedApps[url.pathname];
    const managedIcon = url.origin !== location.origin && managedPath
      ? entries.find(item => item.url === managedPath)?.icon : null;
    const icon = element("span", "hub-card-icon", managedIcon || entry.icon);
    icon.setAttribute("aria-hidden", "true");
    const copy = element("span");
    copy.append(element("strong", "", entry.hub_label || entry.label));
    if (entry.description) copy.append(element("small", "", entry.description));
    const chevron = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    chevron.setAttribute("class", "hub-card-chevron");
    chevron.setAttribute("viewBox", "0 0 24 24");
    chevron.setAttribute("aria-hidden", "true");
    const arrow = document.createElementNS("http://www.w3.org/2000/svg", "use");
    arrow.setAttribute("href", "/assets/ui-icons/lucide.svg#" + (url.origin === location.origin ? "arrow-right" : "external-link"));
    chevron.append(arrow);
    anchor.append(icon, copy, chevron);
    item.append(anchor);
    return item;
  }

  function render() {
    panel.setAttribute("aria-labelledby", selected.id);
    if (!entries) return;
    const items = entries.filter(entry => sectionFor(entry) === selected.dataset.section);
    panel.replaceChildren();
    for (const [category, title] of Object.entries(categories)) {
      const cards = items.filter(item => item.category === category)
        .sort((a, b) => a.order - b.order || a.label.localeCompare(b.label, "ru"))
        .map(makeCard).filter(Boolean);
      if (!cards.length) continue;
      const group = element("section", "hub-group");
      const list = element("ul", "hub-grid");
      list.append(...cards);
      group.append(element("h2", "", title), list);
      panel.append(group);
    }
    if (!panel.children.length) panel.append(element("p", "hub-status", "В этом разделе пока нет экранов."));
    panel.hidden = false;
  }

  function selectTab(tab) {
    selected = tab;
    for (const button of tabs) {
      button.setAttribute("aria-selected", String(button === tab));
      button.tabIndex = button === tab ? 0 : -1;
    }
    render();
  }

  function activateTab(tab) {
    const url = new URL(location.href);
    if (tab.dataset.section === "project") url.searchParams.delete("section");
    else url.searchParams.set("section", tab.dataset.section);
    history.replaceState(null, "", url);
    selectTab(tab);
  }

  for (const [index, tab] of tabs.entries()) {
    tab.addEventListener("click", () => activateTab(tab));
    tab.addEventListener("keydown", event => {
      const positions = {ArrowLeft: (index + tabs.length - 1) % tabs.length,
        ArrowRight: (index + 1) % tabs.length, Home: 0, End: tabs.length - 1};
      if (!Object.hasOwn(positions, event.key)) return;
      event.preventDefault();
      const next = tabs[positions[event.key]];
      activateTab(next);
      next.focus();
    });
  }

  async function load() {
    recovery.hidden = true;
    status.textContent = "Загружаю каталог…";
    try {
      const reply = await fetch("/admin/api/navigation", {credentials: "same-origin", cache: "no-store"});
      if (reply.status === 401) {
        location.replace("/admin");
        return;
      }
      if (!reply.ok) throw new Error("navigation unavailable");
      const {modules} = await reply.json();
      entries = modules.flatMap(module => module.admin_catalog || []);
      status.textContent = "";
      render();
    } catch {
      status.textContent = "Каталог пока недоступен.";
      recovery.hidden = false;
    }
  }

  async function logout(event) {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const reply = await fetch("/admin/api/logout", {method: "POST", credentials: "same-origin"});
      if (!reply.ok && reply.status !== 401) throw new Error("logout unavailable");
      location.replace("/admin");
    } catch {
      button.disabled = false;
      status.textContent = "Не удалось выйти. Попробуйте ещё раз.";
    }
  }

  function setLayout(layout) {
    panel.dataset.layout = layout;
    for (const button of viewButtons) button.setAttribute("aria-pressed", String(button.dataset.layout === layout));
  }

  for (const button of viewButtons) button.addEventListener("click", () => {
    const url = new URL(location.href);
    const layout = button.dataset.layout;
    if (layout === "list") url.searchParams.set("layout", layout);
    else url.searchParams.delete("layout");
    history.replaceState(null, "", url);
    setLayout(layout);
  });
  setLayout(new URLSearchParams(location.search).get("layout") === "list" ? "list" : "cards");

  document.querySelector("#hub-retry").addEventListener("click", load);
  document.querySelector("#hub-logout").addEventListener("click", logout);
  selectTab(selected);
  load();
})();
