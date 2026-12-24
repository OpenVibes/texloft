// Library screen (#/): shelves to pick from and drop onto, one slim toolbar, documents standing on boards as stacks of
// their revisions (or a plain list), multi-select, suggestions, templates & zip import.

import { get, post, patch, del, uploadForm, qs, live } from "../api.js";
import { state, prefs, refreshShellData } from "../state.js";
import { invalidatePaletteCache } from "../palette.js";
import {
  h, fill, btn, ibtn, icon, input, select, field, segmented, dialog, ask, toast, fail,
  popover, closePopover, toggled, menu, coverStack, sheetFace, blankSheet, pickFolderDialog, ago, deadlinePhrase, plural, debounce,
  KINDS, STATUSES, STATUS_LABEL,
} from "../ui.js";
import { openAddComputerDialog, renderInlineAddComputer } from "./computers.js";

export function renderLibrary(mount, { navigate, query }) {
  let destroyed = false;
  let viewMode = prefs.get("library.view", "grid"); // "grid" | "list"
  let projects = [];
  let facets = { kinds: {}, statuses: {}, tags: {}, pdf: {}, shared: 0, hidden: 0 };
  let total = 0;
  let nextCursor = null;
  let loading = false;

  // The shelf that was open last opens again, unless the address asks for something else.
  const known = (id) => (state.shelves || []).some((s) => s.id === id);
  const lastShelf = Object.keys(query).length ? null : prefs.get("library.shelf", null);

  const filters = {
    q: query.q || "",
    kind: query.kind || "",
    status: query.status || "",
    shelf: query.shelf ? Number(query.shelf) : known(lastShelf) ? lastShelf : null,
    computer: query.computer ? Number(query.computer) : null,
    tag: query.tag || "",
    pdf: query.pdf || "",
    scope: query.hidden === "1" ? "hidden" : query.starred === "1" ? "starred" : query.shared === "1" ? "shared" : "",
    sort: query.sort || prefs.get("library.sort", "updated"),
  };

  const selectedIds = new Set();
  let lastClickedIdx = -1;
  let openStack = null; // the project whose revisions are laid out: { id, versions | null }

  const shelvesSlot = h("div");
  const filterSlot = h("div");
  const bulkSlot = h("div");
  const listSlot = h("div");
  const moreSlot = h("div.row", { style: { justifyContent: "center", marginTop: "20px" } });

  const page = h("div.page.library",
    shelvesSlot,
    filterSlot,
    bulkSlot,
    listSlot,
    moreSlot);
  fill(mount, page);

  function pickShelf(id) {
    filters.shelf = id;
    prefs.set("library.shelf", id);
    history.replaceState(null, "", id === null ? "#/" : `#/?shelf=${id}`);
    openStack = null;
    selectedIds.clear();
    renderShelves();
    renderFilters();
    loadProjects();
  }

  // Up to three first pages standing on the shelf, so a shelf shows at a glance what is on it.
  function shelfSheets(covers, count) {
    const n = Math.min(3, count);
    return h("span.shelf-sheets", { "aria-hidden": "true" },
      Array.from({ length: n }, (_, i) => h("span.mini-sheet",
        covers[i] ? h("img", { src: covers[i], alt: "", loading: "lazy", onerror: (e) => e.target.remove() }) : null)));
  }

  function shelfTab({ id, name, count, covers }) {
    const on = filters.shelf === id;
    const tab = h("button.shelf-tab" + (on ? ".active" : ""), {
      type: "button",
      role: "tab",
      title: `${name} · ${plural(count, "document")}`,
      "aria-selected": String(on),
      onclick: () => pickShelf(id),
    }, shelfSheets(covers, count), h("span.shelf-plate", h("span.truncate", name)));
    if (id === null) return tab;
    const carries = (e) => e.dataTransfer.types.includes("application/x-texloft-projects");
    tab.addEventListener("dragover", (e) => { if (carries(e)) { e.preventDefault(); tab.classList.add("drop-over"); } });
    tab.addEventListener("dragleave", () => tab.classList.remove("drop-over"));
    tab.addEventListener("drop", async (e) => {
      tab.classList.remove("drop-over");
      const raw = e.dataTransfer.getData("application/x-texloft-projects");
      if (!raw) return;
      e.preventDefault();
      const ids = JSON.parse(raw);
      try {
        await post(`/shelves/${id}/projects`, { add: ids });
        toast(`Added ${plural(ids.length, "document")} to ${name}.`);
        await refreshShellData();
        renderShelves();
        loadProjects();
      } catch (err) { fail(err); }
    });
    return tab;
  }

  function renderShelves() {
    if (filters.shelf !== null && !known(filters.shelf)) return pickShelf(null);
    const scrolled = shelvesSlot.firstElementChild?.scrollLeft || 0;
    const recent = (state.home?.recent || []).map((p) => p.cover_url).filter(Boolean);
    fill(shelvesSlot, h("div.shelf-bar", { role: "tablist", "aria-label": "Shelves" },
      shelfTab({ id: null, name: "All documents", count: state.home?.counts?.projects || 0, covers: recent }),
      (state.shelves || []).map((s) => shelfTab({ id: s.id, name: s.name, count: s.projects || 0, covers: s.covers || [] })),
      h("button.shelf-tab.add", { type: "button", title: "New shelf", "aria-label": "New shelf", onclick: () => openShelfDialog(null) },
        h("span.shelf-sheets", h("span.mini-sheet", icon("plus", 14))),
        h("span.shelf-plate", "New shelf"))));
    const now = shelvesSlot.firstElementChild;
    now.scrollLeft = scrolled;
    const active = now.querySelector(".shelf-tab.active");
    if (active && (active.offsetLeft < now.scrollLeft || active.offsetLeft + active.offsetWidth > now.scrollLeft + now.clientWidth)) {
      now.scrollLeft = active.offsetLeft - 16;
    }
  }

  async function deleteShelf(shelf) {
    if (!await ask("Delete shelf?", `Remove shelf "${shelf.name}"? Documents on it stay in your library.`, "Delete")) return;
    try {
      await del(`/shelves/${shelf.id}`);
      await refreshShellData();
      pickShelf(null);
    } catch (e) { fail(e); }
  }

  function openShelfDialog(existing) {
    const nameIn = input({ value: existing?.name || "", placeholder: "e.g. Fall submissions", autofocus: true });
    dialog({
      title: existing ? "Rename shelf" : "New shelf",
      cls: "sm",
      body: field("Shelf name", nameIn),
      actions: [
        { label: "Cancel" },
        {
          label: existing ? "Save" : "Create shelf",
          cls: "primary",
          main: true,
          fn: async () => {
            const name = nameIn.value.trim();
            if (!name) return false;
            const r = existing ? await patch(`/shelves/${existing.id}`, { name }) : await post("/shelves", { name });
            await refreshShellData();
            if (existing) renderShelves();
            else pickShelf(r.shelf.id);
          },
        },
      ],
    });
  }

  let searchInputEl = null;

  function renderFilters() {
    const kindOpts = [
      { value: "", label: "All kinds" },
      ...KINDS.filter((k) => k === filters.kind || facets.kinds[k] || k === "template").map((k) => ({
        value: k,
        label: `${k[0].toUpperCase() + k.slice(1)}${facets.kinds[k] ? ` (${facets.kinds[k]})` : ""}`,
      })),
    ];
    const statusOpts = [
      { value: "", label: "All statuses" },
      ...STATUSES.filter((s) => s !== "none").map((s) => ({
        value: s,
        label: `${STATUS_LABEL[s]}${facets.statuses[s] ? ` (${facets.statuses[s]})` : ""}`,
      })),
    ];
    const compOpts = [
      { value: "", label: "All computers" },
      ...(state.computers || []).map((c) => ({ value: String(c.id), label: c.name })),
    ];
    const tagOpts = [
      { value: "", label: "All tags" },
      ...Object.keys(facets.tags || {}).sort().map((t) => ({ value: t, label: `#${t} (${facets.tags[t]})` })),
    ];
    const pdfOpts = [
      { value: "", label: "Any PDF" },
      { value: "fresh", label: "Fresh PDF" },
      { value: "stale", label: "Stale PDF" },
      { value: "failed", label: "Failed build" },
      { value: "missing", label: "No PDF" },
      { value: "building", label: "Building" },
    ];
    const scopeOpts = [
      { value: "", label: "Active" },
      { value: "starred", label: "Starred" },
      ...(facets.shared ? [{ value: "shared", label: `Shared (${facets.shared})` }] : []),
      ...(facets.hidden || filters.scope === "hidden" ? [{ value: "hidden", label: `Hidden (${facets.hidden})` }] : []),
    ];
    const sortOpts = [
      { value: "updated", label: "Recently changed" },
      { value: "title", label: "Title A–Z" },
      { value: "deadline", label: "Deadline" },
      { value: "size", label: "Size" },
      { value: "created", label: "Newest added" },
    ];

    // One search box for the life of the page: results arrive while someone is still typing in it.
    const typing = searchInputEl && document.activeElement === searchInputEl;
    const caret = typing ? [searchInputEl.selectionStart, searchInputEl.selectionEnd] : null;
    if (searchInputEl && !typing) searchInputEl.value = filters.q;
    searchInputEl ||= input({
      value: filters.q,
      placeholder: "Find a document…",
      "aria-label": "Filter library",
      oninput: debounce((e) => {
        filters.q = e.target.value;
        loadProjects();
      }, 180),
    });

    // Everything but the search sits behind one button, which says how many filters are on.
    const set = (key, v) => { filters[key] = v; loadProjects(); renderFilters(); };
    const on = [filters.kind, filters.status, filters.computer !== null, filters.tag, filters.pdf, filters.scope].filter(Boolean).length;
    const filterBtn = h("button.btn.filter-btn" + (on ? ".active" : ""), {
      type: "button",
      "aria-haspopup": "dialog",
      "aria-label": "Sort and filter",
      onclick: () => {
        if (toggled(filterBtn)) return;
        const pick = (opts, value, fn) => select(opts, value, (v) => { closePopover(); fn(v); });
        popover(filterBtn, h("div.stack-v.sm.pad-sm.filter-pop",
          field("Sort by", pick(sortOpts, filters.sort, (v) => { prefs.set("library.sort", v); set("sort", v); })),
          field("Kind", pick(kindOpts, filters.kind, (v) => set("kind", v))),
          field("Status", pick(statusOpts, filters.status, (v) => set("status", v))),
          field("Show", pick(scopeOpts, filters.scope, (v) => set("scope", v))),
          field("PDF", pick(pdfOpts, filters.pdf, (v) => set("pdf", v))),
          Object.keys(facets.tags || {}).length || filters.tag ? field("Tag", pick(tagOpts, filters.tag, (v) => set("tag", v))) : null,
          state.computers.length > 1 ? field("Computer", pick(compOpts, filters.computer ? String(filters.computer) : "",
            (v) => set("computer", v ? Number(v) : null))) : null), { align: "right" });
      },
    }, icon("sliders", 14), h("span.wide", "Filter"), on ? h("span.cnt", String(on)) : null);

    const shelf = (state.shelves || []).find((x) => x.id === filters.shelf);
    const newBtn = btn("New document", () => openNewDocumentDialog({
      onCreated: (p) => { invalidatePaletteCache(); refreshShellData(); navigate(`/p/${p.id}?tab=write`); },
    }), "primary", "plus");
    newBtn.setAttribute("aria-label", "New document");

    fill(filterSlot, h("div.lib-bar",
      h("div.search-box", icon("search", 14), searchInputEl),
      h("div.lib-bar-right",
        on || filters.q ? btn("Clear", () => {
          Object.assign(filters, { q: "", kind: "", status: "", computer: null, tag: "", pdf: "", scope: "" });
          searchInputEl.value = "";
          renderFilters();
          loadProjects();
        }, "ghost") : null,
        filterBtn,
        segmented([
          { value: "grid", label: "", icon: "grid" },
          { value: "list", label: "", icon: "list" },
        ], viewMode, (v) => { viewMode = v; prefs.set("library.view", v); renderProjects(); }, "View mode"),
        shelf ? ibtn("more", `Options for ${shelf.name}`, (e) => menu(e.currentTarget, [
          { label: "Rename shelf", icon: "edit", fn: () => openShelfDialog(shelf) },
          { label: "Delete shelf", icon: "trash", cls: "danger", fn: () => deleteShelf(shelf) },
        ], { align: "right" })) : null,
        newBtn)));
    if (typing) { searchInputEl.focus(); searchInputEl.setSelectionRange(...caret); }
  }

  function renderBulkBar() {
    if (!selectedIds.size) { fill(bulkSlot); return; }
    const ids = [...selectedIds];
    fill(bulkSlot, h("div.bulk-bar",
      h("span.mono", plural(ids.length, "selected")),
      ids.length >= 2 ? btn("Merge…", () => openMergeDialog(ids), "sm", "merge") : null,
      btn("Add to shelf…", () => openAddToShelfDialog(ids), "sm", "shelf"),
      filters.shelf !== null ? btn("Take off this shelf", async () => {
        try {
          await post(`/shelves/${filters.shelf}/projects`, { remove: ids });
          selectedIds.clear();
          await refreshShellData();
          renderShelves();
          loadProjects();
        } catch (e) { fail(e); }
      }, "sm") : null,
      btn(filters.scope === "hidden" ? "Unhide" : "Hide", async () => {
        const hide = filters.scope !== "hidden";
        for (const id of ids) await patch(`/projects/${id}`, { hidden: hide });
        selectedIds.clear();
        toast(hide ? `Hid ${plural(ids.length, "document")}.` : `Restored ${plural(ids.length, "document")}.`);
        invalidatePaletteCache();
        loadProjects();
      }, "sm"),
      btn("Clear selection", () => { selectedIds.clear(); renderBulkBar(); renderProjects(); }, "sm ghost", null, { style: { marginLeft: "auto" } })));
  }

  function openMergeDialog(ids) {
    const picked = projects.filter((p) => ids.includes(p.id));
    let targetId = picked[0]?.id || ids[0];
    const list = h("div.stack-v.sm", picked.map((p) => h("label.row", { style: { cursor: "pointer", padding: "6px 8px", border: "1px solid var(--line)", borderRadius: "5px" } },
      h("input", {
        type: "radio",
        name: "merge-into",
        checked: p.id === targetId,
        onchange: () => { targetId = p.id; },
      }),
      h("span.serif", p.title),
      h("span.mut.mono", { style: { marginLeft: "auto", fontSize: "12px" } }, `${p.versions_count}v`))));

    dialog({
      title: "Merge documents",
      subtitle: "All versions will be combined under the chosen document. Files on disk stay where they are.",
      cls: "sm",
      body: list,
      actions: [
        { label: "Cancel" },
        {
          label: "Merge",
          cls: "primary",
          main: true,
          fn: async () => {
            const res = await post("/projects/merge", { project_ids: ids, into: targetId });
            selectedIds.clear();
            invalidatePaletteCache();
            await refreshShellData();
            loadProjects();
            // Offer undo via latest activity item
            const act = await get("/activity?limit=5").catch(() => null);
            const mergeAct = act?.activity?.find((a) => a.can_undo && !a.undone && a.action.includes("merge"));
            toast(`Merged into "${res.project.title}".`, mergeAct ? {
              ms: 8000,
              action: {
                label: "Undo",
                fn: async () => {
                  await post(`/activity/${mergeAct.id}/undo`, {});
                  toast("Merge undone.");
                  invalidatePaletteCache();
                  await refreshShellData();
                  loadProjects();
                },
              },
            } : {});
          },
        },
      ],
    });
  }

  function openAddToShelfDialog(ids) {
    if (!state.shelves.length) {
      toast("Create a shelf first.");
      return openShelfDialog(null);
    }
    let shelfId = state.shelves[0].id;
    dialog({
      title: `Add ${plural(ids.length, "document")} to shelf`,
      cls: "sm",
      body: field("Shelf", select(state.shelves.map((s) => ({ value: String(s.id), label: s.name })), String(shelfId), (v) => { shelfId = Number(v); })),
      actions: [
        { label: "Cancel" },
        {
          label: "Add",
          cls: "primary",
          main: true,
          fn: async () => {
            await post(`/shelves/${shelfId}/projects`, { add: ids });
            selectedIds.clear();
            await refreshShellData();
            renderShelves();
            renderBulkBar();
            loadProjects();
            toast("Added to shelf.");
          },
        },
      ],
    });
  }

  function handleCardClick(e, p, idx) {
    if (e.shiftKey && lastClickedIdx >= 0) {
      e.preventDefault();
      const [lo, hi] = [Math.min(lastClickedIdx, idx), Math.max(lastClickedIdx, idx)];
      for (let i = lo; i <= hi; i++) selectedIds.add(projects[i].id);
      renderBulkBar();
      renderProjects();
      return;
    }
    if (e.metaKey || e.ctrlKey) {
      e.preventDefault();
      if (selectedIds.has(p.id)) selectedIds.delete(p.id);
      else selectedIds.add(p.id);
      lastClickedIdx = idx;
      renderBulkBar();
      renderProjects();
      return;
    }
    lastClickedIdx = idx;
    navigate(`/p/${p.id}`);
  }

  function startDrag(e, p) {
    const ids = selectedIds.has(p.id) ? [...selectedIds] : [p.id];
    e.dataTransfer.setData("application/x-texloft-projects", JSON.stringify(ids));
    e.dataTransfer.effectAllowed = "copy";
  }

  function toggleSelected(p, idx) {
    if (selectedIds.has(p.id)) selectedIds.delete(p.id); else selectedIds.add(p.id);
    lastClickedIdx = idx;
    renderBulkBar();
    renderProjects();
  }

  // On a shelf, papers for the same conference or journal stand together.
  function byVenue(list) {
    if (filters.shelf === null) return list;
    const groups = new Map();
    list.forEach((p) => {
      const k = p.venue ? p.venue.trim().toLowerCase() : `#${p.id}`;
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(p);
    });
    return [...groups.values()].flat();
  }

  const statusWord = (p) => p.status && p.status !== "none"
    ? h("span", { class: `status-word s-${p.status}` }, STATUS_LABEL[p.status] || p.status) : null;

  // Only a deadline that is close and still ahead is worth a word.
  function dueSoon(p) {
    const phrase = deadlinePhrase(p.deadline);
    return phrase === "today" || phrase === "tomorrow" || /^in ([1-9]|1[0-4]) days$/.test(phrase || "")
      ? h("span.warn-text", `Due ${phrase}`) : null;
  }

  const revisions = (n) => plural(n, "revision");

  function renderList() {
    const venues = filters.shelf !== null && projects.some((p) => p.venue);
    fill(listSlot, h("table.doc-table",
      h("thead", h("tr",
        h("th", { style: { width: "28px" } }),
        h("th", "Document"),
        venues ? h("th.hide-sm", "Conference") : null,
        h("th.hide-sm", "Revisions"),
        h("th", "Changed"))),
      h("tbody", projects.map((p, idx) => {
        const sel = selectedIds.has(p.id);
        return h("tr", {
          class: sel ? "selected" : "",
          draggable: true,
          ondragstart: (e) => startDrag(e, p),
          onclick: (e) => handleCardClick(e, p, idx),
        },
          h("td", h("input", {
            type: "checkbox",
            checked: sel,
            "aria-label": `Select ${p.title}`,
            onclick: (e) => { e.stopPropagation(); toggleSelected(p, idx); },
          })),
          h("td", h("div.t-line", { title: p.path || "" },
            p.starred ? h("span.accent-text", icon("starFill", 12)) : null,
            h("span.t-title", p.title),
            statusWord(p),
            p.role !== "owner" ? h("span.faint", `from ${p.owner_name || "someone"}`) : null)),
          venues ? h("td.hide-sm.mut", p.venue || "") : null,
          h("td.hide-sm.mut.num", String(p.versions_count || 1)),
          h("td.mut.nowrap", ago(p.updated_at)));
      }))));
  }

  function renderBoards() {
    const plates = filters.shelf !== null && projects.some((p) => p.venue);
    const venueOf = (p) => (p?.venue || "").trim().toLowerCase();
    const grid = h("div.doc-grid" + (plates ? ".plates" : ""));
    projects.forEach((p, idx) => {
      const sel = selectedIds.has(p.id);
      const open = openStack?.id === p.id;
      const first = plates && p.venue && venueOf(projects[idx - 1]) !== venueOf(p);
      const facts = [
        dueSoon(p) || statusWord(p),
        p.versions_count > 1 ? h("button.rev-btn" + (open ? ".open" : ""), {
          type: "button",
          "aria-expanded": String(open),
          title: open ? "Put the revisions back" : "Lay out the revisions",
          onclick: (e) => { e.stopPropagation(); toggleStack(p); },
          onkeydown: (e) => e.stopPropagation(),
        }, revisions(p.versions_count), icon("down", 12)) : h("span", ago(p.updated_at)),
        p.role !== "owner" ? h("span.faint", `from ${p.owner_name || "someone"}`) : null,
      ].filter(Boolean);

      grid.append(h("article.doc-card" + (sel ? ".selected" : "") + (open ? ".open" : ""), {
        tabindex: "0",
        draggable: true,
        dataset: { id: String(p.id) },
        ondragstart: (e) => startDrag(e, p),
        onclick: (e) => handleCardClick(e, p, idx),
        onkeydown: (e) => {
          if (e.key === "Enter" || e.key === " ") { e.preventDefault(); handleCardClick(e, p, idx); }
        },
      },
        h("button.sel-check", {
          type: "button",
          "aria-label": sel ? `Deselect ${p.title}` : `Select ${p.title}`,
          onclick: (e) => { e.stopPropagation(); toggleSelected(p, idx); },
        }, sel ? icon("check", 13) : null),
        h("div.doc-stand", coverStack(p)),
        h("div.doc-board", first ? h("span.venue-plate", { title: p.venue }, p.venue) : null),
        h("div.doc-meta",
          h("div.doc-title", { title: p.title }, p.starred ? h("span.accent-text", { title: "Starred" }, icon("starFill", 12), " ") : null, p.title),
          h("div.doc-sub", facts))));

      if (open) grid.append(revisionTray(p));
    });
    fill(listSlot, grid);
  }

  // The stack taken apart: every revision side by side, the latest first.
  function revisionTray(p) {
    const vs = openStack.versions;
    return h("section.rev-tray", { "aria-label": `Revisions of ${p.title}` },
      h("div.rev-head",
        h("span.serif.truncate", p.title),
        h("span.grow"),
        btn("Compare", () => navigate(`/p/${p.id}?tab=versions`), "sm ghost", "columns"),
        ibtn("x", "Put the revisions back", () => toggleStack(p), "sm")),
      h("div.rev-row", { tabindex: "-1" }, !vs ? h("div.mut", "Opening the stack…") : vs.map((v, i) => {
        const main = v.id === p.main_version_id;
        return h("button.rev-sheet" + (main ? ".top" : ""), {
          type: "button",
          title: [v.title, v.change_note].filter(Boolean).join("\n"),
          style: { "--i": Math.min(i, 12) },
          onclick: () => navigate(main ? `/p/${p.id}` : `/p/${p.id}?tab=read&version=${v.id}`),
        },
          h("span.rev-face", sheetFace({ title: v.title, cover_url: v.cover_url, foot: v.words ? `${v.words.toLocaleString()} words` : null })),
          h("span.rev-label.truncate", main && v.label === "Current" ? "Latest" : v.label),
          h("span.rev-sub", [v.pages ? `${v.pages} pp` : null, ago(v.modified_at)].filter(Boolean).join(" · ")));
      })));
  }

  async function toggleStack(p) {
    if (openStack?.id === p.id) {
      openStack = null;
      renderProjects();
      listSlot.querySelector(`.doc-card[data-id="${p.id}"] .rev-btn`)?.focus({ preventScroll: true });
      return;
    }
    const mine = openStack = { id: p.id, versions: null };
    try {
      const r = await get(`/projects/${p.id}`);
      if (destroyed || openStack !== mine) return;
      mine.versions = r.versions || [];
      renderProjects();
      const tray = listSlot.querySelector(".rev-tray");
      tray?.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
      listSlot.querySelector(`.doc-card[data-id="${p.id}"] .rev-btn`)?.focus({ preventScroll: true });
    } catch (e) {
      if (openStack === mine) openStack = null;
      fail(e);
    }
  }

  function renderProjects() {
    // First-run empty state: no computers and no documents
    const firstRun = !loading && !projects.length && !state.computers.length && !filters.q && !filters.kind && !filters.status && !filters.shelf;
    shelvesSlot.hidden = firstRun;
    filterSlot.hidden = firstRun;
    if (firstRun) {
      fill(listSlot, h("div.panel", { style: { maxWidth: "680px", margin: "28px auto" } },
        h("h1", "Welcome to Texloft"),
        h("p.mut.mt-sm", "Add a computer running TeX Live so Texloft can scan your LaTeX folders, group drafts, and build cleanly in a cache."),
        h("div.mt-md", renderInlineAddComputer({
          onConnected: async () => {
            await refreshShellData();
            loadProjects();
          },
        }))));
      fill(moreSlot);
      return;
    }

    if (!loading && !projects.length) {
      const filtered = filters.q || filters.kind || filters.status || filters.computer !== null || filters.tag || filters.pdf || filters.scope;
      const bare = filters.shelf !== null && !filtered;
      fill(listSlot, h("div.lib-empty",
        h("h2", bare ? "Nothing on this shelf yet" : "No documents match"),
        h("p.mut", bare ? "Drag documents onto its name above, or select some and choose Add to shelf." : "Try another word or clear the filter.")));
      fill(moreSlot);
      return;
    }

    if (viewMode === "list") renderList();
    else renderBoards();

    if (nextCursor) {
      fill(moreSlot, btn(`Load more (${total - projects.length} remaining)`, () => loadProjects(true), "sm"));
    } else {
      fill(moreSlot);
    }
  }

  async function loadProjects(append = false) {
    if (destroyed) return;
    loading = true;
    const params = {
      q: filters.q,
      kind: filters.kind,
      status: filters.status,
      shelf: filters.shelf,
      computer: filters.computer,
      tag: filters.tag,
      pdf: filters.pdf,
      starred: filters.scope === "starred" ? "1" : "",
      hidden: filters.scope === "hidden" ? "1" : "",
      shared: filters.scope === "shared" ? "1" : "",
      sort: filters.sort,
      limit: 60,
      cursor: append ? nextCursor : "",
    };
    try {
      const r = await get("/projects" + qs(params));
      if (destroyed) return;
      projects = byVenue(append ? [...projects, ...(r.projects || [])] : (r.projects || []));
      nextCursor = r.next_cursor || null;
      total = r.total || 0;
      facets = r.facets || facets;
      loading = false;
      renderFilters();
      renderBulkBar();
      renderProjects();
    } catch (e) {
      loading = false;
      fail(e);
    }
  }

  // Shortcut '/' focuses filter search
  const onKey = (e) => {
    if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || "") && !document.querySelector(".scrim")) {
      e.preventDefault();
      searchInputEl?.focus();
    }
  };
  document.addEventListener("keydown", onKey);

  // Live SSE updates
  const unsubs = [
    live.on("library.changed", () => { invalidatePaletteCache(); refreshShellData().then(() => { renderShelves(); loadProjects(); }); }),
    live.on("project.changed", () => { invalidatePaletteCache(); loadProjects(); }),
    live.on("build.finished", () => { refreshShellData().then(() => { renderShelves(); loadProjects(); }); }),
    live.on("computer.changed", () => { refreshShellData().then(() => { renderFilters(); }); }),
  ];

  if (query.shelf) prefs.set("library.shelf", filters.shelf);
  renderShelves();
  renderFilters();
  loadProjects();

  return () => {
    destroyed = true;
    document.removeEventListener("keydown", onKey);
    unsubs.forEach((u) => u());
  };
}

