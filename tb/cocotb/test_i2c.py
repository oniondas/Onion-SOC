"""I²C master vs. the golden model (model/i2c_model.py).

The testbench closes the open-drain loop: every clock it ANDs the DUT's
released/pulled-low lines with a bit-level target (24C02-like memory, wraps
the same MemTarget class the golden model uses) and an optional rogue master,
and feeds the result back to scl_i/sda_i. A BusDecoder watches the wired lines.

Checks
  * random command streams (writes, pointer-set + repeated-START reads,
    ACK/NACK on the last read byte, absent-address NACK, lone STOP / START)
    give exactly the golden event list, RXDATA and RXACK per command
  * target memory equals the golden target's memory afterwards
  * SCL period = 4 (PRESCALE+1) + 3 clocks, SDA never changes while SCL is
    high except as START/STOP (decoder reports no stray bits)
  * clock stretching (random holds after every ACK) changes timing only
  * arbitration loss: rogue master holding SDA low at START and in mid-address
  * DONE/AL flags, W1C, irq, BUS_BUSY
"""
import random
import cocotb
from cocotb.triggers import RisingEdge, FallingEdge
from common import start, RegBus
from i2c_model import MemTarget, Master, BusDecoder, scl_period

PRE, CTRL, TX, CMD, ST, RX = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14
STA, WR, RD, STO, NACK = 1, 2, 4, 8, 16


class BitTarget:
    """Bit-level I²C target around a MemTarget. Reacts to line edges like a
    real device: samples on SCL rising, changes SDA after SCL falls."""

    def __init__(self, mem, rng=None, stretch=0):
        self.t = mem
        self.rng = rng
        self.stretch = stretch
        self.mode = "idle"
        self.sda_low = False
        self.scl_hold = 0
        self.sh = self.cnt = 0
        self.first = True
        self.ack_in = 1
        self.prev = (1, 1)

    def _tx_bit(self):
        self.sda_low = not (self.byte >> (7 - self.cnt) & 1)

    def step(self, scl, sda):
        if self.scl_hold:
            self.scl_hold -= 1
        pscl, psda = self.prev
        self.prev = (scl, sda)
        if scl and pscl and psda != sda:          # START or STOP
            self.sda_low = False
            if not sda:
                self.t.on_start()
                self.mode, self.cnt, self.sh, self.first = "rx", 0, 0, True
            else:
                self.t.reset_frame()
                self.mode = "idle"
            return
        if scl and not pscl:                       # rising: sample
            if self.mode == "rx":
                self.sh = (self.sh << 1 | sda) & 0xFF
                self.cnt += 1
            elif self.mode == "ack_in":
                self.ack_in = sda
        elif pscl and not scl:                     # falling: drive next
            if self.mode == "rx" and self.cnt == 8:
                if self.first:
                    ok = self.t.on_addr(self.sh)
                    self.first = False
                    self.next = "tx" if ok and self.t.reading else "rx"
                else:
                    ok = self.t.on_write(self.sh)
                    self.next = "rx"
                self.sda_low = ok
                self.mode = "ack_out" if ok else "idle"
            elif self.mode == "ack_out":
                self.sda_low = False
                self.cnt, self.sh = 0, 0
                if self.next == "tx":
                    self.byte = self.t.on_read()
                    self.mode = "tx"
                    self._tx_bit()
                else:
                    self.mode = "rx"
                if self.stretch:
                    self.scl_hold = self.rng.randrange(self.stretch)
            elif self.mode == "tx":
                self.cnt += 1
                if self.cnt < 8:
                    self._tx_bit()
                else:
                    self.sda_low = False
                    self.mode = "ack_in"
            elif self.mode == "ack_in":
                if self.ack_in == 0:
                    self.byte = self.t.on_read()
                    self.cnt = 0
                    self.mode = "tx"
                    self._tx_bit()
                else:
                    self.mode = "idle"


