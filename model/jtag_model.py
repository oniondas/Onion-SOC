"""JTAG / RISC-V debug golden model and host-side driver (v2 debug).

Three layers, used by the cocotb unit test (tb/cocotb/test_jtag_dtm.py) and by
the system debug test (scripts/debug_test.py, over OpenOCD's remote_bitbang
protocol against the Verilator SoC):

  TapModel   the IEEE 1149.1 16-state TAP controller, stepped with TMS. The
             RTL TAP is compared with it state by state.
  Jtag       turns "reset / shift IR / shift DR" into TCK/TMS/TDI pin
             sequences (bit-bang characters) and decodes TDO. Transport-
             agnostic: `io(chars) -> tdo bits` is supplied by the caller.
  Debugger   RISC-V Debug Spec 0.13 operations on top: DMI read/write with
             busy handling (DTMCS.dmireset + more idle cycles), halt, resume,
             step, abstract register access, System Bus Access.

DMI scan (41 bits, LSB first): op[1:0] | data[33:2] | addr[40:34].
"""

TLR, RTI, SEL_DR, CAP_DR, SH_DR, EX1_DR, PA_DR, EX2_DR, UPD_DR, \
    SEL_IR, CAP_IR, SH_IR, EX1_IR, PA_IR, EX2_IR, UPD_IR = range(16)

NEXT = {  # state: (next if TMS=0, next if TMS=1)
    TLR: (RTI, TLR), RTI: (RTI, SEL_DR), SEL_DR: (CAP_DR, SEL_IR),
    CAP_DR: (SH_DR, EX1_DR), SH_DR: (SH_DR, EX1_DR), EX1_DR: (PA_DR, UPD_DR),
    PA_DR: (PA_DR, EX2_DR), EX2_DR: (SH_DR, UPD_DR), UPD_DR: (RTI, SEL_DR),
    SEL_IR: (CAP_IR, TLR), CAP_IR: (SH_IR, EX1_IR), SH_IR: (SH_IR, EX1_IR),
    EX1_IR: (PA_IR, UPD_IR), PA_IR: (PA_IR, EX2_IR), EX2_IR: (SH_IR, UPD_IR),
    UPD_IR: (RTI, SEL_DR),
}

IR_IDCODE, IR_DTMCS, IR_DMI, IR_BYPASS = 0x01, 0x10, 0x11, 0x1F
IDCODE = 0x10510D1B

# Debug Module registers
DATA0, DMCONTROL, DMSTATUS, HARTINFO, ABSTRACTCS, COMMAND = 0x04, 0x10, 0x11, 0x12, 0x16, 0x17
SBCS, SBADDRESS0, SBDATA0, HALTSUM0 = 0x38, 0x39, 0x3C, 0x40
CSR_DCSR, CSR_DPC = 0x7B0, 0x7B1


class TapModel:
    def __init__(self):
        self.state = TLR

    def step(self, tms):
        self.state = NEXT[self.state][tms]
        return self.state


class Jtag:
    """Pin-level JTAG master. `io(chars)` must apply the bit-bang characters
    ('0'..'7' = tck<<2|tms<<1|tdi, 'R' = sample TDO) and return the sampled
    TDO bits in order."""

    def __init__(self, io):
        self.io = io
        self.tap = TapModel()

    def _clock(self, seq):
        """seq: list of (tms, tdi, sample). One TCK pulse per entry; TDO is
        sampled after the rising edge (it was set up on the previous falling
        edge, so it is the bit shifted out by this pulse)."""
        chars = []
        for tms, tdi, sample in seq:
            chars.append(str(tms << 1 | tdi))           # TCK low, set TMS/TDI
            chars.append(str(4 | tms << 1 | tdi))       # TCK rising edge
            if sample:
                chars.append("R")
            self.tap.step(tms)
        chars.append(str(seq[-1][0] << 1))              # leave TCK low
        return self.io("".join(chars))

    def reset(self):
        self._clock([(1, 0, 0)] * 6 + [(0, 0, 0)])      # TLR, then RTI
        assert self.tap.state == RTI

    def idle(self, n):
        if n:
            self._clock([(0, 0, 0)] * n)

    def _shift(self, bits_in, ir):
        """From RTI: shift `bits_in` (LSB first) through IR or DR, back to RTI."""
        pre = [(1, 0, 0), (1, 0, 0), (0, 0, 0), (0, 0, 0)] if ir else [(1, 0, 0), (0, 0, 0), (0, 0, 0)]
        n = len(bits_in)
        body = [(int(i == n - 1), b, 1) for i, b in enumerate(bits_in)]
        post = [(1, 0, 0), (0, 0, 0)]                     # Exit1 → Update → RTI
        out = self._clock(pre + body + post)
        assert self.tap.state == RTI
        return out

    def shift_ir(self, v, n=5):
        out = self._shift([(v >> i) & 1 for i in range(n)], True)
        return sum(b << i for i, b in enumerate(out))

    def shift_dr(self, v, n):
        out = self._shift([(v >> i) & 1 for i in range(n)], False)
        return sum(b << i for i, b in enumerate(out))


class DmiBusy(Exception):
    pass


