"""Interrupt controller: random source/enable patterns vs. model — pending,
claim (lowest id first), meip, source 0 never pends."""
import random
import cocotb
from cocotb.triggers import RisingEdge, ReadOnly
from common import start, RegBus


@cocotb.test()
async def random_patterns(dut):
    dut.src.value = 0
    await start(dut)
    bus = RegBus(dut)
    rng = random.Random(81)
    for _ in range(400):
        src, en = rng.getrandbits(8), rng.getrandbits(8)
        dut.src.value = src
        await bus.write(0x04, en)
        await RisingEdge(dut.clk)
        pend = src & 0xFE
        act = pend & en
        assert await bus.read(0x00) == pend
        assert await bus.read(0x04) == en
        claim = next((i for i in range(1, 8) if act >> i & 1), 0)
        assert await bus.read(0x08) == claim
        await ReadOnly()
        assert int(dut.meip.value) == int(act != 0)
        await RisingEdge(dut.clk)
    assert await bus.read(0x0C) == 0
