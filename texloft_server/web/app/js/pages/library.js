// Library screen (#/): quiet needs-you line, deadlines, drag-drop shelves, filters,
// grid of signature stacks or dense list, multi-select, suggestions, templates & zip import.

import { get, post, patch, del, uploadForm, qs, live } from "../api.js";
import { state, prefs, refreshShellData } from "../state.js";
import { invalidatePaletteCache } from "../palette.js";
import {
  h, fill, btn, ibtn, icon, input, select, field, segmented, dialog, ask, toast, fail,
  popover, closePopover, toggled, coverStack, blankSheet, pickFolderDialog, ago, deadlinePhrase, plural, debounce, copyText,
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

  const filters = {
    q: query.q || "",
    kind: query.kind || "",
    status: query.status || "",
    shelf: query.shelf ? Number(query.shelf) : null,
    computer: query.computer ? Number(query.computer) : null,
    tag: query.tag || "",
    pdf: query.pdf || "",
    scope: query.hidden === "1" ? "hidden" : query.starred === "1" ? "starred" : query.shared === "1" ? "shared" : "",
    sort: query.sort || prefs.get("library.sort", "updated"),
  };

  const selectedIds = new Set();
  let lastClickedIdx = -1;

  const needsSlot = h("div");
  const deadlinesSlot = h("div");
  const shelvesSlot = h("div");
  const filterSlot = h("div");
  const bulkSlot = h("div");
  const listSlot = h("div");
  const moreSlot = h("div.row", { style: { justifyContent: "center", marginTop: "20px" } });

  const page = h("div.page",
    needsSlot,
    deadlinesSlot,
    shelvesSlot,
    filterSlot,
    bulkSlot,
    listSlot,
    moreSlot);
  fill(mount, page);

  let allNeeds = false;
  function renderNeedsAndDeadlines() {
    const home = state.home;
    const attn = home?.attention || [];
    if (!attn.length) {
      fill(needsSlot);
    } else {
      fill(needsSlot, h("div.needs-strip",
        h("span.needs-label", "Needs you"),
        ...(allNeeds ? attn : attn.slice(0, 4)).map((item) => h("button.needs-item", {
          type: "button",
          onclick: () => handleAttention(item),
        }, h("span", { class: `needs-dot ${item.kind}` }), item.text)),
        attn.length > 4 ? h("button.needs-item.needs-more", {
          type: "button",
          onclick: () => { allNeeds = !allNeeds; renderNeedsAndDeadlines(); },
        }, allNeeds ? "Show fewer" : `${attn.length - 4} more`) : null));
    }

    const dls = home?.deadlines || [];
    if (!dls.length) {
      fill(deadlinesSlot);
    } else {
      fill(deadlinesSlot, h("div.deadlines-strip",
        h("span.needs-label", "Deadlines"),
        ...dls.slice(0, 3).map((p) => {
          const phrase = deadlinePhrase(p.deadline);
          const overdue = phrase?.includes("overdue") || phrase === "yesterday";
          const soon = phrase === "today" || phrase === "tomorrow" || /^in [1-7] days$/.test(phrase || "");
          return h("button", {
            type: "button",
            class: `deadline-chip${overdue ? " overdue" : soon ? " soon" : ""}`,
            title: p.title,
            onclick: () => navigate(`/p/${p.id}`),
          }, h("span.d-title", p.title), h("span.d-when", phrase));
        })));
    }
  }

  function handleAttention(item) {
    if (item.kind === "failed" && item.project_id) return navigate(`/p/${item.project_id}?tab=write`);
    if (item.kind === "missing" && item.project_id) return navigate(`/p/${item.project_id}?tab=figures`);
    if (item.kind === "suggestion") return openSuggestionsDialog(() => { loadProjects(); refreshShellData(); });
    if (item.kind === "stale") { filters.pdf = "stale"; renderFilters(); loadProjects(); return; }
    if (item.kind === "leftovers") return navigate("/clean");
    if (item.kind === "offline") return navigate("/computers");
    if (item.project_id) navigate(`/p/${item.project_id}`);
  }

  function renderShelves() {
    const shelves = state.shelves || [];
    const pills = [
      h("button.shelf-pill" + (filters.shelf === null ? ".active" : ""), {
        type: "button",
        onclick: () => { filters.shelf = null; renderShelves(); loadProjects(); },
      }, "All documents"),
    ];

    for (const s of shelves) {
      const pill = h("button.shelf-pill" + (filters.shelf === s.id ? ".active" : ""), {
        type: "button",
        onclick: () => {
          filters.shelf = filters.shelf === s.id ? null : s.id;
          renderShelves();
          loadProjects();
        },
        ondragover: (e) => {
          if (e.dataTransfer.types.includes("application/x-texloft-projects")) {
            e.preventDefault();
            pill.classList.add("drop-over");
          }
        },
        ondragleave: () => pill.classList.remove("drop-over"),
        ondrop: async (e) => {
          pill.classList.remove("drop-over");
          const raw = e.dataTransfer.getData("application/x-texloft-projects");
          if (!raw) return;
          e.preventDefault();
          const ids = JSON.parse(raw);
          try {
            await post(`/shelves/${s.id}/projects`, { add: ids });
            toast(`Added ${plural(ids.length, "document")} to ${s.name}.`);
            await refreshShellData();
            loadProjects();
          } catch (err) { fail(err); }
        },
      }, s.name, h("span.cnt", String(s.projects || 0)));
      pills.push(pill);
    }

    if (filters.shelf !== null) {
      const cur = shelves.find((x) => x.id === filters.shelf);
      if (cur) {
        pills.push(ibtn("edit", "Rename shelf", () => openShelfDialog(cur), "sm"));
        pills.push(ibtn("trash", "Delete shelf", async () => {
          if (!await ask("Delete shelf?", `Remove shelf "${cur.name}"? Documents inside will stay in your library.`, "Delete")) return;
          await del(`/shelves/${cur.id}`);
          filters.shelf = null;
          await refreshShellData();
          renderShelves();
          loadProjects();
        }, "sm"));
      }
    }

    pills.push(h("button.shelf-pill", {
      type: "button",
      style: { borderStyle: "dashed" },
      onclick: () => openShelfDialog(null),
    }, icon("plus", 13), "New shelf"));

    fill(shelvesSlot, h("div.shelves-row", pills));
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
            if (existing) await patch(`/shelves/${existing.id}`, { name });
            else await post("/shelves", { name });
            await refreshShellData();
            renderShelves();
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
      class: "sm",
      value: filters.q,
      placeholder: "Filter library…",
      "aria-label": "Filter library",
      oninput: debounce((e) => {
        filters.q = e.target.value;
        loadProjects();
      }, 180),
    });

    const hasActive = filters.q || filters.kind || filters.status || filters.shelf !== null ||
      filters.computer !== null || filters.tag || filters.pdf || filters.scope;

    // Already listed under "Needs you" when there are any; the button is for when that strip is full.
    const suggCount = (state.home?.attention || []).some((i) => i.kind === "suggestion") ? 0 : state.home?.counts?.suggestions || 0;

    // The less used filters sit behind one button, which says how many of them are on.
    const set = (key, v) => { filters[key] = v; loadProjects(); renderFilters(); };
    const more = [filters.computer !== null, filters.tag, filters.pdf, filters.scope].filter(Boolean).length;
    const moreBtn = h("button.btn.filter-btn" + (more ? ".active" : ""), {
      type: "button",
      "aria-haspopup": "dialog",
      onclick: () => {
        if (toggled(moreBtn)) return;
        const pick = (opts, value, fn) => select(opts, value, (v) => { closePopover(); fn(v); });
        popover(moreBtn, h("div.stack-v.sm.pad-sm.filter-pop",
          field("Show", pick(scopeOpts, filters.scope, (v) => set("scope", v))),
          field("PDF", pick(pdfOpts, filters.pdf, (v) => set("pdf", v))),
          Object.keys(facets.tags || {}).length || filters.tag ? field("Tag", pick(tagOpts, filters.tag, (v) => set("tag", v))) : null,
          state.computers.length > 1 ? field("Computer", pick(compOpts, filters.computer ? String(filters.computer) : "",
            (v) => set("computer", v ? Number(v) : null))) : null));
      },
    }, icon("sliders", 14), "Filters", more ? h("span.cnt", String(more)) : null);

    fill(filterSlot, h("div.lib-bar",
      h("div.search-box", icon("search", 14), searchInputEl),
      select(kindOpts, filters.kind, (v) => { filters.kind = v; loadProjects(); }, { class: "filter-select", "aria-label": "Kind" }),
      select(statusOpts, filters.status, (v) => { filters.status = v; loadProjects(); }, { class: "filter-select", "aria-label": "Status" }),
      moreBtn,
      hasActive ? btn("Clear", () => {
        Object.assign(filters, { q: "", kind: "", status: "", shelf: null, computer: null, tag: "", pdf: "", scope: "" });
        renderShelves();
        renderFilters();
        loadProjects();
      }, "sm ghost") : null,
      h("div.lib-bar-right",
        select(sortOpts, filters.sort, (v) => { filters.sort = v; prefs.set("library.sort", v); loadProjects(); }, { class: "filter-select", "aria-label": "Sort" }),
        segmented([
          { value: "grid", label: "", icon: "grid" },
          { value: "list", label: "", icon: "list" },
        ], viewMode, (v) => { viewMode = v; prefs.set("library.view", v); renderProjects(); }, "View mode"),
        suggCount > 0 ? btn(`Suggestions (${suggCount})`, () => openSuggestionsDialog(() => { loadProjects(); refreshShellData(); }), "sm") : null,
        btn("New document", () => openNewDocumentDialog({
          onCreated: (p) => { invalidatePaletteCache(); refreshShellData(); navigate(`/p/${p.id}?tab=write`); },
        }), "primary sm", "plus"))));
    if (typing) { searchInputEl.focus(); searchInputEl.setSelectionRange(...caret); }
  }

  function renderBulkBar() {
    if (!selectedIds.size) { fill(bulkSlot); return; }
    const ids = [...selectedIds];
    fill(bulkSlot, h("div.bulk-bar",
      h("span.mono", plural(ids.length, "selected")),
      ids.length >= 2 ? btn("Merge…", () => openMergeDialog(ids), "sm", "merge") : null,
      btn("Add to shelf…", () => openAddToShelfDialog(ids), "sm", "shelf"),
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
      fill(listSlot, h("div.panel", { style: { textAlign: "center", padding: "40px 20px" } },
        h("h2", "No documents match"),
        h("p.mut.mt-sm", "Try clearing a filter, scanning your computers, or creating a new document."),
        h("div.row", { style: { justifyContent: "center", marginTop: "14px" } },
          btn("New document", () => openNewDocumentDialog({ onCreated: (p) => navigate(`/p/${p.id}?tab=write`) }), "primary sm", "plus"))));
      fill(moreSlot);
      return;
    }

    if (viewMode === "list") {
      fill(listSlot, h("table.doc-table",
        h("thead", h("tr",
          h("th", { style: { width: "28px" } }),
          h("th", "Document"),
          h("th.hide-sm", "Kind"),
          h("th.hide-sm", "Drafts"),
          h("th.hide-sm", "Pages"),
          h("th", "Status"),
          h("th.hide-sm", "PDF"),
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
              onclick: (e) => {
                e.stopPropagation();
                if (sel) selectedIds.delete(p.id); else selectedIds.add(p.id);
                lastClickedIdx = idx;
                renderBulkBar();
                renderProjects();
              },
            })),
            h("td",
              h("div.row", { style: { gap: "6px" } },
                p.starred ? icon("starFill", 13) : null,
                h("span.t-title", p.title),
                p.role !== "owner" ? h("span.badge", `Shared by ${p.owner_name || "someone"}`) : null),
              p.path ? h("div.t-path.truncate", { style: { maxWidth: "460px" } }, p.path) : null),
            h("td.hide-sm.mut", p.kind),
            h("td.hide-sm.mono.mut", String(p.versions_count || 1)),
            h("td.hide-sm.mono.mut", p.pages ? String(p.pages) : "—"),
            h("td", p.status && p.status !== "none" ? h("span", { class: `status-word s-${p.status}` }, STATUS_LABEL[p.status] || p.status) : h("span.faint", "—")),
            h("td.hide-sm", p.pdf !== "fresh" ? h("span", { class: `badge ${p.pdf === "failed" ? "err" : p.pdf === "stale" ? "warn" : ""}` }, p.pdf) : h("span.ok-text.mono", { style: { fontSize: "11.5px" } }, "fresh")),
            h("td.mut.mono", { style: { fontSize: "12px", whiteSpace: "nowrap" } }, ago(p.updated_at)));
        }))));
    } else {
      fill(listSlot, h("div.doc-grid", projects.map((p, idx) => {
        const sel = selectedIds.has(p.id);
        const checkBtn = h("button.sel-check", {
          type: "button",
          "aria-label": sel ? `Deselect ${p.title}` : `Select ${p.title}`,
          onclick: (e) => {
            e.stopPropagation();
            if (sel) selectedIds.delete(p.id); else selectedIds.add(p.id);
            lastClickedIdx = idx;
            renderBulkBar();
            renderProjects();
          },
        }, sel ? icon("check", 13) : null);

        const bits = [
          p.kind,
          p.versions_count > 1 ? `${p.versions_count}v` : null,
          p.pages ? `${p.pages} pp` : null,
          ago(p.updated_at),
        ].filter(Boolean);

        const card = h("article.doc-card" + (sel ? ".selected" : ""), {
          tabindex: "0",
          draggable: true,
          ondragstart: (e) => startDrag(e, p),
          onclick: (e) => handleCardClick(e, p, idx),
          onkeydown: (e) => {
            if (e.key === "Enter" || e.key === " ") { e.preventDefault(); handleCardClick(e, p, idx); }
          },
        },
          checkBtn,
          coverStack(p),
          h("div.doc-meta",
            h("div.doc-title-row",
              h("div.doc-title", p.title),
              p.starred ? h("span.accent-text", { title: "Starred" }, icon("starFill", 13)) : null),
            h("div.doc-sub",
              bits.flatMap((b, i) => i ? [h("span.sep", "·"), h("span", b)] : [h("span", b)])),
            (p.status && p.status !== "none") || p.missing > 0 || p.role !== "owner"
              ? h("div.doc-sub",
                  p.status && p.status !== "none" ? h("span", { class: `status-word s-${p.status}` }, STATUS_LABEL[p.status] || p.status) : null,
                  p.missing > 0 ? h("span.err-text.mono", { style: { fontSize: "11px" } }, `${p.missing} missing`) : null,
                  p.role !== "owner" ? h("span.faint", `shared by ${p.owner_name || "someone"}`) : null)
              : null));
        return card;
      })));
    }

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
      projects = append ? [...projects, ...(r.projects || [])] : (r.projects || []);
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
    live.on("library.changed", () => { invalidatePaletteCache(); refreshShellData().then(() => { renderNeedsAndDeadlines(); renderShelves(); loadProjects(); }); }),
    live.on("project.changed", () => { invalidatePaletteCache(); loadProjects(); }),
    live.on("build.finished", () => { refreshShellData().then(() => { renderNeedsAndDeadlines(); loadProjects(); }); }),
    live.on("suggestion.new", () => { refreshShellData().then(() => { renderNeedsAndDeadlines(); renderFilters(); }); }),
    live.on("computer.changed", () => { refreshShellData().then(() => { renderNeedsAndDeadlines(); renderFilters(); }); }),
  ];

  renderNeedsAndDeadlines();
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
