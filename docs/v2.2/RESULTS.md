# v2.2 results: what the "real MCU" features cost and what they bought

All numbers on this page are measured. Simulation numbers come from
`scripts/regress_all.sh` (Verilator, ASIC-style and FPGA-style models, both
pass). FPGA numbers come from Vivado 2026.1 on an Artix-7 35T (Arty A7)
with the `perf` strategy, one full synth + place + route per clock.

## Function

| Milestone | What | Verified by |
|---|---|---|
| M1 | U-mode, 8-entry PMP | riscv-tests 159/159 in M and U mode (trace match with the ISS), `sw/tests/onion/pmp.S`, `tb/cocotb/test_pmp.py` |
| M2 | CLIC (Smclic + Smclicshv draft v0.9) | `sw/clictest` 23 checks, `tb/cocotb/test_clic.py` |
| M3 | PMU: sleep, stop, sleep-on-exit, clock enables | `sw/pmutest` 19 checks, `tb/cocotb/test_pmu.py`, debug-in-stop cases in `scripts/debug_test.py` (47 checks) |
| M4 | Packed SIMD, 37 instructions of P draft 020 | `tb/cocotb/test_simd.py` (262,570 evaluations, int8 exhaustive), decoder sweep (65,536 encodings), `sw/tests/onion/simd.S` (244 checks, trace match), `sw/simdbench` |

| Benchmark | v2.2 | Change from v2.1 |
|---|---|---|
| CoreMark/MHz | 3.367 (CPI 1.117) | −0.7 % (v2.1: 3.390), from the FPGA timing work, not from the v2.2 features (below) |
| DMIPS/MHz | 0.940 | unchanged |
| CLIC interrupt latency | 12 cycles vectored, 10 common entry | new |
| Wake-up from stop / sleep | 4–5 / 6 cycles | new |
| int8 dot product, 64 / 256 elements, SIMD vs RV32IM | 3.4× / 6.3× | new |
| Q15 FIR 16 taps, SIMD vs RV32IM | 4.0× (accelerator, CPU-fed: 5.2×) | new |
| int8 FC layer 64→16, SIMD vs RV32IM | 5.5× | new |
| int8 MNIST CNN, whole inference, SIMD vs RV32IM ([tinyml.md](tinyml.md)) | 4.2× (294 vs 71 inferences/s at 71.4 MHz), 98.85 % accuracy | new |

None of the v2.2 features cost a cycle on existing code. The pipeline changes that
moved traps later (PMP and misalignment taken in MEM) only add a cycle when
the trap actually happens. The 0.7 % CoreMark drop comes from one change in the FPGA
timing baseline the features were built on: the crossbar grant is now registered
(commit 36d09e2, `docs/fpga/v2.2-fpga.md` §3), which adds one cycle per bus transaction (a cache refill burst or an uncached load/store,
not per beat). Same CoreMark binary on each tree: 3.390 on the commit before it, 3.367
from it on, and 3.367 at every v2.2 milestone after it.

## On the real board (Arty A7-35T, 71.4 MHz)

The 71.4 MHz bitstream runs on a real Arty A7-35T (the fpgas.online remote board), with
firmware loaded over UART. Logs: `fpga/vivado/results/v2.2/board_71mhz/`.

| On the board | v2.1 (62.5 MHz) | v2.2-fpga (80.0 MHz) | **v2.2 (71.4 MHz)** |
|---|---|---|---|
| CoreMark/MHz, validated run | 3.390 | 3.367 | **3.367** |
| CoreMark (iterations/s) | 212 | 269 | **240** |
| v1 demo | 9/10 | 10/10 | **10/10** |
| v2 peripheral demo | 15/18 | 16/18 | **16/18** |
| CLIC test | – | – | **pass** (latency 12 vectored / 10 common) |
| PMU test | – | – | **pass** (wake 6 from sleep, 5 from stop; watchdog reset from stop) |
| SIMD bench, bit-exact | – | – | **pass** (3.44× / 6.32× / 4.01× / 5.53×) |
| Tiny ML: int8 MNIST CNN, bit-exact | – | – | **pass** (40/40, 4.16×, 294 inferences/s) |

