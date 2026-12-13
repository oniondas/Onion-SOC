# OnionSoC

A RISC-V microcontroller SoC designed from scratch in SystemVerilog. It runs on a real Artix-7
FPGA board at 71.4 MHz and its core is laid out to GDSII on Sky130 and ASAP7.

<table>
  <tr>
    <td width="50%"><img src="docs/figures/layout/core_v22_layout_full.jpg" alt="OnionSoC v2.2 core after place-and-route on Sky130"></td>
    <td width="50%"><img src="docs/figures/layout/core_v22_layout_zoom.jpg" alt="Close-up of the routed standard cells and metal layers"></td>
  </tr>
  <tr>
    <td align="center">v2.2 core after place-and-route, Sky130 HD, 1215 × 1225 µm, DRC 0, LVS clean</td>
    <td align="center">20 × 20 µm at the die centre: cells, local interconnect, met1–met3</td>
  </tr>
</table>

- **Core:** five-stage RV32IM + Zba/Zbb, branch prediction, caches, clock gating, machine and
  user mode with an 8-entry PMP, and 37 packed-SIMD instructions for int8 / Q15 kernels.
- **SoC:** self-written AXI4 interconnect, DMA, RISC-V JTAG debug, a priority interrupt
  controller (CLIC), sleep and stop modes, UART, GPIO, timer, SPI, I²C, PWM, watchdog and a
  fixed-point MAC accelerator.
- **Method:** every RTL line is hand-written. Each block has a Python reference model first, then
  RTL, then a cocotb test that checks the RTL against the model.

## Results (v2.2)

| | |
|---|---|
| On the board (Arty A7-35T, Vivado 2026.1) | **71.4 MHz**, timing met |
| CoreMark | **240** (3.367 CoreMark/MHz, validated), same cycle count as simulation |
| Dhrystone | 0.940 DMIPS/MHz |
| Tiny ML: int8 MNIST CNN | **294 inferences/s** with SIMD, 4.16× over RV32IM, 98.85 % accuracy |
| Packed SIMD vs RV32IM | int8 dot product 3.4× / 6.3×, Q15 FIR 4.0×, int8 dense layer 5.5× |
| Interrupt latency (CLIC) | 12 cycles vectored |
| Wake-up | 6 cycles from sleep, 4–5 from stop |
| Core on Sky130 HD, post-route | 77.2 MHz typical, 40.6 MHz slow corner, 0.724 mm² of cells |
| Core on ASAP7 (predictive 7 nm), post-route | 608 MHz typical, 404 MHz slow corner |
| FPGA size | 16 837 LUTs (81 % of the 35T), 5 924 flip-flops, 6 DSP48, 27 BRAM tiles |
| Verification | 159/159 ISA tests trace-matched with the ISS, 26 cocotb suites, all system tests pass |

Fmax figures are register to register from post-route static timing with extracted parasitics.
Full results and their sources: [docs/v2.2/RESULTS.md](docs/v2.2/RESULTS.md).

## Runs on real hardware

