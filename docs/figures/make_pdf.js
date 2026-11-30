// Compile every figure into one PDF: docs/figures/build/onion-soc-figures.pdf
// Usage: node make_pdf.js   (needs Playwright + Chromium; run `make` first so the SVGs exist)
// One landscape A4 page per figure, grouped by kind, each with a title and a caption.
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const DIR = __dirname;
const OUT = path.join(DIR, 'build');

const SECTIONS = [
  ['Block diagrams', [
    ['soc_top', 'SoC top level', 'RV32IM core, I-cache and D-cache masters, the AXI4-Lite interconnect, nine slaves behind register bridges, interrupt wiring and the reset synchroniser.'],
    ['core_pipeline', 'Core pipeline', 'Five stages IF, ID, EX, MEM, WB with MEM/WB forwarding, the load-use stall, branch and trap redirects, and EX as the commit point.'],
    ['bpred', 'Branch predictor', '256-entry 2-bit BHT and 32-entry BTB, looked up in IF and updated when the branch resolves in EX.'],
    ['icache', 'Instruction cache', '4 KB direct-mapped, 16-byte lines: tag and data RAMs, hit compare, and the refill path from the bus.'],
    ['dcache', 'Data cache', '4 KB direct-mapped write-back, write-allocate: dirty bits, the store-bypass register, write-back and refill, uncached path.'],
    ['interconnect', 'Interconnect', 'Shared-path AXI4-Lite: round-robin arbiter with grant lock, base/mask decoder, DECERR default slave, per-slave bridges.'],
    ['accel', 'MAC accelerator', 'Banked sample and coefficient buffers, rotate network, four Q1.15 MAC lanes, adder tree, 40-bit accumulator, round/saturate/ReLU.'],
    ['alu_mdu', 'ALU and MDU', 'ALU with one shared adder and a bit-reversed shifter for SLL; MDU with a 33x33 signed multiply and a restoring divider.'],
    ['peripherals', 'Peripherals', 'UART with FIFOs, GPIO with edge interrupts, CLINT-style timer, SPI master and the interrupt controller.'],
    ['verification_flow', 'Verification flow', 'Python golden models, cocotb unit tests, Verilator system tests in lockstep with the ISS, and coverage merge.'],
  ]],
  ['State machines, per block', [
    ['fsm_icache', 'I-cache FSM', 'Hits are served in IDLE; a miss reads the four words of the line (AR, R), then one REREAD cycle so the RAM output shows the new line.'],
    ['fsm_dcache', 'D-cache FSM', 'Hits in IDLE; a dirty victim is written back word by word, then the line is refilled; uncached reads and writes; and the FENCE.I flush scan over every line.'],
    ['fsm_mdu', 'MDU FSM', 'Multiply result one cycle after the request; divide runs 32 restoring steps then a sign fix; the result is held in DONE until EX acknowledges it.'],
    ['fsm_trap', 'Trap FSM', 'mstatus.MIE/MPIE behaviour on trap entry, nested traps in the handler, and MRET.'],
    ['fsm_bht', 'BHT counter', 'Two-bit saturating counter per branch-history entry.'],
    ['fsm_xbar', 'Interconnect arbitration FSM', 'Combinational round-robin grant in IDLE, then the grant is locked until the read R or write B handshake.'],
    ['fsm_bridge', 'AXI-Lite bridge FSM', 'Idle, read response (R) and write response (B) states of the per-slave register bridge.'],
    ['fsm_uart_rx', 'UART receiver FSM', 'Start-bit detection with mid-bit recheck, eight data samples at bit centres, stop-bit check.'],
    ['fsm_uart_tx', 'UART transmitter FSM', 'Pop a byte from the TX FIFO into a 10-bit frame and shift it out LSB first, one bit every D clocks.'],
    ['fsm_spi', 'SPI master FSM', 'Idle and active: sixteen SCK edges per byte, sampling and shifting according to CPOL/CPHA.'],
    ['fsm_accel', 'Accelerator FSM', 'A start write issues one 4-element step per clock, the pipeline drains for two cycles, results are written, then DONE raises the optional interrupt.'],
    ['fsm_bootrom', 'Boot ROM flow', 'GPIO_IN[0] selects direct SRAM boot or the UART loader: banner, magic word, length, payload, checksum sent back, FENCE.I, jump to 0x1000_0000.'],
  ]],
  ['All state machines together', [
    ['fsm_all', 'All FSMs', 'Every state machine in the SoC on one page, with the handshakes between them drawn dashed.'],
  ]],
  ['Timing diagrams', [
    ['wave_pipeline_hazards', 'Pipeline hazards', 'A load-use stall and a mispredicted branch flushing IF and ID.'],
    ['wave_axil_bridge', 'AXI-Lite bridge timing', 'A read (AR then R) and a write (AW+W then B), two cycles each through a bridge.'],
    ['wave_dcache_miss', 'D-cache miss', 'A clean miss refilling a 16-byte line at two cycles per word.'],
    ['wave_uart_frame', 'UART frame', 'One 8N1 frame: start bit, eight data bits LSB first, stop bit, with the RX sample points.'],
    ['wave_spi_mode0', 'SPI mode 0', 'One byte in mode 0: MOSI set up before the first edge, MISO sampled on leading edges.'],
    ['wave_cache_addr', 'Cache address split', 'How a 32-bit address divides into tag, index, word and byte fields for the 4 KB caches.'],
  ]],
  ['Simulation and silicon', [
    ['demo/gtkwave_full.png', 'Demo run in GTKWave', 'The whole scripts/demo.sh run (1.3 ms at 100 MHz): accelerator jobs, interrupts, UART, SPI and GPIO activity.'],
    ['demo/gtkwave_accel.png', 'Accelerator FIR job in GTKWave', 'busy_q is high for 9.66 us and cycles_q ends at 966, the engine-only cycle count printed on the console.'],
    ['layout/core_layout_full.jpg', 'Core layout, Sky130', 'The RV32IM core after OpenLane 2 place-and-route: 941 x 952 um, 84.8 MHz post-route at tt, DRC 0 and LVS clean.'],
    ['layout/core_layout_zoom.jpg', 'Core layout, 25 um crop', 'Rows of sky130_fd_sc_hd standard cells and local routing at the die centre.'],
]],
];

