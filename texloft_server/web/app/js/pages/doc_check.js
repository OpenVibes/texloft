// Document Check ("Ready to send?") tab: page limit, double-blind switch, clear overall
// readiness line, and itemized checks linking directly to each place in Write.

import { get, post, patch } from "../api.js";
import { h, fill, btn, input, toggle, toast, fail, ago, plural } from "../ui.js";

export function renderCheckTab(mount, ctx) {
  const { project, version: v, canEdit, jumpToSource } = ctx;
  if (!v) {
    fill(mount, h("div.page.narrow", h("div.panel", h("p.mut", "No version available."))));
    return () => {};
  }

  let destroyed = false;
  let data = null;
  let running = false;

  const page = h("div.page.narrow", h("div.mut", "Running checks…"));
  fill(mount, page);

  async function load(buildFirst = false) {
    running = true;
    if (data) draw();
    try {
      data = buildFirst
        ? await post(`/versions/${v.id}/checks`, { build: true })
        : await get(`/versions/${v.id}/checks`);
      running = false;
      if (!destroyed) draw();
    } catch (e) {
      running = false;
      fail(e);
      if (!destroyed && data) draw();
    }
  }

  async function saveOption(partial) {
    try {
      const r = await patch(`/projects/${project.id}`, partial);
      Object.assign(project, r.project);
      await load(false);
    } catch (e) { fail(e); }
  }

  function draw() {
    const items = data?.items || [];
    const totals = data?.totals || { error: 0, warning: 0, info: 0, ok: 0 };
    const order = { error: 0, warning: 1, info: 2, ok: 3 };
    const sorted = [...items].sort((a, b) => (order[a.level] ?? 9) - (order[b.level] ?? 9));

    let overallTitle, overallTone;
    if (totals.error > 0) {
      overallTitle = `Not ready yet — ${plural(totals.error, "error")}${totals.warning ? ` and ${plural(totals.warning, "warning")}` : ""} to fix.`;
      overallTone = "err-text";
    } else if (totals.warning > 0) {
      overallTitle = `Nearly ready — no errors, ${plural(totals.warning, "warning")} worth a look.`;
      overallTone = "warn-text";
    } else {
      overallTitle = "Ready to send — every check passed.";
      overallTone = "ok-text";
    }

    const limitIn = input({
      type: "number",
      min: "1",
      max: "1000",
      class: "sm mono",
      placeholder: "None",
      value: project.page_limit ? String(project.page_limit) : "",
      disabled: !canEdit,
      style: { width: "86px" },
      onchange: (e) => {
        const val = parseInt(e.target.value, 10);
        saveOption({ page_limit: Number.isFinite(val) && val > 0 ? val : null });
      },
    });

    fill(page,
      h("div.panel",
        h("div.row.between.wrap",
          h("div",
            h("h1", { class: overallTone, style: { fontSize: "20px" } }, overallTitle),
            h("p.mut.mt-sm", { style: { fontSize: "13px" } },
              `${totals.ok} passed · ${totals.warning} warnings · ${totals.error} errors${data?.ran_at ? ` · Checked ${ago(data.ran_at)}` : ""}`)),
          h("div.row",
            btn(running ? "Checking…" : "Re-run", () => load(false), "sm", "scan", { disabled: running }),
            canEdit && v.online ? btn("Build & check", () => load(true), "primary sm", "play", { disabled: running }) : null)),

        h("div.row.wrap.mt-md", { style: { borderTop: "1px solid var(--line)", paddingTop: "12px", gap: "18px" } },
          h("label.row", { style: { fontSize: "13.5px" } },
            h("span.mut", "Page limit"),
            limitIn),
          h("div.row",
            toggle(!!project.blind, async (next) => {
              if (!canEdit) return;
              await saveOption({ blind: next });
              toast(next ? "Double-blind checks enabled." : "Double-blind checks off.");
            }, "Double-blind review mode"),
            h("span", { style: { fontSize: "13.5px" } }, "Double-blind review")))),

      h("section.panel.mt-md", { style: { padding: "0" } },
        sorted.map((it) => h("div.check-row",
          h("span", { class: `check-dot ${it.level}` }),
          h("div.grow",
            h("div", { style: { fontWeight: "600" } }, it.title),
            it.detail ? h("div.mut", { style: { fontSize: "13px", marginTop: "2px" } }, it.detail) : null,
            it.where?.length ? h("div.row.wrap.mt-sm", { style: { gap: "5px" } },
              it.where.slice(0, 12).map((w) => h("button.place-link", {
                type: "button",
                onclick: () => jumpToSource(w.path, w.line || 1),
              }, `${w.path}${w.line ? `:${w.line}` : ""}`)),
              it.where.length > 12 ? h("span.faint.mono", { style: { fontSize: "11.5px" } }, `+${it.where.length - 12} more`) : null) : null)))));
  }

  load(false);
  return () => { destroyed = true; };
}
