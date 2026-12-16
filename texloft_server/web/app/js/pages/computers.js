// Computers screen (#/computers): computer cards, scan, settings (roots with folder picker,
// ignore list, interval, watch, pdf_beside, auto_clean, lend), and Add a computer live flow.

import { get, post, patch, del, live } from "../api.js";
import { state, refreshShellData } from "../state.js";
import {
  h, fill, btn, ibtn, icon, input, select, field, toggle, segmented, dialog, ask, toast, fail,
  pickFolderDialog, ago, bytes, plural, copyText,
} from "../ui.js";

export function renderComputers(mount) {
  let destroyed = false;
  let computers = state.computers || [];

  const page = h("div.page", h("div.mut", "Loading computers…"));
  fill(mount, page);

  async function load() {
    try {
      const r = await get("/computers");
      if (destroyed) return;
      computers = r.computers || [];
      state.computers = computers;
      draw();
    } catch (e) { fail(e); }
  }

  function draw() {
    fill(page,
      h("div.row.between.wrap",
        h("div",
          h("h1", "Computers"),
          h("p.mut", "Each computer runs texloft-press inside the folders you choose. Your files stay in their folders.")),
        btn("Add a computer", () => openAddComputerDialog(() => { load(); refreshShellData(); }), "primary", "plus")),

      !computers.length
        ? h("div.panel.mt-md", { style: { maxWidth: "680px" } },
            h("h2", "Connect your first computer"),
            h("p.mut.mt-sm", "Give this computer a name to get a one-line install command for Linux or macOS."),
            h("div.mt-md", renderInlineAddComputer({ onConnected: () => { load(); refreshShellData(); } })))
        : h("div.card-grid.mt-md", computers.map((c) => computerCard(c))));
  }

  function computerCard(c) {
    const tex = c.tex;
    const counts = c.counts || {};
    const lastScan = c.last_scan;

    return h("article.panel.stack-v",
      h("div.row.between",
        h("div.row",
          icon("monitor", 16),
          h("h2", c.name),
          h("span", { class: `badge ${c.online ? "ok" : ""}` }, c.online ? "online" : "offline"),
          !c.mine ? h("span.badge.accent", `Lent by ${c.owner}`) : null),
        c.mine ? h("div.row",
          c.online ? btn(c.scanning ? "Scanning…" : "Scan", async () => {
            try {
              await post("/scan", { computer_ids: [c.id] });
              toast(`Scanning ${c.name}…`);
              load();
            } catch (e) { fail(e); }
          }, "xs", "scan", { disabled: c.scanning }) : null,
          btn("Settings", () => openComputerSettings(c, () => { load(); refreshShellData(); }), "xs", "sliders")) : null),

      h("div.stack-v.sm", { style: { fontSize: "13px" } },
        h("div.row.wrap",
          h("span.badge", c.os || "other"),
          tex?.distribution ? h("span.badge", tex.distribution) : h("span.badge", tex ? "TeX found" : "TeX not checked"),
          tex?.sandbox ? h("span.badge.ok", "sandboxed") : h("span.badge", "no sandbox"),
          c.lent ? h("span.badge.accent", "lent to others") : null),
        tex?.engines?.length ? h("div.mut", "Engines: ", h("span.mono", tex.engines.join(", ")),
          tex.latexmk ? " · latexmk" : "",
          tex.synctex ? " · synctex" : "",
          tex.latexdiff ? " · latexdiff" : "") : null,
        c.mine && c.roots?.length ? h("div.mut", "Roots: ", h("span.mono", c.roots.join(", "))) : null,
        h("div.mut",
          c.online ? "Connected" : `Last seen ${ago(c.last_seen)}`,
          lastScan ? ` · Last scan ${ago(lastScan.finished_at || lastScan.started_at)} (${lastScan.status})` : "")),

      h("div.row.wrap", { style: { borderTop: "1px solid var(--line)", paddingTop: "10px", fontSize: "12.5px" } },
        h("span.mono", plural(counts.projects || 0, "doc")),
        h("span.faint", "·"),
        h("span.mono", plural(counts.versions || 0, "version")),
        h("span.faint", "·"),
        h("span.mono", plural(counts.files || 0, "file")),
        counts.leftover_bytes ? [h("span.faint", "·"), h("span.mono.warn-text", `${bytes(counts.leftover_bytes)} leftovers`)] : null));
  }

  const unsubs = [
    live.on("computer.changed", () => load()),
    live.on("scan.started", () => load()),
    live.on("scan.finished", () => load()),
  ];

  load();
  return () => { destroyed = true; unsubs.forEach((u) => u()); };
}

