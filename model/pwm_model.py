"""PWM timer golden model (v2 block B2), clock-cycle exact.

One 16-bit counter with prescaler drives 4 compare channels. Each channel
produces a PWM output and, optionally, its complement with dead time, which is
what a half-bridge (motor, LED driver, buck converter) needs.

Counter (one step per prescaler tick, tick = every PRESC+1 clocks):
  edge-aligned   0, 1, ..., TOP, 0, ...         period = TOP+1 ticks
  center-aligned 0, 1, ..., TOP, TOP-1, ..., 1, 0, ...  period = 2·TOP ticks
The PERIOD event happens when the counter returns to 0. TOP and CMP[i] are
double-buffered: software writes go to a buffer and are copied to the
active ("shadow") registers only at the PERIOD event (and continuously while
the timer is disabled). A duty-cycle change therefore never produces a runt
or doubled pulse, which matters for motors and power stages.

Channel i, raw reference:  r = EN && CH_EN[i] && hit
  hit = count < CMP while counting up, count <= CMP (CMP != 0) while counting down
  The down-count compare is one higher because the center-aligned sequence
  visits 0 only on the way up and TOP only on the way up; with it both halves
  contain exactly CMP high ticks, so
  edge-aligned duty = CMP/(TOP+1), center-aligned duty = CMP/TOP (CMP < TOP)
  CMP = 0 → always low, CMP > TOP → always high.
Dead time (complementary mode, COMP_EN[i] = 1): when r changes, both outputs
go inactive for DT clocks (DEADTIME register, clock cycles, not ticks), then
the new active side switches on: out_h = r, out_l = !r, never both high, so
the two transistors of a half-bridge never conduct together (no shoot-through).
A pulse shorter than DT is swallowed, which is the standard behaviour.
Polarity POL[i] inverts both pins of the channel (active-low drivers).

This model mirrors the RTL's registers one to one and is stepped once per
clock with the register write (if any) of that clock, the same way the
cocotb test drives the RTL, so the outputs can be compared every cycle.
"""

M16 = 0xFFFF


