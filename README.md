# OnionSoC

A RISC-V system-on-chip written from scratch in SystemVerilog: an RV32IM + Zba/Zbb five-stage
pipelined core with branch prediction, caches and clock gating, a self-written AXI4 burst
interconnect, DMA, JTAG debug, eight peripherals, a fixed-point MAC/convolution accelerator,
bare-metal firmware and a Python golden-model verification flow. Every RTL line is hand-written;
every block was built as Python model → RTL → cocotb test against the model.

**Try it in the browser:** [OnionSoC virtual dev board](https://oniondas.github.io/Onion-SOC/board/)
runs the real RTL (Verilator → WebAssembly) cycle by cycle: LEDs, 7-segment display, switches,
a UART shell, a real-time FIR on the accelerator into an SPI DAC, a PWM RGB LED, an I²C EEPROM
and the watchdog. Pick the v1.0 or v2.1 chip; **Show chip live** opens one figure of the whole chip, driven
by the RTL's own signals: every AXI handshake on the crossbar, the instruction in each pipeline
stage, forwarding and stalls, and the state of every state machine, cycle by cycle. Tap a block
for its live registers. Built by `web/build.sh`.

**One-command demo** (Verilator, `riscv64-unknown-elf-gcc`, Python 3):

```
scripts/demo.sh
```

![OnionSoC v2 top-level block diagram](docs/figures/soc_top.svg)

## v1 → v2

| | v1 (tag `v1.0`) | v2 (`main`) |
|---|---|---|
| ISA | RV32IM + Zicsr + Zifencei | RV32IM **+ Zba + Zbb** + Zicsr + Zifencei |
| CoreMark/MHz | 2.711 | **3.218** (+18.7 %) |
| Dhrystone DMIPS/MHz (strict `-O2 -fno-inline`) | 0.855 | **0.889** |
| Dhrystone branch mispredicts | 23.8 % | **6.3 %** (return-address stack) |
| Branch prediction | BHT 256 × 2 b + BTB 32 | + **RAS (4)**, ID-stage redirect for JAL / returns |
| Multiply | 2-cycle MDU | **pipelined** across EX/MEM, divider separate |
| Bus | AXI4-Lite, 2 masters × 9 slaves | **AXI4 bursts**, 4 masters × 14 slaves, critical-word-first I-cache refill |
| Peripherals | UART, GPIO, timer, SPI, INTC | + **I²C, 4-ch PWM, windowed watchdog, 2-ch DMA, 8 KB scratchpad** |
| Debug | none | **RISC-V debug 0.13.2 + JTAG**: OpenOCD and GDB work (halt, step, breakpoints, memory) |
| Clock gating | none | **86 clock gates** + WFI sleep: core clock-pin energy 39 µW/MHz (v1 203) |
| Core area (Sky130 HD, synthesis) | 237 461 µm² | **213 920 µm²** (−10 %), including debug |
| FIR on the accelerator, end to end | 7.8× software | **32.5×** (DMA + scratchpad + packed view) |
| riscv-tests in ISS lockstep | 49/49 (+ CSR) | **71/71** (+21 Zba/Zbb) |
| Post-route (OpenLane 2, Sky130) | core 84.8 MHz tt, DRC 0, LVS clean | runs in progress |

Every v2 step is measured on its own commit: [docs/v2/RESULTS.md](docs/v2/RESULTS.md), with one
document per change in [docs/v2/](docs/v2/).

![Core layout on Sky130 (v1 core, OpenLane 2)](docs/figures/layout/core_layout_full.jpg)

*v1 core after place-and-route on Sky130 (941 × 952 µm, 84.8 MHz post-route at tt, DRC 0, LVS clean).*

**Start here:** [docs/report/REPORT.md](docs/report/REPORT.md), the design and verification report.
As one PDF with every module document, every v2 document and every figure inline:
`node docs/report/make_pdf.js`. All figures in one PDF: `make -C docs/figures pdf`.

## Layout

```
docs/spec/        architecture.md, memory_map.md (written first)
docs/modules/     one document per block: what/why, maths, trade-offs, timing diagrams
docs/report/      REPORT.md (v1 report) and the PDF build
docs/v2/          one document per v2 change, RESULTS.md
docs/figures/     block diagrams, state machines, timing diagrams (SVG, generated from source)
rtl/core/         the CPU core on its own: pipeline, decoder, ALU, BMU, MUL, divider, CSR, predictor, clock gates
rtl/              rest of the SoC (cache/ bus/ mem/ periph/ accel/ debug/ top/), files.f, lint.vlt
model/            Python golden models: ISS, ALU/MDU, caches, branch predictor, accelerator, UART
tb/cocotb/        unit tests (RTL vs model)      tb/verilator/  SoC testbench (C++)
sw/               boot ROM, crt0 + linker script + lib, riscv-tests env, CoreMark/Dhrystone ports, demo
scripts/          ISA/system regressions, trace compare, coverage merge, elf2hex
syn/              Yosys scripts (generic, Artix-7 + STA, Sky130), reports/, openlane/ (Sky130 RTL-to-GDSII of the core + results)
constraints/      soc.sdc
web/              browser virtual dev board (Verilator → WebAssembly), firmware for it
```

## Quick start

Requirements: Verilator ≥ 5.0, Python 3 with cocotb 1.9, `riscv64-unknown-elf-gcc`, and
optionally `yowasp-yosys` for synthesis.

```
scripts/fetch_third_party.sh          # riscv-tests + CoreMark (pinned commits, not committed)
make -C sw/bootrom && make -C sw/tests && make -C sw/demo
make -C sw/bench/coremark && make -C sw/bench/dhrystone
make -C tb/verilator
python3 scripts/run_isa_tests.py      # 71 riscv-tests (rv32ui/um + Zba/Zbb), trace-compared against the ISS
python3 scripts/run_system_tests.py   # demo, UART boot, CoreMark, Dhrystone
(cd tb/cocotb && python3 run_all.py)  # unit tests
```
Run the demo directly: `tb/verilator/obj_dir/Vsoc_top +sram=sw/demo/build/demo.hex +uart_div=4 +leds`.

## See it working yourself (no FPGA needed)

`scripts/demo.sh` builds the firmware and the Verilator model, runs the SoC and writes a waveform:

```
scripts/demo.sh                 # add SCREENSHOT=1 to also render GTKWave screenshots
```

What to look for in the console. All of it is printed by the chip's own UART: the testbench decodes
the `uart_tx_o` pin.

| You see | It proves |
|---|---|
| `misa=40001100 (RV32IM)` | the core boots, runs C code from SRAM, and reads its CSRs |
| `software : 56432 cycles` / `accel : 7189 cycles` / `speed-up : 7.84x end-to-end, 58x engine-only` | the MAC accelerator works, and the FIR output is checked bit-exact against the software result |
| `[PASS] 3 machine-timer interrupts`, `accelerator-done external interrupt`, `software interrupt` | timer, interrupt controller and trap handling |
| `[PASS] 8 bytes echoed` | SPI master (MOSI looped back to MISO on the virtual board) |
| `out=00c0ffee in=c0ffee00` and the LED chaser `○○○●○○○○` | GPIO outputs and inputs (the board model rotates outputs by 8 back into the inputs) |
| `DEMO PASSED` and `[tb] EXIT code=0` | every check above passed |

The waveform `build/demo/onion_demo.fst` holds every signal in the SoC (1 cycle = 10 ns). Open it
with the prepared view, which groups core, caches, accelerator, interrupts and pins:

```
gtkwave build/demo/onion_demo.fst tb/verilator/demo.gtkw      # or: surfer build/demo/onion_demo.fst
```

The whole demo run (1.3 ms). The accelerator jobs show as `busy_q` pulses, the interrupts fire
in sequence, and UART, SPI and GPIO activity appears at the bottom:
![GTKWave, whole demo](docs/figures/demo/gtkwave_full.png)

Zoomed in on the FIR job: `busy_q` is high for 9.66 µs and `cycles_q` ends at 966, the
engine-only cycle count printed on the console:
![GTKWave, accelerator FIR job](docs/figures/demo/gtkwave_accel.png)

To check the CPU against the reference model instruction by instruction, run
`python3 scripts/run_isa_tests.py`. It compares every retired instruction (PC, register write,
CSR reads, traps) with the Python ISS for every riscv-test.

## License

Apache-2.0, see [LICENSE](LICENSE). Third-party test content (riscv-tests, CoreMark) is
downloaded by script and keeps its own licenses.
