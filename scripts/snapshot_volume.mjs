// Product snapshot preview volume: walk-through screenshots with captions, as one PDF.
//   node scripts/snapshot_volume.mjs <shots-dir> <captions.json> <out.pdf>
// <shots-dir> holds one folder per walk-through (as web/e2e/run.sh writes them). captions.json:
//   { "title": "...", "subtitle": "...", "intro": ["paragraph", ...],
//     "sections": [{ "dir": "admissions", "title": "...", "intro": "...",
//                    "shots": { "05-registrar-enquiry": "caption", ... } }] }
// Only the screenshots named in "shots" are included, in the order given, so the volume shows
// what each slice built. Images are embedded as scaled JPEG data, so the PDF stands alone.
import { createRequire } from "node:module";
import { readFileSync, readdirSync, writeFileSync, mkdtempSync } from "node:fs";
import { join } from "node:path";
import { tmpdir } from "node:os";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const [shotsDir, captionsPath, outPdf] = process.argv.slice(2);
if (!shotsDir || !captionsPath || !outPdf) {
  console.error("usage: node scripts/snapshot_volume.mjs <shots-dir> <captions.json> <out.pdf>");
  process.exit(2);
}
const spec = JSON.parse(readFileSync(captionsPath, "utf8"));
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

const browser = await chromium.launch();
const shrink = await browser.newPage();
/** Scale a PNG to at most 1400 px wide and re-encode it as JPEG, in the browser. */
async function jpeg(path) {
  const b64 = readFileSync(path).toString("base64");
  return shrink.evaluate(async (src) => {
    const img = new Image();
    img.src = `data:image/png;base64,${src}`;
    await img.decode();
    const scale = Math.min(1, 1400 / img.naturalWidth);
    const c = document.createElement("canvas");
    c.width = Math.round(img.naturalWidth * scale);
    c.height = Math.round(img.naturalHeight * scale);
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    return { url: c.toDataURL("image/jpeg", 0.8), w: c.width, h: c.height };
  }, b64);
}

let figure = 0;
const missing = [];
const parts = [];
for (const sec of spec.sections) {
  const files = readdirSync(join(shotsDir, sec.dir)).filter((f) => f.endsWith(".png"));
  const shots = [];
  for (const [stem, caption] of Object.entries(sec.shots)) {
    const file = files.find((f) => f.replace(/^\d+-/, "").replace(/\.png$/, "") === stem.replace(/^\d+-/, ""));
    if (!file) {
      missing.push(`${sec.dir}/${stem}`);
      continue;
    }
    figure += 1;
    const img = await jpeg(join(shotsDir, sec.dir, file));
    const phone = img.w < 600;
    // The section's heading travels with its first figure, so it never stands alone on a page.
    const head = shots.length === 0 ? `<h2>${esc(sec.title)}</h2>${sec.intro ? `<p>${esc(sec.intro)}</p>` : ""}` : "";
    shots.push(`<figure class="${phone ? "phone" : "desk"}${head ? " first" : ""}">${head}<img src="${img.url}" alt="${esc(caption)}"><figcaption><b>Figure ${figure}.</b> ${esc(caption)}${phone ? " (phone width)" : ""}</figcaption></figure>`);
  }
  parts.push(`<section>${shots.join("")}</section>`);
}
const html = `<!doctype html><html><head><meta charset="utf-8"><title>${esc(spec.title)}</title><style>
  @page { size: A4; margin: 16mm 14mm; }
  body { font: 10.5pt/1.45 system-ui, "Segoe UI", Arial, sans-serif; color: #1d2530; }
  .cover { height: 250mm; display: flex; flex-direction: column; justify-content: center; page-break-after: always; }
  .cover h1 { font-size: 26pt; margin: 0 0 8pt; color: #0d6a4e; }
  .cover p { max-width: 150mm; }
  h2 { font-size: 15pt; color: #0d6a4e; margin-top: 0; text-align: left; }
  section { page-break-before: always; }
  figure.first p { text-align: left; }
  figure.first img { max-height: 190mm; }
  figure { margin: 0 0 10mm; page-break-inside: avoid; text-align: center; }
  figure img { border: 1px solid #c9d1d9; max-width: 100%; max-height: 225mm; }
  figure.phone img { max-width: 70mm; }
  figcaption { font-size: 9pt; color: #4a5563; margin-top: 3pt; text-align: left; }
  .toc { list-style: none; padding: 0; } .toc li { margin: 2pt 0; }
</style></head><body>
<div class="cover"><h1>${esc(spec.title)}</h1><p><b>${esc(spec.subtitle ?? "")}</b></p>${(spec.intro ?? []).map((p) => `<p>${esc(p)}</p>`).join("")}
<ul class="toc">${spec.sections.map((s) => `<li>${esc(s.title)}</li>`).join("")}</ul></div>
${parts.join("\n")}
</body></html>`;
const dir = mkdtempSync(join(tmpdir(), "volume-"));
writeFileSync(join(dir, "volume.html"), html);
const page = await browser.newPage();
await page.goto(`file://${join(dir, "volume.html")}`);
await page.pdf({ path: outPdf, format: "A4", printBackground: true, displayHeaderFooter: true,
  headerTemplate: "<span></span>",
  footerTemplate: `<div style="font-size:7pt;width:100%;text-align:center;color:#6b7280">${esc(spec.title)} · page <span class="pageNumber"></span> of <span class="totalPages"></span></div>` });
await browser.close();
if (missing.length) console.warn(`not found, left out: ${missing.join(", ")}`);
console.log(`${figure} figures in ${outPdf}`);
