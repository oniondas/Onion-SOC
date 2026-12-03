// Build the OnionSoC v2.2 technical report: docs/report/v2.2/build/OnionSoC_v2.2_Report.pdf
//
//   1. charts.py draws the charts (plain SVG) into build/; chapters.py builds the chapters from
//      the design notes in docs/v2.2/ and inserts the v2.2 figures (docs/figures/v2.2)
//   2. pandoc turns the chapters into one HTML body (numbered sections, MathML equations)
//   3. this script adds the cover, the contents and the page style
//   4. Chromium (Playwright) prints it to A4 PDF
//
// Usage: node docs/report/v2.2/make_pdf.js   (needs python3, pandoc, Playwright; the figures
// must be built first: make -C docs/figures v22)
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');
const { chromium } = require('playwright');

const HERE = __dirname;
const OUT = path.join(HERE, 'build');
const CHAPTERS = ['01_results.md', '02_pmp.md', '03_clic.md', '04_pmu.md', '05_simd.md'];
const TITLE = 'OnionSoC v2.2 Technical Report';

function body() {
  let html = execFileSync('pandoc', [
    '-f', 'markdown+tex_math_dollars+pipe_tables+table_captions+implicit_figures',
    '-t', 'html5', '--mathml', '--number-sections', '--wrap=none',
    ...CHAPTERS.map(f => path.join(OUT, f))], { encoding: 'utf8', maxBuffer: 64 << 20 });
  // relative image paths -> absolute file:// URLs
  html = html.replace(/<img([^>]*?)src="([^"]+)"/g, (m, pre, src) =>
    /^(https?:|file:|data:)/.test(src) ? m : `<img${pre}src="file://${path.resolve(OUT, src)}"`);
  // internal links to chapters keep working inside the PDF
  return html;
}

function toc(html) {
  let out = '';
  const re = /<h([12])[^>]*id="([^"]+)"[^>]*>([\s\S]*?)<\/h\1>/g;
  let m, open = false;
  while ((m = re.exec(html))) {
    const text = m[3].replace(/<span class="header-section-number">([^<]*)<\/span>/, '<b>$1</b>')
                     .replace(/<(?!\/?b>)[^>]+>/g, '');
    if (m[1] === '1') {
      if (open) out += '</ul></li>';
      out += `<li class="t1"><a href="#${m[2]}">${text}</a><ul>`;
      open = true;
    } else {
      out += `<li class="t2"><a href="#${m[2]}">${text}</a></li>`;
    }
  }
  if (open) out += '</ul></li>';
  return `<ul class="toc-list">${out}</ul>`;
}

