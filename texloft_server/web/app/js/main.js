// Texloft web app entry point: top bar shell, hash router, single SSE live stream,
// global drag-drop .zip/.tex import, keyboard shortcuts (⌘K, ?, g l/s/c/m).

import { get, post, live, whenSignedOut } from "./api.js";
import { state, prefs, applyTheme, refreshShellData, subscribe, isAdmin } from "./state.js";
import { h, fill, icon, menu, toast, fail, ago, MOD } from "./ui.js";
import { openPalette, openShortcutsDialog, invalidatePaletteCache } from "./palette.js";
import { renderAuth } from "./pages/auth.js";
import { renderLibrary, openNewDocumentDialog } from "./pages/library.js";
import { renderSearch } from "./pages/search.js";
import { renderClean } from "./pages/clean.js";
import { renderComputers } from "./pages/computers.js";
import { renderDocument } from "./pages/doc.js";
import { renderSettings, renderAiAccess, renderActivity, renderStorage, renderPeople } from "./pages/account.js";

const root = document.getElementById("root");
let currentCleanup = null;
let shellMounted = false;
let mainSlot = null;
let navLinks = {};
let scanBtnEl = null;
let acctBtnEl = null;

// The section open last opens again when the app is started without an address of its own.
const SECTIONS = ["/", "/search", "/clean", "/computers"];
const lastSection = () => {
  const last = prefs.get("last.section", "/");
  return SECTIONS.includes(last) ? last : "/";
};

// Apply cached theme immediately before fetch to avoid flash
applyTheme(prefs.get("theme", "dark"));

function parseHash() {
  const raw = (location.hash || "#/").slice(1) || "/";
  const [pathPart, qsPart] = raw.split("?");
  const path = pathPart.startsWith("/") ? pathPart : "/" + pathPart;
  const query = {};
  if (qsPart) {
    for (const [k, v] of new URLSearchParams(qsPart)) query[k] = v;
  }
  return { path, query };
}

function navigate(target) {
  const next = target.startsWith("#") ? target : "#" + target;
  if (location.hash === next) route();
  else location.hash = next;
}

async function triggerScanAll() {
  try {
    const r = await post("/scan", {});
    const req = r.requested?.length || 0;
    const off = r.offline?.length || 0;
    if (req) {
      toast(`Scanning ${req} computer${req === 1 ? "" : "s"}…`);
    } else if (off) {
      toast("Your computers are currently offline.", { bad: true });
    } else {
      toast("Add a computer first to scan.");
    }
  } catch (e) { fail(e); }
}

function updateTopBar() {
  if (!shellMounted) return;
  const { path } = parseHash();
  const activeKey = path.startsWith("/search") ? "search"
    : path.startsWith("/clean") ? "clean"
    : path.startsWith("/computers") ? "computers"
    : (path === "/" || path.startsWith("/p/")) ? "library"
    : "";

  for (const [k, a] of Object.entries(navLinks)) {
    a.classList.toggle("active", k === activeKey);
  }

  // Update Clean-up indicator dot if leftovers > 0
  const loCount = state.home?.counts?.leftovers || 0;
  const cleanLink = navLinks.clean;
  if (cleanLink) {
    let dot = cleanLink.querySelector(".dot");
    if (loCount > 0 && !dot) cleanLink.append(h("span.dot", { title: `${loCount} leftovers` }));
    else if (loCount === 0 && dot) dot.remove();
  }

  // Update Scan button text
  if (scanBtnEl) {
    const sc = state.scanning;
    const last = state.home?.last_scan;
    if (sc && sc.status === "running") {
      scanBtnEl.classList.add("running");
      const filesN = sc.counts?.tex_files || sc.counts?.files || 0;
      fill(scanBtnEl, icon("scan", 15), h("span", filesN ? `Scanning (${filesN})…` : "Scanning…"));
    } else {
      scanBtnEl.classList.remove("running");
      fill(scanBtnEl, icon("scan", 15));
      scanBtnEl.title = last?.finished_at ? `Scan now (last scan ${ago(last.finished_at)})` : "Scan now";
    }
  }

  if (acctBtnEl && state.user) {
    const label = state.user.name || state.user.email.split("@")[0];
    const initials = label.slice(0, 2).toUpperCase();
    fill(acctBtnEl, h("span.avatar", initials));
    acctBtnEl.title = label;
    acctBtnEl.setAttribute("aria-label", `Account: ${label}`);
  }
}

