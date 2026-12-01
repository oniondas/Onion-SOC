# v2 block B4: DMA controller (`rtl/periph/dma.sv`)

## Why
v1's MAC accelerator computes a FIR 58× faster than software, but end to end it was
only 7.9× faster. The CPU copied every operand into the accelerator, and every result
back out, one uncached store or load at a time. A DMA moves those blocks with AXI
bursts while the CPU sleeps or works on something else.

## Design

![DMA block diagram](../figures/dma.svg)

![DMA channel FSM](../figures/fsm_dma.svg)

* **Two channels, one engine.** Channels alternate per block (round-robin), so neither
  can hold the bus for more than one block, which is at most 16 beats each way.
* **Per channel settings:**
  * SRC, DST and COUNT.
  * Element size per side (byte, half or word). A larger source is truncated; a
    smaller one is zero- or sign-extended (SEXT).
  * Incrementing or fixed address per side, so a peripheral data register can be the
    source or destination.

  The size conversion is what lets one DMA program feed the accelerator, which stores
  one int16 per 32-bit word, directly from a packed `int16_t[]`.
* **Per block of n = min(COUNT, 16) elements:**
  1. **Read.** An incrementing source uses one INCR burst over the block's words; a
     fixed source uses n single reads.
  2. **Write-beat datapath (v2.1).** No second buffer. Destination byte p of the block
     belongs to element `j = (p − DST%4) / dsz`, byte `i` of it. Its value is source
     byte `ro_j + i` of the read buffer if `i < ssz`, otherwise the extension byte (the
     sign of byte `ssz−1`, or 0). `ro_j = SINC ? SRC%4 + j·ssz : 4j + SRC%4`. The strobe
     is set for bytes inside the block's element run.
  3. **Write.** An incrementing destination uses one INCR burst with byte strobes; a
     fixed destination uses n single writes.
* **Errors.** An error response (RRESP or BRESP not OKAY) stops the channel with
  STATUS.ERR.
* **Coherence is software's job.** The DMA bypasses the write-back D-cache. Before a
  DMA reads SRAM, firmware writes the dirty lines back with `fence.i` (which flushes
  the D-cache), and it must not keep cached copies of a DMA destination.

## v2.1 rework: area and the FIR path

**Area: the second buffer went.** The first version packed elements one per clock
into a second 64-byte buffer, plus 64 strobe flops. But the SoC bus is shared, with
one transaction in flight at a time, so the write burst can never start before the
read burst has ended. That buffer bought no overlap. Each write beat is now computed
from the read buffer as it leaves. The AXI transaction list and the memory contents
are unchanged: the same golden model and cocotb test pass, and the cycle counts are
identical.

**`BLK` is now a parameter.** The default stays 16; 8 was measured.

| DMA (Sky130 HD tt, synthesis) | Area (µm²) | Flops | 512-word SRAM copy | FIR, scratchpad + packed |
|---|---|---|---|---|
| v2 (pack into a 2nd buffer), BLK 16 | 79 788 | 1 510 | 1 268 cycles | n/a |
| **v2.1, BLK 16 (default)** | **55 047 (−31 %)** | 929 | 1 268 cycles | **1 742 cycles, 32.5×** |
| v2.1, BLK 8 | 37 966 (−52 %) | 673 | 1 472 cycles (+16 %) | 1 832 cycles, 30.9× |

BLK 8 halves the read buffer but doubles the per-transaction overhead on a shared
bus. 16 stays the default; 8 is a one-parameter option if area matters more than
throughput. The rest of the read buffer (512 flops) would be a register-file macro
in a real chip.

**FIR: what the 18.6× was made of.** The first number (3 043 cycles: flush 929, DMA
in 597, engine 995, DMA out 509) had two costs that are not the accelerator's:

* **Cache maintenance.** The samples were in cached SRAM, so `fence.i` had to write
  back the whole dirty D-cache first.
* **Bus beats.** The accelerator holds one int16 per 32-bit word, so 256 samples
  cost 256 write beats on top of 128 read beats.

Two fixes, measured separately (`sw/v2demo`). In every variant the CPU writes the
samples just before the timer starts, as for the software baseline (56 647 cycles,
cached SRAM):

| Variant | Cycles | Speed-up | Flush | DMA in | Engine | DMA out |
|---|---|---|---|---|---|---|
| A: SRAM (cached) + flush, 1 int16 per word | 2 474 | 22.9× | 333 | 602 | 994 | 530 |
| B: SRAM + flush, **packed** | 2 112 | 26.8× | 331 | 408 | 994 | 356 |
| C: **scratchpad** (uncached), 1 per word | 2 133 | 26.6× | 1 | 601 | 993 | 533 |
| **D: scratchpad + packed** | **1 742** | **32.5×** | 1 | 399 | 993 | 343 |

(A is faster than the original 3 043 because only the freshly written samples are
dirty here. The original run also wrote back unrelated dirty data.)

* **Scratchpad** (`soc_top`, 8 KB at 0x2001_0000, uncached): DMA buffers in it need
  no flush and no invalidate. It saves the ~330-cycle write-back of the samples.
* **Packed view** (accelerator CTRL[4] PACK): word i of a buffer window is
  `{e[2i+1], e[2i]}`, the layout of an `int16_t[]` in memory. Samples cross the bus
  2 per beat, and the DMA copies them word for word with no size conversion. It costs
  no datapath: elements 2i and 2i+1 always sit in neighbouring X/W banks of the same
  row, and Y was split into even and odd banks.
* **Neither fix alone reaches 30×; together they do (32.5×).** The engine itself is
  now 57 % of the time (993 of 1 742 cycles), so the remaining ceiling is the engine:
  56 647 / 993 = 57×.

**Honest caveat.** D assumes the producer writes its samples into the scratchpad. A
CPU producing them there pays uncached stores (the producer loop is untimed in every
variant). An ADC or SPI peripheral feeding it by DMA pays nothing extra. Data that
must come from cached SRAM gets variant B, 26.8×.

## Registers (base 0x2000_9000, channel c at +0x20·c)
| Offset | Name | Bits |
|---|---|---|
| 0x00 | CTRL | [0] START (write 1), [1] IRQ_EN, [3:2] SSIZE, [5:4] DSIZE, [6] SINC, [7] DINC, [8] SEXT; reads [0] as BUSY |
| 0x04 | SRC | live address (advances per block); writes ignored while busy |
| 0x08 | DST | as above |
| 0x0C | COUNT | [15:0] remaining elements |
| 0x10 | STATUS | [0] BUSY, [1] DONE (W1C), [2] ERR (W1C) |

`irq = OR over channels of IRQ_EN && (DONE || ERR)`

## Verification
* **Golden model** (`model/dma_model.py`): the element and block semantics, the final
  memory, and the exact AXI transaction list.
* **cocotb** (`tb/cocotb/test_dma.py`), against the burst-capable AXI memory model with
  random ready and valid delays:
  * 60 random single-channel programs covering all 9 size pairs, sign and zero
    extension, fixed and incrementing sides, unaligned start words, and counts around
    block boundaries;
  * 15 two-channel programs that must interleave in the model's round-robin order;
  * register and edge cases: COUNT = 0, and writes ignored while busy.

  The tests compare the AXI transaction list, the whole memory image on a random
  background, and the live SRC, DST and COUNT values.
* **Mutation checks:** turning off sign extension, or shifting one byte element in the
  model, both make the tests fail.
