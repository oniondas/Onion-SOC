# OnionSoC v1 — Design and Verification Report

*RV32IM five-stage RISC-V SoC, written from scratch in SystemVerilog. Every block was built as
Python golden model → hand-written RTL → cocotb test against the model.*


> **Reading this in the v2 repository.** This chapter is the v1 report, kept as written: its text
> and numbers describe v1. The block diagrams and FSMs are drawn for the current (v2) design, so
> they also show the v2 blocks (DMA, I²C, PWM, watchdog, scratchpad, debug/JTAG, RAS, clock gating).
> Every v2 change and its measured effect is in `docs/v2/` (Part 5 of the PDF).

---

## 0. Summary

| | Target | Achieved | Status |
|---|---|---|---|
| ISA | RV32IM + Zicsr + Zifencei, M-mode | RV32IM + Zicsr + Zifencei, M-mode | ✅ |
| riscv-tests rv32ui + rv32um | pass | **49 / 49**, each retirement trace identical to the ISS | ✅ |
| CPI, CoreMark | ≤ 1.3 | **1.176** (2.71 CoreMark/MHz) | ✅ |
| CPI, Dhrystone | ≤ 1.3 | **1.231** (0.855 DMIPS/MHz) | ✅ |
| Area (Artix-7) | < 15 k LUTs | **≈ 7.0 k LUTs** (6.7 k logic + 0.33 k LUT-RAM), 3.3 k FF, 20.5 RAMB36-eq, 8 DSP48 | ✅ |
| Fmax, Sky130 | 50–100 MHz | core, **post-route** (OpenLane 2 / LibreLane, sky130_fd_sc_hd): **84.8 MHz** at tt (12.5 ns closes with +0.71 ns slack), ≈ 46 MHz at ss 100 °C/1.60 V | ✅ at tt (§7.3) |
| Physical signoff | DRC/LVS clean | core macro 941 × 952 µm: **DRC 0 (Magic + KLayout), LVS clean (Netgen), antenna 0**, GDS produced | ✅ |
| Fmax, Artix-7 | 100 MHz | **5.59 ns** worst cell-delay path (Yosys STA, no routing) | not place-and-routed: Vivado was not used (the project chose the OpenLane ASIC flow instead) |
| Lint | Verilator clean | `verilator --lint-only -Wall`: 0 warnings (documented waivers in `rtl/lint.vlt`) | ✅ |
| Latches | none | Yosys `proc` + `select -assert-none t:$dlatch t:$adlatch t:$dlatchsr` on the whole SoC (`syn/synth_generic.ys`): 0 latches | ✅ |
| Code coverage | > 90 % | line+branch **97.9 %**, all synthesizable logic ≥ 92 % in every file; toggle **91.2 %** raw, **99.3 %** with documented constant-by-construction exclusions | ✅ (2 files below 90 % line only because of simulation `initial` blocks, §6) |
| SDC | provided | `syn/constraints/soc.sdc` | ✅ |
| Docs | every module | `docs/spec/*`, `docs/modules/*` (what/why, maths, trade-offs, timing) | ✅ |

**CV line.** *Designed a from-scratch RV32IM 5-stage pipelined RISC-V SoC in SystemVerilog:
2-bit BHT + BTB, 4 KB I/D caches, own AXI4-Lite interconnect, UART/GPIO/timer/SPI/interrupt
controller and a fixed-point MAC accelerator. It reaches 2.71 CoreMark/MHz (CPI 1.18) and passes 49/49
riscv-tests in lockstep with a self-written Python ISS. Its core was taken RTL-to-GDSII on Sky130
with OpenLane: 84.8 MHz post-route at the typical corner, and DRC/LVS clean. The SoC uses ≈ 7 k
LUTs on Artix-7, and the accelerator runs a 16-tap FIR 58× faster than software on the core.*

---

## 1. Specification

Taken from the project brief (summarised in `docs/spec/architecture.md §1`):

* **Rules.** Every line is written for this project. Open-source cores (PicoRV32, Ibex, CVA6) were
  used only as benchmark comparisons (§8); no code was copied from them. Third-party code used
  *unmodified as test content*: riscv-tests (ISA test bodies and Dhrystone) and EEMBC CoreMark.
  Both are fetched at pinned commits by `scripts/fetch_third_party.sh` and are not committed.
* **Flow.** Python golden model → SystemVerilog RTL → cocotb tests comparing them. No HLS or Chisel.
* **Scope.** See the table in §0, plus a simulation instruction trace, bare-metal C firmware with
  its own boot code and linker script, and a demo using the UART and the accelerator.
* **Implementation rules.** Single clock domain, synchronous reset, 2-FF synchronisers on external
  inputs. The memory map was written first (`docs/spec/memory_map.md`).

## 2. Architecture

![OnionSoC top-level block diagram](../figures/soc_top.svg)

![core pipeline](../figures/core_pipeline.svg)

