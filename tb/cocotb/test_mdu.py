"""MDU (multi-cycle divide; v2 moved multiplies to mul.sv) vs. rv32.mdu, incl. RISC-V corner cases,
kill-in-flight and back-to-back operations; also measures latency."""
import random
import cocotb
from cocotb.triggers import RisingEdge, ReadOnly
from common import start
from rv32 import mdu, MDU_OPS as ALL_OPS
MDU_OPS = [o for o in ALL_OPS if o.startswith("DIV") or o.startswith("REM")]

CORNERS = [0, 1, 0xFFFF_FFFF, 0x8000_0000, 0x7FFF_FFFF, 2, 3, 0xFFFF_FFFE, 12345, 0xDEAD_BEEF]


async def run_op(dut, op, a, b):
    dut.op.value = ALL_OPS.index(op)
    dut.a.value, dut.b.value = a, b
    dut.req.value = 1
    cycles = 0
    while True:
        await ReadOnly()
        if int(dut.done.value):
            got = int(dut.result.value)
            break
        await RisingEdge(dut.clk)
        cycles += 1
        assert cycles < 50, "MDU hang"
    await RisingEdge(dut.clk)
    dut.ack.value = 1
    dut.req.value = 0
    await RisingEdge(dut.clk)
    dut.ack.value = 0
    exp = mdu(op, a, b)
    assert got == exp, f"{op} {a:#x},{b:#x}: rtl={got:#x} model={exp:#x}"
    return cycles


@cocotb.test()
async def corners_and_random(dut):
    dut.req.value = 0
    dut.kill.value = 0
    dut.ack.value = 0
    await start(dut)
    lat = {}
    for op in MDU_OPS:
        for a in CORNERS:
            for b in CORNERS:
                lat[op] = await run_op(dut, op, a, b)
    rng = random.Random(7)
    for _ in range(3000):
        await run_op(dut, rng.choice(MDU_OPS), rng.getrandbits(32), rng.getrandbits(32))
    dut._log.info("latency (cycles until done): %s", lat)


@cocotb.test()
async def kill_in_flight(dut):
    dut.req.value = 0
    dut.kill.value = 0
    dut.ack.value = 0
    await start(dut)
    dut.op.value = ALL_OPS.index("DIV")
    dut.a.value, dut.b.value = 1000, 7
    dut.req.value = 1
    for _ in range(5):
        await RisingEdge(dut.clk)
    dut.kill.value = 1
    dut.req.value = 0
    await RisingEdge(dut.clk)
    dut.kill.value = 0
    await ReadOnly()
    assert int(dut.done.value) == 0
    await RisingEdge(dut.clk)
    # unit must be reusable immediately
    await run_op(dut, "DIVU", 42, 7)
