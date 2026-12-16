import { build } from "esbuild";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const appDir = path.resolve(here, "../../texloft_server/web/app");
const vendorDir = path.join(appDir, "vendor");
const fontsDir = path.join(appDir, "fonts");
const nm = path.join(here, "node_modules");

fs.mkdirSync(vendorDir, { recursive: true });
fs.mkdirSync(fontsDir, { recursive: true });

const stripSourceMap = (src) => src.replace(/\n?\/\/# sourceMappingURL=.*$/gm, "");

// 1. CodeMirror 6 single ESM bundle
await build({
  entryPoints: [path.join(here, "entry-cm.js")],
  bundle: true,
  format: "esm",
  minify: true,
  target: ["es2022"],
  outfile: path.join(vendorDir, "codemirror.js"),
});

// 2. marked ESM bundle
await build({
  entryPoints: [path.join(nm, "marked/lib/marked.esm.js")],
  bundle: true,
  format: "esm",
  minify: true,
  target: ["es2022"],
  outfile: path.join(vendorDir, "marked.js"),
});

// 3. DOMPurify ESM bundle
await build({
  entryPoints: [path.join(nm, "dompurify/dist/purify.es.mjs")],
  bundle: true,
  format: "esm",
  minify: true,
  target: ["es2022"],
  outfile: path.join(vendorDir, "purify.js"),
});

// 4. pdf.js (current stable build + worker + cmaps + standard_fonts)
const pdfDist = path.join(nm, "pdfjs-dist");
const pdfBuild = path.join(pdfDist, "build");
const pickFile = (dir, names) => {
  for (const n of names) {
    const p = path.join(dir, n);
    if (fs.existsSync(p)) return p;
  }
  throw new Error(`Missing expected file in ${dir}: ${names.join(", ")}`);
};

const pdfJsSrc = pickFile(pdfBuild, ["pdf.min.mjs", "pdf.mjs"]);
const pdfWorkerSrc = pickFile(pdfBuild, ["pdf.worker.min.mjs", "pdf.worker.mjs"]);
fs.writeFileSync(path.join(vendorDir, "pdf.js"), stripSourceMap(fs.readFileSync(pdfJsSrc, "utf8")));
fs.writeFileSync(path.join(vendorDir, "pdf.worker.js"), stripSourceMap(fs.readFileSync(pdfWorkerSrc, "utf8")));

for (const sub of ["cmaps", "standard_fonts"]) {
  const src = path.join(pdfDist, sub);
  const dst = path.join(vendorDir, sub);
  fs.rmSync(dst, { recursive: true, force: true });
  fs.cpSync(src, dst, { recursive: true });
}

// 5. Licenses beside vendored libraries
const copyLicense = (srcRel, dstName) => {
  const src = path.join(nm, srcRel);
  if (fs.existsSync(src)) {
    fs.copyFileSync(src, path.join(vendorDir, dstName));
  }
};
copyLicense("@codemirror/view/LICENSE", "LICENSE-codemirror.txt");
copyLicense("@replit/codemirror-vim/LICENSE", "LICENSE-codemirror-vim.txt");
copyLicense("pdfjs-dist/LICENSE", "LICENSE-pdfjs.txt");
copyLicense("marked/LICENSE.md", "LICENSE-marked.md");
copyLicense("dompurify/LICENSE", "LICENSE-dompurify.txt");

// 6. Self-hosted variable woff2 fonts + OFL licenses
const fontPkgs = [
  { pkg: "@fontsource-variable/source-serif-4", out: "source-serif-4", lic: "OFL-source-serif-4.txt" },
  { pkg: "@fontsource-variable/source-sans-3", out: "source-sans-3", lic: "OFL-source-sans-3.txt" },
  { pkg: "@fontsource-variable/source-code-pro", out: "source-code-pro", lic: "OFL-source-code-pro.txt" },
];

for (const fp of fontPkgs) {
  const base = path.join(nm, fp.pkg);
  const filesDir = path.join(base, "files");
  const want = fs.readdirSync(filesDir).filter(
    (f) => f.endsWith(".woff2") && /-(latin|latin-ext)-wght-(normal|italic)\.woff2$/.test(f),
  );
  for (const f of want) {
    const suffix = f.replace(/^[^-]+(?:-[^-]+)*-(latin(?:-ext)?-wght-(?:normal|italic)\.woff2)$/, "$1");
    fs.copyFileSync(path.join(filesDir, f), path.join(fontsDir, `${fp.out}-${suffix}`));
  }
  for (const cand of ["LICENSE", "LICENSE.txt", "OFL.txt"]) {
    const lp = path.join(base, cand);
    if (fs.existsSync(lp)) {
      fs.copyFileSync(lp, path.join(fontsDir, fp.lic));
      break;
    }
  }
}

console.log("Vendor build complete.");
console.log("Vendor files:", fs.readdirSync(vendorDir).sort());
console.log("Font files:", fs.readdirSync(fontsDir).sort());
