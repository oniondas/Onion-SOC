# v2 step 1: an honest compiler build

**Why.** v1 published CoreMark with plain `-O2`. Every vendor CoreMark figure we compare against
(COMPARISON.md) uses tuned flags, and EEMBC allows any flags as long as they are published. This
step changes no hardware: it only measures how much of the gap was the compiler.

**Method.** Same v1 RTL, same Verilator model, GCC 13.2.0 (`riscv64-unknown-elf`, Ubuntu 24.04
package), `-march=rv32im_zicsr -mabi=ilp32`. CoreMark 2K performance run (seed CRC 0xe9f5); a
build counts only if `crclist 0xe714`, `crcmatrix 0x1fd7` and `crcstate 0x8e3a` all match.
Score = iterations / cycles × 10⁶ (CoreMark/MHz). Sweep script: `scripts/cm_flag_sweep.sh`.

| Flags | CoreMark/MHz | CPI | .text (B) | CRCs |
|---|---|---|---|---|
| `-O2` (v1) | 2.706 | 1.179 | 14 540 | ok |
| `-O3` | 2.852 | 1.169 | 21 820 | ok |
| `-O3 -funroll-loops` | 2.891 | 1.232 | 32 564 | ok |
| `-O3 -funroll-all-loops` | 2.953 | 1.224 | 35 924 | ok |
| `-O3 -funroll-all-loops -flto` | 2.788 | 1.257 | 34 408 | ok |
| `-O3 -funroll-all-loops -finline-limit=1000` | 2.879 | 1.342 | 48 752 | ok |
| `-O3 -funroll-all-loops -mtune=sifive-7-series` | 2.901 | 1.241 | 35 888 | ok |
| `-O3 -funroll-all-loops -mtune=size` | 2.925 | 1.223 | 35 796 | ok |
| `-O3 -funroll-all-loops --param max-unroll-times=4` | 2.947 | 1.217 | 30 112 | ok |
| **`-O3 -funroll-all-loops -fschedule-insns -fsched-pressure`** | **2.964** | 1.224 | 35 888 | ok |

(10-iteration sweep. The published run uses 30 iterations, 10.1 M cycles, so CoreMark's own
"≥ 10 s" check passes at 1 tick = 1 µs and it prints *Correct operation validated*:
**2.966 CoreMark/MHz**, CPI 1.223.)

**Reading it bluntly.**
* +9.4 % CoreMark/MHz for zero hardware. The roadmap guessed +5–10 %; this is at the top end.
* Most of it is loop unrolling: fewer taken branches (each one a BTB lookup and a possible
  mispredict) and more independent instructions for the scheduler to hide load-use bubbles with.
  CPI gets *worse* (1.179 → 1.224) because the extra instructions are cheap ones while the
  expensive ones (mispredicts, MUL stalls) do not shrink: the win is in instruction count (−20 %).
* `-fschedule-insns` (pre-RA scheduling, off by default on RISC-V) helps a little because our
  load-use bubble is the largest CPI item; `-fsched-pressure` stops it from adding spills.
* LTO *hurts* (the I-cache is 4 KB; LTO inlines the list/matrix kernels into one large loop).
* Code size grows 2.5× (14.5 → 35.9 KB). It still fits the 64 KB SRAM, but this is the price.

**Dhrystone** (both published, labelled):

| Build | DMIPS/MHz | CPI |
|---|---|---|
| strict `-O2 -fno-inline` (v1 rules) | 0.855 | 1.231 |
| vendor-style `-O3 -funroll-all-loops` (inlining allowed) | 0.899 | 1.304 |

Dhrystone barely moves: its procedures sit in a separate file (`dhrystone_main.c` vs
`dhrystone.c`), so without LTO GCC cannot inline them, and the cost is in calls/returns, which the
return-address stack (step 2) addresses in hardware.
