"""MAC accelerator vs. model/accel_model.py (bit exact): random DOT and FIR jobs
with random lengths, tap counts, shifts and ReLU, extreme values to force
saturation, cycle count vs. the analytical pipeline model, buffer read-back
and the done interrupt."""
import random
import cocotb
from cocotb.triggers import RisingEdge, ReadOnly
from common import start, RegBus
import accel_model as am

CTRL, STAT, LEN, TAPS, SHIFT, RES, CYC = 0x0, 0x4, 0x8, 0xC, 0x10, 0x14, 0x18
WB, XB, YB = 0x400, 0x800, 0xC00


async def load(bus, base, vals):
    for i, v in enumerate(vals):
        await bus.write(base + 4 * i, v & 0xFFFF)


async def run_job(bus, dut, fir, n, taps, s, relu):
    await bus.write(LEN, n)
    await bus.write(TAPS, taps)
    await bus.write(SHIFT, s)
    await bus.write(CTRL, 1 | (fir << 1) | (1 << 2) | (relu << 3))
    while not (await bus.read(STAT)) & 2:
        pass
    await ReadOnly()
    assert int(dut.irq.value) == 1
    await RisingEdge(dut.clk)
    return await bus.read(CYC)


@cocotb.test()
async def random_jobs(dut):
    await start(dut)
    bus = RegBus(dut)
    rng = random.Random(101)
    for job in range(40):
        extreme = job % 5 == 0
        gen = (lambda: rng.choice([-32768, 32767, -32767])) if extreme else (lambda: rng.randint(-32768, 32767))
        x = [gen() for _ in range(256)]
        w = [gen() for _ in range(256)]
        await load(bus, XB, x)
        await load(bus, WB, w)
        fir = rng.random() < 0.6
        s = rng.choice([0, 1, 7, 15, 16, 20, 31])
        relu = rng.random() < 0.3
        if fir:
            taps = rng.randint(1, 32)
            n = rng.randint(1, 256 - taps + 1)
            cyc = await run_job(bus, dut, 1, n, taps, s, relu)
            exp = am.fir(x, w, n, taps, s, relu)
            for i in range(n):
                got = am.s16(await bus.read(YB + 4 * i))
                assert got == exp[i], f"job {job} FIR y[{i}] rtl={got} model={exp[i]} (T={taps} s={s})"
            assert cyc == am.cycles(True, n, taps), f"cycles {cyc} vs model {am.cycles(True, n, taps)}"
        else:
            n = rng.randint(1, 256)
            cyc = await run_job(bus, dut, 0, n, 1, s, relu)
            got = await bus.read(RES)
            got = got - (1 << 32) if got >> 31 else got
            exp = am.dot(x, w, n, s, relu)
            assert got == exp, f"job {job} DOT rtl={got} model={exp} (n={n} s={s})"
            assert cyc == am.cycles(False, n, 1)
        await bus.write(STAT, 2)
        assert not (await bus.read(STAT)) & 2


@cocotb.test()
async def readback_and_regs(dut):
    await start(dut)
    bus = RegBus(dut)
    for i in range(0, 256, 17):
        await bus.write(XB + 4 * i, (i * 7 - 300) & 0xFFFF)
        await bus.write(WB + 4 * i, (i * 3 + 5) & 0xFFFF)
    for i in range(0, 256, 17):
        assert am.s16(await bus.read(XB + 4 * i)) == i * 7 - 300
        assert am.s16(await bus.read(WB + 4 * i)) == i * 3 + 5
    await bus.write(LEN, 100)
    await bus.write(TAPS, 9)
    await bus.write(SHIFT, 3)
    await bus.write(CTRL, 0xA)          # mode=FIR, relu, no start
    assert await bus.read(LEN) == 100 and await bus.read(TAPS) == 9 and await bus.read(SHIFT) == 3
    assert await bus.read(CTRL) == 0xA
    assert await bus.read(0x1C) == 0


@cocotb.test()
async def packed_view(dut):
    """CTRL[4] PACK: word i of a buffer window = {e[2i+1], e[2i]}. Load X/W packed,
    run FIR jobs (odd and even lengths), read Y packed and unpacked, and check
    the packed and unpacked views of X/W agree."""
    await start(dut)
    bus = RegBus(dut)
    rng = random.Random(202)
    for job in range(6):
        x = [rng.randint(-32768, 32767) for _ in range(256)]
        w = [rng.randint(-32768, 32767) for _ in range(256)]
        await bus.write(CTRL, 0x10)                      # PACK, no start
        for i in range(128):
            await bus.write(XB + 4 * i, (x[2 * i] & 0xFFFF) | (x[2 * i + 1] & 0xFFFF) << 16)
            await bus.write(WB + 4 * i, (w[2 * i] & 0xFFFF) | (w[2 * i + 1] & 0xFFFF) << 16)
        for i in range(0, 128, 13):
            v = await bus.read(XB + 4 * i)
            assert (am.s16(v), am.s16(v >> 16)) == (x[2 * i], x[2 * i + 1]), f"packed X read {i}"
        taps = rng.randint(1, 32)
        n = rng.randint(1, 256 - taps + 1)
        s = rng.choice([0, 7, 15])
        await bus.write(LEN, n)
        await bus.write(TAPS, taps)
        await bus.write(SHIFT, s)
        await bus.write(CTRL, 0x13)                      # PACK | FIR | START
        while not (await bus.read(STAT)) & 2:
            pass
        exp = am.fir(x, w, n, taps, s, False)
        for i in range((n + 1) // 2):
            v = await bus.read(YB + 4 * i)
            assert am.s16(v) == exp[2 * i], f"job {job} packed y[{2*i}]"
            if 2 * i + 1 < n:
                assert am.s16(v >> 16) == exp[2 * i + 1], f"job {job} packed y[{2*i+1}]"
        await bus.write(STAT, 2)
        await bus.write(CTRL, 0x2)                       # unpacked view of the same data
        for i in range(0, n, 7):
            assert am.s16(await bus.read(YB + 4 * i)) == exp[i]
        for i in range(0, 256, 11):
            assert am.s16(await bus.read(XB + 4 * i)) == x[i]
            assert am.s16(await bus.read(WB + 4 * i)) == w[i]
