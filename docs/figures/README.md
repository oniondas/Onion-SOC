# Figures

All figures are SVG and are generated from source in this folder. Nothing is drawn by hand in a
graphics tool, so every diagram can be regenerated and reviewed like code.

| Kind | Source | Tool |
|---|---|---|
| Block diagrams, `fsm_all` | `blocks.py` (+ `svgdraw.py`, the drawing kit: ports, orthogonal wires, junction dots, line hops, bus-width marks) | Python, explicit coordinates on a grid |
| State machines | `fsms.py` → `dot/*.dot` | Graphviz `dot` |
| Timing diagrams, bit fields | `wave/*.json` | WaveDrom (`wavedrom-cli`) |

Regenerate everything: `make -C docs/figures` (needs `python3`, `dot`, and `npx wavedrom-cli`;
set `DOT=...` to use another Graphviz binary).

Lint the block diagrams: `make -C docs/figures check`. `check_figures.js` renders each SVG in
Chromium, measures the real text extents and fails on a dangling wire end, a wire through a block,
overlapping labels, text spilling out of its block, or anything outside the canvas.

**Style.** Neutral grey blocks; three accents from the Okabe-Ito colour-blind-safe set: blue
`#0072B2` = AXI bus, vermillion `#D55E00` = control / interrupts / reset, green `#009E73` =
forwarding and write-back. Inter for text, JetBrains Mono for signal names. Bus widths are marked
with a slash and a number; blocks new in v2 carry a small "v2" tag, blocks new or changed in v2.1 a
dark "v2.1" tag, and blocks new or changed in v2.2 a green "v2.2" tag.

All figures in one PDF: `make -C docs/figures pdf` → `docs/figures/build/onion-soc-figures.pdf`
(`make_pdf.js`, Playwright + Chromium; cover page with contents, then one landscape A4 page per
figure with a title and caption).

## Block diagrams

| Figure | Shows |
|---|---|
| [soc_top.svg](soc_top.svg) | whole SoC: core, 4 AXI masters, crossbar, 14 slaves, interrupts, JTAG, pins, reset |
| [core_pipeline.svg](core_pipeline.svg) | 5-stage datapath, forwarding, ID / EX / MEM redirects, late branches, split MUL, hazards (v2.1) |
| [mul_split.svg](mul_split.svg) | Booth radix-4 + carry-save tree in EX, 64-bit add in MEM, MUL low word forwarded (v2.1) |
| [bpred.svg](bpred.svg) | BHT + BTB + return-address stack, lookup and update |
| [icache.svg](icache.svg) · [dcache.svg](dcache.svg) | tag/data RAMs, hit logic, store bypass, burst refill / write-back, flush encoder |
| [interconnect.svg](interconnect.svg) | 4-master arbiter, grant lock, decoder, DECERR slave, bridges |
| [accel.svg](accel.svg) | banked buffers, rotate, 4 MAC lanes, adder tree, round/saturate |
| [alu_mdu.svg](alu_mdu.svg) | ALU, Zba/Zbb BMU, split multiplier, divider |
| [peripherals.svg](peripherals.svg) | UART, GPIO, timer, SPI, INTC |
| [periph_v2.svg](periph_v2.svg) | I2C master, PWM timer, watchdog (v2) |
| [dma.svg](dma.svg) | 2-channel DMA, AXI master M2 (v2) |
| [debug.svg](debug.svg) | JTAG TAP, DTM, debug module, system-bus access (v2) |
| [clock_gating.svg](clock_gating.svg) | the 86 clock gates and what each one gates (v2) |
| [verification_flow.svg](verification_flow.svg) | models → unit tests → system tests → coverage |

## State machines (one per block, plus all together)

| Figure | Block |
|---|---|
| [fsm_all.svg](fsm_all.svg) | **the main FSMs at once**, with the handshakes between them (drawn in `blocks.py`) |
| [fsm_icache.svg](fsm_icache.svg) | I-cache WRAP-burst refill |
| [fsm_dcache.svg](fsm_dcache.svg) | D-cache: burst write-back and refill, uncached, FENCE.I flush |
| [fsm_mdu.svg](fsm_mdu.svg) | divider (multiply is pipelined, no FSM) |
| [fsm_trap.svg](fsm_trap.svg) | core trap / interrupt-enable state (mstatus.MIE/MPIE) |
| [fsm_bht.svg](fsm_bht.svg) | 2-bit branch-history counter |
| [fsm_xbar.svg](fsm_xbar.svg) | crossbar arbitration (4 masters, lock to RLAST / B) |
| [fsm_bridge.svg](fsm_bridge.svg) | AXI burst → register bridge |
| [fsm_uart_rx.svg](fsm_uart_rx.svg) · [fsm_uart_tx.svg](fsm_uart_tx.svg) | UART receiver / transmitter |
| [fsm_spi.svg](fsm_spi.svg) | SPI master |
| [fsm_i2c.svg](fsm_i2c.svg) | I2C master (v2) |
| [fsm_dma.svg](fsm_dma.svg) | DMA channel (v2) |
| [fsm_jtag_tap.svg](fsm_jtag_tap.svg) | JTAG TAP controller (v2) |
| [fsm_accel.svg](fsm_accel.svg) | accelerator job sequencing |
| [fsm_bootrom.svg](fsm_bootrom.svg) | boot ROM / UART loader flow |