const esc = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;');

function html() {
  let n = 0;
  const total = SECTIONS.reduce((a, s) => a + s[1].length, 0);
  let toc = '', pages = '';
  for (const [sec, figs] of SECTIONS) {
    toc += `<h3>${esc(sec)}</h3><ol start="${n + 1}">` +
      figs.map(f => `<li>${esc(f[1])}</li>`).join('') + '</ol>';
    for (const [file, title, cap] of figs) {
      const svg = path.join(DIR, file.includes('.') ? file : file + '.svg');
      if (!fs.existsSync(svg)) throw new Error('missing ' + svg + ' (run make first)');
      n++;
      pages += `<section class="fig"><header><span class="sec">${esc(sec)}</span>
        <h2>Figure ${n}. ${esc(title)}</h2></header>
        <div class="img"><img src="${esc('file://' + svg)}"></div>
        <p class="cap">${esc(cap)} <span class="src">${file.includes('.') ? file : file + '.svg'}</span></p>
        <footer>OnionSoC v1 figures · ${n} / ${total}</footer></section>`;
    }
  }
  return `<!doctype html><html><head><meta charset="utf-8"><style>
    @page { size: A4 landscape; margin: 0 }
    * { box-sizing: border-box }
    body { margin: 0; font-family: "DejaVu Sans", Arial, sans-serif; color: #1a1a1a; background: #fff }
    section { width: 297mm; height: 210mm; padding: 12mm 14mm 10mm; page-break-after: always;
              display: flex; flex-direction: column; overflow: hidden }
    .cover h1 { font-size: 30pt; margin: 18mm 0 2mm } .cover .sub { font-size: 13pt; color: #555 }
    .cover .toc { columns: 2; column-gap: 12mm; margin-top: 10mm; font-size: 10pt }
    .cover h3 { font-size: 11pt; margin: 0 0 1mm; break-after: avoid }
    .cover ol { margin: 0 0 4mm; padding-left: 7mm } .cover li { margin: 0.4mm 0 }
    header { border-bottom: 1.5px solid #2b5797; padding-bottom: 2mm; margin-bottom: 3mm }
    .sec { font-size: 9pt; color: #2b5797; text-transform: uppercase; letter-spacing: .08em }
    h2 { font-size: 16pt; margin: 1mm 0 0 }
    .img { flex: 1; min-height: 0; display: flex; align-items: center; justify-content: center }
    .img img { max-width: 100%; max-height: 100%; object-fit: contain }
    .cap { font-size: 10.5pt; margin: 3mm 0 1mm; line-height: 1.35 }
    .src { color: #888; font-family: "DejaVu Sans Mono", monospace; font-size: 8.5pt; margin-left: 2mm }
    footer { font-size: 8pt; color: #888; text-align: right }
  </style></head><body>
  <section class="cover"><h1>OnionSoC v1 — Figures</h1>
    <div class="sub">RV32IM SoC: block diagrams, state machines, timing diagrams, simulation and layout. ${total} figures,
    all generated from source in docs/figures.</div><div class="toc">${toc}</div></section>
  ${pages}</body></html>`;
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const page_html = path.join(OUT, 'figures.html');
  fs.writeFileSync(page_html, html());
  const browser = await chromium.launch();
  const page = await browser.newPage();
  await page.goto('file://' + page_html, { waitUntil: 'load' });
  const pdf = path.join(OUT, 'onion-soc-figures.pdf');
  await page.pdf({ path: pdf, preferCSSPageSize: true, printBackground: true });
  await browser.close();
  console.log('wrote', pdf);
})().catch(e => { console.error(e); process.exit(1); });
