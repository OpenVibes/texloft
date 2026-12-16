// Document shell (#/p/<id>): header metadata controls, sharing, export, build, and 7 tabs.

import { get, post, patch, del, live } from "../api.js";
import { state, refreshShellData } from "../state.js";
import { invalidatePaletteCache } from "../palette.js";
import {
  h, fill, btn, ibtn, icon, input, select, field, popover, menu, dialog, ask, toast, fail,
  offlineBanner, ago, deadlinePhrase, shortDate, copyText, STATUSES, STATUS_LABEL, KINDS,
} from "../ui.js";
import { renderReadTab } from "./doc_read.js";
import { renderWriteTab } from "./doc_write.js";
import { renderVersionsTab } from "./doc_versions.js";
import { renderFiguresTab } from "./doc_figures.js";
import { renderRefsTab } from "./doc_refs.js";
import { renderCheckTab } from "./doc_check.js";
import { renderNotesTab } from "./doc_notes.js";

const TABS = [
  { id: "read", label: "Read" },
  { id: "write", label: "Write" },
  { id: "versions", label: "Versions" },
  { id: "figures", label: "Figures" },
  { id: "references", label: "References" },
  { id: "check", label: "Check" },
  { id: "notes", label: "Notes" },
];

export function renderDocument(mount, { projectId, query, navigate }) {
  let destroyed = false;
  let data = null; // { project, versions, suggestions, shelves, shares }
  let activeVersionId = query.version ? Number(query.version) : null;
  let activeTab = TABS.some((t) => t.id === query.tab) ? query.tab : "read";
  let pendingJump = query.file ? { file: query.file, line: query.line ? Number(query.line) : 1 } : null;
  let tabCleanup = null;
  let activeBuild = null;

  const headerSlot = h("div");
  const offlineSlot = h("div");
  const bodySlot = h("div.doc-body");
  const page = h("div.page.doc-page", headerSlot, offlineSlot, bodySlot);
  fill(mount, page);

  function currentVersion() {
    if (!data?.versions?.length) return null;
    return data.versions.find((v) => v.id === activeVersionId)
      || data.versions.find((v) => v.id === data.project.main_version_id)
      || data.versions[0];
  }

  function canEdit() {
    return data && (data.project.role === "owner" || data.project.role === "editor");
  }

  function isOwner() {
    return data && data.project.role === "owner";
  }

  function switchTab(nextTab, opts = {}) {
    if (opts.versionId) activeVersionId = opts.versionId;
    if (opts.file) pendingJump = { file: opts.file, line: opts.line || 1 };
    activeTab = nextTab;
    const sp = new URLSearchParams();
    sp.set("tab", activeTab);
    if (activeVersionId && activeVersionId !== data?.project?.main_version_id) sp.set("version", String(activeVersionId));
    if (opts.file) sp.set("file", opts.file);
    if (opts.line) sp.set("line", String(opts.line));
    history.replaceState(null, "", `#/p/${projectId}?${sp.toString()}`);
    renderHeader();
    mountTab();
  }

  function jumpToSource(filePath, line = 1, versionId = null) {
    switchTab("write", { file: filePath, line, versionId: versionId || activeVersionId });
  }

  async function triggerBuild({ clean = false, engine = null } = {}) {
    const v = currentVersion();
    if (!v) return;
    if (!v.online) {
      toast(`${v.computer || "This computer"} is offline. Cannot compile right now.`, { bad: true });
      return;
    }
    try {
      const body = { clean, trigger: "button" };
      if (engine) body.engine = engine;
      const r = await post(`/versions/${v.id}/build`, body);
      activeBuild = r.build;
      toast("Build started…");
      renderHeader();
    } catch (e) { fail(e); }
  }

  async function saveProjectPatch(partial, silent = false) {
    try {
      const r = await patch(`/projects/${projectId}`, partial);
      data.project = r.project;
      invalidatePaletteCache();
      renderHeader();
      if (!silent) toast("Saved.");
    } catch (e) { fail(e); }
  }

  function renderHeader() {
    if (!data) return;
    const p = data.project;
    const v = currentVersion();
    const building = v?.pdf === "building" || (activeBuild && (activeBuild.status === "queued" || activeBuild.status === "running"));

    // Title edit in place
    const titleEl = canEdit()
      ? h("input.doc-title-edit", {
          value: p.title,
          title: p.title,
          "aria-label": "Document title",
          onblur: (e) => {
            const val = e.target.value.trim();
            if (val && val !== p.title) saveProjectPatch({ title: val }, true);
            else e.target.value = p.title;
          },
          onkeydown: (e) => { if (e.key === "Enter") e.target.blur(); },
        })
      : h("h1", { style: { fontSize: "21px" } }, p.title);

    // Status picker
    const statusBtn = h("button.meta-pill", {
      type: "button",
      disabled: !canEdit(),
      onclick: (e) => menu(e.currentTarget, STATUSES.map((s) => ({
        label: STATUS_LABEL[s],
        active: p.status === s,
        fn: () => saveProjectPatch({ status: s }, true),
      }))),
    }, STATUS_LABEL[p.status] || p.status);

    // Kind picker
    const kindBtn = h("button.meta-pill.muted", {
      type: "button",
      disabled: !canEdit(),
      onclick: (e) => menu(e.currentTarget, KINDS.map((k) => ({
        label: k[0].toUpperCase() + k.slice(1),
        active: p.kind === k,
        fn: () => saveProjectPatch({ kind: k }, true),
      }))),
    }, p.kind);

    // Deadline pill
    const dlText = p.deadline ? `${shortDate(p.deadline)} · ${deadlinePhrase(p.deadline)}` : "Set deadline";
    const dlBtn = h("button.meta-pill" + (p.deadline ? "" : ".muted"), {
      type: "button",
      disabled: !canEdit(),
      title: p.deadline || "",
      onclick: (e) => {
        const dateIn = input({ type: "date", value: p.deadline || "" });
        const pop = popover(e.currentTarget, h("div.stack-v.sm.pad-sm",
          field("Deadline", dateIn),
          h("div.row.between",
            p.deadline ? btn("Clear", () => { pop.close(); saveProjectPatch({ deadline: null }, true); }, "xs ghost") : h("span"),
            btn("Save", () => { pop.close(); saveProjectPatch({ deadline: dateIn.value || null }, true); }, "xs primary"))));
      },
    }, icon("clock", 12), dlText);

    // Venue pill
    const venueBtn = h("button.meta-pill" + (p.venue ? "" : ".muted"), {
      type: "button",
      disabled: !canEdit(),
      onclick: (e) => {
        const venIn = input({ value: p.venue || "", placeholder: "Journal or conference…" });
        const pop = popover(e.currentTarget, h("div.stack-v.sm.pad-sm",
          field("Venue", venIn),
          h("div.row", { style: { justifyContent: "flex-end" } },
            btn("Save", () => { pop.close(); saveProjectPatch({ venue: venIn.value.trim() || null }, true); }, "xs primary"))));
        venIn.focus();
      },
    }, p.venue || "Add venue");

    // Shelves button
    const shelfNames = (state.shelves || []).filter((s) => (p.shelf_ids || []).includes(s.id));
    const shelfBtn = isOwner() ? h("button.meta-pill" + (shelfNames.length ? "" : ".muted"), {
      type: "button",
      onclick: (e) => {
        const all = state.shelves || [];
        if (!all.length) return toast("Create a shelf in Library first.");
        const cur = new Set(p.shelf_ids || []);
        const boxes = all.map((s) => h("label.row", { style: { padding: "4px 6px", cursor: "pointer", fontSize: "13px" } },
          h("input", {
            type: "checkbox",
            checked: cur.has(s.id),
            onchange: async (ev) => {
              if (ev.target.checked) cur.add(s.id); else cur.delete(s.id);
              await saveProjectPatch({ shelf_ids: [...cur] }, true);
              refreshShellData();
            },
          }),
          h("span", s.name)));
        popover(e.currentTarget, h("div.stack-v.sm.pad-sm", h("span.lbl", "Shelves"), ...boxes));
      },
    }, icon("shelf", 12), shelfNames.length ? shelfNames.map((s) => s.name).join(", ") : "Shelves") : null;

    // Tags
    const tagEls = (p.tags || []).map((tg) => h("span.tag-chip",
      `#${tg}`,
      canEdit() ? h("button", {
        type: "button",
        "aria-label": `Remove tag ${tg}`,
        onclick: () => saveProjectPatch({ tags: (p.tags || []).filter((x) => x !== tg) }, true),
      }, "×") : null));

    const addTagBtn = canEdit() ? h("button.meta-pill.muted", {
      type: "button",
      onclick: (e) => {
        const tgIn = input({ class: "sm", placeholder: "tag-name" });
        const pop = popover(e.currentTarget, h("div.row.pad-sm",
          tgIn,
          btn("Add", () => {
            const t = tgIn.value.trim().toLowerCase().replace(/^#/, "");
            pop.close();
            if (t && !(p.tags || []).includes(t)) saveProjectPatch({ tags: [...(p.tags || []), t] }, true);
          }, "xs primary")));
        tgIn.focus();
        tgIn.onkeydown = (ev) => {
          if (ev.key === "Enter") {
            ev.preventDefault();
            const t = tgIn.value.trim().toLowerCase().replace(/^#/, "");
            pop.close();
            if (t && !(p.tags || []).includes(t)) saveProjectPatch({ tags: [...(p.tags || []), t] }, true);
          }
        };
      },
    }, icon("tag", 12), "+ tag") : null;

    // Actions: Star, Share, Export, Build
    const starBtn = isOwner() ? ibtn(p.starred ? "starFill" : "star", p.starred ? "Unstar" : "Star", () => saveProjectPatch({ starred: !p.starred }, true), p.starred ? "active" : "") : null;

    const shareBtn = isOwner() ? btn("Share", () => openShareDialog(data, v, () => loadProject()), "sm", "share") : null;

    const exportBtn = btn("Export", (e) => {
      if (!v) return;
      menu(e.currentTarget, [
        { label: "Download PDF", icon: "download", disabled: !v.pdf_url, fn: () => { window.location.href = `/api/v1/versions/${v.id}/export?what=pdf`; } },
        { label: "Sources (.zip)", sub: "Only used files", icon: "download", fn: () => { window.location.href = `/api/v1/versions/${v.id}/export?what=sources`; } },
        { label: "arXiv bundle (.zip)", sub: "Adds .bbl, strips comments, flattens figures", icon: "download", fn: () => { window.location.href = `/api/v1/versions/${v.id}/export?what=arxiv`; } },
      ], { align: "right" });
    }, "sm", "download");

    const buildGroup = canEdit() ? h("div.row", { style: { gap: "3px" } },
      building
        ? btn("Cancel build", async () => {
            const bid = activeBuild?.id || v?.last_build?.id;
            if (bid) { await post(`/builds/${bid}/cancel`, {}); toast("Build cancelled."); loadProject(); }
          }, "sm danger", "stop")
        : btn("Build", () => triggerBuild(), "primary sm", "play", { disabled: !v?.online }),
      ibtn("down", "Build options", (e) => menu(e.currentTarget, [
        { label: "Clean build", sub: "Start from an empty build cache", icon: "scan", disabled: !v?.online, fn: () => triggerBuild({ clean: true }) },
        "-",
        { label: `Engine: auto (${v?.engine || "pdflatex"})`, active: p.engine === "auto", fn: () => saveProjectPatch({ engine: "auto" }) },
        { label: "Engine: pdfLaTeX", active: p.engine === "pdflatex", fn: () => saveProjectPatch({ engine: "pdflatex" }) },
        { label: "Engine: XeLaTeX", active: p.engine === "xelatex", fn: () => saveProjectPatch({ engine: "xelatex" }) },
        { label: "Engine: LuaLaTeX", active: p.engine === "lualatex", fn: () => saveProjectPatch({ engine: "lualatex" }) },
        "-",
        { label: p.shell_escape ? "Disable shell-escape" : "Enable shell-escape", fn: () => saveProjectPatch({ shell_escape: !p.shell_escape }) },
      ], { align: "right" }), "sm")) : null;

    // Tabs with quiet counters
    const tabsEl = h("nav.doc-tabs", { role: "tablist", "aria-label": "Document sections" },
      TABS.map((tb) => {
        let badge = null;
        if (tb.id === "versions" && p.versions_count > 1) badge = h("span.tab-badge", String(p.versions_count));
        if (tb.id === "figures" && (v?.missing || 0) > 0) badge = h("span.tab-badge.err", `${v.missing} missing`);
        if (tb.id === "write" && (p.errors || 0) > 0) badge = h("span.tab-badge.err", String(p.errors));
        return h("button", {
          type: "button",
          role: "tab",
          class: activeTab === tb.id ? "active" : "",
          "aria-selected": String(activeTab === tb.id),
          onclick: () => switchTab(tb.id),
        }, tb.label, badge);
      }));

    fill(headerSlot, h("header.doc-header",
      h("div.doc-header-top",
        ibtn("left", "Back to library", () => navigate("/"), "sm"),
        titleEl,
        p.role !== "owner" ? h("span.badge", `${p.role} · shared by ${p.owner_name || "owner"}`) : null,
        h("div.doc-header-actions", starBtn, shareBtn, exportBtn, buildGroup)),
      h("div.doc-header-meta",
        kindBtn, statusBtn, dlBtn, venueBtn, shelfBtn,
        ...tagEls, addTagBtn,
        v ? h("span.faint.mono.doc-where", { style: { marginLeft: "auto", fontSize: "11.5px" } },
          `${v.computer || ""} · ${v.pages ? `${v.pages} pp · ` : ""}${ago(v.modified_at)}`) : null),
      tabsEl));

    if (v && !v.online) {
      fill(offlineSlot, h("div", { style: { padding: "8px 20px 0" } }, offlineBanner(v.computer)));
    } else {
      fill(offlineSlot);
    }
  }

  function mountTab() {
    tabCleanup?.();
    tabCleanup = null;
    if (!data) return;
    page.classList.toggle("fill-vh", activeTab === "read" || activeTab === "write");
    if (activeTab === "read" || activeTab === "write") window.scrollTo(0, 0);
    const v = currentVersion();
    const ctx = {
      project: data.project,
      versions: data.versions,
      version: v,
      canEdit: canEdit(),
      isOwner: isOwner(),
      navigate,
      switchTab,
      jumpToSource,
      triggerBuild,
      reloadProject: loadProject,
      setVersion: (vid) => { activeVersionId = vid; renderHeader(); mountTab(); },
      consumeJump: () => { const j = pendingJump; pendingJump = null; return j; },
    };

    if (activeTab === "read") tabCleanup = renderReadTab(bodySlot, ctx);
    else if (activeTab === "write") tabCleanup = renderWriteTab(bodySlot, ctx);
    else if (activeTab === "versions") tabCleanup = renderVersionsTab(bodySlot, ctx);
    else if (activeTab === "figures") tabCleanup = renderFiguresTab(bodySlot, ctx);
    else if (activeTab === "references") tabCleanup = renderRefsTab(bodySlot, ctx);
    else if (activeTab === "check") tabCleanup = renderCheckTab(bodySlot, ctx);
    else if (activeTab === "notes") tabCleanup = renderNotesTab(bodySlot, ctx);
  }

  async function loadProject({ keepTab = false } = {}) {
    try {
      const r = await get(`/projects/${projectId}`);
      if (destroyed) return;
      data = r;
      if (!activeVersionId || !data.versions.some((v) => v.id === activeVersionId)) {
        activeVersionId = data.project.main_version_id || data.versions[0]?.id || null;
      }
      // Update openDoc context for ⌘K file jumps
      const v = currentVersion();
      if (v) {
        get(`/versions/${v.id}/files`).then((fr) => {
          if (!destroyed) state.openDoc = { project: data.project, version: v, files: fr.files || [] };
        }).catch(() => {});
      }
      renderHeader();
      if (!keepTab) mountTab();
    } catch (e) {
      fill(bodySlot, h("div.page.narrow",
        h("div.panel",
          h("h2", "Document not available"),
          h("p.mut.mt-sm", e.message),
          h("div.mt-md", btn("Back to Library", () => navigate("/"), "primary sm")))));
    }
  }

  const unsubs = [
    live.on("project.changed", (ev) => {
      if (ev.project_id === Number(projectId)) loadProject({ keepTab: activeTab === "write" });
    }),
    live.on("build.started", (ev) => {
      if (ev.build?.project_id === Number(projectId)) { activeBuild = ev.build; renderHeader(); }
    }),
    live.on("build.finished", (ev) => {
      if (ev.build?.project_id === Number(projectId)) {
        activeBuild = ev.build;
        loadProject({ keepTab: activeTab === "write" });
      }
    }),
  ];

  loadProject();

  return () => {
    destroyed = true;
    tabCleanup?.();
    state.openDoc = null;
    unsubs.forEach((u) => u());
  };
}

// ---- Share dialog (collaborators + expiring public PDF links)
function openShareDialog(data, version, onChanged) {
  const pid = data.project.id;
  const emailIn = input({ type: "email", placeholder: "colleague@example.com" });
  let roleVal = "viewer";
  let daysVal = "30";

  const sharesBox = h("div.stack-v.sm");
  const linksBox = h("div.stack-v.sm", h("div.mut", "Loading links…"));

  function drawShares(shares) {
    if (!shares.length) {
      fill(sharesBox, h("div.mut", { style: { fontSize: "13px" } }, "Not shared with any other accounts yet."));
      return;
    }
    fill(sharesBox, shares.map((s) => h("div.row.between", {
      style: { padding: "6px 8px", border: "1px solid var(--line)", borderRadius: "5px" },
    },
      h("div", h("div", s.name || s.email), h("div.mut.mono", { style: { fontSize: "11.5px" } }, `${s.email} · ${s.role}`)),
      btn("Remove", async () => {
        await del(`/projects/${pid}/shares/${s.user_id}`);
        data.shares = data.shares.filter((x) => x.user_id !== s.user_id);
        drawShares(data.shares);
        onChanged?.();
      }, "xs danger"))));
  }

  async function loadLinks() {
    try {
      const r = await get(`/projects/${pid}/links`);
      const links = r.links || [];
      if (!links.length) {
        fill(linksBox, h("div.mut", { style: { fontSize: "13px" } }, "No active public PDF links."));
        return;
      }
      fill(linksBox, links.map((l) => h("div.row.between", {
        style: { padding: "6px 8px", border: "1px solid var(--line)", borderRadius: "5px", fontSize: "12.5px" },
      },
        h("div",
          h("div.mono", `Link #${l.id} · ${l.opens} opens`),
          h("div.mut", `Expires ${new Date(l.expires_at).toLocaleDateString()}`)),
        btn("Revoke", async () => {
          await del(`/links/${l.id}`);
          toast("Share link revoked.");
          loadLinks();
        }, "xs danger"))));
    } catch (e) { fill(linksBox, h("div.err-text", e.message)); }
  }

  drawShares(data.shares || []);
  loadLinks();

  dialog({
    title: `Share · ${data.project.title}`,
    body: h("div.stack-v.lg",
      h("div.stack-v.sm",
        h("h3", "People on this server"),
        h("div.row.wrap",
          h("div.grow", emailIn),
          select([{ value: "viewer", label: "Viewer" }, { value: "editor", label: "Editor" }], roleVal, (v) => { roleVal = v; }),
          btn("Share", async () => {
            const email = emailIn.value.trim();
            if (!email) return;
            try {
              const r = await post(`/projects/${pid}/shares`, { email, role: roleVal });
              data.shares = r.shares || [];
              emailIn.value = "";
              drawShares(data.shares);
              toast(`Shared with ${email}.`);
              onChanged?.();
            } catch (e) { fail(e); }
          }, "primary sm")),
        sharesBox),

      h("div.stack-v.sm", { style: { borderTop: "1px solid var(--line)", paddingTop: "14px" } },
        h("h3", "Expiring PDF link"),
        h("p.mut", { style: { fontSize: "13px" } }, "Anyone with this link can view or download the PDF until it expires."),
        h("div.row",
          select([
            { value: "7", label: "7 days" },
            { value: "30", label: "30 days" },
            { value: "90", label: "90 days" },
          ], daysVal, (v) => { daysVal = v; }),
          btn("Create link", async () => {
            if (!version) return;
            try {
              const r = await post(`/versions/${version.id}/share`, { days: Number(daysVal) });
              const fullUrl = `${location.origin}${r.url_path}`;
              await copyText(fullUrl, "Share link copied to clipboard");
              loadLinks();
            } catch (e) { fail(e); }
          }, "sm", "link")),
        linksBox)),
    actions: [{ label: "Done", main: true }],
  });
}
