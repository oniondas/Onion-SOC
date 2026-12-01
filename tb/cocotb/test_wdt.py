"""Watchdog vs. the cycle-exact golden model (model/wdt_model.py).

Lockstep every clock (rst_o, irq, read-back) under random register traffic:
good/bad/early kicks, lock attempts, window on/off, debugger halt, flag and
cause clears. Directed checks of the three bite causes, lock, and that the
reset pulse is RST_LEN clocks long and the cause survives it."""
import random
import cocotb
from cocotb.triggers import RisingEdge, ReadOnly, FallingEdge
from common import start
from wdt_model import WDTModel, KEY, RST_LEN

CTRL, LOAD, WIN, WARN, KICK, CNT, ST = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18


class Lockstep:
    def __init__(self, dut):
        self.d, self.m, self.n = dut, WDTModel(), 0
        self.rst_cycles = 0
        for s in ("reg_req", "reg_we", "reg_addr", "reg_wdata", "halt"):
            getattr(dut, s).value = 0
        dut.reg_wstrb.value = 0xF

    async def clock(self, write=None, read=None, halt=0):
        d, m = self.d, self.m
        await FallingEdge(d.clk)
        d.halt.value = halt
        if write is not None:
            d.reg_req.value, d.reg_we.value = 1, 1
            d.reg_addr.value, d.reg_wdata.value = write[0], write[1] & 0xFFFF_FFFF
        elif read is not None:
            d.reg_req.value, d.reg_we.value, d.reg_addr.value = 1, 0, read
        exp_rd = m.read(read) if read is not None else None
        bite = m.step(write, halt)
        await RisingEdge(d.clk)
        d.reg_req.value = 0
        await ReadOnly()
        self.n += 1
        got = (int(d.rst_o.value), int(d.irq.value))
        assert got == m.outputs(), f"cycle {self.n}: rtl rst/irq={got} model={m.outputs()} cnt={m.cnt}"
        self.rst_cycles += got[0]
        if read is not None:
            r = int(d.reg_rdata.value)
            assert r == exp_rd, f"cycle {self.n}: read {read:#x} rtl={r:#x} model={exp_rd:#x}"
            return r
        return bite


@cocotb.test()
async def lockstep_random(dut):
    await start(dut)
    ls = Lockstep(dut)
    rng = random.Random(41)
    bites = {1: 0, 2: 0, 3: 0}
    for scen in range(80):
        load = rng.choice([5, 20, 60, 150])
        for w in ((ST, 0x11), (LOAD, load), (WIN, rng.randrange(load + 1)),
                  (WARN, rng.randrange(load + 1)),
                  (CTRL, 1 | rng.randrange(2) << 1 | (rng.random() < 0.2) << 2 | rng.randrange(2) << 3)):
            await ls.clock(write=w)
        halt = 0
        hang = rng.random() < 0.3          # firmware "hangs": stops kicking
        for _ in range(rng.randrange(50, 400)):
            if rng.random() < 0.02:
                halt ^= 1
            r = rng.random()
            if r < 0.03 and not hang:
                b = await ls.clock(write=(KICK, KEY), halt=halt)
            elif 0.03 <= r < 0.036:
                b = await ls.clock(write=(KICK, rng.getrandbits(32)), halt=halt)
            elif r < 0.04:
                b = await ls.clock(write=(rng.choice([CTRL, LOAD, WIN, WARN]), rng.getrandbits(8)), halt=halt)
            elif r < 0.05:
                b = await ls.clock(write=(ST, rng.choice([1, 0x10, 0x11])), halt=halt)
            elif r < 0.07:
                await ls.clock(read=rng.choice([CTRL, LOAD, WIN, WARN, KICK, CNT, ST, 0x1C]), halt=halt)
                b = 0
            else:
                b = await ls.clock(halt=halt)
            if b:
                bites[b] += 1
    dut._log.info("cycles=%d bites timeout/early/badkey=%s", ls.n, bites)
    assert all(bites.values()), f"every bite cause should occur: {bites}"


@cocotb.test()
async def directed(dut):
    await start(dut)
    ls = Lockstep(dut)
    # timeout after exactly LOAD+1 enabled cycles; reset pulse RST_LEN long
    for w in ((LOAD, 30), (WARN, 10), (CTRL, 0b0011)):
        await ls.clock(write=w)
    n = 0
    while not await ls.clock():
        n += 1
        assert n < 100
    assert n == 30, n
    for _ in range(RST_LEN + 5):
        await ls.clock()
    assert ls.rst_cycles == RST_LEN
    assert (await ls.clock(read=ST)) >> 1 == 1, "cause TIMEOUT must survive"
    assert (await ls.clock(read=CTRL)) & 1 == 0, "bite disables the dog"
    # lock: disabling is ignored, bad key bites
    for w in ((LOAD, 1000), (CTRL, 0b0101)):
        await ls.clock(write=w)
    await ls.clock(write=(CTRL, 0))
    assert (await ls.clock(read=CTRL)) == 0b0101, "LOCK must hold CTRL"
    assert await ls.clock(write=(KICK, KEY ^ 1)) == 3
    # window: kick too early bites, kick inside the window reloads
    for w in ((LOAD, 50), (WIN, 20), (CTRL, 0b1001)):
        await ls.clock(write=w)
    assert await ls.clock(write=(KICK, KEY)) == 2
    for _ in range(RST_LEN + 2):
        await ls.clock()
    await ls.clock(write=(CTRL, 0b1001))
    for _ in range(35):
        await ls.clock()
    assert await ls.clock(write=(KICK, KEY)) == 0
    assert 48 <= await ls.clock(read=CNT) <= 50
    # halt freezes the counter
    c0 = await ls.clock(read=CNT, halt=1)
    for _ in range(20):
        await ls.clock(halt=1)
    assert await ls.clock(read=CNT, halt=1) == c0