![all state machines and their handshakes](../figures/fsm_all.svg)
Full diagram, clocking/reset/CDC and the decision table: [architecture.md](../spec/architecture.md).
Address map and every register: [memory_map.md](../spec/memory_map.md).

**Key decisions** (reasoning in each module doc):

| Decision | Alternative considered | Reason |
|---|---|---|
| Branches resolve in EX (2-cycle penalty) | resolve in ID | ID resolution needs forwarding into ID and puts a comparator on the ID path. With the BTB, correctly predicted taken branches cost 0. |
| Precise traps committed in EX | commit in WB | nothing older than EX can fault in v1, so no reorder buffer is needed |
| Write-back D-cache | write-through | write-through costs ≈ +0.25 CPI over single-beat AXI-Lite |
| MUL 2 cycles, DIV 34 cycles | 1-cycle multiply | Fmax; costs only ≈ 0.03 CPI |
| Shared-path interconnect | full crossbar | the caches rarely miss together; a crossbar costs 2× the muxing for < 1 % CPI |
| Stall-independent I-cache address | stall-gated | took the D-cache hit logic off the I-cache RAM address (critical path) |
| Register-mapped accelerator buffers | DMA | coherence-free for v1; DMA is the first v2 item |

## 3. Module summary

| Module | Doc | Lines | One-line description |
|---|---|---|---|
| `core` | [core.md](../modules/core.md) | 549 | 5-stage pipeline, forwarding MEM/WB → EX, load-use stall, precise traps in EX |
| `decoder`, `regfile`, `alu`, `mdu`, `csr` | [core_units.md](../modules/core_units.md) | 560 | decode + illegal detection; LUT-RAM RF with write-through; shared-adder ALU; 33×33 multiply and restoring divide; M-mode CSRs |
| `bpred` | [bpred.md](../modules/bpred.md) | 104 | 256 × 2-bit BHT + 32-entry full-tag BTB, lookup in IF |
| `icache`, `dcache`, `sdp_ram` | [cache.md](../modules/cache.md) | 464 | 4 KB direct-mapped, 16 B lines; D$ write-back/allocate with store bypass; FENCE.I flush |
| `axil_xbar`, `axil_reg_bridge` | [interconnect.md](../modules/interconnect.md) | 304 | 2 masters × 9 slaves, round-robin, DECERR default slave; one AXI→register bridge per slave |
| `uart`, `gpio`, `timer`, `spi`, `intc`, `fifo`, `sync2`, `simctrl` | [peripherals.md](../modules/peripherals.md) | 638 | 8N1 UART with FIFOs, 32-bit GPIO with edge IRQ, CLINT timer, SPI modes 0–3, PLIC-lite |
| `mac_accel` | [accel.md](../modules/accel.md) | 265 | 4 lanes, banked buffers, 40-bit accumulators, DOT and FIR (CNN correlation), round/saturate/ReLU |
| `sram`, `bootrom`, `soc_top`, firmware | [memory_top_fw.md](../modules/memory_top_fw.md) | 257 | 64 KB SRAM, 4 KB ROM with UART loader, top-level wiring, crt0/linker script/lib |

Total RTL: 3 282 lines in 25 files. Python models: `model/` (ISS, ALU/MDU, cache, branch
predictor, accelerator, UART).

## 4. Verification strategy

![verification flow](../figures/verification_flow.svg)

1. **ISS lockstep.** `model/iss.py` is an architectural RV32IM + Zicsr simulator. For every ISA
   test, the RTL's WB-stage retirement trace (PC, instruction, rd, value) is
   compared line by line with the ISS trace (`scripts/run_isa_tests.py`). Any single wrong
   register write fails, even if the test's own self-check would pass.
2. **Unit tests.** One cocotb test per block (§5), always against the Python model.
3. **System.** Benchmarks with known-good CRCs, a self-checking demo, and UART boot.

Full details: [verification.md](../spec/verification.md).

## 5. Verification results (final RTL)

### 5.1 ISA compliance
| Suite | Result |
|---|---|
| rv32ui (41 tests, `ma_data` excluded, see §9) | 41 / 41 pass, trace identical to the ISS |
| rv32um (8 tests) | 8 / 8 pass, trace identical to the ISS |
| `onion-csr_all` (own directed test: every CSR, WARL masks, illegal-CSR/illegal-SYSTEM/ECALL/EBREAK/misaligned-target/fetch-fault traps, MRET) | pass, trace identical (289 instr.) |

Per-test cycles and instruction counts: `build/isa_results.md` (generated).

