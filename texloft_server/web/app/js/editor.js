// CodeMirror 6 LaTeX editor: sTeX highlighting, matching \begin/\end, smart LaTeX completion
// (\cite, \ref, \includegraphics with thumbnails, environments & commands), problem gutter, vim.

import {
  EditorState, Compartment, Prec, StateField, StateEffect, RangeSetBuilder,
  EditorView, keymap, placeholder, drawSelection, highlightSpecialChars,
  highlightActiveLine, highlightActiveLineGutter, lineNumbers, gutter, GutterMarker,
  Decoration, ViewPlugin,
  defaultKeymap, history, historyKeymap, indentWithTab, toggleComment,
  StreamLanguage, syntaxHighlighting, HighlightStyle, indentUnit, bracketMatching, indentOnInput,
  stex,
  autocompletion, completionKeymap, closeBrackets, closeBracketsKeymap, startCompletion,
  search, searchKeymap, highlightSelectionMatches,
  tags as t,
  vim,
} from "../vendor/codemirror.js";

const latexStyle = HighlightStyle.define([
  { tag: [t.keyword, t.controlKeyword, t.tagName], color: "var(--accent)" },
  { tag: [t.comment, t.lineComment], color: "var(--faint)", fontStyle: "italic" },
  { tag: [t.string, t.special(t.string)], color: "var(--ok)" },
  { tag: [t.number, t.atom], color: "var(--warn)" },
  { tag: [t.bracket, t.punctuation, t.operator], color: "var(--muted)" },
  { tag: [t.heading], fontWeight: "700", color: "var(--text)" },
  { tag: [t.emphasis], fontStyle: "italic" },
  { tag: [t.strong], fontWeight: "700" },
]);

const COMMON_ENVS = [
  "document", "abstract", "figure", "table", "tabular", "equation", "equation*",
  "align", "align*", "itemize", "enumerate", "description", "quote", "verbatim",
  "lstlisting", "frame", "theorem", "lemma", "proof", "minipage", "tikzpicture", "center",
];

const COMMON_CMDS = [
  "\\section", "\\subsection", "\\subsubsection", "\\paragraph", "\\chapter",
  "\\textbf", "\\textit", "\\emph", "\\texttt", "\\underline",
  "\\cite", "\\citep", "\\citet", "\\ref", "\\eqref", "\\label", "\\pageref",
  "\\includegraphics", "\\caption", "\\centering", "\\footnote", "\\url", "\\href",
  "\\usepackage", "\\input", "\\include", "\\bibliography", "\\addbibresource",
  "\\begin", "\\end", "\\item", "\\newcommand", "\\frac", "\\sum", "\\int", "\\alpha", "\\beta",
];

// ---- Problem gutter markers
class ProblemMarker extends GutterMarker {
  constructor(level, msg) { super(); this.level = level; this.msg = msg; }
  toDOM() {
    const span = document.createElement("span");
    span.className = `cm-prob-dot ${this.level}`;
    span.title = this.msg;
    return span;
  }
}

const setProblemsEffect = StateEffect.define();
const problemsField = StateField.define({
  create() { return []; },
  update(val, tr) {
    for (const e of tr.effects) if (e.is(setProblemsEffect)) return e.value;
    return val;
  },
});

const problemGutter = gutter({
  class: "cm-prob-gutter",
  markers(view) {
    const probs = view.state.field(problemsField);
    const builder = new RangeSetBuilder();
    const byLine = new Map();
    const rank = { error: 3, warning: 2, badbox: 1, info: 0 };
    for (const p of probs) {
      if (!p.line || p.line < 1 || p.line > view.state.doc.lines) continue;
      const cur = byLine.get(p.line);
      if (!cur || (rank[p.level] || 0) > (rank[cur.level] || 0)) byLine.set(p.line, p);
    }
    for (const ln of [...byLine.keys()].sort((a, b) => a - b)) {
      const p = byLine.get(ln);
      const line = view.state.doc.line(ln);
      builder.add(line.from, line.from, new ProblemMarker(p.level || "info", p.message || ""));
    }
    return builder.finish();
  },
});

// ---- Flash line decoration (for jumping from SyncTeX / problems / search)
const setFlashEffect = StateEffect.define();
const flashField = StateField.define({
  create() { return Decoration.none; },
  update(decos, tr) {
    for (const e of tr.effects) {
      if (e.is(setFlashEffect)) {
        if (!e.value) return Decoration.none;
        const ln = Math.max(1, Math.min(tr.state.doc.lines, e.value));
        const line = tr.state.doc.line(ln);
        return Decoration.set([Decoration.line({ class: "cm-flashLine" }).range(line.from)]);
      }
    }
    return decos.map(tr.changes);
  },
  provide: (f) => EditorView.decorations.from(f),
});

