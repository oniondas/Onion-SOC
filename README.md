# OnionSoC

A RISC-V system-on-chip written from scratch in SystemVerilog: an RV32IM 5-stage pipelined core
with branch prediction and caches, a self-written AXI4-Lite interconnect, peripherals, a
fixed-point MAC/convolution accelerator, bare-metal firmware, and a Python golden-model
verification flow.

| | |
|---|---|
| Core | RV32IM + Zicsr + Zifencei, machine mode, 5 stages, full forwarding, 2-bit BHT (256) + BTB (32) |
| Memory | 4 KB I-cache, 4 KB write-back D-cache (direct-mapped), 64 KB SRAM, 4 KB boot ROM with UART loader |
| Bus | AXI4-Lite, 2 masters × 9 slaves, round-robin, DECERR default slave |
| Peripherals | UART (FIFOs), GPIO (edge IRQ), CLINT timer, SPI master (modes 0–3), interrupt controller |
| Accelerator | 4-lane Q1.15 MAC: dot product and FIR/1-D convolution, 40-bit accumulation, round/saturate/ReLU |
| Performance | **2.71 CoreMark/MHz** (CPI 1.18), **0.855 DMIPS/MHz** (CPI 1.23) |
| Verification | riscv-tests rv32ui/um **49/49** in lockstep with the ISS, 15 cocotb unit-test files, CoreMark CRCs; coverage 97.9 % line, 91.2 % toggle |
| Area | ≈ 7.0 k LUTs, 3.3 k FF, 20.5 RAMB36, 8 DSP48 on Artix-7 (Yosys) |
| Silicon (Sky130) | core RTL → GDSII with OpenLane 2: **84.8 MHz post-route (tt)**, 0.90 mm² die, **DRC 0, LVS clean** ([layout](docs/figures/layout/core_layout_full.jpg)) |

![OnionSoC top-level block diagram](docs/figures/soc_top.svg)

**Start here:** [docs/report/REPORT.md](docs/report/REPORT.md), the full design and verification
report (as one PDF with every module document and figure inline: `node docs/report/make_pdf.js`): results, coverage, post-route timing and layout, comparison with PicoRV32/Ibex, limitations, roadmap.

## Layout

```
docs/spec/        architecture.md, memory_map.md (written first)
docs/modules/     one document per block: what/why, maths, trade-offs, timing diagrams
docs/report/      REPORT.md
docs/figures/     block diagrams, state machines, timing diagrams (SVG, generated from source)
rtl/              SystemVerilog (core/ cache/ bus/ mem/ periph/ accel/ top/), files.f, lint.vlt
model/            Python golden models: ISS, ALU/MDU, caches, branch predictor, accelerator, UART
tb/cocotb/        unit tests (RTL vs model)      tb/verilator/  SoC testbench (C++)
sw/               boot ROM, crt0 + linker script + lib, riscv-tests env, CoreMark/Dhrystone ports, demo
scripts/          ISA/system regressions, trace compare, coverage merge, elf2hex
syn/              Yosys scripts (generic, Artix-7 + STA, Sky130), reports/, openlane/ (Sky130 RTL-to-GDSII of the core + results)
constraints/      soc.sdc
```

## Quick start

Requirements: Verilator ≥ 5.0, Python 3 with cocotb 1.9, `riscv64-unknown-elf-gcc`, and
optionally `yowasp-yosys` for synthesis.

```
scripts/fetch_third_party.sh          # riscv-tests + CoreMark (pinned commits, not committed)
make -C sw/bootrom && make -C sw/tests && make -C sw/demo
make -C sw/bench/coremark && make -C sw/bench/dhrystone
make -C tb/verilator
python3 scripts/run_isa_tests.py      # 49 riscv-tests + CSR test, trace-compared against the ISS
python3 scripts/run_system_tests.py   # demo, UART boot, CoreMark, Dhrystone
(cd tb/cocotb && python3 run_all.py)  # unit tests
```
Run the demo directly: `tb/verilator/obj_dir/Vsoc_top +sram=sw/demo/build/demo.hex +uart_div=4 +leds`.

## See it working yourself (no FPGA needed)

One command builds the firmware and the Verilator model, runs the SoC and writes a waveform:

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
CSR reads, traps) with the Python ISS for 49 riscv-tests plus the CSR test.

## License

Apache-2.0, see [LICENSE](LICENSE). Third-party test content (riscv-tests, CoreMark) is
downloaded by script and keeps its own licenses.
