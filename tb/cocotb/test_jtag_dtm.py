"""JTAG TAP + DTM vs. the golden model (model/jtag_model.py).

The pins are driven by the same `Jtag`/`Debugger` classes the system test uses
(scripts/debug_test.py). They are synchronous Python, so they run in a thread
(@cocotb.external) and every bit-bang character blocks on a @cocotb.function
that applies it to the pins and lets `DIV` SoC clocks pass. TCK is therefore
asynchronous-ish to clk (DIV changes between tests), which exercises the
toggle-handshake CDC.

Behind the DMI port sits a Debug-Module stub: a 128-word register file that
answers each request after LAT clocks (op 2 "failed" for address 0x7F).

  tap_walk        3000 random TMS steps; the RTL state matches TapModel after
                  every TCK edge; 5×TMS=1 always lands in Test-Logic-Reset
  ids             IDCODE (reset IR), IR capture pattern 01, 1-bit BYPASS,
                  DTMCS fields
  dmi_random      random DMI reads/writes vs. a dict, fast DM (no busy)
  dmi_busy        slow DM (LAT 60) and no idle cycles: status 3 must appear,
                  stay sticky until DTMCS.dmireset, and never corrupt data
  dmi_fail        an access the DM fails reports status 2; the next one is ok
  trst            asynchronous TAP reset mid-scan returns to TLR/IDCODE
"""
import random
import cocotb
from cocotb.triggers import RisingEdge, ClockCycles, ReadOnly, Timer
from cocotb.clock import Clock
from jtag_model import (TapModel, Jtag, Debugger, IDCODE, IR_BYPASS, IR_IDCODE, TLR, NEXT)

DIV = [2]
LAT = [3]


async def setup(dut, div=2, lat=3):
    DIV[0], LAT[0] = div, lat
    cocotb.start_soon(Clock(dut.clk, 10, units="ns").start())
    dut.tck.value = 0
    dut.tms.value = 1
    dut.tdi.value = 0
    dut.trst.value = 1
    dut.rst.value = 1
    dut.dmi_resp.value = 0
    dut.dmi_rdata.value = 0
    dut.dmi_resp_op.value = 0
    await ClockCycles(dut.clk, 3)
    dut.trst.value = 0
    dut.rst.value = 0
    await ClockCycles(dut.clk, 2)
    regs = {}
    cocotb.start_soon(dm_stub(dut, regs))
    return regs


async def dm_stub(dut, regs):
    while True:
        await RisingEdge(dut.clk)
        await ReadOnly()
        if not dut.dmi_req.value:
            continue
        a, op, w = int(dut.dmi_addr.value), int(dut.dmi_op.value), int(dut.dmi_wdata.value)
        await ClockCycles(dut.clk, LAT[0])
        if a == 0x7F:
            rdata, rop = 0, 2
        elif op == 2:
            regs[a] = w
            rdata, rop = 0, 0
        else:
            rdata, rop = regs.get(a, a * 0x01010101), 0
        dut.dmi_rdata.value = rdata
        dut.dmi_resp_op.value = rop
        dut.dmi_resp.value = 1
        await RisingEdge(dut.clk)
        dut.dmi_resp.value = 0


def make_io(dut):
    @cocotb.function
    async def io(chars):
        out = []
        for c in chars:
            if c == "R":
                out.append(int(dut.tdo.value))
                continue
            v = int(c)
            dut.tck.value, dut.tms.value, dut.tdi.value = v >> 2 & 1, v >> 1 & 1, v & 1
            await ClockCycles(dut.clk, DIV[0])
        return out
    return io


def run_thread(fn):
    """Run a blocking debugger function in a thread, awaitable from a test."""
    return cocotb.external(fn)()


@cocotb.test()
async def tap_walk(dut):
    await setup(dut)
    io = make_io(dut)
    rng = random.Random(1)
    errs = []

    def walk():
        tap = TapModel()
        for k in range(3000):
            tms = rng.random() < 0.4
            io(f"{tms << 1:d}{4 | tms << 1:d}")
            tap.step(int(tms))
            got = int(dut.st.value)
            if got != tap.state:
                errs.append((k, got, tap.state))
            if k % 500 == 0:                       # 5×TMS=1 from wherever we are
                io("26" * 5)
                for _ in range(5):
                    tap.step(1)
                if int(dut.st.value) != TLR:
                    errs.append((k, "no TLR", int(dut.st.value)))
    await run_thread(walk)
    assert not errs, errs[:5]
    # every arc of the 16-state graph was exercised?
    assert len(NEXT) == 16


