(() => {
  "use strict";

  const workspaces = [
    ["admin", "Админка", "/admin"],
    ["clients", "CRM", "/admin/client-board/"],
    ["wiki", "Wiki", "/admin/knowledge-base"],
    ["editorial", "Редактура", "/admin/editorial"],
    ["post-order", "Порядок постов", "/admin/post-order"],
    ["pricing", "Продукты и цены", "/admin/products"],
    ["finance", "Финансовая модель", "/finance"],
    ["marketing", "Маркетинг", "/admin/marketing"],
    ["bots", "Боты", "/admin/messaging"],
    ["training", "Мои тренировки", "/admin/endurance/"],
    ["health", "Здоровье", "/admin/personal/health"],
  ];

  for (const heading of document.querySelectorAll("[data-admin-workspace]")) {
    const current = heading.dataset.adminWorkspace;
    const client = current === "marketing" ? new URLSearchParams(location.search).get("user") : null;
    const switcher = document.createElement("details");
    switcher.className = "admin-workspaces";
    const summary = document.createElement("summary");
    const nav = document.createElement("nav");
    nav.setAttribute("aria-label", "Рабочие пространства");
    for (const [id, label, href] of workspaces) {
      const link = document.createElement("a");
      link.textContent = label;
      link.href = id === "clients" && /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(client || "")
        ? `${href}?user=${encodeURIComponent(client)}` : href;
      if (id === current) link.setAttribute("aria-current", "page");
      nav.append(link);
    }
    heading.before(switcher);
    summary.append(heading);
    switcher.append(summary, nav);
    document.addEventListener("pointerdown", event => {
      if (switcher.open && !switcher.contains(event.target)) switcher.open = false;
    });
    document.addEventListener("keydown", event => {
      if (event.key === "Escape" && switcher.open) {
        switcher.open = false;
        summary.focus();
      }
    });
  }
  for (const header of document.querySelectorAll("[data-admin-header]:not([data-admin-guide-only])")) {
    const row = header.querySelector("[data-admin-header-row]");
    const sections = header.querySelector("[data-admin-sections]");
    const compact = matchMedia(header.classList.contains("product-workspace") ? "(max-width: 1100px)" : "(max-width: 950px)");
    row.append(...header.querySelectorAll("[data-admin-terminal]"));

    function adapt() {
      header.toggleAttribute("data-compact", compact.matches);
      if (sections) sections.open = !compact.matches;
    }

    if (sections) {
      const label = sections.querySelector("summary");
      const tabs = sections.querySelector('[role="tablist"]');
      const updateLabel = () => {
        const tab = tabs.querySelector('[aria-selected="true"]');
        if (tab && !sections.hasAttribute("data-fixed-label")) {
          const shortLabels = { project: "Проект", technical: "Техника" };
          label.textContent = shortLabels[tab.dataset.section] || tab.textContent;
        }
      };
      new MutationObserver(updateLabel).observe(tabs, {subtree:true, attributes:true, attributeFilter:["aria-selected"]});
      tabs.addEventListener("click", event => {
        if (compact.matches && event.target.closest('[role="tab"]')) {
          sections.open = false;
          label.focus();
        }
      });
      updateLabel();
    }

    document.addEventListener("pointerdown", event => {
      if (document.querySelector("dialog[open]")) return;
      for (const details of [sections]) {
        if (details?.open && (details !== sections || compact.matches) && !details.contains(event.target)) details.open = false;
      }
    });
    document.addEventListener("keydown", event => {
      if (event.key !== "Escape" || document.querySelector("dialog[open]")) return;
      const details = compact.matches && sections?.open ? sections : null;
      if (details) {
        details.open = false;
        details.querySelector("summary").focus();
      }
    });

    compact.addEventListener("change", adapt);
    adapt();
  }

  const tools = document.querySelector("[data-admin-header] [data-admin-tools]");
  const route = location.pathname;
  if (tools && (route.startsWith("/admin/") || route === "/finance")
      && route !== "/admin/knowledge-base") {
    const workspace = new URL(location.href);
    if (route === "/admin/client-diary" && !workspace.searchParams.has("view")) {
      workspace.searchParams.set("view", "apps");
    }
    fetch("/admin/api/navigation", {credentials: "same-origin"})
      .then(reply => reply.ok ? reply.json() : null)
      .then(data => {
        const entry = data?.modules.flatMap(module => module.admin_catalog).find(item => {
          if (!item.wiki_url) return false;
          const target = new URL(item.url, location.origin);
          return target.origin === location.origin && target.pathname === route
            && [...target.searchParams].every(([key, value]) => workspace.searchParams.get(key) === value);
        });
        if (!entry) return;
        const link = document.createElement("a");
        link.className = "admin-workspace-guide";
        link.href = entry.wiki_url;
        link.textContent = "Wiki";
        link.setAttribute("aria-label", `Документация: ${entry.label}`);
        tools.append(link);
      })
      .catch(() => { /* The catalog still links to the guide. */ });
  }
})();