function mountShell() {
  if (shellMounted) return;
  shellMounted = true;

  const mkNav = (key, label, href) => {
    const a = h("a", {
      href: "#" + href,
      onclick: (e) => { e.preventDefault(); navigate(href); },
    }, label);
    navLinks[key] = a;
    return a;
  };

  scanBtnEl = h("button.scan-btn", { type: "button", "aria-label": "Scan now", onclick: triggerScanAll }, icon("scan", 15));
  const cmdkBtn = h("button.cmdk-btn", {
    type: "button",
    title: `Jump to anything (${MOD}K)`,
    "aria-label": "Jump to anything",
    onclick: () => openPalette({
      navigate,
      onScan: triggerScanAll,
      onNewDoc: () => openNewDocumentDialog({ onCreated: (p) => navigate(`/p/${p.id}?tab=write`) }),
    }),
  }, h("kbd", `${MOD}K`));

  acctBtnEl = h("button.acct-btn", {
    type: "button",
    "aria-haspopup": "menu",
    onclick: (e) => menu(e.currentTarget, [
      { label: "Settings", icon: "sliders", fn: () => navigate("/settings") },
      { label: "AI access", icon: "key", fn: () => navigate("/ai-access") },
      { label: "Activity", icon: "clock", fn: () => navigate("/activity") },
      { label: "Storage", icon: "db", fn: () => navigate("/storage") },
      isAdmin() ? { label: "People", sub: "Accounts & server", icon: "users", fn: () => navigate("/people") } : null,
      "-",
      { label: "Shortcuts", hint: "?", icon: "info", fn: () => openShortcutsDialog() },
      { label: "Sign out", icon: "out", cls: "danger", fn: signOut },
    ], { align: "right" }),
  });

  const topbar = h("header.topbar",
    h("a.brand", { href: "#/", onclick: (e) => { e.preventDefault(); navigate("/"); } },
      h("img", { src: "./icon.svg", alt: "" }),
      h("span", "Texloft")),
    h("nav.topnav", { "aria-label": "Main sections" },
      mkNav("library", "Library", "/"),
      mkNav("search", "Search", "/search"),
      mkNav("clean", "Clean-up", "/clean"),
      mkNav("computers", "Computers", "/computers")),
    h("div.top-right", scanBtnEl, cmdkBtn, acctBtnEl));

  mainSlot = h("main.main-wrap");
  fill(root, topbar, mainSlot);
  updateTopBar();
}

function unmountShell() {
  currentCleanup?.();
  currentCleanup = null;
  shellMounted = false;
  mainSlot = null;
  navLinks = {};
  scanBtnEl = null;
  acctBtnEl = null;
}

async function signOut() {
  try { await post("/auth/logout", {}); } catch { /* ignore */ }
  live.stop();
  state.user = null;
  state.home = null;
  state.computers = [];
  state.shelves = [];
  state.openDoc = null;
  invalidatePaletteCache();
  prefs.set("last.section", "/");
  prefs.set("library.shelf", null);
  unmountShell();
  navigate("/login");
  route();
}

whenSignedOut(() => {
  if (!state.user) return;
  live.stop();
  state.user = null;
  unmountShell();
  route();
});

function route() {
  currentCleanup?.();
  currentCleanup = null;

  const { path, query } = parseHash();

  // Public auth routes (join / reset work even if signed out; login/register when signed out)
  const joinM = path.match(/^\/join\/([^/]+)$/);
  const resetM = path.match(/^\/reset\/([^/]+)$/);

  if (!state.user || joinM || resetM) {
    unmountShell();
    const mode = joinM ? "join" : resetM ? "reset" : path === "/register" ? "register" : null;
    const token = joinM?.[1] || resetM?.[1] || null;
    renderAuth(root, {
      mode,
      token,
      navigate,
      onAuthed: async (user) => {
        state.user = user;
        live.start();
        await refreshShellData();
        navigate(lastSection());
      },
    });
    return;
  }

  mountShell();
  updateTopBar();
  if (SECTIONS.includes(path)) prefs.set("last.section", path);

  const docM = path.match(/^\/p\/(\d+)$/);
  if (docM) {
    document.title = "Texloft";
    currentCleanup = renderDocument(mainSlot, { projectId: Number(docM[1]), query, navigate });
  } else if (path.startsWith("/search")) {
    document.title = "Search · Texloft";
    currentCleanup = renderSearch(mainSlot, { navigate, query });
  } else if (path.startsWith("/clean")) {
    document.title = "Clean-up · Texloft";
    currentCleanup = renderClean(mainSlot, { navigate });
  } else if (path.startsWith("/computers")) {
    document.title = "Computers · Texloft";
    currentCleanup = renderComputers(mainSlot, { navigate });
  } else if (path.startsWith("/settings")) {
    document.title = "Settings · Texloft";
    currentCleanup = renderSettings(mainSlot, { onLogout: signOut });
  } else if (path.startsWith("/ai-access")) {
    document.title = "AI access · Texloft";
    currentCleanup = renderAiAccess(mainSlot);
  } else if (path.startsWith("/activity")) {
    document.title = "Activity · Texloft";
    currentCleanup = renderActivity(mainSlot, { navigate });
  } else if (path.startsWith("/storage")) {
    document.title = "Storage · Texloft";
    currentCleanup = renderStorage(mainSlot, { navigate });
  } else if (path.startsWith("/people")) {
    document.title = "People · Texloft";
    currentCleanup = renderPeople(mainSlot);
  } else {
    document.title = "Library · Texloft";
    currentCleanup = renderLibrary(mainSlot, { navigate, query });
  }
}

