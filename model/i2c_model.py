"""I²C golden model (v2): command-level master, target devices, and a bus decoder.

The RTL controller (rtl/periph/i2c.sv) is byte-command based, like most MCU
I²C blocks: software writes TXDATA and then a CMD word whose bits ask for
  STA  generate a (repeated) START first
  WR   send TXDATA, then read the target's ACK bit into STATUS.RXACK
  RD   receive a byte into RXDATA, then send ACK (CMD.NACK = 0) or NACK (1)
  STO  generate a STOP afterwards
The golden model executes the same command list against Python target models
and returns
  * the expected bus events, as a decoder watching SCL/SDA would see them:
      ("S",)                    START or repeated START
      ("B", byte, ack_bit)      one byte plus the 9th (ACK) bit, 0 = ACK
      ("P",)                    STOP
  * the expected per-command register results (RXDATA, RXACK).
The cocotb test decodes the real open-drain lines with `BusDecoder` and
compares the two event lists one to one.

Timing: every SCL period is four phases of (PRESCALE+1) clocks, and the
SCL-high phase only starts counting once the synchronised SCL reads high
(clock stretching). The registered pad output (1 clock) plus the 2-flop
synchroniser (2 clocks) make that 3 clocks after the phase starts:
  T_SCL = 4 (PRESCALE+1) + 3 clocks     100 MHz, PRESCALE 249 → 99.7 kHz
                                         100 MHz, PRESCALE  61 → 398.4 kHz
A byte command takes 9 SCL periods (8 data + ACK); START and STOP one each.
Clock stretching by a target only adds time, never changes the events.
"""


def prescale_for(f_clk, f_scl):
    """Smallest PRESCALE whose SCL frequency does not exceed f_scl."""
    p = -(-(f_clk // f_scl - 3) // 4) - 1
    while 4 * (p + 1) + 3 < f_clk / f_scl:
        p += 1
    return max(p, 2)


def scl_period(prescale):
    """Clocks per SCL period on an unstretched bus with instant rise."""
    return 4 * (prescale + 1) + 3


class MemTarget:
    """24C02-style target: [addr|W] [ptr] [data...] writes from ptr;
    [addr|R] reads from ptr, ptr auto-increments, wraps at size."""

    def __init__(self, addr, size=256, init=None):
        self.addr = addr
        self.mem = list(init) if init else [0] * size
        self.size = size
        self.ptr = 0
        self.reset_frame()

    def reset_frame(self):
        self.selected = False
        self.reading = False
        self.first = True

    def on_start(self):
        self.reset_frame()

    def on_addr(self, byte):
        if byte >> 1 != self.addr:
            return False
        self.selected = True
        self.reading = bool(byte & 1)
        self.first = True
        return True

    def on_write(self, byte):
        if self.first:
            self.ptr = byte % self.size
            self.first = False
        else:
            self.mem[self.ptr] = byte
            self.ptr = (self.ptr + 1) % self.size
        return True                      # always ACKs data

    def on_read(self):
        v = self.mem[self.ptr]
        self.ptr = (self.ptr + 1) % self.size
        return v


class Master:
    """Command-level golden master. Byte after a START is the address byte."""

    def __init__(self, targets):
        self.targets = targets
        self.events = []
        self.active = None       # target currently addressed
        self.expect_addr = False
        self.in_frame = False

    def _start(self):
        self.events.append(("S",))
        for t in self.targets:
            t.on_start()
        self.active = None
        self.expect_addr = True
        self.in_frame = True

    def _stop(self):
        self.events.append(("P",))
        for t in self.targets:
            t.reset_frame()
        self.active = None
        self.in_frame = False

    def command(self, sta=False, wr=False, rd=False, sto=False, nack=False, data=0):
        """Returns (rxdata or None, rxack or None)."""
        rx, rxack = None, None
        if sta:
            self._start()
        if wr:
            byte = data & 0xFF
            ack = False
            if self.expect_addr:
                self.expect_addr = False
                for t in self.targets:
                    if t.on_addr(byte):
                        self.active = t
                        ack = True
            elif self.active is not None and not self.active.reading:
                ack = self.active.on_write(byte)
            rxack = 0 if ack else 1
            self.events.append(("B", byte, rxack))
        elif rd:
            if self.active is not None and self.active.reading:
                rx = self.active.on_read()
            else:
                rx = 0xFF                 # nobody drives SDA: pulled-up ones
            self.events.append(("B", rx, int(nack)))
        if sto:
            self._stop()
        return rx, rxack


class BusDecoder:
    """Bit-level watcher of the wired-AND SCL/SDA lines. Feed one (scl, sda)
    sample per clock. SDA is sampled on SCL rising and the bit is committed on
    SCL falling; a START/STOP (SDA edge while SCL is high) in between discards
    it, because the SCL rise in front of a repeated START or a STOP is not a
    data bit."""

    def __init__(self):
        self.events = []
        self.prev = (1, 1)
        self.bits = []
        self.pending = None
        self.errors = []

    def _frame_edge(self, ev):
        if self.bits:
            self.errors.append(f"{ev} after {len(self.bits)} stray bits")
        self.events.append((ev,))
        self.bits = []
        self.pending = None

    def sample(self, scl, sda):
        pscl, psda = self.prev
        if scl and pscl and psda and not sda:
            self._frame_edge("S")
        elif scl and pscl and not psda and sda:
            self._frame_edge("P")
        elif scl and not pscl:
            self.pending = sda
        elif pscl and not scl and self.pending is not None:
            self.bits.append(self.pending)
            self.pending = None
            if len(self.bits) == 9:
                byte = 0
                for b in self.bits[:8]:
                    byte = byte << 1 | b
                self.events.append(("B", byte, self.bits[8]))
                self.bits = []
        self.prev = (scl, sda)


if __name__ == "__main__":
    # self-check: write 3 bytes at ptr 0x10, read them back with a repeated START
    t = MemTarget(0x50)
    m = Master([t])
    m.command(sta=True, wr=True, data=0x50 << 1)
    m.command(wr=True, data=0x10)
    for v in (0xDE, 0xAD, 0x42):
        m.command(wr=True, data=v)
    m.command(sto=True)
    m.command(sta=True, wr=True, data=0x50 << 1)
    m.command(wr=True, data=0x10)
    m.command(sta=True, wr=True, data=0x50 << 1 | 1)
    got = [m.command(rd=True, nack=(i == 2), sto=(i == 2))[0] for i in range(3)]
    assert got == [0xDE, 0xAD, 0x42], got
    assert m.command(sta=True, wr=True, data=0x51 << 1)[1] == 1   # no such target: NACK
    print("i2c_model self-check OK;", len(m.events), "events;",
          "PRESCALE for 100 kHz @ 100 MHz =", prescale_for(100_000_000, 100_000))
