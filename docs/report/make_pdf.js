// Build the complete OnionSoC report as one PDF: docs/report/build/OnionSoC_v2_Report.pdf
//   (v1 design report + the v2 change documents; the figures are drawn for v2)
//   Part I   the design and verification report (REPORT.md)
//   Part II  specification (architecture, memory map)
//   Part III module design documents (one per block, with block diagrams, FSMs, timing diagrams)
//   Part IV  verification plan
// Every figure (SVG block diagrams, FSMs, WaveDrom timing, GTKWave screenshots, layout) is inline.
// Usage: node docs/report/make_pdf.js    (needs pandoc and Playwright + Chromium)
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');
const { chromium } = require('playwright');

const DOCS = path.resolve(__dirname, '..');
const OUT = path.join(__dirname, 'build');

const PARTS = [
  ['Design and verification report', ['report/REPORT.md']],
  ['Specification', ['spec/architecture.md', 'spec/memory_map.md']],
  ['Module design', ['modules/core.md', 'modules/core_units.md', 'modules/bpred.md', 'modules/cache.md',
                     'modules/interconnect.md', 'modules/peripherals.md', 'modules/accel.md',
                     'modules/memory_top_fw.md']],
  ['Verification plan', ['spec/verification.md']],
  ['v2: changes and measured results', ['v2/RESULTS.md', 'v2/compiler_flags.md', 'v2/ras.md', 'v2/pipelined_mul.md',
                     'v2/axi_bursts.md', 'v2/zba_zbb.md', 'v2/clock_gating.md', 'v2/i2c.md', 'v2/pwm.md',
                     'v2/wdt.md', 'v2/dma.md', 'v2/debug.md']],
];

const esc = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

function render(rel, idx) {
  const file = path.join(DOCS, rel);
  let html = execFileSync('pandoc', ['-f', 'gfm', '-t', 'html5', '--id-prefix', `d${idx}-`, file],
                          { encoding: 'utf8', maxBuffer: 64 << 20 });
  const dir = path.dirname(file);
  // images: make paths absolute file:// URLs; figures become captioned, unbreakable blocks
  html = html.replace(/<img\s+src="([^"]+)"/g, (m, src) => {
    if (/^(https?:|file:|data:)/.test(src)) return m;
    return `<img src="file://${path.resolve(dir, src)}"`;
  });
  // links to other .md files in the set become plain text (the PDF contains them as chapters)
  html = html.replace(/<a href="(?!https?:|#)[^"]*">(.*?)<\/a>/g, '<span class="xref">$1</span>');
  return html;
}

