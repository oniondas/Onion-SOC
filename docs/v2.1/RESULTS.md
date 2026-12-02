# OnionSoC v2.1: measured results, step by step

v2.1 is an audit-driven release: each change was chosen from a profile or a measurement
of v2, not from a feature list. Every row below is measured on this repository at that
commit, with the same method as docs/v2/RESULTS.md: CoreMark (40 iterations, CRCs
validated, the published build: v2 flags + Zba/Zbb), Dhrystone (strict `-O2 -fno-inline`),
cycle counts from the Verilator model of the full SoC, and same-library synthesis area of
the core (`syn/area_sky130.sh`: Yosys + ABC, Sky130 HD tt, synthesis only).

| Step | CoreMark/MHz | DMIPS/MHz | Core area (µm²) | Flops | riscv-tests |
|---|---|---|---|---|---|
| v2 (`3a910b7`) | 3.218 | 0.889 | 213 920 | 4 528 | 71/71 |
| 1. BTB-missed branches redirect from ID on BHT taken (+ MUL forwarded from MEM, later replaced by step 3) | 3.252 | 0.903 | 213 331 | 4 529 | 71/71 |
| 2. FPGA build: register file, BTB, BHT in LUT-RAM | (ASIC core unchanged) | | 213 331 | 4 529 | 71/71 |
| 3. split multiplier: Booth + carry-save in EX, final add in MEM | 3.251 | 0.903 | **207 280** | 4 588 | 71/71 |
| 4. late branches: load-fed branches resolved in MEM | **3.389** | **0.940** | 210 872 | 4 596 | 72/72 (+ late_branch) |
| 5. debug-module spec fixes, coverage work | 3.389 | 0.940 | 210 872 (core unchanged) | 4 596 | 72/72 |
| 6. MUL low word forwarded from MEM (32-bit add, variant C2) | **3.390** | **0.940** | 212 453 | 4 596 | 72/72 |

v2 → v2.1: CoreMark **+5.3 %**, Dhrystone **+5.7 %**, core area **−0.7 %**.

Same binaries on v2 and v2.1 (RV32IM, 40 iterations), which isolate the hardware:

| Binary | v2 | v2.1 | Gain |
|---|---|---|---|
| `-O2` | 2.714 | 2.902 | **+6.9 %** |
| v2 flags | 3.145 | 3.294 | **+4.7 %** |

CoreMark counters, v2.1 published build: CPI 1.110, mispredicts 6.93 %, load-use
stalls 280 680 cycles, 540 889 late branches of which 32 920 (6 %) held the next
instruction one cycle (`late_hold`).

## Whole SoC on Artix-7 (Yosys `synth_xilinx`, same fixed script for both)

| | v2 | v2.1 |
|---|---|---|
| Logic LUTs | 13 916 | **11 344** (−18 %) |
| Flip-flops | 8 338 | **5 030** (−40 %) |
| LUT-RAM cells | 688 | 789 |
| BRAM tiles / DSP48 | 49 / 8 | 49 / 8 |

## Coverage

| | v1 | v2 | v2.1 |
|---|---|---|---|
| Line + branch | 97.9 % | 90.7 % | **98.1 %** |
| Toggle raw / with exclusions | 91.0 % / 99.1 % | 81.6 % / 87.2 % | **90.1 % / 97.8 %** |

Details and what is still uncovered: coverage.md.

## Timing

Quick comparison of core variants: LibreLane 3.0.17 up to the STA after global route
(placement, CTS, timing repair, global route, parasitics estimated from the global route;
no detailed routing), Sky130 HD, 12.5 ns target, typical corner. The worst paths of every
variant are core-port to core-port paths of the debug register interface (an artefact of
timing the core alone with generic I/O delays), so the column that compares the cores is
the register-to-register slack.

| Variant | Reg-to-reg slack (tt) | Reg-to-reg critical path | Std-cell area |
|---|---|---|---|
| v2 | 2.80 ns | 9.70 ns | 530 394 µm² |
| v2.1 steps 1–2 | 3.13 ns | 9.37 ns | 538 876 µm² |
| v2.1 steps 1–4 (split multiplier, late branches) | 3.93 ns | 8.57 ns | 481 472 µm² |
| + MUL low word forwarded (C2, shipped) | 4.14 ns | 8.36 ns | 498 891 µm² |
| + unregistered EX redirect | 5.15 ns | 7.35 ns | 486 590 µm² |

The split multiplier took the core's deepest path out: the register-to-register critical
path shrinks 9.70 → 8.36 ns (−14 %). This is one run per variant at one corner before
detailed routing, so differences under ~0.5 ns are within the tool's run-to-run spread.
The slow corner was not analysed at this stage.

