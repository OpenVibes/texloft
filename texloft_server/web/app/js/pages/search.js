// Search screen (#/search): full-text across all sources, grouped by document, marks highlighted.

import { get, qs } from "../api.js";
import { h, fill, icon, input, segmented, fail, plural, debounce } from "../ui.js";

function markedLine(text, marks) {
  const s = text || "";
  if (!Array.isArray(marks) || !marks.length) return [s.trimStart()];
  const sorted = [...marks].sort((a, b) => a[0] - b[0]);
  const out = [];
  // The row is one line: begin a few words before the first match, so the match is always in view.
  const first = sorted[0][0];
  let pos = s.length - s.trimStart().length;
  if (first - pos > 44) {
    const cut = s.indexOf(" ", first - 40);
    pos = cut >= 0 && cut < first ? cut + 1 : first;
    out.push("… ");
  }
  for (const [start, end] of sorted) {
    if (start > pos) out.push(s.slice(pos, start));
    if (end > start) out.push(h("mark", s.slice(start, end)));
    pos = Math.max(pos, end);
  }
  if (pos < s.length) out.push(s.slice(pos));
  return out;
}

export function renderSearch(mount, { navigate, query }) {
  let q = query.q || "";
  let kind = query.kind || "";
  let destroyed = false;

  const qIn = input({
    value: q,
    placeholder: "Search across all .tex and .bib sources…",
    "aria-label": "Search sources",
    style: { flex: "1", height: "36px", fontSize: "15px" },
    oninput: debounce((e) => { q = e.target.value; run(); }, 200),
    onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); q = qIn.value; run(); } },
  });

  const statusEl = h("div.mut", { style: { fontSize: "13px" } });
  const resultsEl = h("div.mt-md");

  fill(mount, h("div.page.narrow",
    h("div.stack-v",
      h("h1", "Search"),
      h("div.row.wrap",
        qIn,
        segmented([
          { value: "", label: "All" },
          { value: "tex", label: "LaTeX" },
          { value: "bib", label: "BibTeX" },
        ], kind, (v) => { kind = v; run(); }, "File kind")),
      statusEl),
    resultsEl));

  setTimeout(() => qIn.focus(), 20);

  async function run() {
    const trimmed = q.trim();
    if (!trimmed) {
      statusEl.textContent = "Type a phrase, macro, citation key, or equation term to search across all stored sources.";
      fill(resultsEl);
      return;
    }
    statusEl.textContent = "Searching…";
    try {
      const r = await get("/search" + qs({ q: trimmed, kind, limit: 80 }));
      if (destroyed) return;
      const hits = r.hits || [];
      const projs = r.projects || [];
      statusEl.textContent = `${plural(r.total || hits.length, "match", "matches")} across your library`;

      if (!hits.length && !projs.length) {
        fill(resultsEl, h("div.panel", h("p.mut", `Nothing matched "${trimmed}".`)));
        return;
      }

      // Group hits by project_id
      const groups = new Map();
      for (const hit of hits) {
        if (!groups.has(hit.project_id)) {
          groups.set(hit.project_id, { id: hit.project_id, title: hit.project, hits: [] });
        }
        groups.get(hit.project_id).hits.push(hit);
      }

      const nodes = [];
      if (projs.length) {
        nodes.push(h("div.row.wrap", { style: { marginBottom: "14px" } },
          h("span.needs-label", "Matching titles"),
          ...projs.map((p) => h("button.btn.sm", {
            type: "button",
            onclick: () => navigate(`/p/${p.id}`),
          }, icon("book", 13), p.title))));
      }

      for (const g of groups.values()) {
        nodes.push(h("section.hit-group",
          h("div.hit-head",
            h("a.serif", {
              href: `#/p/${g.id}`,
              style: { fontSize: "16px", fontWeight: "600", color: "var(--text)" },
              onclick: (e) => { e.preventDefault(); navigate(`/p/${g.id}`); },
            }, g.title),
            h("span.mono.mut", { style: { fontSize: "12px" } }, plural(g.hits.length, "hit"))),
          ...g.hits.map((hit) => h("button.hit-row", {
            type: "button",
            onclick: () => navigate(`/p/${hit.project_id}?tab=write&version=${hit.version_id}&file=${encodeURIComponent(hit.path)}&line=${hit.line}`),
          },
            h("span.mono.mut", { style: { fontSize: "12px", flexShrink: "0" } }, `${hit.path}:${hit.line}`),
            h("span.mono.truncate", { style: { fontSize: "12.5px" } }, ...markedLine(hit.text, hit.marks))))));
      }

      fill(resultsEl, nodes);
    } catch (e) {
      statusEl.textContent = "";
      fail(e);
    }
  }

  run();
  return () => { destroyed = true; };
}
