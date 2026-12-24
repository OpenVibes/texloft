// Clean-up screen (#/clean): documents worth a look (missing files, failed builds, possible duplicates), leftover sizes
// by computer and extension, folder checklist, clean with Undo, trash with restore/delete, per-computer auto-clean.

import { get, post, patch, del, live } from "../api.js";
import { state, refreshShellData } from "../state.js";
import { openSuggestionsDialog } from "./library.js";
import { h, fill, btn, icon, select, ask, toast, fail, bytes, ago, plural } from "../ui.js";

const AUTO_CLEAN_OPTS = [
  { value: "off", label: "Off (manual)" },
  { value: "after_build", label: "After each build" },
  { value: "daily", label: "Daily" },
];

export function renderClean(mount, { navigate }) {
  let destroyed = false;
  let loData = null;
  let trashData = null;
  const checked = new Set(); // key = `${computer_id}:${path}`

  const page = h("div.page.narrow", h("div.mut", "Loading leftovers…"));
  fill(mount, page);

  const keyOf = (it) => `${it.computer_id}:${it.path}`;

  async function load() {
    try {
      const [lo, tr] = await Promise.all([get("/leftovers"), get("/trash")]);
      if (destroyed) return;
      loData = lo;
      trashData = tr;
      checked.clear();
      for (const it of (lo.items || [])) checked.add(keyOf(it));
      draw();
    } catch (e) {
      fail(e);
    }
  }

  async function cleanSelected(itemsToClean) {
    if (!itemsToClean.length) return;
    try {
      const res = await post("/leftovers/clean", {
        paths: itemsToClean.map((it) => ({ computer_id: it.computer_id, path: it.path })),
        confirm: true,
      });
      const entries = res.entries || [];
      const movedFiles = entries.reduce((a, e) => a + (e.files || 0), 0);
      const movedBytes = entries.reduce((a, e) => a + (e.bytes || 0), 0);
      const skipped = (res.skipped || []).length;
      const msg = movedFiles
        ? `Moved ${plural(movedFiles, "file")} (${bytes(movedBytes)}) to trash.${skipped ? ` ${skipped} skipped.` : ""}`
        : `Nothing moved.${skipped ? ` ${skipped} skipped.` : ""}`;

      toast(msg, entries.length ? {
        ms: 9000,
        action: {
          label: "Undo",
          fn: async () => {
            for (const ent of entries) await post(`/trash/${ent.id}/restore`, {});
            toast("Restored cleaned files from trash.");
            await refreshShellData();
            load();
          },
        },
      } : {});
      await refreshShellData();
      load();
    } catch (e) {
      fail(e);
    }
  }

  // What a scan noticed about documents. It waits here instead of standing on top of the library.
  function openNoticed(item) {
    if (item.kind === "suggestion") return openSuggestionsDialog(() => refreshShellData().then(draw));
    if (item.kind === "stale") return navigate("/?pdf=stale");
    if (item.kind === "offline") return navigate("/computers");
    if (!item.project_id) return navigate("/");
    navigate(`/p/${item.project_id}` + ({ failed: "?tab=write", missing: "?tab=figures" }[item.kind] || ""));
  }

  function noticed() {
    const list = (state.home?.attention || []).filter((i) => i.kind !== "leftovers");
    if (!list.length) return null;
    return h("section.panel", { style: { marginBottom: "18px" } },
      h("div.panel-head", h("h2", "Worth a look")),
      h("div.noticed", list.map((item) => h("button.noticed-row", { type: "button", onclick: () => openNoticed(item) },
        h("span", { class: `needs-dot ${item.kind}` }), h("span.grow.truncate", item.text), icon("right", 14)))));
  }

  function draw() {
    const items = loData?.items || [];
    const totals = loData?.totals || { files: 0, bytes: 0, by_ext: {}, by_computer: [] };
    const trashEntries = trashData?.entries || [];
    const trashBytes = trashData?.bytes || 0;
    const ownComps = (state.computers || []).filter((c) => c.mine);

    // Group leftovers by computer + folder
    const folders = new Map();
    for (const it of items) {
      const idx = it.path.lastIndexOf("/");
      const dir = idx > 0 ? it.path.slice(0, idx) : "~";
      const k = `${it.computer_id}:${dir}`;
      if (!folders.has(k)) {
        const compName = (totals.by_computer || []).find((c) => c.id === it.computer_id)?.name || `Computer ${it.computer_id}`;
        folders.set(k, { computer_id: it.computer_id, computer: compName, dir, items: [], bytes: 0 });
      }
      const g = folders.get(k);
      g.items.push(it);
      g.bytes += it.size || 0;
    }

    const selItems = items.filter((it) => checked.has(keyOf(it)));
    const selBytes = selItems.reduce((a, x) => a + (x.size || 0), 0);

    const extChips = Object.entries(totals.by_ext || {})
      .sort((a, b) => (b[1].bytes || 0) - (a[1].bytes || 0))
      .map(([ext, info]) => h("span.badge", `.${ext} · ${info.files} (${bytes(info.bytes)})`));

    fill(page,
      h("div.row.between.wrap",
        h("div",
          h("h1", "Clean-up"),
          h("p.mut", "LaTeX build leftovers move to each computer's trash for 30 days and can always be restored.")),
        items.length ? btn(
          `Clean ${plural(selItems.length, "file")} (${bytes(selBytes)})`,
          () => cleanSelected(selItems),
          "primary",
          "broom",
          { disabled: !selItems.length },
        ) : null),

      h("div.stat-row.mt-md",
        h("div.stat-box", h("div.k", "Leftovers found"), h("div.v", bytes(totals.bytes)), h("div.mut", { style: { fontSize: "12px" } }, plural(totals.files, "file"))),
        h("div.stat-box", h("div.k", "In trash"), h("div.v", bytes(trashBytes)), h("div.mut", { style: { fontSize: "12px" } }, plural(trashEntries.length, "batch", "batches"))),
        h("div.stat-box", h("div.k", "Computers"), h("div.v", String((totals.by_computer || []).length)), h("div.mut", { style: { fontSize: "12px" } }, "scanned"))),

      extChips.length ? h("div.row.wrap", { style: { marginBottom: "16px" } }, h("span.needs-label", "By type"), ...extChips) : null,

      // Per-computer summary + automatic cleaning setting
      ownComps.length ? h("section.panel", { style: { marginBottom: "18px" } },
        h("div.panel-head", h("h2", "By computer & automatic cleaning")),
        h("div.table-wrap", h("table.plain-table",
          h("thead", h("tr", h("th", "Computer"), h("th", "Leftovers"), h("th", "Automatic cleaning"))),
          h("tbody", ownComps.map((c) => {
            const stat = (totals.by_computer || []).find((x) => x.id === c.id);
            return h("tr",
              h("td",
                h("div.row",
                  h("span", { style: { fontWeight: "600" } }, c.name),
                  h("span", { class: `badge ${c.online ? "ok" : ""}` }, c.online ? "online" : "offline"))),
              h("td.mono", stat ? `${plural(stat.files, "file")} · ${bytes(stat.bytes)}` : "0 files"),
              h("td", select(AUTO_CLEAN_OPTS, c.auto_clean || "off", async (val) => {
                try {
                  await patch(`/computers/${c.id}`, { auto_clean: val });
                  c.auto_clean = val;
                  toast(`Automatic cleaning for ${c.name}: ${val.replace("_", " ")}.`);
                } catch (e) { fail(e); }
              }, { class: "sm", "aria-label": `Automatic cleaning for ${c.name}` })));
          }))))) : null,

      noticed(),

      // Folder-grouped checklist
      h("section.panel", { style: { marginBottom: "18px" } },
        h("div.panel-head",
          h("h2", "Leftover files"),
          items.length ? h("div.row",
            btn("Select all", () => { items.forEach((it) => checked.add(keyOf(it))); draw(); }, "xs ghost"),
            btn("Select none", () => { checked.clear(); draw(); }, "xs ghost")) : null),
        !items.length
          ? h("p.mut", "Your folders are clean. No LaTeX leftovers were found in the last scan.")
          : h("div.stack-v", [...folders.values()].map((g) => {
              const allIn = g.items.every((it) => checked.has(keyOf(it)));
              return h("div", { style: { border: "1px solid var(--line)", borderRadius: "6px", overflow: "hidden" } },
                h("label.row.between", {
                  style: { padding: "8px 12px", background: "var(--panel-2)", borderBottom: "1px solid var(--line)", cursor: "pointer" },
                },
                  h("div.row",
                    h("input", {
                      type: "checkbox",
                      checked: allIn,
                      onchange: (e) => {
                        for (const it of g.items) {
                          if (e.target.checked) checked.add(keyOf(it));
                          else checked.delete(keyOf(it));
                        }
                        draw();
                      },
                    }),
                    icon("folder", 14),
                    h("span.mono", { style: { fontSize: "12.5px" } }, g.dir),
                    h("span.badge", g.computer)),
                  h("span.mono.mut", { style: { fontSize: "12px" } }, `${plural(g.items.length, "file")} · ${bytes(g.bytes)}`)),
                h("div", g.items.map((it) => {
                  const name = it.path.split("/").pop();
                  const k = keyOf(it);
                  return h("label.row.between", {
                    style: { padding: "6px 12px 6px 32px", borderBottom: "1px solid var(--line)", fontSize: "13px", cursor: "pointer" },
                  },
                    h("div.row",
                      h("input", {
                        type: "checkbox",
                        checked: checked.has(k),
                        onchange: (e) => { if (e.target.checked) checked.add(k); else checked.delete(k); draw(); },
                      }),
                      h("span.mono", name)),
                    h("span.mono.mut", { style: { fontSize: "12px" } }, `${bytes(it.size)} · ${ago(it.modified_at)}`));
                })));
            }))),

      // Trash section
      h("section.panel",
        h("div.panel-head", h("h2", "Trash"), h("span.mut.mono", { style: { fontSize: "12px" } }, bytes(trashBytes))),
        !trashEntries.length
          ? h("p.mut", "Trash is empty.")
          : h("table.plain-table",
              h("thead", h("tr", h("th", "When"), h("th", "Computer"), h("th", "Files"), h("th", "Size"), h("th"))),
              h("tbody", trashEntries.map((tr) => h("tr",
                h("td.mono", { style: { fontSize: "12px", whiteSpace: "nowrap" } }, ago(tr.at)),
                h("td", tr.computer),
                h("td",
                  h("div", tr.kind === "leftovers" ? `${plural(tr.files, "file")} · ${tr.why}` : tr.why),
                  tr.paths?.length ? h("div.mono.faint.truncate", { style: { fontSize: "11.5px", maxWidth: "360px" } }, tr.paths.slice(0, 3).join(", ")) : null),
                h("td.mono", bytes(tr.bytes)),
                h("td", h("div.row", { style: { justifyContent: "flex-end" } },
                  btn("Restore", async () => {
                    try {
                      const r = await post(`/trash/${tr.id}/restore`, {});
                      toast(`Restored ${plural(r.restored, "file")}.`);
                      await refreshShellData();
                      load();
                    } catch (e) { fail(e); }
                  }, "xs", "undo"),
                  btn("Delete", async () => {
                    if (!await ask("Delete permanently?", `Permanently erase ${plural(tr.files, "file")} from trash? This cannot be undone.`, "Delete permanently")) return;
                    await del(`/trash/${tr.id}`);
                    toast("Removed from trash.");
                    load();
                  }, "xs danger")))))))));
  }

  const unsubs = [
    live.on("trash.changed", () => load()),
    live.on("library.changed", () => refreshShellData().then(() => { if (!destroyed && loData) draw(); })),
  ];
  load();
  return () => { destroyed = true; unsubs.forEach((u) => u()); };
}