The unregistered EX redirect (2-cycle mispredict instead of 3) also did not lengthen the
critical path here, and gives CoreMark 3.433 (+1.3 %) and Dhrystone 0.945. It was then
taken through the full layout with the same settings as the shipped core (below): it is not
adopted.

### Full layout (shipped core)

LibreLane 3.0.17, Sky130 HD, same SDC as v1, 10 ns target, core utilisation 30 % and
placement density 40 % (lowered from 40 / 50 so detailed routing converges; the run at the
default density was still routing 11 600 violations when this one finished).

| | v1 (12.5 ns run) | v2.1 (10 ns run) |
|---|---|---|
| Fmax tt, register-to-register | 87.1 MHz (WNS +1.022 ns) | **89.9 MHz** (WNS −1.119 ns) |
| Fmax ss | 46 MHz | **47.2 MHz** (WNS −11.179 ns, register-to-register) |
| Fmax tt, all paths (v1's headline number) | 84.8 MHz (flop → I-cache address port) | 81.6 MHz (debug port → debug port, WNS −2.252 ns) |
| Std-cell area | 0.536 mm² | **0.502 mm²** |
| Die | 0.896 mm² | 1.025 mm² (lower utilisation) |
| DRC / LVS / antenna | 0 / clean / 0 | 0 / clean / 0 |
| Cells | | 238 205 |
| Power (tt, 10 ns, vectorless) | | 244 mW |

The worst tt paths overall run from the debug register port to the debug register port. In
a core-only run they have generic I/O delays and no flop on either side; in the SoC they
end in debug-module flops. The 24 (ss) and 2 (tt) hold violations are on
the same port paths; register-to-register hold is clean.

The layout gain over v1 (register-to-register: +3 % tt, +3 % ss) is smaller than the global-route estimate suggested
(−14 % critical path). Detailed-route parasitics and the lower placement density lengthen
wires. A 12.5 ns run (v1's exact target) was stopped after 15 hours: detailed routing stalled
at 10 violations for 5 hours and would not have come out DRC-clean, so the like-for-like
comparison with v1 stays the register-to-register one above.

### Full layout: unregistered EX redirect (not adopted)

Same flow, SDC, 10 ns target, utilisation 30 % and density 40 % as the shipped core; only the
EX redirect register is removed (2-cycle mispredict instead of 3). Metrics:
`syn/openlane/results/v2.1/metrics_10ns_unreg_redirect.json`.

| | Shipped (registered redirect) | Unregistered redirect |
|---|---|---|
| CoreMark/MHz | 3.390 | 3.433 (+1.3 %) |
| Fmax tt, register-to-register | 89.9 MHz (WNS −1.119 ns) | 91.9 MHz (WNS −0.887 ns) |
| Fmax ss, register-to-register | **47.2 MHz** (WNS −11.179 ns) | 45.4 MHz (WNS −12.004 ns) |
| Fmax tt, all paths | 81.6 MHz | 73.5 MHz (WNS −3.605 ns, port paths) |
| CoreMark/MHz × Fmax, tt | 304.8 | 315.3 (+3.4 %) |
| CoreMark/MHz × Fmax, ss | **160.1** | 156.0 (−2.6 %) |
| Std-cell area / cells | 0.502 mm² / 238 205 | 0.495 mm² / 234 747 |
| DRC / LVS / antenna | 0 / clean / 0 | 0 / clean / 0 |

Blunt reading: it wins at the typical corner and loses at the slow corner, and both margins
(±0.2 ns tt, 0.8 ns ss on single runs) are about the size of the tool's run-to-run spread. A
change that does not win at the worst-case corner does not ship; the registered redirect stays.

## System tests (all pass, normal and FPGA builds)

riscv-tests 72/72 trace-matched against the ISS, profiling-log run, demo (accelerator
7.39× end-to-end), v2 peripherals (FIR 17.34× with DMA, 30.16× scratchpad + packed;
lower than v2 only because the software reference loop runs faster on the v2.1 core),
JTAG debug (45 checks), toggle test, UART boot, CoreMark, Dhrystone. Unit tests: 22/22
cocotb suites.

## Measured and not taken

| Idea | Result | Reason |
|---|---|---|
| BHT 256 → 1024 | 0 % | no aliasing problem |
| BTB 32 → 128 | +1.0 % CoreMark | ~5.8 k more flops on the ASIC build |
| Unregistered EX redirect | +1.3 % CoreMark | full layout: +3.4 % performance at tt, −2.6 % at ss; no clear win at the worst-case corner |

## Per-change notes

late_branches.md, multiplier.md, predictor.md, fpga_lutram.md, coverage.md.