function openComputerSettings(c, onSaved) {
  let roots = [...(c.roots || ["~"])];
  const nameIn = input({ value: c.name });
  const rootsBox = h("div.stack-v.sm");
  const newRootIn = input({ class: "mono sm", placeholder: "~/Papers" });
  const ignoreIn = h("textarea.in.mono", {
    rows: 3,
    value: (c.ignore || []).join("\n"),
    placeholder: "One glob pattern per line (e.g. **/scratch/**)",
  });
  const intervalIn = input({
    type: "number",
    min: "0",
    max: "168",
    value: String(c.auto_scan_hours ?? 6),
    style: { width: "100px" },
  });
  let watchVal = !!c.watch;
  let pdfBesideVal = !!c.pdf_beside;
  let autoCleanVal = c.auto_clean || "off";
  let lentVal = !!c.lent;
  const canLend = !!c.tex?.sandbox;

  const drawRoots = () => {
    fill(rootsBox,
      roots.map((r, i) => h("div.row.between", {
        style: { padding: "5px 8px", border: "1px solid var(--line)", borderRadius: "5px", background: "var(--bg)" },
      },
        h("span.mono", { style: { fontSize: "12.5px" } }, r),
        roots.length > 1 ? ibtn("x", "Remove root", () => { roots.splice(i, 1); drawRoots(); }, "sm") : null)),
      h("div.row",
        newRootIn,
        btn("Add", () => {
          const v = newRootIn.value.trim();
          if (v && !roots.includes(v)) { roots.push(v); newRootIn.value = ""; drawRoots(); }
        }, "sm"),
        c.online ? btn("Browse…", () => pickFolderDialog(c.id, "~", (p) => {
          if (!roots.includes(p)) { roots.push(p); drawRoots(); }
        }), "sm", "folder") : null));
  };
  drawRoots();

  const body = h("div.stack-v",
    field("Name", nameIn),
    h("div.field", h("span.lbl", "Scanned folders (roots)"), rootsBox),
    field("Ignore patterns", ignoreIn, "One per line: a name (old-*), or a folder (~/Work/old)."),
    h("div.grid-2",
      field("Full scan interval (hours)", intervalIn, "0 = scan manually only."),
      field("Automatic cleaning", select([
        { value: "off", label: "Off" },
        { value: "after_build", label: "After build" },
        { value: "daily", label: "Daily" },
      ], autoCleanVal, (v) => { autoCleanVal = v; }))),
    h("div.row.between",
      h("div", h("div", "Watch files for changes"), h("div.mut", { style: { fontSize: "12px" } }, "Light poll detects edits on disk between scans.")),
      toggle(watchVal, (v) => { watchVal = v; }, "Watch files")),
    h("div.row.between",
      h("div", h("div", "Copy PDF beside source"), h("div.mut", { style: { fontSize: "12px" } }, "After a build, write the updated PDF next to the .tex file.")),
      toggle(pdfBesideVal, (v) => { pdfBesideVal = v; }, "Copy PDF beside source")),
    h("div.row.between",
      h("div",
        h("div", "Lend this computer"),
        h("div.mut", { style: { fontSize: "12px" } }, canLend
          ? "Let other accounts keep projects in an isolated guest folder here."
          : "Requires a Linux build sandbox (bwrap) on this computer.")),
      canLend ? toggle(lentVal, (v) => { lentVal = v; }, "Lend computer") : h("span.badge", "Unavailable")),
    h("div.row.between", { style: { borderTop: "1px solid var(--line)", paddingTop: "12px" } },
      btn("Rotate press key…", async () => {
        if (!await ask("Rotate press key?", `Generate a new key for ${c.name}? The old key stops working immediately.`, "Rotate key", "primary")) return;
        const r = await post(`/computers/${c.id}/key`, {});
        showInstallCommandsDialog(c.name, r.install, c.id);
      }, "sm", "key"),
      btn("Remove computer", async () => {
        if (!await ask("Remove computer?", `Remove "${c.name}" from Texloft? Files on that computer are untouched.`, "Remove")) return;
        await del(`/computers/${c.id}`);
        toast(`Removed ${c.name}.`);
        dlg.close();
        onSaved?.();
      }, "sm danger", "trash")));

  const dlg = dialog({
    title: `Settings · ${c.name}`,
    body,
    actions: [
      { label: "Cancel" },
      {
        label: "Save settings",
        cls: "primary",
        main: true,
        fn: async () => {
          const ignore = ignoreIn.value.split("\n").map((s) => s.trim()).filter(Boolean);
          await patch(`/computers/${c.id}`, {
            name: nameIn.value.trim() || c.name,
            roots,
            ignore,
            auto_scan_hours: Math.max(0, Number(intervalIn.value) || 0),
            watch: watchVal,
            pdf_beside: pdfBesideVal,
            auto_clean: autoCleanVal,
            ...(canLend ? { lent: lentVal } : {}),
          });
          toast("Computer settings saved.");
          onSaved?.();
        },
      },
    ],
  });
}

