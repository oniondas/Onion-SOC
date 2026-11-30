# Figures

All figures are SVG and are generated from source in this folder. Nothing is drawn by hand in a
graphics tool, so every diagram can be regenerated and reviewed like code.

| Kind | Source | Tool |
|---|---|---|
| Block diagrams | `blocks.py` (+ `svgdraw.py`, a ~150-line SVG helper) | Python, explicit coordinates |
| State machines | `fsms.py` → `dot/*.dot` | Graphviz `dot` |
| Timing diagrams, bit fields | `wave/*.json` | WaveDrom (`wavedrom-cli`) |

Regenerate everything: `make -C docs/figures` (needs `python3`, `dot`, and `npx wavedrom-cli`).

All figures in one PDF: `make -C docs/figures pdf` → `docs/figures/build/onion-soc-figures.pdf`
(`make_pdf.js`, Playwright + Chromium; cover page with contents, then one landscape A4 page per
figure with a title and caption).

## Block diagrams

| Figure | Shows |
|---|---|
| [soc_top.svg](soc_top.svg) | whole SoC: core, caches, interconnect, 9 slaves, interrupts, pins, reset |
| [core_pipeline.svg](core_pipeline.svg) | 5-stage datapath, forwarding, redirects, hazard/stall control |
| [bpred.svg](bpred.svg) | BHT + BTB lookup and update |
| [icache.svg](icache.svg) · [dcache.svg](dcache.svg) | tag/data RAMs, hit logic, store bypass, refill paths |
| [interconnect.svg](interconnect.svg) | arbiter, grant lock, decoder, DECERR slave, bridges |
| [accel.svg](accel.svg) | banked buffers, rotate, 4 MAC lanes, adder tree, round/saturate |
| [alu_mdu.svg](alu_mdu.svg) | ALU (shared adder, bit-reversed shifter), MDU multiply and divide |
| [peripherals.svg](peripherals.svg) | UART, GPIO, timer, SPI, INTC |
| [verification_flow.svg](verification_flow.svg) | models → unit tests → system tests → coverage |

## State machines (one per block, plus all together)

| Figure | Block |
|---|---|
| [fsm_all.svg](fsm_all.svg) | **all FSMs at once**, with the handshakes between them |
| [fsm_icache.svg](fsm_icache.svg) | I-cache refill |
| [fsm_dcache.svg](fsm_dcache.svg) | D-cache: write-back, refill, uncached, FENCE.I flush |
| [fsm_mdu.svg](fsm_mdu.svg) | multiply / divide unit |
| [fsm_trap.svg](fsm_trap.svg) | core trap / interrupt-enable state (mstatus.MIE/MPIE) |
| [fsm_bht.svg](fsm_bht.svg) | 2-bit branch-history counter |
| [fsm_xbar.svg](fsm_xbar.svg) | interconnect arbitration |
| [fsm_bridge.svg](fsm_bridge.svg) | AXI-Lite → register bridge |
| [fsm_uart_rx.svg](fsm_uart_rx.svg) · [fsm_uart_tx.svg](fsm_uart_tx.svg) | UART receiver / transmitter |
| [fsm_spi.svg](fsm_spi.svg) | SPI master |
| [fsm_accel.svg](fsm_accel.svg) | accelerator job sequencing |
| [fsm_bootrom.svg](fsm_bootrom.svg) | boot ROM / UART loader flow |

GPIO, timer and INTC have no state machine: they are registers plus combinational logic
(see `peripherals.svg`).

## Timing diagrams

| Figure | Shows |
|---|---|
| [wave_pipeline_hazards.svg](wave_pipeline_hazards.svg) | load-use stall + mispredicted branch |
| [wave_axil_bridge.svg](wave_axil_bridge.svg) | AXI-Lite read and write through a bridge |
| [wave_dcache_miss.svg](wave_dcache_miss.svg) | D-cache clean-miss refill |
| [wave_uart_frame.svg](wave_uart_frame.svg) | UART 8N1 frame |
| [wave_spi_mode0.svg](wave_spi_mode0.svg) | SPI mode 0 byte |
| [wave_cache_addr.svg](wave_cache_addr.svg) | cache address split (tag / index / word / byte) |

## Simulation and silicon

| Figure | Shows |
|---|---|
| [demo/gtkwave_full.png](demo/gtkwave_full.png) · [demo/gtkwave_accel.png](demo/gtkwave_accel.png) | GTKWave screenshots of `scripts/demo.sh` (made by `scripts/wave_screenshot.sh`) |
| [layout/core_layout_full.jpg](layout/core_layout_full.jpg) · [layout/core_layout_zoom.jpg](layout/core_layout_zoom.jpg) | the core after Sky130 place-and-route (OpenLane 2, rendered with KLayout) |
