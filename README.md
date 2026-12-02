# OnionSoC

<table>
  <tr>
    <td width="50%"><img src="docs/figures/layout/core_v21_layout_full.jpg" alt="OnionSoC v2.1 core after place-and-route on Sky130"></td>
    <td width="50%"><img src="docs/figures/layout/core_v21_layout_zoom.jpg" alt="Close-up of the routed standard cells and metal layers"></td>
  </tr>
  <tr>
    <td align="center">v2.1 core after place-and-route, Sky130 HD, 1007 × 1018 µm, 238 205 cells</td>
    <td align="center">v2.1 core, 20 × 20 µm at the die centre: cells, local interconnect, met1–met3</td>
  </tr>
</table>

<p align="center"><sub>DRC 0, LVS clean, antenna 0. The v1 layout images are kept in
<a href="docs/figures/layout/">docs/figures/layout/</a> (<code>core_layout_*.jpg</code>); both are rendered by
<code>render_layout.py</code> in that folder.</sub></p>

A RISC-V system-on-chip designed from scratch in SystemVerilog: a five-stage RV32IM + Zba/Zbb
core with branch prediction, caches and clock gating, a self-written AXI4 interconnect, DMA,
RISC-V JTAG debug, nine peripherals and a fixed-point MAC accelerator, taken from a Python golden
model through cocotb verification to a routed Sky130 layout of the core.

Every RTL line is hand-written. Every block followed the same flow: Python reference model first,
then RTL, then a cocotb test that checks the RTL against the model.

