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

v2 → v2.1: CoreMark **+5.3 %**, Dhrystone **+5.7 %**, core area **−1.4 %**.

Same binaries on v2 and v2.1 (RV32IM, 40 iterations), which isolate the hardware:

| Binary | v2 | v2.1 | Gain |
|---|---|---|---|
| `-O2` | 2.714 | 2.825 | **+4.1 %** |
| v2 flags | 3.145 | 3.293 | **+4.7 %** |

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

Post-global-route STA (OpenLane, Sky130 HD, `STAMidPNR-3`) of the core variants at
12.5 ns: **pending** (running). The final layout Fmax run of the chosen v2.1 core follows.

## System tests (all pass, normal and FPGA builds)

riscv-tests 72/72 trace-matched against the ISS, profiling-log run, demo (accelerator
7.93× end-to-end), v2 peripherals (FIR 18.61× with DMA, 32.36× scratchpad + packed),
JTAG debug (45 checks), toggle test, UART boot, CoreMark, Dhrystone. Unit tests: 22/22
cocotb suites.

## Measured and not taken

| Idea | Result | Reason |
|---|---|---|
| BHT 256 → 1024 | 0 % | no aliasing problem |
| BTB 32 → 128 | +1.0 % CoreMark | ~5.8 k more flops on the ASIC build |
| Unregistered EX redirect | +1.6 % | decided by timing (pending) |
| MUL low half forwarded from a 32-bit add in MEM (C2) | +2.7 % at `-O2`, 0 % with v2 flags | decided by timing (pending) |

## Per-change notes

late_branches.md, multiplier.md, predictor.md, fpga_lutram.md, coverage.md.
