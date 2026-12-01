"""DMA controller vs. the golden model (model/dma_model.py).

The DUT's AXI master talks to the burst-capable AxiLiteMem (random ready and
valid delays). For random channel programs (every SSIZE/DSIZE pair, sign and
zero extension, incrementing and fixed source/destination, unaligned start
words, block-boundary counts) the test compares
  * the exact AXI transaction list (kind, address, LEN, BURST), in order,
  * final memory (random background, so a stray strobe would show),
  * live SRC/DST/COUNT read-back after completion, DONE, irq.
Two channels started together must interleave block by block in the
round-robin order the model predicts."""
import random
import cocotb
from cocotb.triggers import RisingEdge
from common import start, RegBus, AxiLiteMem
from cache_model import Memory
from dma_model import Channel, run, BLK

CTRL, SRC, DST, CNT, ST = 0x00, 0x04, 0x08, 0x0C, 0x10
SRC_BASE, DST_BASE = 0x1000_0000, 0x1000_8000


def fill(mem, ref, rng):
    for a in range(SRC_BASE, SRC_BASE + 0x400, 4):
        v = rng.getrandbits(32)
        mem.write(a, v)
        ref.write(a, v)
    for a in range(DST_BASE - 0x40, DST_BASE + 0x800, 4):
        v = rng.getrandbits(32)
        mem.write(a, v)
        ref.write(a, v)


def rand_channel(rng, k):
    ssize, dsize = rng.randrange(3), rng.randrange(3)
    count = rng.choice([1, 2, 3, 15, 16, 17, 31, 33, rng.randrange(1, 70)])
    sinc = int(rng.random() < 0.85)
    dinc = int(rng.random() < 0.85)
    src = SRC_BASE + 0x200 * k + rng.randrange(0, 0x40) * (1 << ssize)
    dst = DST_BASE + 0x400 * k + rng.randrange(0, 0x20) * (1 << dsize)
    return dict(src=src, dst=dst, count=count, ssize=ssize, dsize=dsize,
                sinc=sinc, dinc=dinc, sext=rng.randrange(2))


def ctrl_word(c, irq=1):
    return 1 | irq << 1 | c["ssize"] << 2 | c["dsize"] << 4 | c["sinc"] << 6 | c["dinc"] << 7 | c["sext"] << 8


async def program(bus, ch, c):
    base = 0x20 * ch
    await bus.write(base + SRC, c["src"])
    await bus.write(base + DST, c["dst"])
    await bus.write(base + CNT, c["count"])


async def wait_idle(dut, bus, chans):
    for _ in range(20000):
        busy = 0
        for ch in chans:
            busy |= (await bus.read(0x20 * ch + ST)) & 1
        if not busy:
            return
    assert False, "DMA hang"


def strip(bursts):
    return [b[:4] for b in bursts]


@cocotb.test()
async def single_channel_random(dut):
    rng = random.Random(77)
    mem, ref = Memory(), Memory()
    axi = AxiLiteMem(dut, mem, rng=rng, max_delay=2)
    await start(dut)
    bus = RegBus(dut)
    for it in range(60):
        fill(mem, ref, rng)
        axi.bursts.clear()
        ch = rng.randrange(2)
        c = rand_channel(rng, 0)
        exp_bus = run([Channel(c["src"], c["dst"], c["count"], c["ssize"], c["dsize"],
                               c["sinc"], c["dinc"], c["sext"]) if i == ch else None
                       for i in range(2)], ref)
        await program(bus, ch, c)
        await bus.write(0x20 * ch + CTRL, ctrl_word(c))
        await wait_idle(dut, bus, [ch])
        st = await bus.read(0x20 * ch + ST)
        assert st == 0b010, f"it {it}: status {st:#x}"
        assert int(dut.irq.value) == 1
        assert strip(axi.bursts) == strip(exp_bus), \
            f"it {it} {c}:\n rtl={strip(axi.bursts)}\n exp={strip(exp_bus)}"
        for a in list(ref.w):
            assert mem.read(a) == ref.read(a), f"it {it} {c}: mem {a:#x} rtl={mem.read(a):#x} exp={ref.read(a):#x}"
        ssz, dsz = 1 << c["ssize"], 1 << c["dsize"]
        assert await bus.read(0x20 * ch + CNT) == 0
        assert await bus.read(0x20 * ch + SRC) == (c["src"] & ~(ssz - 1)) + c["sinc"] * ssz * c["count"]
        assert await bus.read(0x20 * ch + DST) == (c["dst"] & ~(dsz - 1)) + c["dinc"] * dsz * c["count"]
        await bus.write(0x20 * ch + ST, 0x6)
        await RisingEdge(dut.clk)
        assert int(dut.irq.value) == 0
    dut._log.info("60 random single-channel programs OK")


