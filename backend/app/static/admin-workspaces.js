(() => {
  "use strict";

  const workspaces = [
    ["admin", "Админка", "/admin"],
    ["clients", "Клиенты", "/admin/client-board/"],
    ["bots", "Боты", "/admin/messaging"],
  ];

  for (const heading of document.querySelectorAll("[data-admin-workspace]")) {
    const current = heading.dataset.adminWorkspace;
    const switcher = document.createElement("details");
    switcher.className = "admin-workspaces";
    const summary = document.createElement("summary");
    const nav = document.createElement("nav");
    nav.setAttribute("aria-label", "Рабочие пространства");
    for (const [id, label, href] of workspaces) {
      const link = document.createElement("a");
      link.textContent = label;
      link.href = href;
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
  for (const header of document.querySelectorAll("[data-admin-header]")) {
    const row = header.querySelector("[data-admin-header-row]");
    const sections = header.querySelector("[data-admin-sections]");
    const links = Array.from(header.querySelectorAll("[data-admin-overflow]"));
    const compact = matchMedia("(max-width: 1050px)");
    const menu = document.createElement("details");
    menu.className = "admin-header-menu";
    const trigger = document.createElement("summary");
    trigger.textContent = "⋯";
    trigger.setAttribute("aria-label", "Другие действия");
    const panel = document.createElement("div");
    panel.className = "admin-header-more";
    menu.append(trigger, panel);
    row.append(menu, ...header.querySelectorAll("[data-admin-terminal]"));
    const locations = links.map(link => {
      const anchor = document.createComment("admin-header-action");
      link.before(anchor);
      return anchor;
    });

    function adapt() {
      header.toggleAttribute("data-compact", compact.matches);
      menu.hidden = !compact.matches || links.length === 0;
      menu.open = false;
      if (sections) sections.open = !compact.matches;
      links.forEach((link, index) => {
        if (compact.matches) panel.append(link);
        else locations[index].after(link);
      });
    }

    if (sections) {
      const label = sections.querySelector("summary");
      const tabs = sections.querySelector('[role="tablist"]');
      const updateLabel = () => {
        const tab = tabs.querySelector('[aria-selected="true"]');
        if (tab) {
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
      for (const details of [menu, sections]) {
        if (details?.open && (details !== sections || compact.matches) && !details.contains(event.target)) details.open = false;
      }
    });
    document.addEventListener("keydown", event => {
      if (event.key !== "Escape" || document.querySelector("dialog[open]")) return;
      const details = [menu, compact.matches ? sections : null].find(item => item?.open);
      if (details) {
        details.open = false;
        details.querySelector("summary").focus();
      }
    });

    compact.addEventListener("change", adapt);
    adapt();
  }
})();