// ---- Global keyboard shortcuts (⌘K, ?, g l / g s / g c / g m)
let gPending = false;
let gTimer = null;

document.addEventListener("keydown", (e) => {
  if (!state.user) return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    openPalette({
      navigate,
      onScan: triggerScanAll,
      onNewDoc: () => openNewDocumentDialog({ onCreated: (p) => navigate(`/p/${p.id}?tab=write`) }),
    });
    return;
  }
  const tag = document.activeElement?.tagName || "";
  const inEditor = !!document.activeElement?.closest?.(".cm-editor");
  if (/INPUT|TEXTAREA|SELECT/.test(tag) || document.activeElement?.isContentEditable || inEditor || document.querySelector(".scrim")) {
    return;
  }
  if (e.key === "?" && !e.metaKey && !e.ctrlKey) {
    e.preventDefault();
    openShortcutsDialog();
    return;
  }
  if (gPending) {
    gPending = false;
    clearTimeout(gTimer);
    if (e.key === "l") navigate("/");
    else if (e.key === "s") navigate("/search");
    else if (e.key === "c") navigate("/clean");
    else if (e.key === "m") navigate("/computers");
    return;
  }
  if (e.key === "g" && !e.metaKey && !e.ctrlKey && !e.altKey) {
    gPending = true;
    clearTimeout(gTimer);
    gTimer = setTimeout(() => { gPending = false; }, 900);
  }
});

// ---- Global drag & drop .zip / .tex import anywhere in the app
let dragDepth = 0;
let dropOverlay = null;

function isFileDrag(e) {
  return e.dataTransfer && [...(e.dataTransfer.types || [])].includes("Files");
}

window.addEventListener("dragenter", (e) => {
  if (!state.user || !isFileDrag(e)) return;
  dragDepth++;
  if (!dropOverlay) {
    dropOverlay = h("div.drop-overlay",
      h("div.drop-box",
        h("h2", "Drop a .zip or .tex to import"),
        h("p.mut.mt-sm", "Texloft will unpack it into your chosen computer and folder.")));
    document.body.append(dropOverlay);
  }
});

window.addEventListener("dragover", (e) => {
  if (state.user && isFileDrag(e)) e.preventDefault();
});

window.addEventListener("dragleave", (e) => {
  if (!isFileDrag(e)) return;
  dragDepth = Math.max(0, dragDepth - 1);
  if (dragDepth === 0 && dropOverlay) { dropOverlay.remove(); dropOverlay = null; }
});

window.addEventListener("drop", (e) => {
  if (!state.user || !isFileDrag(e)) return;
  e.preventDefault();
  dragDepth = 0;
  if (dropOverlay) { dropOverlay.remove(); dropOverlay = null; }
  const file = e.dataTransfer.files?.[0];
  if (file && /\.(zip|tex|ltx)$/i.test(file.name)) {
    openNewDocumentDialog({
      initialTab: "import",
      initialFile: file,
      onCreated: (p) => { invalidatePaletteCache(); refreshShellData(); navigate(`/p/${p.id}?tab=write`); },
    });
  }
});

// ---- Live SSE handlers for top bar scan progress & global notifications
live.on("scan.started", (ev) => { state.scanning = ev.scan; updateTopBar(); });
live.on("scan.progress", (ev) => { state.scanning = ev.scan; updateTopBar(); });
live.on("scan.finished", (ev) => {
  state.scanning = null;
  if (state.settings.notify?.scans) {
    toast(ev.scan?.status === "failed" ? `Scan failed: ${ev.scan.error || ""}` : "Scan finished.", { bad: ev.scan?.status === "failed" });
  }
  refreshShellData().then(updateTopBar);
});
live.on("build.finished", (ev) => {
  const pref = state.settings.notify?.builds || "failed";
  const b = ev.build;
  if (!b || b.trigger === "compare") return;
  if (pref === "all" || (pref === "failed" && b.status === "failed")) {
    // Only toast if not already inside that document's Write tab (which toasts itself)
    const { path } = parseHash();
    if (!path.startsWith(`/p/${b.project_id}`)) {
      toast(b.status === "ok" ? `Build #${b.id} succeeded.` : `Build #${b.id} failed.`, { bad: b.status !== "ok" });
    }
  }
});

subscribe(() => updateTopBar());
window.addEventListener("hashchange", route);

// ---- Boot
(async function boot() {
  try {
    state.authState = await get("/auth/state");
  } catch (e) { fail(e); }
  if (["", "#", "#/"].includes(location.hash) && lastSection() !== "/") {
    history.replaceState(null, "", "#" + lastSection());
  }
  const { path: initPath } = parseHash();
  if (!/^\/(join|reset)\//.test(initPath)) {
    try {
      const me = await get("/auth/me");
      state.user = me.user;
      live.start();
      await refreshShellData();
    } catch {
      state.user = null;
    }
  }
  route();
})();