class Debugger:
    def __init__(self, jtag, idle=8):
        self.j = jtag
        self.idle = idle
        self.ir = None
        self.busy_retries = 0

    def _ir(self, v):
        if self.ir != v:
            self.j.shift_ir(v)
            self.ir = v

    def idcode(self):
        self._ir(IR_IDCODE)
        return self.j.shift_dr(0, 32)

    def dtmcs(self, write=0):
        self._ir(IR_DTMCS)
        return self.j.shift_dr(write, 32)

    def _dmi_scan(self, addr, data, op):
        self._ir(IR_DMI)
        r = self.j.shift_dr(addr << 34 | (data & 0xFFFFFFFF) << 2 | op, 41)
        self.j.idle(self.idle)
        return r & 3, (r >> 2) & 0xFFFFFFFF

    def _dmi(self, addr, data, op):
        for _ in range(20):
            st, _ = self._dmi_scan(addr, data, op)
            if st == 3:                       # previous op still running
                self.busy_retries += 1
                self.dtmcs(1 << 16)           # dmireset
                self.idle += 4
                continue
            # fetch the result with a NOP scan
            while True:
                st, val = self._dmi_scan(0, 0, 0)
                if st != 3:
                    break
                self.busy_retries += 1
                self.dtmcs(1 << 16)
                self.idle += 4
            assert st == 0, f"DMI op failed (status {st})"
            return val
        raise DmiBusy("DMI stayed busy")

    def rd(self, addr):
        return self._dmi(addr, 0, 1)

    def wr(self, addr, data):
        self._dmi(addr, data, 2)

    # ---- run control
    def activate(self):
        self.wr(DMCONTROL, 1)

    def status(self):
        return self.rd(DMSTATUS)

    def halt(self):
        self.wr(DMCONTROL, 1 << 31 | 1)
        for _ in range(100):
            if self.status() >> 9 & 1:        # allhalted
                break
        else:
            raise AssertionError("hart did not halt")
        self.wr(DMCONTROL, 1)

    def resume(self):
        self.wr(DMCONTROL, 1 << 30 | 1)
        for _ in range(100):
            if self.status() >> 17 & 1:       # allresumeack
                break
        else:
            raise AssertionError("hart did not resume")
        self.wr(DMCONTROL, 1)

    def halted(self):
        return bool(self.status() >> 9 & 1)

    # ---- abstract register access
    def cmderr(self):
        return self.rd(ABSTRACTCS) >> 8 & 7

    def clear_cmderr(self):
        self.wr(ABSTRACTCS, 7 << 8)

    def reg_read(self, regno):
        self.wr(COMMAND, 2 << 20 | 1 << 17 | regno)
        e = self.cmderr()
        if e:
            self.clear_cmderr()
            raise RuntimeError(f"abstract read {regno:#x}: cmderr {e}")
        return self.rd(DATA0)

    def reg_write(self, regno, v):
        self.wr(DATA0, v)
        self.wr(COMMAND, 2 << 20 | 1 << 17 | 1 << 16 | regno)
        e = self.cmderr()
        if e:
            self.clear_cmderr()
            raise RuntimeError(f"abstract write {regno:#x}: cmderr {e}")

    def gpr(self, i):
        return self.reg_read(0x1000 + i)

    def set_gpr(self, i, v):
        self.reg_write(0x1000 + i, v)

    def step(self):
        dcsr = self.reg_read(CSR_DCSR)
        self.reg_write(CSR_DCSR, dcsr | 4)
        self.wr(DMCONTROL, 1 << 30 | 1)
        for _ in range(100):
            if self.status() >> 9 & 1:
                break
        else:
            raise AssertionError("step did not halt")
        self.wr(DMCONTROL, 1)
        self.reg_write(CSR_DCSR, self.reg_read(CSR_DCSR) & ~4)

    # ---- system bus access
    def sb_config(self, size=2, autoinc=False, readonaddr=True, readondata=False):
        self.wr(SBCS, readonaddr << 20 | size << 17 | autoinc << 16 | readondata << 15)

    def sb_error(self):
        return self.rd(SBCS) >> 12 & 7

    def mem_read(self, addr, n=1, size=2):
        self.sb_config(size, autoinc=True, readonaddr=True, readondata=True)
        self.wr(SBADDRESS0, addr)
        out = [self.rd(SBDATA0) for _ in range(n)]
        self.sb_config(size)
        return out

    def mem_write(self, addr, values, size=2):
        self.sb_config(size, autoinc=True, readonaddr=False)
        self.wr(SBADDRESS0, addr)
        for v in values:
            self.wr(SBDATA0, v)
        self.sb_config(size)


if __name__ == "__main__":
    # self-check of the TAP model: 5 × TMS=1 reaches TLR from any state
    for s0 in range(16):
        t = TapModel()
        t.state = s0
        for _ in range(5):
            t.step(1)
        assert t.state == TLR
    # IR scan path from RTI
    t = TapModel(); t.state = RTI
    assert [t.step(b) for b in (1, 1, 0, 0)] == [SEL_DR, SEL_IR, CAP_IR, SH_IR]
    print("jtag_model self-check OK")
