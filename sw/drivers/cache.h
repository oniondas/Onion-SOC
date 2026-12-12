// cache.h — cache maintenance for DMA and self-modifying data (vector table)
//
// The D-cache is write-back: a store may sit in the cache for a long time
// before it reaches SRAM. Two other agents read or write SRAM behind its back:
//   * the DMA engine, which is a separate bus master;
//   * the instruction fetch path (I-cache), which reads the CLIC vector table.
// Neither snoops the D-cache, so software has to keep them coherent.
//
// The core has one maintenance instruction, FENCE.I. In OnionSoC it
//   1. writes every dirty D-cache line back to SRAM ("clean"),
//   2. invalidates the whole D-cache and I-cache,
//   3. refetches the next instruction.
// Cost: about 11 cycles per dirty line plus a constant, so a fully dirty 4 KB
// cache (256 lines) costs about 2 800 cycles, and a clean one about 15.
//
// Rules for DMA (docs/drivers/dma.md has the reasoning):
//   before a DMA reads SRAM:   dcache_clean()      so it sees the CPU's data
//   after a DMA wrote SRAM:    dcache_invalidate() so the CPU does not read
//                              stale lines
//   and never let a dirty line share a 16-byte line with a DMA destination
//   while the DMA runs: the flush would write the old bytes over the new ones.
#ifndef DRV_CACHE_H
#define DRV_CACHE_H

#define DCACHE_LINE 16u

static inline void fence_i(void)           { __asm__ volatile("fence.i" ::: "memory"); }
static inline void dcache_clean(void)      { fence_i(); }
static inline void dcache_invalidate(void) { fence_i(); }
static inline void icache_sync(void)       { fence_i(); }

#endif
