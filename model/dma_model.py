"""DMA controller golden model (v2 block B4).

Two channels share one engine. A channel moves COUNT elements from SRC to DST:
  SSIZE/DSIZE  element size at source / destination: 0 = byte, 1 = half, 2 = word
  SINC/DINC    address increments by the element size (1) or stays fixed (0,
               a peripheral data register)
  SEXT         sign-extend when DSIZE > SSIZE (else zero-extend); a larger
               source is truncated
Size conversion is what lets one DMA program feed the MAC accelerator, whose
buffers hold one int16 per 32-bit word, straight from a packed int16 array.

Engine, per block of n = min(remaining, 16) elements:
  1. read  — incrementing source: ONE INCR burst covering the block's bytes,
             i.e. words [SRC & ~3, ...] (n·ssz bytes, ≤ 16 beats);
             fixed source: n single-beat reads of SRC & ~3
  2. pack  — element j of the block: source byte offset
               ro = SINC ? (SRC%4 + j·ssz) : (4j + SRC%4)
             destination byte offset
               wo = DINC ? (DST%4 + j·dsz) : (4j + DST%4)
             (overlaps the read: element j is packed as soon as the beat that
             holds its last byte has arrived)
  3. write — incrementing destination: ONE INCR burst of the covered words with
             per-byte strobes; fixed destination: n single-beat writes
Channels are served round-robin per block, so a long transfer cannot starve
the other channel for more than one block.
Addresses must be aligned to their element size (low bits are ignored).

The model produces the final memory and the exact list of AXI transactions
(kind, first word address, LEN, BURST) plus each write beat's (data, strobe),
which the cocotb test compares with what the RTL put on the bus.
"""

BLK = 16


class Channel:
    def __init__(self, src, dst, count, ssize=2, dsize=2, sinc=1, dinc=1, sext=0):
        sz = [1, 2, 4]
        self.ssz, self.dsz = sz[ssize], sz[dsize]
        self.src = src & ~(self.ssz - 1)
        self.dst = dst & ~(self.dsz - 1)
        self.rem = count
        self.sinc, self.dinc, self.sext = sinc, dinc, sext


def convert(v, ssz, dsz, sext):
    v &= (1 << 8 * ssz) - 1
    if dsz > ssz and sext and v >> (8 * ssz - 1) & 1:
        v -= 1 << 8 * ssz
    return v & ((1 << 8 * dsz) - 1)


def run_block(ch, mem, bus):
    """One block of channel `ch`: updates mem (Memory: read/write words) and
    appends transactions to `bus`."""
    n = min(ch.rem, BLK)
    # ---- read
    if ch.sinc:
        base = ch.src & ~3
        span = (ch.src % 4 + n * ch.ssz + 3) // 4
        bus.append(("R", base, span - 1, 1))
        rwords = [mem.read(base + 4 * k) for k in range(span)]
    else:
        rwords = []
        for _ in range(n):
            bus.append(("R", ch.src & ~3, 0, 1))
            rwords.append(mem.read(ch.src & ~3))
    rbytes = [w >> (8 * b) & 0xFF for w in rwords for b in range(4)]
    # ---- pack
    if ch.dinc:
        wspan = (ch.dst % 4 + n * ch.dsz + 3) // 4
    else:
        wspan = n
    wbytes = [0] * (4 * wspan)
    wstrb = [0] * (4 * wspan)
    for j in range(n):
        ro = (ch.src % 4 + j * ch.ssz) if ch.sinc else (4 * j + ch.src % 4)
        v = 0
        for b in range(ch.ssz):
            v |= rbytes[ro + b] << 8 * b
        v = convert(v, ch.ssz, ch.dsz, ch.sext)
        wo = (ch.dst % 4 + j * ch.dsz) if ch.dinc else (4 * j + ch.dst % 4)
        for b in range(ch.dsz):
            wbytes[wo + b] = v >> 8 * b & 0xFF
            wstrb[wo + b] = 1
    words = [(sum(wbytes[4 * k + b] << 8 * b for b in range(4)),
              sum(wstrb[4 * k + b] << b for b in range(4))) for k in range(wspan)]
    # ---- write
    if ch.dinc:
        base = ch.dst & ~3
        bus.append(("W", base, wspan - 1, 1, tuple(words)))
        for k, (d, s) in enumerate(words):
            mem.write(base + 4 * k, d, s)
    else:
        for d, s in words:
            bus.append(("W", ch.dst & ~3, 0, 1, ((d, s),)))
            mem.write(ch.dst & ~3, d, s)
    ch.src += n * ch.ssz * ch.sinc
    ch.dst += n * ch.dsz * ch.dinc
    ch.rem -= n


def run(channels, mem):
    """Round-robin over active channels (index order after the last served),
    block by block. Returns the bus transaction list."""
    bus = []
    last = len(channels) - 1
    while any(c is not None and c.rem > 0 for c in channels):
        for k in range(1, len(channels) + 1):
            i = (last + k) % len(channels)
            c = channels[i]
            if c is not None and c.rem > 0:
                run_block(c, mem, bus)
                last = i
                break
    return bus


if __name__ == "__main__":
    import sys, os
    sys.path.insert(0, os.path.dirname(__file__))
    from cache_model import Memory
    m = Memory()
    for k in range(64):
        m.write(0x1000 + 4 * k, (2 * k + 1) << 16 | (0xFFFF - 2 * k))   # int16 pairs
    # 40 int16 (sign-extended) → 40 words, like feeding the accelerator X buffer
    bus = run([Channel(0x1000, 0x8000, 40, ssize=1, dsize=2, sext=1), None], m)
    assert [b[:4] for b in bus] == [("R", 0x1000, 7, 1), ("W", 0x8000, 15, 1),
                                    ("R", 0x1020, 7, 1), ("W", 0x8040, 15, 1),
                                    ("R", 0x1040, 3, 1), ("W", 0x8080, 7, 1)], bus
    assert m.read(0x8000) == 0xFFFFFFFF and m.read(0x8004) == 1
    print("dma_model self-check OK")
