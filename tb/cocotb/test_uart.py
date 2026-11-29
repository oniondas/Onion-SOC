"""UART: TX bit timing vs. the 8N1 line model, TX→RX loop-back of random bytes,
FIFO full/empty flags, RX glitch rejection, overrun and interrupt behaviour."""
import random
import cocotb
from cocotb.triggers import RisingEdge, ReadOnly, Timer
from common import start, RegBus
from uart_model import encode

TX, RX, ST, CTRL, DIV = 0x00, 0x04, 0x08, 0x0C, 0x10


async def loopback(dut, enable):
    while True:
        await RisingEdge(dut.clk)
        if enable[0]:
            dut.rx_i.value = int(dut.tx_o.value)


@cocotb.test()
async def tx_waveform(dut):
    dut.rx_i.value = 1
    await start(dut)
    bus = RegBus(dut)
    div = 5
    await bus.write(DIV, div)
    await bus.write(TX, 0xA5)
    # capture the line until idle
    line = []
    started = False
    for _ in range(12 * (div + 1)):
        await ReadOnly()
        v = int(dut.tx_o.value)
        started |= v == 0
        if started:
            line.append(v)
        await RisingEdge(dut.clk)
    exp = encode(0xA5, div + 1)
    assert line[:len(exp)] == exp, "TX waveform differs from 8N1 model"


@cocotb.test()
async def loopback_random(dut):
    dut.rx_i.value = 1
    await start(dut)
    en = [True]
    cocotb.start_soon(loopback(dut, en))
    bus = RegBus(dut)
    await bus.write(DIV, 7)
    await bus.write(CTRL, 0x7)                      # tx, rx, rx irq
    rng = random.Random(51)
    data = [rng.getrandbits(8) for _ in range(64)]
    got = []
    for i in range(0, len(data), 8):
        for b in data[i:i + 8]:
            await bus.write(TX, b)
        st = await bus.read(ST)
        assert not (st & 2), "TX FIFO should not be empty right after pushes"
        while len(got) < i + 8:
            v = await bus.read(RX)
            if not v >> 31:
                got.append(v & 0xFF)
    assert got == data
    st = await bus.read(ST)
    assert st & 2 and not st & 4, f"status {st:#x}: expect tx_empty and no rx data"
    await ReadOnly()
    assert int(dut.irq.value) == 0


@cocotb.test()
async def full_overrun_irq_glitch(dut):
    dut.rx_i.value = 1
    await start(dut)
    en = [True]
    cocotb.start_soon(loopback(dut, en))
    bus = RegBus(dut)
    await bus.write(DIV, 3)
    await bus.write(CTRL, 0x3)
    for b in range(20):                              # 16 fit, rest dropped
        await bus.write(TX, b)
    st = await bus.read(ST)
    assert st & 1, "TX FIFO should report full"
    for _ in range(40 * 10 * 4):
        await RisingEdge(dut.clk)
    st = await bus.read(ST)
    assert st & 8 and st & 0x10, f"rx_full and overrun expected, status={st:#x}"
    await bus.write(CTRL, 0x7)
    await ReadOnly()
    assert int(dut.irq.value) == 1
    await RisingEdge(dut.clk)
    for i in range(16):
        assert (await bus.read(RX)) & 0xFF == i
    await bus.write(ST, 0x10)                        # clear overrun (W1C)
    st = await bus.read(ST)
    assert not st & 0x10
    assert (await bus.read(RX)) >> 31 == 1           # empty
    # glitch shorter than half a bit must not start a frame
    en[0] = False
    await RisingEdge(dut.clk)
    dut.rx_i.value = 0
    await RisingEdge(dut.clk)
    dut.rx_i.value = 1
    for _ in range(80):
        await RisingEdge(dut.clk)
    assert (await bus.read(RX)) >> 31 == 1, "glitch produced a byte"
    # tx-empty interrupt
    await bus.write(CTRL, 0xB)
    await ReadOnly()
    assert int(dut.irq.value) == 1
    await RisingEdge(dut.clk)
    assert (await bus.read(CTRL)) == 0xB
    assert (await bus.read(DIV)) == 3
