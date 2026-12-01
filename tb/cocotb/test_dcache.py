"""D-cache vs. DCacheModel (write-back, write-allocate): random byte/half/word
loads and stores with conflict-heavy addresses, uncached peripheral accesses
and FENCE.I flushes. Checks every load value, the full AXI transaction log
(order and addresses) and final memory contents after a flush."""
import random
import cocotb
from cocotb.triggers import RisingEdge, ReadOnly, Timer
from common import start, AxiLiteMem
from cache_model import Memory, DCacheModel


class Core:
    """Drives the MEM-stage interface the way rtl/core/core.sv does: while op k
    sits in MEM, `addr_next` already carries op k+1's address (or op k's own
    address when stalled), so back-to-back store→load hazards are exercised."""

    def __init__(self, dut):
        self.d = dut
        dut.req.value = 0
        dut.we.value = 0
        dut.be.value = 0
        dut.addr.value = 0
        dut.wdata.value = 0
        dut.flush.value = 0
        dut.addr_next.value = 0

    async def run(self, ops):
        """ops: list of dicts(addr, we, be, wdata, flush). Returns load data list."""
        d = self.d
        res = []
        if not ops:
            return res
        d.addr_next.value = ops[0]["addr"]
        await RisingEdge(d.clk)
        k = 0
        guard = 0
        while k < len(ops):
            o = ops[k]
            d.req.value = int(not o.get("flush", False))
            d.flush.value = int(o.get("flush", False))
            d.we.value = int(o.get("we", False))
            d.be.value = o.get("be", 0xF)
            d.addr.value = o["addr"]
            d.wdata.value = o.get("wdata", 0)
            await Timer(1, "ns")
            stall = int(d.stall.value)
            nxt = o["addr"] if stall else (ops[k + 1]["addr"] if k + 1 < len(ops) else 0)
            d.addr_next.value = nxt
            await ReadOnly()
            stall = int(d.stall.value)
            if not stall:
                res.append(int(d.rdata.value))
            await RisingEdge(d.clk)
            if not stall:
                k += 1
                guard = 0
            guard += 1
            assert guard < 3000, "D-cache hang"
        d.req.value = 0
        d.flush.value = 0
        return res


def merge(old, new, be):
    for i in range(4):
        if be >> i & 1:
            old = (old & ~(0xFF << 8 * i)) | (new & (0xFF << 8 * i))
    return old


@cocotb.test()
async def lockstep(dut):
    mem = Memory()
    ref_mem = Memory()
    rng = random.Random(31)
    for a in range(0x1000_0000, 0x1001_0000, 4):
        v = rng.getrandbits(32)
        mem.write(a, v)
        ref_mem.write(a, v)
    axi = AxiLiteMem(dut, mem, rng=rng, max_delay=2)
    await start(dut)
    core = Core(dut)
    model = DCacheModel(ref_mem)
    # a few hot lines plus conflicting aliases (same index, different tag)
    hot = [0x1000_0000 + 16 * rng.randrange(256) for _ in range(24)]
    hot += [h + 0x1000 * rng.randrange(1, 15) for h in hot[:12]]
    ops, exp = [], []
    for i in range(6000):
        r = rng.random()
        if r < 0.03:
            addr = 0x2000_0000 + 4 * rng.randrange(16)          # uncached peripheral
        else:
            addr = rng.choice(hot) + 4 * rng.randrange(4)
        if r < 0.005:
            ops.append(dict(addr=0, flush=True))
            model.flush()
            exp.append(None)
        elif rng.random() < 0.4:
            be = rng.choice([0x1, 0x2, 0x4, 0x8, 0x3, 0xC, 0xF])
            wd = rng.getrandbits(32)
            ops.append(dict(addr=addr, we=True, be=be, wdata=wd))
            model.access(addr, we=True, wdata=wd, strb=be)
            exp.append(None)
        else:
            ops.append(dict(addr=addr))
            exp.append(model.access(addr))
    ops.append(dict(addr=0, flush=True))
    exp.append(None)
    model.flush()
    got = await core.run(ops)
    for i, (g, e) in enumerate(zip(got, exp)):
        if e is not None:
            assert g == e, f"op {i} load {ops[i]['addr']:#x}: rtl={g:#x} model={e:#x}"
    assert axi.log == model.bus, "AXI traffic differs from model"
    # v2: cacheable lines move as one 4-beat INCR burst from word 0, uncached accesses as single beats
    for kind, a, ln, bu in axi.bursts:
        if DCacheModel.cacheable(a):
            assert (ln, bu, a & 15) == (3, 1, 0), f"{kind} {a:#x}: expected a line burst"
        else:
            assert ln == 0, f"{kind} {a:#x}: uncached access must be single-beat"
    for a in range(0x1000_0000, 0x1001_0000, 4):
        assert mem.read(a) == ref_mem.read(a), f"memory differs at {a:#x} after flush"
    dut._log.info("hits=%d misses=%d writebacks=%d bus=%d", model.hits, model.misses,
                  model.writebacks, len(axi.log))


@cocotb.test()
async def store_load_bypass(dut):
    """store hit immediately followed by a load of the same word (RAM read-first hazard)."""
    mem = Memory()
    AxiLiteMem(dut, mem)
    await start(dut)
    core = Core(dut)
    a = 0x1000_0040
    ops, exp = [dict(addr=a)], [None]
    v_old = mem.read(a)
    for k in range(50):
        v = (k * 0x01010101) & 0xFFFF_FFFF
        ops += [dict(addr=a, we=True, wdata=v), dict(addr=a),
                dict(addr=a, we=True, be=0x2, wdata=0xAB00), dict(addr=a)]
        exp += [None, v, None, merge(v, 0xAB00, 0x2)]
    got = await core.run(ops)
    for i, (g, e) in enumerate(zip(got, exp)):
        if e is not None:
            assert g == e, f"bypass op {i}: rtl={g:#x} exp={e:#x}"
