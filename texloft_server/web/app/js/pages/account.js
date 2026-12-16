// Account & Admin screens: Settings, AI access, Activity (with undo), Storage, People (admins).

import { get, post, patch, del, live } from "../api.js";
import { state, updateSettings, isAdmin } from "../state.js";
import {
  h, fill, btn, icon, input, select, field, toggle, segmented, dialog, ask, toast, fail,
  ago, bytes, plural, copyText,
} from "../ui.js";

// ============================================================================ Settings
export function renderSettings(mount, { onLogout }) {
  let destroyed = false;
  let sessions = [];

  const page = h("div.page.narrow");
  fill(mount, page);

  async function load() {
    try {
      const r = await get("/auth/sessions");
      if (!destroyed) { sessions = r.sessions || []; draw(); }
    } catch (e) { draw(); fail(e); }
  }

  function draw() {
    const s = state.settings;
    const ed = s.editor || {};
    const nf = s.notify || {};
    const minLen = state.authState?.password_min || 10;

    const nameIn = input({ value: state.user?.name || "" });
    const curPass = input({ type: "password", autocomplete: "current-password" });
    const newPass = input({ type: "password", autocomplete: "new-password", placeholder: `At least ${minLen} characters` });

    fill(page, h("div.stack-v.lg",
      h("div", h("h1", "Settings"), h("p.mut", "Appearance, editor preferences, profile and sessions.")),

      // Appearance
      h("section.panel.stack-v",
        h("h2", "Appearance"),
        h("div.row.between.wrap",
          h("div", h("div", "Theme"), h("div.mut", { style: { fontSize: "12.5px" } }, "Dark proof desk or light archival paper.")),
          segmented([
            { value: "dark", label: "Dark", icon: "moon" },
            { value: "paper", label: "Paper", icon: "sun" },
          ], s.theme || "dark", (v) => updateSettings({ theme: v }), "Theme"))),

      // Editor & Builds
      h("section.panel.stack-v",
        h("h2", "Editor & builds"),
        h("div.row.between",
          h("div", h("div", "Build on save"), h("div.mut", { style: { fontSize: "12.5px" } }, "Pressing ⌘S / Ctrl+S compiles automatically.")),
          toggle(!!s.build_on_save, (v) => updateSettings({ build_on_save: v }), "Build on save")),
        h("div.row.between",
          h("div", h("div", "Autosave"), h("div.mut", { style: { fontSize: "12.5px" } }, "Save edits automatically a moment after you stop typing.")),
          toggle(ed.autosave !== false, (v) => updateSettings({ editor: { autosave: v } }), "Autosave")),
        h("div.row.between",
          h("div", h("div", "Wrap long lines")),
          toggle(ed.wrap !== false, (v) => updateSettings({ editor: { wrap: v } }), "Line wrap")),
        h("div.row.between",
          h("div", h("div", "Vim keybindings")),
          toggle(!!ed.vim, (v) => updateSettings({ editor: { vim: v } }), "Vim mode")),
        h("div.row.between",
          h("div", h("div", "Browser spellcheck")),
          toggle(!!ed.spell, (v) => updateSettings({ editor: { spell: v } }), "Spellcheck")),
        h("div.row.between",
          h("div", h("div", "Editor font size")),
          select([12, 13, 14, 15, 16, 18].map((n) => ({ value: String(n), label: `${n} px` })),
            String(ed.font_size || 14),
            (v) => updateSettings({ editor: { font_size: Number(v) } }),
            { class: "sm" })),
        h("div.row.between",
          h("div", h("div", "Build notifications")),
          segmented([
            { value: "all", label: "All" },
            { value: "failed", label: "Failed only" },
            { value: "off", label: "Off" },
          ], nf.builds || "failed", (v) => updateSettings({ notify: { builds: v } }), "Build notifications"))),

      // Account & Password
      h("section.panel.stack-v",
        h("h2", "Account"),
        h("div.row.wrap",
          h("div.grow", field("Display name", nameIn)),
          btn("Save name", async () => {
            try {
              const r = await patch("/auth/me", { name: nameIn.value.trim() });
              state.user = r.user;
              toast("Name updated.");
            } catch (e) { fail(e); }
          }, "sm", null, { style: { alignSelf: "flex-end" } })),
        h("div.grid-2", { style: { borderTop: "1px solid var(--line)", paddingTop: "12px" } },
          field("Current password", curPass),
          field("New password", newPass, `At least ${minLen} characters.`)),
        h("div.row",
          btn("Change password", async () => {
            if (newPass.value.length < minLen) return toast(`Password must be at least ${minLen} characters.`, { bad: true });
            try {
              await post("/auth/password", { current: curPass.value, new: newPass.value });
              curPass.value = "";
              newPass.value = "";
              toast("Password changed.");
            } catch (e) { fail(e); }
          }, "sm"))),

      // Sessions
      h("section.panel.stack-v",
        h("div.row.between.wrap",
          h("h2", "Active sessions"),
          btn("Sign out everywhere", async () => {
            if (!await ask("Sign out everywhere?", "Revoke every session and API key for your account?", "Sign out all")) return;
            await post("/auth/logout-all", {});
            onLogout?.();
          }, "xs danger")),
        h("table.plain-table",
          h("thead", h("tr", h("th", "Device"), h("th", "Created"), h("th", "Last used"), h("th"))),
          h("tbody", sessions.map((ss) => h("tr",
            h("td", ss.name, ss.current ? h("span.badge.accent", { style: { marginLeft: "6px" } }, "this browser") : null),
            h("td.mono.mut", ago(ss.created_at)),
            h("td.mono.mut", ago(ss.last_used_at)),
            h("td", !ss.current ? btn("Revoke", async () => {
              await del(`/auth/sessions/${ss.id}`);
              toast("Session revoked.");
              load();
            }, "xs danger") : null))))))));
  }

  load();
  return () => { destroyed = true; };
}

