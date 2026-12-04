# OnionSoC

<table>
  <tr>
    <td width="50%"><img src="docs/figures/layout/core_v22_layout_full.jpg" alt="OnionSoC v2.2 core after place-and-route on Sky130"></td>
    <td width="50%"><img src="docs/figures/layout/core_v22_layout_zoom.jpg" alt="Close-up of the routed standard cells and metal layers"></td>
  </tr>
  <tr>
    <td align="center">v2.2 core after place-and-route, Sky130 HD, 1215 × 1225 µm, 350 455 cells</td>
    <td align="center">v2.2 core, 20 × 20 µm at the die centre: cells, local interconnect, met1–met3</td>
  </tr>
</table>

<p align="center"><sub>DRC 0 (Magic and KLayout), LVS clean, antenna 0. The v1 and v2.1 layout images are kept in
<a href="docs/figures/layout/">docs/figures/layout/</a> (<code>core_layout_*.jpg</code>, <code>core_v21_layout_*.jpg</code>); all are rendered by
<code>render_layout.py</code> in that folder.</sub></p>

A RISC-V system-on-chip designed from scratch in SystemVerilog: a five-stage RV32IM + Zba/Zbb
core with branch prediction, caches and clock gating, a self-written AXI4 interconnect, DMA,
RISC-V JTAG debug, nine peripherals and a fixed-point MAC accelerator, taken from a Python golden
model through cocotb verification to a routed Sky130 layout of the core, and running on a real
Artix-7 FPGA board at 71.4 MHz. v2.2 adds what a real microcontroller needs: a user mode with
memory protection (PMP), a priority interrupt controller (CLIC), sleep and stop modes, and packed
SIMD for int8 / Q15 kernels.

Every RTL line is hand-written. Every block followed the same flow: Python reference model first,
then RTL, then a cocotb test that checks the RTL against the model.

