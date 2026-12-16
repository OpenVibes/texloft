// ⌘K Command Palette and ? Keyboard Shortcuts sheet.

import { get } from "./api.js";
import { state, updateSettings, isAdmin } from "./state.js";
import { h, fill, icon, dialog, debounce, MOD } from "./ui.js";

let cachedProjects = null;

export function invalidatePaletteCache() {
  cachedProjects = null;
}

export function openPalette({ navigate, onScan, onNewDoc }) {
  const before = document.activeElement;
  let items = [];
  let sel = 0;

  const listEl = h("div.palette-list", { role: "listbox" });
  const inp = h("input", {
    type: "text",
    placeholder: "Jump to a document, file, shelf, or action…",
    "aria-label": "Command palette",
    oninput: debounce(() => refresh(inp.value), 90),
  });

  const close = () => {
    scrim.remove();
    document.removeEventListener("keydown", onKey, true);
    before?.focus?.({ preventScroll: true });
  };

  const runSelected = () => {
    const it = items[sel];
    if (!it) return;
    close();
    it.fn();
  };

  const render = () => {
    fill(listEl);
    if (!items.length) {
      listEl.append(h("div.mut.pad-sm", "No matches."));
      return;
    }
    let lastGroup = "";
    items.forEach((it, idx) => {
      if (it.group !== lastGroup) {
        lastGroup = it.group;
        listEl.append(h("div.palette-group", it.group));
      }
      const btn = h("button.palette-item" + (idx === sel ? ".sel" : ""), {
        type: "button",
        role: "option",
        "aria-selected": String(idx === sel),
        onmouseenter: () => {
          sel = idx;
          for (const [j, el] of [...listEl.querySelectorAll(".palette-item")].entries()) {
            el.classList.toggle("sel", j === sel);
          }
        },
        onclick: () => { sel = idx; runSelected(); },
      },
        icon(it.icon || "file", 14),
        h("span.truncate", it.label),
        it.sub ? h("span.sub", it.sub) : null);
      listEl.append(btn);
    });
    listEl.querySelector(".palette-item.sel")?.scrollIntoView({ block: "nearest" });
  };

  const onKey = (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); sel = (sel + 1) % Math.max(1, items.length); render(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); sel = (sel - 1 + Math.max(1, items.length)) % Math.max(1, items.length); render(); }
    else if (e.key === "Enter") { e.preventDefault(); runSelected(); }
  };

  const buildBase = (q) => {
    const ql = q.trim().toLowerCase();
    const match = (s) => !ql || (s || "").toLowerCase().includes(ql);
    const out = [];

    // Files of open document
    if (state.openDoc?.files?.length) {
      const pid = state.openDoc.project.id;
      for (const f of state.openDoc.files) {
        if (f.state === "missing") continue;
        if (match(f.path)) {
          out.push({
            group: `Files in ${state.openDoc.project.title}`,
            icon: f.kind === "figure" ? "image" : "file",
            label: f.path,
            sub: f.kind,
            fn: () => navigate(`/p/${pid}?tab=write&file=${encodeURIComponent(f.path)}`),
          });
        }
      }
    }

    // Documents
    for (const p of (cachedProjects || [])) {
      if (match(p.title) || match(p.path) || match(p.venue) || (p.tags || []).some(match)) {
        out.push({
          group: "Documents",
          icon: "book",
          label: p.title,
          sub: p.kind,
          fn: () => navigate(`/p/${p.id}`),
        });
      }
    }

    // Shelves
    for (const s of (state.shelves || [])) {
      if (match(s.name)) {
        out.push({
          group: "Shelves",
          icon: "shelf",
          label: s.name,
          sub: `${s.projects} docs`,
          fn: () => navigate(`/?shelf=${s.id}`),
        });
      }
    }

    // Navigation & Actions
    const actions = [
      { label: "New document", icon: "plus", sub: "Template or zip", fn: () => onNewDoc?.() },
      { label: "Scan computers now", icon: "scan", fn: () => onScan?.() },
      { label: "Go to Library", icon: "book", sub: "g l", fn: () => navigate("/") },
      { label: "Go to Search", icon: "search", sub: "g s", fn: () => navigate("/search") },
      { label: "Go to Clean-up", icon: "broom", sub: "g c", fn: () => navigate("/clean") },
      { label: "Go to Computers", icon: "monitor", sub: "g m", fn: () => navigate("/computers") },
      { label: "Settings", icon: "sliders", fn: () => navigate("/settings") },
      { label: "AI access & API keys", icon: "key", fn: () => navigate("/ai-access") },
      { label: "Activity log", icon: "clock", fn: () => navigate("/activity") },
      { label: "Storage", icon: "db", fn: () => navigate("/storage") },
      ...(isAdmin() ? [{ label: "People & server", icon: "users", fn: () => navigate("/people") }] : []),
      {
        label: state.settings.theme === "paper" ? "Switch to Dark theme" : "Switch to Paper theme",
        icon: state.settings.theme === "paper" ? "moon" : "sun",
        fn: () => updateSettings({ theme: state.settings.theme === "paper" ? "dark" : "paper" }),
      },
      { label: "Keyboard shortcuts", icon: "info", sub: "?", fn: () => openShortcutsDialog() },
    ];
    for (const a of actions) {
      if (match(a.label)) out.push({ group: "Actions", ...a });
    }
    return out.slice(0, 40);
  };

  const refresh = async (q) => {
    items = buildBase(q);
    sel = 0;
    render();
    if (!cachedProjects) {
      try {
        const r = await get("/projects?limit=200");
        cachedProjects = r.projects || [];
        items = buildBase(inp.value);
        sel = 0;
        render();
      } catch { cachedProjects = []; }
    }
  };

  const box = h("div.palette-box", { role: "dialog", "aria-modal": "true", "aria-label": "Command palette" },
    h("div.palette-in-wrap", icon("search", 16), inp, h("kbd", "Esc")),
    listEl);
  const scrim = h("div.scrim", { onmousedown: (e) => { if (e.target === scrim) close(); } }, box);
  document.body.append(scrim);
  document.addEventListener("keydown", onKey, true);
  inp.focus();
  refresh("");
}

export function openShortcutsDialog() {
  const rows = [
    ["Global", `${MOD}K`, "Open command palette"],
    ["Global", "?", "Show keyboard shortcuts"],
    ["Global", "g l", "Go to Library"],
    ["Global", "g s", "Go to Search"],
    ["Global", "g c", "Go to Clean-up"],
    ["Global", "g m", "Go to Computers"],
    ["Library", "/", "Focus filter search"],
    ["Library", "Shift / ⌘ click", "Select multiple documents"],
    ["Editor", `${MOD}S`, "Save file (and build if build-on-save is on)"],
    ["Editor", `${MOD}↵`, "Save and build now"],
    ["Editor", `${MOD}F`, "Find in file"],
    ["Editor", `${MOD}/`, "Toggle % comment"],
    ["Editor", "Ctrl+Space", "Trigger completion"],
    ["PDF", "Double-click page", "Jump to source line in Write (SyncTeX)"],
  ];
  dialog({
    title: "Keyboard shortcuts",
    cls: "sm",
    body: h("table.plain-table",
      h("tbody", rows.map(([sec, key, desc]) =>
        h("tr",
          h("td.mut", { style: { width: "76px", fontSize: "12px" } }, sec),
          h("td", { style: { width: "120px" } }, h("kbd", key)),
          h("td", desc))))),
    actions: [{ label: "Close", main: true }],
  });
}
