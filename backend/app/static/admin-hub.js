(() => {
  "use strict";

  const categories = {
    clients: "Клиенты",
    courses: "Курсы и публикации",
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
  if (pageParams.get("section") === "technical") {
    location.replace("/admin/knowledge-base?view=" + (pageParams.get("view") === "modules" ? "map" : "guide"));
    return;
  }
  let selected = tabs.find(tab => tab.dataset.section === pageParams.get("section")) || tabs[0];
  let entries = null;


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
    anchor.append(icon, copy);
    const favorite = element("button", "hub-favorite ed-favorite-star");
    const star = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    star.setAttribute("viewBox", "0 0 24 24");
    star.setAttribute("aria-hidden", "true");
    const starUse = document.createElementNS("http://www.w3.org/2000/svg", "use");
    starUse.setAttribute("href", "/assets/ui-icons/lucide.svg#star");
    star.append(starUse);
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
      const guide = element("a", "hub-guide", "?");
      guide.href = entry.wiki_url;
      guide.setAttribute("aria-label", `Документация: ${label}`);
      guide.title = `Документация: ${label}`;
      item.classList.add("hub-card-with-guide");
      item.append(guide);
    }
    return item;
  }

  function render() {
    panel.setAttribute("aria-labelledby", selected.id);
    if (!entries) return;
    panel.replaceChildren();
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
    if (tab.dataset.section === "technical") {
      location.assign("/admin/knowledge-base?view=guide");
      return;
    }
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
      const endpoint = "/admin/api/navigation";
      const reply = await fetch(endpoint, {credentials: "same-origin", cache: "no-store"});
      if (reply.status === 401) {
        location.replace("/admin");
        return;
      }
      if (!reply.ok) throw new Error("navigation unavailable");
      const registry = await reply.json();
      entries = registry.modules.flatMap(module => module.admin_catalog || [])
        .filter(entry => !entry.url.startsWith("/admin/knowledge-base"));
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
