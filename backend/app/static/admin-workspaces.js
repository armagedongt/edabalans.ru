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
})();
