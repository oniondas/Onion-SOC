# OnionSoC by generation

One table, one column per generation. Every number was re-measured from a clean checkout of
that generation on 2026-12-01 (v1 = commit `20616f2`, v2 = `3a910b7`; v2.1 measured 2026-12-02), or is traced to a result
file named in the row. Nothing here is copied from older write-ups. The v2.2 column (branch `v2.2`,
`98e1014`) is traced to docs/v2.2/RESULTS.md and to the v2.2 layout runs of 2026-12-03 (notes below);
"not re-measured" means the row has not been run on v2.2.

**Type** says what kind of evidence a row is:
**sim** = cycle-accurate Verilator simulation of the full SoC RTL,
**synth** = logic synthesis only (no placement, no wires),
**layout** = post-route static timing with extracted parasitics (OpenLane 2, Sky130),
**model** = a calculation on top of synth + sim (method in the row's note),
**board** = measured on a real Arty A7-35T (fpgas.online remote board, Vivado 2026.1 build).
Nothing has been made in silicon.

## Summary

| Metric | Type | v1 | v2 | v2.1 | v2.2 |
|---|---|---|---|---|---|
| ISA | – | RV32IM + Zicsr + Zifencei | RV32IM + **Zba + Zbb** + Zicsr + Zifencei | same as v2 | v2 + 37 packed-SIMD instructions (P draft 020); M + U privilege, 8-entry PMP |
| CoreMark/MHz, each version's published build | sim | 2.713 | **3.218** (+18.6 %) | **3.390** (+5.3 % vs v2) | 3.367 (−0.7 % vs v2.1, registered crossbar grant) |
| CoreMark/MHz, same binary on both (v2 flags, RV32IM) | sim | 2.965 | **3.145** (+6.1 %) | **3.294** (+4.7 % vs v2) | not re-measured |
| Dhrystone DMIPS/MHz (strict `-O2 -fno-inline`) | sim | 0.855 | **0.889** (+4.0 %) | **0.940** (+5.7 %) | 0.940 (unchanged) |
| CPI, CoreMark (published build) | sim | 1.176 | 1.169 | **1.110** | 1.117 |
| CPI, CoreMark (same binary, v2 flags, RV32IM) | sim | 1.223 | **1.153** | **1.101** | not re-measured |
| Branch mispredict rate, Dhrystone | sim | 23.8 % | **6.3 %** | **2.5 %** | not re-measured |
| Branch mispredict rate, CoreMark (same binary) | sim | 13.0 % | **9.1 %** | **6.9 %** | not re-measured |
| ISA tests passed, RTL vs ISS trace match | sim | 50/50 | **71/71** (+21 Zba/Zbb) | **72/72** (+1 late-branch test) | **159/159** (riscv-tests in M and U mode, rv32mi, directed PMP/SIMD/CSR tests) |
| FIR 16 taps × 256 samples vs software, CPU copies data | sim | 7.84× | 7.93× | 7.39× (accelerator unchanged; the software baseline got faster) | not re-measured (accelerator unchanged) |
| FIR vs software, best path | sim | 7.84× | **32.5×** (DMA, data in scratchpad) | 30.2× (same hardware; faster software baseline) | not re-measured (accelerator unchanged); Q15 FIR on packed SIMD alone: 4.0× over RV32IM |
| FIR vs software, data in cached SRAM | sim | 7.84× | **26.8×** (DMA + flush) | not re-measured (DMA unchanged) | not re-measured |
| int8 MNIST CNN, whole inference, SIMD vs RV32IM | sim + board | – | – | – | **4.16×** (294 vs 70.6 inferences/s at 71.4 MHz, 98.85 % accuracy, docs/v2.2/tinyml.md) |
| Core Fmax, typical (tt 25 °C 1.80 V) | layout | 84.8 MHz | **pending** (step-4 snapshot: 86.2) | **89.9 MHz** reg-to-reg (81.6 incl. debug-port paths, see note) | 77.2 MHz reg-to-reg (−14 % vs v2.1) |
| Core Fmax, slow (ss 100 °C 1.60 V) | layout | 46 MHz | **pending** (step-4 snapshot: 46.0) | **47.2 MHz** | 40.6 MHz reg-to-reg |
| Core std-cell area after layout | layout | 0.536 mm² (die 0.896 mm²) | **pending** | **0.502 mm²** (die 1.025 mm², 30 % utilisation) | 0.724 mm² (die 1.489 mm²) |
| Core area, Sky130 HD | synth | 236 523 µm² | **213 920 µm²** (−9.6 %) | **212 453 µm²** (−0.7 % vs v2) | not re-measured |
| Core flops / clock gates | synth | 4 413 / 0 | 4 528 / **86** | 4 596 / 86 | 5 082 / 86 (from the layout netlist) |
| Core clock-pin energy, CoreMark | model | 203.4 µW/MHz | **40.9 µW/MHz** (−80 %) | not re-measured | not re-measured |
| Whole SoC, Artix-7: logic LUTs / flip-flops | synth | 6 982 / 3 399 | 14 224 / 8 337 | **11 344 / 5 030** (v2 on the same fixed script: 13 916 / 8 338) | not re-measured with this script (Vivado: 17 123 / 5 935, see board rows) |
| Whole SoC, Artix-7: LUT-RAM cells / BRAM tiles / DSP48 | synth | 468 / 49 / 8 | 400 / 49 / 8 | 789 / 49 / 8 (v2 same script: 688 / 49 / 8) | not re-measured (Vivado: 27 BRAM tiles / 6 DSP48) |
| Arty A7-35T: clock that meets timing, Vivado | board | – | – | 62.5 MHz | **71.4 MHz** |
| Arty A7-35T: CoreMark (validated, cycle count = simulation) | board | – | – | 212 | **240** |
| Arty A7-35T: Slice LUTs used | board | – | – | 12 381 (60 %) | 16 837 (81 %) |
| Peripherals | – | UART, GPIO, timer, SPI, interrupt controller, MAC accelerator | + I²C, 4-ch PWM, windowed watchdog, 2-ch DMA, 8 KB scratchpad | same as v2 | + CLIC (32 interrupts, 8 levels), PMU (sleep, stop, sleep-on-exit, clock enables) |
| Debug | sim | none | RISC-V debug 0.13.2 over JTAG; stock OpenOCD + GDB halt, step, break, memory (35 checks) | same, 2 spec fixes (dmactive reset, SBA size error); 45 checks | same; 47 checks incl. debug in stop mode |
| Bus | – | AXI4-Lite, 2 masters | AXI4 bursts, 4 masters, critical-word-first I-cache refill | same as v2 | same as v2, crossbar grant registered (FPGA timing) |
| Unit test suites (cocotb, against Python models) | sim | 15/15 pass | 22/22 pass | 22/22 pass | 26/26 pass |
| Line + branch coverage | sim | 97.9 % | **90.7 %** | **98.1 %** | not re-measured |
| Toggle coverage, raw / with documented exclusions | sim | 91.0 % / 99.1 % | **81.6 % / 87.2 %** | **90.1 % / 97.8 %** | not re-measured |

## v2.1: the weak spots of v2, measured again

v2.1 changed nothing on the feature list; each change answers a weak spot in the v2 column
(details and per-step numbers: docs/v2.1/RESULTS.md).

| v2 weak spot | v2.1 | Change |
|---|---|---|
| Hardware gain at `-O2`: +0.0 % over v1 (2.714) | **2.902** (+6.9 % over v2, same `-O2` binary) | load-fed branches resolved in MEM (66 % of load-use stalls were load → branch); MUL forwarded again after the split |
| Hardware gain with the v2 flags: +6.1 % | **3.294** (+4.7 % over v2, +11.1 % over v1, same binary) | same, plus BTB-missed branches redirected from ID on the BHT bit |
| Deepest logic path: single-cycle 33×33 multiplier (67 levels) | reg-to-reg critical path 9.70 → 8.36 ns (tt, after global route); full layout: 89.9 MHz tt, 47.2 MHz ss | multiplier split. The layout gain is smaller than the global-route estimate (see note) |
| Artix-7 size doubled (regfile, BTB, BHT not in LUT-RAM) | 11 344 LUTs / 5 030 FFs (−18 % / −40 %) | FPGA build writes them as arrays |
| Coverage below v1 (line 90.7 %) | **98.1 %** line, above v1 | JTAG test on the coverage build, new checks; found 2 debug-module spec bugs |
| Toggle coverage below v1 | 90.1 % / 97.8 %: **still below v1** (91.0 / 99.1) | the design is about twice v1's size; the rest is left visible, not excluded |

## What the numbers say

**CoreMark: the +18.6 % is three things, and the hardware is the smallest of them at `-O2`.**
All five runs below are 40 iterations with CoreMark's own "Correct operation validated" check.

| Hardware | Binary | CoreMark/MHz | Step |
|---|---|---|---|
| v1 | `-O2`, RV32IM (v1's published build) | 2.713 | |
| v1 | v2 flags, RV32IM | 2.965 | compiler: **+9.3 %** |
| v2 | `-O2`, RV32IM | 2.714 | hardware at `-O2`: **+0.0 %** |
| v2 | v2 flags, RV32IM | 3.145 | hardware with the v2 flags: **+6.1 %** |
| v2 | v2 flags, RV32IM + Zba/Zbb (v2's published build) | 3.218 | new instructions: **+2.3 %** |

v2 flags = `-O3 -funroll-all-loops -fschedule-insns -fsched-pressure`. 1.093 × 1.061 × 1.023 = 1.186.

Why v2 gains nothing on the `-O2` binary: the return-address stack cuts mispredicts
(295 k → 240 k), but the pipelined multiplier turns the old 2-cycle multiply stall into a
use stall (multiply stalls 381 k → 5 k, load/multiply-use stalls 815 k → 1 189 k). The two cancel.
The win appears only when the compiler schedules instructions apart (`-fschedule-insns`), which
is why the v2 flags matter on v2 and much less on v1.

**FIR: the 32.5× needs the samples in the scratchpad.** With the CPU copying data, both
versions are ~7.9× (the accelerator itself did not get faster; its engine is 58× in both).
DMA is what changed. Samples that must come from cached SRAM pay a cache flush: 26.8×.

**Fmax: no layout gain yet.** The step-4 v2 core snapshot (before clock gating, Zba/Zbb and debug)
routed at the same speed as v1. The final v2 core is still in place-and-route; its row stays
**pending** until that run finishes, and the snapshot is not a v2 result.

**Whole-SoC FPGA size doubled.** Most of the growth is not the new peripherals. In v2 the register
file (992 flops) and the branch predictor (2 490 flops) no longer map to LUT-RAM, because of the
per-entry write structure that the ASIC clock gates need. That is about 3.5 k flops and ~2.2 k LUTs
an FPGA build does not have to pay; an FPGA-specific regfile/BTB would recover it. The new blocks
(I²C, PWM, WDT, DMA, debug, scratchpad glue) add about 2.0 k LUTs. The v1 target of < 15 k LUTs is met by
logic LUTs (14 224) but not by logic + LUT-RAM (≈15.8 k).

**Coverage went down.** v2 added more RTL than tests. The debug module reads 23 % line coverage
because the OpenOCD/JTAG test runs on a separate model that does not write coverage, so its
real figure is unknown, not 23 %. The DMA (72 % toggle) and the new predictor paths are the
other gaps. v2 does not meet the > 90 % toggle target.

**Area.** The v2 core is smaller than v1 although it adds a RAS, a pipelined multiplier, Zba/Zbb
and debug, because 86 clock gates replace ~4 300 per-flop enable muxes. Synthesis numbers have no
wires and no timing repair; the v1 layout has 2.3× the synthesis area in std cells after
placement, buffering and repair.

## Notes per row

* **CoreMark, Dhrystone, CPI, mispredicts**: `tb/verilator` model, perf counters printed by the
  testbench (`[perf]` lines). Dhrystone 500 runs. The same-binary rows run one hex file on both models.
  v1's own `docs` quote 2.711 at 10 iterations; 40 iterations gives 2.713.
* **ISA tests**: `scripts/run_isa_tests.py`; every test passes on the RTL and on the Python ISS and the
  two retirement traces match instruction by instruction. v1's 50 = 49 riscv-tests + 1 CSR/trap test.
* **FIR**: v1 `sw/demo`, v2 `sw/demo` (CPU copies) and `sw/v2demo` (DMA variants A–D, docs/v2/dma.md).
  Every variant checks the output bit-exact against software.
* **v2.1 Fmax and layout**: LibreLane 3.0.17, same SDC as v1, 10 ns target, core utilisation 30 % and
  placement density 40 % (v1: 40 / 50; lowered so detailed routing converges). Post-route STA with
  extracted parasitics. Register-to-register setup WNS: tt −1.119 ns → 1 / 11.119 ns = 89.9 MHz;
  ss −11.179 ns → 1 / 21.179 ns = 47.2 MHz (ss is limited by a register-to-register path). The
  worst tt paths overall are core-port to core-port paths of the debug register interface
  (WNS −2.252 ns → 81.6 MHz): with the generic I/O delays of a core-only run these ports have no
  flop on either side; in the SoC they connect to debug-module flops. v1's 84.8 MHz is its overall
  WNS (a flop → I-cache address port path); v1's register-to-register WNS (+1.022 ns at 12.5 ns)
  is 87.1 MHz, so like for like: 87.1 → 89.9 MHz tt (+3 %), 46 → 47.2 MHz ss. Hold: 0 register-to-register violations; 24 (ss) and
  2 (tt) on the same port paths. DRC 0 (Magic, KLayout), LVS clean, antenna 0. Single run,
  not a sign-off frequency. A 12.5 ns run was stopped when detailed routing stalled at 10
  violations; the unregistered-redirect variant was also laid out and not adopted
  (docs/v2.1/RESULTS.md).
* **v2.2 Fmax and layout**: same flow, SDC and 10 ns target as v2.1 (LibreLane 3.0.17, Sky130 HD),
  on the v2.2 core; the only source change is a Yosys-parsable rewrite of one `return {...}` in
  `csr.sv` (re-verified: ISA 159/159, system tests, cocotb 26/26). Register-to-register setup WNS:
  tt −2.953 ns → 1 / 12.953 ns = 77.2 MHz; ss −14.602 ns → 1 / 24.602 ns = 40.6 MHz. Hold clean.
  DRC 0 (Magic, KLayout), LVS clean, antenna 0. Std-cell area 0.724 mm² counts every non-fill
  cell (0.186 mm² of it antenna diodes), the same measure as v2.1's 0.502 mm². The same core on
  ASAP7 (predictive 7 nm, OpenROAD flow scripts, worst-case corner, 1.5 ns target): 608 MHz TT,
  404 MHz SS register-to-register, 6 108 µm² std cells, router DRC 0, netlist equivalence
  passes, no sign-off DRC/LVS. IHP SG13G2 (130 nm, LibreLane 3.0.17, same SDC and 10 ns target):
  typ −3.143 ns → 76.1 MHz, slow (125 °C, 1.08 V) −11.032 ns → 47.5 MHz register-to-register,
  1.220 mm² std cells (die 2.336 mm²), DRC 0 (Magic, KLayout), LVS clean, antenna 0
  (syn/openlane/results/v2.2/SUMMARY.md).
* **v2.2 board rows**: Vivado 2026.1 bitstream at 71.4 MHz (PLL), firmware over UART;
  logs in `fpga/vivado/results/v2.2/board_71mhz/`. CoreMark takes 11 878 431 cycles for 40
  iterations on the board and in Verilator. v2.1: `fpga/vivado/results/board/`.
* **Fmax and layout area**: v1 from `syn/openlane` results, LibreLane 3.0.17, v2 SDC, 12.5 ns run:
  tt setup WNS +0.712 ns → 1 / 11.788 ns = 84.8 MHz; ss WNS −9.27 ns → 1 / 21.77 ns ≈ 46 MHz.
  DRC 0, LVS clean, antenna 0. Single-corner Fmax from WNS, not a sign-off frequency.
* **Core area**: `syn/area_sky130.sh` (Yosys + ABC, Sky130 HD tt), run on each checkout; on v1 with
  the v1 core file list. Earlier v2 notes give 237 461 µm² for v1; the re-run on `20616f2` gives
  236 523 µm² (0.4 % lower).
* **Clock-pin energy**: `scripts/cg_power.py` on the mapped v2 core and a CoreMark `+cglog` run.
  Leaf CLK pins only, Liberty energies, no clock tree and no data toggling: a lower bound used to
  compare the two cores, not a power figure. v1 = 4 413 flops × 46.1 fJ. v2 is 40.9 here vs 39.0 in
  docs/v2/clock_gating.md because the final core includes debug and the run is 40 iterations.
* **Artix-7**: `syn/soc_xc7.sh` (Yosys `synth_xilinx -abc9`, clock gates built as enables).
  Logic LUTs include inverters. BRAM tiles = RAMB36 + RAMB18 (17 + 32 in both). The v2 8 KB
  scratchpad is not mapped to BRAM by this flow, so v2 BRAM is 2 RAMB36 short of a real build.
  Not run through Vivado.
* **Coverage**: Verilator line + toggle coverage, merged by `scripts/coverage_report.py` over unit tests,
  riscv-tests and system tests (v1: 69 runs, v2: 99 runs). v1's earlier 91.2 % / 99.3 % includes the UART
  boot test added after `20616f2`.

## Reproduce

```sh
scripts/fetch_third_party.sh
make -C sw/bootrom && make -C tb/verilator
make -C sw/bench/coremark            # v2 build; OPT=-O2 MARCH=rv32im_zicsr for the v1 build
tb/verilator/obj_dir/Vsoc_top +sram=sw/bench/coremark/build/coremark.hex +uart_div=4 +max_cycles=400000000
make -C sw/tests && python3 scripts/run_isa_tests.py
python3 scripts/run_system_tests.py  # demo, v2 peripherals (FIR A-D), JTAG debug, CoreMark, Dhrystone
sh syn/area_sky130.sh && sh syn/soc_xc7.sh
make -C tb/verilator COVERAGE=1 && (cd tb/cocotb && python3 run_all.py) && \
  SIM_OBJ=obj_dir_cov python3 scripts/run_isa_tests.py && SIM_OBJ=obj_dir_cov python3 scripts/run_system_tests.py && \
  python3 scripts/coverage_report.py
```

For v1, `git checkout 20616f2` and run the same commands (copy `syn/area_sky130.sh` and
`syn/soc_xc7.sh` over and set `CORE` to the v1 file list: no `clk_gate`, `mul`, `bmu`).
Tools: Verilator 5.020, riscv64-unknown-elf-gcc 13.2, Yosys 0.33 + yowasp-yosys, cocotb 1.9.2.
