"""GPIO: OUT/OE/SET/CLR with byte strobes vs. a Python model, synchronised input
latency (2 FF), rising-edge interrupt pending/W1C/enable."""
import random
import cocotb
from cocotb.triggers import RisingEdge, ReadOnly
from common import start, RegBus


@cocotb.test()
async def registers_and_irq(dut):
    dut.gpio_i.value = 0
    await start(dut)
    bus = RegBus(dut)
    rng = random.Random(61)
    out = 0
    for _ in range(300):
        op = rng.randrange(4)
        v = rng.getrandbits(32)
        if op == 0:
            strb = rng.randrange(1, 16)
            await bus.write(0x00, v, strb)
            for i in range(4):
                if strb >> i & 1:
                    out = (out & ~(0xFF << 8 * i)) | (v & (0xFF << 8 * i))
        elif op == 1:
            await bus.write(0x14, v)
            out |= v
        elif op == 2:
            await bus.write(0x18, v)
            out &= ~v & 0xFFFF_FFFF
        else:
            await bus.write(0x04, v)
            assert await bus.read(0x04) == v
        assert await bus.read(0x00) == out
        assert int(dut.gpio_o.value) == out
    # input synchroniser: value visible in IN after 2 clocks
    dut.gpio_i.value = 0x1234_5678
    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)
    assert await bus.read(0x08) == 0x1234_5678
    # edge interrupts
    await bus.write(0x0C, 0x0000_0101)          # IE pins 0 and 8
    dut.gpio_i.value = 0x0000_0100 | 0x1234_5678 & ~0x101
    for _ in range(4):
        await RisingEdge(dut.clk)
    await ReadOnly()
    assert int(dut.irq.value) == 1
    await RisingEdge(dut.clk)
    assert await bus.read(0x10) == 0x100
    await bus.write(0x10, 0x100)                 # W1C
    assert await bus.read(0x10) == 0
    await ReadOnly()
    assert int(dut.irq.value) == 0
    await RisingEdge(dut.clk)
    dut.gpio_i.value = 0x0000_0002               # pin 1 rises but not enabled; pin 8 falls
    for _ in range(4):
        await RisingEdge(dut.clk)
    assert await bus.read(0x10) == 0
    assert await bus.read(0x0C) == 0x101
    assert await bus.read(0x1C) == 0
