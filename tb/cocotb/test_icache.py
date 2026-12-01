"""I-cache vs. ICacheModel: a fetch stream with loops and jumps; checks every
instruction word, the exact refill traffic, invalidation (FENCE.I) including
invalidation in the middle of a refill, and the non-cacheable fault."""
import random
import cocotb
from cocotb.triggers import RisingEdge, ReadOnly, Timer
from common import start, AxiLiteMem
from cache_model import Memory, ICacheModel


class Mem(Memory):
    def read(self, a):
        return (a * 2654435761 + 0x1234) & 0xFFFF_FFFF    # address-hash content


async def fetch_stream(dut, model, rng, n, inval_prob=0.0, regions=(0x1000_0000,)):
    """Behaves like the IF stage: addr_next (the RAM read address) is driven
    during the cycle, addr_cur takes that value after the clock edge."""
    pc = regions[0]
    dut.addr_next.value = pc
    await RisingEdge(dut.clk)
    dut.addr_cur.value = pc
    done = 0
    stall = 0
    while done < n:
        await Timer(1, "ns")
        nxt = pc
        if int(dut.valid.value):
            got = int(dut.instr.value)
            assert got == model.mem.read(pc), f"pc={pc:#x} rtl={got:#x}"
            model.fetch(pc)
            done += 1
            stall = 0
            r = rng.random()
            if r < 0.80:
                nxt = pc + 4
            elif r < 0.95:
                nxt = max(regions[0], pc - 4 * rng.randrange(1, 40))   # loop back-edge
            else:
                nxt = rng.choice(regions) + 4 * rng.randrange(0, 1000)  # far jump
            nxt &= 0xFFFF_FFFC
        else:
            stall += 1
            assert stall < 200, "I-cache hang"
        inval = rng.random() < inval_prob
        dut.invalidate.value = int(inval)
        if inval:
            model.invalidate()
        dut.addr_next.value = nxt
        await RisingEdge(dut.clk)
        dut.addr_cur.value = nxt
        pc = nxt
    dut.invalidate.value = 0


@cocotb.test()
async def lockstep_traffic(dut):
    dut.invalidate.value = 0
    dut.addr_cur.value = 0x1000_0000      # the core presents a PC during reset
    dut.addr_next.value = 0x1000_0000
    mem = Mem()
    rng = random.Random(21)
    axi = AxiLiteMem(dut, mem, rng=rng, max_delay=3, has_write=False)
    await start(dut)
    model = ICacheModel(mem)
    await fetch_stream(dut, model, rng, 6000, regions=(0x1000_0000, 0x0000_0000))
    refills = len(axi.log) // 4
    dut._log.info("fetches=%d hits=%d misses=%d refills(rtl)=%d", model.hits + model.misses,
                  model.hits, model.misses, refills)
    # v2: one 4-beat WRAP burst per refill, starting at the missing (critical) word
    assert len(axi.bursts) == model.misses, "refill count differs from model"
    for i, ((kind, a, ln, bu), m) in enumerate(zip(axi.bursts, model.miss_crit)):
        assert (kind, ln, bu) == ("R", 3, 2), f"refill #{i}: not a 4-beat WRAP burst"
        assert a == m, f"refill #{i}: rtl first beat {a:#x} model critical word {m:#x}"
    for i in range(0, len(axi.log), 4):
        first = axi.log[i][1]
        base = first & ~15
        exp = [base | ((first + 4 * k) & 15) for k in range(4)]
        assert [a for _, a in axi.log[i:i + 4]] == exp, "line beats not in wrap order"


@cocotb.test()
async def invalidate_random(dut):
    dut.invalidate.value = 0
    dut.addr_cur.value = 0x1000_0000      # the core presents a PC during reset
    dut.addr_next.value = 0x1000_0000
    mem = Mem()
    rng = random.Random(22)
    AxiLiteMem(dut, mem, rng=rng, max_delay=2, has_write=False)
    await start(dut)
    model = ICacheModel(mem)
    await fetch_stream(dut, model, rng, 4000, inval_prob=0.005)


@cocotb.test()
async def invalidate_mid_refill_and_fault(dut):
    dut.invalidate.value = 0
    dut.addr_cur.value = 0x1000_0000      # the core presents a PC during reset
    dut.addr_next.value = 0x1000_0000
    mem = Mem()
    axi = AxiLiteMem(dut, mem, rng=None, has_write=False)
    await start(dut)
    pc = 0x1000_0100
    dut.addr_next.value = pc
    await RisingEdge(dut.clk)
    dut.addr_cur.value = pc
    for _ in range(3):
        await RisingEdge(dut.clk)
    dut.invalidate.value = 1                 # refill in progress → kill_fill
    await RisingEdge(dut.clk)
    dut.invalidate.value = 0
    for _ in range(60):
        await RisingEdge(dut.clk)
    await ReadOnly()
    assert int(dut.valid.value) == 1
    assert len(axi.log) == 8 and len(axi.bursts) == 2, f"line must be fetched twice, got {len(axi.log)} beats"
    await RisingEdge(dut.clk)
    dut.addr_next.value = 0x2000_0000         # peripheral space: not executable
    await RisingEdge(dut.clk)
    dut.addr_cur.value = 0x2000_0000
    await ReadOnly()
    assert int(dut.fault.value) == 1 and int(dut.valid.value) == 0
