# v2 step 3: pipelined multiply

**v1:** every MUL/MULH* went through the multi-cycle MDU: product registered after one EX
cycle, result muxed out in the next, so each multiply held the pipeline for one cycle
(CoreMark 30 it.: ≈ 282 k of 286 k MDU stall cycles were multiplies).

**v2 (`rtl/core/mul.sv`, `core.sv`):** the same 2-cycle split, carried by the pipeline:

* EX: one 33 × 33 signed multiply (`mul.sv`) of the forwarded operands. The 64-bit product is
  written into EX/MEM using the `result` (low word) and `addr` (high word) fields, which a
  multiply does not otherwise use, so **no new pipeline flops** (2 flag bits only).
* MEM: select low/high word, in the same mux that already selects load data.
* A multiply now behaves like a load: the existing load-use interlock gives one bubble only if
  the very next instruction reads the result; otherwise there is no stall at all. MEM→EX
  forwarding is disabled for it (as for loads) so the hi/lo select never sits on the forwarding
  path, which is the core's critical path.
* The multiplier path (forward muxes → multiplier → flop) is v1's path plus one 2:1 mux at the
  flop input. The divider stays iterative in `mdu.sv` (now divide-only, so its own multiplier
  copy is gone).

| | after step 2 | after step 3 |
|---|---|---|
| CoreMark/MHz | 2.996 | **3.081** (+2.8 %) |
| CoreMark MDU stall cycles (30 it.) | 285 722 | 3 468 (divides only) |
| CoreMark load-use bubbles | 609 069 | 611 149 (+2 080: dependent multiplies) |
| Dhrystone DMIPS/MHz (strict) | 0.889 | 0.890 (it is divide-bound: 19 754 divide stall cycles) |
| Core synth area | 249 731 µm² | see `docs/v2/RESULTS.md` |

Verification: new `test_mul` (all four ops, corner operands × corner operands, 20 000 random
pairs vs `rv32.mdu`); `test_mdu` now divide-only plus kill-in-flight; rv32um 8/8 in ISS
lockstep (their `*_DEST_BYPASS` / `*_SRC*_BYPASS` cases exercise the new interlock with 0, 1
and 2 instructions between producer and consumer); CoreMark CRCs.
