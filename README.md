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
| Verification | riscv-tests rv32ui/um **49/49** in lockstep with the ISS, 15 cocotb unit-test files, CoreMark CRCs |
| Area | ≈ 7.0 k LUTs, 3.3 k FF, 20.5 RAMB36, 8 DSP48 on Artix-7 (Yosys) |

![OnionSoC top-level block diagram](docs/figures/soc_top.svg)

**Start here:** [docs/report/REPORT.md](docs/report/REPORT.md), the full design and verification
report: results, coverage, timing status, comparison with PicoRV32/Ibex, limitations, roadmap.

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
syn/              Yosys scripts (generic, Artix-7 + STA, Sky130), reports/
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
Run the demo directly: `tb/verilator/obj_dir/Vsoc_top +sram=sw/demo/build/demo.hex +uart_div=4`.

## License

Apache-2.0, see [LICENSE](LICENSE). Third-party test content (riscv-tests, CoreMark) is
downloaded by script and keeps its own licenses.
