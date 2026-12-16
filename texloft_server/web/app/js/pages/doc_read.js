// Document Read tab: pdf.js viewer + version picker preserving page + double-click SyncTeX jump.

import { get } from "../api.js";
import { createPdfViewer } from "../pdf.js";
import { h, fill, select, btn, toast, fail, ago } from "../ui.js";

export function renderReadTab(mount, ctx) {
  const { project, versions, version, jumpToSource, triggerBuild, setVersion } = ctx;
  const v = version;

  if (!v) {
    fill(mount, h("div.page.narrow", h("div.panel", h("p.mut", "This document has no versions yet."))));
    return () => {};
  }

  let viewer = null;

  const verOpts = (versions || []).map((ver) => ({
    value: String(ver.id),
    label: `${ver.label}${ver.id === project.main_version_id ? " (main)" : ""} · ${ago(ver.modified_at)}`,
  }));

  const verPicker = versions.length > 1
    ? select(verOpts, String(v.id), (nextId) => {
        const chosen = versions.find((x) => x.id === Number(nextId));
        if (!chosen) return;
        const curPage = viewer?.getPage() || 1;
        if (chosen.pdf_url && viewer) {
          viewer.load(chosen.pdf_url, { page: curPage });
        }
        setVersion(chosen.id);
      }, { class: "sm", "aria-label": "Draft version", style: { maxWidth: "240px" } })
    : h("span.badge", v.label);

  const container = h("div", { style: { flex: "1", minHeight: "0", height: "100%", display: "flex", flexDirection: "column" } });
  fill(mount, container);

  if (!v.pdf_url) {
    fill(container, h("div.page.narrow",
      h("div.panel", { style: { textAlign: "center", padding: "44px 24px" } },
        h("h2", "No PDF built yet"),
        h("p.mut.mt-sm", v.online
          ? "Compile this document to view its typeset pages, outline, and SyncTeX links."
          : `${v.computer || "This computer"} is offline and no PDF was stored from an earlier build.`),
        h("div.row", { style: { justifyContent: "center", marginTop: "16px" } },
          v.online && ctx.canEdit ? btn("Build PDF now", () => triggerBuild(), "primary", "play") : null,
          btn("Open in Write", () => ctx.switchTab("write"), "", "edit")))));
    return () => {};
  }

  viewer = createPdfViewer(container, {
    url: v.pdf_url,
    storageKey: `pdf.page.p${project.id}`,
    leftSlot: verPicker,
    onDoubleClick: async ({ page, x, y }) => {
      try {
        const r = await get(`/versions/${v.id}/synctex/edit?page=${page}&x=${x.toFixed(2)}&y=${y.toFixed(2)}`);
        toast(`Jumping to ${r.path}:${r.line}`);
        jumpToSource(r.path, r.line, v.id);
      } catch (e) {
        if (e.code === "no_synctex") {
          toast("Build this version here once to enable SyncTeX double-click.", { bad: true });
        } else {
          fail(e);
        }
      }
    },
  });

  return () => viewer?.destroy();
}