class PWMModel:
    NCH = 4

    def __init__(self):
        self.ctrl = 0          # [0] EN [1] CENTER [2] IRQ_EN
        self.presc = 0
        self.top_buf = self.top_sh = 0xFFFF
        self.cmp_buf = [0] * self.NCH
        self.cmp_sh = [0] * self.NCH
        self.chctrl = 0        # per channel [0] EN [1] POL [2] COMP_EN
        self.dt = 0
        self.pcnt = 0
        self.cnt = 0
        self.up = 1
        self.flag = 0
        self.r = [0] * self.NCH
        self.dtc = [0] * self.NCH
        self.oh = [0] * self.NCH
        self.ol = [0] * self.NCH

    # ---------------------------------------------------------------- outputs
    def outputs(self):
        pwm = pwmn = 0
        for i in range(self.NCH):
            pol = self.chctrl >> (4 * i + 1) & 1
            pwm |= (self.oh[i] ^ pol) << i
            pwmn |= (self.ol[i] ^ pol) << i
        irq = (self.ctrl >> 2 & 1) & self.flag
        return pwm, pwmn, irq

    def read(self, off):
        if off == 0x00: return self.ctrl
        if off == 0x04: return self.presc
        if off == 0x08: return self.top_buf
        if off == 0x0C: return self.cnt
        if off == 0x10: return self.flag | (self.up << 1)
        if off == 0x14: return self.dt
        if off == 0x18: return self.chctrl
        if 0x20 <= off < 0x20 + 4 * self.NCH: return self.cmp_buf[(off - 0x20) // 4]
        return 0

    # ---------------------------------------------------------------- one clock
    def step(self, write=None):
        """write = (offset, data) or None. Computes every next value from the
        current state (non-blocking semantics), then commits."""
        en = self.ctrl & 1
        center = self.ctrl >> 1 & 1
        tick = en and self.pcnt >= self.presc
        n_pcnt = 0 if (not en or tick) else self.pcnt + 1
        n_cnt, n_up, event = self.cnt, self.up, False
        if not en:
            n_cnt, n_up = 0, 1
        elif tick:
            if not center:
                if self.cnt >= self.top_sh:
                    n_cnt, event = 0, True
                else:
                    n_cnt = self.cnt + 1
            elif self.up:
                if self.cnt >= self.top_sh:
                    n_up = 0
                    n_cnt = self.cnt - 1 if self.cnt else 0
                else:
                    n_cnt = self.cnt + 1
            else:
                if self.cnt <= 1:
                    n_cnt, n_up, event = 0, 1, True
                else:
                    n_cnt = self.cnt - 1
        load = (not en) or event
        n_top_sh = self.top_buf if load else self.top_sh
        n_cmp_sh = list(self.cmp_buf) if load else list(self.cmp_sh)
        n_flag = self.flag | int(event)

        # channels (use current-cycle counter/shadow values)
        n_r, n_dtc, n_oh, n_ol = list(self.r), list(self.dtc), list(self.oh), list(self.ol)
        for i in range(self.NCH):
            cc = self.chctrl >> (4 * i)
            ch_en, comp = cc & 1, cc >> 2 & 1
            c = self.cmp_sh[i]
            hit = self.cnt < c if self.up else (c != 0 and self.cnt <= c)
            raw = int(bool(en and ch_en and hit))
            if not ch_en:
                n_r[i], n_dtc[i], n_oh[i], n_ol[i] = 0, 0, 0, 0
            elif not comp:
                n_r[i], n_dtc[i], n_oh[i], n_ol[i] = raw, 0, raw, 0
            elif raw != self.r[i]:
                n_r[i] = raw
                if self.dt == 0:
                    n_dtc[i], n_oh[i], n_ol[i] = 0, raw, 1 - raw
                else:
                    n_dtc[i], n_oh[i], n_ol[i] = self.dt, 0, 0
            elif self.dtc[i] != 0:
                n_dtc[i] = self.dtc[i] - 1
                if self.dtc[i] == 1:
                    n_oh[i], n_ol[i] = self.r[i], 1 - self.r[i]
            else:
                n_oh[i], n_ol[i] = self.r[i], 1 - self.r[i]

        # register writes (same edge)
        n_ctrl, n_presc, n_top_buf, n_dt, n_chctrl = self.ctrl, self.presc, self.top_buf, self.dt, self.chctrl
        n_cmp_buf = list(self.cmp_buf)
        if write is not None:
            off, d = write
            if off == 0x00: n_ctrl = d & 0x7
            elif off == 0x04: n_presc = d & M16
            elif off == 0x08: n_top_buf = d & M16
            elif off == 0x0C: n_cnt = d & M16
            elif off == 0x10:
                if d & 1: n_flag = int(event)        # W1C; a same-cycle event wins
            elif off == 0x14: n_dt = d & 0xFF
            elif off == 0x18: n_chctrl = d & 0xFFFF
            elif 0x20 <= off < 0x20 + 4 * self.NCH:
                n_cmp_buf[(off - 0x20) // 4] = d & M16

        self.pcnt, self.cnt, self.up = n_pcnt, n_cnt, n_up
        self.top_sh, self.cmp_sh, self.flag = n_top_sh, n_cmp_sh, n_flag
        self.r, self.dtc, self.oh, self.ol = n_r, n_dtc, n_oh, n_ol
        self.ctrl, self.presc, self.top_buf, self.dt, self.chctrl = n_ctrl, n_presc, n_top_buf, n_dt, n_chctrl
        self.cmp_buf = n_cmp_buf
        return event


if __name__ == "__main__":
    # duty check: edge-aligned TOP=9 CMP=3 → 30 %; center TOP=10 CMP=5 → 50 %
    for center, top, cmp_, exp in ((0, 9, 3, 0.3), (1, 10, 5, 0.5)):
        m = PWMModel()
        m.step((0x08, top)); m.step((0x20, cmp_)); m.step((0x18, 1)); m.step((0x00, 1 | center << 1))
        hi = 0
        n = 2000 if not center else 2000
        for _ in range(n):
            m.step()
            hi += m.outputs()[0] & 1
        assert abs(hi / n - exp) < 0.01, (center, hi / n)
    # dead time: no overlap, DT clocks gap
    m = PWMModel()
    for w in ((0x08, 19), (0x20, 7), (0x14, 3), (0x18, 0b101), (0x00, 1)):
        m.step(w)
    prev, gap, gaps = None, 0, []
    for _ in range(200):
        m.step()
        p, n, _ = m.outputs()
        assert not (p & n & 1), "shoot-through"
        if not (p & 1) and not (n & 1):
            gap += 1
        elif gap:
            gaps.append(gap)
            gap = 0
    assert set(gaps) == {3}, gaps
    print("pwm_model self-check OK")
