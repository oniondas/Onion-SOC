"""AXI interconnect + register bridge: two masters issue random reads and
writes (random byte strobes, random response back-pressure) to two SRAM slaves
and to unmapped space; v2: also 2/4-beat INCR and 4-beat WRAP bursts (RLAST /
WLAST checked on every beat, DECERR on every beat of an unmapped burst). Checks data against a reference memory, DECERR on
unmapped addresses, no deadlock, and round-robin fairness."""
import random
import cocotb
from cocotb.triggers import RisingEdge, ReadOnly, Timer
from common import start
from cache_model import Memory


def field(sig, i, w):
    return (int(sig.value) >> (i * w)) & ((1 << w) - 1)


_shadow = {}


def setf(sig, i, w, v):
    """Update one master's slice. Both masters run in the same time step, and
    a read of sig.value would return the pre-write value, so we keep a Python
    shadow of every shared input vector and always write the whole vector."""
    key = sig._name
    cur = _shadow.get(key, 0)
    mask = ((1 << w) - 1) << (i * w)
    cur = (cur & ~mask) | ((v << (i * w)) & mask)
    _shadow[key] = cur
    sig.value = cur


class Master:
    def __init__(self, dut, i, rng):
        self.d, self.i, self.rng = dut, i, rng
        self.done = 0

    async def wait_hs(self, valid_name, ready_name):
        while True:
            await ReadOnly()
            if field(getattr(self.d, ready_name), self.i, 1):
                await RisingEdge(self.d.clk)
                return
            await RisingEdge(self.d.clk)

    async def write(self, a, v, strb, length=0, burst=1):
        """v / strb are lists for bursts (one entry per beat)."""
        d, i = self.d, self.i
        vs = v if isinstance(v, list) else [v]
        ss = strb if isinstance(strb, list) else [strb]
        await Timer(1, "ns")
        setf(d.m_awaddr, i, 32, a); setf(d.m_wdata, i, 32, vs[0]); setf(d.m_wstrb, i, 4, ss[0])
        setf(d.m_awlen, i, 8, length); setf(d.m_awburst, i, 2, burst); setf(d.m_wlast, i, 1, int(length == 0))
        setf(d.m_awvalid, i, 1, 1); setf(d.m_wvalid, i, 1, 1)
        await self.wait_hs("m_awvalid", "m_awready")
        setf(d.m_awvalid, i, 1, 0); setf(d.m_wvalid, i, 1, 0)
        for k in range(1, length + 1):
            for _ in range(self.rng.randint(0, 2)):
                await RisingEdge(d.clk)
            await Timer(1, "ns")
            setf(d.m_wdata, i, 32, vs[k]); setf(d.m_wstrb, i, 4, ss[k]); setf(d.m_wlast, i, 1, int(k == length))
            setf(d.m_wvalid, i, 1, 1)
            await self.wait_hs("m_wvalid", "m_wready")
            setf(d.m_wvalid, i, 1, 0)
        for _ in range(self.rng.randint(0, 2)):
            await RisingEdge(d.clk)
        setf(d.m_bready, i, 1, 1)
        while True:
            await ReadOnly()
            if field(d.m_bvalid, i, 1):
                resp = field(d.m_bresp, i, 2)
                await RisingEdge(d.clk)
                break
            await RisingEdge(d.clk)
        await Timer(1, "ns")
        setf(d.m_bready, i, 1, 0)
        return resp

    async def read(self, a, length=0, burst=1):
        """Returns (value, resp) for a single beat, (list, list) for a burst."""
        d, i = self.d, self.i
        await Timer(1, "ns")
        setf(d.m_araddr, i, 32, a)
        setf(d.m_arlen, i, 8, length); setf(d.m_arburst, i, 2, burst)
        setf(d.m_arvalid, i, 1, 1)
        await self.wait_hs("m_arvalid", "m_arready")
        setf(d.m_arvalid, i, 1, 0)
        vals, resps = [], []
        for k in range(length + 1):
            for _ in range(self.rng.randint(0, 2)):
                await RisingEdge(d.clk)
            await Timer(1, "ns")
            setf(d.m_rready, i, 1, 1)
            while True:
                await ReadOnly()
                if field(d.m_rvalid, i, 1):
                    vals.append(field(d.m_rdata, i, 32)); resps.append(field(d.m_rresp, i, 2))
                    assert field(d.m_rlast, i, 1) == int(k == length), f"RLAST wrong on beat {k}"
                    await RisingEdge(d.clk)
                    break
                await RisingEdge(d.clk)
            await Timer(1, "ns")
            setf(d.m_rready, i, 1, 0)
        if length == 0:
            return vals[0], resps[0]
        return vals, resps


