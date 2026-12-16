// Document Versions tab: vertical timeline of version sheets + saved states/commits toggle,
// Pin as main, Rename, Split off, Restore, and pick-any-two Compare (word-level diff + Marked-up PDF).

import { get, post, patch, live } from "../api.js";
import { createPdfViewer } from "../pdf.js";
import {
  h, fill, btn, ibtn, icon, input, field, segmented, dialog, ask, toast, fail, ago, plural,
} from "../ui.js";

export function renderVersionsTab(mount, ctx) {
  const { project, versions, isOwner, canEdit, reloadProject, navigate } = ctx;
  let destroyed = false;
  let moments = [];
  let showTicks = false; // saved states & git commits
  let pickA = null;
  let pickB = null;
  let diffStyle = "side"; // "side" | "inline"
  let activeDiffPath = null;
  let compareData = null;
  let markedBuildId = null;

  const leftCol = h("div");
  const rightCol = h("div");
  const wrap = h("div.timeline-layout", leftCol, rightCol);
  fill(mount, wrap);

  const versionById = new Map((versions || []).map((v) => [v.id, v]));

  async function loadTimeline() {
    try {
      const r = await get(`/projects/${project.id}/timeline?limit=120`);
      if (destroyed) return;
      moments = r.moments || [];
      // Default compare selection: newest two version moments if >= 2
      const vMoms = moments.filter((m) => m.type === "version");
      if (!pickA && !pickB && vMoms.length >= 2) {
        pickB = vMoms[0].key;
        pickA = vMoms[1].key;
        loadCompare();
      }
      drawTimeline();
      if (!compareData) drawComparePlaceholder();
    } catch (e) { fail(e); }
  }

  function togglePick(key) {
    if (pickA === key) { pickA = null; }
    else if (pickB === key) { pickB = null; }
    else if (!pickB) { pickB = key; }
    else if (!pickA) { pickA = key; }
    else { pickA = pickB; pickB = key; }
    drawTimeline();
    if (pickA && pickB) {
      activeDiffPath = null;
      loadCompare();
    } else {
      compareData = null;
      drawComparePlaceholder();
    }
  }

  function drawTimeline() {
    const visible = moments.filter((m) => m.type === "version" || showTicks);
    const tickCount = moments.filter((m) => m.type !== "version").length;

    fill(leftCol,
      h("div.row.between.wrap", { style: { marginBottom: "14px" } },
        h("h2", "Timeline"),
        tickCount > 0 ? h("label.row", { style: { fontSize: "12.5px", color: "var(--muted)", cursor: "pointer" } },
          h("input", {
            type: "checkbox",
            checked: showTicks,
            onchange: (e) => { showTicks = e.target.checked; drawTimeline(); },
          }),
          `Saved states & commits (${tickCount})`) : null),
      h("div.timeline-list", visible.map((m) => {
        const picked = m.key === pickA || m.key === pickB;
        const pickTag = m.key === pickA ? "A" : m.key === pickB ? "B" : null;

        if (m.type !== "version") {
          return h("div.tl-item.tick" + (picked ? ".picked" : ""),
            h("div.row.between",
              h("div.row",
                h("span.badge", m.type === "commit" ? "git" : "state"),
                h("span", m.title)),
              h("div.row",
                btn(pickTag ? `Picked ${pickTag}` : "Compare", () => togglePick(m.key), "xs" + (picked ? " active" : "")),
                m.restorable && canEdit ? btn("Restore", () => openRestoreDialog(m), "xs ghost", "undo") : null)),
            h("div.mut", { style: { fontSize: "12px", marginTop: "3px" } },
              [m.by, ago(m.at), m.added != null ? `+${m.added}/-${m.removed}` : null].filter(Boolean).join(" · ")));
        }

        const v = versionById.get(m.version_id);
        const isMain = m.main || m.version_id === project.main_version_id;

        return h("article.tl-item" + (isMain ? ".main" : "") + (picked ? ".picked" : ""),
          h("div.row.between.wrap",
            h("div.row",
              h("h3", m.title || v?.label || "Version"),
              isMain ? h("span.badge.accent", project.main_pinned ? "Pinned main" : "Main") : null,
              v?.relation && v.relation !== "main" ? h("span.badge", v.relation) : null),
            btn(pickTag ? `Compare ${pickTag}` : "Compare", () => togglePick(m.key), "xs" + (picked ? " active" : ""))),

          h("div.mut.mono", { style: { fontSize: "12px", marginTop: "4px" } },
            [ago(m.at), m.words ? `${m.words.toLocaleString()} words` : null, v?.pages ? `${v.pages} pp` : null].filter(Boolean).join(" · ")),

          m.detail || v?.change_note ? h("p", { style: { fontSize: "13px", marginTop: "6px" } }, m.detail || v.change_note) : null,

          v ? h("div.faint.mono.truncate", { style: { fontSize: "11.5px", marginTop: "5px" }, title: v.path },
            `${v.computer || ""} · ${v.path}`) : null,

          v?.copies?.length ? h("div.tl-copies",
            `Also at: ${v.copies.map((c) => `${c.computer}: ${c.path}`).join("; ")}`) : null,

          h("div.row.wrap", { style: { marginTop: "9px", gap: "5px" } },
            isOwner && !isMain ? btn("Pin as main", async () => {
              await post(`/projects/${project.id}/main`, { version_id: m.version_id });
              toast(`Pinned "${m.title}" as main.`);
              reloadProject();
            }, "xs", "pin") : null,
            isOwner && isMain && project.main_pinned ? btn("Unpin main", async () => {
              await post(`/projects/${project.id}/main`, { version_id: null });
              toast("Main version is automatic again.");
              reloadProject();
            }, "xs ghost") : null,
            isOwner && v ? btn("Rename", () => openRenameVersionDialog(v), "xs ghost", "edit") : null,
            isOwner && versions.length > 1 ? btn("Split off", () => openSplitDialog(v), "xs ghost", "split") : null,
            m.restorable && canEdit && !isMain ? btn("Restore", () => openRestoreDialog(m), "xs ghost", "undo") : null));
      })));
  }

  function openRenameVersionDialog(v) {
    const lblIn = input({ value: v.label || "", autofocus: true });
    dialog({
      title: "Rename version",
      cls: "sm",
      body: field("Label", lblIn),
      actions: [
        { label: "Cancel" },
        {
          label: "Save",
          cls: "primary",
          main: true,
          fn: async () => {
            const label = lblIn.value.trim();
            if (!label) return false;
            await patch(`/versions/${v.id}`, { label });
            toast("Version renamed.");
            reloadProject();
          },
        },
      ],
    });
  }

  function openSplitDialog(v) {
    const tIn = input({ value: v.title || v.label || "", autofocus: true });
    dialog({
      title: "Split into separate document",
      subtitle: "Files stay in their folders; this version becomes its own card in your library.",
      cls: "sm",
      body: field("Title for new document", tIn),
      actions: [
        { label: "Cancel" },
        {
          label: "Split off",
          cls: "primary",
          main: true,
          fn: async () => {
            const r = await post(`/projects/${project.id}/split`, { version_ids: [v.id], title: tIn.value.trim() || null });
            toast(`Split into "${r.project.title}".`);
            navigate(`/p/${r.project.id}`);
          },
        },
      ],
    });
  }

  async function openRestoreDialog(m) {
    try {
      const mom = await get(`/projects/${project.id}/moment?key=${encodeURIComponent(m.key)}`);
      const filesList = mom.files || [];
      let chosenPath = mom.path || filesList[0]?.path || "";
      if (!await ask("Restore file?", `Write "${chosenPath}" from "${m.title}" back onto the current main version as a new save?`, "Restore", "primary")) return;
      await post(`/projects/${project.id}/restore`, { key: m.key, path: chosenPath });
      toast(`Restored ${chosenPath}.`);
      reloadProject();
    } catch (e) { fail(e); }
  }

  function drawComparePlaceholder() {
    fill(rightCol, h("div.panel",
      h("h2", "Compare"),
      h("p.mut.mt-sm", pickA || pickB
        ? "Pick a second version, saved state, or commit on the left to see a word-level diff."
        : "Pick any two points on the timeline to compare them word by word or generate a marked-up PDF.")));
  }

  async function loadCompare() {
    if (!pickA || !pickB) return;
    fill(rightCol, h("div.panel", h("div.mut", "Comparing…")));
    try {
      const url = `/projects/${project.id}/compare?a=${encodeURIComponent(pickA)}&b=${encodeURIComponent(pickB)}`
        + (activeDiffPath ? `&path=${encodeURIComponent(activeDiffPath)}` : "");
      compareData = await get(url);
      if (destroyed) return;
      activeDiffPath = compareData.path;
      drawCompare();
    } catch (e) {
      fill(rightCol, h("div.panel", h("div.err-text", e.message)));
    }
  }

  async function startMarkedUpPdf() {
    if (!pickA || !pickB) return;
    try {
      const r = await post(`/projects/${project.id}/compare/pdf`, { a: pickA, b: pickB });
      markedBuildId = r.build.id;
      toast("Building marked-up PDF with latexdiff…");
      drawCompare();
    } catch (e) { fail(e); }
  }

  function openMarkedPdfModal(pdfUrl) {
    const holder = h("div", { style: { height: "72vh", display: "flex", flexDirection: "column" } });
    let pv = null;
    dialog({
      title: "Marked-up PDF (latexdiff)",
      cls: "xl",
      body: holder,
      onclose: () => pv?.destroy(),
      actions: [{ label: "Close", main: true }],
    });
    pv = createPdfViewer(holder, { url: pdfUrl, compact: true });
  }

  function drawCompare() {
    if (!compareData) return drawComparePlaceholder();
    const { a, b, files: cFiles, path, hunks, stats, note } = compareData;
    const changedFiles = (cFiles || []).filter((f) => f.status !== "same");

    const fileBtns = (cFiles || []).map((f) => h("button.btn.xs" + (f.path === path ? ".active" : ""), {
      type: "button",
      onclick: () => { activeDiffPath = f.path; loadCompare(); },
    }, f.path, f.status !== "same" ? h("span.mono", { style: { fontSize: "11px" } }, `+${f.added}/-${f.removed}`) : null));

    const diffRows = [];
    for (const hk of (hunks || [])) {
      diffRows.push(h("tr.diff-hunk-sep",
        h("td", { colspan: diffStyle === "side" ? 4 : 3 }, `@@ -${hk.a_line} +${hk.b_line} @@`)));
      let al = hk.a_line, bl = hk.b_line;
      for (const r of (hk.rows || [])) {
        if (diffStyle === "inline") {
          if (r.t === "eq") {
            diffRows.push(h("tr", h("td.ln", String(al++)), h("td.ln", String(bl++)), h("td", r.a ?? r.b ?? "")));
          } else if (r.t === "del") {
            diffRows.push(h("tr.r-del", h("td.ln", String(al++)), h("td.ln", ""), h("td", `- ${r.a ?? ""}`)));
          } else if (r.t === "add") {
            diffRows.push(h("tr.r-add", h("td.ln", ""), h("td.ln", String(bl++)), h("td", `+ ${r.b ?? ""}`)));
          } else {
            const spans = (r.spans || []).map((sp) => sp.t === "del" ? h("span.w-del", sp.s) : sp.t === "add" ? h("span.w-add", sp.s) : sp.s);
            diffRows.push(h("tr.r-mod", h("td.ln", String(al++)), h("td.ln", String(bl++)), h("td", spans.length ? spans : (r.b ?? ""))));
          }
        } else {
          // Side-by-side
          if (r.t === "eq") {
            diffRows.push(h("tr",
              h("td.ln", String(al++)), h("td", { style: { width: "46%" } }, r.a ?? ""),
              h("td.ln", String(bl++)), h("td", { style: { width: "46%" } }, r.b ?? r.a ?? "")));
          } else if (r.t === "del") {
            diffRows.push(h("tr.r-del",
              h("td.ln", String(al++)), h("td", r.a ?? ""),
              h("td.ln", ""), h("td", "")));
          } else if (r.t === "add") {
            diffRows.push(h("tr.r-add",
              h("td.ln", ""), h("td", ""),
              h("td.ln", String(bl++)), h("td", r.b ?? "")));
          } else {
            const leftSpans = (r.spans || []).filter((sp) => sp.t !== "add").map((sp) => sp.t === "del" ? h("span.w-del", sp.s) : sp.s);
            const rightSpans = (r.spans || []).filter((sp) => sp.t !== "del").map((sp) => sp.t === "add" ? h("span.w-add", sp.s) : sp.s);
            diffRows.push(h("tr.r-mod",
              h("td.ln", String(al++)), h("td", leftSpans.length ? leftSpans : (r.a ?? "")),
              h("td.ln", String(bl++)), h("td", rightSpans.length ? rightSpans : (r.b ?? ""))));
          }
        }
      }
    }

    fill(rightCol, h("div.stack-v",
      h("div.panel.stack-v.sm",
        h("div.row.between.wrap",
          h("div",
            h("h2", `${a?.title || pickA} → ${b?.title || pickB}`),
            h("div.mut.mono", { style: { fontSize: "12px", marginTop: "3px" } },
              `+${stats?.words_added || 0} words · -${stats?.words_removed || 0} words · ${plural(changedFiles.length, "changed file")}`)),
          h("div.row",
            segmented([
              { value: "side", label: "Side by side" },
              { value: "inline", label: "Inline" },
            ], diffStyle, (v) => { diffStyle = v; drawCompare(); }, "Diff layout"),
            btn(markedBuildId ? "Building PDF…" : "Marked-up PDF", startMarkedUpPdf, "primary sm", "file", { disabled: !!markedBuildId }))),
        note ? h("p.mut", { style: { fontSize: "13px" } }, note) : null,
        stats?.sections_changed?.length ? h("div.row.wrap",
          h("span.needs-label", "Sections changed"),
          ...stats.sections_changed.slice(0, 8).map((s) => h("span.badge", s)),
          stats.sections_changed.length > 8 ? h("span.badge", { title: stats.sections_changed.slice(8).join("\n") },
            `${stats.sections_changed.length - 8} more`) : null) : null,
        fileBtns.length > 1 ? h("div.row.wrap", ...fileBtns) : null),

      h("div.diff-box",
        diffRows.length
          ? h("table.diff-table", h("tbody", diffRows))
          : h("div.mut.pad-sm", "No textual differences in this file."))));
  }

  const unsub = live.on("build.finished", (ev) => {
    if (markedBuildId && ev.build?.id === markedBuildId) {
      markedBuildId = null;
      drawCompare();
      if (ev.build.status === "ok" && ev.build.pdf_url) {
        openMarkedPdfModal(ev.build.pdf_url);
      } else {
        toast("Marked-up PDF failed to build.", { bad: true });
      }
    }
  });

  loadTimeline();
  return () => { destroyed = true; unsub(); };
}