- **Run it in your browser:** the [OnionSoC virtual dev board](https://oniondas.github.io/Onion-SOC/board/)
  runs the actual RTL, compiled with Verilator to WebAssembly.
- **Run it locally:** `scripts/demo.sh` builds the firmware and the simulator, boots the SoC and
  writes a waveform ([details](#demo)).
- **Read the design:** [design and verification report](docs/report/REPORT.md), one
  [document per block](docs/modules/), one [document per v2 change](docs/v2/).

![OnionSoC v2 top-level block diagram](docs/figures/soc_top.svg)

## v1 and v2 at a glance

v1 is commit `20616f2`; v2 is `main`. Every number was re-measured on a clean checkout of each.
The full table, with the evidence type and method for every row, is
[docs/GENERATIONS.md](docs/GENERATIONS.md).

| | v1 | v2 |
|---|---|---|
| ISA | RV32IM + Zicsr + Zifencei | RV32IM + Zba + Zbb + Zicsr + Zifencei |
| CoreMark/MHz (each version's own build) | 2.713 | 3.218 |
| CoreMark/MHz (same binary on both) | 2.965 | 3.145 (+6.1 %) |
| Dhrystone DMIPS/MHz (`-O2 -fno-inline`) | 0.855 | 0.889 |
| Branch mispredicts, Dhrystone | 23.8 % | 6.3 % |
| Bus | AXI4-Lite, 2 masters | AXI4 bursts, 4 masters, critical-word-first refill |
| Added blocks | | I²C, 4-ch PWM, windowed watchdog, 2-ch DMA, 8 KB scratchpad, JTAG debug |
| FIR on the accelerator vs software | 7.8× | 32.5× (DMA, data in scratchpad) |
| Core area, Sky130 HD synthesis | 236 523 µm² | 213 920 µm² (−9.6 %) |
| Clock gates / core clock-pin energy | 0 / 203 µW/MHz | 86 / 41 µW/MHz |
| Core Fmax after layout, tt / ss (v2.1) | 84.8 / 46 MHz | v2.1: 89.9 / 47.2 MHz register-to-register |
| riscv-tests, RTL vs ISS trace match | 50/50 | 71/71 |

How to read the CoreMark gain: of the +18.6 % from v1's build to v2's, the compiler flags give
+9.3 %, the v2 hardware +6.1 % and the Zba/Zbb instructions +2.3 %. On a plain `-O2` binary
the v2 hardware is no faster than v1, because the pipelined multiplier trades the old multiply
stall for a use stall that only instruction scheduling hides. The v2 core is still in
place-and-route, so its Fmax row stays empty until that run finishes.

Nothing has run on an FPGA or on silicon yet. Results are cycle-accurate RTL simulation,
synthesis, and post-route static timing.

The layout at the top of this page is the v2.1 core, routed with LibreLane 3.0.17 at a 10 ns
target: 89.9 MHz register-to-register at the typical corner and 47.2 MHz at the slow corner
(v1, same measure: 87.1 and 46 MHz), DRC 0, LVS clean, antenna 0. Counting every path, the
worst tt path is a debug-port to debug-port path that only exists when the core is timed on
its own (81.6 MHz). v2.1 is the audit release of v2: CoreMark/MHz 3.218 → 3.390, Dhrystone
0.889 → 0.940, Artix-7 LUTs −18 %, line coverage 98.1 %
([docs/v2.1/RESULTS.md](docs/v2.1/RESULTS.md), [docs/GENERATIONS.md](docs/GENERATIONS.md)).

| v2.1 change | Diagram |
|---|---|
| Load-fed branches resolved one stage later, in MEM (66 % of load-use stalls were load → branch) | [core_pipeline.svg](docs/figures/core_pipeline.svg) |
| Multiplier split: Booth + carry-save tree in EX, final add in MEM; MUL low word forwarded | [mul_split.svg](docs/figures/mul_split.svg) |
| BTB-missed branches redirected from ID when the BHT says taken | [bpred.svg](docs/figures/bpred.svg) |

## Virtual dev board

[oniondas.github.io/Onion-SOC/board](https://oniondas.github.io/Onion-SOC/board/) clocks the
Verilator model of the full SoC cycle by cycle in the browser. The board has LEDs, a 7-segment
display, switches and buttons, a UART shell, a real-time FIR on the accelerator feeding an SPI DAC,
a PWM RGB LED, an I²C EEPROM and the watchdog. Switch between the v1 and v2 chips, then press
**Show chip live**: the block diagrams are driven by the RTL's own signals and show every AXI
handshake on the crossbar, the instruction in each pipeline stage, forwarding and stalls, and the
state of every state machine, cycle by cycle. Tap any block for its live registers.
Source in [web/](web/), built by `web/build.sh`.

## Architecture

**Core** (`rtl/core/`, [core.md](docs/modules/core.md)). Five stages, IF ID EX MEM WB, with full
forwarding and a load-use interlock. Branches resolve in EX with a 3-cycle mispredict penalty (registered redirect);
a 256-entry 2-bit BHT and a 32-entry BTB predict in IF, so most taken branches cost nothing, and
a 4-entry return-address stack plus an ID-stage redirect handle calls, returns and `jal`.
The multiplier is split across EX (Booth radix-4, carry-save tree) and MEM (final add); a branch
fed by the load just ahead of it is resolved in MEM instead of stalling. The divider is separate
(34 cycles). Machine mode
with precise traps, `wfi` sleep, and a RISC-V debug 0.13.2 run-control and register port.
86 clock gates replace about 4 300 per-flop enable muxes.

**Memory system.** 4 KB direct-mapped I-cache with critical-word-first burst refill, 4 KB
write-back D-cache, 4 KB boot ROM, 64 KB SRAM, 8 KB uncached scratchpad. Cacheability depends
only on `addr[31:29]`, so the cache control path is a 3-bit compare.

**Interconnect** (`rtl/bus/`, [interconnect.md](docs/modules/interconnect.md)). A shared-path
AXI4 interconnect with bursts, an address decoder and a round-robin arbiter for four masters
(D-cache, I-cache, DMA, debug system bus) and 14 slaves.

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
| `0x2001_0000` | Scratchpad, 8 KB | uncached, shared by CPU, DMA and accelerator |

The full register-level map is in [memory_map.md](docs/spec/memory_map.md) (v1) and the
per-block v2 documents. Block diagrams, every state machine and timing diagrams are in
[docs/figures/](docs/figures/README.md).

## Verification

Each block has a Python reference model in `model/`. The core's reference is an instruction-set
simulator (`model/iss.py`).

- **Unit tests:** 22 cocotb suites run each block's RTL against its model
  (`tb/cocotb/`, results in `tb/cocotb/logs/`).
- **ISA compliance:** 71 riscv-tests (rv32ui, rv32um, Zba, Zbb) run on the full SoC; every retired
  instruction (PC, register write, CSR reads, traps) is compared with the ISS.
- **System tests:** the demo, UART boot, v2 peripherals with all four DMA/FIR variants,
  JTAG debug through stock OpenOCD and GDB, CoreMark and Dhrystone.
- **Coverage:** Verilator line and toggle coverage merged over all runs: 90.7 % line,
  81.6 % raw toggle. The JTAG test runs on a separate model without coverage, so the debug module's
  figure is a known gap. Plan and method: [verification.md](docs/spec/verification.md).

## Demo

`scripts/demo.sh` needs Verilator 5, `riscv64-unknown-elf-gcc` and Python 3. It builds the
firmware and the Verilator model, runs the SoC and writes `build/demo/onion_demo.fst`. Everything
below is printed by the chip's own UART; the testbench decodes the `uart_tx_o` pin.

| Console line | What it shows |
|---|---|
| `misa=40001100 (RV32IM)` | the core boots, runs C from SRAM and reads its CSRs |
| `software : 56432 cycles`, `accel : 7189 cycles`, `speed-up : 7.84x` | the accelerator runs the FIR, checked bit-exact against software |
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
rtl/periph/       UART, GPIO, timer, SPI, I²C, PWM, watchdog, DMA, interrupt controller
rtl/accel/        MAC / convolution accelerator
rtl/debug/        JTAG DTM and RISC-V debug module
rtl/top/          soc_top; rtl/files.f is the file list
model/            Python golden models and the ISS
tb/cocotb/        unit tests, RTL against the models
tb/verilator/     full-SoC testbench
sw/               boot ROM, crt0 and runtime, riscv-tests environment, CoreMark and
                  Dhrystone ports, demo and test firmware
scripts/          regressions, trace compare, coverage, power estimate, demo
syn/              Yosys flows (Artix-7, Sky130), area reports
syn/openlane/     Sky130 RTL-to-GDSII flow for the core, and its results
syn/constraints/  SDC timing constraints
web/              virtual dev board source (Verilator to WebAssembly)
docs/spec/        architecture, memory map and verification plan
docs/modules/     one document per block: purpose, maths, trade-offs, timing
docs/v2/          one document per v2 change, and step-by-step results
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
make -C tb/verilator

python3 scripts/run_isa_tests.py        # 71 riscv-tests, trace-compared against the ISS
python3 scripts/run_system_tests.py     # demo, peripherals, JTAG debug, CoreMark, Dhrystone
(cd tb/cocotb && python3 run_all.py)    # unit tests

sh syn/area_sky130.sh                   # core area, Sky130 HD
```

The OpenLane flow is in [syn/openlane/](syn/openlane/README.md). The report builds to a single
PDF with `node docs/report/make_pdf.js`.

## License

Apache-2.0, see [LICENSE](LICENSE). riscv-tests and CoreMark are downloaded by script and keep
their own licenses.