- **See it on hardware:** [runs on a real Arty A7-35T](#runs-on-real-hardware), 240 CoreMark at
  71.4 MHz (v2.2), cycle-for-cycle the same as simulation.
- **Run it in your browser:** the [OnionSoC virtual dev board](https://oniondas.github.io/Onion-SOC/board/)
  runs the actual RTL, compiled with Verilator to WebAssembly.
- **Run it locally:** `scripts/demo.sh` builds the firmware and the simulator, boots the SoC and
  writes a waveform ([details](#demo)).
- **Read the design:** [design and verification report](docs/report/REPORT.md), one
  [document per block](docs/modules/), one document per change for [v2](docs/v2/),
  [v2.1](docs/v2.1/) and [v2.2](docs/v2.2/), and the [v2.2 results](docs/v2.2/RESULTS.md).

## Runs on real hardware

**v2.2 on the board.** The v2.2 SoC, built with Vivado 2026.1, meets timing at **71.4 MHz** and
runs on the same Arty A7-35T: **240 CoreMark** (3.367 CoreMark/MHz, validated, 11 878 431 cycles
for 40 iterations, the simulator's exact count), v1 demo 10 of 10, v2 demo 16 of 18 (the two
I²C EEPROM checks: the board has no EEPROM), and the v2.2 tests all pass on the hardware:
interrupt controller (latency 12 cycles vectored), sleep and stop (wake-up in 5 to 6 cycles,
watchdog reset out of stop) and the SIMD benchmark (bit-exact, 3.4× to 6.3× over RV32IM). A
small int8 CNN reads MNIST digits on the board at **294 inferences/s** with SIMD (4.2× over
RV32IM, 98.85 % test accuracy, every logit bit-exact with the Python model;
[docs/v2.2/tinyml.md](docs/v2.2/tinyml.md)). It uses
16 837 LUTs (81 %), 5 924 flip-flops, 6 DSP48 and 27 block-RAM tiles. Logs:
[fpga/vivado/results/v2.2/](fpga/vivado/results/v2.2/board_71mhz/).

The v2.1 runs below came first. The unmodified v2.1 SoC runs on a Digilent **Arty A7-35T** (XC7A35T), a public remote board at
[fpgas.online](https://ps1.fpgas.online/fpgas/) reached over SSH, programmed over JTAG and talking
to the host through its USB serial port. Two builds of the same RTL, same board:

| | AMD Vivado 2026.1 ([fpga/vivado](fpga/vivado/README.md)) | open-source openXC7 ([fpga/arty](fpga/arty/README.md)) |
|---|---|---|
| Clock on the board | **62.5 MHz** (timing met, WNS +0.021 ns) | 33.3 MHz (timing met, Fmax 34.7 MHz) |
| CoreMark | **212** (3.390 CoreMark/MHz, validated) | 113 (3.390 CoreMark/MHz, validated) |
| Slice LUTs / flip-flops | 12 381 (60 %) / 4 771 | 17 477 (84 %) / 4 606 |
| Block RAM / DSP48 | 27 tiles / 5 | 22 tiles / 4 |

CoreMark on the board takes **11 799 112 cycles for 40 iterations, exactly the count the Verilator
model reports** (CPI 1.109): the hardware and the RTL simulation agree cycle for cycle. The LED
show doubles as a wall-clock check: its timed sweeps give 62.1 MHz ± 2 % against the 62.5 MHz PLL
setting. Above 62.5 MHz Vivado fails timing (every failing build lands at 63–64 MHz), limited by
the MAC accelerator's DSP accumulate path and then the D-cache FSM.

<p align="center"><img src="fpga/vivado/results/video/vivado_62m5_leds.gif" alt="The Arty board's LEDs running the LED show at 62.5 MHz, filmed by the remote site's camera" width="480"><br>
<sub>The board camera at fpgas.online, Vivado build at 62.5 MHz: RGB LED colour test, then the chaser.</sub></p>

Demo programs on the board, both builds identical:

- `sw/demo` (v1 demo): **9 of 10** checks pass, including the FIR on the MAC accelerator
  bit-exact against software (7.39× end-to-end), interrupts, SPI and GPIO loop-backs.
- `sw/v2demo`: **15 of 18** pass, including real watchdog resets, PWM, DMA copies, the DMA-fed
  FIR (30.25×) and the DMA bus-error path.
- The 4 failures, plainly: the Arty has no I²C EEPROM, so the 2 checks that need one fail; and the
  FPGA build has no clock gating, so `wfi` does not actually sleep yet (allowed by the RISC-V spec,
  software stays correct) and the 2 checks that expect a real wait or a gated clock fail.

![OnionSoC v2.2 top-level block diagram](docs/figures/v2.2/soc_top.svg)

<p align="center"><sub>OnionSoC v2.2, top level. Blocks new in v2.2 carry a green tag. The v2.2 diagrams, state
machines and timing diagrams (cut from simulation dumps) are in <a href="docs/figures/v2.2/">docs/figures/v2.2/</a>;
the v2.1-only view is in <a href="docs/figures/v2.1/">docs/figures/v2.1/</a>.</sub></p>

## v2.2: the "real MCU" release

| Feature | What it is | Measured |
|---|---|---|
| U-mode + PMP | M and U privilege, 8-entry PMP (TOR, NA4, NAPOT, lock), privileged spec 1.12 | riscv-tests 159/159 in M and U mode, trace-matched with the ISS |
| CLIC | 32 interrupts, 8 levels/priorities, hardware vectoring, `mnxti` tail chaining (Smclic draft 0.9) | latency 12 cycles vectored, 10 common entry |
| PMU | sleep, stop (bus, memories and stop-domain peripherals clocked off), sleep-on-exit, per-block clock enables | wake-up 6 cycles from sleep, 4–5 from stop |
| Packed SIMD | 37 instructions of the RISC-V P draft 020: lane add/sub/saturate/min/max/shift, int8 and int16 dot products | int8 dot product 3.4× / 6.3×, Q15 FIR 4.0×, int8 FC layer 5.5×, whole MNIST CNN 4.2× (294 inferences/s) over RV32IM |

None of the features costs a cycle on existing code. CoreMark/MHz is 3.367 against v2.1's 3.390:
the 0.7 % comes from the registered crossbar grant of the FPGA timing work, which also took the
Vivado clock from 62.5 to 80 MHz before the features were added. With them the FPGA closes at
71.4 MHz and +4 850 LUTs: the first versions put PMP and misalignment traps behind the EX address
adder (55.5 MHz) and registering those decisions won most of it back. Details, costs and what is
left: [docs/v2.2/RESULTS.md](docs/v2.2/RESULTS.md). Technical report: `node docs/report/v2.2/make_pdf.js`.

**v2.2 core after layout.** The v2.2 core on its own, as in the v1 and v2.1 runs, was taken
through place-and-route on two process kits. Register-to-register Fmax from post-route static
timing with extracted parasitics:

| | Sky130 HD (LibreLane 3.0.17, 10 ns target) | ASAP7 (OpenROAD flow, 1.5 ns target) |
|---|---|---|
| Fmax, typical corner | **77.2 MHz** (tt 25 °C 1.80 V, WNS −2.953 ns) | 608 MHz (TT, WNS −144 ps) |
| Fmax, slow corner | **40.6 MHz** (ss 100 °C 1.60 V, WNS −14.602 ns) | 404 MHz (SS, WNS −973 ps) |
| Std-cell area | 0.724 mm² (die 1.489 mm², 1215 × 1225 µm) | 0.0061 mm² (6 108 µm², 48 452 cells) |
| Checks | DRC 0 (Magic, KLayout), LVS clean, antenna 0 | router DRC 0, netlist equivalence passes; no sign-off DRC or LVS |

Stated plainly: on Sky130 v2.2 is about 14 % slower than the v2.1 core (89.9 / 47.2 MHz) and
44 % larger (0.502 mm²); the core now also holds the PMP, the CLIC CSRs and the SIMD datapath.
ASAP7 is a predictive 7 nm kit for research, not a manufacturable process, so its numbers show
scaling, not a real chip. A third run on IHP SG13G2 (130 nm BiCMOS, open and manufacturable) is
in progress. All generations side by side: [docs/GENERATIONS.md](docs/GENERATIONS.md).

## v1, v2, v2.1 and v2.2 at a glance

v1 is commit `20616f2`, v2 is `3a910b7`, v2.1 is the `v2.1` branch (`d321800`), v2.2 is the `v2.2`
branch (`98e1014`). The v1 to v2.1 numbers were re-measured on a clean checkout of each; the
v2.2 numbers come from [docs/v2.2/RESULTS.md](docs/v2.2/RESULTS.md) and the layout runs above,
and rows marked "not re-measured" have not been run on v2.2 yet. The full table, with the
evidence type and method for every row, is [docs/GENERATIONS.md](docs/GENERATIONS.md); the
v2.1 step-by-step numbers are in [docs/v2.1/RESULTS.md](docs/v2.1/RESULTS.md).

| | v1 | v2 | v2.1 | v2.2 |
|---|---|---|---|---|
| ISA | RV32IM + Zicsr + Zifencei | RV32IM + Zba + Zbb + Zicsr + Zifencei | same as v2 | v2 + 37 packed-SIMD instructions (P draft 020), M + U mode, PMP |
| CoreMark/MHz (each version's own build) | 2.713 | 3.218 | **3.390** | 3.367 (registered crossbar grant) |
| CoreMark/MHz (same binary on all three) | 2.965 | 3.145 | **3.294** | not re-measured |
| CoreMark/MHz (same plain `-O2` binary) | 2.713 | 2.714 | **2.902** | not re-measured |
| Dhrystone DMIPS/MHz (`-O2 -fno-inline`) | 0.855 | 0.889 | **0.940** | **0.940** |
| CPI, CoreMark (own build) | 1.176 | 1.169 | **1.110** | 1.117 |
| Branch mispredicts, Dhrystone | 23.8 % | 6.3 % | **2.5 %** | not re-measured |
| Core Fmax after layout, tt / ss (register to register) | 87.1 / 46 MHz | not routed | **89.9 / 47.2 MHz** | 77.2 / 40.6 MHz |
| Core std-cell area after layout | 0.536 mm² | not routed | **0.502 mm²** | 0.724 mm² |
| Core area, Sky130 HD synthesis | 236 523 µm² | 213 920 µm² | 212 453 µm² | not re-measured |
| Whole SoC on Artix-7, logic LUTs / flip-flops | 6 982 / 3 399 | 13 916 / 8 338 | **11 344 / 5 030** | not re-measured (Vivado board build: 16 837 / 5 924) |
| Clock gates / core clock-pin energy | 0 / 203 µW/MHz | 86 / 41 µW/MHz | 86 / not re-measured | not re-measured |
| Bus | AXI4-Lite, 2 masters | AXI4 bursts, 4 masters, critical-word-first refill | same as v2 | same as v2, registered crossbar grant |
| Added blocks | | I²C, 4-ch PWM, windowed watchdog, 2-ch DMA, 8 KB scratchpad, JTAG debug | none (audit release) | CLIC, PMU (sleep / stop), PMP, packed-SIMD unit |
| FIR on the accelerator vs software, best path | 7.8× | 32.5× | 30.2× (faster software baseline) | accelerator unchanged; Q15 FIR on SIMD alone 4.0× |
| riscv-tests, RTL vs ISS trace match | 50/50 | 71/71 | 72/72 | **159/159** (M and U mode, rv32mi, directed) |
| Line coverage / toggle coverage (raw) | 97.9 % / 91.0 % | 90.7 % / 81.6 % | **98.1 %** / 90.1 % | not re-measured |

v2 Artix-7 numbers use the same fixed script as v2.1 (`syn/soc_xc7.sh`). v1's Fmax here is the
register-to-register figure, the same measure as v2.1; v1's headline 84.8 MHz counted every path.

![What each version added or changed](docs/figures/v2.1/changes.svg)

**What v2.1 is.** v2 added features; v2.1 added none. Each change was picked from a profile or a
measurement of v2's weak spots, and each one is measured on its own:

| v2 weak spot | v2.1 change | Diagram |
|---|---|---|
| 66 % of load-use stalls were a load followed by a branch on the loaded value | the branch goes on and is resolved one stage later, in MEM | [core_pipeline.svg](docs/figures/v2.1/core_pipeline.svg) |
| deepest logic path: a single-cycle 33 × 33 multiplier in EX (67 levels) | Booth + carry-save tree in EX, final add in MEM; MUL's low word still forwarded | [mul_split.svg](docs/figures/v2.1/mul_split.svg) |
| 58 % of mispredicts were branches that missed the BTB | ID redirects them to `pc + imm` when the BHT says taken | [bpred.svg](docs/figures/v2.1/bpred.svg) |
| FPGA size doubled: register file and predictor no longer in LUT-RAM | the FPGA build writes them as arrays | [fpga_lutram.md](docs/v2.1/fpga_lutram.md) |
| coverage fell to 90.7 % line: the JTAG test never ran with coverage | JTAG test on the coverage build, new checks; found 2 debug-module spec bugs | [coverage.md](docs/v2.1/coverage.md) |

How to read the CoreMark numbers: from v1's build to v2's (+18.6 %), the compiler flags give
+9.3 %, the v2 hardware +6.1 % and the Zba/Zbb instructions +2.3 %. On a plain `-O2` binary
v2's hardware was no faster than v1; v2.1 is the first version that is faster on the same
`-O2` binary (+6.9 %), mainly from the late branches.

Where v2.1 is still weak, stated plainly: toggle coverage (90.1 % raw, 97.8 % with documented
exclusions) is still below v1's 91.0 / 99.1 %. The layout gain is smaller than the pre-route
estimate (+3 % Fmax against −14 % critical path after global route), because routed wires and
the lower placement density lengthen the paths. Counting every path, the worst typical-corner
path of the core is debug port to debug port (81.6 MHz), which exists only when the core is timed
on its own; inside the SoC those ports end in debug-module flops.

The v2.1 FPGA board runs are [above](#runs-on-real-hardware): 212 CoreMark at 62.5 MHz with Vivado,
113 at 33.3 MHz with the open-source flow, the same cycle count as the RTL simulation (v2.2: 240
at 71.4 MHz). It has not been made in silicon.

The layout at the top of this page is the v2.2 core, routed with LibreLane 3.0.17 at a 10 ns
target: DRC 0, LVS clean, antenna 0 ([v2.2 core after layout](#v22-the-real-mcu-release)).
The v2.1 core layout (same flow and target, utilisation 30 %) is in
[docs/figures/layout/](docs/figures/layout/).

## Virtual dev board

[oniondas.github.io/Onion-SOC/board](https://oniondas.github.io/Onion-SOC/board/) clocks the
Verilator model of the full SoC cycle by cycle in the browser. The board has LEDs, a 7-segment
display, switches and buttons, a UART shell, a real-time FIR on the accelerator feeding an SPI DAC,
a PWM RGB LED, an I²C EEPROM and the watchdog. Switch between the chip versions, then press
**Show chip live**: the block diagrams are driven by the RTL's own signals and show every AXI
handshake on the crossbar, the instruction in each pipeline stage, forwarding and stalls, and the
state of every state machine, cycle by cycle. Tap any block for its live registers.
Source in [web/](web/), built by `web/build.sh`.

## Architecture

![v2.1 core pipeline](docs/figures/v2.1/core_pipeline.svg)

**Core** (`rtl/core/`, [core.md](docs/modules/core.md)). Five stages, IF ID EX MEM WB, with full
forwarding and a load-use interlock. Branches resolve in EX with a 3-cycle mispredict penalty (registered redirect);
a 256-entry 2-bit BHT and a 32-entry BTB predict in IF, so most taken branches cost nothing, and
a 4-entry return-address stack plus an ID-stage redirect handle calls, returns and `jal`.
The multiplier is split across EX (Booth radix-4, carry-save tree) and MEM (final add); a branch
fed by the load just ahead of it is resolved in MEM instead of stalling. The divider is separate
(34 cycles). Machine and user mode with an 8-entry PMP and precise traps (PMP and misaligned
load/store traps are taken in MEM), packed SIMD through the multiplier's MEM-stage adder, `wfi`
sleep, and a RISC-V debug 0.13.2 run-control and register port.
86 clock gates replace about 4 300 per-flop enable muxes.

**Memory system.** 4 KB direct-mapped I-cache with critical-word-first burst refill, 4 KB
write-back D-cache, 4 KB boot ROM, 64 KB SRAM, 8 KB uncached scratchpad. Cacheability depends
only on `addr[31:29]`, so the cache control path is a 3-bit compare.

**Interconnect** (`rtl/bus/`, [interconnect.md](docs/modules/interconnect.md)). A shared-path
AXI4 interconnect with bursts, an address decoder and a round-robin arbiter for four masters
(D-cache, I-cache, DMA, debug system bus) and 16 slaves.

**Peripherals and accelerator** (`rtl/periph/`, `rtl/accel/`).

| Address | Block | Notes |
|---|---|---|
| `0x0000_0000` | Boot ROM, 4 KB | jumps to SRAM, or loads firmware over UART (picked by a GPIO pin) |
| `0x1000_0000` | SRAM, 64 KB | cached |
| `0x2000_0000` | UART | 16-entry FIFOs, programmable baud |
| `0x2000_1000` | GPIO | 32 pins, edge interrupts, set/clear |
| `0x2000_2000` | Timer | CLINT-style `mtime`/`mtimecmp`, software interrupt |
| `0x2000_3000` | SPI master | modes 0 to 3 |
| `0x2000_4000` | Interrupt controller | enable and pending per source, fixed priority |
| `0x2000_5000` | MAC accelerator | 4-lane fixed-point FIR, dot product, 1-D convolution; done interrupt |
| `0x2000_6000` | I²C master | |
| `0x2000_7000` | PWM | 4 channels |
| `0x2000_8000` | Watchdog | windowed |
| `0x2000_9000` | DMA | 2 channels, AXI4 bursts |
| `0x2000_A000` | PMU | sleep / stop control, clock enables, sleep and stop counters (v2.2) |
| `0x2002_0000` | CLIC, 8 KB | per-interrupt pending, enable, attributes, level/priority (v2.2) |
| `0x2001_0000` | Scratchpad, 8 KB | uncached, shared by CPU, DMA and accelerator |

The full register-level map is in [memory_map.md](docs/spec/memory_map.md) (v1) and the
per-block v2 documents. Block diagrams, every state machine and timing diagrams are in
[docs/figures/](docs/figures/README.md).

## Verification

Each block has a Python reference model in `model/`. The core's reference is an instruction-set
simulator (`model/iss.py`).

- **Unit tests:** 26 cocotb suites run each block's RTL against its model
  (`tb/cocotb/`, results in `tb/cocotb/logs/`).
- **ISA compliance:** 159 tests: riscv-tests (rv32ui, rv32um, Zba, Zbb) in M mode and again in U
  mode, the rv32mi machine-mode suite, and directed tests (late branch, CSRs, PMP, SIMD), run on the full SoC, on both the ASIC and the FPGA build; every retired instruction (PC, register
  write, CSR reads, traps) is compared with the ISS.
- **System tests:** the demo, UART boot, v2 peripherals with all four DMA/FIR variants,
  JTAG debug through stock OpenOCD and GDB (47 checks), the v2.2 CLIC, PMU and SIMD tests,
  CoreMark and Dhrystone.
- **Coverage:** Verilator line and toggle coverage merged over all runs, the JTAG test included:
  98.1 % line + branch, 90.1 % raw toggle (97.8 % with documented exclusions), measured on v2.1;
  not yet re-measured for v2.2. What is still not
  covered, and why: [coverage.md](docs/v2.1/coverage.md). Plan and method:
  [verification.md](docs/spec/verification.md).

## Demo

`scripts/demo.sh` needs Verilator 5, `riscv64-unknown-elf-gcc` and Python 3. It builds the
firmware and the Verilator model, runs the SoC and writes `build/demo/onion_demo.fst`. Everything
below is printed by the chip's own UART; the testbench decodes the `uart_tx_o` pin.

| Console line | What it shows |
|---|---|
| `misa=40001100 (RV32IM)` | the core boots, runs C from SRAM and reads its CSRs |
| `software : 52802 cycles`, `accel : 7140 cycles`, `speed-up : 7.39x` | the accelerator runs the FIR, checked bit-exact against software |
| `[PASS] 3 machine-timer interrupts`, `accelerator-done external interrupt`, `software interrupt` | timer, interrupt controller and trap handling |
| `[PASS] 8 bytes echoed` | SPI master, MOSI looped back to MISO |
| `out=00c0ffee in=c0ffee00` and the LED chaser | GPIO outputs and inputs |
| `DEMO PASSED`, `[tb] EXIT code=0` | every check passed |

Open the waveform with the prepared signal groups:
`gtkwave build/demo/onion_demo.fst tb/verilator/demo.gtkw`.

![GTKWave, whole demo run](docs/figures/demo/gtkwave_full.png)

## Repository map

```
rtl/core/         CPU core: pipeline, decoder, ALU, bit-manipulation unit, multiplier, divider,
                  CSRs, branch predictor, register file, clock gates
rtl/cache/        I-cache, D-cache
rtl/bus/          AXI4 interconnect, AXI to register bridge
rtl/mem/          boot ROM, SRAM, dual-port RAM
rtl/periph/       UART, GPIO, timer, SPI, I²C, PWM, watchdog, DMA, interrupt controller, CLIC, PMU
rtl/accel/        MAC / convolution accelerator
rtl/debug/        JTAG DTM and RISC-V debug module
rtl/top/          soc_top; rtl/files.f is the file list
model/            Python golden models and the ISS; model/tinyml/ trains and quantises the MNIST CNN
tb/cocotb/        unit tests, RTL against the models
tb/verilator/     full-SoC testbench
sw/               boot ROM, crt0 and runtime, riscv-tests environment, CoreMark and
                  Dhrystone ports, demo and test firmware, sw/tinyml/ int8 CNN kernels
scripts/          regressions, trace compare, coverage, power estimate, demo
syn/              Yosys flows (Artix-7, Sky130), area reports
syn/openlane/     Sky130 RTL-to-GDSII flow for the core, and its results
syn/constraints/  SDC timing constraints
web/              virtual dev board source (Verilator to WebAssembly)
docs/spec/        architecture, memory map and verification plan
docs/modules/     one document per block: purpose, maths, trade-offs, timing
docs/v2/          one document per v2 change, and step-by-step results
docs/v2.1/        one document per v2.1 change, and step-by-step results
docs/v2.2/        one document per v2.2 feature, and the results page
docs/report/      design and verification report, PDF build
docs/figures/     diagrams, generated from source
docs/board/       the hosted board (GitHub Pages)
```

## Building

Requirements: Verilator 5.0 or newer, Python 3 with cocotb 1.9, `riscv64-unknown-elf-gcc`, and
`yowasp-yosys` or Yosys for synthesis.

```sh
scripts/fetch_third_party.sh            # riscv-tests and CoreMark at pinned commits
make -C sw/bootrom && make -C sw/tests && make -C sw/demo
make -C sw/bench/coremark && make -C sw/bench/dhrystone
make -C sw/clictest && make -C sw/pmutest && make -C sw/simdbench && make -C sw/tinyml quick   # v2.2 system tests
make -C tb/verilator

python3 scripts/run_isa_tests.py        # 159 tests, trace-compared against the ISS
python3 scripts/run_system_tests.py     # demo, peripherals, JTAG debug, CoreMark, Dhrystone
(cd tb/cocotb && python3 run_all.py)    # unit tests

sh syn/area_sky130.sh                   # core area, Sky130 HD
```

The OpenLane flow is in [syn/openlane/](syn/openlane/README.md). The report builds to a single
PDF with `node docs/report/make_pdf.js`.

## License

Apache-2.0, see [LICENSE](LICENSE). riscv-tests and CoreMark are downloaded by script and keep
their own licenses.
