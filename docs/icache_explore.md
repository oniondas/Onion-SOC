# I-cache organisation: direct mapped vs prefetch vs 2-way (measured)

Question: the I-cache is a 4 KB direct-mapped cache with no prefetch. Would a
next-line prefetch buffer or 2-way associativity be worth it?

Method: full-SoC Verilator model (FPGA build, `NOCG=1`), same binaries for every
variant, cycle counts from the simulation-control exit, I-cache counters from a
simulation-only `[icstat]` block in each cache. All seven programs pass on every
variant. Area: Yosys 0.33 `synth_xilinx -family xc7` on the cache alone (Yosys
counts, not Vivado; use them for differences, not absolute numbers). Hit-path
depth: Yosys `abc -lut 6`, LUT levels from RAM output / flip-flop / port to the
`valid` and `instr` outputs.

Variants (`make -C tb/verilator NOCG=1 IC=<x>`, `scripts/icache_explore.sh`):

| build | file | what |
|---|---|---|
| default | `rtl/cache/icache.sv` | 4 KB direct mapped, 16 B lines, critical word first, early restart |
| `IC=PF` | `rtl/cache/icache_pf.sv` | same + one-line (16 B) next-line prefetch buffer beside the cache |
| `IC=2W` | `rtl/cache/icache_2w.sv` | 4 KB 2-way, 128 sets, 1 LRU bit per set |
| (reference) | not kept | 8 KB direct mapped: icache.sv with one more index bit (capacity check) |

## Results

CoreMark (40 iterations, `-O3 -funroll-all-loops`, 34 KB of code):

| variant | cycles | CoreMark/MHz | I-misses to the bus | prefetch hits | I-miss wait cycles |
|---|---|---|---|---|---|
| 4 KB DM (shipped) | 11,926,257 | 3.367 | 79,854 | – | 371,451 (3.1 %) |
| + prefetch buffer | 11,904,459 | 3.373 (+0.2 %) | 23,192 | 52,521 (69 % of 75,712 prefetches) | 351,467 |
| 4 KB 2-way | 11,834,530 | 3.393 (+0.8 %) | 59,274 | – | 278,418 |
| 8 KB DM (reference) | 11,680,972 | 3.438 (+2.1 %) | 24,311 | – | 120,760 |
| perfect I-cache (bound) | ≈11,555,000 | ≈3.47 (+3.2 %) | 0 | – | 0 |

Everything else (cycles; change against the shipped cache):

| program | 4 KB DM | prefetch | 2-way | 8 KB DM |
|---|---|---|---|---|
| tinyml (quick, 50 KB code) | 11,148,937 | −0.01 % | +0.00 % | −0.04 % |
| Dhrystone | 334,406 | −0.04 % | −0.01 % | −0.01 % |
| demo | 138,886 | −0.11 % | 0 | 0 |
| v2demo | 366,516 | −0.11 % | −0.09 % | −0.09 % |
| simdbench | 189,188 | −0.07 % | 0 | 0 |
| clictest | 100,779 | −0.10 % | −0.10 % | −0.10 % |

Cost (cache module only, Yosys xc7):

| variant | LUTs | FFs | block RAM | LUT levels to `valid` / `instr` |
|---|---|---|---|---|
| 4 KB DM | 749 | 303 | 1 RAMB36 + 1 RAMB18 (+6 RAM32M) | 5 / 5 |
| + prefetch buffer | 1,469 (+720) | 600 (+297) | same | 6 / 6 |
| 4 KB 2-way | 1,289 (+540, incl. 34 LUTRAM cells for tags) | 473 (+170) | 2 RAMB18 | 6 / 6 |

None of the v2.2 top-20 Vivado paths at 71.4 MHz starts in the I-cache, so one
more LUT level (≈0.3–0.5 ns with routing on Artix-7) probably does not set
Fmax; this has not been checked in Vivado.

## What the numbers say

1. **The I-cache is not where OnionSoC loses time.** With the shipped cache,
   I-miss stalls are 3.1 % of CoreMark cycles and under 0.1 % of everything
   else. A perfect I-cache would raise CoreMark/MHz from 3.367 to about 3.47.
   The miss penalty is small (≈4.7 cycles per miss) because memory is on-chip
   single-cycle SRAM and the refill is critical-word-first with early restart.
2. **CoreMark misses are capacity misses, not conflicts.** The unrolled hot code
   (matrix_test 5.3 KB, core_bench_list 2 KB, core_bench_state 1.5 KB, crcu32)
   does not fit in 4 KB. Doubling capacity removes 70 % of misses (+2.1 %);
   associativity at the same size removes 26 % (+0.8 %).
3. **The next-line prefetcher is accurate but late.** It turns 66 % of bus
   misses into buffer hits, yet saves only 5 % of the wait cycles. A 4-beat
   burst takes longer to come back than the core needs to execute the 4
   instructions of the line before it, so the core still waits on almost every
   prefetched line, and a demand miss elsewhere waits for a prefetch that is
   holding the bus. To pay off it needs a 2-line stream buffer (prefetch two
   lines ahead) or a 64-bit refill path. It is also the most expensive variant.
4. On the small programs all variants are within noise: their code fits in 4 KB,
   so only compulsory misses remain, which no organisation removes (prefetch
   shaves a few of those, ~0.1 %).

## Verdict

The critique is correct as a description and wrong as a priority. For this SoC
(on-chip SRAM, CPI ≈ 1.1) the best I-side change is capacity: 8 KB direct
mapped costs one more RAMB36 and no extra logic on the hit path, and gives
+2.1 % on CoreMark. 2-way gives +0.8 % for +540 LUTs and one more LUT level;
the one-line prefetcher gives +0.2 % for +720 LUTs. With external (slow)
memory such as SPI flash or DDR the miss penalty grows by 10–50x and the
ranking would change; re-run this experiment then.