// ============================================================================ AI Access (API Keys + MCP commands)
export function renderAiAccess(mount) {
  let destroyed = false;
  let keys = [];

  const page = h("div.page.narrow");
  fill(mount, page);

  async function load() {
    try {
      const r = await get("/keys");
      if (!destroyed) { keys = r.keys || []; draw(); }
    } catch (e) { fail(e); }
  }

  function openNewKeyDialog() {
    const nameIn = input({ placeholder: "e.g. Claude Code on laptop", autofocus: true });
    let scopeVal = "full";
    dialog({
      title: "New API key",
      cls: "sm",
      body: h("div.stack-v",
        field("Name", nameIn),
        field("Access scope", segmented([
          { value: "full", label: "Full access" },
          { value: "read", label: "Read-only" },
        ], scopeVal, (v) => { scopeVal = v; }, "Key scope"))),
      actions: [
        { label: "Cancel" },
        {
          label: "Create key",
          cls: "primary",
          main: true,
          fn: async () => {
            const name = nameIn.value.trim();
            if (!name) return false;
            const r = await post("/keys", { name, scope: scopeVal });
            load();
            dialog({
              title: "Copy your new API key",
              subtitle: "Shown once. Keep it private.",
              cls: "sm",
              body: h("div.stack-v",
                h("div.code-box", r.token),
                btn("Copy key", () => copyText(r.token, "API key copied"), "primary sm", "copy")),
              actions: [{ label: "Done", main: true }],
            });
          },
        },
      ],
    });
  }

  function draw() {
    const origin = location.origin;
    const mcpUrl = `${origin}/mcp`;
    const claudeCmd = `claude mcp add --transport http texloft ${mcpUrl} --header "Authorization: Bearer txk_YOUR_KEY"`;
    const codexCmd = `codex mcp add texloft --url ${mcpUrl} --bearer-token-env-var TEXLOFT_KEY`;
    const geminiCmd = `gemini mcp add --transport http texloft ${mcpUrl} --header "Authorization: Bearer txk_YOUR_KEY"`;

    const cmdBlock = (label, cmd) => h("div.stack-v.sm",
      h("div.code-box-bar",
        h("span.lbl", label),
        btn("Copy", () => copyText(cmd, `${label} command copied`), "xs", "copy")),
      h("div.code-box", cmd));

    fill(page, h("div.stack-v.lg",
      h("div.row.between.wrap",
        h("div",
          h("h1", "AI access & agents"),
          h("p.mut", "Connect coding agents over MCP at ", h("code", mcpUrl), ". Every agent edit is logged in Activity and can be undone.")),
        btn("New API key", openNewKeyDialog, "primary", "plus")),

      h("section.panel.stack-v",
        h("h2", "API keys"),
        !keys.length
          ? h("p.mut", "No API keys yet. Create a read-only or full-access key to connect an agent.")
          : h("table.plain-table",
              h("thead", h("tr", h("th", "Name"), h("th", "Scope"), h("th", "Prefix"), h("th.hide-sm", "Last used"), h("th"))),
              h("tbody", keys.map((k) => h("tr",
                h("td", k.name),
                h("td", h("span", { class: `badge ${k.scope === "full" ? "accent" : ""}` }, k.scope)),
                h("td.mono.mut", `${k.prefix}…`),
                h("td.hide-sm.mono.mut", ago(k.last_used_at)),
                h("td", btn("Revoke", async () => {
                  if (!await ask("Revoke API key?", `Revoke "${k.name}"? Agents using it will stop working immediately.`, "Revoke")) return;
                  await del(`/keys/${k.id}`);
                  toast("API key revoked.");
                  load();
                }, "xs danger"))))))),

      h("section.panel.stack-v",
        h("h2", "Connect an agent"),
        h("p.mut", { style: { fontSize: "13px" } }, "Replace ", h("code", "txk_YOUR_KEY"), " with a key created above."),
        cmdBlock("Claude Code", claudeCmd),
        cmdBlock("Codex CLI", codexCmd),
        cmdBlock("Gemini CLI", geminiCmd))));
  }

  load();
  return () => { destroyed = true; };
}

