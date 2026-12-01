"""Watchdog golden model (v2 block B3), clock-cycle exact.

A watchdog resets the chip when firmware stops proving it is alive. Three
classic failure modes are caught:
  1. hang / dead loop        → the counter reaches 0            (cause 1, TIMEOUT)
  2. runaway loop that keeps kicking too fast
                             → kick while count > WINDOW        (cause 2, EARLY)
  3. wild jump / corrupted pointer that writes the KICK register with garbage
                             → KICK written with a wrong key    (cause 3, BADKEY)
Plus an early warning: STATUS.WARN (and irq) when the counter passes WARN, so
firmware can log state before the reset.

Counter: 32-bit down counter, reloaded with LOAD on enable and on every good
kick. It is frozen while `halt` is high (debugger halted the core).
LOCK: once set, CTRL/LOAD/WINDOW/WARN ignore writes until the watchdog itself
fires (or power-on reset), so a runaway program cannot switch it off.
Reset request: rst_o is high for RST_LEN clocks. The watchdog itself is only
reset by power-on reset, so STATUS.CAUSE tells the rebooted firmware why.
"""

KEY = 0xC0FFEE00
RST_LEN = 15
M32 = 0xFFFFFFFF


class WDTModel:
    def __init__(self):
        self.ctrl = 0      # [0] EN [1] IRQ_EN [2] LOCK [3] WINDOW_EN
        self.load = 0xFFFF
        self.window = 0
        self.warn = 0
        self.cnt = 0xFFFF
        self.warn_f = 0
        self.cause = 0     # 0 none, 1 timeout, 2 early, 3 bad key
        self.rst_cnt = 0

    def outputs(self):
        return int(self.rst_cnt != 0), (self.ctrl >> 1 & 1) & self.warn_f

    def read(self, off):
        return {0x00: self.ctrl, 0x04: self.load, 0x08: self.window, 0x0C: self.warn,
                0x10: 0, 0x14: self.cnt, 0x18: self.warn_f | self.cause << 1}.get(off, 0)

    def step(self, write=None, halt=0):
        en = self.ctrl & 1
        lock = self.ctrl >> 2 & 1
        n = dict(ctrl=self.ctrl, load=self.load, window=self.window, warn=self.warn,
                 cnt=self.cnt, warn_f=self.warn_f, cause=self.cause,
                 rst_cnt=self.rst_cnt - 1 if self.rst_cnt else 0)
        bite = 0
        if en and not halt:
            if self.cnt == 0:
                bite = 1
            else:
                n["cnt"] = self.cnt - 1
                if self.cnt == self.warn:
                    n["warn_f"] = 1
        if write is not None:
            off, d = write
            d &= M32
            if off == 0x10 and en:
                if d != KEY:
                    bite = bite or 3
                elif (self.ctrl >> 3 & 1) and self.cnt > self.window:
                    bite = bite or 2
                elif not bite:
                    n["cnt"] = self.load
            elif off == 0x18:
                if d & 1:
                    n["warn_f"] = 0
                if d & 0x10:
                    n["cause"] = 0
            elif not lock:
                if off == 0x00:
                    n["ctrl"] = d & 0xF
                    if (d & 1) and not en:
                        n["cnt"] = self.load
                elif off == 0x04:
                    n["load"] = d
                elif off == 0x08:
                    n["window"] = d
                elif off == 0x0C:
                    n["warn"] = d
        if bite:
            n.update(ctrl=0, cnt=self.load, cause=bite, rst_cnt=RST_LEN)
        for k, v in n.items():
            setattr(self, k, v)
        return bite


if __name__ == "__main__":
    m = WDTModel()
    m.step((0x04, 100)); m.step((0x0C, 20)); m.step((0x00, 0b0011))
    cyc = 0
    while not m.step():
        cyc += 1
    assert m.cause == 1 and cyc == 100, (m.cause, cyc)
    m = WDTModel()
    m.step((0x04, 100)); m.step((0x08, 30)); m.step((0x00, 0b1101))
    m.step((0x00, 0))                     # locked: ignored
    assert m.ctrl == 0b1101
    assert m.step((0x10, KEY)) == 2       # too early
    print("wdt_model self-check OK")