### 5.2 Unit tests (cocotb 1.9.2 + Verilator 5.020)
| Test | DUT | What is checked | Result |
|---|---|---|---|
| test_alu | alu | 11 ops × 11×11 corners + 20 k random vs `rv32.alu` | PASS |
| test_mdu | mdu | corners (÷0, overflow) + 3 k random, back-to-back, kill, latency | PASS |
| test_regfile | regfile | 5 k random cycles incl. write-through and x0 | PASS |
| test_decoder | decoder | 128 opcodes × 8 funct3 × 5 funct7 legality vs ISS; 5 k random immediates | PASS |
| test_bpred | bpred | 20 k lookups/updates, cycle-exact vs `BPredModel` | PASS |
| test_icache | icache | 6 k fetches, refill sequence == model, FENCE.I mid-refill, fault | PASS (3 tests) |
| test_dcache | dcache | 6 k random ops, full AXI transaction log == model, flush, store→load bypass | PASS (2) |
| test_xbar | xbar + bridges | 2 masters, random strobes/backpressure, DECERR, fairness | PASS |
| test_uart | uart | bit timing vs line model, loop-back, FIFOs, glitch, overrun, IRQ | PASS (3) |
| test_gpio | gpio | OUT/OE/SET/CLR, 2-FF latency, edge IRQ W1C | PASS |
| test_timer | timer | prescaler, 64-bit compare/carry, mtip level, msip | PASS |
| test_spi | spi | modes 0–3 × MSB/LSB vs behavioural slave, CS, IRQ | PASS |
| test_intc | intc | random sources/enables, claim order, meip | PASS |
| test_fifo | fifo | random push/pop vs deque incl. full/empty misuse | PASS |
| test_accel | mac_accel | 40 random DOT/FIR jobs bit-exact, saturation, cycles, IRQ, W1C | PASS (2) |

All 15 test files / 24 tests pass on the final RTL (`tb/cocotb/logs/summary.md`).

### 5.3 System tests
| Program | Result |
|---|---|
| CoreMark (2K performance run, 10 iterations) | seedcrc 0xe9f5, crclist 0xe714, crcmatrix 0x1fd7, crcstate 0x8e3a: all equal to the published reference values |
| Dhrystone 2.1 (500 runs) | runs to completion. This driver has no built-in result check; core correctness is covered by the ISA lockstep and the CoreMark CRCs |
| `sw/demo` | **DEMO PASSED, 0 failures**: FIR bit-exact vs software, DOT product, 3 timer IRQs, accelerator IRQ via INTC, software IRQ, SPI loop-back, GPIO loop-back, GPIO LED chaser. `scripts/demo.sh` runs it in one command and writes a full-SoC waveform (README, "See it working yourself") |
| `sw/cov/toggle.c` | **TOGGLE TEST PASSED**: register read-back of every CSR and peripheral register at all-ones/0x55…/0xAA…/0, 64-bit counter wrap, full-width SPI/UART dividers, DECERR from unmapped space, cacheable-unmapped refills and write-backs, far-PC fetch faults (§6) |
| UART boot | the demo image is streamed over UART RX at 115200 Bd into the boot ROM loader; checksum echoed and correct, FENCE.I, the demo then passes |

## 6. Coverage

Verilator line+branch and toggle coverage, merged by RTL source point across all unit tests, the
riscv-tests and the system tests (`scripts/coverage_report.py` → `build/coverage.md`).

| RTL file | line+branch | points | toggle (raw) | toggle (excl.) | uncovered lines |
|---|---|---|---|---|---|
| `rtl/accel/mac_accel.sv` | 96.8 % | 61/63 | 95.6 % | 97.5 % | 147, 148 |
| `rtl/bus/axil_reg_bridge.sv` | 92.9 % | 13/14 | 86.0 % | 100.0 % | 82 |
| `rtl/bus/axil_xbar.sv` | 100.0 % | 40/40 | 89.2 % | 99.4 % |  |
| `rtl/cache/dcache.sv` | 98.5 % | 67/68 | 98.8 % | 99.2 % | 294 |
| `rtl/cache/icache.sv` | 100.0 % | 22/22 | 97.0 % | 98.7 % |  |
| `rtl/core/alu.sv` | 92.3 % | 12/13 | 100.0 % | 100.0 % | 54 |
| `rtl/core/bpred.sv` | 100.0 % | 19/19 | 97.4 % | 100.0 % |  |
| `rtl/core/core.sv` | 99.1 % | 107/108 | 95.1 % | 99.9 % | 243 |
| `rtl/core/csr.sv` | 100.0 % | 49/49 | 86.3 % | 100.0 % |  |
| `rtl/core/decoder.sv` | 100.0 % | 43/43 | 95.1 % | 100.0 % |  |
| `rtl/core/mdu.sv` | 95.0 % | 19/20 | 99.8 % | 99.8 % | 113 |
| `rtl/core/onion_pkg.sv` | 100.0 % | 1/1 | – | – |  |
| `rtl/core/regfile.sv` | 100.0 % | 12/12 | 100.0 % | 100.0 % |  |
| `rtl/mem/bootrom.sv` | 66.7 % | 4/6 | 78.8 % | 100.0 % | 30, 33 |
| `rtl/mem/sdp_ram.sv` | 88.9 % | 8/9 | 100.0 % | 100.0 % | 38 |
| `rtl/mem/sram.sv` | 100.0 % | 8/8 | 83.7 % | 100.0 % |  |
| `rtl/periph/fifo.sv` | 100.0 % | 7/7 | 100.0 % | 100.0 % |  |
| `rtl/periph/gpio.sv` | 95.7 % | 22/23 | 92.7 % | 99.7 % | 52 |
| `rtl/periph/intc.sv` | 100.0 % | 16/16 | 52.3 % | 100.0 % |  |
| `rtl/periph/simctrl.sv` | 100.0 % | 7/7 | 35.0 % | 100.0 % |  |
| `rtl/periph/spi.sv` | 100.0 % | 33/33 | 77.9 % | 100.0 % |  |
| `rtl/periph/sync2.sv` | 100.0 % | 3/3 | 100.0 % | 100.0 % |  |
| `rtl/periph/timer.sv` | 95.8 % | 23/24 | 88.9 % | 95.9 % | 55 |
| `rtl/periph/uart.sv` | 95.7 % | 44/46 | 72.0 % | 96.5 % | 115, 146 |
| `rtl/top/soc_top.sv` | 100.0 % | 1/1 | 84.5 % | 99.8 % |  |
| **total** | **97.9 %** | 641/655 | **91.2 %** (9820/10772) | **99.3 %** (9820/9892) | |