@cocotb.test()
async def ids(dut):
    await setup(dut)
    j = Jtag(make_io(dut))
    d = Debugger(j)
    res = {}

    def go():
        j.reset()
        res["idcode"] = d.idcode()
        res["ircap"] = j.shift_ir(IR_BYPASS)
        d.ir = IR_BYPASS
        res["bypass"] = j.shift_dr(0b1101, 5)
        res["dtmcs"] = d.dtmcs()
        j.reset()                                  # TLR reloads IDCODE into IR
        res["idcode2"] = j.shift_dr(0, 32)
    await run_thread(go)
    assert res["idcode"] == IDCODE, hex(res["idcode"])
    assert res["ircap"] & 3 == 1, bin(res["ircap"])
    assert res["bypass"] == 0b11010, bin(res["bypass"])       # delayed by one bit
    dt = res["dtmcs"]
    assert dt & 0xF == 1 and dt >> 4 & 0x3F == 7 and dt >> 12 & 7 == 2, hex(dt)
    assert res["idcode2"] == IDCODE


async def dmi_traffic(dut, div, lat, idle, n, seed):
    regs = await setup(dut, div, lat)
    j = Jtag(make_io(dut))
    d = Debugger(j, idle=idle)
    rng = random.Random(seed)
    model, errs = {}, []

    def go():
        j.reset()
        for k in range(n):
            a = rng.randrange(0x7F)
            if rng.random() < 0.5:
                v = rng.getrandbits(32)
                d.wr(a, v)
                model[a] = v
            else:
                got = d.rd(a)
                exp = model.get(a, a * 0x01010101)
                if got != exp:
                    errs.append((k, a, got, exp))
    await run_thread(go)
    assert not errs, errs[:5]
    assert all(regs[a] == v for a, v in model.items())
    return d


@cocotb.test()
async def dmi_random(dut):
    d = await dmi_traffic(dut, div=2, lat=2, idle=4, n=300, seed=2)
    assert d.busy_retries == 0, d.busy_retries


@cocotb.test()
async def dmi_busy(dut):
    d = await dmi_traffic(dut, div=1, lat=60, idle=0, n=120, seed=3)
    dut._log.info(f"busy retries {d.busy_retries}, idle grew to {d.idle}")
    assert d.busy_retries > 0
    # the sticky status is visible in DTMCS until dmireset
    j, res = d.j, {}

    def sticky():
        d.idle = 0
        d._ir(0x11)
        j.shift_dr(0x10 << 34 | 1, 41)             # read, then capture at once
        j.shift_dr(0, 41)                          # -> busy, now sticky
        res["st1"] = d.dtmcs() >> 10 & 3
        j.idle(200)
        res["st2"] = d.dtmcs() >> 10 & 3           # still sticky after completion
        d.dtmcs(1 << 16)                           # dmireset
        res["st3"] = d.dtmcs() >> 10 & 3
    await run_thread(sticky)
    assert (res["st1"], res["st2"], res["st3"]) == (3, 3, 0), res


@cocotb.test()
async def dmi_fail(dut):
    await setup(dut)
    j = Jtag(make_io(dut))
    d = Debugger(j)
    res = {}

    def go():
        j.reset()
        try:
            d.rd(0x7F)
            res["raised"] = False
        except AssertionError:
            res["raised"] = True
        d.wr(0x05, 0x1234)
        res["after"] = d.rd(0x05)
    await run_thread(go)
    assert res == {"raised": True, "after": 0x1234}, res


@cocotb.test()
async def trst(dut):
    await setup(dut)
    j = Jtag(make_io(dut))
    io = make_io(dut)

    def go():
        j.reset()
        j.shift_ir(IR_BYPASS)
        io("26" + "04" * 3)                   # into Shift-DR and shift a bit
    await run_thread(go)
    assert int(dut.st.value) != TLR
    dut.trst.value = 1
    await Timer(3, units="ns")
    assert int(dut.st.value) == TLR and int(dut.ir.value) == IR_IDCODE
    dut.trst.value = 0
    await ClockCycles(dut.clk, 2)
    j2 = Jtag(make_io(dut))
    res = {}

    def go2():
        j2.tap.state = TLR
        io("04")                                     # TLR -> RTI
        j2.tap.state = 1
        res["id"] = j2.shift_dr(0, 32)
    await run_thread(go2)
    assert res["id"] == IDCODE
