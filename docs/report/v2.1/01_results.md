# The v2.1 chip: layout and top level {#layout}

<div class="layout-pair">
<figure><img src="../../figures/layout/core_v21_layout_full.jpg" alt="v2.1 core layout"><figcaption><b>Whole core</b>, 1 007 × 1 018 µm after place-and-route on Sky130 HD, rendered from the final GDS with KLayout (<code>docs/figures/layout/render_layout.py</code>).</figcaption></figure>
<figure><img src="../../figures/layout/core_v21_layout_zoom.jpg" alt="v2.1 core layout, close-up"><figcaption><b>20 × 20 µm at the die centre</b>: standard cells, local interconnect and metal 1 to 3, drawn transparent so the cell rows show under the routing.</figcaption></figure>
</div>

The images are the shipped v2.1 core (`rtl/core/`, top module `core`), taken from RTL through
LibreLane 3.0.17 (OpenLane 2) on the SkyWater 130 nm open PDK with the `sky130_fd_sc_hd`
library: synthesis, floorplan, placement, clock-tree synthesis, timing repair, global and
detailed routing, parasitic extraction, multi-corner static timing, DRC, LVS and antenna
checks. The run used the same SDC as v1, a 10 ns clock target, a core utilisation of 30 % and
a placement density of 40 %. The lower utilisation (v1: 40 / 50) was needed for detailed
routing to converge: the run at the default density still had 11 600 routing violations when
this one finished.

The core is the CPU only: pipeline, branch predictor, register file, multiplier, divider, CSRs,
clock gates and the debug run-control port. Caches, bus and peripherals are not in this
macro; a full-SoC layout is on hold.

| Sign-off item | v1 core (12.5 ns run) | v2.1 core (10 ns run) |
|---|---|---|
| Die | 941 × 952 µm, 0.896 mm² | 1 007 × 1 018 µm, **1.025 mm²** |
| Standard-cell area | 0.536 mm² | **0.502 mm²** (−6 %) |
| Instances, all kinds | 186 080 | 238 205 |
| Flip-flops / clock gates | 4 413 / 0 | 4 596 / 86 |
| Timing-repair buffers | 5 326 | 2 737 (+ 982 hold buffers counted separately) |
| Clock-tree buffers / inverters | – | 970 / 282 |
| Routed wire length | 1.90 m | 2.58 m |
| Vias | 391 049 | 406 874 |
| Worst IR drop | 18 mV | 10.8 mV |
| DRC (Magic, KLayout) / LVS (Netgen) / antenna | 0 / clean / 0 | **0 / clean / 0** |
| Magic vs KLayout GDS XOR | 0 | 0 |

Table: Physical results of the two routed cores. The v2 core was never routed to completion
(its final run did not converge and was stopped; v2.1 supersedes it).

Timing after detailed routing, with parasitics extracted from the routed wires (nominal
extraction corner). Fmax is $1 / (T - \text{WNS})$ from the register-to-register setup slack:

| Corner | Period | Reg-to-reg setup WNS | Fmax | Reg-to-reg hold WNS |
|---|---|---|---|---|
| tt, 25 °C, 1.80 V | 10 ns | −1.119 ns | **89.9 MHz** | +0.319 ns |
| ss, 100 °C, 1.60 V | 10 ns | −11.179 ns | **47.2 MHz** | +0.852 ns |
| ff, −40 °C, 1.95 V | 10 ns | +3.691 ns | 158.5 MHz | +0.114 ns |

Table: v2.1 core, post-route static timing per process corner.