Merged from 70 coverage files (15 unit, 5 system, 50 riscv-tests).

**Result.** Line+branch coverage is **97.9 % overall**. **23 of 25 files are ≥ 92 %** and 15 are at
100 %. The two files below 90 % are `bootrom.sv` (66.7 %) and `sdp_ram.sv` (88.9 %). Their uncovered lines
are the `$readmemh` alternatives inside `initial` blocks: each simulation loads the ROM through exactly one
of the two paths. These lines are elaboration-time, not hardware. **All synthesizable logic in every file
is ≥ 92 % covered.** So the "> 90 % per module" target is met for logic, with that stated exception.

Every remaining uncovered line was reviewed:

| Line(s) | What | Why uncovered |
|---|---|---|
| `axil_reg_bridge:82`, `dcache:294`, `mdu:113`, `uart:115,146`, `alu:54`, `gpio:52`, `timer:55` | `default:` arm of a fully enumerated `case` | unreachable by construction (defensive) |
| `core:243` | `SRCA_ZERO` operand select | no instruction in the decoder selects it (LUI uses `ALU_PASSB`), so it is a dead mux arm |
| `mac_accel:147,148` | ReLU clamp inside the `sat()` function | ReLU jobs (≈ 30 % of the 40 random jobs) pass bit-exact. Verilator does not attribute line hits inside this inlined function body, so this is a tool artefact, not untested behaviour |
| `bootrom:30,33`, `sdp_ram:38` | `initial`-block `$readmemh` alternatives | simulation set-up, see above |

**Toggle coverage is 91.2 % raw and 99.3 % after documented exclusions.** The first merge gave
81.6 %. Most of the untoggled bits were data that functional tests never move: the upper halves
of 64-bit counters, configuration registers written with one value, and high address bits. The
system test `sw/cov/toggle.c` drives each of these bits 0 → 1 → 0 on purpose and checks the
read-back values, so it is also a register test:
* it presets `mcycle`/`minstret`/`mtime` near 2⁶⁴ and lets them wrap;
* it sweeps every CSR and peripheral register with all-ones, 0x5555…, 0xAAAA… and zero;
* it runs one SPI byte and one UART character at a 16-bit divider;
* it accesses unmapped addresses, which go through DECERR;
* it accesses cacheable unmapped addresses, so the cache tags hold high address bits and dirty
  write-backs drive them onto the bus;
* it jumps to far PCs, which cause fetch faults and illegal-instruction traps.

The remaining 952 untoggled points are listed per signal below. 880 of them are **constant by
construction**: no test can toggle them. Examples are slave address bits above the slave's decode
window, PC bits 1:0, WARL-zero bits of `mie`/`mip`, the I-cache's tied-off write channel, and
always-OKAY response fields. `scripts/toggle_exclusions.py` lists each rule with its reason, and
the report prints how many points each rule removed. A rule only ever removes *untoggled* points.

The 72 genuine misses are not excluded: they stay in the denominator. Most of them are reachable in
principle but impractical in simulation:
* prescaler bits 31:18 (`timer.pre_cnt`), which would need 2³² cycles;
* accelerator cycle-counter bits 31:11, which would need a 2,048-cycle job;
* UART RX counter bits 15:10, because the testbench never sends at a slow baud rate;
* output index bit 8 (`mac_accel.n_q`), which would need 512 outputs.