// ---- Suggestions ("Same document?") dialog
export async function openSuggestionsDialog(onChanged) {
  const listEl = h("div.stack-v", h("div.mut", "Loading suggestions…"));

  const load = async () => {
    try {
      const r = await get("/suggestions");
      const list = r.suggestions || [];
      if (!list.length) {
        fill(listEl, h("div.mut.pad-sm", "No pending suggestions. Every document is sorted."));
        return;
      }
      fill(listEl, list.map((s) => {
        const [a, b] = s.projects || [];
        return h("div.sugg-card",
          h("div.sugg-pair",
            ...[a, b].filter(Boolean).map((p) => h("div.sugg-side",
              coverStack({ title: p.title, cover_url: p.cover_url, versions_count: 1, pdf: "fresh" }, { compact: true }),
              h("div.stack-v.sm.grow",
                h("div.serif", { style: { fontSize: "15.5px", fontWeight: "600" } }, p.title),
                p.path ? h("div.mono.mut", { style: { fontSize: "11.5px", wordBreak: "break-all" } }, p.path) : null)))),
          h("div.row.between.wrap",
            h("span.mut", { style: { fontSize: "13px" } }, `${s.reason || "Similar text"} · ${Math.round((s.score || 0) * 100)}%`),
            h("div.row",
              btn("Keep apart", async () => {
                await post(`/suggestions/${s.id}/dismiss`, {});
                toast("Kept as separate documents.");
                onChanged?.();
                load();
              }, "sm"),
              btn("Merge", async () => {
                const res = await post(`/suggestions/${s.id}/accept`, {});
                toast(`Merged into "${res.project.title}".`);
                onChanged?.();
                load();
              }, "primary sm", "merge"))));
      }));
    } catch (e) {
      fill(listEl, h("div.err-text", e.message));
    }
  };

  load();
  dialog({
    title: "Same document?",
    subtitle: "Texloft found pairs that look like drafts of the same work. Merging keeps all files where they are.",
    cls: "lg",
    body: listEl,
    actions: [{ label: "Done", main: true }],
  });
}

