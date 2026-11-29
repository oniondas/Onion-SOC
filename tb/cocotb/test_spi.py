"""SPI master in all four modes, MSB/LSB-first, against a behavioural SPI slave
that shifts on the opposite edge (the standard mode definitions). Checks the
byte the slave received, the byte the master received, SCK idle level, CS and
the done interrupt."""
import random
import cocotb
from cocotb.triggers import RisingEdge, ReadOnly, Edge
from common import start, RegBus

DATA, ST, CTRL, DIV, CS = 0x00, 0x04, 0x08, 0x0C, 0x10


class Slave:
    """Mode-aware SPI slave: samples MOSI on the sampling edge, drives MISO on the
    shifting edge (CPHA=0: first bit driven when CS falls / byte starts)."""

    def __init__(self, dut):
        self.d = dut
        self.rx_bits = []
        self.tx_byte = 0

    async def transfer(self, cpol, cpha, lsb, tx):
        d = self.d
        bits = [(tx >> (i if lsb else 7 - i)) & 1 for i in range(8)]
        self.rx_bits = []
        idx = 0
        if not cpha:
            d.miso_i.value = bits[0]
            idx = 1
        prev = int(d.sck_o.value)
        edges = 0
        while edges < 16:
            await RisingEdge(d.clk)
            await ReadOnly()
            cur = int(d.sck_o.value)
            if cur == prev:
                continue
            leading = (prev == cpol)
            prev = cur
            edges += 1
            sample = leading if cpha == 0 else not leading
            if sample:
                self.rx_bits.append(int(d.mosi_o.value))
            else:
                await RisingEdge(d.clk)
                if idx < 8:
                    d.miso_i.value = bits[idx]
                    idx += 1
        v = 0
        for i, b in enumerate(self.rx_bits):
            v |= b << (i if lsb else 7 - i)
        return v


@cocotb.test()
async def all_modes(dut):
    dut.miso_i.value = 0
    await start(dut)
    bus = RegBus(dut)
    slave = Slave(dut)
    rng = random.Random(71)
    await bus.write(DIV, 3)
    await bus.write(CS, 0)
    await ReadOnly()
    assert int(dut.cs_n_o.value) == 0
    await RisingEdge(dut.clk)
    for mode in range(4):
        for lsb in (0, 1):
            cpol, cpha = mode & 1, mode >> 1 & 1
            await bus.write(CTRL, cpol | cpha << 1 | 1 << 2 | lsb << 3)
            await ReadOnly()
            assert int(dut.sck_o.value) == cpol, "SCK idle level must equal CPOL"
            await RisingEdge(dut.clk)
            for _ in range(6):
                m_tx, s_tx = rng.getrandbits(8), rng.getrandbits(8)
                st = cocotb.start_soon(slave.transfer(cpol, cpha, lsb, s_tx))
                await bus.write(DATA, m_tx)
                s_rx = await st
                await RisingEdge(dut.clk)
                while not (await bus.read(ST)) & 2:
                    pass
                await ReadOnly()
                assert int(dut.irq.value) == 1
                await RisingEdge(dut.clk)
                m_rx = await bus.read(DATA)
                assert s_rx == m_tx, f"mode {mode} lsb {lsb}: slave got {s_rx:#x} expected {m_tx:#x}"
                assert m_rx == s_tx, f"mode {mode} lsb {lsb}: master got {m_rx:#x} expected {s_tx:#x}"
                await bus.write(ST, 2)
                assert not (await bus.read(ST)) & 2
    assert await bus.read(DIV) == 3
    assert await bus.read(CS) == 0
    assert (await bus.read(CTRL)) & 0xF == 0xF
    assert await bus.read(0x14) == 0
