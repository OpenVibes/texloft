// Document References tab: bibliography table with cited counts, filters (uncited, missing,
// duplicates, preprints), and click -> bib line or places cited.

import { get } from "../api.js";
import { h, fill, btn, segmented, input, fail, plural } from "../ui.js";

export function renderRefsTab(mount, ctx) {
  const { version: v, jumpToSource } = ctx;
  if (!v) {
    fill(mount, h("div.page.narrow", h("div.panel", h("p.mut", "No version available."))));
    return () => {};
  }

  let destroyed = false;
  let data = null;
  let filter = "all"; // all | uncited | missing | duplicates | preprints
  let search = "";

  const page = h("div.page", h("div.mut", "Loading references…"));
  fill(mount, page);

  async function load() {
    try {
      data = await get(`/versions/${v.id}/references`);
      if (!destroyed) draw();
    } catch (e) { fail(e); }
  }

  function draw() {
    const entries = data?.entries || [];
    const missing = data?.missing || [];
    const t = data?.totals || { entries: 0, cited: 0, uncited: 0, missing: 0, preprints: 0, duplicates: 0 };

    const ql = search.trim().toLowerCase();
    const matchQ = (e) => !ql
      || (e.key || "").toLowerCase().includes(ql)
      || (e.title || "").toLowerCase().includes(ql)
      || (e.authors || "").toLowerCase().includes(ql)
      || (e.venue || "").toLowerCase().includes(ql);

    const shownEntries = entries.filter((e) => {
      if (!matchQ(e)) return false;
      if (filter === "uncited") return (e.cited || 0) === 0;
      if (filter === "duplicates") return !!e.duplicate_of;
      if (filter === "preprints") return !!e.preprint;
      return true;
    });

    const shownMissing = missing.filter((m) => !ql || (m.key || "").toLowerCase().includes(ql));

    fill(page,
      h("div.row.between.wrap",
        h("div",
          h("h1", "References"),
          h("p.mut", `${plural(t.entries, "entry", "entries")} · ${t.cited} cited · ${t.uncited} uncited · ${t.missing} missing · ${t.preprints} preprints`)),
        input({
          class: "sm",
          value: search,
          placeholder: "Filter keys, titles, authors…",
          style: { width: "240px" },
          oninput: (e) => { search = e.target.value; draw(); },
        })),

      h("div.mt-md", segmented([
        { value: "all", label: `All (${t.entries})` },
        { value: "uncited", label: `Uncited (${t.uncited})` },
        { value: "missing", label: `Missing (${t.missing})` },
        { value: "duplicates", label: `Duplicates (${t.duplicates})` },
        { value: "preprints", label: `Preprints (${t.preprints})` },
      ], filter, (val) => { filter = val; draw(); }, "Reference filter")),

      // Missing citation keys section
      (filter === "missing" || (filter === "all" && shownMissing.length > 0)) ? h("section.panel.mt-md",
        h("div.panel-head", h("h2.err-text", `Cited but missing from .bib (${shownMissing.length})`)),
        !shownMissing.length
          ? h("p.mut", "All cited keys exist in the bibliography.")
          : h("table.plain-table",
              h("thead", h("tr", h("th", "Key"), h("th", "Cited at"))),
              h("tbody", shownMissing.map((m) => h("tr",
                h("td.mono.err-text", m.key),
                h("td", h("div.row.wrap", { style: { gap: "5px" } },
                  (m.used_by || []).map((u) => h("button.place-link", {
                    type: "button",
                    onclick: () => jumpToSource(u.path, u.line),
                  }, `${u.path}:${u.line}`))))))))) : null,

      // Bibliography entries table
      filter !== "missing" ? h("section.panel.mt-md",
        !shownEntries.length
          ? h("p.mut", "No bibliography entries match this filter.")
          : h("table.plain-table",
              h("thead", h("tr",
                h("th", "Key"),
                h("th", "Entry"),
                h("th.hide-sm", "Year"),
                h("th", "Cited"),
                h("th.hide-sm", "Flags"))),
              h("tbody", shownEntries.map((e) => h("tr",
                h("td",
                  h("button.place-link", {
                    type: "button",
                    title: e.path ? `Jump to ${e.path}:${e.line}` : "Open in editor",
                    onclick: () => { if (e.path) jumpToSource(e.path, e.line || 1); },
                  }, e.key)),
                h("td",
                  h("div", { style: { fontWeight: "500" } }, e.title || "(untitled)"),
                  h("div.mut", { style: { fontSize: "12.5px" } }, [e.authors, e.venue].filter(Boolean).join(" · "))),
                h("td.hide-sm.mono.mut", e.year ? String(e.year) : "—"),
                h("td.mono", e.cited > 0 ? String(e.cited) : h("span.faint", "0")),
                h("td.hide-sm", h("div.row.wrap", { style: { gap: "4px" } },
                  e.preprint ? h("span.badge.warn", "preprint") : null,
                  e.duplicate_of ? h("span.badge.err", `dup of ${e.duplicate_of}`) : null,
                  e.cited === 0 ? h("span.badge", "uncited") : null,
                  e.doi ? h("a.badge", { href: `https://doi.org/${e.doi}`, target: "_blank", rel: "noopener noreferrer" }, "DOI") : null))))))) : null);
  }

  load();
  return () => { destroyed = true; };
}