// ---- New Document & Zip Import dialog
export function openNewDocumentDialog({ initialTab = "template", initialFile = null, onCreated } = {}) {
  const computers = (state.computers || []).filter((c) => c.enabled);
  const onlineFirst = [...computers].sort((a, b) => Number(b.online) - Number(a.online));

  if (!onlineFirst.length) {
    dialog({
      title: "Add a computer first",
      cls: "sm",
      body: h("p.mut", "New documents are saved directly on one of your computers. Connect a computer first to create or import a project."),
      actions: [
        { label: "Cancel" },
        { label: "Add a computer", cls: "primary", main: true, fn: () => openAddComputerDialog() },
      ],
    });
    return;
  }

  let tab = initialFile ? "import" : initialTab;
  let selectedTemplate = "article";
  let computerId = onlineFirst[0].id;
  let folderVal = "";
  let importFile = initialFile || null;

  const titleIn = input({ placeholder: "Untitled paper", autofocus: true });
  const folderIn = input({ class: "mono", placeholder: "Default folder (e.g. ~/Texloft/slug)" });
  const compSel = select(onlineFirst.map((c) => ({
    value: String(c.id),
    label: `${c.name}${c.online ? "" : " (offline)"}${c.mine ? "" : ` — lent by ${c.owner}`}`,
  })), String(computerId), (v) => {
    computerId = Number(v);
    updateFolderBtn();
  });

  const pickBtn = btn("Browse…", () => {
    const c = onlineFirst.find((x) => x.id === computerId);
    if (!c?.mine || !c.online) return toast("Folder browsing requires your computer to be online.");
    pickFolderDialog(computerId, folderIn.value || c.roots?.[0] || "~", (p) => { folderIn.value = p; folderVal = p; });
  }, "sm", "folder");

  function updateFolderBtn() {
    const c = onlineFirst.find((x) => x.id === computerId);
    pickBtn.disabled = !(c && c.mine && c.online);
  }
  updateFolderBtn();

  const tplListEl = h("div.tpl-grid", h("div.mut", "Loading templates…"));
  const fileLabel = h("div.mono.mut", { style: { fontSize: "12.5px" } }, importFile ? `${importFile.name} (${Math.round(importFile.size / 1024)} KB)` : "Drop a .zip or .tex file here, or choose one below.");
  const fileIn = h("input", {
    type: "file",
    accept: ".zip,.tex,.ltx",
    onchange: (e) => {
      importFile = e.target.files?.[0] || null;
      if (importFile) {
        fileLabel.textContent = `${importFile.name} (${Math.max(1, Math.round(importFile.size / 1024))} KB)`;
        if (!titleIn.value.trim()) titleIn.value = importFile.name.replace(/\.(zip|tex|ltx)$/i, "");
      }
    },
  });

  const tplSection = h("div.stack-v",
    field("Title", titleIn),
    h("div.field", h("span.lbl", "Template"), tplListEl));

  const importSection = h("div.stack-v",
    h("div.panel", {
      style: { borderStyle: "dashed", textAlign: "center", padding: "22px 16px" },
      ondragover: (e) => { e.preventDefault(); },
      ondrop: (e) => {
        e.preventDefault();
        const f = e.dataTransfer.files?.[0];
        if (f) {
          importFile = f;
          fileLabel.textContent = `${f.name} (${Math.max(1, Math.round(f.size / 1024))} KB)`;
          if (!titleIn.value.trim()) titleIn.value = f.name.replace(/\.(zip|tex|ltx)$/i, "");
        }
      },
    }, fileLabel, h("div.mt-sm", fileIn)),
    field("Title (optional)", input({
      placeholder: "Leave blank to detect from \\title",
      value: importFile ? importFile.name.replace(/\.(zip|tex|ltx)$/i, "") : "",
      oninput: (e) => { titleIn.value = e.target.value; },
    })));

  const bodySlot = h("div.stack-v");
  const modeSeg = segmented([
    { value: "template", label: "From template" },
    { value: "import", label: "Import .zip / .tex" },
  ], tab, (v) => { tab = v; drawBody(); }, "Creation mode");

  const destRow = h("div.grid-2",
    field("Computer", compSel),
    field("Folder", h("div.row", folderIn, pickBtn)));

  let submitBtn = null;
  function drawBody() {
    fill(bodySlot, modeSeg, tab === "template" ? tplSection : importSection, destRow);
    if (submitBtn) submitBtn.textContent = tab === "import" ? "Import" : "Create";
  }
  drawBody();

  // Fetch templates
  get("/templates").then((r) => {
    const tpls = r.templates || [];
    if (tpls.length && !tpls.some((t) => t.id === selectedTemplate)) selectedTemplate = tpls[0].id;
    const drawTpls = () => fill(tplListEl, tpls.map((t) => h("button.tpl-card" + (t.id === selectedTemplate ? ".active" : ""), {
      type: "button",
      onclick: () => { selectedTemplate = t.id; drawTpls(); },
    },
      h("div.tpl-cover", t.cover_url
        ? h("img", { src: t.cover_url, alt: "" })
        : blankSheet({ title: t.name, kind: t.kind })),
      h("div", { style: { fontWeight: "600", fontSize: "13px" } }, t.name),
      h("div.mut", { style: { fontSize: "11.5px", lineHeight: "1.3" } }, t.description || t.kind))));
    drawTpls();
  }).catch((e) => fill(tplListEl, h("div.err-text", e.message)));

  const dlg = dialog({
    title: "New document",
    cls: "lg",
    body: bodySlot,
    actions: [
      { label: "Cancel" },
      {
        label: tab === "import" ? "Import" : "Create",
        cls: "primary",
        main: true,
        fn: async () => {
          const folder = folderIn.value.trim() || null;
          if (tab === "template") {
            const title = titleIn.value.trim() || "Untitled";
            const r = await post("/projects", {
              title,
              computer_id: computerId,
              folder,
              template_id: selectedTemplate,
            });
            toast(`Created "${r.project.title}".`);
            onCreated?.(r.project);
          } else {
            if (!importFile) { toast("Choose a .zip or .tex file first.", { bad: true }); return false; }
            const fd = new FormData();
            fd.append("file", importFile, importFile.name);
            fd.append("computer_id", String(computerId));
            if (titleIn.value.trim()) fd.append("title", titleIn.value.trim());
            if (folder) fd.append("folder", folder);
            const r = await uploadForm("/projects/import", fd);
            toast(`Imported "${r.project.title}".`);
            onCreated?.(r.project);
          }
        },
      },
    ],
  });
  submitBtn = dlg.box.querySelector(".dialog-foot .btn.primary");
}
