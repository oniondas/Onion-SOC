"""Register file: x0 hard-wired, write-through bypass, random write/read vs dict model."""
import random
import cocotb
from cocotb.triggers import RisingEdge, ReadOnly, Timer
from common import start


@cocotb.test()
async def random_rw(dut):
    await start(dut, rst_name=None)
    model = [0] * 32
    rng = random.Random(3)
    dut.we.value = 0
    for _ in range(5000):
        we, wa, wd = rng.random() < 0.6, rng.randrange(32), rng.getrandbits(32)
        ra1, ra2 = rng.randrange(32), rng.choice([wa, rng.randrange(32)])
        dut.we.value, dut.wa.value, dut.wd.value = int(we), wa, wd
        dut.ra1.value, dut.ra2.value = ra1, ra2
        await Timer(1, "ns")
        # combinational read sees the in-flight write (write-through)
        cur = list(model)
        if we and wa:
            cur[wa] = wd
        assert int(dut.rd1.value) == cur[ra1]
        assert int(dut.rd2.value) == cur[ra2]
        await RisingEdge(dut.clk)
        model = cur