class Bus:
    """Wired-AND of DUT + target + rogue, evaluated once per clock."""

    def __init__(self, dut, target):
        self.d = dut
        self.tgt = target
        self.dec = BusDecoder()
        self.rogue_sda = False
        self.scl_rises = []
        self.cycle = 0
        self.sda_glitch = 0
        dut.scl_i.value = 1
        dut.sda_i.value = 1
        cocotb.start_soon(self.run())

    async def run(self):
        d = self.d
        pscl, psda = 1, 1
        while True:
            await FallingEdge(d.clk)
            self.cycle += 1
            scl = int(not int(d.scl_oe.value)) & int(self.tgt.scl_hold == 0)
            sda = int(not int(d.sda_oe.value)) & int(not self.tgt.sda_low) & int(not self.rogue_sda)
            d.scl_i.value = scl
            d.sda_i.value = sda
            self.dec.sample(scl, sda)
            self.tgt.step(scl, sda)
            if scl and not pscl:
                self.scl_rises.append(self.cycle)
            pscl, psda = scl, sda


async def cmd(bus, c, data=0):
    if c & WR:
        await bus.write(TX, data)
    await bus.write(CMD, c)
    while (await bus.read(ST)) & 1:
        pass
    st = await bus.read(ST)
    rx = await bus.read(RX)
    return st, rx


def random_program(rng, addrs):
    """List of (cmd, data) forming valid-ish transactions incl. edge cases."""
    prog = []
    for _ in range(14):
        a = rng.choice(addrs)
        kind = rng.random()
        if kind < 0.4:      # write n bytes at ptr
            prog += [(STA | WR, a << 1), (WR, rng.randrange(256))]
            prog += [(WR, rng.randrange(256)) for _ in range(rng.randrange(1, 5))]
            prog[-1] = (prog[-1][0] | STO, prog[-1][1])
        elif kind < 0.8:    # random read: ptr, repeated START, n bytes, NACK+STOP
            prog += [(STA | WR, a << 1), (WR, rng.randrange(256)), (STA | WR, a << 1 | 1)]
            n = rng.randrange(1, 5)
            prog += [(RD | (NACK | STO if i == n - 1 else 0), 0) for i in range(n)]
        elif kind < 0.9:    # current-address read with ACK, then lone STOP
            prog += [(STA | WR, a << 1 | 1), (RD, 0), (RD | NACK, 0), (STO, 0)]
        else:               # lone START then write + STOP in separate commands
            prog += [(STA, 0), (WR, a << 1), (WR, 7), (STO, 0)]
    return prog


async def run_case(dut, seed, stretch, prescale):
    rng = random.Random(seed)
    init = [rng.randrange(256) for _ in range(256)]
    gold_t, rtl_t = MemTarget(0x50, init=init), MemTarget(0x50, init=init)
    gold = Master([gold_t])
    bt = BitTarget(rtl_t, rng=random.Random(seed + 1), stretch=stretch)
    lines = Bus(dut, bt)
    await start(dut)
    bus = RegBus(dut)
    await bus.write(PRE, prescale)
    await bus.write(CTRL, 3)
    prog = random_program(rng, [0x50, 0x50, 0x50, 0x23])   # 0x23: nobody home
    for i, (c, data) in enumerate(prog):
        rx_exp, ack_exp = gold.command(sta=bool(c & STA), wr=bool(c & WR), rd=bool(c & RD),
                                       sto=bool(c & STO), nack=bool(c & NACK), data=data)
        st, rx = await cmd(bus, c, data)
        assert st & 0x8, f"cmd {i}: DONE not set"
        assert not st & 0x4, f"cmd {i}: unexpected arbitration loss"
        assert int(dut.irq.value) == 1
        if ack_exp is not None:
            assert (st >> 1 & 1) == ack_exp, f"cmd {i} {c:#x}: RXACK {(st >> 1) & 1} exp {ack_exp}"
        if rx_exp is not None:
            assert rx == rx_exp, f"cmd {i}: RXDATA {rx:#x} exp {rx_exp:#x}"
        await bus.write(ST, 0x8)
        assert not (await bus.read(ST)) & 0x8, "DONE must clear on W1C"
    for _ in range(20):
        await RisingEdge(dut.clk)
    assert not lines.dec.errors, lines.dec.errors
    assert lines.dec.events == gold.events, \
        f"bus events differ:\nrtl ={lines.dec.events[:40]}\ngold={gold.events[:40]}"
    assert rtl_t.mem == gold_t.mem, "target memory differs from golden"
    assert not (await bus.read(ST)) & 0x10, "BUS_BUSY must clear after the final STOP"
    return lines, gold


