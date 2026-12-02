---
title: "OnionSoC v2.1 vs open-source RISC-V cores and SoCs"
date: 2026-12-02
---

# OnionSoC v2.1 vs open-source RISC-V cores and SoCs

**Bottom line.** Per clock, OnionSoC v2.1 is near the top of the open small-RV32 field: 3.39 CoreMark/MHz is above
Ibex "maxperf" (3.13), CV32E40P (3.11) and VexRiscv's fastest configuration (2.57), and below only Hazard3 (4.15 in its
RP2350 configuration). On almost everything else that people pick an open core for, it is behind: it has **no
compressed (C) instructions, no U-mode, no PMP, no atomics**, its Dhrystone is **below VexRiscv's** even under the strict
`-fno-inline` rule, its core is **about 1.7× the gate count of Ibex maxperf**, its whole-SoC FPGA build is **about 3.5× the
LUTs of VexRiscv's Briey SoC**, it has **never run on an FPGA or in silicon**, and it has **no formal verification and no
outside users**. Ibex, Hazard3, VexRiscv, PicoRV32 and SERV have all been taped out; Ibex and Hazard3 ship in
commercial chips (OpenTitan Earl Grey, RP2350).

Every number for another project comes from that project's own README, documentation or a peer-reviewed paper, with the
link in the row or in [Sources](#sources). **unknown** means no published number was found in this pass; it does not mean
zero. § marks a number computed here. Nothing below was re-measured on the other projects, except the same-library
synthesis rows in §4, which were run for the earlier commercial comparison (`COMPARISON.md`).

## 1. Scorecard

| Metric | OnionSoC v2.1 | Best open peer (small RV32) | Verdict |
|---|---|---|---|
| CoreMark/MHz | **3.390** (GCC, `-O3` + unrolling, Zba/Zbb, RTL simulation) | Hazard3 4.15 (GCC 15, `-O3` + heavy inlining, Zba/Zbb/Zbkb/Zbs); Ibex maxperf 3.13; CV32E40P 3.11 | **2nd.** −18 % vs Hazard3, +8 % vs Ibex maxperf and CV32E40P. Compiler flags differ (§2) |
| Dhrystone DMIPS/MHz | 0.940 (strict `-O2 -fno-inline`) | VexRiscv 1.21–1.44 (`--no-inline`) | **Behind.** VexRiscv full is ~29–53 % higher with the same no-inline rule |
| ISA | RV32IM + Zba + Zbb, M-mode only | Hazard3 RV32IMAC + Zb*/Zbk*, M + U; Ibex RV32IMCB + PMP; CV32E40P RV32IMC(F) + Xpulp | **Behind.** No C, no A, no U-mode, no PMP |
| Core size, ASIC | 56.6 kGE § (212 453 µm² Sky130 HD synth) | Ibex maxperf 32.5 kGE; CV32E40P 53.6 kGE (TSMC 65 nm, 100 MHz); SERV 2.1 kGE | **Large.** 1.7× Ibex maxperf for +8 % CoreMark/MHz |
| Fmax, ASIC | 89.9 MHz tt / **47.2 MHz ss**, Sky130 HD, post-route | Ibex 500 MHz and CV32E40P 453 MHz (TSMC 65 nm, synthesis); Hazard3 150 MHz in RP2350 silicon | **Not comparable** (different node); no peer publishes a Sky130 post-route number found here |
| Whole SoC on FPGA | 11 344 LUTs / 5 030 FFs, Artix-7, Yosys only, never placed or run | Briey 3 220 LUTs / 3 181 FFs at 181 MHz; Murax 1 109 LUTs at 216 MHz (Artix-7, placed) | **Behind.** ~3.5× Briey's LUTs; no FPGA Fmax at all |
| Peripherals | UART, GPIO, timer, SPI, I²C, 4-ch PWM, watchdog, 2-ch DMA, IRQ ctrl, MAC accelerator | NEORV32: 2× UART, SPI host+device, I²C host+device, 1-wire, PWM, WDT, DMA, TRNG, XIP flash, caches; Earl Grey: crypto, USB, eFlash | **Mid.** More than Murax/Briey/Caravel; fewer than NEORV32, far fewer than Earl Grey |
| Debug | RISC-V debug 0.13.2, JTAG, stock OpenOCD + GDB | Ibex, CV32E40P, VexRiscv, Hazard3, NEORV32: all have JTAG debug; NEORV32 adds debug 1.0, triggers, trace | **Par** for basic halt/step/break; behind on hardware triggers and trace |
| Verification | 72/72 ISA tests in lockstep with own ISS; 22 cocotb suites; 98.1 % line, 90.1 % raw toggle | Ibex: UVM DV with nightly regression and coverage reports; PicoRV32: riscv-formal; NEORV32: RISC-V architectural tests; SERV: RISCOF | **Behind Ibex**, roughly level with the hobby cores; no formal proof |
| Silicon | none (core GDS DRC/LVS clean, not taped out) | Ibex and Hazard3 in shipping chips; VexRiscv in every Caravel chip; SERV on Sky130 MPW | **Behind every taped-out peer** |
| License | Apache-2.0 | Apache-2.0 (Ibex, Hazard3), MIT (VexRiscv), ISC (PicoRV32, SERV), BSD-3 (NEORV32), Solderpad (CV32E40P) | Par |

## 2. Cores: per-clock performance and features

| Core | ISA | Pipeline | CoreMark/MHz | DMIPS/MHz | Taped out | License |
|---|---|---|---|---|---|---|
| **OnionSoC v2.1** | RV32IM + Zba/Zbb, M-mode | 5-stage; 256×2b BHT, 32-entry BTB, RAS; 4 KB I$ + 4 KB D$ | **3.390** | **0.940** (`-fno-inline`) | no | Apache-2.0 |
| Hazard3 (RP2350 config) | RV32IMAC + Zba/Zbb/Zbkb/Zbs, M + U | 3-stage | **4.15** (4.10 default flags; 4.02 as RV32E) | unknown | yes, RP2350 | Apache-2.0 |
| Ibex "maxperf" | RV32IMC, 1-cycle MUL, branch-target ALU, WB stage | 3-stage | 3.13 | unknown | yes, "multiple tape-outs"; OpenTitan Earl Grey | Apache-2.0 |
| Ibex "small" | RV32IMC, 3-cycle MUL | 2-stage | 2.47 | unknown | yes | Apache-2.0 |
| CV32E40P (RI5CY) | RV32IMC + Xpulp, optional F/Zfinx | 4-stage | 3.11 (PULP GCC 7.1.1, `-O3` + unrolling, no C) | unknown | in PULP chips (PULPissimo is their SoC controller) | Solderpad |
| VexRiscv "full max perf" | RV32IM, 8 KB I$/D$, dynamic prediction | 5-stage | 2.57 | 1.38 | yes, Caravel management core (a minimal config) | MIT |
| VexRiscv "full" | RV32IM, 4 KB I$/D$, static prediction | 5-stage | 2.30 | 1.21 | — | MIT |
| NEORV32 (rv32imc, OS-capable) | RV32IMC + Zicsr/Zicntr | multi-cycle with prefetch, best CPI 2 | 0.95 (1.9 dual-core) | unknown | unknown | BSD-3 |
| PicoRV32 | RV32IMC (configurable) | multi-cycle, CPI ≈ 4 | unknown | 0.516 | yes, early Caravel management core | ISC |
| SERV | RV32I (+M, C, Zicsr options) | bit-serial, ~32 cycles per simple instruction | unknown | unknown | yes, "Subservient" on Sky130 MPW-2/MPW-4 | ISC |
| Rocket (Chipyard) | RV64GC by default; RV32 "tiny" configs exist | 5-stage | unknown for RV32 configs | 1.72 (RV64, 2014 paper) | yes (many Berkeley chips) | BSD-3 / Apache-2.0 |

**Reading it fairly.**
* **Compiler flags are worth as much as the hardware differences.** OnionSoC's own data shows flags alone move its
  CoreMark by +9.3 % (v1: 2.713 → 2.965, docs/GENERATIONS.md). Hazard3's 4.15 uses GCC 15 with very aggressive inlining
  flags; Ibex's 3.13 is from the Ibex Simple System with its benchmark flags; CV32E40P's 3.11 is GCC 7.1.1. OnionSoC's
  3.390 is GCC `-O3 -funroll-all-loops -fschedule-insns -fsched-pressure` with Zba/Zbb. A ±10 % band around every number in
  the CoreMark column is honest; the ranking Hazard3 > OnionSoC ≈ Ibex maxperf ≈ CV32E40P > VexRiscv holds inside it, the
  8 % lead over Ibex and CV32E40P does not.
* **OnionSoC's numbers come from RTL simulation with its own caches and SRAM model**, 40 iterations, with CoreMark's
  "Correct operation validated" check. Not a reportable EEMBC run; none of the peers' numbers are EEMBC-certified either.
* **Dhrystone.** OnionSoC 0.940 uses `-O2 -fno-inline`; VexRiscv states its 1.21–1.44 are with `--no-inline` too, so this
  comparison is close to like-for-like, and OnionSoC loses by 29 % to VexRiscv full and 53 % to its best configuration.
  Ibex, CV32E40P and Hazard3 do not publish DMIPS in the sources used.
* **No C extension** is a real cost that CoreMark/MHz hides: every peer except SERV's minimal build and the Caravel
  management VexRiscv runs compressed code, which cuts code size by roughly a quarter and the instruction-fetch traffic with it.

## 3. SoCs: what is around the core

| SoC | Core | Bus | Peripherals | Debug | FPGA size (vendor, device) | Silicon |
|---|---|---|---|---|---|---|
| **OnionSoC v2.1** | own RV32IM 5-stage | AXI4 (bursts), 4 masters, 14 slaves | UART, GPIO (32), timer, SPI, I²C, 4-ch PWM, windowed WDT, 2-ch DMA, IRQ controller (fixed priority), 4-lane MAC/FIR accelerator, 8 KB scratchpad, boot ROM with UART loader | 0.13.2 JTAG, OpenOCD/GDB | 11 344 LUTs / 5 030 FFs / 49 BRAM / 8 DSP (Artix-7, Yosys synthesis only; no place and route) | none |
| Murax (VexRiscv) | VexRiscv RV32I | APB3 | UART, GPIO (8-bit), timer | JTAG | 1 109 LUTs / 1 201 FFs, 216 MHz (Artix-7); 2 422 LC on iCE40 | — |
| Briey (VexRiscv) | VexRiscv RV32IM + caches | AXI4 + APB3 | SDRAM controller, VGA, UART, GPIO, timers | JTAG | 3 220 LUTs / 3 181 FFs, 181 MHz (Artix-7) | — |
| Caravel management SoC | VexRiscv minimal + debug, no M, no C, 64 B I$ | Wishbone (extends into the user area) | XIP SPI flash, UART, SPI, GPIO, counter/timer, 128-bit logic analyser, 6 user IRQs; 2 KB SRAM + 1 KB DFFRAM | VexRiscv debug port | — | **yes**, Sky130, on every Caravel shuttle chip |
| NEORV32 | own RV32 (configurable to RV32IMC + B, etc.) | internal bus, Wishbone external, AXI4 bridge, AXI4-Stream link | 2× UART, SPI host, SPI device, I²C host, I²C device, 1-wire, 32 GPIO, 32 PWM, WDT, CLINT, 16-slice timer, DMA, TRNG, XIP flash/PSRAM, I$/D$, smart-LED, CFS accelerator slot, bootloader (UART/I²C/SPI/SD) | debug spec 1.0, JTAG, triggers, trace buffer | ~2 300 LUTs / 1 000 FFs, 130 MHz (Cyclone IV, rv32imc config) | unknown |
| PULPissimo | CV32E40P or Ibex | APB peripherals, uDMA I/O subsystem | uDMA with SPI master, I²S, camera, I²C, UART, HyperBus, JTAG; HW processing engine slot (example: a fixed-point MAC engine, the same idea as OnionSoC's accelerator) | 0.13 JTAG | unknown (Xilinx boards supported) | yes, as SoC controller in PULP chips |
| OpenTitan Earl Grey | Ibex RV32IMCB, dual-core lockstep | TileLink-UL | 4× UART, 3× I²C, 2× SPI host, SPI device (TPM), USB FS device, 32 GPIO, PWM, pattern gen, AON timer; AES, HMAC, KMAC, OTBN, CSRNG, entropy source, key manager; 1 MB eFlash, 128 KB SRAM, OTP | JTAG DM, PLIC, ePMP | unknown | **yes, shipping** (Nuvoton production, in Chromebooks from 2026) |
| Hazard3 example SoC | Hazard3 | AHB5 + APB | UART, timer, RAM | JTAG or APB debug | unknown | the core ships in RP2350 (150 MHz) |

**Blunt reading.** OnionSoC's peripheral list beats the minimal demo SoCs (Murax, Hazard3's example, Caravel's
management area) and has two things most open MCU SoCs here lack: a self-written AXI4 crossbar with bursts and a working
DMA + accelerator path. It loses clearly to NEORV32, which is a one-person project too but has more peripherals, a
bootloader that boots from flash or SD, XIP, a newer debug spec with hardware triggers, and runs on real FPGAs. It is in a
different league from Earl Grey, which is a production security chip with a professional DV team.

## 4. Area and Fmax

### 4.1 ASIC

| Core | Area | Conditions | Fmax | Conditions |
|---|---|---|---|---|
| **OnionSoC v2.1 core** | 212 453 µm² = **56.6 kGE** §; 0.502 mm² std cells after layout | Sky130 HD tt, Yosys + ABC; kGE = area / 3.7536 µm² (Sky130 HD NAND2) | **89.9 MHz tt, 47.2 MHz ss** | Sky130 HD, LibreLane post-route STA, register-to-register, single run |
| Ibex default (small) | 23.72 kGE @ 100 MHz / 31.47 kGE @ max | TSMC 65 nm synthesis (Gallmann et al., CARRV 2021) | 500 MHz | same, synthesis only |
| Ibex + all options (≈ maxperf) | 30.36 kGE @ 100 MHz / 37.04 kGE @ max | same | 394 MHz | same |
| Ibex maxperf (README) | 32.48 kGE (Yosys), ~30 kGE commercial estimate | lowRISC synthesis flow, latch register file | unknown | — |
| CV32E40P | 53.64 kGE @ 100 MHz / 71.99 kGE @ max | TSMC 65 nm synthesis (same paper) | 453 MHz | same |
| SERV | 2.1 kGE | "typical CMOS process" (README) | unknown | — |
| PicoRV32 (RV32IM, MUL + DIV) | 0.098 mm² = 26.0 kGE | Sky130 HD, same script as OnionSoC (this project, `COMPARISON.md` §3) | unknown | — |
| VexRiscv "Min" (LiteX) | 0.086 mm² = 22.8 kGE | Sky130 HD, same script (same source) | unknown | — |
| Hazard3 | unknown | — | 150 MHz | in RP2350 silicon (node not stated in the cited source) |

**Area.** OnionSoC is the biggest RV32 core in the table except CV32E40P at full speed. Against Ibex maxperf it pays
1.7× the gates for +8 % CoreMark/MHz, so its CoreMark/MHz per kGE is ~38 % lower §. Most of the extra area is the
flop-based register file (992 flops), 32-entry BTB and 256-entry BHT; Ibex and CV32E40P use latch-based register files and
much smaller predictors. Synthesis kGE from different libraries and corners is good to ±30 %; only the PicoRV32 and
VexRiscv rows are same-library.

**Fmax.** No open RV32 project found here publishes a post-route Sky130 Fmax, so OnionSoC's 89.9/47.2 MHz has no direct
peer. The 65 nm synthesis numbers (394–500 MHz) are a different node and have no wires, and cannot be scaled
honestly to Sky130. What can be said: OnionSoC's slow-corner 47.2 MHz is less than half its own v1 target of 100 MHz.

### 4.2 FPGA

| Design | LUTs | FFs | Fmax | Device and tool |
|---|---|---|---|---|
| **OnionSoC v2.1, whole SoC** | **11 344** (+789 LUT-RAM) | 5 030 | **unknown (never placed)** | Artix-7, Yosys `synth_xilinx`; not run through Vivado, not run on a board |
| VexRiscv full max perf (core) | 1 935 | 1 216 | 200 MHz | Artix-7, fastest grade, Vivado |
| VexRiscv full (core, 4 KB caches) | 1 840 | 1 158 | 199 MHz | same |
| Briey SoC | 3 220 | 3 181 | 181 MHz | Artix-7 |
| Murax SoC | 1 109–1 278 | 1 201–1 300 | 216–224 MHz | Artix-7 |
| PicoRV32 (large: IRQ, MUL, DIV, C) | 2 019 (+88 LUT-RAM) | 1 085 | 454 MHz class (`picorv32_axi`, -3 Kintex-7; 416 MHz -2) | Vivado 2017.3 |
| NEORV32 (rv32imc SoC) | ~2 300 | ~1 000 | 130 MHz | Cyclone IV E |
| SERV (minimal core) | 125 | 164 | unknown | Artix-7 |

**Blunt reading.** On FPGA OnionSoC is not competitive and has no evidence at all: it is the only design in the table
with no placed-and-routed Fmax and no board run. Its SoC uses ~3.5× the LUTs of Briey, which also has caches, an
SDRAM controller and VGA. Part of the gap is that OnionSoC was written for an ASIC (clock gates, flop arrays) and the
FPGA build is a re-target, not a design goal; part of it is real size (§4.1).

## 5. Verification and openness

| Project | Method | Coverage published | Formal |
|---|---|---|---|
| **OnionSoC v2.1** | 72/72 ISA tests (riscv-tests + own) with instruction-by-instruction trace match against own Python ISS; 22 cocotb unit suites against Python models; system tests incl. OpenOCD/GDB over JTAG | **98.1 % line, 90.1 % raw / 97.8 % with exclusions toggle** (Verilator) | none |
| Ibex | UVM DV environment with nightly regression; verification status "Green" for small and maxperf | yes, nightly reports (lowRISC) | unknown here |
| CV32E40P | core-v-verif (separate repo, OpenHW industrial DV) | via core-v-verif | unknown here |
| PicoRV32 | test firmware + riscv-formal | unknown | **yes**, riscv-formal |
| NEORV32 | RISC-V architectural tests (riscv-act), CI | unknown | unknown |
| SERV | RISC-V compliance via RISCOF (RV32I, M, C, Zicsr), CI | unknown | unknown |
| Hazard3 | own test suites; silicon in RP2350 | unknown | unknown |

OnionSoC's 98.1 % line coverage is the highest **published** number in this table, but it is self-measured with
Verilator on its own tests; Ibex's industrial UVM flow and silicon in shipping products are much stronger evidence of
correctness than any coverage percentage. OnionSoC has no formal checks and no independent users.

## 6. Where OnionSoC is behind, in order of how much it matters

1. **No silicon, no FPGA board run.** Most peers here have taped out (Ibex, Hazard3, VexRiscv, PicoRV32, SERV, Rocket); OnionSoC has not even been placed on an FPGA.
   A Vivado place-and-route on an Arty A7 and a board demo would close the cheapest gap.
2. **ISA gaps: no C, no U-mode, no PMP, no A.** These are why Ibex/Hazard3/NEORV32 can run Zephyr or FreeRTOS with
   isolation and OnionSoC cannot. C alone also cuts code size by roughly a quarter.
3. **Area per performance.** 1.7× Ibex maxperf's gates for 8 % more CoreMark/MHz. A latch or SRAM register file and a
   smaller BTB would cut most of the gap (the v2.2/v3 roadmap).
4. **Dhrystone.** 0.940 vs VexRiscv's 1.21–1.44 with the same no-inline rule; call/return-heavy code is still slow.
5. **Slow-corner Fmax 47.2 MHz** on Sky130; nothing to compare against directly, but it is half the 100 MHz target.
6. **Verification depth.** No formal checks, no constrained-random instruction tests, no external users.
7. **Peripherals and debug** lag NEORV32 (debug 1.0, triggers, trace, XIP, bootloader from flash/SD).

Where it is ahead: CoreMark/MHz (2nd of the cores listed), an AXI4 burst interconnect with four masters, DMA feeding a
fixed-point accelerator (32.5× a software FIR), clock gating on 86 groups, and a published line coverage that none of
the hobby-scale peers report.

## Sources

* OnionSoC v2.1: `docs/GENERATIONS.md` and `docs/v2.1/RESULTS.md` in this repository; OnionSoC v2.1 technical report.
* PicoRV32 (CPI ≈ 4, 0.516 DMIPS/MHz, Vivado LUT/FF and Fmax tables, ISC): https://github.com/YosysHQ/picorv32
* VexRiscv (DMIPS/MHz and CoreMark/MHz per configuration, Artix-7 LUT/FF/Fmax, Murax and Briey area, MIT): https://github.com/SpinalHDL/VexRiscv
* Ibex (configs, CoreMark/MHz 0.904/2.47/3.13, Yosys kGE, tape-outs, Apache-2.0): https://github.com/lowRISC/ibex ; nightly regression report: https://ibex.reports.lowrisc.org/opentitan/latest/report.html
* Ibex vs CV32E40P, TSMC 65 nm area, Fmax and CoreMark/MHz: N. Gallmann, P. Vogel, P. D. Schiavone, L. Benini, "From Swift to Mighty: A Cost-Benefit Analysis of Ibex and CV32E40P Regarding Application Performance, Power and Area", CARRV 2021: https://carrv.github.io/2021/papers/CARRV2021_paper_8_Gallmann.pdf
* CV32E40P (4-stage, ISA options, debug 0.13.2, license): https://github.com/openhwgroup/cv32e40p , https://cv32e40p.readthedocs.io/en/latest/intro.html ; verification: https://github.com/openhwgroup/core-v-verif
* PULPissimo (cores, uDMA peripherals, role as PULP SoC controller): https://github.com/pulp-platform/pulpissimo
* Hazard3 (ISA, 3-stage, 4.15/4.10/4.02 CoreMark/MHz and flags, Apache-2.0): https://github.com/Wren6991/Hazard3 ; RP2350 at 150 MHz: https://www.raspberrypi.com/products/rp2350/
* NEORV32 (peripherals, debug 1.0, ~2 300 LUTs/1 000 FFs/130 MHz on Cyclone IV, 0.95 CoreMark/MHz, BSD-3): https://github.com/stnolting/neorv32
* SERV (125 Artix-7 LUTs, 2.1 kGE, RISCOF compliance, ISC): https://github.com/olofk/serv , https://serv.readthedocs.io/en/latest/ ; Sky130 MPW tape-outs: https://github.com/olofk/subservient , https://foss-eda-tools.googlesource.com/third_party/shuttle/sky130/mpw-004/slot-012
* OpenTitan Earl Grey (feature list): https://opentitan.org/book/hw/top_earlgrey/doc/specification.html ; production and shipping: https://opensource.googleblog.com/2026/03/opentitan-shipping-in-production.html
* Caravel (user area ~3000 × 3600 µm, harness): https://caravel-harness.readthedocs.io/en/latest/ ; management SoC (VexRiscv minimal + debug, peripherals): https://caravel-mgmt-soc-litex.readthedocs.io/en/latest/ ; earlier PicoRV32-based management area: https://github.com/efabless/caravel_mpw-one
* Rocket (RV64, 1.72 DMIPS/MHz): Y. Lee et al., ESSCIRC 2014: https://people.eecs.berkeley.edu/~krste/papers/eos18-esscirc2014.pdf ; Chipyard Rocket docs: https://chipyard.readthedocs.io/en/main/Generators/Rocket.html
* Same-library Sky130 synthesis of PicoRV32 and VexRiscv Min: this repository's commercial comparison (`COMPARISON.md`, §3).
