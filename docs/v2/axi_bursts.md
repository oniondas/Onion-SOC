# v2 step 5: AXI4 bursts and critical-word-first I-cache refill

## Why
After step 1 the CoreMark image grew from 14.5 KB to 35.9 KB, so the 4 KB I-cache misses far
more: IF bubbles went from 132 k (v1, 30 it.) to 546 k cycles, 5.5 % of all cycles. In v1 every
line moved as four separate AXI4-Lite transactions (AR, R, AR, R, ...), ≈ 2 cycles per word and
≈ 10 cycles before the line was usable.

## What changed
| Block | v1 | v2 |
|---|---|---|
| `axil_reg_bridge` | single beat | AXI4 burst subset: ARLEN/AWLEN, INCR + WRAP, RLAST/WLAST; one read beat per cycle (beat k+1 is strobed in the cycle beat k is accepted); LEN = 0 has exactly the v1 timing |
| `axil_xbar` | single beat | passes LEN/BURST/LAST, holds the grant until RLAST/B; default slave answers every beat of a burst with DECERR |
| I-cache refill | 4 × (AR + R) | one 4-beat **WRAP** burst starting at the missing word; a 4-word fill buffer serves IF for every word already received (**early restart**), so the core resumes 2 cycles after AR |
| D-cache refill | 4 × (AR + R) | one 4-beat INCR burst |
| D-cache write-back | 4 × (AW+W, B) | one AW + 4 W beats + one B; the data RAM is read one word ahead on each accepted W beat |

WRAP address rule (AXI spec, LEN+1 a power of two): `next = (a & ~M) | ((a + 4) & M)`,
`M = LEN·4`. The bridge, the bus model in `tb/cocotb/common.py` and the I-cache's own word
counter all implement it; the unit tests check the beat order.

## Result
| | after step 4 | after step 5 |
|---|---|---|
| CoreMark/MHz | 3.034 | **3.146** (+3.7 %) |
| CoreMark IF bubbles (30 it.) | 546 468 | 197 381 (−64 %) |
| CoreMark D-cache stall cycles | 26 129 | 19 859 |
| Dhrystone DMIPS/MHz (strict) | 0.879 | 0.881 |
| demo accelerator speed-up (end-to-end) | 7.90× | 7.93× |

No core change, so core area and Fmax are as in step 4. The caches gain a 128-bit fill buffer
and the bridges a few counters (SoC level, not in the core macro).

## Verification
* `test_icache`: every refill must be one 4-beat WRAP burst starting at the model's critical
  word, beats in wrap order; FENCE.I in mid-refill re-fetches the line; random bus delays.
* `test_dcache`: per-beat bus log identical to `DCacheModel`; every cacheable transaction is a
  4-beat INCR burst from word 0, every uncached one a single beat.
* `test_xbar`: two masters, random singles and 2/4-beat INCR and 4-beat WRAP bursts to two
  SRAMs and to unmapped space; RLAST/WLAST on every beat, DECERR on every beat.
* System: riscv-tests 50/50 in ISS lockstep, demo, UART boot loader (115200 Bd), CoreMark CRCs.