The board runs take exactly the cycle counts the Verilator model predicts (CoreMark:
11 878 431 cycles for 40 iterations on both). The two v2 demo failures are the I2C EEPROM
page write and read-back: the Arty has no EEPROM on those pins. v2.1's other failures (one in
each demo, "core clock gated") came from WFI being a no-op in the v2.1 FPGA build, which has
no clock gates. Commit 332341c made WFI stall the whole pipeline there, so they pass now.

## FPGA cost (Artix-7 35T, Vivado `perf`)

Commit e09de62 (all of v2.2) against the v2.2-fpga baseline (v2.1 plus the
FPGA timing work, no v2.2 features):

| | Baseline | v2.2 | Change |
|---|---|---|---|
| Highest clock that meets timing | 80.0 MHz | **71.4 MHz** (WNS +0.037 ns) | −8.6 MHz (−11 %) |
| At 76.9 / 80.0 MHz | met / met | WNS −0.537 / −1.146 ns | |
| Slice LUTs | 12,279 | 17,123 (82 % of the 35T) | +4,844 (+39 %) |
| Flip-flops | | 5,935 | |
| DSP48 | | 6 (2 in the SIMD unit) | |
| Global clock buffers | | 10 (PLL → clk + 9 BUFGCE) | |
| Core LUTs | 4,736 | 8,926 | |
| of which csr | 1,485 | 2,732 | +1,247 (PMP CSRs and comparators, CLIC CSRs) |
| of which mul (incl. SIMD lane multipliers) | | 1,177 | |
| simd (lane ALU, CSA) | | 214 + 2 DSP | |
| register file | | 163 (third read port: +22 LUT-RAM) | |
| CLIC / PMU | | 343 / 39 LUTs | |

### How the Fmax got there

| Build | Fmax estimate | What changed | Worst path |
|---|---|---|---|
| M1 | 55.5 MHz | U-mode + PMP, the check in EX | MEM forward → EX → trap target → redirect |
| M2 | 57.6 MHz | trap target moved one cycle later | MEM forward → address adder → PMP/misalign → `exc` → pipeline flush |
| M3 | — | PMP check registered, trapped in MEM | (did not place: 9 BUFGCEs cascaded behind clk's BUFG) |
| M4 | **71.6 MHz**, meets 71.4 | misalignment trapped in MEM too; BUFGCEs fed from the PLL | MEM forward → address adder → PMP comparators → `m_q.pmp_bad` |

The lesson, stated plainly: the first version of every v2.2 feature that
touched the trap logic put a 32-bit adder in front of a decision that fans out
to the whole pipeline. At its worst (M1, 55.5 MHz) that cost 30 % of the clock. The fix each time was the
same trick the v2.1 late branches use: register the decision and act on it one
stage later. Three of those fixes got back two thirds of the loss (55.5 → 71.4 MHz).

## What is left, and what it would take

* **PMP behind the address adder (80 MHz path).** The comparators still sit
  behind the EX adder, now ending at one flop. Next step: compare against the
  registered address in MEM and hold the D-cache request one cycle when PMP is
  enabled for data. That costs a cycle on loads only when a PMP region is
  configured.
* **minstret (71.4 MHz path, 32 levels).** The 64-bit counter's
  increment/decrement is chained behind the commit logic. Splitting it into two
  32-bit halves with a registered carry removes the 19-CARRY4 chain.
* **LUTs.** The SIMD lane multipliers (four 9×9) are in LUTs. Forcing them
  into DSPs (6 used out of 90) would free several hundred LUTs. csr is the other
  big block. Its read mux now covers the 16 PMP CSRs and the CLIC CSRs.
* **Power on the board.** The awake/stop LEDs and the XADC power measurement
  (pmu.md) are not done yet.
