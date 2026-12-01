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
    ['soc_top', 'SoC top level', 'v2 SoC: RV32IM+Zba/Zbb core, four AXI masters (D-cache, I-cache, DMA, debug system bus), the burst-capable crossbar, fourteen slaves including the 8 KB scratchpad, the interrupt controller with eight sources, JTAG debug, and the reset tree (sync | watchdog | ndmreset).'],
    ['core_pipeline', 'Core pipeline', 'Five stages IF, ID, EX, MEM, WB with forwarding, the load-use stall, the ID redirect (1 bubble), the registered EX redirect, the MUL pipelined across EX and MEM, and EX as the commit point.'],
    ['bpred', 'Branch predictor', '256 x 2-bit BHT indexed by pc[9:2], 32-entry BTB with pc[31:7] tags, and a 4-entry return-address stack, looked up in IF and updated when the branch resolves.'],
    ['icache', 'Instruction cache', '4 KB direct-mapped, 16-byte lines: tag and data RAMs, hit compare, and the critical-word-first WRAP burst refill through a fill buffer.'],
    ['dcache', 'Data cache', '4 KB direct-mapped write-back: dirty bits, store bypass, INCR burst write-back and refill, the uncached path and the dirty-line priority encoder used by the flush.'],
    ['interconnect', 'Interconnect', 'AXI4 crossbar with 4 masters and 14 slaves: round-robin arbiter with grant lock held until RLAST or B, base/mask decoder, DECERR slave and per-slave bridges.'],
    ['accel', 'MAC accelerator', 'Banked sample and coefficient buffers, rotate network, four Q1.15 MAC lanes, adder tree, 40-bit accumulator, round/saturate/ReLU, and the packed CTRL[4] view used with the scratchpad.'],
    ['alu_mdu', 'ALU, BMU, multiplier and divider', 'ALU with one shared adder; the Zba/Zbb bit-manipulation unit; the multiplier pipelined across EX and MEM; the 34-cycle restoring divider.'],
    ['peripherals', 'Peripherals (v1 set)', 'UART with FIFOs, GPIO with edge interrupts, CLINT-style timer, SPI master and the interrupt controller.'],
    ['periph_v2', 'Peripherals added in v2', 'I2C master, four-channel PWM timer, and the windowed watchdog with its key register and reset output.'],
    ['dma', 'DMA engine', 'Two-channel DMA as AXI master M2: per-channel SRC/DST/COUNT, round-robin per block of up to 16 elements, INCR burst read into a 16-word buffer, the byte-select write datapath with size conversion, and the DONE/ERR interrupt.'],
    ['debug', 'Debug and JTAG', 'JTAG TAP and DTM (41-bit DMI) with a toggle CDC handshake into the 0.13.2 debug module: halt/resume, abstract register access and system-bus access as master M3.'],
    ['clock_gating', 'Clock gating', '86 latch-based clock gates: core, 31 register-file rows, BTB, BHT, RAS, divider and CSR. Clock-pin energy 39 uW/MHz against 207 uW/MHz ungated.'],
    ['verification_flow', 'Verification flow', 'Python golden models, cocotb unit tests, Verilator system tests in lockstep with the ISS, and coverage merge.'],
  ]],
  ['State machines, per block', [
    ['fsm_icache', 'I-cache FSM', 'Hits are served in IDLE; a miss issues one WRAP burst starting at the missing word, forwards it early, and finishes the line in the fill buffer.'],
    ['fsm_dcache', 'D-cache FSM', 'Hits in IDLE; a dirty victim is written back with one INCR burst, then the line is refilled with another; uncached accesses; the flush jumps between dirty lines.'],
    ['fsm_mdu', 'Divider FSM', 'Multiplies no longer use this FSM; a divide runs 32 restoring steps and a sign fix, and the result is held in DONE until EX takes it.'],
    ['fsm_trap', 'Trap FSM', 'mstatus.MIE/MPIE behaviour on trap entry, nested traps in the handler, and MRET.'],
    ['fsm_bht', 'BHT counter', 'Two-bit saturating counter per branch-history entry.'],
    ['fsm_xbar', 'Crossbar arbitration FSM', 'Round-robin grant across four masters in IDLE, then the grant is locked until the last read beat (RLAST) or the write response B.'],
    ['fsm_bridge', 'AXI bridge FSM', 'Per-slave bridge: read bursts beat by beat to RLAST, writes collected then answered with B.'],
    ['fsm_uart_rx', 'UART receiver FSM', 'Start-bit detection with mid-bit recheck, eight data samples at bit centres, stop-bit check.'],
    ['fsm_uart_tx', 'UART transmitter FSM', 'Pop a byte from the TX FIFO into a 10-bit frame and shift it out LSB first, one bit every D clocks.'],
    ['fsm_spi', 'SPI master FSM', 'Idle and active: sixteen SCK edges per byte, sampling and shifting according to CPOL/CPHA.'],
    ['fsm_i2c', 'I2C master FSM', 'START, address byte, ACK check, data bytes with ACK/NACK, repeated START and STOP, each bit split into four SCL quarter phases.'],
    ['fsm_dma', 'DMA channel FSM', 'Per block: read burst into the buffer, write burst out, repeat until COUNT is done, then raise DONE and the interrupt; a bus error response stops the channel in ERR.'],
    ['fsm_jtag_tap', 'JTAG TAP controller', 'The standard sixteen-state IEEE 1149.1 TAP state machine, driven by TMS on each TCK rising edge.'],
    ['fsm_accel', 'Accelerator FSM', 'A start write issues one 4-element step per clock, the pipeline drains for two cycles, results are written, then DONE raises the optional interrupt.'],
    ['fsm_bootrom', 'Boot ROM flow', 'GPIO_IN[0] selects direct SRAM boot or the UART loader: banner, magic word, length, payload, checksum sent back, FENCE.I, jump to 0x1000_0000.'],
  ]],
  ['All state machines together', [
    ['fsm_all', 'All FSMs', 'The main state machines of the SoC on one page, with the request and response handshakes between them.'],
  ]],
  ['Timing diagrams', [
    ['wave_pipeline_hazards', 'Pipeline hazards', 'A load-use stall and a mispredicted branch: the registered EX redirect flushes IF and ID, three cycles lost.'],
    ['wave_axil_bridge', 'AXI bridge timing', 'A four-beat read burst (ARLEN 3, RLAST on the last beat) and a single-beat write through a bridge.'],
    ['wave_dcache_miss', 'D-cache miss', 'A clean miss refilling a 16-byte line with one four-beat INCR burst, about seven cycles.'],
    ['wave_uart_frame', 'UART frame', 'One 8N1 frame: start bit, eight data bits LSB first, stop bit, with the RX sample points.'],
    ['wave_spi_mode0', 'SPI mode 0', 'One byte in mode 0: MOSI set up before the first edge, MISO sampled on leading edges.'],
    ['wave_cache_addr', 'Cache address split', 'How a 32-bit address divides into tag, index, word and byte fields for the 4 KB caches.'],
  ]],
  ['Simulation and silicon', [
    ['demo/gtkwave_full.png', 'Demo run in GTKWave', 'The whole scripts/demo.sh run (1.3 ms at 100 MHz): accelerator jobs, interrupts, UART, SPI and GPIO activity.'],
    ['demo/gtkwave_accel.png', 'Accelerator FIR job in GTKWave', 'busy_q is high for 9.66 us and cycles_q ends at 966, the engine-only cycle count printed on the console.'],
    ['layout/core_layout_full.jpg', 'Core layout, Sky130', 'The v1 RV32IM core after OpenLane 2 place-and-route: 941 x 952 um, 84.8 MHz post-route at tt, DRC 0 and LVS clean.'],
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
        <footer>OnionSoC v2 figures · ${n} / ${total}</footer></section>`;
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
  <section class="cover"><h1>OnionSoC v2 — Figures</h1>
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
