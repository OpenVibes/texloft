# Texloft vendor build

Builds the self-hosted third-party libraries and variable fonts shipped inside `texloft_server/web/app/vendor/` and `texloft_server/web/app/fonts/`.

The web app itself has no runtime build step: it loads these static ES modules directly under a strict CSP.

## Reproduce

```bash
export PATH="$HOME/.local/opt/node/bin:$PATH"
cd tools/vendor-build
npm install
npm run build
```

## Outputs

- `vendor/codemirror.js`: CodeMirror 6 (view, state, language, commands, search, autocomplete, lint, `@codemirror/legacy-modes` sTeX, `@replit/codemirror-vim`)
- `vendor/pdf.js`, `vendor/pdf.worker.js`, `vendor/cmaps/`, `vendor/standard_fonts/`: Mozilla pdf.js
- `vendor/marked.js`, `vendor/purify.js`: Markdown parser and HTML sanitiser (DOMPurify)
- `fonts/source-serif-4-*.woff2`, `fonts/source-sans-3-*.woff2`, `fonts/source-code-pro-*.woff2`: self-hosted variable fonts with OFL licences