// ---- Matching \begin{env} / \end{env} highlighter
const envMatchPlugin = ViewPlugin.fromClass(class {
  constructor(view) { this.decorations = this.build(view); }
  update(u) { if (u.docChanged || u.selectionSet) this.decorations = this.build(u.view); }
  build(view) {
    const pos = view.state.selection.main.head;
    const text = view.state.doc.toString();
    const re = /\\(begin|end)\{([^}\n]+)\}/g;
    const tokens = [];
    let m;
    while ((m = re.exec(text))) {
      tokens.push({ kind: m[1], env: m[2], from: m.index, to: m.index + m[0].length });
    }
    const idx = tokens.findIndex((tk) => pos >= tk.from && pos <= tk.to);
    if (idx < 0) return Decoration.none;
    const hit = tokens[idx];
    let mate = null;
    if (hit.kind === "begin") {
      let depth = 0;
      for (let i = idx + 1; i < tokens.length; i++) {
        if (tokens[i].env !== hit.env) continue;
        if (tokens[i].kind === "begin") depth++;
        else if (depth === 0) { mate = tokens[i]; break; }
        else depth--;
      }
    } else {
      let depth = 0;
      for (let i = idx - 1; i >= 0; i--) {
        if (tokens[i].env !== hit.env) continue;
        if (tokens[i].kind === "end") depth++;
        else if (depth === 0) { mate = tokens[i]; break; }
        else depth--;
      }
    }
    if (!mate) return Decoration.none;
    const pair = [hit, mate].sort((a, b) => a.from - b.from);
    const mark = Decoration.mark({ class: "cm-matchingEnv" });
    return Decoration.set(pair.map((p) => mark.range(p.from, p.to)));
  }
}, { decorations: (v) => v.decorations });

// ---- LaTeX contextual autocompletion
function makeLatexCompleter(getContext) {
  return (ctx) => {
    const doc = ctx.state.doc;
    const line = doc.lineAt(ctx.pos);
    const before = line.text.slice(0, ctx.pos - line.from);
    const info = getContext?.() || {};

    // 1. \cite{...
    const citeM = before.match(/\\(?:[a-zA-Z]*cite[a-zA-Z]*\*?)(?:\[[^\]]*\])*\{([^}]*)$/);
    if (citeM) {
      const part = citeM[1].split(",").pop();
      const from = ctx.pos - part.length;
      const entries = info.references || [];
      if (entries.length) {
        return {
          from,
          options: entries.map((e) => ({
            label: e.key,
            detail: [e.authors, e.year].filter(Boolean).join(" · "),
            info: e.title || "",
            type: "constant",
          })),
          validFor: /^[^,}\s]*$/,
        };
      }
    }

    // 2. \ref{...
    const refM = before.match(/\\(?:eq|page|auto|[cC]|v)?ref\*?\{([^}]*)$/);
    if (refM) {
      const from = ctx.pos - refM[1].length;
      const seen = new Set(info.labels || []);
      for (const lm of doc.toString().matchAll(/\\label\{([^}\n]+)\}/g)) seen.add(lm[1]);
      if (seen.size) {
        return {
          from,
          options: [...seen].sort().map((l) => ({ label: l, type: "variable" })),
          validFor: /^[^}\s]*$/,
        };
      }
    }

    // 3. \includegraphics[...]{... (with figure thumbnails!)
    const figM = before.match(/\\(?:includegraphics|includesvg|includepdf)(?:\[[^\]]*\])*\{([^}]*)$/);
    if (figM) {
      const from = ctx.pos - figM[1].length;
      const figs = info.figures || [];
      if (figs.length) {
        return {
          from,
          options: figs.map((f) => ({
            label: f.path,
            detail: f.meta?.width && f.meta?.height ? `${f.meta.width}×${f.meta.height}` : "",
            type: "file",
            info: f.thumb_url ? () => {
              const box = document.createElement("div");
              box.className = "cm-fig-option";
              const img = document.createElement("img");
              img.src = f.thumb_url;
              img.alt = "";
              const span = document.createElement("span");
              span.textContent = f.path;
              box.append(img, span);
              return box;
            } : undefined,
          })),
          validFor: /^[^}]*$/,
        };
      }
    }

    // 4. \begin{... or \end{...
    const envM = before.match(/\\(begin|end)\{([^}]*)$/);
    if (envM) {
      const from = ctx.pos - envM[2].length;
      const envs = new Set(COMMON_ENVS);
      for (const em of doc.toString().matchAll(/\\begin\{([^}\n]+)\}/g)) envs.add(em[1]);
      return {
        from,
        options: [...envs].sort().map((env) => ({ label: env, type: "keyword" })),
        validFor: /^[a-zA-Z0-9*_-]*$/,
      };
    }

    // 5. \commands already used in doc + common commands
    const cmdM = before.match(/(\\[a-zA-Z@]*)$/);
    if (cmdM && (ctx.explicit || cmdM[1].length >= 2)) {
      const from = ctx.pos - cmdM[1].length;
      const cmds = new Set(COMMON_CMDS);
      for (const cm of doc.toString().matchAll(/\\[a-zA-Z@]{2,}/g)) cmds.add(cm[0]);
      return {
        from,
        options: [...cmds].sort().map((c) => ({ label: c, type: "function" })),
        validFor: /^\\[a-zA-Z@]*$/,
      };
    }
    return null;
  };
}