GPIO, timer, INTC, PWM and the watchdog have no state machine: they are registers plus combinational logic
(see `peripherals.svg`).

## Timing diagrams

| Figure | Shows |
|---|---|
| [wave_pipeline_hazards.svg](wave_pipeline_hazards.svg) | load-use stall + mispredicted branch (registered EX redirect) |
| [wave_axil_bridge.svg](wave_axil_bridge.svg) | 4-beat read burst and a write through a bridge |
| [wave_dcache_miss.svg](wave_dcache_miss.svg) | D-cache clean-miss refill, one INCR burst |
| [wave_uart_frame.svg](wave_uart_frame.svg) | UART 8N1 frame |
| [wave_spi_mode0.svg](wave_spi_mode0.svg) | SPI mode 0 byte |
| [wave_cache_addr.svg](wave_cache_addr.svg) | cache address split (tag / index / word / byte) |

## v2.2 figures (`v2.2/`)

Made by `blocks_v22.py`, `fsms_v22.py` and, for the timing diagrams, `scripts/waves_v22.py`
(`make v22`). Blocks new or changed in v2.2 carry a green "v2.2" tag. The timing diagrams are
not drawn by hand: the script runs the Verilator model with VCD tracing, finds the event by a fixed
rule, and writes the cycles around it; the footer of each gives the test and the cycle numbers.

| Figure | Shows |
|---|---|
| [v2.2/soc_top.svg](v2.2/soc_top.svg) | whole SoC: CLIC and PMU, 16 slaves, always-on / stop / per-block clock domains |
| [v2.2/pmp.svg](v2.2/pmp.svg) | U-mode and PMP: fetch check in IF, load/store check in EX, trap taken in MEM |
| [v2.2/clic.svg](v2.2/clic.svg) | CLIC: pending logic, registered 32-leaf max tree, level, take, hardware vectoring, `mnxti` |
| [v2.2/pmu.svg](v2.2/pmu.svg) | PMU: clock gates off one root, the stop flop, strobe masking, sleep-on-exit |
| [v2.2/simd.svg](v2.2/simd.svg) | packed SIMD: lane ALU, lane products, 3 CSA levels, finished by the MUL adder in MEM |
| [v2.2/fsm_priv.svg](v2.2/fsm_priv.svg) | privilege mode M / U |
| [v2.2/fsm_pmu.svg](v2.2/fsm_pmu.svg) | run, sleep, held off, stop |
| [v2.2/fsm_clic_vec.svg](v2.2/fsm_clic_vec.svg) | CLIC table fetch (`vf_*` in core.sv) |
| [v2.2/wave_simd_accum.svg](v2.2/wave_simd_accum.svg) | four `PM4ADDA.B` back to back, accumulator from MEM |
| [v2.2/wave_pmp_trap.svg](v2.2/wave_pmp_trap.svg) | a PMP-denied store trapped in MEM |
| [v2.2/wave_clic_vec.svg](v2.2/wave_clic_vec.svg) | interrupt pended, taken, table word, handler |
| [v2.2/wave_pmu_stop.svg](v2.2/wave_pmu_stop.svg) | entering and leaving stop mode, which clocks stop |

## Simulation and silicon

| Figure | Shows |
|---|---|
| [demo/gtkwave_full.png](demo/gtkwave_full.png) · [demo/gtkwave_accel.png](demo/gtkwave_accel.png) | GTKWave screenshots of `scripts/demo.sh` (made by `scripts/wave_screenshot.sh`) |
| [layout/core_layout_full.jpg](layout/core_layout_full.jpg) · [layout/core_layout_zoom.jpg](layout/core_layout_zoom.jpg) | the core after Sky130 place-and-route (OpenLane 2, rendered with KLayout) |

## Layout images

`layout/render_layout.py <core.gds> <prefix>` renders a routed core GDS with KLayout (`pip install
klayout`) into a full-die view and a 20 µm zoom at the die centre, 1200 × 1200. The full view draws
each layer hatched and opaque so the dense lower metals do not add up to white; the zoom draws them
transparent so cell outlines show through. `core_v21_layout_*.jpg` are the v2.1 core (10 ns run),
`core_layout_*.jpg` the v1 core.