The SoC runs on a Digilent Arty A7-35T at [fpgas.online](https://ps1.fpgas.online/fpgas/), a
public remote board reached over SSH, programmed over JTAG and driven through its USB serial port.
Every run below is a bitstream built from this repository, with firmware loaded over UART.

| On the board | v2.1, 62.5 MHz | v2.2 FPGA baseline, 80 MHz | **v2.2, 71.4 MHz** |
|---|---|---|---|
| CoreMark | 212 | 269 | **240** |
| v1 demo | 9/10 | 10/10 | **10/10** |
| v2 peripheral demo | 15/18 | 16/18 | **16/18** |
| CLIC, PMU and SIMD tests | – | – | **pass** |
| Tiny ML (40 MNIST images, bit-exact) | – | – | **40/40** |

The two v2 demo failures are I²C EEPROM checks: the board has no EEPROM. CoreMark takes
11 878 431 cycles for 40 iterations on the board and in the Verilator model: the hardware and the
RTL simulation agree cycle for cycle. The 80 MHz column is v2.1 plus FPGA timing work, before the
v2.2 features; adding them costs 8.6 MHz and 4 844 LUTs, and
[RESULTS.md](docs/v2.2/RESULTS.md#how-the-fmax-got-there) shows where. The open-source openXC7
flow also builds v2.1 for the same board (33.3 MHz, 113 CoreMark).

Logs: [v2.2](fpga/vivado/results/v2.2/board_71mhz/), [80 MHz baseline](fpga/vivado/results/v2.2-fpga/board_80mhz/),
[v2.1](fpga/vivado/results/board/). Build flows: [Vivado](fpga/vivado/README.md),
[openXC7](fpga/arty/README.md).

<p align="center"><img src="fpga/vivado/results/video/vivado_62m5_leds.gif" alt="The Arty board's LEDs running the LED show, filmed by the remote site's camera" width="480"><br>
<sub>The board camera at fpgas.online running the LED show (v2.1 at 62.5 MHz).</sub></p>

## What v2.2 adds

![OnionSoC v2.2 top-level block diagram](docs/figures/v2.2/soc_top.svg)

<p align="center"><sub>OnionSoC v2.2, top level. Blocks new in v2.2 carry a green tag.</sub></p>

| Feature | What it is | Document |
|---|---|---|
| U-mode + PMP | M and U privilege, 8-entry PMP (TOR, NA4, NAPOT, lock), privileged spec 1.12 | [pmp_umode.md](docs/v2.2/pmp_umode.md) |
| CLIC | 32 interrupts, 8 levels, hardware vectoring, `mnxti` tail chaining (Smclic draft 0.9) | [clic.md](docs/v2.2/clic.md) |
| PMU | sleep, stop (bus, memories and stop-domain peripherals clocked off), sleep-on-exit, per-block clock enables | [pmu.md](docs/v2.2/pmu.md) |
| Packed SIMD | 37 instructions of the RISC-V P draft 020: lane add, subtract, saturate, min, max, shift, int8 and int16 dot products | [simd.md](docs/v2.2/simd.md) |
| Tiny ML demo | int8 CNN for MNIST: training, quantisation, integer golden model and C kernels, all written for this project | [tinyml.md](docs/v2.2/tinyml.md) |

None of the features costs a cycle on existing code. CoreMark/MHz is 3.367 against v2.1's 3.390;
the 0.7 % comes from registering the crossbar grant for FPGA timing, not from the features.

The tiny ML network has two 3×3 convolutions, two max-pools and a dense layer: 5 258 parameters
and 192 064 multiply-accumulates per image. SIMD gives 5.9× on the second convolution, which is
a long dot product, but only 2.4× on the first, where requantising each output dominates. That
is why the whole network gains 4.2× and not the 6.3× of a long dot product. No inference library
is used.

## Runs FreeRTOS

The unmodified FreeRTOS kernel runs on a port written for this chip's CLIC
(`sw/rtos/`): context switch in a lowest-level software interrupt, critical
sections that raise the CLIC threshold so levels 5-7 are never delayed (20-cycle
latency inside a kernel critical section), interrupts moved to their own stack by
`mscratchcswl`, a drift-free tick and tickless idle with PMU stop. A six-task demo
(UART shell, I2C sensor with alarm, DMA, button, LED) is checked at the pins in
simulation. Design: [docs/rtos/README.md](docs/rtos/README.md); measurements,
including why the direct-mapped D-cache sets the context-switch cost:
[docs/rtos/RESULTS.md](docs/rtos/RESULTS.md).

## Silicon layout of the core

The v2.2 core on its own (`rtl/core/`, without caches, memories or peripherals), taken from RTL to GDSII.

| | Sky130 HD | IHP SG13G2 | ASAP7 (predictive) |
|---|---|---|---|
| Flow | LibreLane 3.0.17, 10 ns target | LibreLane 3.0.17, 10 ns target | OpenROAD flow scripts, worst-case corner, 1.5 ns target |
| Fmax, typical corner | **77.2 MHz** (tt 25 °C 1.80 V) | **76.1 MHz** (typ 25 °C 1.20 V) | 608 MHz |
| Fmax, slow corner | **40.6 MHz** (ss 100 °C 1.60 V) | **47.5 MHz** (slow 125 °C 1.08 V) | 404 MHz |
| Std-cell area | 0.724 mm² (die 1.489 mm²) | 1.220 mm² (die 2.336 mm²) | 6 108 µm² (48 452 cells) |
| Checks | DRC 0 (Magic, KLayout), LVS clean, antenna 0 | DRC 0 (Magic, KLayout), LVS clean, antenna 0 | router DRC 0, netlist equivalence passes, no sign-off DRC or LVS |

On Sky130 the v2.2 core is about 14 % slower and 44 % larger than v2.1 (89.9 / 47.2 MHz,
0.502 mm²); the core now also holds the PMP, the CLIC CSRs and the SIMD datapath. IHP SG13G2
(130 nm, open and manufacturable) gives the same typical speed as Sky130 in 1.7× the cell area.
On all three nodes the limit is the same path: a result forwarded from MEM into the EX stage.
ASAP7 is a research kit, not a manufacturable process, so its numbers show scaling only.
Details: [syn/openlane/results/v2.2/SUMMARY.md](syn/openlane/results/v2.2/SUMMARY.md).
Nothing has been made in silicon. Flow:
[syn/openlane/](syn/openlane/README.md).

## Generations

| | v1 | v2 | v2.1 | v2.2 |
|---|---|---|---|---|
| Focus | first working SoC | more peripherals, DMA, debug, clock gating | fix v2's measured weak spots | user mode and PMP, CLIC, sleep and stop modes, packed SIMD |
| ISA | RV32IM | + Zba, Zbb | same | + packed SIMD, U-mode, PMP |
| CoreMark/MHz (own build) | 2.713 | 3.218 | 3.390 | 3.367 |
| Best board result | – | – | 212 CoreMark at 62.5 MHz | **240 CoreMark at 71.4 MHz** |
| Core Fmax on Sky130, tt / ss | 87.1 / 46 MHz | not routed | 89.9 / 47.2 MHz | 77.2 / 40.6 MHz |
| ISA tests, trace-matched | 50 | 71 | 72 | 159 |
| Line coverage | 97.9 % | 90.7 % | 98.1 % | not re-measured |

The full table, with the evidence type and method for every number, is
[docs/GENERATIONS.md](docs/GENERATIONS.md). Each version has one document per change:
[v2](docs/v2/), [v2.1](docs/v2.1/), [v2.2](docs/v2.2/).

## Architecture

![Core pipeline](docs/figures/v2.1/core_pipeline.svg)

**Core** (`rtl/core/`, [core.md](docs/modules/core.md)). Five stages, IF ID EX MEM WB, with full
forwarding and a load-use interlock. A 256-entry BHT, a 32-entry BTB and a 4-entry return-address
stack predict in IF; branches resolve in EX with a 3-cycle mispredict penalty, and a branch fed by
the load just ahead of it resolves in MEM instead of stalling. The multiplier is split across EX
(Booth radix-4, carry-save tree) and MEM (final add), and the SIMD unit shares its MEM-stage adder.
The divider takes 34 cycles. PMP and misaligned-access traps are taken in MEM. 86 clock gates
replace about 4 300 per-flop enable muxes.

**Memory.** 4 KB direct-mapped I-cache with critical-word-first burst refill, 4 KB write-back
D-cache, 4 KB boot ROM, 64 KB SRAM, 8 KB uncached scratchpad.

**Interconnect** (`rtl/bus/`, [interconnect.md](docs/modules/interconnect.md)). AXI4 with bursts,
four masters (I-cache, D-cache, DMA, debug system bus), a round-robin arbiter and 16 slave ports.

| Address | Block | Notes |
|---|---|---|
| `0x0000_0000` | Boot ROM, 4 KB | jumps to SRAM, or loads firmware over UART |
| `0x1000_0000` | SRAM, 64 KB | cached |
| `0x2000_0000` | UART | 16-entry FIFOs |
| `0x2000_1000` | GPIO | 32 pins, edge interrupts |
| `0x2000_2000` | Timer | `mtime` / `mtimecmp`, software interrupt |
| `0x2000_3000` | SPI master | modes 0 to 3 |
| `0x2000_4000` | Interrupt controller | enable and pending per source, fixed priority |
| `0x2000_5000` | MAC accelerator | 4-lane fixed-point FIR, dot product, 1-D convolution |
| `0x2000_6000` | I²C master | |
| `0x2000_7000` | PWM | 4 channels |
| `0x2000_8000` | Watchdog | windowed |
| `0x2000_9000` | DMA | 2 channels, AXI4 bursts |
| `0x2000_A000` | PMU | sleep and stop control, clock enables |
| `0x2001_0000` | Scratchpad, 8 KB | uncached, shared by CPU, DMA and accelerator |
| `0x2002_0000` | CLIC, 8 KB | per-interrupt pending, enable, level and priority |

Register-level details: [memory_map.md](docs/spec/memory_map.md) and the per-block documents in
[docs/modules/](docs/modules/). Diagrams, state machines and timing diagrams:
[docs/figures/](docs/figures/README.md).

## Verification

- **Unit tests:** 26 cocotb suites check each block's RTL against its Python model.
- **ISA tests:** 159 tests (riscv-tests rv32ui, rv32um, Zba, Zbb in M and U mode, rv32mi, and
  directed PMP, SIMD and CSR tests) on the full SoC. Every retired instruction is compared with
  the instruction-set simulator `model/iss.py`.
- **System tests:** demos, UART boot, DMA and accelerator variants, JTAG debug through stock
  OpenOCD and GDB (47 checks), CLIC, PMU, SIMD and tiny ML tests, CoreMark and Dhrystone.
- **Firmware tests:** the C driver layer (63 checks) and FreeRTOS (port measurements and the
  six-task demo) on the full SoC with a cocotb board model (UART, SPI, I²C, pins):
  `python3 tb/cocotb_sys/run.py`.
- **Coverage:** 98.1 % line and branch, 90.1 % raw toggle (97.8 % with documented exclusions),
  measured on v2.1 and not yet re-measured on v2.2. Gaps and reasons: [coverage.md](docs/v2.1/coverage.md).

Plan and method: [verification.md](docs/spec/verification.md). Design and verification report:
[REPORT.md](docs/report/REPORT.md).

## Try it

**In the browser.** The [virtual dev board](https://oniondas.github.io/Onion-SOC/board/) runs the
real RTL, compiled with Verilator to WebAssembly: LEDs, switches, a UART shell, the FIR on the
accelerator, and live block diagrams driven by the RTL's own signals. Source in [web/](web/).

**Locally.** `scripts/demo.sh` builds the firmware and the Verilator model, boots the SoC, prints
the chip's UART output and writes a waveform (`build/demo/onion_demo.fst`, open with
`gtkwave build/demo/onion_demo.fst tb/verilator/demo.gtkw`).

![GTKWave, whole demo run](docs/figures/demo/gtkwave_full.png)

## Building

Requirements: Verilator 5.0 or newer, Python 3 with cocotb 1.9, `riscv64-unknown-elf-gcc`, and
Yosys or `yowasp-yosys`.

```sh
scripts/fetch_third_party.sh            # riscv-tests, CoreMark, FreeRTOS kernel at pinned commits
make -C sw/bootrom && make -C sw/tests && make -C sw/demo
make -C sw/bench/coremark && make -C sw/bench/dhrystone
make -C sw/clictest && make -C sw/pmutest && make -C sw/simdbench && make -C sw/tinyml quick
make -C tb/verilator

python3 scripts/run_isa_tests.py        # 159 tests, trace-compared against the ISS
python3 scripts/run_system_tests.py     # demos, peripherals, JTAG debug, benchmarks
(cd tb/cocotb && python3 run_all.py)    # unit tests
python3 tb/cocotb_sys/run.py            # drivers and FreeRTOS on the full SoC (~15 min)

sh syn/area_sky130.sh                   # core area, Sky130 HD
```

Reports build to PDF with `node docs/report/make_pdf.js` (v1 to v2.1) and
`node docs/report/v2.2/make_pdf.js` (v2.2).

## Repository map

```
rtl/core/       pipeline, decoder, ALU, bit manipulation, multiplier, divider, SIMD, CSRs,
                PMP, branch predictor, register file, clock gates
rtl/cache/      I-cache, D-cache
rtl/bus/        AXI4 interconnect, AXI to register bridge
rtl/mem/        boot ROM, SRAM, dual-port RAM
rtl/periph/     UART, GPIO, timer, SPI, I²C, PWM, watchdog, DMA, interrupt controllers, PMU
rtl/accel/      MAC accelerator
rtl/debug/      JTAG DTM and RISC-V debug module
rtl/top/        soc_top; rtl/files.f is the file list
model/          Python golden models, the ISS, tiny ML training and quantisation
tb/             cocotb unit tests, Verilator full-SoC testbench
sw/             boot ROM, runtime, drivers, FreeRTOS port, tests, benchmarks, demos, tiny ML
scripts/        regressions, trace compare, coverage, demo
syn/            Yosys flows (Artix-7, Sky130), OpenLane flow, constraints
fpga/           Vivado and openXC7 builds for the Arty A7, board logs
web/            virtual dev board
docs/           specs, one document per block and per change, results, report, figures
```

## License

Apache-2.0, see [LICENSE](LICENSE). riscv-tests and CoreMark are downloaded by script and keep
their own licenses.
