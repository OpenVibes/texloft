// Document Figures / Assets tab: Missing FIRST (with "found in ..." -> Use this one / adopt),
// Used figures contact sheet, Unused figures, other files plain list, Icons glyph grid.
// Upload, rename, delete, open full size.

import { get, post, del, uploadForm } from "../api.js";
import {
  h, fill, btn, ibtn, icon, input, field, dialog, ask, toast, fail, bytes, plural,
} from "../ui.js";

export function renderFiguresTab(mount, ctx) {
  const { version: v, canEdit, isOwner, jumpToSource, reloadProject } = ctx;
  if (!v) {
    fill(mount, h("div.page.narrow", h("div.panel", h("p.mut", "No version available."))));
    return () => {};
  }

  let destroyed = false;
  let files = [];
  let icons = [];
  let totals = {};

  const page = h("div.page", h("div.mut", "Loading assets…"));
  fill(mount, page);

  async function load() {
    try {
      const r = await get(`/versions/${v.id}/files`);
      if (destroyed) return;
      files = r.files || [];
      icons = r.icons || [];
      totals = r.totals || {};
      draw();
    } catch (e) { fail(e); }
  }

  function openFullSize(f) {
    const rawUrl = `/api/v1/versions/${v.id}/raw?path=${encodeURIComponent(f.path)}`;
    const isImg = /\.(png|jpe?g|webp|gif|svg)$/i.test(f.path);
    const body = isImg
      ? h("div", { style: { textAlign: "center", background: "var(--paper)", padding: "12px", borderRadius: "6px" } },
          h("img", { src: rawUrl, alt: f.path, style: { maxWidth: "100%", maxHeight: "70vh", objectFit: "contain" } }))
      : h("div.stack-v",
          h("p.mut", `Preview for ${f.mime || f.path}`),
          f.thumb_url ? h("img", { src: f.thumb_url, alt: f.path, style: { maxWidth: "100%", maxHeight: "60vh", objectFit: "contain", background: "var(--paper)", padding: "8px", borderRadius: "6px" } }) : null);

    dialog({
      title: f.path,
      subtitle: [f.meta?.width && f.meta?.height ? `${f.meta.width}×${f.meta.height}` : null, bytes(f.size)].filter(Boolean).join(" · "),
      cls: "lg",
      body,
      actions: [
        { label: "Download", fn: () => { window.location.href = `${rawUrl}&download=1`; return false; } },
        { label: "Close", main: true },
      ],
    });
  }

  function openRenameDialog(f) {
    const toIn = input({ class: "mono", value: f.path, autofocus: true });
    dialog({
      title: "Rename / move file",
      cls: "sm",
      body: field("New path inside project", toIn),
      actions: [
        { label: "Cancel" },
        {
          label: "Move",
          cls: "primary",
          main: true,
          fn: async () => {
            const to = toIn.value.trim().replace(/^\/+/, "");
            if (!to || to === f.path) return false;
            await post(`/versions/${v.id}/files/move`, { path: f.path, to });
            toast(`Moved to ${to}.`);
            load();
          },
        },
      ],
    });
  }

  async function deleteFile(f) {
    if (!await ask("Move file to trash?", `Move "${f.path}" to the press's trash? It can be restored from Clean-up.`, "Move to trash")) return;
    try {
      await del(`/versions/${v.id}/file?path=${encodeURIComponent(f.path)}`);
      toast(`Moved ${f.path} to trash.`);
      load();
    } catch (e) { fail(e); }
  }

  async function adoptFile(missingPath, foundAbs) {
    try {
      const r = await post(`/versions/${v.id}/files/adopt`, { items: [{ path: missingPath, from: foundAbs }] });
      if (r.skipped?.length) {
        toast(`Could not adopt: ${r.skipped[0].why}`, { bad: true });
      } else {
        toast(`Copied ${missingPath} into project.`);
        await load();
        reloadProject({ keepTab: true });
      }
    } catch (e) { fail(e); }
  }

  function openUploadDialog() {
    let pickedFile = null;
    const pathIn = input({ class: "mono", placeholder: "figures/chart.png" });
    const fileIn = h("input", {
      type: "file",
      onchange: (e) => {
        pickedFile = e.target.files?.[0] || null;
        if (pickedFile && !pathIn.value.trim()) {
          const isFig = /\.(png|jpe?g|pdf|eps|svg|webp)$/i.test(pickedFile.name);
          pathIn.value = isFig ? `figures/${pickedFile.name}` : pickedFile.name;
        }
      },
    });
    dialog({
      title: "Upload file",
      cls: "sm",
      body: h("div.stack-v",
        field("Choose file", fileIn),
        field("Destination path inside project", pathIn)),
      actions: [
        { label: "Cancel" },
        {
          label: "Upload",
          cls: "primary",
          main: true,
          fn: async () => {
            if (!pickedFile) { toast("Pick a file first.", { bad: true }); return false; }
            const dest = pathIn.value.trim().replace(/^\/+/, "") || pickedFile.name;
            const fd = new FormData();
            fd.append("file", pickedFile, pickedFile.name);
            fd.append("path", dest);
            await uploadForm(`/versions/${v.id}/files/upload`, fd);
            toast(`Uploaded ${dest}.`);
            load();
          },
        },
      ],
    });
  }

  function figureCard(f) {
    const dims = f.meta?.width && f.meta?.height ? `${f.meta.width}×${f.meta.height}` : f.meta?.pages ? `${f.meta.pages} pp` : null;
    const places = (f.used_by || []).slice(0, 3);
    return h("article.fig-card" + (f.state === "missing" ? ".missing" : ""),
      f.state !== "missing"
        ? h("div.fig-thumb", { onclick: () => openFullSize(f), title: "Open full size" },
            f.thumb_url
              ? h("img", { src: f.thumb_url, alt: f.path, loading: "lazy" })
              : h("div.mut.mono", { style: { fontSize: "12px" } }, f.path.split(".").pop()?.toUpperCase() || "FILE"))
        : null,
      h("div.fig-info",
        h("div.mono.truncate", { style: { fontWeight: "600", fontSize: "12.5px" }, title: f.path }, f.path),
        h("div.mut.mono", { style: { fontSize: "11.5px" } },
          [dims, f.size != null ? bytes(f.size) : null, f.state !== "used" ? f.state : null].filter(Boolean).join(" · ")),
        places.length ? h("div.row.wrap", { style: { gap: "4px" } },
          places.map((u) => h("button.place-link", {
            type: "button",
            onclick: () => jumpToSource(u.path, u.line),
          }, `${u.path}:${u.line}`))) : null,
        f.state === "missing" && f.found?.length ? h("div.stack-v.sm.mt-sm",
          f.found.map((cand) => h("div.row.between", {
            style: { padding: "6px 8px", border: "1px solid var(--line)", borderRadius: "4px", background: "var(--bg)", gap: "6px" },
          },
            h("span.mono.mut.truncate", { style: { fontSize: "11.5px" }, title: cand }, `Found in ${cand}`),
            isOwner && v.online ? btn("Use this one", () => adoptFile(f.path, cand), "xs primary") : null))) : null,
        f.state !== "missing" ? h("div.row", { style: { marginTop: "4px", gap: "4px" } },
          btn("Open", () => openFullSize(f), "xs ghost"),
          canEdit && v.online ? btn("Rename", () => openRenameDialog(f), "xs ghost") : null,
          canEdit && v.online ? btn("Delete", () => deleteFile(f), "xs ghost") : null) : null));
  }

  function draw() {
    const missing = files.filter((f) => f.state === "missing");
    const usedFigs = files.filter((f) => f.kind === "figure" && f.state === "used");
    const unusedFigs = files.filter((f) => f.kind === "figure" && f.state === "unused");
    const otherFiles = files.filter((f) => f.kind !== "figure" && f.state !== "missing");

    fill(page,
      h("div.row.between.wrap",
        h("div",
          h("h1", "Figures & assets"),
          h("p.mut", `${plural(usedFigs.length, "used figure")} · ${plural(otherFiles.length, "source & support file")} · ${bytes(totals.bytes || 0)}`)),
        canEdit && v.online ? btn("Upload file", openUploadDialog, "primary sm", "upload") : null),

      // 1. Missing FIRST when there are any
      missing.length ? h("section.mt-md",
        h("div.row", { style: { marginBottom: "10px" } },
          h("h2.err-text", `Missing (${missing.length})`),
          h("span.mut", { style: { fontSize: "13px" } }, "Referenced in the LaTeX source but not found in this folder.")),
        h("div.fig-grid", missing.map(figureCard))) : null,

      // 2. Used figures contact sheet
      h("section.mt-lg",
        h("h2", { style: { marginBottom: "10px" } }, `Used figures (${usedFigs.length})`),
        usedFigs.length
          ? h("div.fig-grid", usedFigs.map(figureCard))
          : h("div.panel", h("p.mut", "No figures are included in this version."))),

      // 3. Unused figures
      unusedFigs.length ? h("section.mt-lg",
        h("h2", { style: { marginBottom: "10px" } }, `Unused figures (${unusedFigs.length})`),
        h("div.fig-grid", unusedFigs.map(figureCard))) : null,

      // 4. Other files (inputs, bib, class, style, fonts, listings) as a plain list
      h("section.panel.mt-lg",
        h("div.panel-head", h("h2", `Inputs, bibliography, classes & fonts (${otherFiles.length})`)),
        h("table.plain-table",
          h("thead", h("tr", h("th", "Path"), h("th", "Kind"), h("th", "Size"), h("th.hide-sm", "Used by"), h("th"))),
          h("tbody", otherFiles.map((f) => h("tr",
            h("td.mono", f.path),
            h("td", h("span.badge", f.kind)),
            h("td.mono.mut", bytes(f.size)),
            h("td.hide-sm", h("div.row.wrap", { style: { gap: "4px" } },
              (f.used_by || []).slice(0, 3).map((u) => h("button.place-link", {
                type: "button",
                onclick: () => jumpToSource(u.path, u.line),
              }, `${u.path}:${u.line}`)))),
            h("td", h("div.row", { style: { justifyContent: "flex-end" } },
              f.editable || f.stored ? btn(f.editable ? "Edit" : "Open", () => jumpToSource(f.path, 1), "xs ghost") : null,
              canEdit && v.online && f.kind !== "root" ? btn("Rename", () => openRenameDialog(f), "xs ghost") : null,
              canEdit && v.online && f.kind !== "root" ? btn("Delete", () => deleteFile(f), "xs ghost") : null))))))),

      // 5. Icons glyph grid
      icons.length ? h("section.mt-lg",
        h("h2", { style: { marginBottom: "10px" } }, `Symbol icons (${icons.length})`),
        h("div.glyph-grid", icons.map((ic) => h("button.glyph-card", {
          type: "button",
          onclick: () => {
            const first = ic.used_by?.[0];
            if (first) jumpToSource(first.path, first.line);
          },
        },
          h("div.glyph-box", ic.svg_url
            ? h("img", { src: ic.svg_url, alt: ic.command })
            : h("span.mono.accent-text", { style: { fontSize: "13px" } }, ic.name || "✦")),
          h("div.mono", { style: { fontSize: "12px" } }, ic.command),
          h("div.mut.mono", { style: { fontSize: "11px" } }, `${ic.package || "icon"} · ×${ic.count}`))))) : null);
  }

  load();
  return () => { destroyed = true; };
}