The same numbers for v1 are 87.1 MHz (tt, reg-to-reg, 12.5 ns run) and 46 MHz (ss). Chapter
[Physical design](#physical) gives the full timing picture, including what these numbers do
**not** show: the worst paths overall, the extraction-corner spread, slew violations and clock
skew.

## The whole v2.1 chip {#chip .newpage}

<div class="rotfig"><img src="build/fig/soc_top.svg" alt="OnionSoC v2.1 top-level block diagram"></div>
<p class="rotcap">OnionSoC v2.1, top level (turned to fit the page): the core with its I-cache and D-cache; the AXI4 interconnect with four masters (D-cache, I-cache, DMA, debug system-bus access) and fourteen slaves behind register bridges; interrupt wiring; JTAG debug; reset; chip pins. Only the core is in the layout above.</p>

| Part | v2.1 contents |
|---|---|
| Core | RV32IM + Zba/Zbb, 5 stages, BHT + BTB + RAS, late branches, split multiplier, 34-cycle divider, machine-mode CSRs, 86 clock gates, WFI sleep, debug run control |
| Memory | 4 KB I-cache (critical word first), 4 KB write-back D-cache, 4 KB boot ROM, 64 KB SRAM, 8 KB scratchpad |
| Interconnect | shared-path AXI4 with bursts, 4 masters, 14 slaves, round-robin arbiter, DECERR default slave |
| Peripherals | UART, GPIO, timer, SPI, interrupt controller, I²C, 4-channel PWM, windowed watchdog, 2-channel DMA, MAC accelerator |
| Debug | JTAG TAP and DTM, RISC-V debug module 0.13.2 with system-bus access |

# Three generations compared {#compare}

Every number in this chapter was re-measured on a clean checkout of each generation
(v1 = commit `20616f2`, v2 = `3a910b7`, v2.1 = branch `v2.1`) and matches
`docs/GENERATIONS.md`, where each row names its method. **Type** of evidence:
*sim* = cycle-accurate Verilator simulation of the whole SoC RTL; *synth* = logic synthesis only
(no placement, no wires); *layout* = post-route static timing with extracted parasitics;
*model* = a calculation on top of synthesis and simulation. Nothing has run on an FPGA or on
silicon.

![Six headline metrics per generation. Same-binary CoreMark isolates the hardware from the compiler. The v2 core was not routed, so it has no Fmax.](build/generations.svg){.chart}

## What each version is

![What changed, version by version. This is the only figure in the report that shows more than one version; every block diagram in the following chapters shows v2.1 as it is.](build/changes.svg){.chart}

| | v1 | v2 | v2.1 |
|---|---|---|---|
| Purpose | first complete SoC | features: peripherals, DMA, debug, power | audit: fix v2's measured weak spots, no new features |
| ISA | RV32IM + Zicsr + Zifencei | RV32IM + **Zba + Zbb** + Zicsr + Zifencei | same as v2 |
| Pipeline | 5 stages, EX redirect unregistered (2-cycle mispredict) | registered EX redirect (3 cycles), ID redirect for JAL and returns | + ID redirect for BTB-missed branches, **late branches** resolved in MEM |
| Branch prediction | 256 × 2-bit BHT, 32-entry BTB | + 4-entry return-address stack | BHT direction also used on a BTB miss |
| Multiply | multi-cycle MDU, 1 stall per MUL | single-cycle 33 × 33 in EX | **Booth + carry-save in EX, final add in MEM** |
| Divide | iterative, 34 cycles | same | same |
| Clock gating | none | 86 integrated clock gates, WFI sleep | same |
| Bus | AXI4-Lite, 2 masters | AXI4 bursts, 4 masters, critical-word-first I-cache refill | same |
| Peripherals | UART, GPIO, timer, SPI, interrupt controller, MAC accelerator | + I²C, 4-ch PWM, windowed watchdog, 2-ch DMA, 8 KB scratchpad | same |
| Debug | none | RISC-V debug 0.13.2 over JTAG (OpenOCD + GDB) | same, 2 spec fixes |
| FPGA build | register file and predictor in LUT-RAM | in flops (side effect of clock gating) | **back in LUT-RAM** |

## Performance (sim)

| Metric | v1 | v2 | v2.1 |
|---|---|---|---|
| CoreMark/MHz, each version's published build | 2.713 | 3.218 (+18.6 %) | **3.390** (+5.3 %) |
| CoreMark/MHz, same binary (v2 flags, RV32IM) | 2.965 | 3.145 (+6.1 %) | **3.294** (+4.7 %) |
| CoreMark/MHz, same plain `-O2` binary | 2.713 | 2.714 (+0.0 %) | **2.902** (+6.9 %) |
| Dhrystone DMIPS/MHz (strict `-O2 -fno-inline`) | 0.855 | 0.889 (+4.0 %) | **0.940** (+5.7 %) |
| CPI, CoreMark, published build | 1.176 | 1.169 | **1.110** |
| CPI, CoreMark, same binary | 1.223 | 1.153 | **1.101** |
| Branch mispredict rate, Dhrystone | 23.8 % | 6.3 % | **2.5 %** |
| Branch mispredict rate, CoreMark (same binary) | 13.0 % | 9.1 % | **6.9 %** |
| FIR 16 taps × 256 samples vs software, CPU copies data | 7.84× | 7.93× | 7.39× |
| FIR vs software, best path (DMA, scratchpad, packed) | 7.84× | 32.5× | 30.2× |
| FIR vs software, data in cached SRAM | 7.84× | 26.8× | not re-measured |

Table: CoreMark is 40 iterations with CoreMark's own "Correct operation validated" check. The
v2 flags are `-O3 -funroll-all-loops -fschedule-insns -fsched-pressure`. The FIR speed-up fell
in v2.1 only because the software baseline it is divided by runs faster on the v2.1 core; the
accelerator and DMA are unchanged.

**Where the CoreMark gain comes from.** From v1's published build to v2.1's, CoreMark/MHz rises
by 25 %. Splitting it by cause, using runs of the same binary on different hardware:

![CoreMark/MHz from v1's published build to v2.1's, one bar per cause. Compiler: v1 hardware, `-O2` → v2 flags. v2 hardware: same binary on v1 and v2. Zba/Zbb: v2 hardware, RV32IM → RV32IM + Zba/Zbb. v2.1 hardware: published builds of v2 and v2.1.](build/coremark_steps.svg){.chart}

| Hardware | Binary | CoreMark/MHz | Step |
|---|---|---|---|
| v1 | `-O2`, RV32IM (v1's published build) | 2.713 | |
| v1 | v2 flags, RV32IM | 2.965 | compiler: +9.3 % |
| v2 | `-O2`, RV32IM | 2.714 | v2 hardware at `-O2`: **+0.0 %** |
| v2 | v2 flags, RV32IM | 3.145 | v2 hardware with the v2 flags: +6.1 % |
| v2 | v2 flags, RV32IM + Zba/Zbb (v2's published build) | 3.218 | new instructions: +2.3 % |
| v2.1 | `-O2`, RV32IM | 2.902 | v2.1 hardware at `-O2`: **+6.9 %** |
| v2.1 | v2 flags, RV32IM | 3.294 | v2.1 hardware with the v2 flags: +4.7 % |
| v2.1 | v2 flags, RV32IM + Zba/Zbb (v2.1's published build) | 3.390 | |

The v2 total is $1.093 \times 1.061 \times 1.023 = 1.186$. The point that matters: **on a plain
`-O2` binary v2's hardware was no faster than v1.** Its return-address stack cut mispredicts
(295 k → 240 k), but its single-cycle multiplier turned the old multiply stall into a use stall
(multiply stalls 381 k → 5 k, load/multiply-use stalls 815 k → 1 189 k) and the two cancelled.
v2.1 is the first version whose hardware is faster on the same `-O2` binary, mainly because of
the late branches (chapter [Core](#core)).

## Timing, area and power

| Metric | Type | v1 | v2 | v2.1 |
|---|---|---|---|---|
| Core Fmax, tt 25 °C 1.80 V, register to register | layout | 87.1 MHz | not routed | **89.9 MHz** |
| Core Fmax, ss 100 °C 1.60 V | layout | 46 MHz | not routed | **47.2 MHz** |
| Core Fmax, tt, all paths | layout | 84.8 MHz (flop → I-cache address port) | not routed | 81.6 MHz (debug port → debug port) |
| Core standard-cell area after layout | layout | 0.536 mm² | not routed | **0.502 mm²** |
| Die | layout | 0.896 mm² | not routed | 1.025 mm² (30 % utilisation) |
| Core area, Sky130 HD | synth | 236 523 µm² | 213 920 µm² (−9.6 %) | **212 453 µm²** (−0.7 %) |
| Core flip-flops / clock gates | synth | 4 413 / 0 | 4 528 / 86 | 4 596 / 86 |
| Deepest logic path (Sky130 netlist walk) | synth | | 67 levels (multiplier) | multiplier off the critical path |
| Reg-to-reg critical path, post-global-route, tt | layout est. | | 9.70 ns | **8.36 ns** (−14 %) |
| Core clock-pin energy, CoreMark | model | 203.4 µW/MHz | **40.9 µW/MHz** (−80 %) | not re-measured |

Table: v1's register-to-register Fmax at its own 10 ns run is 86.9 MHz (WNS −1.511 ns), so at
equal clock targets the gain is the same +3 %. The post-global-route row is a quick estimate
(no detailed routing) at a 12.5 ns target; chapter [Physical design](#physical) explains why the
routed gain is much smaller.

## FPGA (synth, Yosys `synth_xilinx`, Artix-7, whole SoC)

| | v1 | v2 | v2.1 |
|---|---|---|---|
| Logic LUTs | 6 982 | 13 916 | **11 344** (−18 % vs v2) |
| Flip-flops | 3 399 | 8 338 | **5 030** (−40 % vs v2) |
| LUT-RAM cells | 468 | 688 | 789 |
| BRAM tiles / DSP48 | 49 / 8 | 49 / 8 | 49 / 8 |

Table: All three columns from the same fixed script `syn/soc_xc7.sh` (the v2 column with the
older script read 14 224 LUTs / 8 337 FFs). Not run through Vivado; the v2 8 KB scratchpad is not
mapped to BRAM by this flow, so v2 and v2.1 are 2 RAMB36 short of a real build.

## Verification

| | v1 | v2 | v2.1 |
|---|---|---|---|
| ISA tests, RTL vs ISS retirement trace match | 50/50 | 71/71 (+21 Zba/Zbb) | **72/72** (+1 late-branch test) |
| Unit test suites (cocotb vs Python models) | 15/15 | 22/22 | 22/22 |
| JTAG debug checks with stock OpenOCD + GDB | – | 35 | **45** |
| Line + branch coverage | 97.9 % | 90.7 % | **98.1 %** |
| Toggle coverage, raw / with documented exclusions | 91.0 % / 99.1 % | 81.6 % / 87.2 % | 90.1 % / 97.8 % |
| Coverage runs merged | 69 | 99 | 101 |
| Bugs found by new checks | | SBA alignment check (debug) | 2 debug-module spec deviations |

## v2.1, change by change

v2.1 changed nothing on the feature list; each change answers a weak spot measured on v2.

| v2 weak spot (measured) | v2.1 change | Result |
|---|---|---|
| 66 % of load-use stalls were a load followed by a branch on the loaded value (4.2 % of all CoreMark cycles) | the branch goes on and is checked one stage later, in MEM | CoreMark 3.251 → 3.389, Dhrystone 0.903 → 0.940 |
| deepest logic: a single-cycle 33 × 33 multiplier in EX, 67 levels | Booth radix-4 + carry-save tree in EX, final add in MEM; MUL's low word still forwarded | reg-to-reg path 9.70 → 8.36 ns (post-global-route), core area −2.8 % at that step |
| 58 % of mispredicts were branches that missed the BTB | ID redirects them to `pc + imm` when the BHT says taken | CoreMark +1.1 %, Dhrystone +1.6 % (with the MUL forward) |
| FPGA size doubled: register file and predictor no longer in LUT-RAM | the FPGA build writes them as plain arrays | −18 % LUTs, −40 % FFs |
| line coverage 90.7 %: the JTAG test never ran on the coverage build | JTAG test on the coverage build, new checks, toggle firmware | 98.1 % line; 2 debug-module bugs fixed |

| Step | CoreMark/MHz | DMIPS/MHz | Core area (µm²) | Flops | riscv-tests |
|---|---|---|---|---|---|
| v2 (`3a910b7`) | 3.218 | 0.889 | 213 920 | 4 528 | 71/71 |
| 1. BTB-missed branches redirect from ID on BHT taken (+ MUL forwarded from MEM, replaced in step 3) | 3.252 | 0.903 | 213 331 | 4 529 | 71/71 |
| 2. FPGA build: register file, BTB, BHT in LUT-RAM | ASIC core unchanged | | 213 331 | 4 529 | 71/71 |
| 3. split multiplier: Booth + carry-save in EX, final add in MEM | 3.251 | 0.903 | 207 280 | 4 588 | 71/71 |
| 4. late branches: load-fed branches resolved in MEM | **3.389** | **0.940** | 210 872 | 4 596 | 72/72 |
| 5. debug-module spec fixes, coverage work | 3.389 | 0.940 | 210 872 | 4 596 | 72/72 |
| 6. MUL low word forwarded from MEM through a 32-bit add | **3.390** | **0.940** | 212 453 | 4 596 | 72/72 |

Table: Published build (v2 flags + Zba/Zbb), 40 iterations. Area is synthesis only.

**Measured and not taken.** Three further ideas were built and measured, then left out:

| Idea | Gain | Why not |
|---|---|---|
| BHT 256 → 1 024 entries | 0 % | aliasing is not the problem |
| BTB 32 → 128 entries | +1.0 % CoreMark | about 5.8 k more flops on the ASIC build |
| Unregistered EX redirect (2-cycle mispredict instead of 3) | +1.3 % CoreMark (3.433), Dhrystone 0.945 | ships only if Fmax × IPC beats the registered core after full layout; that run had not finished when this report was written |

# Where v2.1 is still weak {#weak}

Stated plainly, in order of how much each one matters.

1. **The Fmax gain is small.** Register to register, the routed core went from 87.1 to
   89.9 MHz at tt (+3 %) and from 46 to 47.2 MHz at ss. After global route the critical path had
   shrunk by 14 %; detailed-route parasitics and the lower placement density gave most of it
   back. At the slow corner the core runs at less than half of 100 MHz.
2. **The worst path is the debug port.** Counting every path, the worst tt path runs from a debug
   register-port input to a debug register-port output (81.6 MHz, WNS −2.252 ns). In a core-only
   run those ports get generic I/O delays and no flop on either side; in the SoC they end in
   debug-module flops. It is an artefact of timing the core alone, but it is not proven away
   until the full SoC is routed, and the 24 (ss) and 2 (tt) hold violations are on the same
   port paths.
3. **The layout is not sign-off quality.** At ss there are 15 383 max-slew and 437 max-capacitance
   violations (tt: 1 738 and 38); v1 had 150 slew warnings at tt. The worst setup clock skew at tt is
   2.13 ns, against 0.45 ns for v1. The 86 gated clock trees are the obvious suspect; that is an
   inference that has not been checked path by path. With the pessimistic (max) extraction corner,
   tt register-to-register Fmax is 84.4 MHz, not 89.9.
4. **Toggle coverage is still below v1.** 90.1 % raw and 97.8 % with exclusions, against
   91.0 / 99.1 % for v1. The design is about twice v1's size. The remaining untoggled bits are
   spread over the bus fabric (crossbar and bridge address and response bits) and are left
   visible rather than excluded without a proof. Line coverage (98.1 %) is above v1.
5. **No hardware evidence.** Every result is RTL simulation, synthesis or post-route static
   timing. No FPGA bitstream has been built and nothing has run on a board. FPGA numbers are Yosys,
   not Vivado.
6. **Power is not measured.** The 40.9 µW/MHz clock-pin figure is a lower-bound model of leaf
   clock pins on v2, not re-run on v2.1. The 244 mW from the v2.1 layout is OpenROAD's
   vectorless estimate at 100 MHz with default activity; it ignores clock gating activity and
   cannot be compared with anything.
7. **The full SoC has never been laid out.** Caches, bus, peripherals, DMA and debug module are
   synthesised and simulated only.
