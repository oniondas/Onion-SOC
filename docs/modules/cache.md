# `icache` / `dcache` — 4 KB direct-mapped caches

Files: `rtl/cache/icache.sv`, `rtl/cache/dcache.sv`, `rtl/mem/sdp_ram.sv`.
Golden model: `model/cache_model.py` (`ICacheModel`, `DCacheModel`).

## 1. Geometry — the address split

Capacity *C* = 4096 B, line *L* = 16 B, direct-mapped (associativity *A* = 1):

```
lines  N = C / (L·A) = 256          index bits  = log2 N = 8
offset    = log2 L    = 4 bits  (addr[3:0], word = addr[3:2])
tag       = 32 − 8 − 4 = 20 bits (addr[31:12])

 31            12 11        4 3  2 1 0
 ┌───────────────┬───────────┬────┬───┐
 │     tag (20)  │ index (8) │word│ b │
 └───────────────┴───────────┴────┴───┘
```
Storage: data 4096 B (1 RAMB36), tag 256×20 bit (1 RAMB18), valid (and dirty) bits as
256 flip-flops each so FENCE.I / reset can clear them in one cycle.

## 2. Why direct-mapped, why 16-byte lines

* **Direct-mapped vs 2-way**: 2-way needs a second tag compare and a way-select mux in the
  load-data path (≈ +1 LUT level on the critical path) and LRU state. For the CoreMark working
  set the measured miss rates are already low (D$: 2.5 % of loads/stores, I$: <1.4 % of fetches,
  see §6), so the CPI gain would be < 0.02. Direct-mapped wins on Fmax and area for v1.
* **Line size**: with AXI-Lite (no bursts) every word costs a separate transaction (2 cycles),
  so miss penalty grows linearly with *L*: `t_miss ≈ 2·(L/4) + 2`. 16 B gives penalty ≈ 10
  cycles while still capturing spatial locality of sequential code. 32 B lines would double the
  penalty with only a small miss-rate gain at 4 KB.

Average memory access time:  `AMAT = t_hit + m·t_miss = 1 + 0.014·10 ≈ 1.14` cycles (I-side, CoreMark).

## 3. Pipeline contract (both caches)

The RAMs are synchronous, so they are read **one edge early**: the core drives `addr_next`
(the address that will be in IF / MEM next cycle) and the tag compare happens on the registered
RAM outputs:

```
           EX→MEM edge                 MEM cycle
addr_next ──► [tag RAM]──tag_rd──►  (tag_rd == addr.tag) ∧ valid[idx] ──► hit
          └─► [data RAM]─data_rd─►  load data (+ store-bypass merge)
```

Because the RAM is *read-first*, a store hit that writes at edge *e* is invisible to a load that
read the same word at *e*. The D-cache keeps a one-entry **store bypass** register
(`byp_widx/byp_data/byp_be`) and merges it into the next cycle's read data. Covered by
`test_dcache.store_load_bypass`.

## 4. I-cache

* Read-only, refill = 4 single-beat AXI-Lite reads, then tag+valid write, then one `REREAD`
  cycle so the RAM output reflects the new line.
* `rd_match`: the core drives `addr_next` speculatively (not waiting for the D-cache stall
  decision, see core.md §5). If the RAM was read at an index ≠ `addr_cur`, the cache reports
  neither hit nor miss for one cycle and the core re-presents the PC.
* FENCE.I clears all valid bits; if a refill is in flight, `kill_fill` prevents that (possibly
  stale) line from being marked valid.
* Fetches from non-cacheable space raise `fault` → instruction access fault.

## 5. D-cache — write-back, write-allocate

FSM:
```
IDLE ─miss, victim dirty─► WB_RD → WB_SEND → WB_RESP (×4) ─► FILL_AR → FILL_R (×4) → REREAD → IDLE
     ─miss, clean───────────────────────────────────────────►
     ─uncached──────────► UNC_SEND → UNC_R / UNC_B → IDLE (unc_done)
     ─FENCE.I───────────► FL_RD → FL_CHK ─dirty─► WB… ─┐  (scan 256 lines)
                                  ▲────────────────────┘
```
* Store hit: 1 cycle, sets `dirty`.
* Miss cost: clean ≈ 10–12 cycles, dirty ≈ 22–26 cycles (4 write-backs + 4 refills).
* Uncached (0x2xxx_xxxx): exactly one AXI-Lite transaction per access, so peripheral side
  effects (FIFO pops) happen exactly once.
* Write-back vs write-through: stores are ~10 % of CoreMark instructions. Write-through over
  AXI-Lite would cost ≥ 2 cycles per store → ≈ +0.2–0.25 CPI. Write-back makes them 1 cycle.

## 6. Measured behaviour (CoreMark, 10 iterations, 3.16 M instructions)

| metric | value |
|---|---|
| D-cache stall cycles | 80.5 k (2.2 % of cycles) |
| I-cache refill bubbles | 44 k (1.2 % of cycles) |

## 7. Verification

* `test_icache`: 6000-fetch stream with loops/far jumps — every word checked, **refill
  sequence identical to the model** (line addresses, order); random FENCE.I; invalidate in the
  middle of a refill (line must be refetched); non-cacheable fault.
* `test_dcache`: 6000 random byte/half/word ops on conflict-heavy addresses + uncached + FENCE.I
  flushes with random AXI back-pressure; every load value and the **entire AXI transaction log**
  must equal `DCacheModel`, and memory must match after a final flush. Plus back-to-back
  store→load bypass test.
