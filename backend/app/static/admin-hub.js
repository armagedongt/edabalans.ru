(() => {
  "use strict";

  const categories = {
    clients: "Клиенты",
    courses: "Курсы",
    applications: "Приложения",
    commerce: "Продукты и оплата",
    marketing: "Контент и привлечение",
    service: "Мессенджеры",
    knowledge: "Документация и инструменты",
    external: "Сервисы",
    external_projects: "Сторонние проекты",
  };
  const tabs = Array.from(document.querySelectorAll(".hub-tabs [data-section]"));
  const panel = document.querySelector("#hub-panel");
  const viewButtons = [...document.querySelectorAll(".hub-views [data-layout]")];
  const status = document.querySelector("#hub-status");
  const recovery = document.querySelector("#hub-recovery");
  const favoritesKey = "edabalans-admin-hub-favorites";
  const defaultFavorites = ["/admin/strength", "/admin/dqs", "https://похудение-это-есть.рф/lk", "/admin/client-board/"];
  let favorites;
  const pageParams = new URLSearchParams(location.search);
  const managedApplications = pageParams.get("applications") === "managed";
  const targetClient = pageParams.get("user") || "";
  const carriesClient = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(targetClient);
  const applicationPaths = new Set(["/admin/dqs", "/admin/strength", "/admin/metabolism"]);
  const clientPaths = new Set([...applicationPaths, "/admin/client-board/", "/admin/client-diary", "/admin/marketing"]);
  let selected = tabs.find(tab => tab.dataset.section === pageParams.get("section")) || tabs[0];
  let entries = null;
  let registry = null;

  function readFavorites() {
    try {
      const saved = JSON.parse(localStorage.getItem(favoritesKey));
      if (Array.isArray(saved)) return new Set(saved);
    } catch { /* The catalog still works when storage is unavailable. */ }
    const defaults = defaultFavorites.map(path => {
      const target = safeLink(path);
      return entries.find(entry => safeLink(entry.url)?.href === target?.href)?.url;
    });
    return new Set(defaults.filter(Boolean));
  }

  function sectionFor(entry) {
    if (entry.hub_section) return entry.hub_section;
    if (entry.category === "knowledge") return "technical";
    if (entry.category === "external" || entry.category === "external_projects") return "personal";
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
    const workspace = safeLink(entry.url);
    const isAdminLink = workspace?.origin === location.origin;
    const needsClient = isAdminLink && carriesClient && clientPaths.has(workspace.pathname);
    const opensManagedApp = isAdminLink && managedApplications && applicationPaths.has(workspace.pathname);
    const url = needsClient || opensManagedApp ? workspace : safeLink(entry.hub_url || entry.url);
    if (!url) return null;
    if (needsClient && !url.searchParams.has("user")) url.searchParams.set("user", targetClient);
    const item = element("li", "hub-card-item");
    const anchor = element("a", "hub-card");
    anchor.href = url.href;
    if (url.origin !== location.origin) {
      anchor.target = "_blank";
      anchor.rel = "noopener noreferrer";
    }

    const icon = element("span", "hub-card-icon", entry.icon);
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
    const favorite = element("button", "hub-favorite ed-favorite-star");
    const star = chevron.cloneNode(true);
    star.removeAttribute("class");
    star.firstElementChild.setAttribute("href", "/assets/ui-icons/lucide.svg#star");
    favorite.append(star);
    favorite.type = "button";
    favorite.dataset.favorite = entry.url;
    const label = entry.hub_label || entry.label;
    function updateStar() {
      const active = favorites.has(entry.url);
      favorite.setAttribute("aria-label", `Избранное: ${label}`);
      favorite.setAttribute("aria-pressed", String(active));
      favorite.title = active ? "Убрать из избранного" : "Добавить в избранное";
    }
    updateStar();
    favorite.addEventListener("click", () => {
      if (favorites.has(entry.url)) favorites.delete(entry.url);
      else favorites.add(entry.url);
      try {
        localStorage.setItem(favoritesKey, JSON.stringify([...favorites]));
      } catch {
        status.textContent = "Избранное доступно до обновления страницы.";
      }
      if (selected.dataset.section === "favorites") {
        const index = [...panel.querySelectorAll(".hub-favorite")].indexOf(favorite);
        render();
        const buttons = panel.querySelectorAll(".hub-favorite");
        (buttons[Math.min(index, buttons.length - 1)] || selected).focus();
      } else updateStar();
    });
    item.append(anchor, favorite);
    if (entry.wiki_url && !entry.url.startsWith("/admin/knowledge-base")) {
      const guide = element("a", "hub-guide", "Wiki");
      guide.href = entry.wiki_url;
      guide.setAttribute("aria-label", `Документация: ${label}`);
      item.classList.add("hub-card-with-guide");
      item.append(guide);
    }
    return item;
  }

  function renderTechnicalNavigation() {
    const nav = element("nav", "hub-technical-nav");
    nav.setAttribute("aria-label", "Техническое");
    const showModules = pageParams.get("view") === "modules";
    for (const [label, url, current] of [
      ["Рабочие ссылки", "/admin?section=technical", !showModules],
      ["Без отдельного экрана", "/admin?section=technical&view=modules", showModules],
    ]) {
      const link = element("a", "hub-button", label);
      link.href = url;
      if (current) link.setAttribute("aria-current", "page");
      nav.append(link);
    }
    panel.append(nav);
  }

  function renderModuleList() {
    const {modules, without_workspace: items} = registry;
    const linkCount = new Set(entries.map(entry => entry.url)).size;
    const group = element("section", "hub-group hub-module-list");
    group.append(
      element("h2", "", "Без отдельного экрана"),
      element("p", "hub-status", `В реестре ${modules.length + items.length} модулей. У ${modules.length} модулей есть рабочие ссылки, всего ${linkCount}. Ниже — остальные ${items.length}.`),
    );
    const list = element("ul", "hub-module-items");
    for (const item of items) {
      const row = element("li");
      row.append(element("strong", "", item.title), element("small", "", item.reason));
      if (item.summary) row.append(element("span", "", item.summary));
      list.append(row);
    }
    group.append(list);
    panel.append(group);
  }

  function render() {
    panel.setAttribute("aria-labelledby", selected.id);
    if (!entries) return;
    panel.replaceChildren();
    const isTechnical = selected.dataset.section === "technical";
    const showModules = isTechnical && pageParams.get("view") === "modules";
    panel.classList.toggle("hub-show-modules", showModules);
    if (isTechnical) renderTechnicalNavigation();
    if (showModules) {
      renderModuleList();
      panel.hidden = false;
      return;
    }
    if (selected.dataset.section === "favorites") {
      const list = element("ul", "hub-grid");
      for (const key of favorites) {
        const entry = entries.find(item => item.url === key);
        const card = entry && makeCard(entry);
        if (card) list.append(card);
      }
      if (list.children.length) {
        const group = element("div", "hub-group");
        group.append(list);
        panel.append(group);
      } else panel.append(element("p", "hub-status", "Нажмите звёздочку рядом с нужным экраном, чтобы добавить его сюда."));
      panel.hidden = false;
      return;
    }
    const items = entries.filter(entry => sectionFor(entry) === selected.dataset.section);
    for (const [category, title] of Object.entries(categories)) {
      const cards = items.filter(item => (item.hub_category || item.category) === category)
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
    if (tab.dataset.section === "favorites") url.searchParams.delete("section");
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
      const endpoint = pageParams.get("view") === "modules"
        ? "/admin/api/navigation?include_unlisted=true"
        : "/admin/api/navigation";
      const reply = await fetch(endpoint, {credentials: "same-origin", cache: "no-store"});
      if (reply.status === 401) {
        location.replace("/admin");
        return;
      }
      if (!reply.ok) throw new Error("navigation unavailable");
      registry = await reply.json();
      entries = registry.modules.flatMap(module => module.admin_catalog || []);
      favorites = readFavorites();
      status.textContent = "";
      render();
    } catch {
      status.textContent = "Каталог пока недоступен.";
      recovery.hidden = false;
    }
  }

  const logoutButton = document.querySelector("#hub-logout");
  const logoutDialog = document.querySelector("#hub-logout-dialog");

  async function logout() {
    const button = logoutButton;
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
  logoutButton.addEventListener("click", () => {
    logoutDialog.showModal();
  });
  logoutDialog.addEventListener("close", () => {
    logoutButton.focus();
    if (logoutDialog.returnValue === "logout") logout();
    logoutDialog.returnValue = "";
  });
  logoutDialog.addEventListener("click", event => {
    if (event.target === logoutDialog) logoutDialog.close();
  });
  selectTab(selected);
  load();
})();