@cocotb.test()
async def golden_no_stretch(dut):
    lines, gold = await run_case(dut, 5, 0, 7)
    # SCL period inside a byte: 4(P+1)+3
    d = [b - a for a, b in zip(lines.scl_rises, lines.scl_rises[1:])]
    assert min(d) == scl_period(7), f"min SCL period {min(d)} exp {scl_period(7)}"
    assert sorted(d)[len(d) // 2] == scl_period(7)
    dut._log.info("events=%d  SCL period=%d clocks", len(gold.events), scl_period(7))


@cocotb.test()
async def golden_stretch(dut):
    lines, gold = await run_case(dut, 9, 40, 3)
    d = [b - a for a, b in zip(lines.scl_rises, lines.scl_rises[1:])]
    assert max(d) > scl_period(3) + 10, "stretching should lengthen some periods"
    dut._log.info("events=%d  max period %d", len(gold.events), max(d))


@cocotb.test()
async def arbitration(dut):
    t = MemTarget(0x50)
    lines = Bus(dut, BitTarget(t))
    await start(dut)
    bus = RegBus(dut)
    await bus.write(PRE, 3)
    await bus.write(CTRL, 3)
    # 1) someone else holds SDA low: START cannot be generated
    lines.rogue_sda = True
    st, _ = await cmd(bus, STA | WR, 0xA0)
    assert st & 0x4 and not st & 0x8, f"AL expected at START, status {st:#x}"
    assert int(dut.irq.value) == 1
    assert int(dut.scl_oe.value) == 0 and int(dut.sda_oe.value) == 0, "lines must be released"
    await bus.write(ST, 0x4)
    assert not (await bus.read(ST)) & 0x4
    assert int(dut.irq.value) == 0
    lines.rogue_sda = False
    for _ in range(10):
        await RisingEdge(dut.clk)
    # 2) rogue pulls SDA low while we send the 1 in bit 1 of 0xC0 (bits 1,1,0...)
    await bus.write(TX, 0x40)                    # 0 1 0 0 0 0 0 0: bit 1 is a 1
    await bus.write(CMD, STA | WR)
    while not lines.dec.events:                  # START on the bus
        await RisingEdge(dut.clk)
    while len(lines.scl_rises) < 1:
        await RisingEdge(dut.clk)
    await FallingEdge(dut.scl_i)                 # after bit 0, SCL low
    lines.rogue_sda = True
    while (await bus.read(ST)) & 1:
        pass
    st = await bus.read(ST)
    assert st & 0x4, f"AL expected in address bit, status {st:#x}"
    assert int(dut.sda_oe.value) == 0 and int(dut.scl_oe.value) == 0
    lines.rogue_sda = False
    # 3) a fresh transaction still works afterwards
    await bus.write(ST, 0xC)
    for _ in range(20):
        await RisingEdge(dut.clk)
    st, _ = await cmd(bus, STA | WR, 0x50 << 1)
    assert st & 0x8 and not st & 0x2, f"address ACK expected, status {st:#x}"
    st, _ = await cmd(bus, STO)
    assert st & 0x8
    # registers read back
    assert await bus.read(PRE) == 3
    assert await bus.read(CTRL) == 3
    assert await bus.read(0x18) == 0
    # disabling releases everything
    await bus.write(CTRL, 0)
    await bus.write(CMD, STA)
    assert not (await bus.read(ST)) & 1, "commands are ignored while disabled"