function page(html) {
  const date = new Date().toISOString().slice(0, 10);
  const art = 'file://' + path.resolve(HERE, '../../figures/v2.2/soc_top.svg');
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>${TITLE}</title>
<meta name="author" content="Shounak"><style>
@page { size: A4; margin: 17mm 17mm 18mm 17mm }
* { box-sizing: border-box }
:root { --ink: #1b1f24; --ink2: #4a5360; --mute: #8a93a0; --rule: #d6dbe2; --navy: #1f3a5f;
        --tint: #f3f5f8; --head: #e9edf3 }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact }
body { font-family: "Bitstream Charter", Charter, Georgia, serif; font-size: 10pt; line-height: 1.5;
       color: var(--ink); margin: 0; background: #fff; hyphens: auto }
h1, h2, h3, h4, th, .cover, .toc, figcaption, caption, table { font-family: Inter, Arial, sans-serif }
h1 { font-size: 20pt; font-weight: 650; color: var(--navy); margin: 0 0 5mm; padding-bottom: 2.5mm;
     border-bottom: 1.2px solid var(--navy); break-before: page; letter-spacing: -.01em }
h2 { font-size: 13pt; font-weight: 620; color: var(--navy); margin: 7mm 0 2mm; break-after: avoid }
h3 { font-size: 11pt; font-weight: 600; margin: 5mm 0 1.5mm; break-after: avoid }
.header-section-number { color: var(--mute); font-weight: 500; margin-right: 3mm }
h1 .header-section-number { display: block; font-size: 10pt; letter-spacing: .14em; margin-bottom: 1mm }
h1 .header-section-number::before { content: "CHAPTER " }
p, li { orphans: 3; widows: 3 }
p { margin: 0 0 2.6mm; text-align: justify }
ul, ol { margin: 0 0 3mm; padding-left: 6mm } li { margin: .6mm 0 }
a { color: var(--navy); text-decoration: none }
code { font-family: "JetBrains Mono", monospace; font-size: 8.3pt; background: var(--tint); padding: 0 .8mm; border-radius: 1mm }
pre { font-family: "JetBrains Mono", monospace; background: var(--tint); border-left: 2px solid var(--navy);
      padding: 2.5mm 3.5mm; font-size: 7.9pt; line-height: 1.4; white-space: pre-wrap; break-inside: avoid; margin: 2mm 0 3.5mm }
pre code { background: none; padding: 0; font-size: inherit }
table { border-collapse: collapse; width: 100%; margin: 2mm 0 4.5mm; font-size: 8.2pt; line-height: 1.35 }
thead { display: table-header-group } tr { break-inside: avoid }
th { background: var(--head); color: var(--navy); text-align: left; font-weight: 600 }
th, td { border-bottom: .7px solid var(--rule); padding: 1.3mm 2mm; vertical-align: top }
thead th { border-bottom: 1px solid var(--navy) }
tbody tr:nth-child(even) td { background: #fafbfc }
td strong { color: var(--navy) }
caption { caption-side: bottom; text-align: left; font-size: 7.8pt; color: var(--ink2); padding-top: 1.5mm; line-height: 1.4 }
figure { margin: 3mm 0 5mm; break-inside: avoid; text-align: center }
figure img { display: block; margin: 0 auto; max-width: 100%; max-height: 200mm; object-fit: contain }
figure img.half { max-width: 100%; max-height: 105mm }
figure img.chart { max-width: 100% }
figcaption { font-size: 8pt; color: var(--ink2); margin-top: 2mm; text-align: left; line-height: 1.4 }
.layout-pair { display: flex; gap: 5mm; margin: 2mm 0 5mm; break-inside: avoid }
.layout-pair figure { flex: 1; margin: 0 }
.layout-pair img { width: 100%; aspect-ratio: 1; object-fit: cover; border: .5px solid #333 }
math { font-size: 1.05em } math[display="block"] { margin: 2mm 0 3mm }
.cover { height: 258mm; display: flex; flex-direction: column; break-after: page }
.cover .kicker { font-size: 9pt; letter-spacing: .2em; color: var(--mute); margin-top: 4mm }
.cover .title { font-size: 38pt; font-weight: 700; color: var(--navy); letter-spacing: -.02em; margin: 3mm 0 1mm }
.cover .sub { font-size: 13pt; color: var(--ink2); max-width: 165mm; line-height: 1.4 }
.cover .art { margin: 8mm 0 6mm; display: flex; gap: 6mm; align-items: flex-start }
.cover .art img { width: 86mm; height: 74mm; object-fit: contain; border: .5px solid #c9d0d8 }
.cover .facts { flex: 1; font-size: 8.6pt; margin: 0 }
.cover .facts td { padding: 1.4mm 1mm; background: none !important; border-bottom: .6px solid var(--rule) }
.cover .facts td:first-child { color: var(--mute); white-space: nowrap; padding-right: 3mm }
.cover .facts td:last-child { font-weight: 600; color: var(--ink) }
.cover .meta { margin-top: auto; font-size: 9pt; color: var(--ink2); border-top: 1px solid var(--navy); padding-top: 3mm;
               display: flex; justify-content: space-between }
.toc h1 { break-before: auto }
.toc-list { list-style: none; padding: 0; font-family: Inter, Arial, sans-serif }
.toc-list .t1 { margin: 3mm 0 1mm; font-size: 10.5pt; font-weight: 600 }
.toc-list .t1 > a b { display: inline-block; width: 9mm; color: var(--mute) }
.toc-list ul { list-style: none; padding-left: 9mm; margin: 1mm 0 0; columns: 2; column-gap: 8mm }
.toc-list .t2 { font-size: 8.6pt; font-weight: 400; color: var(--ink2); margin: .5mm 0; break-inside: avoid }
.toc-list .t2 b { display: inline-block; width: 9mm; font-weight: 400; color: var(--mute) }
.toc-list a { color: inherit }
.note { font-size: 8.6pt; color: var(--ink2) }
h2.newpage { break-before: page; margin-top: 0 }
figure img.big { max-width: 100%; max-height: 240mm }
</style></head><body>
<section class="cover">
  <div class="kicker">TECHNICAL REPORT · VERSION 2.2</div>
  <div class="title">OnionSoC</div>
  <div class="sub">v2.2, the "real MCU" release: user mode and memory protection, a priority
  interrupt controller, sleep and stop modes, and packed SIMD, on a RISC-V SoC designed from
  scratch in SystemVerilog.</div>
  <div class="art"><img src="${art}" alt="v2.2 top level">
  <table class="facts"><tbody>
    <tr><td>New in v2.2</td><td>U-mode + 8-entry PMP, CLIC (8 levels, hardware vectoring), PMU (sleep, stop, sleep-on-exit, clock enables), 37 packed-SIMD instructions (P draft 020)</td></tr>
    <tr><td>Interrupt latency</td><td>12 cycles vectored, 10 common entry</td></tr>
    <tr><td>Wake-up</td><td>4–5 cycles from stop, 6 from sleep</td></tr>
    <tr><td>SIMD vs RV32IM</td><td>int8 dot product 3.4× / 6.3×, Q15 FIR 4.0×, int8 FC layer 5.5×</td></tr>
    <tr><td>CoreMark/MHz</td><td>3.367 (v2.1 3.390; −0.7 % from the registered crossbar grant)</td></tr>
    <tr><td>Artix-7 35T, Vivado</td><td>meets 71.4 MHz, 17 123 LUTs (82 %), 5 935 flip-flops, 6 DSP48</td></tr>
    <tr><td>On the real Arty board</td><td>240 CoreMark at 71.4 MHz; CLIC, PMU and SIMD tests pass</td></tr>
    <tr><td>Verification</td><td>159/159 riscv-tests in M and U mode, trace-matched; exhaustive SIMD and decoder sweeps; full regression on two models</td></tr>
  </tbody></table></div>
  <div class="note">Every number in this report is measured (RTL simulation or Vivado). The timing diagrams are
  taken from simulation dumps by scripts/waves_v22.py. Board results are from a real Arty A7-35T (fpgas.online).</div>
  <div class="meta"><span>Shounak · github.com/oniondas/Onion-SOC</span><span>${date}</span></div>
</section>
<section class="toc"><h1>Contents</h1>${toc(html)}</section>
${html}
</body></html>`;
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  execFileSync('python3', [path.join(HERE, 'charts.py')], { stdio: 'inherit' });
  execFileSync('python3', [path.join(HERE, 'chapters.py')], { stdio: 'inherit' });
  const htmlPath = path.join(OUT, 'report.html');
  fs.writeFileSync(htmlPath, page(body()));
  const browser = await chromium.launch();
  const pg = await browser.newPage();
  await pg.goto('file://' + htmlPath, { waitUntil: 'networkidle' });
  const pdf = path.join(OUT, 'OnionSoC_v2.2_Report.pdf');
  await pg.pdf({
    path: pdf, format: 'A4', printBackground: true, preferCSSPageSize: true, outline: true, tagged: true,
    displayHeaderFooter: true,
    headerTemplate: `<div style="font-family:Inter,Arial;font-size:7px;color:#8a93a0;width:100%;padding:0 17mm;display:flex;justify-content:space-between"><span>OnionSoC v2.2</span><span>Technical report</span></div>`,
    footerTemplate: `<div style="font-family:Inter,Arial;font-size:7px;color:#8a93a0;width:100%;text-align:center"><span class="pageNumber"></span> / <span class="totalPages"></span></div>`,
  });
  await browser.close();
  // document properties (Chromium sets only the title)
  execFileSync('python3', ['-c', `
import sys, pypdf
w = pypdf.PdfWriter(clone_from=sys.argv[1])
w.add_metadata({'/Title': '${TITLE}', '/Author': 'Shounak', '/Subject': 'OnionSoC v2.2: PMP and U-mode, CLIC, PMU, packed SIMD'})
w.write(sys.argv[1])`, pdf]);
  console.log('wrote', pdf);
})().catch(e => { console.error(e); process.exit(1); });
