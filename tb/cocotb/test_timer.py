"""Timer: mtime counting with prescaler, 64-bit compare (incl. carry into HI),
mtip level semantics, msip, register read-back."""
import cocotb
from cocotb.triggers import RisingEdge, ReadOnly
from common import start, RegBus


@cocotb.test()
async def compare_and_prescale(dut):
    await start(dut)
    bus = RegBus(dut)
    await ReadOnly()
    assert int(dut.mtip.value) == 0, "mtimecmp resets to max"
    await RisingEdge(dut.clk)
    t0 = await bus.read(0x10)
    for _ in range(50):
        await RisingEdge(dut.clk)
    t1 = await bus.read(0x10)
    assert 50 <= t1 - t0 <= 54
    await bus.write(0x18, 4)                     # prescale: +1 every 5 clocks
    a = await bus.read(0x10)
    for _ in range(100):
        await RisingEdge(dut.clk)
    b = await bus.read(0x10)
    assert 19 <= b - a <= 22, f"prescaled delta {b - a}"
    await bus.write(0x18, 0)
    # carry from LO into HI
    await bus.write(0x10, 0xFFFF_FFF0)
    await bus.write(0x14, 0)
    for _ in range(30):
        await RisingEdge(dut.clk)
    assert await bus.read(0x14) == 1
    # compare: set cmp just ahead
    await bus.write(0x0C, 0xFFFF_FFFF)
    await bus.write(0x08, 0x0000_0040)
    await bus.write(0x0C, 0x0000_0001)
    await ReadOnly()
    assert int(dut.mtip.value) == 0
    for _ in range(80):
        await RisingEdge(dut.clk)
    await ReadOnly()
    assert int(dut.mtip.value) == 1, "mtip must assert once mtime >= mtimecmp"
    await RisingEdge(dut.clk)
    assert await bus.read(0x08) == 0x40 and await bus.read(0x0C) == 1
    await bus.write(0x0C, 0x10)                  # move compare forward → deassert
    await ReadOnly()
    assert int(dut.mtip.value) == 0
    await RisingEdge(dut.clk)
    await bus.write(0x00, 1)
    await ReadOnly()
    assert int(dut.msip.value) == 1
    await RisingEdge(dut.clk)
    assert await bus.read(0x00) == 1
    assert await bus.read(0x18) == 0
    assert await bus.read(0x1C) == 0
    hi = await bus.read(0x14)
    assert int(dut.mtime.value) >> 32 == hi
