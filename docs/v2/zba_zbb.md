# v2 step 6: Zba + Zbb bit-manipulation

**What:** the ratified Zba (sh1add/sh2add/sh3add) and Zbb (andn, orn, xnor, clz, ctz, cpop,
min/max[u], sext.b/h, zext.h, rol/ror/rori, orc.b, rev8) extensions, RV32 subset.
Golden model first (`model/rv32.py: bmu(), decode_zb()`, used by the ISS), then
`rtl/core/bmu.sv` + decoder table, then tests.

**Design choices** (details in the `bmu.sv` header):
* A separate unit whose result only joins the EX result mux. The ALU output also forms the
  load/store address (EX → D-cache RAM address), so nothing is added in front of it.
* MIN/MAX reuse the branch comparator that exists anyway (one 32-bit mux each way).
* ROL/ROR/RORI share one 64-bit funnel shifter; CTZ is CLZ of the bit-reversed operand.
* SH*ADD has its own adder (keeps the ALU adder path unchanged).

**Result:**

| | step 5 (`rv32im`) | step 6 (`rv32im_zba_zbb`) |
|---|---|---|
| CoreMark/MHz (v2 flags) | 3.146 | **3.217** (+2.3 %) |
| CoreMark instructions (30 it.) | 8 292 324 | 7 996 785 (−3.6 %) |
| CoreMark CPI | 1.155 | 1.172 |
| CoreMark `.text` | 35 888 B | 34 308 B |
| Dhrystone strict / vendor-style | 0.881 / 0.904* | 0.889 / 0.919 |
| Core synth area | 249 750 µm² | 251 938 µm² (+0.9 %) |

\* not separately measured at step 5; 0.899 at step 1.

Blunt: the roadmap guessed +0.10–0.15 CoreMark/MHz; measured **+0.07**. GCC 13 uses Zba/Zbb
mostly for `sh*add` address arithmetic and `zext.h`/`andn` in the CRC and state-machine code;
CPI rises a little because the removed instructions were cheap single-cycle ones.

**Verification:** riscv-tests `rv32uzba` (3) and `rv32uzbb` (18) in ISS lockstep (71/71 total);
`test_bmu` (all 20 ops × corner operands × all shift amounts + 20 000 random vs `rv32.bmu`);
`test_decoder` sweep extended with the Zb funct7/imm values, every encoding must map to the
model's op. misa is unchanged (the B letter would also require Zbs).