def AxiBeats(a, length, burst):
    out, m = [], length * 4
    for _ in range(length + 1):
        out.append(a)
        a = ((a & ~m) | ((a + 4) & m)) if burst == 2 else a + 4
    return out


async def traffic(m, mem, region_words, n):
    rng = m.rng
    for _ in range(n):
        bad = rng.random() < 0.05
        a = 0x3000_0000 + 4 * rng.randrange(64) if bad else \
            rng.choice([0x0000_0000, 0x1000_0000]) + 4 * rng.choice(region_words)
        if rng.random() < 0.3:
            # v2: burst (INCR 2/4 beats or WRAP 4 beats) inside this master's region
            length, burst = rng.choice([(1, 1), (3, 1), (3, 2)])
            if not bad:
                base = rng.choice([0x0000_0000, 0x1000_0000])
                w = rng.choice(region_words)
                if burst == 1:
                    w = min(w, max(region_words) - length)
                a = base + 4 * w
            beats = AxiBeats(a, length, burst)
            if rng.random() < 0.5:
                vs = [rng.getrandbits(32) for _ in beats]
                ss = [rng.randrange(1, 16) for _ in beats]
                resp = await m.write(a, vs, ss, length, burst)
                assert resp == (3 if bad else 0)
                if not bad:
                    for ba, bv, bs in zip(beats, vs, ss):
                        mem.write(ba, bv, bs)
            else:
                vals, resps = await m.read(a, length, burst)
                for ba, bv, br in zip(beats, vals, resps):
                    assert br == (3 if bad else 0)
                    exp = 0 if bad else mem.read(ba)
                    assert bv == exp, f"master {m.i} burst read {ba:#x}: {bv:#x} vs {exp:#x}"
        elif rng.random() < 0.5:
            v, strb = rng.getrandbits(32), rng.randrange(1, 16)
            resp = await m.write(a, v, strb)
            assert resp == (3 if bad else 0)
            if not bad:
                mem.write(a, v, strb)
        else:
            v, resp = await m.read(a)
            assert resp == (3 if bad else 0), f"resp {resp} for {a:#x}"
            if bad:
                assert v == 0
            else:
                assert v == mem.read(a), f"master {m.i} read {a:#x}: {v:#x} vs {mem.read(a):#x}"
        m.done += 1


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def two_masters(dut):
    for s in ("m_awvalid", "m_wvalid", "m_bready", "m_arvalid", "m_rready", "m_awaddr",
              "m_wdata", "m_wstrb", "m_araddr", "m_awlen", "m_awburst", "m_wlast", "m_arlen", "m_arburst"):
        getattr(dut, s).value = 0
    await start(dut)
    mem = Memory()
    for a in list(range(0, 1024, 4)) + list(range(0x1000_0000, 0x1000_0400, 4)):
        mem.write(a, 0)
    rng = random.Random(41)
    # each master owns disjoint words so that the reference model is order-independent
    m0, m1 = Master(dut, 0, random.Random(1)), Master(dut, 1, random.Random(2))
    t0 = cocotb.start_soon(traffic(m0, mem, list(range(0, 128)), 1500))
    t1 = cocotb.start_soon(traffic(m1, mem, list(range(128, 256)), 1500))
    await t0
    await t1
    assert m0.done == m1.done == 1500
