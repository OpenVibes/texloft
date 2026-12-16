// Document Notes tab: Markdown note editor + rendered preview, AI summary, and Ask Q&A with clickable source places.

import { post, patch } from "../api.js";
import { markdownEl } from "../md.js";
import { h, fill, btn, input, segmented, toast, fail } from "../ui.js";

export function renderNotesTab(mount, ctx) {
  const { project, canEdit, jumpToSource } = ctx;
  let noteMode = project.note ? "preview" : "edit";
  let noteText = project.note || "";
  let savingNote = false;
  let summarizing = false;
  let asking = false;
  const history = []; // [{ role: "user"|"assistant", text, places? }]

  const leftCol = h("div.stack-v");
  const rightCol = h("div.stack-v");
  fill(mount, h("div.notes-grid", leftCol, rightCol));

  async function saveNote() {
    if (!canEdit || savingNote) return;
    savingNote = true;
    try {
      const r = await patch(`/projects/${project.id}`, { note: noteText });
      project.note = r.project.note;
      toast("Note saved.");
    } catch (e) { fail(e); }
    finally { savingNote = false; }
  }

  async function generateSummary() {
    summarizing = true;
    drawLeft();
    try {
      const r = await post(`/projects/${project.id}/summarize`, {});
      project.summary = r.project.summary;
      toast("Summary updated.");
    } catch (e) {
      fail(e.code === "ai_off" ? new Error("Local AI is off or unreachable.") : e);
    } finally {
      summarizing = false;
      drawLeft();
    }
  }

  function drawLeft() {
    const ta = h("textarea.in", {
      rows: 10,
      value: noteText,
      placeholder: "Write notes in Markdown — reviewer comments, next steps, submission checklist…",
      disabled: !canEdit,
      oninput: (e) => { noteText = e.target.value; },
    });

    fill(leftCol,
      // AI Summary panel
      h("section.panel.stack-v.sm",
        h("div.row.between",
          h("h2", "Summary"),
          canEdit ? btn(summarizing ? "Generating…" : (project.summary ? "Refresh summary" : "Generate summary"), generateSummary, "xs", "spark", { disabled: summarizing }) : null),
        project.summary
          ? markdownEl(project.summary)
          : h("p.mut", "No summary yet. Generate a short one-paragraph overview using the local AI.")),

      // Markdown Note panel
      h("section.panel.stack-v.sm",
        h("div.row.between.wrap",
          h("h2", "Notes"),
          h("div.row",
            canEdit ? segmented([
              { value: "preview", label: "Preview" },
              { value: "edit", label: "Edit" },
            ], noteMode, (v) => { noteMode = v; drawLeft(); }, "Note view") : null,
            canEdit && noteMode === "edit" ? btn("Save note", async () => { await saveNote(); noteMode = "preview"; drawLeft(); }, "primary xs") : null)),
        noteMode === "edit" && canEdit
          ? ta
          : (noteText.trim()
              ? markdownEl(noteText)
              : h("p.mut", "No notes yet."))));
  }

  const qIn = input({
    placeholder: "Ask a question about this document…",
    style: { flex: "1" },
    onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); askQuestion(); } },
  });

  async function askQuestion() {
    const q = qIn.value.trim();
    if (!q || asking) return;
    asking = true;
    qIn.value = "";
    const prev = history.map((m) => ({ role: m.role, text: m.text }));
    history.push({ role: "user", text: q });
    drawRight();
    try {
      const r = await post("/ai/ask", { project_id: project.id, question: q, history: prev });
      history.push({ role: "assistant", text: r.answer || "", places: r.places || [], model: r.model });
    } catch (e) {
      history.push({
        role: "assistant",
        text: e.code === "ai_off" ? "Local AI is currently off or unreachable." : `Error: ${e.message}`,
        places: [],
      });
    } finally {
      asking = false;
      drawRight();
    }
  }

  function drawRight() {
    const thread = h("div.ask-thread",
      !history.length
        ? h("p.mut", "Ask about methods, notation, definitions, or results in this document. Answers cite the exact source lines.")
        : history.map((m) => h("div.ask-msg" + (m.role === "user" ? ".user" : ""),
            h("div.faint.mono", { style: { fontSize: "11px", marginBottom: "4px" } },
              m.role === "user" ? "You" : `Texloft AI${m.model ? ` · ${m.model}` : ""}`),
            m.role === "user" ? h("p", m.text) : markdownEl(m.text),
            m.places?.length ? h("div.row.wrap.mt-sm", { style: { gap: "5px" } },
              m.places.map((pl) => h("button.place-link", {
                type: "button",
                title: pl.text || "",
                onclick: () => jumpToSource(pl.path, pl.line || 1),
              }, `${pl.path}:${pl.line}`))) : null)));

    fill(rightCol, h("section.panel.stack-v",
      h("div.panel-head", h("h2", "Ask about this document")),
      thread,
      h("div.row",
        qIn,
        btn(asking ? "Asking…" : "Ask", askQuestion, "primary sm", "spark", { disabled: asking }))));
    thread.scrollTop = thread.scrollHeight;
  }

  drawLeft();
  drawRight();
  return () => {};
}
