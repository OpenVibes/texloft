export {
  EditorState,
  Compartment,
  Prec,
  StateField,
  StateEffect,
  RangeSetBuilder,
  RangeSet,
} from "@codemirror/state";

export {
  EditorView,
  keymap,
  placeholder,
  drawSelection,
  highlightSpecialChars,
  highlightActiveLine,
  highlightActiveLineGutter,
  lineNumbers,
  gutter,
  GutterMarker,
  Decoration,
  ViewPlugin,
  rectangularSelection,
  crosshairCursor,
} from "@codemirror/view";

export {
  defaultKeymap,
  history,
  historyKeymap,
  indentWithTab,
  toggleComment,
  cursorLineStart,
  cursorLineEnd,
} from "@codemirror/commands";

export {
  StreamLanguage,
  syntaxHighlighting,
  HighlightStyle,
  indentUnit,
  bracketMatching,
  indentOnInput,
  foldGutter,
  foldKeymap,
} from "@codemirror/language";

export { stex, stexMath } from "@codemirror/legacy-modes/mode/stex";

export {
  autocompletion,
  completionKeymap,
  closeBrackets,
  closeBracketsKeymap,
  startCompletion,
  acceptCompletion,
} from "@codemirror/autocomplete";

export {
  search,
  searchKeymap,
  highlightSelectionMatches,
  openSearchPanel,
} from "@codemirror/search";

export {
  linter,
  lintGutter,
  setDiagnostics,
  forEachDiagnostic,
} from "@codemirror/lint";

export { tags } from "@lezer/highlight";

export { vim } from "@replit/codemirror-vim";
