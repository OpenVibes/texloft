// Document Write tab: 3 resizable & collapsible panes (files, CodeMirror editor, live PDF),
// phone tabs, LaTeX completion, autosave + 409 conflict resolution, problems + AI Explain/Apply,
// live build log, SyncTeX both ways, and AI Rewrite with word-level diff preview.

import { get, post, put, uploadForm, streamPost, live } from "../api.js";
import { state, prefs, subscribe } from "../state.js";
import { createLatexEditor, countLatexWords } from "../editor.js";
import { createPdfViewer } from "../pdf.js";
import { markdownEl } from "../md.js";
import {
  h, fill, btn, ibtn, icon, input, select, field, dialog, toast, fail, debounce, plural,
} from "../ui.js";

// Simple word-level diff for AI Rewrite preview
function wordDiffSpans(before, after) {
  const a = (before || "").split(/(\s+)/);
  const b = (after || "").split(/(\s+)/);
  // LCS DP capped for speed
  if (a.length * b.length > 90000) {
    return [h("span.w-del", before), " ", h("span.w-add", after)];
  }
  const m = a.length, n = b.length;
  const dp = Array.from({ length: m + 1 }, () => new Int32Array(n + 1));
  for (let i = m - 1; i >= 0; i--) {
    for (let j = n - 1; j >= 0; j--) {
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const out = [];
  let i = 0, j = 0;
  while (i < m && j < n) {
    if (a[i] === b[j]) { out.push(a[i]); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) { out.push(h("span.w-del", a[i])); i++; }
    else { out.push(h("span.w-add", b[j])); j++; }
  }
  while (i < m) { out.push(h("span.w-del", a[i++])); }
  while (j < n) { out.push(h("span.w-add", b[j++])); }
  return out;
}

export function renderWriteTab(mount, ctx) {
  const { project, version: v, canEdit, consumeJump, triggerBuild, reloadProject } = ctx;
  if (!v) {
    fill(mount, h("div.page.narrow", h("div.panel", h("p.mut", "No version available."))));
    return () => {};
  }

  let destroyed = false;
  let files = [];
  let references = [];
  let detail = null;
  let activePath = null;
  let baseSha = null;
  let fileReadOnly = !canEdit || !v.online;
  let dirty = false;
  let saving = null;             // the save under way, if any
  let opening = 0;               // counts file openings, so a slow one never lands on a later one
  let editor = null;
  let pdfViewer = null;
  let lastBuild = v.last_build || null;
  let buildProblems = [];
  let buildLogText = "";
  let drawerTab = "problems"; // "problems" | "log"
  let drawerCollapsed = false;
  let mobilePane = "editor"; // "files" | "editor" | "pdf"
  let filesCollapsed = !!prefs.get("write.filesCollapsed", false);
  let pdfCollapsed = !!prefs.get("write.pdfCollapsed", false);
  let selectionState = { line: 1, from: 0, to: 0, text: "" };

  // ---- Build DOM layout
  const mobileBar = h("div.write-mobile-tabs");
  const filesPane = h("aside.pane.pane-files" + (filesCollapsed ? ".collapsed" : ""));
  const resizerLeft = h("div.resizer", { title: "Resize file tree" });
  const editorPane = h("section.pane.pane-editor");
  const resizerRight = h("div.resizer", { title: "Resize PDF preview" });
  const pdfPane = h("aside.pane.pane-pdf" + (pdfCollapsed ? ".collapsed" : ""));
  const panesEl = h("div.write-panes", { dataset: { mobile: mobilePane } },
    filesPane, resizerLeft, editorPane, resizerRight, pdfPane);

  const shell = h("div.write-shell", mobileBar, panesEl);
  fill(mount, shell);

  function drawMobileTabs() {
    fill(mobileBar, ["files", "editor", "pdf"].map((m) =>
      btn(m === "pdf" ? "PDF" : m[0].toUpperCase() + m.slice(1), () => {
        mobilePane = m;
        panesEl.dataset.mobile = m;
        drawMobileTabs();
      }, "sm" + (mobilePane === m ? " active" : ""))));
  }
  drawMobileTabs();

  // Drag resizers
  function wireResizer(bar, targetPane, side) {
    bar.addEventListener("mousedown", (e) => {
      e.preventDefault();
      bar.classList.add("dragging");
      const startX = e.clientX;
      const startW = targetPane.getBoundingClientRect().width;
      const move = (ev) => {
        const dx = ev.clientX - startX;
        const next = side === "left" ? startW + dx : startW - dx;
        targetPane.style.width = `${Math.max(180, Math.min(720, next))}px`;
      };
      const up = () => {
        bar.classList.remove("dragging");
        window.removeEventListener("mousemove", move);
        window.removeEventListener("mouseup", up);
      };
      window.addEventListener("mousemove", move);
      window.addEventListener("mouseup", up);
    });
  }
  wireResizer(resizerLeft, filesPane, "left");
  wireResizer(resizerRight, pdfPane, "right");

  // ---- Left Pane: File tree
  const treeEl = h("div.file-tree", h("div.mut.pad-sm", "Loading files…"));
  const uploadInput = h("input", {
    type: "file",
    hidden: true,
    onchange: async (e) => {
      const f = e.target.files?.[0];
      if (!f) return;
      e.target.value = "";
      try {
        const fd = new FormData();
        fd.append("file", f, f.name);
        fd.append("path", f.name);
        await uploadForm(`/versions/${v.id}/files/upload`, fd);
        toast(`Uploaded ${f.name}.`);
        await loadMeta();
      } catch (err) { fail(err); }
    },
  });

  fill(filesPane,
    h("div.pane-head",
      h("span.title-sm", "Files"),
      h("div.row", { style: { marginLeft: "auto", gap: "2px" } },
        canEdit && v.online ? ibtn("plus", "New file", () => openNewFileDialog(), "sm") : null,
        canEdit && v.online ? ibtn("upload", "Upload file", () => uploadInput.click(), "sm") : null,
        ibtn("left", "Collapse files", () => toggleFilesPane(), "sm"))),
    uploadInput,
    treeEl);

  function toggleFilesPane() {
    filesCollapsed = !filesCollapsed;
    prefs.set("write.filesCollapsed", filesCollapsed);
    filesPane.classList.toggle("collapsed", filesCollapsed);
    resizerLeft.style.display = filesCollapsed ? "none" : "";
    btnShowFiles.classList.toggle("active", !filesCollapsed);
  }
  function togglePdfPane() {
    pdfCollapsed = !pdfCollapsed;
    prefs.set("write.pdfCollapsed", pdfCollapsed);
    pdfPane.classList.toggle("collapsed", pdfCollapsed);
    resizerRight.style.display = pdfCollapsed ? "none" : "";
    btnShowPdf.classList.toggle("active", !pdfCollapsed);
  }
  if (filesCollapsed) resizerLeft.style.display = "none";
  if (pdfCollapsed) resizerRight.style.display = "none";

  function drawFileTree() {
    if (!files.length) {
      fill(treeEl, h("div.mut.pad-sm", "No files."));
      return;
    }
    // Group by folder
    const groups = new Map();
    for (const f of files) {
      const slash = f.path.lastIndexOf("/");
      const dir = slash >= 0 ? f.path.slice(0, slash) : "";
      if (!groups.has(dir)) groups.set(dir, []);
      groups.get(dir).push(f);
    }
    const dirs = [...groups.keys()].sort((a, b) => (a === "" ? -1 : b === "" ? 1 : a.localeCompare(b)));
    const nodes = [];
    for (const dir of dirs) {
      if (dir) nodes.push(h("div.ft-dir", icon("folder", 13), dir));
      const list = groups.get(dir).sort((a, b) => {
        if (a.kind === "root") return -1;
        if (b.kind === "root") return 1;
        return a.path.localeCompare(b.path);
      });
      for (const f of list) {
        const base = dir ? f.path.slice(dir.length + 1) : f.path;
        const isTextual = f.editable || f.stored || ["root", "tex", "bib", "class", "style", "bst", "listing", "data"].includes(f.kind);
        nodes.push(h("button", {
          type: "button",
          class: `ft-file${f.path === activePath ? " active" : ""}${f.state === "missing" ? " missing" : f.state === "unused" ? " unused" : ""}`,
          style: dir ? { paddingLeft: "22px" } : null,
          onclick: () => {
            if (f.state === "missing") { ctx.switchTab("figures"); return; }
            if (!isTextual) { ctx.switchTab("figures"); return; }
            openFile(f.path);
            if (window.innerWidth <= 760) { mobilePane = "editor"; panesEl.dataset.mobile = "editor"; drawMobileTabs(); }
          },
        },
          icon(f.kind === "figure" ? "image" : "file", 13),
          h("span.truncate", base),
          f.state !== "used" ? h("span", { class: `ft-state ${f.state}` }, f.state) : null));
      }
    }
    fill(treeEl, nodes);
  }

  function openNewFileDialog() {
    const pIn = input({ class: "mono", placeholder: "sections/methods.tex", autofocus: true });
    dialog({
      title: "New file",
      cls: "sm",
      body: field("Path inside project", pIn),
      actions: [
        { label: "Cancel" },
        {
          label: "Create",
          cls: "primary",
          main: true,
          fn: async () => {
            const path = pIn.value.trim().replace(/^\/+/, "");
            if (!path) return false;
            await put(`/versions/${v.id}/file`, { path, text: "", base_sha: null, create: true });
            toast(`Created ${path}.`);
            await loadMeta();
            openFile(path);
          },
        },
      ],
    });
  }

  // ---- Center Pane: Toolbar + CodeMirror + Bottom Drawer
  const btnShowFiles = ibtn("sidebar", "Toggle files pane", toggleFilesPane, "sm" + (!filesCollapsed ? " active" : ""));
  const btnShowPdf = ibtn("columns", "Toggle live PDF pane", togglePdfPane, "sm" + (!pdfCollapsed ? " active" : ""));
  const pathLbl = h("span.ed-path.truncate", v.root);
  const statusLbl = h("span.ed-status", "");
  const wordsLbl = h("span.ed-status", { title: "Words in the whole document" }, v.words ? `${v.words.toLocaleString()} words` : "");
  let docWords = v.words || 0;   // in the whole document
  let wordsAway = 0;             // of those, what isn't in the open file (as counted here)
  const outlineSlot = h("span");
  const rewriteBtn = btn("Rewrite…", () => openRewriteDialog(), "xs", "spark", { hidden: true });
  const saveBtn = btn("Save", () => saveFile(false), "xs", null, { disabled: true });
  const syncBtn = btn("Show in PDF", () => showInPdf(), "xs ghost", "target");

  const edMount = h("div.ed-mount");

  // Drawer (Problems + Build Log)
  const drawerBar = h("div.ed-drawer-bar");
  const drawerBody = h("div.ed-drawer-body");
  const drawer = h("div.ed-drawer", drawerBar, drawerBody);

  fill(editorPane,
    h("div.ed-toolbar",
      btnShowFiles,
      pathLbl,
      outlineSlot,
      h("div.row", { style: { marginLeft: "auto", gap: "6px" } },
        rewriteBtn,
        wordsLbl,
        h("span.ed-sep", "·"),
        statusLbl,
        syncBtn,
        canEdit && v.online ? saveBtn : null,
        btnShowPdf)),
    edMount,
    drawer);

  function drawOutlineSelect() {
    const out = detail?.outline || [];
    if (!out.length) { fill(outlineSlot); return; }
    fill(outlineSlot, select(
      [{ value: "", label: "Outline…" }, ...out.map((o, i) => ({
        value: String(i),
        label: `${"  ".repeat(Math.max(0, (o.level || 1) - 1))}${o.number ? o.number + " " : ""}${o.title}`,
      }))],
      "",
      (val) => {
        const item = out[Number(val)];
        if (item) openFile(item.path || v.root, item.line || 1);
      },
      { class: "sm", style: { maxWidth: "170px" }, "aria-label": "Jump to section" },
    ));
  }

  function drawDrawer() {
    const errN = buildProblems.filter((p) => p.level === "error").length;
    const warnN = buildProblems.filter((p) => p.level === "warning").length;

    fill(drawerBar,
      h("button.dtab" + (drawerTab === "problems" ? ".active" : ""), {
        type: "button",
        onclick: () => { drawerTab = "problems"; drawerCollapsed = false; drawer.classList.remove("collapsed"); drawDrawer(); },
      }, `Problems (${buildProblems.length})`,
        errN ? h("span.err-text.mono", { style: { marginLeft: "5px", fontSize: "11px" } }, `${errN} err`) : null,
        warnN ? h("span.warn-text.mono", { style: { marginLeft: "5px", fontSize: "11px" } }, `${warnN} warn`) : null),
      h("button.dtab" + (drawerTab === "log" ? ".active" : ""), {
        type: "button",
        onclick: () => { drawerTab = "log"; drawerCollapsed = false; drawer.classList.remove("collapsed"); drawDrawer(); },
      }, "Build log"),
      h("div.row", { style: { marginLeft: "auto" } },
        lastBuild ? h("span.mono.faint", { style: { fontSize: "11.5px" } },
          `Build #${lastBuild.id} · ${lastBuild.status}${lastBuild.seconds ? ` (${lastBuild.seconds.toFixed(1)}s)` : ""}`) : null,
        ibtn(drawerCollapsed ? "up" : "down", drawerCollapsed ? "Expand panel" : "Collapse panel", () => {
          drawerCollapsed = !drawerCollapsed;
          drawer.classList.toggle("collapsed", drawerCollapsed);
          drawDrawer();
        }, "sm")));

    if (drawerCollapsed) return;

    if (drawerTab === "log") {
      fill(drawerBody, buildLogText
        ? h("pre.build-log", buildLogText)
        : h("div.mut", { style: { fontSize: "12.5px" } }, "No build log yet. Press Build or ⌘↵ to compile."));
      drawerBody.scrollTop = drawerBody.scrollHeight;
      return;
    }

    if (!buildProblems.length) {
      fill(drawerBody, h("div.mut", { style: { fontSize: "12.5px" } },
        lastBuild?.status === "ok" ? "No errors or warnings in the last build." : "No problems recorded yet."));
      return;
    }

    fill(drawerBody, buildProblems.map((prob, idx) => h("div.prob-row",
      h("span", { class: `prob-lvl ${prob.level || "info"}` }, prob.level || "info"),
      h("div.grow",
        h("div", prob.message),
        prob.hint ? h("div.prob-hint", prob.hint) : null,
        prob.path ? h("button.place-link.mt-sm", {
          type: "button",
          onclick: () => openFile(prob.path, prob.line || 1),
        }, `${prob.path}${prob.line ? `:${prob.line}` : ""}`) : null),
      lastBuild && canEdit ? btn("Explain", () => openExplainDialog(lastBuild.id, prob.i ?? idx, prob), "xs", "spark") : null)));
  }

  // ---- AI Explain & Patch Apply dialog
  async function openExplainDialog(buildId, problemIdx, prob) {
    const content = h("div.stack-v", h("div.mut", "Asking local AI to explain this error…"));
    let patchData = null;

    const dlg = dialog({
      title: "Explain build problem",
      subtitle: prob.path ? `${prob.path}${prob.line ? `:${prob.line}` : ""}` : prob.message,
      cls: "lg",
      body: content,
      actions: [{ label: "Close" }],
    });

    try {
      const r = await post("/ai/explain", { build_id: buildId, problem: problemIdx });
      patchData = r.patch;
      const kids = [
        markdownEl(r.explanation || "No explanation returned."),
      ];
      if (patchData) {
        kids.push(
          h("div.stack-v.sm",
            h("div.row.between",
              h("span.lbl.mono", `Proposed patch · ${patchData.path}:${patchData.start_line}–${patchData.end_line}`),
              btn("Apply patch", async () => {
                await applyAiPatch(patchData);
                dlg.close();
              }, "primary sm", "check")),
            h("div.diff-box",
              h("table.diff-table",
                h("tbody",
                  ...(patchData.before || "").split("\n").map((ln, i) =>
                    h("tr.r-del", h("td.ln", String((patchData.start_line || 1) + i)), h("td", `- ${ln}`))),
                  ...(patchData.after || "").split("\n").map((ln, i) =>
                    h("tr.r-add", h("td.ln", String((patchData.start_line || 1) + i)), h("td", `+ ${ln}`))))))));
      }
      if (r.model) kids.push(h("div.faint.mono", { style: { fontSize: "11.5px" } }, `Model: ${r.model}`));
      fill(content, kids);
    } catch (e) {
      fill(content, h("div.err-text", e.code === "ai_off" ? "Local AI is currently off or unreachable." : e.message));
    }
  }

  async function applyAiPatch(p) {
    if (!p?.path) return;
    if (p.path !== activePath) {
      await openFile(p.path, p.start_line || 1);
    }
    if (!editor || activePath !== p.path || fileReadOnly) return;
    editor.replaceLines(p.start_line || 1, p.end_line || p.start_line || 1, p.after ?? "");
    dirty = true;
    saveBtn.disabled = false;
    await saveFile(false);
    toast(`Applied patch to ${p.path}.`);
  }

  // ---- AI Rewrite selection dialog
  function openRewriteDialog() {
    const sel = editor?.getSelection();
    if (!sel || !sel.text) {
      toast("Select text in the editor first.");
      return;
    }
    const instIn = input({ placeholder: "e.g. Make this paragraph more concise and formal", autofocus: true });
    const diffSlot = h("div");
    let rewritten = "";
    let applyBtn = null;

    const runRewrite = async () => {
      const instruction = instIn.value.trim() || "Improve clarity while keeping LaTeX commands intact.";
      rewritten = "";
      fill(diffSlot, h("div.mut", "Rewriting…"));
      try {
        await streamPost("/ai/rewrite", {
          version_id: v.id,
          path: activePath,
          text: sel.text,
          instruction,
          stream: true,
        }, (chunk) => {
          if (chunk.t) {
            rewritten += chunk.t;
            fill(diffSlot,
              h("div.lbl", "Proposed change (word diff)"),
              h("div.code-box", { style: { whiteSpace: "pre-wrap", lineHeight: "1.6" } }, ...wordDiffSpans(sel.text, rewritten)));
          }
          if (chunk.done && applyBtn) applyBtn.disabled = !rewritten;
        });
      } catch (e) {
        fill(diffSlot, h("div.err-text", e.code === "ai_off" ? "Local AI is off or unreachable." : e.message));
      }
    };

    const dlg = dialog({
      title: "Rewrite selection",
      subtitle: `${activePath} · ${sel.text.length} characters selected`,
      cls: "lg",
      body: h("div.stack-v",
        h("div.row",
          h("div.grow", field("Instruction", instIn)),
          btn("Generate", runRewrite, "primary sm", "spark", { style: { alignSelf: "flex-end" } })),
        diffSlot),
      actions: [
        { label: "Cancel" },
        {
          label: "Replace selection",
          cls: "primary",
          fn: () => {
            if (!rewritten) return false;
            editor.replaceRange(sel.from, sel.to, rewritten);
            dirty = true;
            saveBtn.disabled = false;
            toast("Replaced selection.");
          },
        },
      ],
    });
    applyBtn = dlg.box.querySelector(".dialog-foot .btn.primary");
    if (applyBtn) applyBtn.disabled = true;
  }

  // ---- Autosave & 409 Conflict Dialog
  const autosaveDebounced = debounce(() => {
    if (dirty && !fileReadOnly && state.settings.editor?.autosave) {
      saveFile(false, true);
    }
  }, 1600);

  // One save at a time; a second one waits for the first and then saves what was typed meanwhile.
  async function saveFile(andBuild = false, isAuto = false) {
    while (saving) await saving;
    if (!activePath || !editor || fileReadOnly || (!dirty && !andBuild)) return;
    saving = writeFile(andBuild, isAuto);
    try { await saving; } finally { saving = null; }
  }

  async function writeFile(andBuild, isAuto) {
    const path = activePath;
    const text = editor.getText();
    try {
      if (dirty) {
        statusLbl.textContent = "Saving…";
        const r = await put(`/versions/${v.id}/file`, { path, text, base_sha: baseSha });
        baseSha = r.sha;
        dirty = editor.getText() !== text;
        saveBtn.disabled = !dirty;
        statusLbl.textContent = dirty ? "Unsaved" : "Saved";
        if (dirty && !destroyed) autosaveDebounced();
      }
      if (andBuild || (!isAuto && state.settings.build_on_save)) {
        await triggerBuild();
      }
    } catch (e) {
      if (e.status === 409 && e.code === "changed") {
        statusLbl.textContent = "Conflict";
        openConflictDialog(path, text, e.data?.text ?? "", e.data?.sha || null);
      } else {
        statusLbl.textContent = "Save failed";
        fail(e);
      }
    }
  }

  function openConflictDialog(path, mine, theirs, diskSha) {
    let showBoth = false;
    const diffWrap = h("div", { hidden: true });
    const renderBoth = () => {
      fill(diffWrap,
        h("div.grid-2.mt-sm",
          h("div", h("div.lbl", "Yours (in browser)"), h("pre.code-box", { style: { maxHeight: "260px" } }, mine)),
          h("div", h("div.lbl", "On disk"), h("pre.code-box", { style: { maxHeight: "260px" } }, theirs))));
    };

    dialog({
      title: "File changed on disk",
      subtitle: `${path} was modified outside Texloft since you opened it.`,
      cls: "lg",
      body: h("div.stack-v",
        h("p.mut", "Choose whether to overwrite disk with your version, discard yours and load the disk version, or inspect both side by side."),
        btn("See both", () => {
          showBoth = !showBoth;
          diffWrap.hidden = !showBoth;
          if (showBoth) renderBoth();
        }, "sm"),
        diffWrap),
      actions: [
        {
          label: "Take theirs",
          fn: () => {
            if (destroyed || activePath !== path) return;   // the page moved on; the disk already has theirs
            baseSha = diskSha;
            editor.reload(theirs);
            dirty = false;
            saveBtn.disabled = true;
            statusLbl.textContent = "Loaded disk version";
            toast("Loaded the version from disk.");
          },
        },
        {
          label: "Keep mine (overwrite)",
          cls: "primary",
          main: true,
          fn: async () => {
            const r = await put(`/versions/${v.id}/file`, { path, text: mine, base_sha: diskSha });
            toast("Saved your version.");
            if (destroyed || activePath !== path) return;
            baseSha = r.sha;
            dirty = editor.getText() !== mine;
            saveBtn.disabled = !dirty;
            statusLbl.textContent = dirty ? "Unsaved" : "Saved";
          },
        },
      ],
    });
  }

  // ---- Show in PDF (SyncTeX view)
  async function showInPdf() {
    if (!activePath || !editor) return;
    const line = editor.getLine();
    try {
      const r = await get(`/versions/${v.id}/synctex/view?path=${encodeURIComponent(activePath)}&line=${line}`);
      if (pdfCollapsed) togglePdfPane();
      if (window.innerWidth <= 760) { mobilePane = "pdf"; panesEl.dataset.mobile = "pdf"; drawMobileTabs(); }
      await pdfViewer?.flashRect(r.page, r.x, r.y, r.w, r.h);
    } catch (e) {
      if (e.code === "no_synctex") toast("Build once first to enable Show in PDF.", { bad: true });
      else fail(e);
    }
  }

  // ---- Right Pane: Live PDF viewer
  pdfViewer = createPdfViewer(pdfPane, {
    url: v.pdf_url,
    storageKey: `pdf.page.p${project.id}`,
    compact: true,
    onDoubleClick: async ({ page, x, y }) => {
      try {
        const r = await get(`/versions/${v.id}/synctex/edit?page=${page}&x=${x.toFixed(2)}&y=${y.toFixed(2)}`);
        await openFile(r.path, r.line);
        if (window.innerWidth <= 760) { mobilePane = "editor"; panesEl.dataset.mobile = "editor"; drawMobileTabs(); }
      } catch (e) {
        if (e.code === "no_synctex") toast("Build once first to enable SyncTeX.", { bad: true });
        else fail(e);
      }
    },
  });

  // ---- Open a file in CodeMirror
  async function openFile(path, line = null) {
    if (dirty && activePath && !fileReadOnly) {
      await saveFile(false, true);
      if (dirty) return;            // it couldn't be saved (and says why): stay with it rather than lose it
    }
    const turn = ++opening;
    while (saving) await saving;
    editor?.configure({ readOnly: true });        // until the new text is in
    fileReadOnly = true;
    activePath = path;
    pathLbl.textContent = path;
    statusLbl.textContent = "Loading…";
    drawFileTree();
    try {
      const r = await get(`/versions/${v.id}/file?path=${encodeURIComponent(path)}`);
      if (destroyed || turn !== opening) return;
      baseSha = r.sha;
      fileReadOnly = !canEdit || !!r.read_only || !r.live;
      dirty = false;
      saveBtn.disabled = true;
      statusLbl.textContent = fileReadOnly ? (r.live ? "Read-only" : "Stored copy (offline)") : "Saved";

      if (!editor) {
        const edCfg = state.settings.editor || {};
        editor = createLatexEditor(edMount, {
          doc: r.text || "",
          readOnly: fileReadOnly,
          wrap: edCfg.wrap !== false,
          useVim: !!edCfg.vim,
          fontSize: edCfg.font_size || 14,
          spell: !!edCfg.spell,
          getContext: () => ({
            references,
            labels: [],
            figures: files.filter((f) => f.kind === "figure" && f.state !== "missing"),
          }),
          onChange: (txt) => {
            dirty = true;
            saveBtn.disabled = fileReadOnly;
            statusLbl.textContent = "Unsaved";
            showWords(txt);
            autosaveDebounced();
          },
          onSelection: (sel) => {
            selectionState = sel;
            rewriteBtn.hidden = fileReadOnly || !sel.text || sel.text.trim().length < 3;
          },
          onSave: () => saveFile(false),
          onBuild: () => saveFile(true),
        });
      } else {
        editor.configure({ readOnly: fileReadOnly });
        editor.open(r.text || "");
        rewriteBtn.hidden = true;
      }

      wordsAway = docWords - countLatexWords(r.text || "");
      showWords(r.text || "");
      applyFileProblemsToGutter();
      if (line) editor.goToLine(line);
    } catch (e) {
      if (turn !== opening) return;
      editor?.open("");                           // never leave the last file's text under this one's name
      statusLbl.textContent = "Couldn't open";
      fail(e);
    }
  }

  // The whole document, as the rest of the app counts it, moving with what is typed into this file.
  function showWords(txt) {
    if (!/\.(tex|ltx)$/i.test(activePath)) return;
    docWords = Math.max(0, wordsAway + countLatexWords(txt));
    wordsLbl.textContent = `${docWords.toLocaleString()} words`;
  }

  function applyFileProblemsToGutter() {
    if (!editor) return;
    const mine = buildProblems.filter((p) => !p.path || p.path === activePath);
    editor.setProblems(mine);
  }

  async function loadBuildDetails(buildId) {
    if (!buildId) { drawDrawer(); return; }
    try {
      const [br, log] = await Promise.all([
        get(`/builds/${buildId}`),
        get(`/builds/${buildId}/log`).catch(() => ""),
      ]);
      if (destroyed) return;
      lastBuild = br.build;
      buildProblems = br.build?.problems || [];
      buildLogText = typeof log === "string" ? log : "";
      applyFileProblemsToGutter();
      drawDrawer();
    } catch { drawDrawer(); }
  }

  async function loadMeta() {
    try {
      const [detR, filesR, refsR] = await Promise.all([
        get(`/versions/${v.id}`),
        get(`/versions/${v.id}/files`),
        get(`/versions/${v.id}/references`).catch(() => ({ entries: [] })),
      ]);
      if (destroyed) return;
      detail = detR.version;
      files = filesR.files || [];
      references = refsR.entries || [];
      state.openDoc = { project, version: v, files };
      drawFileTree();
      drawOutlineSelect();
    } catch (e) { fail(e); }
  }

  // Subscribe to settings changes (wrap, vim, font_size, spell)
  const unsubState = subscribe((what) => {
    if (what === "settings" && editor) {
      const edCfg = state.settings.editor || {};
      editor.configure({
        wrap: edCfg.wrap !== false,
        useVim: !!edCfg.vim,
        fontSize: edCfg.font_size || 14,
        spell: !!edCfg.spell,
      });
    }
  });

  // Live SSE events for builds and external file changes
  const unsubs = [
    live.on("build.started", (ev) => {
      if (ev.build?.version_id === v.id) {
        lastBuild = ev.build;
        buildLogText = "";
        buildProblems = [];
        drawerTab = "log";
        drawerCollapsed = false;
        drawer.classList.remove("collapsed");
        drawDrawer();
      }
    }),
    live.on("build.log", (ev) => {
      if (lastBuild && ev.build_id === lastBuild.id) {
        buildLogText += ev.text || "";
        if (drawerTab === "log" && !drawerCollapsed) drawDrawer();
      }
    }),
    live.on("build.finished", async (ev) => {
      if (ev.build?.version_id === v.id) {
        lastBuild = ev.build;
        await loadBuildDetails(ev.build.id);
        if (ev.build.status === "ok" && ev.build.pdf_url) {
          // Reload version to get fresh pdf_url & keep current page
          const fresh = await get(`/versions/${v.id}`).catch(() => null);
          const url = fresh?.version?.pdf_url || ev.build.pdf_url;
          pdfViewer?.load(url, { keepPage: true });
          toast(`Built in ${ev.build.seconds ? ev.build.seconds.toFixed(1) + "s" : "seconds"}.`);
        } else if (ev.build.status === "failed") {
          drawerTab = "problems";
          drawerCollapsed = false;
          drawer.classList.remove("collapsed");
          drawDrawer();
          toast(`Build failed (${plural(ev.build.errors, "error")}).`, { bad: true });
        }
      }
    }),
    live.on("version.changed", (ev) => {
      if (ev.version_id === v.id) {
        loadMeta();
        if (activePath && (ev.paths || []).includes(activePath)) followDisk();
      }
    }),
  ];

  // The open file changed on disk: usually our own save coming back, sometimes another editor. Show the new text
  // only when nothing is being typed here; if something is, the next save finds the difference and asks.
  async function followDisk() {
    const path = activePath;
    while (saving) await saving;
    if (dirty || destroyed || path !== activePath) return;
    try {
      const r = await get(`/versions/${v.id}/file?path=${encodeURIComponent(path)}`);
      if (destroyed || dirty || saving || path !== activePath || r.sha === baseSha) return;
      baseSha = r.sha;
      editor.reload(r.text || "");
      showWords(r.text || "");
      applyFileProblemsToGutter();
    } catch { /* offline for a moment: the next event tries again */ }
  }

  const onUnload = (e) => { if (dirty && !fileReadOnly) e.preventDefault(); };
  window.addEventListener("beforeunload", onUnload);

  // Initial load
  (async () => {
    await loadMeta();
    const jump = consumeJump();
    await openFile(jump?.file || v.root, jump?.line || null);
    await loadBuildDetails(v.last_build?.id);
  })();

  return () => {
    if (dirty && !fileReadOnly) saveFile(false, true);   // leaving the page keeps what was typed; each save is in the timeline
    destroyed = true;
    window.removeEventListener("beforeunload", onUnload);
    unsubState();
    unsubs.forEach((u) => u());
    editor?.destroy();
    pdfViewer?.destroy();
  };
}
