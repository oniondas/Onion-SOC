# v2 block B4: DMA controller (`rtl/periph/dma.sv`)

## Why
v1's MAC accelerator computes a FIR 58× faster than software, but end to end it was
only 7.9× faster. The CPU copied every operand into the accelerator, and every result
back out, one uncached store or load at a time. A DMA moves those blocks with AXI
bursts while the CPU sleeps or works on something else.

## Design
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
  2. **Pack.** One element per clock moves from its source byte offset to its
     destination byte offset:
     * `ro = SINC ? SRC%4 + j·ssz : 4j + SRC%4`
     * `wo = DINC ? DST%4 + j·dsz : 4j + DST%4`

     The destination byte strobes are recorded as it goes. Packing overlaps the
     read: element j moves as soon as the beat holding its last byte has arrived.
  3. **Write.** An incrementing destination uses one INCR burst with byte strobes; a
     fixed destination uses n single writes.
* **Errors.** An error response (RRESP or BRESP not OKAY) stops the channel with
  STATUS.ERR.
* **Coherence is software's job.** The DMA bypasses the write-back D-cache. Before a
  DMA reads SRAM, firmware writes the dirty lines back with `fence.i` (which flushes
  the D-cache), and it must not keep cached copies of a DMA destination.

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