The CSR test `sw/tests/onion/csr_all.S` was added to close coverage holes found in the first merge.
It took `csr.sv` from 69 % to 100 % and also covers the fetch-fault, misaligned-jump-target and
illegal-SYSTEM trap paths in `core.sv` and `decoder.sv`.

Toggle exclusions (scripts/toggle_exclusions.py): untoggled bits that are constant by construction. Only untoggled points are ever excluded.

| points | where | why |
|---|---|---|
| 252 | `(reg_addr|addr_q)` in periph/*.sv mem/bootrom.sv mem/sram.sv accel/mac_accel.sv bus/axil_reg_bridge.sv | slave address bits outside the slave's window: the interconnect only routes the slave's own base address to it, so these bits are that base (constant); bits 1:0 are 0 (word bus) |
| 40 | `(s_araddr|s_awaddr|cur_addr|m_araddr|m_awaddr|ic_addr_next|ic_addr_cur|addr_next|addr_cur)` in */*.sv | byte-offset bits of word-aligned bus/fetch addresses: always 0 |
| 41 | `(pc|pc_f|pc_next|pc_plus4|ic_next|bp_target|bpu_pc|upd_pc|pred_target|trap_vector|trap_pc|mepc|mepc_o|mepc_q|ex_redirect_pc|mem_redirect_pc)` in core/*.sv | PC bits 1:0: always 0 without the C extension (mepc/mtvec are WARL-aligned) |
| 51 | `(m_q\.pc|w_q\.pc|mem_redirect_pc)` in core/core.sv | PC of an instruction in MEM/WB: only instructions fetched from ROM (0x0000_0xxx) or SRAM (0x1000_xxxx) get past EX; a fetch anywhere else traps in EX. Upper bits are constant |
| 3 | `m_araddr` in cache/icache.sv | I-cache refills are cacheable addresses only (a[31:29] = 000) |
| 86 | `(m_awaddr|m_wdata)` in top/soc_top.sv bus/axil_xbar.sv | master 1 (I-cache) write channel: the I-cache never writes, these inputs are tied to 0 |
| 4 | `(m_wstrb)` in top/soc_top.sv bus/axil_xbar.sv | as above (I-cache WSTRB) |
| 5 | `(m_awvalid|m_awready|m_wvalid|m_wready|m_bvalid)` in top/soc_top.sv bus/axil_xbar.sv | as above (I-cache AW/W/B handshakes) |
| 5 | `m_araddr` in top/soc_top.sv bus/axil_xbar.sv | I-cache read addresses are cacheable only (a[31:29] = 000) |
| 76 | `(s_bresp|s_rresp)` in top/soc_top.sv bus/axil_xbar.sv bus/axil_reg_bridge.sv | every slave answers OKAY; DECERR comes only from the xbar's internal default slave |
| 26 | `status` in periph/uart.sv | reserved STATUS bits, read as 0 |
| 15 | `reg_rdata` in periph/uart.sv | UART read data bits 30:16: no UART register is wider than 16 bits (bit 31 = RX-empty flag) |
| 16 | `reg_rdata` in periph/spi.sv | SPI registers are at most 16 bits wide |
| 24 | `reg_rdata` in periph/intc.sv | INTC registers are 8 bits wide (8 sources) |
| 32 | `reg_rdata` in periph/simctrl.sv | sim-control reads as 0 by definition |
| 62 | `(exit_code|sim_exit_code)` in periph/simctrl.sv top/soc_top.sv | written once, by the final EXIT store; the simulation then ends |
| 87 | `(mie_q|mip_w|pend)` in core/csr.sv | WARL: only MSI/MTI/MEI (bits 3, 7, 11) exist in mie/mip; the others are hard-wired 0 |
| 1 | `mtvec_q` in core/csr.sv | WARL: mtvec.MODE[1] is hard-wired 0 (direct/vectored only) |
| 4 | `(exc_cause|irq_cause|trap_cause)` in core/*.sv | cause codes are < 16 |
| 29 | `claim` in periph/intc.sv | claim is a source number 0..7 |
| 2 | `(pend_q|active)` in periph/intc.sv | source 0 is 'no interrupt' and never pends |
| 12 | `imm_u` in core/decoder.sv | U-immediate bits 11:0 are 0 by the ISA |
| 2 | `(imm_b|imm_j)` in core/decoder.sv | B/J-immediate bit 0 is 0 by the ISA |
| 2 | `(ctrl\.src_a|d_ctrl\.src_a)` in core/decoder.sv core/core.sv | SRCA_ZERO encoding is never selected by the decoder (see REPORT §6, core:243) |
| 2 | `k_q` in accel/mac_accel.sv | k steps by 4 elements |
| 1 | `ip_q` in periph/gpio.sv | gpio_i[0] is the boot-mode strap, constant on a board |

## 7. Performance

### 7.1 CPI and benchmarks (Verilator, cycle-accurate RTL)

| Benchmark | Score | CPI (timed region) | Branch mispredict | Notes |
|---|---|---|---|---|
| CoreMark 1.0, 10 iter., -O2 | **2.71 CoreMark/MHz** | **1.176** | 11.4 % | 3.13 M instructions |
| Dhrystone 2.1, -O2 -fno-inline | **0.855 DMIPS/MHz** | **1.231** | 23.8 % | 664 cycles/run |

**Where the cycles go (CoreMark, whole run, 3.74 M cycles, 3.16 M instructions):**

| Cause | Cycles | CPI contribution |
|---|---|---|
| base | 3.16 M | 1.000 |
| branch/jump mispredict (2 cycles each) | 74.7 k mispredicts | 0.047 |
| load-use bubbles | 205 k | 0.065 |
| MUL/DIV stalls | 99 k | 0.031 |
| D-cache stalls | 80.5 k | 0.025 |
| I-cache refill bubbles | 44 k | 0.014 |

The largest remaining item is load-use. The second is mispredicts, and on Dhrystone those are
dominated by `ret` because there is no return-address stack (the first v2 fix).

**Accelerator** (16-tap FIR over 256 Q1.15 samples, `sw/demo`):
software on the core takes 56 432 cycles. The accelerator engine alone takes 966 cycles (**58×**).
Including the CPU copying 513 words in and out over uncached AXI-Lite, it takes 7 189 cycles (**7.8×**).
The bus copies dominate, which is the argument for DMA in v2.

### 7.2 Area

**Artix-7** (Yosys 0.71 `synth_xilinx -flatten -abc9`, whole SoC incl. caches, 64 KB SRAM, ROM):

| Resource | Used | xc7a35t | % |
|---|---|---|---|
| LUT (logic) | 6 700 | 20 800 | 32 % |
| LUT as RAM (27 RAM32M + 56 RAM64M) | 332 | 9 600 | 3 % |
| **LUT total** | **≈ 7 030** | | **34 %** |
| FF | 3 343 | 41 600 | 8 % |
| RAMB36 / RAMB18 | 19 / 3 (= 20.5 RAMB36) | 50 | 41 % |
| DSP48E1 | 8 (4 MDU, 4 accelerator) | 90 | 9 % |
| CARRY4 | 285 | | |

The 64 KB SRAM alone is 16 of the RAMB36.

**Sky130 HD** (core only: pipeline, RF, MDU, CSR, BHT/BTB; no caches/SRAM; TT 25 °C 1.8 V):
28 382 cells, **0.251 mm²** cell area. 4 413 flip-flops account for 0.129 mm². Without SRAM
macros, the register file (1 024 bits), BTB (1 792 bits) and BHT (512 bits) are all flops; with
OpenRAM/DFFRAM macros the logic area would roughly halve.

### 7.3 Timing and physical design

**Sky130, post-route (OpenLane 2).** The core (`rtl/core`: pipeline, register file, MDU, CSR,
branch predictor; 4,413 flops) was taken RTL → GDSII with LibreLane 3.0.17 (the OpenLane 2 flow:
Yosys, OpenROAD, Magic, KLayout, Netgen) on sky130A / `sky130_fd_sc_hd`. The design package is
`syn/openlane/` and the results are `syn/openlane/results/`. The runs were done on a 16-vCPU cloud
server.

| Run | Period | Setup WNS (tt) | Setup TNS | Hold WNS (tt) | Setup WNS (ss) | Setup WNS (ff) |
|---|---|---|---|---|---|---|
| SDC v1 | 10 ns | −4.47 | −997.8 | +0.32 | −14.21 | −0.28 |
| SDC v1 | 12.5 ns | −2.55 | −77.8 | +0.30 | −12.21 | +1.51 |
| SDC v1 | 15 ns | −0.89 | −20.7 | +0.32 | −10.59 | +2.82 |
| SDC v2 | 10 ns | −1.85 | −618.1 | +0.32 | −11.80 | +2.21 |
| **SDC v2** | **12.5 ns** | **+0.71** | **0** | **+0.28** | −9.27 | +3.18 |

* **Fmax = 84.8 MHz at the typical corner** (25 °C, 1.80 V): the 12.5 ns run closes with
  +0.71 ns slack, so 1 / 11.79 ns. The 10 ns run gives the same answer (1 / 11.85 ns = 84.4 MHz).
  At the slow corner (100 °C, 1.60 V) it is ≈ 46 MHz. Hold is clean at tt and ff. The ss corner
  has a small hold violation (up to −0.37 ns), which a signoff ECO at that corner would fix.
* **Constraints.** SDC v1 put a 30 % output delay on every port. But `ic_addr_next` and
  `dc_addr_next` are the read addresses of the caches' synchronous RAMs: in the SoC they end at
  a RAM address register, and only bits 11:2 are connected. SDC v2
  (`syn/openlane/core/core.sdc`) budgets those ports as RAM address setup (0.5 ns / 0.8 ns with
  the D-cache's address mux) and false-paths the unconnected bits. All other ports keep 30 %.
* **Critical path.** A pipeline register → forwarding mux → branch compare → redirect → next-PC
  mux → I-cache RAM address. That is 36–38 cell levels, 11.0 ns at tt. The worst
  register-to-register path is ≈ 11.5 ns. The pre-layout ABC estimate (6.07 ns, no wires, no I/O
  budget) was about 2× optimistic; Fmax landed in the low part of the 75–100 MHz range predicted
  in v1.
* **Physical.** Die 941 × 952 µm (0.90 mm²), standard-cell area 0.536 mm² (62 % utilisation,
  including 5.3 k timing-repair buffers), 23.6 k logic cells + 4,413 flops, 1.90 m of wire,
  175 mW at tt (default switching activity).
* **Signoff: DRC 0 (Magic and KLayout), LVS clean (Netgen, 0 unmatched), antenna 0 violating
  nets, Magic/KLayout GDS XOR 0.** The GDS of the 12.5 ns run is kept with the project files
  (20 MB, not committed).
* **Scope.** The caches, SRAM and accelerator buffers need SRAM macros (OpenRAM /
  sky130_sram_macros) to be hardened. As standard-cell flip-flops they would be ≈ 600 k cells.
  The full-chip integration with macros is on the v2 roadmap. The core is the timing-critical
  block, and its Fmax bounds the SoC.
* **Getting to 100 MHz** needs one RTL change: register the fetch redirect, so that the next-PC
  mux no longer depends combinationally on the EX-stage branch compare. That adds one cycle to the
  taken-branch penalty, ≈ +0.02–0.04 CPI on CoreMark (v2 roadmap).

![Core layout, whole die](../figures/layout/core_layout_full.jpg)

*Whole die, metal 1–4: the vertical straps are the power grid; the I/O pins are on the left and
right edges.*

![Core layout, 25 µm crop](../figures/layout/core_layout_zoom.jpg)

*A 25 µm crop at the die centre: rows of sky130_fd_sc_hd standard cells with local routing.*

**FPGA (Artix-7), logic delay only.**

| Flow | Critical path | Delay | What it includes |
|---|---|---|---|
| Artix-7, before fix | D$ tag RAM → hit → stall → `pc_next` → I$ RAM address | 5.79 ns | cell delays from Yosys `cells_sim` specify blocks, **no routing** |
| Artix-7, after fix | I$ tag RAM → tag compare → fetch valid → `ic_next` → I$ RAM address | **5.59 ns** | same |

On 7-series, routing usually adds about as much again as the logic delay, so the post-route
estimate is ≈ 9–11 ns, and 100 MHz on Artix-7 is marginal. Vivado was not run: the project chose
the OpenLane ASIC flow instead. Pre-layout Sky130 ABC estimates (8.71 ns with ripple-carry, 6.07 ns
with Kogge-Stone adders) are kept in `syn/reports/` for comparison with the post-route result
above.

**Critical-path fix (done).** The first STA showed the D-cache hit/stall logic driving the I-cache
RAM address. The I-cache address is now computed from stall-independent versions of every
redirect (`*_u` signals); a speculative read is detected with `rd_match` and costs one cycle when
it was wrong. Measured cost: CoreMark CPI unchanged (1.176). Uncached accesses got one cycle
slower, which is visible in the accelerator end-to-end number (8.5× → 7.8×).

## 8. Comparison

| | **OnionSoC v1** | PicoRV32 | Ibex "small" | Ibex "maxperf" |
|---|---|---|---|---|
| ISA | RV32IM | RV32IMC (configurable) | RV32IMC | RV32IMC |
| Pipeline | 5-stage, BHT+BTB | multi-cycle, no pipeline | 2-stage | 3-stage, branch target ALU |
| CPI | **1.18** (CoreMark) / **1.23** (Dhrystone) | ≈ 4 (Dhrystone 4.1) | — | — |
| CoreMark/MHz | **2.71** | — | 2.47 | 3.13 |
| DMIPS/MHz | **0.855** | 0.516 | — | — |
| Area | ≈ 7.0 k LUT (whole SoC) | 750–2 000 LUT (core) | 26.6 kGE | 32.5 kGE |
| Fmax | not measured post-route (§7.3) | 250–450 MHz (7-series, Vivado) | — | — |

Sources: PicoRV32 README (YosysHQ/picorv32), Ibex README (lowRISC/ibex). These are reported
numbers, not re-measured here.

Reading the comparison fairly:
* OnionSoC has **≈ 3.4× PicoRV32's IPC**. PicoRV32 is designed for minimum area and maximum Fmax,
  so it will clock much higher and is several times smaller.
* CoreMark/MHz is **above Ibex small and below Ibex maxperf**. Ibex has the C extension, a
  single-cycle multiplier (maxperf) and years of tuning. OnionSoC's lead over Ibex small comes from
  the BTB and the caches; the gap to maxperf is mostly the 2-cycle MUL, load-use and the missing RAS.
* The area numbers are in different units (FPGA LUTs for a whole SoC vs. kGE for a core) and are
  not directly comparable.

## 9. Known limitations (v1)

1. **Physical design covers the core only** (§7.3). The SoC around it needs SRAM macros. Sky130 post-route Fmax is 84.8 MHz (tt) and 46 MHz (ss), not 100 MHz. Artix-7 timing is logic-delay only (no Vivado run).
2. **Misaligned data access traps** (cause 4/6) instead of being emulated. The rv32ui `ma_data` test
   expects hardware or emulated support and is therefore excluded. This is legal per the spec, but
   it is a difference from a full software stack.
3. **Bus errors are not reported** to the core. DECERR from the interconnect returns 0 or drops the write
   but does not raise an access-fault exception (fetch faults from non-cacheable space do).
4. **No return-address stack.** Dhrystone mispredicts 23.8 %, mostly on `ret`.
5. **No DMA.** The accelerator's end-to-end speed-up is bus-bound (7.8× vs 58× engine-only).
6. **AXI4-Lite single-beat only**: cache refills are 4 separate reads.
7. **Single shared interconnect path**: one transaction at a time.
8. **INTC**: fixed priority, no threshold or claim/complete handshake (level-sensitive sources only).
9. **UART**: no framing-error flag; TX output is a 2:1 mux of two flops (not a single flop).
10. **CoreMark run length**: 10 iterations (≈ 37 ms at 100 MHz) instead of the ≥ 10 s that CoreMark
    requires for a reportable score. That is why CoreMark prints "Errors detected"; the CRCs are correct.
    Running 10 s in RTL simulation would take hours, and IPC is steady after the first iteration.
11. **Coverage**: see §6 for the modules and lines that are not covered and why.
12. **Machine mode only.** No U-mode, PMP or MMU.

## 10. Roadmap

| v2 item | Why / expected gain |
|---|---|
| 4-entry return-address stack | Dhrystone mispredict 23.8 % → ≈ 5 %, ≈ −0.05 CPI |
| DMA engine + AXI4 bursts | accelerator end-to-end 7.8× → close to 58×; cache refill 10 → ≈ 6 cycles |
| Radix-4 SRT divider, single-cycle multiplier option | Dhrystone −7 % cycles |
| Full crossbar (when DMA adds a third master) | concurrency between CPU and DMA |
| Bus-error exceptions, misaligned-access support | full riscv-tests compliance (`ma_data`) |
| Registered fetch redirect | Sky130 tt Fmax 85 → ≈ 100 MHz for +0.02–0.04 CPI |
| Full-chip OpenLane with OpenRAM / sky130_sram macros, ss-corner hold ECO; Vivado P&R on Arty A7 | whole-SoC GDS and measured FPGA Fmax |
| Programmable-priority PLIC, I2C, PWM, Ethernet MAC | peripheral coverage |
| JTAG debug module (RISC-V debug spec 0.13) | hardware bring-up |
| U-mode + PMP, then Sv32 MMU → Linux | software ecosystem |
| F and V extensions | DSP/ML workloads (V supersedes part of the MAC accelerator) |
| Multicore with coherent caches (MSI/MESI snooping) | throughput |
| Clock and power gating of the accelerator and caches | power |

## 11. Reproducing

```
scripts/fetch_third_party.sh                     # riscv-tests, CoreMark at pinned commits
make -C sw/bootrom && make -C sw/tests && make -C sw/demo
make -C sw/bench/coremark && make -C sw/bench/dhrystone
make -C tb/verilator && make -C tb/verilator COVERAGE=1
python3 scripts/run_isa_tests.py                 # riscv-tests vs ISS
python3 scripts/run_system_tests.py              # demo, UART boot, CoreMark, Dhrystone
(cd tb/cocotb && python3 run_all.py)             # unit tests
SIM_OBJ=obj_dir_cov python3 scripts/run_system_tests.py
SIM_OBJ=obj_dir_cov python3 scripts/run_isa_tests.py
python3 scripts/coverage_report.py               # → build/coverage.md
cd syn && yowasp-yosys synth_xc7.ys && yowasp-yosys sta_xc7.ys
cd syn && yowasp-yosys synth_sky130_core.ys && yowasp-yosys sky130_core_blif.ys && ./sky130_timing.sh
```
Tools: Verilator 5.020, cocotb 1.9.2, Python 3, riscv64-unknown-elf-gcc 13, Yosys 0.71
(YoWASP), ABC (yosys-abc), Sky130 HD liberty `tt_025C_1v80` (fetched into `syn/pdk/` by `fetch_third_party.sh`, Apache-2.0).