// ============================================================================ Activity
// Only worth a word when it wasn't done by hand in the web app.
const VIA = { app: "phone", api: "script", mcp: "agent", cli: "terminal", press: "computer" };

export function renderActivity(mount, { navigate }) {
  let destroyed = false;
  let items = [];
  let nextBefore = null;

  const page = h("div.page.narrow", h("div.mut", "Loading activity…"));
  fill(mount, page);

  async function load(append = false) {
    try {
      const r = await get(`/activity?limit=60${append && nextBefore ? `&before=${nextBefore}` : ""}`);
      if (destroyed) return;
      items = append ? [...items, ...(r.activity || [])] : (r.activity || []);
      nextBefore = r.next_before || null;
      draw();
    } catch (e) { fail(e); }
  }

  async function undoItem(a, force = false) {
    try {
      await post(`/activity/${a.id}/undo`, { force });
      toast(`Undone: ${(a.label || a.action).toLowerCase()}.`);
      load(false);
    } catch (e) {
      if (e.status === 409 && !force) {
        if (await ask("Changed since then", `${e.message} Undo anyway?`, "Force undo", "primary")) {
          undoItem(a, true);
        }
      } else {
        fail(e);
      }
    }
  }

  function draw() {
    fill(page, h("div.stack-v",
      h("div", h("h1", "Activity"), h("p.mut", "Everything that changed, and who changed it: you, the people you share with, your agents and your computers.")),
      h("section.panel", { style: { padding: items.length ? "0" : "18px" } },
        !items.length
          ? h("p.mut", "No activity yet.")
          : h("table.plain-table",
              h("thead", h("tr", h("th", "When"), h("th", "Who"), h("th", "What"), h("th", "Where"), h("th"))),
              h("tbody", items.map((a) => h("tr",
                h("td.mono.mut", { style: { fontSize: "12px", whiteSpace: "nowrap" } }, ago(a.at)),
                h("td", { style: { whiteSpace: "nowrap" } }, a.who, VIA[a.via] ? h("span.badge", { style: { marginLeft: "6px" } }, VIA[a.via]) : null),
                h("td", { style: { whiteSpace: "nowrap" } }, a.label || a.action),
                h("td", a.project_id
                  ? h("a", { href: `#/p/${a.project_id}`, onclick: (e) => { e.preventDefault(); navigate(`/p/${a.project_id}`); } }, a.target || `Project #${a.project_id}`)
                  : (a.target || "—")),
                h("td", a.undone
                  ? h("span.faint.mono", { style: { fontSize: "11.5px" } }, "undone")
                  : a.can_undo
                    ? btn("Undo", () => undoItem(a, false), "xs", "undo")
                    : null)))))),
      nextBefore ? h("div.row", { style: { justifyContent: "center" } }, btn("Load older", () => load(true), "sm")) : null));
  }

  const unsub = live.on("activity", () => load(false));
  load(false);
  return () => { destroyed = true; unsub(); };
}

