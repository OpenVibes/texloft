// Shared client state, theme application, preferences and cross-view context.

import { get, patch } from "./api.js";

const PREF_KEY = "texloft.prefs.v1";

function loadPrefs() {
  try { return JSON.parse(localStorage.getItem(PREF_KEY) || "{}"); }
  catch { return {}; }
}

function savePrefs(p) {
  try { localStorage.setItem(PREF_KEY, JSON.stringify(p)); }
  catch { /* ignore quota */ }
}

export const prefs = {
  get(key, fallback) {
    const all = loadPrefs();
    return key in all ? all[key] : fallback;
  },
  set(key, val) {
    const all = loadPrefs();
    all[key] = val;
    savePrefs(all);
  },
};

export const state = {
  authState: { needs_owner: false, registration: "invite", password_min: 10, version: "0.2.0" },
  user: null,
  settings: {
    theme: "dark",
    editor: { wrap: true, vim: false, font_size: 14, spell: false, autosave: true },
    build_on_save: false,
    notify: { builds: "failed", scans: false },
  },
  ai: null,
  shelves: [],
  computers: [],
  home: null,
  scanning: null, // active Scan object if running
  openDoc: null,  // { project, version, files } for ⌘K file jumps
  route: { name: "library", params: {} },
};

const listeners = new Set();
export function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}
export function notify(what = "state") {
  for (const fn of [...listeners]) {
    try { fn(what); } catch (e) { console.error(e); }
  }
}

export function applyTheme(theme) {
  const t = theme === "paper" ? "paper" : "dark";
  document.documentElement.dataset.theme = t;
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", t === "paper" ? "#F1EDE4" : "#0B0E11");
  prefs.set("theme", t);
}

export async function refreshShellData() {
  if (!state.user) return;
  const [settings, home, shelves, computers, ai] = await Promise.all([
    get("/settings").catch(() => null),
    get("/home").catch(() => null),
    get("/shelves").catch(() => null),
    get("/computers").catch(() => null),
    get("/ai").catch(() => null),
  ]);
  if (settings) {
    state.settings = settings;
    applyTheme(settings.theme);
  }
  if (home) {
    state.home = home;
    if (home.last_scan?.status === "running") state.scanning = home.last_scan;
    else if (state.scanning?.status !== "running") state.scanning = null;
  }
  if (shelves) state.shelves = shelves.shelves || [];
  if (computers) state.computers = computers.computers || [];
  if (ai) state.ai = ai;
  notify("shell");
}

export async function updateSettings(partial) {
  const next = await patch("/settings", partial);
  state.settings = next;
  applyTheme(next.theme);
  notify("settings");
  return next;
}

export function isAdmin() {
  return state.user && (state.user.role === "owner" || state.user.role === "admin");
}
