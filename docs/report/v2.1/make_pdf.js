// Build the OnionSoC v2.1 technical report: docs/report/v2.1/build/OnionSoC_v2.1_Report.pdf
//
//   1. charts.py draws the comparison charts (plain SVG) into build/; figs.py copies the
//      diagrams from docs/figures into build/fig/ as a v2.1-only view (no version tags)
//   2. pandoc turns the chapter files into one HTML body (numbered sections, MathML equations)
//   3. this script adds the cover, the contents and the page style
//   4. Chromium (Playwright) prints it to A4 PDF
//
// Every figure is inline: block diagrams and FSMs from docs/figures, the layout renders from
// docs/figures/layout. Usage: node docs/report/v2.1/make_pdf.js   (needs python3, pandoc, Playwright)
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');
const { chromium } = require('playwright');

const HERE = __dirname;
const OUT = path.join(HERE, 'build');
const CHAPTERS = ['01_results.md', '02_core.md', '03_system.md', '04_verify_phys.md'];
const TITLE = 'OnionSoC v2.1 Technical Report';

function body() {
  let html = execFileSync('pandoc', [
    '-f', 'markdown+tex_math_dollars+pipe_tables+table_captions+implicit_figures',
    '-t', 'html5', '--mathml', '--number-sections', '--wrap=none',
    ...CHAPTERS.map(f => path.join(HERE, f))], { encoding: 'utf8', maxBuffer: 64 << 20 });
  // relative image paths -> absolute file:// URLs
  html = html.replace(/<img([^>]*?)src="([^"]+)"/g, (m, pre, src) =>
    /^(https?:|file:|data:)/.test(src) ? m : `<img${pre}src="file://${path.resolve(HERE, src)}"`);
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
  const layout = 'file://' + path.resolve(HERE, '../../figures/layout/core_v21_layout_full.jpg');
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
figure img.half { max-width: 100%; max-height: 100mm }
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
.cover .art { margin: 8mm 0 6mm; display: flex; gap: 6mm; align-items: stretch }
.cover .art img { width: 92mm; height: 92mm; object-fit: cover; border: .5px solid #333 }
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
.rotfig { position: relative; height: 228mm; margin: 0; break-inside: avoid; overflow: visible }
.rotfig img { position: absolute; width: 226mm; left: 50%; top: 50%; transform: translate(-50%, -50%) rotate(-90deg) }
.rotcap { font-family: Inter, Arial, sans-serif; font-size: 8pt; color: var(--ink2); text-align: left; margin-top: 1mm; break-before: avoid }
</style></head><body>
<section class="cover">
  <div class="kicker">TECHNICAL REPORT · VERSION 2.1</div>
  <div class="title">OnionSoC</div>
  <div class="sub">A RISC-V RV32IM system-on-chip designed from scratch in SystemVerilog:
  architecture, design reasoning, verification and the Sky130 layout of the core.</div>
  <div class="art"><img src="${layout}" alt="v2.1 core layout">
  <table class="facts"><tbody>
    <tr><td>Core</td><td>RV32IM + Zba/Zbb, 5 stages, late branches, split multiplier, 86 clock gates</td></tr>
    <tr><td>CoreMark/MHz</td><td>3.390 (v1 2.713, v2 3.218)</td></tr>
    <tr><td>DMIPS/MHz</td><td>0.940 (v1 0.855, v2 0.889)</td></tr>
    <tr><td>CPI, CoreMark</td><td>1.110</td></tr>
    <tr><td>Core layout, Sky130 HD</td><td>89.9 MHz tt / 47.2 MHz ss register to register, 0.502 mm² cells</td></tr>
    <tr><td>Sign-off checks</td><td>DRC 0, LVS clean, antenna 0</td></tr>
    <tr><td>Artix-7, whole SoC</td><td>11 344 LUTs, 5 030 flip-flops (synthesis)</td></tr>
    <tr><td>Verification</td><td>72/72 ISA tests trace-matched, 22/22 unit suites, 98.1 % line coverage</td></tr>
    <tr><td>SoC</td><td>AXI4 interconnect, 4 KB I/D caches, DMA, JTAG debug, 9 peripherals, MAC accelerator</td></tr>
  </tbody></table></div>
  <div class="note">Every number in this report is measured (RTL simulation, synthesis or post-route static
  timing) and matches docs/GENERATIONS.md in the repository. Nothing has yet run on an FPGA or on silicon.</div>
  <div class="meta"><span>Shounak · github.com/oniondas/Onion-SOC</span><span>${date}</span></div>
</section>
<section class="toc"><h1>Contents</h1>${toc(html)}</section>
${html}
</body></html>`;
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  execFileSync('python3', [path.join(HERE, 'charts.py')], { stdio: 'inherit' });
  execFileSync('python3', [path.join(HERE, 'figs.py')], { stdio: 'inherit' });
  const htmlPath = path.join(OUT, 'report.html');
  fs.writeFileSync(htmlPath, page(body()));
  const browser = await chromium.launch();
  const pg = await browser.newPage();
  await pg.goto('file://' + htmlPath, { waitUntil: 'networkidle' });
  const pdf = path.join(OUT, 'OnionSoC_v2.1_Report.pdf');
  await pg.pdf({
    path: pdf, format: 'A4', printBackground: true, preferCSSPageSize: true, outline: true, tagged: true,
    displayHeaderFooter: true,
    headerTemplate: `<div style="font-family:Inter,Arial;font-size:7px;color:#8a93a0;width:100%;padding:0 17mm;display:flex;justify-content:space-between"><span>OnionSoC v2.1</span><span>Technical report</span></div>`,
    footerTemplate: `<div style="font-family:Inter,Arial;font-size:7px;color:#8a93a0;width:100%;text-align:center"><span class="pageNumber"></span> / <span class="totalPages"></span></div>`,
  });
  await browser.close();
  // document properties (Chromium sets only the title)
  execFileSync('python3', ['-c', `
import sys, pypdf
w = pypdf.PdfWriter(clone_from=sys.argv[1])
w.add_metadata({'/Title': '${TITLE}', '/Author': 'Shounak', '/Subject': 'OnionSoC RISC-V SoC: design, verification and layout, v1 to v2.1'})
w.write(sys.argv[1])`, pdf]);
  console.log('wrote', pdf);
})().catch(e => { console.error(e); process.exit(1); });