// ============================================================================ Storage
export function renderStorage(mount, { navigate }) {
  let destroyed = false;
  const page = h("div.page.narrow", h("div.mut", "Loading storage…"));
  fill(mount, page);

  get("/storage").then((d) => {
    if (destroyed) return;
    const sv = d.server || {};
    const comps = d.computers || [];
    const biggest = d.biggest || [];

    fill(page, h("div.stack-v.lg",
      h("div", h("h1", "Storage"), h("p.mut", "What Texloft keeps on the server versus what stays on your computers.")),

      h("div.stat-row",
        h("div.stat-box", h("div.k", "Server total"), h("div.v", bytes(sv.total || 0))),
        h("div.stat-box", h("div.k", "Sources"), h("div.v", bytes(sv.sources || 0))),
        h("div.stat-box", h("div.k", "Saved states"), h("div.v", bytes(sv.states || 0))),
        h("div.stat-box", h("div.k", "PDFs"), h("div.v", bytes(sv.pdfs || 0))),
        h("div.stat-box", h("div.k", "Thumbnails"), h("div.v", bytes(sv.thumbs || 0)))),

      h("section.panel",
        h("div.panel-head", h("h2", "By computer")),
        !comps.length
          ? h("p.mut", "No computers connected.")
          : h("table.plain-table",
              h("thead", h("tr", h("th", "Computer"), h("th", "Projects"), h("th.hide-sm", "Figures"), h("th", "Leftovers"), h("th", "Trash"))),
              h("tbody", comps.map((c) => h("tr",
                h("td", c.name),
                h("td.mono", bytes(c.projects_bytes)),
                h("td.hide-sm.mono.mut", bytes(c.figures_bytes)),
                h("td.mono", bytes(c.leftovers_bytes)),
                h("td.mono.mut", bytes(c.trash_bytes))))))),

      h("section.panel",
        h("div.panel-head", h("h2", "Largest documents")),
        !biggest.length
          ? h("p.mut", "No documents yet.")
          : h("table.plain-table",
              h("thead", h("tr", h("th", "Document"), h("th", "Size"))),
              h("tbody", biggest.map((b) => h("tr",
                h("td", h("a.serif", {
                  href: `#/p/${b.project_id}`,
                  style: { fontSize: "15px", color: "var(--text)" },
                  onclick: (e) => { e.preventDefault(); navigate(`/p/${b.project_id}`); },
                }, b.title)),
                h("td.mono", bytes(b.bytes)))))))));
  }).catch(fail);

  return () => { destroyed = true; };
}