@cocotb.test()
async def two_channels_round_robin(dut):
    rng = random.Random(5)
    mem, ref = Memory(), Memory()
    axi = AxiLiteMem(dut, mem, rng=rng, max_delay=1)
    await start(dut)
    bus = RegBus(dut)
    for it in range(15):
        fill(mem, ref, rng)
        axi.bursts.clear()
        cs = [rand_channel(rng, 0), rand_channel(rng, 1)]
        cs[0]["count"] = rng.randrange(20, 70)
        cs[1]["count"] = rng.randrange(20, 70)
        exp_bus = run([Channel(c["src"], c["dst"], c["count"], c["ssize"], c["dsize"],
                               c["sinc"], c["dinc"], c["sext"]) for c in cs], ref)
        for k in range(2):
            await program(bus, k, cs[k])
        # start both on the same clock edge? the bus writes one per cycle, so
        # channel 0 starts first; the model's RR (last = ch1) also serves ch0 first
        await bus.write(CTRL, ctrl_word(cs[0], 0))
        await bus.write(0x20 + CTRL, ctrl_word(cs[1], 0))
        await wait_idle(dut, bus, [0, 1])
        got = strip(axi.bursts)
        exp = strip(exp_bus)
        # ch0's first block may already be issued before ch1 starts: both orders
        # are legal only for the first decision; the model starts with ch0 too
        assert got == exp, f"it {it}:\n rtl={got}\n exp={exp}"
        for a in list(ref.w):
            assert mem.read(a) == ref.read(a), f"it {it}: mem {a:#x}"
        for k in range(2):
            await bus.write(0x20 * k + ST, 0x6)
    dut._log.info("15 two-channel interleaved programs OK")


@cocotb.test()
async def registers_and_edge_cases(dut):
    mem = Memory()
    axi = AxiLiteMem(dut, mem)
    await start(dut)
    bus = RegBus(dut)
    # COUNT = 0: DONE at once, no bus traffic
    await bus.write(CNT, 0)
    await bus.write(CTRL, 0x3)
    assert (await bus.read(ST)) == 0b010
    assert not axi.bursts
    await bus.write(ST, 0x2)
    # writes while busy are ignored; CTRL reads back config + BUSY
    await bus.write(SRC, SRC_BASE)
    await bus.write(DST, DST_BASE)
    await bus.write(CNT, 200)
    await bus.write(CTRL, 0x2 | 2 << 2 | 2 << 4 | 1 << 6 | 1 << 7 | 1)
    await bus.write(SRC, 0xDEAD_BEEF)
    await bus.write(CNT, 1)
    assert (await bus.read(CTRL)) & 1 == 1
    assert (await bus.read(CTRL)) >> 1 == (0x2 | 2 << 2 | 2 << 4 | 1 << 6 | 1 << 7) >> 1
    assert (await bus.read(SRC)) != 0xDEAD_BEEF
    await wait_idle(dut, bus, [0])
    assert await bus.read(CNT) == 0
    assert await bus.read(SRC) == SRC_BASE + 800
    assert await bus.read(0x14) == 0