// ---- Reusable Add-a-Computer flow (dialog or inline first-run)
export function renderInlineAddComputer({ onConnected, onCreated } = {}) {
  const wrap = h("div.stack-v");
  const nameIn = input({ placeholder: "e.g. Lab workstation or Laptop", autofocus: true });
  let osVal = /Mac/i.test(navigator.platform) ? "mac" : "linux";
  let unsub = null;

  const formEl = h("div.stack-v",
    h("div.row.wrap",
      h("div.grow", field("Computer name", nameIn)),
      field("OS", select([
        { value: "linux", label: "Linux" },
        { value: "mac", label: "macOS" },
        { value: "other", label: "Other" },
      ], osVal, (v) => { osVal = v; }))),
    h("div.row", btn("Create install command", create, "primary", "terminal")));

  async function create() {
    const name = nameIn.value.trim();
    if (!name) { toast("Give the computer a name.", { bad: true }); return; }
    try {
      const r = await post("/computers", { name, os: osVal });
      onCreated?.(r);
      showCommands(r.computer, r.install);
    } catch (e) { fail(e); }
  }

  function showCommands(comp, install) {
    let tab = osVal === "mac" ? "mac" : "linux";
    const codeEl = h("div.code-box", install[tab] || install.linux);
    const statusEl = h("div.quiet-note",
      icon("clock", 14),
      h("span", `Waiting for ${comp.name} to connect… run the command above in a terminal.`));

    const seg = segmented([
      { value: "linux", label: "Linux" },
      { value: "mac", label: "macOS" },
    ], tab, (v) => { tab = v; codeEl.textContent = install[tab] || install.linux; }, "Install OS");

    unsub?.();
    unsub = live.on("computer.changed", (ev) => {
      if (ev.computer_id === comp.id && ev.online) {
        fill(statusEl, icon("check", 14), h("span.ok-text", `${comp.name} connected! Initial scan will start automatically.`));
        unsub?.();
        onConnected?.(comp);
      }
    });

    fill(wrap,
      h("div.row.between.wrap",
        seg,
        btn("Copy command", () => copyText(install[tab] || install.linux, "Install command copied"), "primary sm", "copy")),
      codeEl,
      statusEl);
  }

  fill(wrap, formEl);
  return wrap;
}

export function openAddComputerDialog(onConnected) {
  let cleanup = null;
  const content = renderInlineAddComputer({
    onConnected: (c) => onConnected?.(c),
  });
  dialog({
    title: "Add a computer",
    subtitle: "The press runs as a small local service and calls out to this server. Nothing connects inward.",
    body: content,
    onclose: () => cleanup?.(),
    actions: [{ label: "Done" }],
  });
}

function showInstallCommandsDialog(name, install, cid) {
  let tab = "linux";
  const codeEl = h("div.code-box", install.linux);
  const statusEl = h("div.quiet-note", icon("clock", 14), h("span", `Waiting for ${name} to reconnect…`));
  const unsub = live.on("computer.changed", (ev) => {
    if (ev.computer_id === cid && ev.online) {
      fill(statusEl, icon("check", 14), h("span.ok-text", `${name} reconnected.`));
      unsub();
    }
  });
  dialog({
    title: `New key for ${name}`,
    subtitle: "Shown once. Run this command on the computer to update its key.",
    body: h("div.stack-v",
      h("div.row.between",
        segmented([{ value: "linux", label: "Linux" }, { value: "mac", label: "macOS" }], tab, (v) => { tab = v; codeEl.textContent = install[tab]; }, "OS"),
        btn("Copy", () => copyText(install[tab], "Copied"), "primary sm", "copy")),
      codeEl,
      statusEl),
    onclose: () => unsub(),
    actions: [{ label: "Close", main: true }],
  });
}