function build() {
  let body = '', toc = '', idx = 0, part = 0;
  for (const [title, files] of PARTS) {
    part++;
    toc += `<li class="toc-part">Part ${part}. ${esc(title)}<ol>`;
    body += `<section class="part"><div class="part-no">Part ${part}</div><h1 class="part-title">${esc(title)}</h1></section>`;
    for (const rel of files) {
      idx++;
      const html = render(rel, idx);
      const h1 = /<h1\s+id="([^"]+)">([\s\S]*?)<\/h1>/.exec(html);
      if (h1) toc += `<li><a href="#${h1[1]}">${h1[2].replace(/<[^>]+>/g, '')}</a>`;
      if (h1 && part === 1) {     // the report itself: list its sections too
        toc += '<ol class="toc-sub">';
        for (const m of html.matchAll(/<h2\s+id="([^"]+)">([\s\S]*?)<\/h2>/g))
          toc += `<li><a href="#${m[1]}">${m[2].replace(/<[^>]+>/g, '')}</a></li>`;
        toc += '</ol>';
      }
      if (h1) toc += '</li>';
      body += `<article class="doc">${html}<p class="src">Source: docs/${rel}</p></article>`;
    }
    toc += '</ol></li>';
  }
  const date = new Date().toISOString().slice(0, 10);
  return `<!doctype html><html><head><meta charset="utf-8"><title>OnionSoC v2 Report</title><style>
  @page { size: A4; margin: 18mm 16mm 18mm 16mm }
  * { box-sizing: border-box }
  body { font-family: "DejaVu Sans", Arial, sans-serif; font-size: 9.6pt; line-height: 1.45; color: #1b1b1b; margin: 0 }
  h1 { font-size: 19pt; color: #183a6b; border-bottom: 2px solid #2b5797; padding-bottom: 2mm; margin: 0 0 4mm }
  h2 { font-size: 13.5pt; color: #183a6b; margin: 7mm 0 2mm; break-after: avoid }
  h3 { font-size: 11pt; color: #2b5797; margin: 5mm 0 1.5mm; break-after: avoid }
  h4 { font-size: 10pt; margin: 4mm 0 1mm; break-after: avoid }
  p, li { orphans: 3; widows: 3 }
  a { color: #2b5797; text-decoration: none }
  code { font-family: "DejaVu Sans Mono", monospace; font-size: 8.4pt; background: #f2f4f7; padding: 0 2px; border-radius: 2px }
  pre { background: #f5f7fa; border: 1px solid #dde3ea; border-left: 3px solid #2b5797; padding: 2.5mm 3mm;
        font-size: 8pt; line-height: 1.35; white-space: pre-wrap; word-break: break-word; break-inside: avoid }
  pre code { background: none; padding: 0; font-size: inherit }
  table { border-collapse: collapse; width: 100%; margin: 2mm 0 4mm; font-size: 8.3pt; break-inside: auto }
  thead { display: table-header-group }
  tr { break-inside: avoid }
  th { background: #e8eef6; color: #183a6b; text-align: left }
  th, td { border: 1px solid #cfd8e3; padding: 1.2mm 1.8mm; vertical-align: top }
  tbody tr:nth-child(even) td { background: #fafbfd }
  img { display: block; max-width: 100%; max-height: 205mm; margin: 3mm auto; break-inside: avoid; object-fit: contain }
  p:has(> img) { break-inside: avoid; text-align: center }
  blockquote { border-left: 3px solid #c9d3df; margin: 2mm 0; padding: 0 3mm; color: #444 }
  hr { border: 0; border-top: 1px solid #d5dce5; margin: 4mm 0 }
  .doc { break-before: page }
  .src { color: #8a94a3; font-size: 7.5pt; text-align: right; margin-top: 6mm }
  .xref { color: #2b5797 }
  .part { break-before: page; height: 240mm; display: flex; flex-direction: column; justify-content: center; padding-left: 8mm;
          border-left: 6px solid #2b5797 }
  .part-no { font-size: 13pt; color: #2b5797; text-transform: uppercase; letter-spacing: .12em }
  .part-title { font-size: 30pt; border: 0; margin: 2mm 0 0 }
  .cover { height: 250mm; display: flex; flex-direction: column; justify-content: space-between }
  .cover h1 { font-size: 34pt; border: 0; margin: 30mm 0 3mm; color: #183a6b }
  .cover .sub { font-size: 14pt; color: #444; max-width: 150mm }
  .cover table { width: auto; font-size: 9.5pt; margin-top: 10mm }
  .cover .meta { color: #666; font-size: 9pt }
  .toc { break-before: page }
  .toc ol { list-style: none; padding-left: 0 } .toc ol ol { padding-left: 6mm; margin: 1mm 0 3mm }
  .toc-sub { font-size: 8.8pt; color: #333 }
  .toc-part { font-weight: bold; color: #183a6b; margin-top: 3mm } .toc-part li { font-weight: normal }
  </style></head><body>
  <section class="cover"><div>
    <h1>OnionSoC v2</h1>
    <div class="sub">A RISC-V RV32IM system-on-chip written from scratch in SystemVerilog:
      design, verification and physical-design report. Parts 1 to 4 are the v1 report; Part 5 covers every v2 change with measured results.</div>
    <table>
      <tr><th>Core</th><td>RV32IM + Zba/Zbb + Zicsr + Zifencei, 5-stage pipeline, BHT + BTB + RAS, pipelined MUL, 86 clock gates</td></tr>
      <tr><th>SoC</th><td>4 KB I$ / D$, AXI4 burst crossbar (4 masters, 14 slaves), UART, GPIO, timer, SPI, I²C, PWM, watchdog, 2-channel DMA, INTC, MAC accelerator, 8 KB scratchpad, JTAG debug</td></tr>
      <tr><th>Performance</th><td>3.218 CoreMark/MHz (v1 2.711), 0.889 DMIPS/MHz (v1 0.855)</td></tr>
      <tr><th>Verification</th><td>71/71 riscv-tests (v2) in ISS lockstep; v1: 97.9 % line, 91.2 % toggle coverage</td></tr>
      <tr><th>Silicon</th><td>v1 core on Sky130: 84.8 MHz post-route (tt), DRC 0, LVS clean; v2 core 213 920 µm² synthesised, post-route runs pending</td></tr>
      <tr><th>FPGA</th><td>v1: ≈ 7.0 k LUTs on Artix-7</td></tr>
    </table></div>
    <div class="meta">Shounak · ${date}</div></section>
  <section class="toc"><h1>Contents</h1><ol>${toc}</ol></section>
  ${body}</body></html>`;
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const htmlPath = path.join(OUT, 'report.html');
  fs.writeFileSync(htmlPath, build());
  const browser = await chromium.launch();
  const page = await browser.newPage();
  await page.goto('file://' + htmlPath, { waitUntil: 'load' });
  const pdf = path.join(OUT, 'OnionSoC_v2_Report.pdf');
  await page.pdf({
    path: pdf, format: 'A4', printBackground: true, preferCSSPageSize: true,
    displayHeaderFooter: true,
    headerTemplate: '<div style="font-size:7px;color:#8a94a3;width:100%;padding:0 16mm;text-align:right">OnionSoC v2 — Design, Verification and Physical-Design Report</div>',
    footerTemplate: '<div style="font-size:7px;color:#8a94a3;width:100%;text-align:center"><span class="pageNumber"></span> / <span class="totalPages"></span></div>',
  });
  await browser.close();
  console.log('wrote', pdf);
})().catch(e => { console.error(e); process.exit(1); });
