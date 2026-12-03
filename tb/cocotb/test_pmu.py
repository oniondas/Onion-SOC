"""PMU (rtl/periph/pmu.sv): stop entry/exit rules and counters.
  * stop_rules: random sequences of core_sleep / wake / dbg_req / dma_busy / DEEP
    vs. a model of the stop flop, the STATUS bits and the three counters
  * registers: reset values, CTRL/CLKEN read-back, counters writable"""
import random
import cocotb
from cocotb.triggers import RisingEdge, ReadOnly
from common import start, RegBus


async def setup(dut):
    for n in ("core_sleep", "wake", "dbg_req", "dma_busy"):
        getattr(dut, n).value = 0
    await start(dut)
    return RegBus(dut)


@cocotb.test()
async def registers(dut):
    bus = await setup(dut)
    assert await bus.read(0x00) == 0
    assert await bus.read(0x04) == 0x7F
    assert await bus.read(0x08) == 0
    await bus.write(0x00, 0xFFFFFFFF)
    await bus.write(0x04, 0x15)
    assert await bus.read(0x00) == 3
    assert await bus.read(0x04) == 0x15
    for off in (0x0C, 0x10, 0x14):
        await bus.write(off, 0x12345678)
        assert await bus.read(off) == 0x12345678


@cocotb.test()
async def stop_rules(dut):
    bus = await setup(dut)
    rng = random.Random(3303)
    m = dict(stop=0, sleep_d=0, last_stop=0, heldoff=0, sleep_cyc=0, stop_cyc=0, wakes=0)

    def step_model(deep, sleep, wake, dbg, dma):
        r = model_edge(deep, sleep, wake, dbg, dma, m["stop"], m["sleep_d"], m["last_stop"], m["heldoff"],
                       m["sleep_cyc"], m["stop_cyc"], m["wakes"])
        (m["sleep_cyc"], m["stop_cyc"], m["wakes"], m["stop"], m["sleep_d"], m["last_stop"],
         m["heldoff"]) = r

    async def idle(deep, n):
        # inputs low (awake, no requests): the model sees n quiet edges
        for n_ in range(n):
            step_model(deep, 0, 0, 0, 0)

    for seg in range(12):
        deep = seg % 3 != 0
        # quiesce: wake the PMU out of any stop with a wake pulse
        dut.core_sleep.value, dut.wake.value, dut.dbg_req.value, dut.dma_busy.value = 0, 1, 0, 0
        await RisingEdge(dut.clk)
        step_model(int(deep_prev) if seg else 0, 0, 1, 0, 0)
        dut.wake.value = 0
        await bus.write(0x00, int(deep))
        await idle(int(deep_prev) if seg else 0, 1)
        sleep = 0
        for step in range(300):
            if not sleep and rng.random() < 0.05:
                sleep = 1
            wake = int(sleep and rng.random() < 0.03)
            dbg = int(rng.random() < 0.01)
            dma = int(rng.random() < (0.5 if seg % 2 else 0.05))
            dut.core_sleep.value, dut.wake.value, dut.dbg_req.value, dut.dma_busy.value = sleep, wake, dbg, dma
            await ReadOnly()
            assert int(dut.stop_o.value) == m["stop"], f"seg {seg} step {step}"
            await RisingEdge(dut.clk)
            step_model(int(deep), sleep, wake, dbg, dma)
            if wake:
                sleep = 0
        # end of segment: awake, quiet, then read everything back (2 edges per read)
        dut.core_sleep.value, dut.wake.value, dut.dbg_req.value, dut.dma_busy.value = 0, 1, 0, 0
        await RisingEdge(dut.clk)
        step_model(int(deep), 0, 1, 0, 0)
        dut.wake.value = 0
        exp = (m["heldoff"] << 1 | m["last_stop"], m["sleep_cyc"], m["stop_cyc"], m["wakes"])
        got = []
        for off in (0x08, 0x0C, 0x10, 0x14):
            got.append(await bus.read(off))
            await idle(int(deep), 2)
        assert tuple(got) == exp, f"seg {seg}: got {got} expected {exp}"
        assert m["stop"] == 0
        deep_prev = deep


def model_edge(deep, sleep, wake, dbg, dma, stop, sleep_d, last_stop, heldoff, sleep_cyc, stop_cyc, wakes):
    n_stop = int(not (wake or dbg)) if stop else int(deep and sleep and not wake and not dbg and not dma)
    if sleep and not sleep_d:
        last_stop, heldoff = 0, 0
    else:
        if stop:
            last_stop = 1
        if deep and sleep and not stop and dma:
            heldoff = 1
    if sleep:
        sleep_cyc += 1
    if stop:
        stop_cyc += 1
    if sleep_d and not sleep:
        wakes += 1
    return sleep_cyc, stop_cyc, wakes, n_stop, sleep, last_stop, heldoff