export function countLatexWords(text) {
  // Prose only: no preamble, comments, maths, pictures, or the arguments of commands that name things.
  let body = (text || "").replace(/(^|[^\\])%[^\n]*/g, "$1 ");
  const start = body.indexOf("\\begin{document}");
  if (start >= 0) body = body.slice(start + 16);
  const end = body.indexOf("\\end{document}");
  if (end >= 0) body = body.slice(0, end);
  const cleaned = body
    .replace(/\\\\(?:\[[^\]]*\])?|\\[$%&_#]/g, " ")
    .replace(/\\begin\{(equation|align|gather|multline|eqnarray|displaymath|math|tikzpicture|lstlisting|verbatim|minted|tabular|tabularx|axis)\*?\}[\s\S]*?\\end\{\1\*?\}/g, " ")
    .replace(/\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)|\$[^$\n]*\$/g, " ")
    .replace(/\\(?:[a-zA-Z]*(?:cite|ref)[a-zA-Z]*|label|input|include|includegraphics|bibliography|bibliographystyle|begin|end|usepackage|url|href|vspace|hspace|pagestyle|setlength|setcounter|addtocounter|definecolor)\*?(?:\[[^\]]*\])*\{[^}]*\}/g, " ")
    .replace(/\\[a-zA-Z@]+\*?(?:\[[^\]]*\])?/g, " ")
    .replace(/[{}[\]$_^~&\\]/g, " ");
  const m = cleaned.match(/[A-Za-zÀ-ÿ0-9]+(?:[-'][A-Za-zÀ-ÿ0-9]+)*/g);
  return m ? m.length : 0;
}

export function createLatexEditor(parent, opts = {}) {
  const {
    doc = "",
    readOnly = false,
    wrap = true,
    useVim = false,
    fontSize = 14,
    spell = false,
    getContext = null,
    onChange = null,
    onSelection = null,
    onSave = null,
    onBuild = null,
  } = opts;

  const wrapComp = new Compartment();
  const vimComp = new Compartment();
  const sizeComp = new Compartment();
  const spellComp = new Compartment();
  const roComp = new Compartment();

  const fontTheme = (px) => EditorView.theme({
    "&": { fontSize: `${px}px` },
    ".cm-content": { fontFamily: "var(--font-mono)" },
  });

  const hotkeys = Prec.highest(keymap.of([
    { key: "Mod-s", run: () => { onSave?.(); return true; } },
    { key: "Mod-Enter", run: () => { onBuild?.(); return true; } },
    { key: "Mod-/", run: toggleComment },
    { key: "Ctrl-Space", run: startCompletion },
  ]));

  let flashTimer = null;

  const cfg = { readOnly, wrap, useVim, fontSize, spell };

  // A fresh state for a file: its own undo history, so undo can never bring another file's text back.
  const fresh = (text) => EditorState.create({
    doc: text || "",
    extensions: [
      hotkeys,
      vimComp.of(cfg.useVim ? vim() : []),
      problemsField,
      problemGutter,
      lineNumbers(),
      highlightActiveLineGutter(),
      highlightActiveLine(),
      history(),
      drawSelection(),
      highlightSpecialChars(),
      indentOnInput(),
      bracketMatching(),
      closeBrackets(),
      highlightSelectionMatches(),
      search({ top: true }),
      indentUnit.of("  "),
      EditorState.tabSize.of(2),
      StreamLanguage.define(stex),
      syntaxHighlighting(latexStyle),
      envMatchPlugin,
      flashField,
      autocompletion({
        override: [makeLatexCompleter(getContext)],
        activateOnTyping: true,
        icons: false,
        maxRenderedOptions: 40,
      }),
      keymap.of([
        ...closeBracketsKeymap,
        ...completionKeymap,
        ...searchKeymap,
        ...historyKeymap,
        ...defaultKeymap,
        indentWithTab,
      ]),
      wrapComp.of(cfg.wrap ? EditorView.lineWrapping : []),
      sizeComp.of(fontTheme(cfg.fontSize)),
      spellComp.of(EditorView.contentAttributes.of({ spellcheck: cfg.spell ? "true" : "false" })),
      roComp.of([EditorState.readOnly.of(cfg.readOnly), EditorView.editable.of(!cfg.readOnly)]),
      placeholder("Start writing LaTeX…"),
      EditorView.updateListener.of((u) => {
        if (u.docChanged) onChange?.(u.state.doc.toString());
        if (u.selectionSet || u.docChanged) {
          const sel = u.state.selection.main;
          const line = u.state.doc.lineAt(sel.head).number;
          const selectedText = sel.empty ? "" : u.state.sliceDoc(sel.from, sel.to);
          onSelection?.({ line, from: sel.from, to: sel.to, text: selectedText });
        }
      }),
    ],
  });

  const view = new EditorView({ parent, state: fresh(doc) });

  return {
    view,
    getText: () => view.state.doc.toString(),
    /** Load another file. Not an edit: nothing is reported as changed, and undo starts here. */
    open(text) {
      view.setState(fresh(text));
    },
    /** The same file changed on disk: show it, and stay where the reader was. */
    reload(text) {
      const { anchor, head } = view.state.selection.main;
      const top = view.scrollDOM.scrollTop;
      view.setState(fresh(text));
      const max = view.state.doc.length;
      view.dispatch({ selection: { anchor: Math.min(anchor, max), head: Math.min(head, max) } });
      requestAnimationFrame(() => { view.scrollDOM.scrollTop = top; });
    },
    replaceRange(from, to, insert) {
      view.dispatch({ changes: { from, to, insert }, selection: { anchor: from + insert.length } });
      view.focus();
    },
    replaceLines(startLine, endLine, insert) {
      const s = Math.max(1, Math.min(view.state.doc.lines, startLine));
      const e = Math.max(s, Math.min(view.state.doc.lines, endLine));
      const from = view.state.doc.line(s).from;
      const to = view.state.doc.line(e).to;
      view.dispatch({ changes: { from, to, insert } });
      this.goToLine(s);
    },
    goToLine(lineNum) {
      const clamped = Math.max(1, Math.min(view.state.doc.lines, Number(lineNum) || 1));
      const line = view.state.doc.line(clamped);
      view.dispatch({
        selection: { anchor: line.from },
        effects: [
          EditorView.scrollIntoView(line.from, { y: "center" }),
          setFlashEffect.of(clamped),
        ],
      });
      view.focus();
      clearTimeout(flashTimer);
      flashTimer = setTimeout(() => {
        try { view.dispatch({ effects: setFlashEffect.of(null) }); } catch { /* destroyed */ }
      }, 1600);
    },
    getLine: () => view.state.doc.lineAt(view.state.selection.main.head).number,
    getSelection() {
      const s = view.state.selection.main;
      return { from: s.from, to: s.to, text: s.empty ? "" : view.state.sliceDoc(s.from, s.to) };
    },
    setProblems(problems) {
      view.dispatch({ effects: setProblemsEffect.of(problems || []) });
    },
    configure({ wrap: w, useVim: v, fontSize: fs, spell: sp, readOnly: ro }) {
      const effects = [];
      for (const [k, val] of Object.entries({ wrap: w, useVim: v, fontSize: fs, spell: sp, readOnly: ro })) {
        if (val !== undefined) cfg[k] = val;
      }
      if (w !== undefined) effects.push(wrapComp.reconfigure(w ? EditorView.lineWrapping : []));
      if (v !== undefined) effects.push(vimComp.reconfigure(v ? vim() : []));
      if (fs !== undefined) effects.push(sizeComp.reconfigure(fontTheme(fs)));
      if (sp !== undefined) effects.push(spellComp.reconfigure(EditorView.contentAttributes.of({ spellcheck: sp ? "true" : "false" })));
      if (ro !== undefined) effects.push(roComp.reconfigure([EditorState.readOnly.of(ro), EditorView.editable.of(!ro)]));
      if (effects.length) view.dispatch({ effects });
    },
    focus: () => view.focus(),
    destroy() {
      clearTimeout(flashTimer);
      view.destroy();
    },
  };
}
