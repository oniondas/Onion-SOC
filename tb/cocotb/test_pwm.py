"""PWM timer vs. the cycle-exact golden model (model/pwm_model.py).

Lockstep: every clock the test optionally issues one register write (or read)
to both the RTL and the model, then compares pwm_o, pwm_n_o, irq and every
read-back value. Random scenarios cover edge/center mode, prescaler, buffered
TOP/CMP changes at random instants, COUNT writes, dead time, polarity, channel
enables and W1C of the PERIOD flag. Independent property checks on the RTL
outputs: never both pins of a complementary channel active, and measured duty
cycles of a steady configuration equal the formula."""
import random
import cocotb
from cocotb.triggers import RisingEdge, ReadOnly, FallingEdge
from common import start
from pwm_model import PWMModel

CTRL, PRESC, TOP, COUNT, ST, DT, CHCTRL, CMP = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x20


class Lockstep:
    def __init__(self, dut):
        self.d = dut
        self.m = PWMModel()
        self.n = 0
        dut.reg_req.value = 0
        dut.reg_we.value = 0
        dut.reg_addr.value = 0
        dut.reg_wdata.value = 0
        dut.reg_wstrb.value = 0xF

    async def clock(self, write=None, read=None):
        """One clock. write=(off, data) or read=off. Returns read data."""
        d, m = self.d, self.m
        await FallingEdge(d.clk)
        if write is not None:
            d.reg_req.value, d.reg_we.value = 1, 1
            d.reg_addr.value, d.reg_wdata.value = write[0], write[1]
        elif read is not None:
            d.reg_req.value, d.reg_we.value, d.reg_addr.value = 1, 0, read
        else:
            d.reg_req.value = 0
        exp_rd = m.read(read) if read is not None else None
        m.step(write)
        await RisingEdge(d.clk)
        d.reg_req.value = 0
        await ReadOnly()
        self.n += 1
        pwm, pwmn, irq = m.outputs()
        got = (int(d.pwm_o.value), int(d.pwm_n_o.value), int(d.irq.value))
        assert got == (pwm, pwmn, irq), \
            f"cycle {self.n}: rtl pwm/pwm_n/irq={got} model={(pwm, pwmn, irq)} cnt={m.cnt} up={m.up}"
        for i in range(4):
            if m.chctrl >> (4 * i + 2) & 1:
                pol = m.chctrl >> (4 * i + 1) & 1
                assert not ((got[0] >> i & 1) ^ pol and (got[1] >> i & 1) ^ pol), \
                    f"cycle {self.n}: shoot-through on channel {i}"
        if read is not None:
            r = int(d.reg_rdata.value)
            assert r == exp_rd, f"cycle {self.n}: read {read:#x} rtl={r:#x} model={exp_rd:#x}"
            return r
        return None


@cocotb.test()
async def lockstep_random(dut):
    await start(dut)
    ls = Lockstep(dut)
    rng = random.Random(23)
    for scen in range(40):
        top = rng.choice([0, 1, 2, 5, 9, 17, 40])
        cfg = [(PRESC, rng.choice([0, 0, 1, 3])), (TOP, top), (DT, rng.choice([0, 1, 2, 5])),
               (CHCTRL, rng.getrandbits(16) & 0x7777)]
        cfg += [(CMP + 4 * i, rng.randrange(top + 3)) for i in range(4)]
        cfg += [(CTRL, 1 | rng.randrange(2) << 1 | 1 << 2)]
        for w in cfg:
            await ls.clock(write=w)
        for _ in range(rng.randrange(150, 500)):
            r = rng.random()
            if r < 0.02:
                await ls.clock(write=(CMP + 4 * rng.randrange(4), rng.randrange(top + 3)))
            elif r < 0.025:
                await ls.clock(write=(TOP, rng.choice([1, 3, 9, 17])))
            elif r < 0.03:
                await ls.clock(write=(COUNT, rng.randrange(20)))
            elif r < 0.04:
                await ls.clock(write=(ST, 1))
            elif r < 0.045:
                await ls.clock(write=(CHCTRL, rng.getrandbits(16) & 0x7777))
            elif r < 0.06:
                await ls.clock(read=rng.choice([CTRL, PRESC, TOP, COUNT, ST, DT, CHCTRL,
                                                CMP, CMP + 4, CMP + 8, CMP + 12, 0x30, 0x3C]))
            else:
                await ls.clock()
        if rng.random() < 0.3:
            await ls.clock(write=(CTRL, 0))          # disable: everything inactive
            for _ in range(5):
                await ls.clock()
    dut._log.info("lockstep cycles: %d", ls.n)


@cocotb.test()
async def duty_and_deadtime(dut):
    """Formula check on the RTL alone (no model): duty and dead-time gaps."""
    await start(dut)
    ls = Lockstep(dut)
    for center, top, cmps in ((0, 9, (0, 3, 9, 12)), (1, 10, (0, 5, 3, 11))):
        for w in ((CTRL, 0), (TOP, top), (DT, 0), (CHCTRL, 0x1111)) + tuple(
                (CMP + 4 * i, c) for i, c in enumerate(cmps)) + ((CTRL, 1 | center << 1),):
            await ls.clock(write=w)
        hi = [0] * 4
        N = 2 * (top + 1) * 30 if not center else 2 * top * 30
        for _ in range(N):
            await ls.clock()
            p = int(dut.pwm_o.value)
            for i in range(4):
                hi[i] += p >> i & 1
        for i, c in enumerate(cmps):
            exp = min(c / (top if center else top + 1), 1.0)
            assert abs(hi[i] / N - exp) < 0.005, f"center={center} cmp={c}: duty {hi[i] / N} exp {exp}"
    # dead time 4 clocks on channel 2 (complementary, active-low pins)
    for w in ((CTRL, 0), (TOP, 19), (CMP + 8, 7), (DT, 4), (CHCTRL, 0b0111 << 8), (CTRL, 1)):
        await ls.clock(write=w)
    gaps, gap = [], 0
    for _ in range(300):
        await ls.clock()
        h = (int(dut.pwm_o.value) >> 2 & 1) ^ 1
        l = (int(dut.pwm_n_o.value) >> 2 & 1) ^ 1
        if not h and not l:
            gap += 1
        elif gap:
            gaps.append(gap)
            gap = 0
    assert gaps and set(gaps) == {4}, f"dead-time gaps {gaps}"


@cocotb.test()
async def register_walk(dut):
    """All-ones / all-zeros through every register (and a counter running near
    0xFFFF) in lockstep with the model: toggles every stored bit."""
    await start(dut)
    ls = Lockstep(dut)
    regs = [PRESC, TOP, COUNT, DT, CHCTRL, CMP, CMP + 4, CMP + 8, CMP + 12]
    for pat in (0xFFFF_FFFF, 0x5555_5555, 0xAAAA_AAAA, 0):
        for r in regs:
            await ls.clock(write=(r, pat))
            await ls.clock(read=r)
    for w in ((TOP, 0xFFFF), (CMP, 0xFFF0), (CHCTRL, 0x7), (DT, 0xFF), (CTRL, 1), (COUNT, 0xFFE0)):
        await ls.clock(write=w)
    for _ in range(600):
        await ls.clock()
    await ls.clock(read=COUNT)