// ============================================================================ People & Server (Admins)
export function renderPeople(mount) {
  if (!isAdmin()) {
    fill(mount, h("div.page.narrow", h("div.panel", h("h2", "Admin access required"), h("p.mut.mt-sm", "Only server owners and admins can manage people and server settings."))));
    return () => {};
  }

  let destroyed = false;
  let pplData = null;
  let srvData = null;

  const page = h("div.page", h("div.mut", "Loading server & people…"));
  fill(mount, page);

  async function load() {
    try {
      const [p, s] = await Promise.all([get("/admin/people"), get("/admin/server")]);
      if (destroyed) return;
      pplData = p;
      srvData = s;
      draw();
    } catch (e) { fail(e); }
  }

  function openInviteDialog() {
    const emailIn = input({ type: "email", placeholder: "Optional — leave blank for an open one-use link", autofocus: true });
    let roleVal = "member";
    let daysVal = "7";
    const owner = state.user?.role === "owner";

    dialog({
      title: "Invite someone",
      cls: "sm",
      body: h("div.stack-v",
        field("Email (optional)", emailIn),
        h("div.grid-2",
          field("Role", select(owner
            ? [{ value: "member", label: "Member" }, { value: "admin", label: "Admin" }]
            : [{ value: "member", label: "Member" }], roleVal, (v) => { roleVal = v; })),
          field("Expires in", select([
            { value: "1", label: "1 day" },
            { value: "7", label: "7 days" },
            { value: "30", label: "30 days" },
          ], daysVal, (v) => { daysVal = v; })))),
      actions: [
        { label: "Cancel" },
        {
          label: "Create invite link",
          cls: "primary",
          main: true,
          fn: async () => {
            const r = await post("/admin/invites", {
              email: emailIn.value.trim() || null,
              role: roleVal,
              days: Number(daysVal),
            });
            const url = `${location.origin}${r.path}`;
            load();
            dialog({
              title: "Invite link ready",
              subtitle: "Send this link to let them join Texloft.",
              cls: "sm",
              body: h("div.stack-v",
                h("div.code-box", url),
                btn("Copy invite link", () => copyText(url, "Invite link copied"), "primary sm", "copy")),
              actions: [{ label: "Done", main: true }],
            });
          },
        },
      ],
    });
  }

  function openDeletePersonDialog(u) {
    const confirmIn = input({ type: "email", placeholder: u.email, autofocus: true });
    dialog({
      title: `Remove ${u.name || u.email}`,
      subtitle: "Their Texloft library leaves the server; files on their computers are untouched.",
      cls: "sm",
      body: field(`Type ${u.email} to confirm`, confirmIn),
      actions: [
        { label: "Cancel" },
        {
          label: "Remove account",
          cls: "danger",
          main: true,
          fn: async () => {
            await del(`/admin/people/${u.id}`, { confirm_email: confirmIn.value.trim() });
            toast(`Removed ${u.email}.`);
            load();
          },
        },
      ],
    });
  }

  function draw() {
    const people = pplData?.people || [];
    const invites = pplData?.invites || [];
    const sv = srvData || {};
    const cfg = sv.settings || {};
    const ai = sv.ai || {};
    const iAmOwner = state.user?.role === "owner";

    const modelIn = input({ class: "mono sm", value: cfg.model || "" });
    const embedIn = input({ class: "mono sm", value: cfg.embed_model || "" });
    const keepIn = input({ type: "number", class: "mono sm", value: String(cfg.keep_states_days ?? 0), style: { width: "90px" } });
    const trashIn = input({ type: "number", class: "mono sm", value: String(cfg.trash_days ?? 30), style: { width: "90px" } });
    let regVal = cfg.registration || "invite";
    let aiOn = !!cfg.ai_enabled;

    const upHours = Math.floor((sv.uptime_s || 0) / 3600);
    const upMins = Math.floor(((sv.uptime_s || 0) % 3600) / 60);

    fill(page, h("div.stack-v.lg",
      h("div.row.between.wrap",
        h("div",
          h("h1", "People & server"),
          h("p.mut", "Admins see counts and storage per account, never titles, paths, or document contents.")),
        btn("Create invite", openInviteDialog, "primary", "plus")),

      // Server health summary
      h("div.stat-row",
        h("div.stat-box", h("div.k", "Version & uptime"), h("div.v", `v${sv.version || "—"}`), h("div.mut", { style: { fontSize: "12px" } }, `up ${upHours}h ${upMins}m`)),
        h("div.stat-box", h("div.k", "Computers"), h("div.v", `${sv.computers_online || 0}/${sv.computers || 0}`), h("div.mut", { style: { fontSize: "12px" } }, "online")),
        h("div.stat-box", h("div.k", "Builds (24h)"), h("div.v", String(sv.builds_24h || 0))),
        h("div.stat-box", h("div.k", "Server data"), h("div.v", bytes((sv.db_bytes || 0) + (sv.blob_bytes || 0) + (sv.pdf_bytes || 0) + (sv.thumb_bytes || 0))), h("div.mut", { style: { fontSize: "12px" } }, `${bytes(sv.disk_free || 0)} free`)),
        h("div.stat-box", h("div.k", "Local AI"), h("div.v", ai.enabled ? (ai.reachable === false ? "Unreachable" : "Ready") : "Off"), h("div.mut.mono", { style: { fontSize: "11.5px" } }, ai.model || ""))),

      // Accounts table
      h("section.panel",
        h("div.panel-head", h("h2", `Accounts (${people.length})`)),
        h("table.plain-table",
          h("thead", h("tr",
            h("th", "Person"),
            h("th", "Role"),
            h("th.hide-sm", "Counts"),
            h("th.hide-sm", "Storage / Quota"),
            h("th", "Actions"))),
          h("tbody", people.map((u) => {
            const isOwnerRow = u.role === "owner";
            const canMod = !isOwnerRow && (iAmOwner || u.role === "member");
            return h("tr",
              h("td",
                h("div", u.name || u.email, u.disabled ? h("span.badge.err", { style: { marginLeft: "6px" } }, "disabled") : null),
                h("div.mono.mut", { style: { fontSize: "11.5px" } }, u.email)),
              h("td", canMod && iAmOwner
                ? select([{ value: "member", label: "member" }, { value: "admin", label: "admin" }], u.role, async (val) => {
                    await patch(`/admin/people/${u.id}`, { role: val });
                    toast(`Updated role for ${u.email}.`);
                    load();
                  }, { class: "sm" })
                : h("span.badge", u.role)),
              h("td.hide-sm.mono.mut", { style: { fontSize: "12px" } },
                `${u.computers}c · ${u.projects}d · ${u.versions}v`),
              h("td.hide-sm",
                h("div.mono", { style: { fontSize: "12px" } }, bytes(u.bytes || 0)),
                canMod ? h("div.row", { style: { gap: "4px", marginTop: "3px" } },
                  h("input.in.sm.mono", {
                    type: "number",
                    min: "0",
                    value: String(u.quota_mb || 0),
                    style: { width: "76px" },
                    title: "Quota in MB (0 = unlimited)",
                    onchange: async (e) => {
                      await patch(`/admin/people/${u.id}`, { quota_mb: Math.max(0, parseInt(e.target.value, 10) || 0) });
                      toast("Quota updated.");
                    },
                  }),
                  h("span.faint.mono", { style: { fontSize: "11px" } }, "MB")) : null),
              h("td", h("div.row.wrap", { style: { gap: "5px" } },
                (iAmOwner || !isOwnerRow) ? btn("Reset link", async () => {
                  const r = await post(`/admin/people/${u.id}/reset-link`, {});
                  const url = `${location.origin}${r.path}`;
                  await copyText(url, "Password reset link copied");
                }, "xs", "link") : null,
                canMod && u.id !== state.user.id ? btn(u.disabled ? "Enable" : "Disable", async () => {
                  await patch(`/admin/people/${u.id}`, { disabled: !u.disabled });
                  toast(u.disabled ? `Enabled ${u.email}.` : `Disabled ${u.email}.`);
                  load();
                }, "xs") : null,
                canMod && u.id !== state.user.id ? btn("Remove", () => openDeletePersonDialog(u), "xs danger") : null)));
          })))),

      // Invites
      h("section.panel",
        h("div.panel-head", h("h2", `Pending invites (${invites.length})`)),
        !invites.length
          ? h("p.mut", "No pending invites.")
          : h("table.plain-table",
              h("thead", h("tr", h("th", "Email"), h("th", "Role"), h("th", "Invited by"), h("th", "Expires"), h("th"))),
              h("tbody", invites.map((inv) => h("tr",
                h("td.mono", inv.email || "(anyone with link)"),
                h("td", h("span.badge", inv.role)),
                h("td.mut", inv.invited_by || "—"),
                h("td.mono.mut", new Date(inv.expires_at).toLocaleDateString()),
                h("td", btn("Revoke", async () => {
                  await del(`/admin/invites/${inv.id}`);
                  toast("Invite revoked.");
                  load();
                }, "xs danger"))))))),

      // AI & Registration Settings
      h("section.panel.stack-v",
        h("h2", "Server, AI & registration settings"),
        h("div.row.between",
          h("div", h("div", "Enable local AI (Ollama)"), h("div.mut", { style: { fontSize: "12.5px" } }, "Powers error explanations, rewrite, document Q&A, summaries and version notes.")),
          toggle(aiOn, (v) => { aiOn = v; }, "Enable AI")),
        h("div.grid-2",
          field("Chat model", modelIn),
          field("Embedding model", embedIn)),
        h("div.row.wrap", { style: { gap: "16px" } },
          field("Registration", select([
            { value: "invite", label: "Invite only" },
            { value: "closed", label: "Closed" },
            { value: "open", label: "Open" },
          ], regVal, (v) => { regVal = v; })),
          field("Keep saved states (days, 0 = forever)", keepIn),
          field("Trash retention (days)", trashIn)),
        h("div.row",
          btn("Save server settings", async () => {
            try {
              await patch("/admin/settings", {
                ai_enabled: aiOn,
                model: modelIn.value.trim(),
                embed_model: embedIn.value.trim(),
                registration: regVal,
                keep_states_days: Math.max(0, parseInt(keepIn.value, 10) || 0),
                trash_days: Math.max(1, parseInt(trashIn.value, 10) || 30),
              });
              toast("Server settings saved.");
              load();
            } catch (e) { fail(e); }
          }, "primary sm")))));
  }

  const unsub = live.on("people.changed", () => load());
  load();
  return () => { destroyed = true; unsub(); };
}
